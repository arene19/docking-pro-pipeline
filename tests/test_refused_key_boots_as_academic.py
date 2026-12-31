"""A licence key the product refuses must not mean a dead page (tier test 6.05, 6.06).

``enforce_production_deploy`` used to raise for a Pro/Enterprise install whose
``DOCKING_PRO_LICENSE_KEY`` was missing or did not verify. The raise made the
container exit and restart in a loop, so a lab owner who mistyped the key got no page at
all and the reason ("... is required for Pro/Enterprise tiers" / "... is invalid") was
only in ``docker logs``.

Now the install starts as Academic and says why. Two things are pinned here, because a
fix for the first that broke the second would be worse than the dead page:

* **it still refuses the tier.** A missing, mistyped, truncated or foreign-signed key
  grants no Pro or Enterprise feature at all (the full ``Feature`` set is compared with
  an Academic install's, so a feature added later is covered too);
* **it says why, on the first screen.** ``license_status()`` (what ``/ui/client-config``
  serves and the SPA shows) reports state ``missing`` or ``invalid`` at severity
  ``error``, names the edition the install is running as, and the same sentence reaches
  the log through ``log_license_status``.

How a key is verified and which tier it grants are NOT touched by this change; the
control case below shows a verified key still resolves to its tier.
"""

from __future__ import annotations

import pytest

from docking_pro.licensing import license_manager as lm
from docking_pro.licensing.tier_manager import Feature, ProductTier, TierManager

from license_test_keys import install_test_keypair


@pytest.fixture()
def pack(monkeypatch, tmp_path):
    """A customer deploy (production) with a Pro and an Enterprise key minted for it."""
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
    keys = {
        "pro": lm.generate_license_key(ProductTier.PRO),
        "enterprise": lm.generate_license_key(ProductTier.ENTERPRISE),
    }
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    assert lm.is_production_deploy() is True
    assert lm.verify_license(keys["pro"]) is ProductTier.PRO  # control: the minted keys are good
    return keys


def _flip_one_character(key: str) -> str:
    """The same key with one character changed (6.06: "one character of the key changed")."""
    index = len(key) // 2
    return key[:index] + ("A" if key[index] != "A" else "B") + key[index + 1 :]


def _refused_keys(keys: dict[str, str]) -> dict[str, str | None]:
    return {
        "missing": None,
        "one character changed": _flip_one_character(keys["pro"]),
        "truncated": keys["pro"][: len(keys["pro"]) // 2],
        "not a key": "not-a-valid-key",
        "wrong edition word, no signature": "v2:enterprise:2099-12-31:not-a-signature",
    }


@pytest.mark.parametrize("requested", ["pro", "enterprise"])
@pytest.mark.parametrize(
    "label",
    ["missing", "one character changed", "truncated", "not a key", "wrong edition word, no signature"],
)
def test_a_refused_key_starts_as_academic_and_grants_nothing_paid(monkeypatch, pack, requested, label):
    key = _refused_keys(pack)[label]
    monkeypatch.setenv("DOCKING_PRO_TIER", requested)
    if key is None:
        monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    else:
        monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", key)
        assert lm.verify_license(key) is None  # precondition: the product refuses this key

    lm.enforce_production_deploy()  # must start: no raise

    assert TierManager.resolve_tier() is ProductTier.ACADEMIC
    live, academic = TierManager.from_env(), TierManager(ProductTier.ACADEMIC)
    paid = [f for f in Feature if live.is_feature_enabled(f) != academic.is_feature_enabled(f)]
    assert paid == [], f"a refused key ({label!r}) granted {[f.value for f in paid]}"
    # Control that the comparison can fail: a verified Pro key does enable Pro features.
    assert TierManager(ProductTier.PRO).is_feature_enabled(Feature.COMPOUND_REGISTRY)
    assert not academic.is_feature_enabled(Feature.COMPOUND_REGISTRY)


@pytest.mark.parametrize("requested", ["pro", "enterprise"])
@pytest.mark.parametrize(
    "label",
    ["missing", "one character changed", "truncated", "not a key", "wrong edition word, no signature"],
)
def test_a_refused_key_is_explained_on_the_first_screen(monkeypatch, pack, caplog, requested, label):
    key = _refused_keys(pack)[label]
    monkeypatch.setenv("DOCKING_PRO_TIER", requested)
    if key is None:
        monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    else:
        monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", key)

    status = lm.license_status()
    assert status["state"] == ("missing" if key is None else "invalid")
    assert status["severity"] == "error"
    assert status["effective_tier"] == "academic"
    assert status["licensed_tier"] is None
    message = str(status["message"])
    assert "Academic" in message and message.strip()
    if key is None:
        assert "DOCKING_PRO_LICENSE_KEY" in message
    else:
        assert "not accepted" in message

    # The same sentence reaches the log (once per state), so `docker logs` agrees with the page.
    lm._last_logged_license_state = None
    with caplog.at_level("ERROR"):
        lm.log_license_status()
    assert message in caplog.text


def test_a_verified_key_still_starts_as_its_tier(monkeypatch, pack):
    """Control: nothing about verifying a key, or the tier it grants, changed."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", pack["pro"])
    lm.enforce_production_deploy()
    assert TierManager.resolve_tier() is ProductTier.PRO
    assert lm.license_status()["state"] in {"valid"}


def test_the_other_production_refusals_still_stop_the_boot(monkeypatch, pack):
    """Control: only the two licence-key raises were relaxed, not the secret checks."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", pack["pro"])
    monkeypatch.setenv("DOCKING_PRO_LICENSE_SECRET", "must-not-be-present")
    with pytest.raises(lm.ProductionDeployError, match="DOCKING_PRO_LICENSE_SECRET"):
        lm.enforce_production_deploy()
