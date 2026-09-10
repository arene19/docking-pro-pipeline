"""Browser OAuth routes for React SPA SSO."""

from __future__ import annotations

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture(autouse=True)
def _reset_path_caches():
    yield
    try:
        from docking_pro.api import server

        server._reset_job_runtime()
    except Exception:
        pass


def test_oauth_login_forbidden_when_sso_inactive(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_UI", "streamlit")
    monkeypatch.delenv("DOCKING_PRO_SSO_ENABLED", raising=False)
    monkeypatch.delenv("DOCKING_PRO_API_REQUIRE_KEY", raising=False)
    from docking_pro.api import server

    server._reset_job_runtime()
    client = TestClient(server.create_app())
    resp = client.get("/oauth/login?provider=google", follow_redirects=False)
    assert resp.status_code == 403
    assert "SSO" in (resp.json().get("detail") or "")


def test_oauth_callback_forbidden_when_sso_inactive(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_UI", "streamlit")
    monkeypatch.delenv("DOCKING_PRO_SSO_ENABLED", raising=False)
    from docking_pro.api import server

    server._reset_job_runtime()
    client = TestClient(server.create_app())
    resp = client.get("/oauth/callback?code=x&state=y", follow_redirects=False)
    assert resp.status_code == 403


def test_browser_redirect_uri_default(monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_SSO_BROWSER_REDIRECT_URI", raising=False)
    from docking_pro.api.oauth_browser import browser_redirect_uri

    assert browser_redirect_uri() == "http://127.0.0.1:8000/oauth/callback"


def test_browser_redirect_uri_override(monkeypatch) -> None:
    monkeypatch.setenv(
        "DOCKING_PRO_SSO_BROWSER_REDIRECT_URI",
        "https://arene.lab.example.com/oauth/callback",
    )
    from docking_pro.api.oauth_browser import browser_redirect_uri

    assert browser_redirect_uri() == "https://arene.lab.example.com/oauth/callback"
