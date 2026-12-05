"""SAML→OIDC bridge readiness (no network; env-only)."""

from __future__ import annotations

import pytest

from docking_pro.identity_gov.saml_bridge import (
    assess_saml_bridge_readiness,
    checklist_markdown,
)
from docking_pro.licensing.tier_manager import TierManager

_COOKIE = "a" * 32


def _okta_happy_env(**overrides: str) -> dict[str, str]:
    base = {
        "DOCKING_PRO_SSO_ENABLED": "1",
        "DOCKING_PRO_SSO_PROVIDER": "okta",
        "DOCKING_PRO_SSO_REDIRECT_URI": "http://localhost:8501/oauth2callback",
        "DOCKING_PRO_SSO_COOKIE_SECRET": _COOKIE,
        "DOCKING_PRO_SSO_OKTA_CLIENT_ID": "cid",
        "DOCKING_PRO_SSO_OKTA_CLIENT_SECRET": "csecret",
        "DOCKING_PRO_SSO_OKTA_SERVER_METADATA_URL": (
            "https://dev-example.okta.com/.well-known/openid-configuration"
        ),
        "DOCKING_PRO_SSO_BOOTSTRAP_ADMINS": "admin@example.com",
    }
    base.update(overrides)
    return base


@pytest.fixture
def enterprise_metering(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")


def test_missing_cookie_secret_not_ready(enterprise_metering) -> None:
    env = _okta_happy_env()
    del env["DOCKING_PRO_SSO_COOKIE_SECRET"]
    status = assess_saml_bridge_readiness(env)
    assert status.cookie_secret_ok is False
    assert status.ready is False
    assert any("COOKIE_SECRET" in n for n in status.notes)


def test_short_cookie_secret_not_ready(enterprise_metering) -> None:
    status = assess_saml_bridge_readiness(
        _okta_happy_env(DOCKING_PRO_SSO_COOKIE_SECRET="too-short")
    )
    assert status.cookie_secret_ok is False
    assert status.ready is False


def test_missing_metadata_url_not_ready(enterprise_metering) -> None:
    env = _okta_happy_env()
    del env["DOCKING_PRO_SSO_OKTA_SERVER_METADATA_URL"]
    status = assess_saml_bridge_readiness(env)
    assert status.oidc_configured is False
    assert status.provider == "okta"
    assert status.ready is False
    assert any("SERVER_METADATA_URL" in n for n in status.notes)
    assert any("ACS" in n or "metadata" in n.lower() for n in status.notes)


def test_happy_path_ready(enterprise_metering) -> None:
    status = assess_saml_bridge_readiness(_okta_happy_env())
    assert status.provider == "okta"
    assert status.oidc_configured is True
    assert status.redirect_uri_ok is True
    assert status.cookie_secret_ok is True
    assert status.bootstrap_admins_ok is True
    assert status.ready is True


def test_checklist_gated_without_identity_metering(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    md = checklist_markdown(_okta_happy_env())
    assert "IDENTITY_METERING" in md or "Identity & metering" in md
    assert "[x]" not in md


def test_checklist_export_when_metering_enabled(enterprise_metering) -> None:
    md = checklist_markdown(_okta_happy_env())
    assert "SAML bridge readiness" in md
    assert "[x]" in md
    assert "OIDC client" in md
    assert "SAML SP" in md


def test_assess_accepts_explicit_tier_manager(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    tm = TierManager.from_env()
    status = assess_saml_bridge_readiness(_okta_happy_env(), tier_manager=tm)
    assert status.ready is True
