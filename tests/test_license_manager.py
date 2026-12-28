"""Tests for license key verification."""

from __future__ import annotations

import os
import re

from pathlib import Path

import pytest

from docking_pro.licensing.license_manager import generate_license_key, verify_license
from docking_pro.licensing.tier_manager import ProductTier, TierManager
from license_test_keys import install_test_keypair


@pytest.fixture(autouse=True)
def _no_baked_build_marker(monkeypatch):
    """Model a dev/CI build unless a test bakes the marker itself.

    The release smoke suite runs this module inside the customer image, where
    the real build marker sits at a fixed path the app always finds (10#5), so
    without this every test would silently run in customer mode. Tests that
    need customer mode set ``DOCKING_PRO_DEPLOY`` or call ``_bake_marker``.
    """
    from docking_pro.licensing import license_manager

    monkeypatch.setattr(license_manager, "_build_mode_marker_paths", lambda: ())


@pytest.fixture(autouse=True)
def _test_keypair(monkeypatch):
    # Every key in this module is minted with an ephemeral Ed25519 pair, never
    # the vendor key from the ambient shell (vendor.env) and never HMAC.
    install_test_keypair(monkeypatch)


def test_generate_and_verify_pro_license() -> None:
    key = generate_license_key(ProductTier.PRO)
    assert verify_license(key) == ProductTier.PRO


def test_tier_manager_prefers_license_key(monkeypatch) -> None:
    key = generate_license_key(ProductTier.ENTERPRISE)
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", key)
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    assert TierManager.from_env().tier == ProductTier.ENTERPRISE


def test_invalid_license_returns_none() -> None:
    assert verify_license("not-a-valid-key") is None


def test_enforce_production_deploy_allows_missing_secret(monkeypatch) -> None:
    """Customer packs verify Ed25519 keys with the embedded public key — no SECRET needed."""
    monkeypatch.setenv("DOCKING_PRO_USE_PREBUILT", "true")
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)
    from docking_pro.licensing.license_manager import enforce_production_deploy

    enforce_production_deploy()


def test_enforce_production_deploy_rejects_any_license_secret(monkeypatch) -> None:
    """BETA-SEC-001: any LICENSE_SECRET on customer deploy enables HMAC forgery."""
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_SECRET", "unique-customer-secret-hex")
    from docking_pro.licensing.license_manager import enforce_production_deploy

    with pytest.raises(RuntimeError, match="DOCKING_PRO_LICENSE_SECRET"):
        enforce_production_deploy()


def test_enforce_production_deploy_rejects_hardcoded_default_secret(monkeypatch) -> None:
    """P4-002 / BETA-SEC-001: boot must fail if HMAC secret is present at all."""
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_SECRET", "docking-pro-dev-secret")
    from docking_pro.licensing.license_manager import enforce_production_deploy

    with pytest.raises(RuntimeError, match="DOCKING_PRO_LICENSE_SECRET"):
        enforce_production_deploy()


def test_ed25519_generate_and_verify_without_hmac_secret(monkeypatch) -> None:
    """BETA-SEC-001: vendor private key signs; customers verify with public key only."""
    install_test_keypair(monkeypatch)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    key = generate_license_key(ProductTier.ENTERPRISE)
    assert verify_license(key) == ProductTier.ENTERPRISE
    # Public-key verify must not accept a forged/garbage key.
    assert verify_license("not-a-valid-key") is None


def test_academic_boot_ignores_invalid_license_key(monkeypatch) -> None:
    """P4-003: an invalid/expired license key must not block Academic-tier startup."""
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", "not-a-valid-key")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)
    from docking_pro.licensing.license_manager import enforce_production_deploy

    enforce_production_deploy()


def test_academic_boot_ignores_expired_license_key(monkeypatch) -> None:
    """P4-003: an expired license key must not block Academic-tier startup."""
    expired_key = generate_license_key(ProductTier.PRO, expiry="2000-01-01")
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", expired_key)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)
    from docking_pro.licensing.license_manager import enforce_production_deploy

    enforce_production_deploy()


def _old_style_hmac_key(tier: str, secret: str = "docking-pro-dev-secret") -> str:
    """Mint a key the way the removed HMAC path did, with the secret that shipped in src/."""
    import base64
    import hashlib
    import hmac

    payload = f"{tier}:2099-12-31"
    sig = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()[:32]
    return base64.urlsafe_b64encode(f"{payload}:{sig}".encode()).decode("ascii")


@pytest.mark.parametrize("deploy", ["", "customer"])
def test_customer_minted_hmac_key_is_refused_everywhere(monkeypatch, deploy) -> None:
    """The bypass this PR closes: anyone could mint an HMAC key with the default
    secret that shipped inside src/. Refused in development as well as in a
    customer deploy, and whatever DOCKING_PRO_LICENSE_SECRET says."""
    from docking_pro.licensing import license_manager as lm

    assert not hasattr(lm, "_DEFAULT_LICENSE_SECRET")
    assert not hasattr(lm, "_verify_hmac")
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", deploy)
    for secret in ("docking-pro-dev-secret", "forge-me"):
        monkeypatch.setenv("DOCKING_PRO_LICENSE_SECRET", secret)
        key = _old_style_hmac_key("enterprise", secret)
        assert verify_license(key) is None
        assert lm.diagnose_license_key(key)[:2] == (None, "legacy_rejected")
        monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", key)
        monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
        assert TierManager.resolve_tier() is ProductTier.ACADEMIC


def test_generate_license_key_has_no_hmac_fallback(monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)
    monkeypatch.setenv("DOCKING_PRO_LICENSE_SECRET", "a-long-non-default-secret")
    with pytest.raises(RuntimeError, match="DOCKING_PRO_LICENSE_PRIVATE_KEY"):
        generate_license_key(ProductTier.PRO)


@pytest.mark.parametrize("tier", ["pro", "biotech", "premium", "enterprise"])
def test_env_tier_alone_grants_nothing_in_a_dev_tree(monkeypatch, no_development_licence, tier) -> None:
    """Requirement 1: no key means Academic, always - dev tree included."""
    from docking_pro.licensing.license_manager import is_production_deploy

    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_USE_PREBUILT", raising=False)
    monkeypatch.setenv("DOCKING_PRO_TIER", tier)
    assert is_production_deploy() is False
    assert TierManager.resolve_tier() is ProductTier.ACADEMIC


def test_out_of_maintenance_key_keeps_its_tier(monkeypatch) -> None:
    """Perpetual licence: the date ends the update window, never the tier."""
    from docking_pro.licensing import license_manager as lm

    key = generate_license_key(ProductTier.ENTERPRISE, expiry="2001-01-01")
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", key)
    assert verify_license(key) is ProductTier.ENTERPRISE
    assert TierManager.resolve_tier() is ProductTier.ENTERPRISE
    assert lm.diagnose_license_key(key) == (ProductTier.ENTERPRISE, "maintenance_expired", "2001-01-01")
    assert lm.maintenance_window_expired(key) is True
    assert lm.license_maintenance_expiry(key) == "2001-01-01"


def test_edited_key_is_refused(monkeypatch) -> None:
    """Changing the tier or the date inside a signed key breaks its signature."""
    import base64

    from docking_pro.licensing import license_manager as lm

    key = generate_license_key(ProductTier.PRO, expiry="2027-01-01")
    raw = lm._b64decode(key).decode()
    for edited in (raw.replace(":pro:", ":enterprise:"), raw.replace("2027-01-01", "2099-12-31")):
        forged = base64.urlsafe_b64encode(edited.encode()).decode().rstrip("=")
        assert verify_license(forged) is None
        assert lm.diagnose_license_key(forged)[1] == "bad_signature"


def test_development_issuer_refuses_to_arm_from_shipped_code() -> None:
    """Only code outside the docking_pro package (tests/) may arm the issuer."""
    from docking_pro.licensing import license_manager as lm

    shipped = {"__name__": "docking_pro.api.server"}
    with pytest.raises(RuntimeError, match="refuses to arm"):
        exec(
            "from docking_pro.licensing.license_manager import arm_development_licence_issuer\n"
            "arm_development_licence_issuer(lambda t: '', 'AAAA')",
            shipped,
        )
    assert lm.development_licence_issuer_armed() is True  # the session's own, untouched


def test_development_issuer_issues_nothing_in_a_customer_deploy(monkeypatch) -> None:
    """Deny-only: an issuer armed inside a customer pack still yields Academic."""
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    assert TierManager.resolve_tier() is ProductTier.ENTERPRISE  # dev tree, issuer armed
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    assert TierManager.resolve_tier() is ProductTier.ACADEMIC


def test_development_key_does_not_verify_once_disarmed(monkeypatch) -> None:
    """A key the issuer minted is worthless outside the process that armed it."""
    from docking_pro.licensing import license_manager as lm

    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    minted = lm._installed_license_key()
    assert verify_license(minted) is ProductTier.ENTERPRISE
    assert lm.licence_provenance() == "development"
    saved = (lm._DEV_LICENSE_ISSUER, lm._DEV_LICENSE_PUBLIC_KEY_B64)
    lm.disarm_development_licence_issuer()
    try:
        assert verify_license(minted) is None
        assert lm.licence_provenance() == "none"
    finally:
        lm._DEV_LICENSE_ISSUER, lm._DEV_LICENSE_PUBLIC_KEY_B64 = saved


def test_vendor_signed_key_reports_vendor_provenance(monkeypatch) -> None:
    from docking_pro.licensing import license_manager as lm

    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", generate_license_key(ProductTier.PRO))
    assert lm.licence_provenance() == "vendor"
    assert lm.development_licence_marking() is None


def _bake_marker(monkeypatch, directory, value: str = "customer"):
    """Put the build marker where the fixed lookup finds it (10#5).

    The marker is no longer read through ``get_project_root()``/``DOCKING_PRO_ROOT``
    — that was the bypass — so these tests point the fixed lookup at a temporary
    copy instead of moving the project root.
    """
    from docking_pro.licensing import license_manager

    marker = Path(directory) / ".docking_pro_build_mode"
    marker.write_text(f"{value}\n", encoding="utf-8")
    monkeypatch.setattr(license_manager, "_build_mode_marker_paths", lambda: (marker,))
    return marker


def test_is_production_deploy_true_via_baked_build_marker(monkeypatch, tmp_path) -> None:
    """H-06: the build-time image marker must be authoritative regardless of
    runtime env vars, since docker-compose.customer.yml / .env are plain text
    files a customer can edit or delete lines from."""
    from docking_pro.licensing.license_manager import is_production_deploy
    from docking_pro.paths import clear_paths_cache

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_USE_PREBUILT", raising=False)
    clear_paths_cache()
    try:
        _bake_marker(monkeypatch, tmp_path)
        assert is_production_deploy() is True
    finally:
        clear_paths_cache()


def test_is_production_deploy_false_when_marker_missing_and_no_env(monkeypatch, tmp_path) -> None:
    """Dev/CI images never bake the marker, so the legacy env-var honor
    system must remain the sole gate for them (no behavior change)."""
    from docking_pro.licensing.license_manager import is_production_deploy
    from docking_pro.paths import clear_paths_cache

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_USE_PREBUILT", raising=False)
    clear_paths_cache()
    try:
        assert is_production_deploy() is False
    finally:
        clear_paths_cache()


def test_is_production_deploy_ignores_marker_with_dev_value(monkeypatch, tmp_path) -> None:
    """A marker baked with the default dev value must not be treated as a
    customer build."""
    from docking_pro.licensing.license_manager import is_production_deploy
    from docking_pro.paths import clear_paths_cache

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_USE_PREBUILT", raising=False)
    clear_paths_cache()
    try:
        _bake_marker(monkeypatch, tmp_path, "dev")
        assert is_production_deploy() is False
    finally:
        clear_paths_cache()


def test_customer_editing_compose_file_cannot_bypass_baked_marker(monkeypatch, tmp_path) -> None:
    """H-06 regression: even if the customer sets DOCKING_PRO_TIER directly
    (as if they deleted the DOCKING_PRO_DEPLOY=customer line from their
    docker-compose.customer.yml), a genuine customer build still enforces
    production licensing via the baked marker, so an unlicensed tier claim
    is rejected instead of silently granted."""
    from docking_pro.licensing.license_manager import ProductionDeployError, enforce_production_deploy
    from docking_pro.paths import clear_paths_cache

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_USE_PREBUILT", raising=False)
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    clear_paths_cache()
    try:
        _bake_marker(monkeypatch, tmp_path)
        with pytest.raises(ProductionDeployError):
            enforce_production_deploy()
    finally:
        clear_paths_cache()


def test_baked_marker_forces_academic_despite_env_tier_claim(monkeypatch, tmp_path) -> None:
    """H-06 end-to-end: with the customer marker baked in, setting
    DOCKING_PRO_TIER=enterprise directly (simulating a customer who deleted
    the DOCKING_PRO_DEPLOY=customer line from their compose file) must still
    resolve to Academic, since resolve_tier() forces Academic under
    is_production_deploy() unless a verified license key is present."""
    from docking_pro.paths import clear_paths_cache

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_USE_PREBUILT", raising=False)
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    clear_paths_cache()
    try:
        _bake_marker(monkeypatch, tmp_path)
        assert TierManager.from_env().tier == ProductTier.ACADEMIC
    finally:
        clear_paths_cache()


def test_prebuilt_without_deploy_cannot_grant_pro_without_key(monkeypatch) -> None:
    """P4-001: DOCKING_PRO_USE_PREBUILT alone must not grant paid tiers without a license."""
    monkeypatch.setenv("DOCKING_PRO_USE_PREBUILT", "true")
    monkeypatch.delenv("DOCKING_PRO_DEPLOY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    assert TierManager.resolve_tier() == ProductTier.ACADEMIC


def test_force_downgrade_allows_academic_boot_with_stale_pro_key(monkeypatch) -> None:
    """P4-004: customers can self-downgrade while keeping the key via DOCKING_PRO_FORCE_DOWNGRADE."""
    install_test_keypair(monkeypatch)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    key = generate_license_key(ProductTier.PRO)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", key)
    monkeypatch.setenv("DOCKING_PRO_FORCE_DOWNGRADE", "1")
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)
    from docking_pro.licensing.license_manager import enforce_production_deploy

    enforce_production_deploy()
    assert TierManager.from_env().tier == ProductTier.ACADEMIC


def test_customer_deploy_pro_tier_requires_valid_license(monkeypatch) -> None:
    """P4-001/P4-003: Pro tier in a customer deploy still requires a verified license."""
    from docking_pro.licensing.license_manager import ProductionDeployError, enforce_production_deploy

    install_test_keypair(monkeypatch)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", "not-a-valid-key")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)
    with pytest.raises(ProductionDeployError, match="invalid"):
        enforce_production_deploy()

    install_test_keypair(monkeypatch)
    valid_key = generate_license_key(ProductTier.PRO)
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", valid_key)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)
    enforce_production_deploy()
    assert TierManager.from_env().tier == ProductTier.PRO


def test_enforce_production_deploy_requires_sso_cookie_secret(monkeypatch) -> None:
    """N-007: Enterprise + SSO in production requires a strong cookie secret."""
    from docking_pro.licensing.license_manager import ProductionDeployError, enforce_production_deploy

    install_test_keypair(monkeypatch)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    key = generate_license_key(ProductTier.ENTERPRISE)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", key)
    monkeypatch.setenv("DOCKING_PRO_AUDIT_HMAC_KEY", "a" * 64)
    monkeypatch.setenv("DOCKING_PRO_SSO_ENABLED", "1")
    monkeypatch.delenv("DOCKING_PRO_SSO_COOKIE_SECRET", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)

    with pytest.raises(ProductionDeployError, match="DOCKING_PRO_SSO_COOKIE_SECRET"):
        enforce_production_deploy()

    monkeypatch.setenv("DOCKING_PRO_SSO_COOKIE_SECRET", "x" * 32)
    with pytest.raises(ProductionDeployError, match="identity provider|CLIENT_ID"):
        enforce_production_deploy()

    monkeypatch.setenv("DOCKING_PRO_SSO_PROVIDER", "okta")
    monkeypatch.setenv("DOCKING_PRO_SSO_OKTA_CLIENT_ID", "okta-client")
    monkeypatch.setenv("DOCKING_PRO_SSO_OKTA_CLIENT_SECRET", "okta-secret")
    monkeypatch.setenv(
        "DOCKING_PRO_SSO_OKTA_SERVER_METADATA_URL",
        "https://example.okta.com/.well-known/openid-configuration",
    )
    enforce_production_deploy()


def test_enforce_production_deploy_requires_webhook_secret_when_url_set(monkeypatch) -> None:
    """N-008: Enterprise production with webhook URL must require signing secret."""
    from docking_pro.licensing.license_manager import ProductionDeployError, enforce_production_deploy

    install_test_keypair(monkeypatch)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    key = generate_license_key(ProductTier.ENTERPRISE)
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", key)
    monkeypatch.setenv("DOCKING_PRO_AUDIT_HMAC_KEY", "a" * 64)
    monkeypatch.setenv("DOCKING_PRO_WEBHOOK_URL", "https://hooks.example.com/hook")
    monkeypatch.delenv("DOCKING_PRO_WEBHOOK_SECRET", raising=False)
    monkeypatch.delenv("DOCKING_PRO_SSO_ENABLED", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)

    with pytest.raises(ProductionDeployError, match="DOCKING_PRO_WEBHOOK_SECRET"):
        enforce_production_deploy()

    monkeypatch.setenv("DOCKING_PRO_WEBHOOK_SECRET", "unit-test-webhook-secret")
    enforce_production_deploy()

def test_enforce_production_deploy_rejects_license_private_key(monkeypatch) -> None:
    """Customer packs must not carry the Ed25519 signing private key."""
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    install_test_keypair(monkeypatch)
    from docking_pro.licensing.license_manager import ProductionDeployError, enforce_production_deploy

    with pytest.raises(ProductionDeployError, match="DOCKING_PRO_LICENSE_PRIVATE_KEY"):
        enforce_production_deploy()


def test_exports_on_the_development_path_are_marked(monkeypatch) -> None:
    """Requirement 4: an export made under a development key says so."""
    from docking_pro.export.report_export import build_run_caveats, has_run_caveats, run_caveats_lines

    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    caveats = build_run_caveats(None)
    assert has_run_caveats(caveats)
    assert run_caveats_lines(caveats)[0].startswith("DEVELOPMENT LICENCE")

    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", generate_license_key(ProductTier.ENTERPRISE))
    caveats = build_run_caveats(None)
    assert caveats["licence_marking"] is None and not has_run_caveats(caveats)


def test_dev_launcher_lives_outside_the_shipped_tree() -> None:
    """The interactive dev path is reachable only from tests/, which no image copies."""
    root = Path(__file__).resolve().parents[1]
    assert (root / "tests" / "dev_licensed_run.py").is_file()
    dockerfiles = [p for p in root.glob("Dockerfile*") if p.is_file()]
    assert dockerfiles
    for dockerfile in dockerfiles:
        text = dockerfile.read_text(encoding="utf-8")
        assert "COPY tests" not in text and "COPY . " not in text, dockerfile.name
    ignored = (root / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert "tests/" in [line.strip() for line in ignored]


def _src_root() -> Path:
    return Path(__file__).resolve().parents[1] / "src" / "docking_pro"


def test_development_issuer_is_not_armed_by_default_whatever_the_environment(tmp_path) -> None:
    """MASTER 2's condition 1: arming requires executing code. A fresh interpreter
    with every licence- and deploy-shaped variable set, a config tree and a stray
    manifest on disk, and no explicit call, has no issuer and no paid tier."""
    import json
    import subprocess
    import sys

    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "default.yaml").write_text("tier: enterprise\ndevelopment_licence: true\n", encoding="utf-8")
    (tmp_path / "latest.json").write_text(json.dumps({"development_licence_issuer": True}), encoding="utf-8")
    env = {
        k: v for k, v in os.environ.items()
        if not k.startswith("DOCKING_PRO_") and k not in {"PYTEST_CURRENT_TEST", "PYTEST_ADDOPTS"}
    }
    env.update(
        {
            "DOCKING_PRO_ROOT": str(tmp_path),
            "DOCKING_PRO_TIER": "enterprise",
            "DOCKING_PRO_DEV_LICENCE": "1",
            "DOCKING_PRO_DEVELOPMENT_LICENCE": "1",
            "DOCKING_PRO_TEST_LICENSE": "1",
            "DOCKING_PRO_LICENSE_SECRET": "docking-pro-dev-secret",
            "DOCKING_PRO_DEPLOY": "",
        }
    )
    code = (
        "import docking_pro.licensing.license_manager as lm\n"
        "from docking_pro.licensing.tier_manager import TierManager\n"
        "lm._build_mode_marker_paths = lambda: ()\n"
        "print(lm.development_licence_issuer_armed(), TierManager.resolve_tier().value, lm.licence_provenance())\n"
    )
    code = f"import sys; sys.path.insert(0, {str(_src_root().parent)!r})\n" + code
    out = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    assert out.stdout.split() == ["False", "academic", "none"]


def test_issuer_state_is_written_only_by_the_arming_functions() -> None:
    """No other code in the package can set the issuer, so no env var, config file,
    manifest field or route handler can reach it without executing code that calls
    ``arm_development_licence_issuer`` - and nothing in ``src/`` calls it."""
    import ast

    lm_path = _src_root() / "licensing" / "license_manager.py"
    tree = ast.parse(lm_path.read_text(encoding="utf-8"))
    writers = set()
    for fn in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
        for node in ast.walk(fn):
            if isinstance(node, ast.Global) and {"_DEV_LICENSE_ISSUER", "_DEV_LICENSE_PUBLIC_KEY_B64"} & set(node.names):
                writers.add(fn.name)
    assert writers == {"arm_development_licence_issuer", "disarm_development_licence_issuer"}

    names = {"arm_development_licence_issuer", "_DEV_LICENSE_ISSUER", "_DEV_LICENSE_PUBLIC_KEY_B64"}
    for path in _src_root().rglob("*.py"):
        if path == lm_path:
            continue
        # Code, not prose: a docstring may name the function, a call may not.
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Name):
                ident = node.id
            elif isinstance(node, ast.Attribute):
                ident = node.attr
            elif isinstance(node, ast.alias):
                ident = node.name
            else:
                continue
            assert ident not in names, f"{path.relative_to(_src_root())} references {ident}"


def test_issuer_is_not_reachable_from_any_api_route() -> None:
    """MASTER 2's condition 2. No module that defines a route imports or calls the
    arming function (checked above for all of src/), and no route's handler is it."""
    import ast

    route_modules = []
    for path in _src_root().rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if "APIRouter(" in text or "FastAPI(" in text or ".add_api_route(" in text:
            route_modules.append(path)
            tree = ast.parse(text)
            for node in ast.walk(tree):
                if isinstance(node, ast.Name | ast.Attribute | ast.alias):
                    ident = node.id if isinstance(node, ast.Name) else (
                        node.attr if isinstance(node, ast.Attribute) else node.name
                    )
                    assert "development_licence_issuer" not in ident or ident == "development_licence_issuer_armed", (
                        f"{path.name} reaches {ident}"
                    )
    assert route_modules, "found no route modules to check - the scan is broken"


def test_the_shipped_source_no_longer_carries_the_signing_secret() -> None:
    """Carried over from the parallel implementation: the string itself is gone."""
    from docking_pro.licensing import license_manager as lm

    assert "docking-pro-dev-secret" not in Path(lm.__file__).read_text(encoding="utf-8")


def test_an_explicit_key_always_beats_the_issuer(monkeypatch) -> None:
    """A test (or developer) that installs a real key is never second-guessed."""
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", generate_license_key(ProductTier.PRO))
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    assert TierManager.resolve_tier() is ProductTier.PRO


def test_an_issuer_that_throws_does_not_take_the_process_down(monkeypatch) -> None:
    from docking_pro.licensing import license_manager as lm

    def broken(_tier):
        raise RuntimeError("boom")

    saved = (lm._DEV_LICENSE_ISSUER, lm._DEV_LICENSE_PUBLIC_KEY_B64)
    lm.arm_development_licence_issuer(broken, "AAAA")
    try:
        monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
        monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
        assert TierManager.resolve_tier() is ProductTier.ACADEMIC
    finally:
        lm._DEV_LICENSE_ISSUER, lm._DEV_LICENSE_PUBLIC_KEY_B64 = saved


def test_tier_refusals_point_at_a_signed_key_not_the_env_var() -> None:
    """DOCKING_PRO_TIER grants nothing now, so a refusal must not offer it as the fix.

    ``pipeline/`` still carries the old hint (dry_run.py, prep_policy.py): those
    files are edited only on Opus 5, so they are a follow-up, and excluded here.
    """
    import re

    from docking_pro.licensing.tier_manager import get_tier_manager

    root = Path(__file__).resolve().parents[1] / "src" / "docking_pro"
    stale = re.compile(r"(set |\()DOCKING_PRO_TIER=(pro|enterprise)")
    hits = [
        f"{path.relative_to(root)}:{n}"
        for path in root.rglob("*.py")
        if "pipeline" not in path.relative_to(root).parts[:1]
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if stale.search(line) and not line.lstrip().startswith("#")
    ]
    assert hits == []
    from docking_pro.licensing.tier_manager import PRO_ACTIVATION_HINT

    with pytest.raises(PermissionError) as refused:
        get_tier_manager().require_pro("Test feature")
    assert str(refused.value) == f"Test feature requires Pro tier. {PRO_ACTIVATION_HINT}"
    assert "DOCKING_PRO_LICENSE_KEY" in PRO_ACTIVATION_HINT

    # Every non-pipeline refusal names the one constant, so the wording cannot drift.
    for rel in ("licensing/tier_manager.py", "benchmark/pipeline.py",
                "library_presets/loader.py", "validation/screening_power.py"):
        assert "PRO_ACTIVATION_HINT" in (root / rel).read_text(encoding="utf-8"), rel


def test_dev_launcher_will_not_hand_the_server_to_a_spawned_reloader(monkeypatch) -> None:
    """The issuer is this process's state; uvicorn's reloader spawns a child without it."""
    import importlib.util
    import runpy

    path = Path(__file__).resolve().parent / "dev_licensed_run.py"
    spec = importlib.util.spec_from_file_location("dev_licensed_run_under_test", path)
    launcher = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(launcher)

    monkeypatch.setenv("DOCKING_PRO_USE_PREBUILT", "false")
    assert launcher.main(["pro", "-m", "docking_pro.api.server"]) == 2

    ran = []
    monkeypatch.setattr(runpy, "run_module", lambda module, **_k: ran.append((module, os.environ["DOCKING_PRO_API_RELOAD"])))
    monkeypatch.setenv("DOCKING_PRO_USE_PREBUILT", "true")
    monkeypatch.setenv("DOCKING_PRO_API_RELOAD", "1")
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    assert launcher.main(["pro", "-m", "docking_pro.api.server"]) == 0
    assert ran == [("docking_pro.api.server", "0")]


def test_switch_tier_dev_mode_no_longer_copies_the_hmac_secret_and_warns_without_a_key() -> None:
    script = (Path(__file__).resolve().parents[1] / "scripts" / "switch-tier.sh").read_text(encoding="utf-8")
    assert "LICENSE_SECRET" not in script
    assert "grants nothing on its own" in script
    assert "Enterprise features unlocked" not in script


def test_the_pipeline_copy_of_the_hint_says_exactly_the_same() -> None:
    """Two definitions until the one-line follow-up; one wording meanwhile."""
    from docking_pro.licensing.tier_manager import PRO_ACTIVATION_HINT
    from docking_pro.pipeline.prep_policy import PRO_ACTIVATION_HINT as PIPELINE_HINT

    assert PIPELINE_HINT == PRO_ACTIVATION_HINT


def test_env_example_does_not_offer_the_deleted_hmac_secret() -> None:
    """``.env.example`` ships inside every customer pack, so a line it offers is a
    line a customer may paste into a live ``.env``.

    ``DOCKING_PRO_LICENSE_SECRET`` no longer selects a key format — the HMAC path
    is gone — and setting it in a customer deploy raises ``ProductionDeployError``
    from :func:`docking_pro.licensing.license_manager.enforce_production_deploy`.
    As #172 merged it, the file still offered a commented
    ``DOCKING_PRO_LICENSE_SECRET=change-me-to-a-long-random-string`` under a
    "Legacy HMAC (tests / older installs only)" heading, three lines after telling
    the reader not to set it in a customer ``.env``. Following the file's own
    suggestion stopped the install from booting.
    """
    root = Path(__file__).resolve().parents[1]
    text = (root / ".env.example").read_text(encoding="utf-8")
    # Control: this is the real file and the pattern can match an assignment in it.
    assert re.search(r"^#?\s*DOCKING_PRO_LICENSE_KEY\s*=", text, re.M), (
        ".env.example does not look like the shipped example file"
    )
    offered = [
        line
        for line in text.splitlines()
        if re.match(r"^#?\s*DOCKING_PRO_LICENSE_SECRET\s*=", line)
    ]
    assert not offered, f".env.example offers a variable that breaks boot: {offered}"
