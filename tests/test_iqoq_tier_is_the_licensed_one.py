"""The IQ record must certify the tier the licence grants, not the one .env asks for.

Before this, ``_iq_tier_license`` read ``DOCKING_PRO_TIER`` first and the resolved
tier only when that variable was empty. Every shipped pack writes the variable, so
the variable almost always won, and a customer deploy with an invalid or retired
key certified ``pass`` with the tier it had asked for. An IQ record goes in front
of an auditor; one certifying Enterprise on a box running Academic is false.

Nothing asserted on ``iq_tier_license`` before this file -- ``grep -rln
iq_tier_license tests/`` returned nothing -- which is why reading the variable
survived the change that stopped it granting anything.
"""

from __future__ import annotations

import base64
import hashlib
import hmac

import pytest

from docking_pro.compliance.pack.iqoq import _iq_tier_license, run_iq_checks
from docking_pro.licensing.license_manager import generate_license_key
from docking_pro.licensing.tier_manager import ProductTier
from docking_pro.paths import get_project_root
from license_test_keys import install_test_keypair


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    """A clean install root, and build markers that cannot vote.

    The release smoke suite runs the test tree inside the customer image, where a
    real build marker would put every test in customer mode. Each test below says
    for itself whether this is a customer deploy, via ``DOCKING_PRO_DEPLOY``.
    """
    from docking_pro.licensing import license_manager

    monkeypatch.setattr(license_manager, "_build_mode_marker_paths", lambda: ())
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    for name in (
        "DOCKING_PRO_TIER",
        "DOCKING_PRO_DEPLOY",
        "DOCKING_PRO_LICENSE_KEY",
        "DOCKING_PRO_LICENSE_SECRET",
        "DOCKING_PRO_USE_PREBUILT",
        "DOCKING_PRO_FORCE_DOWNGRADE",
    ):
        monkeypatch.delenv(name, raising=False)
    get_project_root.cache_clear()
    yield tmp_path
    get_project_root.cache_clear()


def _legacy_hmac_key(tier: str) -> str:
    """A key in the retired HMAC format, which now verifies nowhere."""
    payload = f"{tier}:2099-12-31"
    sig = hmac.new(b"docking-pro-dev-secret", payload.encode(), hashlib.sha256).hexdigest()[:32]
    return base64.urlsafe_b64encode(f"{payload}:{sig}".encode()).decode().rstrip("=")


def test_an_honest_enterprise_pack_passes_and_names_both_tiers(monkeypatch) -> None:
    """Control: the check must be able to pass, or every failure below is worthless."""
    install_test_keypair(monkeypatch)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", generate_license_key(ProductTier.ENTERPRISE))

    result = _iq_tier_license()
    assert result.status == "pass", result.detail
    assert "requests 'enterprise'" in result.detail
    assert "runs as 'enterprise'" in result.detail


def test_an_enterprise_claim_with_an_unverifiable_key_fails(monkeypatch) -> None:
    """The defect: .env says enterprise, the signature says nothing, the box runs Academic."""
    install_test_keypair(monkeypatch)
    key = generate_license_key(ProductTier.ENTERPRISE)
    # Re-install a different keypair, so the embedded public key no longer matches
    # the key just minted. That is a vendor-signed-looking key this product cannot
    # verify -- an edited key, or one from another vendor.
    install_test_keypair(monkeypatch)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", key)

    result = _iq_tier_license()
    assert result.status == "fail", result.detail
    assert "requests 'enterprise'" in result.detail
    assert "runs as 'academic'" in result.detail
    assert "cannot certify a tier the licence does not grant" in result.detail


def test_a_legacy_hmac_key_cannot_certify_the_tier_it_encodes(monkeypatch) -> None:
    """The retired format encodes a tier in plain text; it must not be believed."""
    install_test_keypair(monkeypatch)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", _legacy_hmac_key("enterprise"))

    result = _iq_tier_license()
    assert result.status == "fail", result.detail
    assert "runs as 'academic'" in result.detail


def test_a_verified_pro_key_with_no_tier_variable_is_not_a_failure(monkeypatch) -> None:
    """A paying lab that never set DOCKING_PRO_TIER claims LESS, which is not false.

    Failing here would deny an IQ pass to a customer whose licence is in order, so
    the comparison is deliberately asymmetric. The detail must still state the tier
    the install actually runs as, or the record would understate what was installed.
    """
    install_test_keypair(monkeypatch)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", generate_license_key(ProductTier.PRO))

    result = _iq_tier_license()
    assert result.status == "pass", result.detail
    assert "DOCKING_PRO_TIER is not set" in result.detail
    assert "runs as 'pro'" in result.detail
    assert "licensed tier='pro'" in result.detail


def test_a_biotech_alias_matches_the_pro_key_it_resolves_to(monkeypatch) -> None:
    """biotech resolves to pro, so an honest biotech pack must not read as a mismatch."""
    install_test_keypair(monkeypatch)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "biotech")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", generate_license_key(ProductTier.PRO))

    result = _iq_tier_license()
    assert result.status == "pass", result.detail
    assert "requests 'pro'" in result.detail
    # The operator typed biotech; the record says so as well as what it resolved to.
    assert "DOCKING_PRO_TIER='biotech'" in result.detail


def test_a_biotech_pack_with_no_key_fails_where_the_membership_test_let_it_pass(
    monkeypatch,
) -> None:
    """``tier.lower() in {"pro", "enterprise"}`` never matched ``biotech``.

    So a pack labelled biotech with no key took the pass branch and certified
    ``tier='biotech'``. Reading the alias-normalised requested tier closes it.
    """
    install_test_keypair(monkeypatch)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "biotech")

    result = _iq_tier_license()
    assert result.status == "fail", result.detail
    assert "DOCKING_PRO_LICENSE_KEY is unset" in result.detail


def test_outside_a_customer_deploy_a_requested_tier_is_real_and_is_reported(
    monkeypatch,
) -> None:
    """In a dev tree the requested tier is genuinely granted, and the record says so.

    ``conftest`` arms a development licence issuer for the whole suite, and
    ``_installed_license_key()`` consults it whenever ``is_production_deploy()`` is
    false. So outside a customer deploy ``DOCKING_PRO_TIER=enterprise`` really does
    resolve to Enterprise -- by minting a real key that the production verifier
    checks, not by trusting the variable.

    This test first asserted ``runs as 'academic'`` and failed on its first run.
    The expectation was wrong, not the check: the install does run as Enterprise
    there. Kept as the positive case, because "the two tiers agree" is the thing
    worth pinning, and the next test covers a dev tree with no issuer.
    """
    install_test_keypair(monkeypatch)
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")

    result = _iq_tier_license()
    assert result.status == "skip", result.detail
    assert "requests 'enterprise'" in result.detail
    assert "runs as 'enterprise'" in result.detail
    assert "license presence not required" in result.detail


def test_a_dev_tree_with_no_issuer_reports_academic_and_still_skips(monkeypatch) -> None:
    """With the issuer disarmed, a requested tier grants nothing and the skip says so.

    This is the control for the test above: without it, "runs as 'enterprise'"
    there could be the check echoing the variable rather than reporting a real
    grant, and the two readings are indistinguishable from one case alone.
    """
    import docking_pro.licensing.license_manager as lm

    install_test_keypair(monkeypatch)
    monkeypatch.setattr(lm, "_DEV_LICENSE_ISSUER", None)
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")

    result = _iq_tier_license()
    assert result.status == "skip", result.detail
    assert "requests 'enterprise'" in result.detail
    assert "runs as 'academic'" in result.detail


def test_the_check_is_reached_from_run_iq_checks(monkeypatch) -> None:
    """Proof the function above is wired in, not merely present.

    A targeted test of a private function is evidence about the product only once
    the product's own entry point is shown to reach it.
    """
    install_test_keypair(monkeypatch)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", _legacy_hmac_key("enterprise"))

    results = {item.id: item for item in run_iq_checks()}
    assert "iq_tier_license" in results
    assert results["iq_tier_license"].status == "fail", results["iq_tier_license"].detail


def test_a_forced_downgrade_is_not_reported_as_an_ungranted_tier(monkeypatch) -> None:
    """A deliberate downgrade is a local setting, not a licensing failure.

    With a valid Enterprise key and ``DOCKING_PRO_FORCE_DOWNGRADE=1`` the install
    runs as Academic, so the record must not certify Enterprise -- the fail is
    right. What was wrong was the reason: it read "The record cannot certify a tier
    the licence does not grant" on the same line as "licensed tier 'enterprise'",
    which contradicts itself. The licence grants Enterprise; the install is simply
    not running it. An auditor reading the old line cannot tell which half to
    believe, and the half that is false is the one that assigns blame.

    Goes red on the first commit of this branch, which produced the contradiction.
    """
    install_test_keypair(monkeypatch)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", generate_license_key(ProductTier.ENTERPRISE))
    monkeypatch.setenv("DOCKING_PRO_FORCE_DOWNGRADE", "1")

    result = _iq_tier_license()
    assert result.status == "fail", result.detail
    assert "DOCKING_PRO_FORCE_DOWNGRADE is set" in result.detail
    assert "grants 'enterprise'" in result.detail
    assert "not running" in result.detail
    # The sentence that was false here, and is still right for an ungranted tier.
    assert "licence does not grant" not in result.detail


def test_an_ungranted_tier_still_says_the_licence_does_not_grant_it(monkeypatch) -> None:
    """Control for the test above: that sentence must survive where it is true."""
    install_test_keypair(monkeypatch)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", generate_license_key(ProductTier.PRO))

    result = _iq_tier_license()
    assert result.status == "fail", result.detail
    assert "grants 'pro', not 'enterprise'" in result.detail
    assert "licence does not grant" in result.detail
    assert "FORCE_DOWNGRADE" not in result.detail


def test_an_unset_tier_variable_is_reported_as_unset(monkeypatch) -> None:
    """"requests 'academic'" was the product's conclusion, not anybody's request.

    ``_requested_tier()`` defaults to academic, so an unset variable and a
    deliberate Academic pack were indistinguishable in the record.
    """
    install_test_keypair(monkeypatch)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")

    result = _iq_tier_license()
    assert result.status == "pass", result.detail
    assert "DOCKING_PRO_TIER is not set" in result.detail


def test_a_misspelt_tier_is_quoted_rather_than_silently_academic(monkeypatch) -> None:
    """A typo is the case that most needs saying, and it read as a plain Academic pack.

    ``_requested_tier()`` maps anything unrecognised onto academic, so
    ``DOCKING_PRO_TIER=entreprise`` certified ``requests 'academic'`` and passed.
    Nothing in the record showed that an operator had asked for something the
    product did not understand.
    """
    install_test_keypair(monkeypatch)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "entreprise")

    result = _iq_tier_license()
    assert "'entreprise'" in result.detail
    assert "not a tier this product recognises" in result.detail
    assert "treated as 'academic'" in result.detail


def test_a_deliberate_academic_pack_is_not_flagged_as_a_typo(monkeypatch) -> None:
    """Control: the unrecognised-value branch must not fire on a real Academic pack."""
    install_test_keypair(monkeypatch)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")

    result = _iq_tier_license()
    assert result.status == "pass", result.detail
    assert "requests 'academic'" in result.detail
    assert "not a tier this product recognises" not in result.detail
    assert "is not set" not in result.detail
