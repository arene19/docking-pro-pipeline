"""The production startup checks must follow the signature, not ``DOCKING_PRO_TIER``.

``resolve_tier()`` grants a tier from one thing: a signature it can verify.
``DOCKING_PRO_TIER`` grants nothing. So an Academic pack — whose shipped ``.env``
says ``DOCKING_PRO_TIER=academic`` — with a verified Enterprise key added to that
same ``.env`` **runs as Enterprise**. ``enforce_production_deploy`` gated its paid
checks on the variable and returned early for such an install, which made every
Enterprise startup check unreachable in exactly the configuration the product's
own upgrade instruction produces: *"add DOCKING_PRO_LICENSE_KEY to .env and
restart"*.

The checks beyond that gate were already written for this. ``_is_enterprise_production_tier``
falls back to the verified key precisely so a wrong or absent variable cannot
hide an Enterprise install. The gate above them read the variable and made them
dead code.

**What the lab got instead of a startup failure:** an Enterprise install with the
audit trail on and no ``DOCKING_PRO_AUDIT_HMAC_KEY`` validated at boot, and then
``write_audit_trail`` raising ``ProductionDeployError`` at the end of a completed
run, after the compute had been spent. Failing at startup is this function's
entire purpose.

**What must NOT change**, and is why the fix is a disjunction and not a swap:
P4-003 says Academic startup must never be blocked by a missing, stale or
invalid key. An install with no key, or with a key that does not verify, still
starts. Both directions are pinned below.
"""

from __future__ import annotations

import pytest

from docking_pro.licensing import license_manager as lm
from docking_pro.licensing.tier_manager import ProductTier

from license_test_keys import install_test_keypair


@pytest.fixture()
def customer_pack(monkeypatch, tmp_path):
    """A deploy that ``is_production_deploy()`` really does call production.

    The precondition is asserted rather than assumed: without it every
    "does not raise" case below would pass for the wrong reason, because
    ``enforce_production_deploy`` returns on its first line when the deploy is
    not production. That is the check-that-can-only-pass shape.
    """
    for var in (
        "DOCKING_PRO_TIER",
        "DOCKING_PRO_LICENSE_KEY",
        "DOCKING_PRO_LICENSE_SECRET",
        "DOCKING_PRO_LICENSE_PRIVATE_KEY",
        "DOCKING_PRO_AUDIT_HMAC_KEY",
        "DOCKING_PRO_SSO_ENABLED",
        "DOCKING_PRO_SSO_ALLOW_UNVERIFIED_EMAIL",
        "DOCKING_PRO_WEBHOOK_URL",
        "DOCKING_PRO_WEBHOOK_SECRET",
        "DOCKING_PRO_FORCE_DOWNGRADE",
        "DOCKING_PRO_USE_PREBUILT",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(lm, "_build_mode_marker_paths", lambda: ())
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    install_test_keypair(monkeypatch)
    assert lm.is_production_deploy() is True, (
        "this fixture must produce a production deploy, or every assertion in "
        "this file is about the function's first line instead of its gate"
    )
    return monkeypatch


def _enterprise_key() -> str:
    return lm.generate_license_key(ProductTier.ENTERPRISE)


def _pro_key() -> str:
    return lm.generate_license_key(ProductTier.PRO)


# --- the defect, in the three spellings a lab can reach it by -------------------


@pytest.mark.parametrize(
    "tier_value",
    [
        pytest.param("academic", id="the value an Academic pack's own .env ships"),
        pytest.param(None, id="unset"),
        pytest.param("entreprise", id="misspelt, so it normalises to academic"),
    ],
)
def test_an_enterprise_key_is_checked_however_the_tier_variable_reads(customer_pack, tier_value):
    """The startup check must fire for an install that RUNS as Enterprise."""
    if tier_value is not None:
        customer_pack.setenv("DOCKING_PRO_TIER", tier_value)
    customer_pack.setenv("DOCKING_PRO_LICENSE_KEY", _enterprise_key())

    # Precondition, so a pass cannot come from the key failing to verify.
    assert lm.verify_license(lm._installed_license_key()) is ProductTier.ENTERPRISE

    with pytest.raises(lm.ProductionDeployError) as excinfo:
        lm.enforce_production_deploy()
    assert "DOCKING_PRO_AUDIT_HMAC_KEY" in str(excinfo.value)


def test_the_same_install_starts_once_the_hmac_key_is_set(customer_pack):
    """Control: the raise above is satisfiable, not an unconditional refusal.

    Without this, a fix that simply raised for every Academic-variable install
    would pass the three cases above and lock out every lab on earth.
    """
    customer_pack.setenv("DOCKING_PRO_TIER", "academic")
    customer_pack.setenv("DOCKING_PRO_LICENSE_KEY", _enterprise_key())
    customer_pack.setenv("DOCKING_PRO_AUDIT_HMAC_KEY", "a" * 64)
    lm.enforce_production_deploy()


def test_a_pro_key_does_not_pick_up_the_enterprise_requirements(customer_pack):
    """A verified Pro key under an academic variable starts, and is not over-gated.

    It reaches the paid branch -- its key is present and verifies, so neither of
    the two raises there can fire -- and the Enterprise-only checks do not apply
    to it. A fix that treated any signature as Enterprise would fail here.
    """
    customer_pack.setenv("DOCKING_PRO_TIER", "academic")
    customer_pack.setenv("DOCKING_PRO_LICENSE_KEY", _pro_key())
    assert lm.verify_license(lm._installed_license_key()) is ProductTier.PRO
    lm.enforce_production_deploy()


# --- P4-003, which must survive the fix ----------------------------------------


def test_an_academic_install_with_no_key_still_starts(customer_pack):
    """P4-003. A missing key must never block Academic startup."""
    customer_pack.setenv("DOCKING_PRO_TIER", "academic")
    assert lm._installed_license_key() == ""
    lm.enforce_production_deploy()


def test_an_academic_install_with_an_unverifiable_key_still_starts(customer_pack):
    """P4-003, the half that is easiest to break by keying on "a key is present".

    A stale or edited key leaves ``verify_license`` returning None, which is not
    a paid tier in play, so the install still starts. A fix that asked "is there
    a key?" rather than "does it verify as a paid tier?" would refuse to boot an
    Academic lab whose old key had stopped verifying.
    """
    customer_pack.setenv("DOCKING_PRO_TIER", "academic")
    customer_pack.setenv("DOCKING_PRO_LICENSE_KEY", "v2:enterprise:2099-12-31:not-a-signature")
    assert lm.verify_license(lm._installed_license_key()) is None
    lm.enforce_production_deploy()


def test_a_support_downgrade_still_starts(customer_pack):
    """A support downgrade pins the install to Academic; it must still start.

    This is why the gate asks ``resolve_tier`` and not ``verify_license``. My own
    first version of this fix keyed on the signature alone, which would have
    refused to boot an install that support had pinned to Academic *because its
    key still verifies* -- breaking the one mechanism that exists to unstick an
    install. ``DOCKING_PRO_FORCE_DOWNGRADE`` takes a tier away and never grants
    one, so a pinned install is not running Enterprise and is not held to
    Enterprise's requirements.
    """
    customer_pack.setenv("DOCKING_PRO_TIER", "academic")
    customer_pack.setenv("DOCKING_PRO_FORCE_DOWNGRADE", "1")
    customer_pack.setenv("DOCKING_PRO_LICENSE_KEY", _enterprise_key())
    from docking_pro.licensing.tier_manager import TierManager

    assert TierManager.resolve_tier() is ProductTier.ACADEMIC
    assert lm._paid_tier_is_in_play() is False
    lm.enforce_production_deploy()


def test_a_paid_variable_with_no_key_is_still_told_its_key_is_missing(customer_pack):
    """Why the variable arm is kept rather than replaced by resolve_tier.

    ``DOCKING_PRO_TIER=pro`` with no key resolves to Academic, so a gate asking
    only "what does this run as" would let it start silently as Academic instead
    of saying the key is missing. That message is the whole of P4-003's other
    half and it predates this change.
    """
    customer_pack.setenv("DOCKING_PRO_TIER", "pro")
    assert lm._installed_license_key() == ""
    with pytest.raises(lm.ProductionDeployError) as excinfo:
        lm.enforce_production_deploy()
    assert "DOCKING_PRO_LICENSE_KEY is required" in str(excinfo.value)


# --- the predicate itself, as an exact truth table -----------------------------


def test_the_predicate_answers_the_question_the_checks_below_it_ask(customer_pack):
    """Exact answers, not membership, for every combination that reaches it."""
    cases = [
        ({"DOCKING_PRO_TIER": "pro"}, True, "the variable names a paid tier"),
        ({"DOCKING_PRO_TIER": "biotech"}, True, "a paid alias"),
        ({"DOCKING_PRO_TIER": "academic"}, False, "academic and no key"),
        ({}, False, "nothing set at all"),
        ({"DOCKING_PRO_TIER": "entreprise"}, False, "a typo, with no key, grants nothing"),
    ]
    for env, expected, why in cases:
        for var in ("DOCKING_PRO_TIER", "DOCKING_PRO_LICENSE_KEY"):
            customer_pack.delenv(var, raising=False)
        for key, value in env.items():
            customer_pack.setenv(key, value)
        assert lm._paid_tier_is_in_play() is expected, why

    # and the two that only a signature can answer
    customer_pack.setenv("DOCKING_PRO_TIER", "academic")
    customer_pack.setenv("DOCKING_PRO_LICENSE_KEY", _enterprise_key())
    assert lm._paid_tier_is_in_play() is True, "a verified enterprise key under academic"
    customer_pack.setenv("DOCKING_PRO_LICENSE_KEY", "not-a-key")
    assert lm._paid_tier_is_in_play() is False, "an unverifiable key is not a paid tier"
