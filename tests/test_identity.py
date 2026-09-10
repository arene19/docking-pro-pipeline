"""Tests for the cross-process SSO identity transport (docking_pro.identity)."""

from __future__ import annotations

from docking_pro.identity import authenticated_user_from_env, resolve_run_user


def test_authenticated_user_from_env_absent_by_default(monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_SSO_AUTHENTICATED_USER", raising=False)
    assert authenticated_user_from_env() is None


def test_authenticated_user_from_env_present(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_SSO_AUTHENTICATED_USER", "alice@example.com")
    assert authenticated_user_from_env() == "alice@example.com"


def test_authenticated_user_from_env_blank_is_none(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_SSO_AUTHENTICATED_USER", "   ")
    assert authenticated_user_from_env() is None


def test_resolve_run_user_prefers_authenticated(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_SSO_AUTHENTICATED_USER", "alice@example.com")
    monkeypatch.setenv("DOCKING_PRO_USER", "local-hint")
    assert resolve_run_user() == "alice@example.com"


def test_resolve_run_user_falls_back_to_legacy_var(monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_SSO_AUTHENTICATED_USER", raising=False)
    monkeypatch.setenv("DOCKING_PRO_USER", "bench-user")
    assert resolve_run_user() == "bench-user"


def test_resolve_run_user_defaults_to_local(monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_SSO_AUTHENTICATED_USER", raising=False)
    monkeypatch.delenv("DOCKING_PRO_USER", raising=False)
    assert resolve_run_user() == "local"


def test_enterprise_unauthenticated_attribution_warnings(monkeypatch) -> None:
    from docking_pro.identity import enterprise_unauthenticated_attribution_warnings

    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.delenv("DOCKING_PRO_SSO_ENABLED", raising=False)
    warnings = enterprise_unauthenticated_attribution_warnings()
    assert len(warnings) == 1
    assert "DOCKING_PRO_USER" in warnings[0]


def test_enterprise_unauthenticated_attribution_warnings_suppressed_with_sso(monkeypatch) -> None:
    from docking_pro.identity import enterprise_unauthenticated_attribution_warnings

    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_SSO_ENABLED", "1")
    assert enterprise_unauthenticated_attribution_warnings() == []
