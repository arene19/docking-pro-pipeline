"""Plan + generate publication-figure API for the guided Pro path."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

import pytest


@pytest.fixture()
def pub_client(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-pub-key")

    from docking_pro.api.error_handlers import register_error_handlers
    from docking_pro.api.workspace_routes import create_workspace_router
    from docking_pro.paths import clear_paths_cache, set_active_station

    set_active_station(None)
    clear_paths_cache()
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(create_workspace_router())
    yield TestClient(app), tmp_path
    set_active_station(None)
    clear_paths_cache()


def _create_station(client: TestClient) -> tuple[str, dict[str, str]]:
    headers = {"X-API-Key": "test-pub-key"}
    created = client.post(
        "/stations",
        json={"name": "Figures", "description": ""},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    return created.json()["id"], headers


def test_publication_figures_plan_lists_waiting_items_before_dock(pub_client) -> None:
    client, _root = pub_client
    station_id, headers = _create_station(client)
    response = client.get(
        f"/stations/{station_id}/results/publication-figures/plan",
        headers=headers,
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["ok"] is True
    by_id = {item["id"]: item for item in payload["items"]}
    assert by_id["cnn_heatmap"]["ready"] is False
    assert "GNINA" in by_id["cnn_heatmap"]["reason"]
    assert by_id["plip_fingerprint"]["ready"] is False
    assert payload["ready_count"] == 0


def test_publication_figures_plan_forbidden_on_academic(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    monkeypatch.setenv("DOCKING_PRO_FORCE_DOWNGRADE", "1")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-pub-key")

    from docking_pro.api.error_handlers import register_error_handlers
    from docking_pro.api.workspace_routes import create_workspace_router
    from docking_pro.paths import clear_paths_cache, set_active_station

    set_active_station(None)
    clear_paths_cache()
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(create_workspace_router())
    client = TestClient(app)
    headers = {"X-API-Key": "test-pub-key"}
    created = client.post("/stations", json={"name": "Academic", "description": ""}, headers=headers)
    assert created.status_code == 201, created.text
    station_id = created.json()["id"]
    response = client.get(
        f"/stations/{station_id}/results/publication-figures/plan",
        headers=headers,
    )
    assert response.status_code == 403
    set_active_station(None)
    clear_paths_cache()
