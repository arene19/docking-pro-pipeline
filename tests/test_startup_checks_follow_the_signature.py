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
run, after the compute had been spent. The install now boots and says so on screen
instead of refusing (2027-01-01); strict mode refuses the run at its start.

**What must NOT change**, and is why the fix is a disjunction and not a swap:
P4-003 says Academic startup must never be blocked by a missing, stale or
invalid key. An install with no key, or with a key that does not verify, still
starts. Both directions are pinned below.
"""

from __future__ import annotations

import os

import pytest

from docking_pro.licensing import license_manager as lm
from docking_pro.licensing.tier_manager import ProductTier

from license_test_keys import install_test_keypair


class _Pack:
    """A customer pack plus keys minted before the private half was removed."""

    def __init__(self, mp, enterprise: str, pro: str) -> None:
        self.mp = mp
        self.enterprise = enterprise
        self.pro = pro

    def setenv(self, key: str, value: str) -> None:
        self.mp.setenv(key, value)

    def delenv(self, key: str, raising: bool = False) -> None:
        self.mp.delenv(key, raising=raising)


@pytest.fixture()
def customer_pack(monkeypatch, tmp_path):
    """A deploy that ``is_production_deploy()`` really does call production.

    Two preconditions are asserted rather than assumed, and the second cost a
    whole leg to find.

    First, production itself: without it every "does not raise" case below would
    pass for the wrong reason, because ``enforce_production_deploy`` returns on
    its first line when the deploy is not production.

    Second, the signing key. ``install_test_keypair`` sets
    ``DOCKING_PRO_LICENSE_PRIVATE_KEY`` so test keys can be minted at all -- and
    ``enforce_production_deploy`` refuses any customer pack carrying it, several
    checks *before* the gate this file is about. So every test here raised
    ProductionDeployError for that reason instead of the intended one. What
    caught it was asserting the exact message: a bare ``pytest.raises`` would
    have read green on all three defect cases while measuring the wrong guard
    entirely. The keys are therefore minted inside this fixture, while the
    private half is still present, and the private half is then removed.
    """
    for var in (
        "DOCKING_PRO_TIER",
        "DOCKING_PRO_LICENSE_KEY",
        "DOCKING_PRO_LICENSE_SECRET",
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
    install_test_keypair(monkeypatch)
    enterprise = lm.generate_license_key(ProductTier.ENTERPRISE)
    pro = lm.generate_license_key(ProductTier.PRO)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")

    assert lm.is_production_deploy() is True, (
        "this fixture must produce a production deploy, or every assertion in "
        "this file is about the function's first line instead of its gate"
    )
    assert not os.environ.get("DOCKING_PRO_LICENSE_PRIVATE_KEY", "").strip(), (
        "the signing key must not survive into the pack, or enforce_production_deploy "
        "refuses for that reason and every assertion below measures the wrong guard"
    )
    assert lm.verify_license(enterprise) is ProductTier.ENTERPRISE
    assert lm.verify_license(pro) is ProductTier.PRO
    return _Pack(monkeypatch, enterprise, pro)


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
    """The startup check must reach an install that RUNS as Enterprise.

    The check used to be a refusal to start; it is now a notice on the first
    screen (``shared.deploy_notices``) and the install boots. What this pins is
    unchanged: it is keyed on the signature, so it fires for all three spellings
    of the tier variable, not on the variable.
    """
    from docking_pro.shared.deploy_notices import deploy_notices

    if tier_value is not None:
        customer_pack.setenv("DOCKING_PRO_TIER", tier_value)
    customer_pack.setenv("DOCKING_PRO_LICENSE_KEY", customer_pack.enterprise)

    # Precondition, so a pass cannot come from the key failing to verify.
    assert lm.verify_license(lm._installed_license_key()) is ProductTier.ENTERPRISE

    lm.enforce_production_deploy()  # boots: it used to raise for the missing audit key
    notices = deploy_notices()
    assert [n["code"] for n in notices] == ["audit_hmac_key_missing"]
    assert "DOCKING_PRO_AUDIT_HMAC_KEY" in notices[0]["message"]


def test_the_same_install_starts_once_the_hmac_key_is_set(customer_pack):
    """Control: the raise above is satisfiable, not an unconditional refusal.

    Without this, a fix that simply raised for every Academic-variable install
    would pass the three cases above and lock out every lab on earth.
    """
    customer_pack.setenv("DOCKING_PRO_TIER", "academic")
    customer_pack.setenv("DOCKING_PRO_LICENSE_KEY", customer_pack.enterprise)
    customer_pack.setenv("DOCKING_PRO_AUDIT_HMAC_KEY", "a" * 64)
    lm.enforce_production_deploy()


def test_a_pro_key_does_not_pick_up_the_enterprise_requirements(customer_pack):
    """A verified Pro key under an academic variable starts, and is not over-gated.

    It reaches the paid branch -- its key is present and verifies, so neither of
    the two raises there can fire -- and the Enterprise-only checks do not apply
    to it. A fix that treated any signature as Enterprise would fail here.
    """
    customer_pack.setenv("DOCKING_PRO_TIER", "academic")
    customer_pack.setenv("DOCKING_PRO_LICENSE_KEY", customer_pack.pro)
    assert lm.verify_license(lm._installed_license_key()) is ProductTier.PRO
    lm.enforce_production_deploy()
    from docking_pro.shared.deploy_notices import deploy_notices

    assert deploy_notices() == [], "Pro has no audit trail, so the audit-key notice is not its business"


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
    customer_pack.setenv("DOCKING_PRO_LICENSE_KEY", customer_pack.enterprise)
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

    Tier test 6.05: it used to be told by a refusal to start, so the container
    restarted in a loop and the sentence was only in ``docker logs``. It is told
    on the first screen now: the install starts, as Academic, and
    ``license_status()`` says the key is missing at severity ``error``.
    """
    customer_pack.setenv("DOCKING_PRO_TIER", "pro")
    assert lm._installed_license_key() == ""
    assert lm._paid_tier_is_in_play() is True  # the variable arm still fires
    lm.enforce_production_deploy()  # starts: it must not raise
    status = lm.license_status()
    assert status["state"] == "missing"
    assert status["severity"] == "error"
    assert status["effective_tier"] == "academic"
    assert "DOCKING_PRO_LICENSE_KEY" in str(status["message"])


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
    customer_pack.setenv("DOCKING_PRO_LICENSE_KEY", customer_pack.enterprise)
    assert lm._paid_tier_is_in_play() is True, "a verified enterprise key under academic"
    customer_pack.setenv("DOCKING_PRO_LICENSE_KEY", "not-a-key")
    assert lm._paid_tier_is_in_play() is False, "an unverifiable key is not a paid tier"
