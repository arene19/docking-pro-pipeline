"""API key requirement policy (React UI primary path)."""

from __future__ import annotations

import pytest


def test_api_key_required_when_ui_react_academic(monkeypatch) -> None:
    """BETA-API-002: React UI always requires an API key, including Academic."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.delenv("DOCKING_PRO_API_REQUIRE_KEY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    from docking_pro.api.auth import _api_key_required

    assert _api_key_required() is True


def test_api_key_optional_for_academic_streamlit_without_require_key(monkeypatch) -> None:
    """Streamlit-only Academic remains keyless unless REQUIRE_KEY is set."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_UI", "streamlit")
    monkeypatch.delenv("DOCKING_PRO_API_REQUIRE_KEY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    from docking_pro.api.auth import _api_key_required

    assert _api_key_required() is False


def test_api_key_required_for_academic_streamlit_when_require_key_set(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_UI", "streamlit")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "1")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    from docking_pro.api.auth import _api_key_required

    assert _api_key_required() is True


def test_academic_react_blocks_without_secret(monkeypatch) -> None:
    """Academic + React without DOCKING_PRO_API_KEY fails closed (503)."""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.delenv("DOCKING_PRO_API_REQUIRE_KEY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_API_KEY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    from docking_pro.api import server

    server._reset_job_runtime()
    client = TestClient(server.create_app())
    response = client.get("/health")
    assert response.status_code == 503
    assert "API key required" in response.json()["detail"]
