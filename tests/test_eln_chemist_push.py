"""Chemist Results → Benchling preview/push (real run; not Admin dry-run)."""

from __future__ import annotations

from license_test_keys import install_test_keypair

import csv
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from docking_pro.integrations.eln.base import ElnConnector, ElnPushResult
from docking_pro.integrations.eln.config import ELN_ENABLED_ENV
from docking_pro.integrations.eln.dispatch import register_connector


HEADERS = {"X-API-Key": "test-workspace-key"}


def _enable_enterprise(monkeypatch) -> None:
    """Enterprise features require a signed key when customer/prebuilt env is set."""
    from docking_pro.licensing.license_manager import generate_license_key
    from docking_pro.licensing.tier_manager import ProductTier

    install_test_keypair(monkeypatch)
    monkeypatch.setenv(
        "DOCKING_PRO_LICENSE_KEY",
        generate_license_key(ProductTier.ENTERPRISE),
    )
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")


def _enable_pro(monkeypatch) -> None:
    from docking_pro.licensing.license_manager import generate_license_key
    from docking_pro.licensing.tier_manager import ProductTier

    install_test_keypair(monkeypatch)
    monkeypatch.setenv(
        "DOCKING_PRO_LICENSE_KEY",
        generate_license_key(ProductTier.PRO),
    )
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")


@pytest.fixture()
def enterprise_client(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    _enable_enterprise(monkeypatch)
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-workspace-key")
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    from docking_pro.api.workspace_routes import create_workspace_router

    app = FastAPI()
    app.include_router(create_workspace_router())
    return TestClient(app)


@pytest.fixture()
def pro_client(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    _enable_pro(monkeypatch)
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-workspace-key")
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    from docking_pro.api.workspace_routes import create_workspace_router

    app = FastAPI()
    app.include_router(create_workspace_router())
    return TestClient(app)


@pytest.fixture
def _isolate_eln_registry(monkeypatch):
    from docking_pro.integrations.eln import dispatch as eln_dispatch

    original = dict(eln_dispatch._CONNECTOR_REGISTRY)
    eln_dispatch._CONNECTOR_REGISTRY.clear()
    monkeypatch.setattr(eln_dispatch, "_ensure_connectors_loaded", lambda: None)
    yield
    eln_dispatch._CONNECTOR_REGISTRY.clear()
    eln_dispatch._CONNECTOR_REGISTRY.update(original)


def _make_station_with_run(client: TestClient, tmp_path: Path, *, status: str = "completed"):
    created = client.post(
        "/stations",
        json={"name": "Benchling Push", "description": "t"},
        headers=HEADERS,
    )
    assert created.status_code == 201, created.text
    station_id = created.json()["id"]
    run_id = "run_benchling_hits"
    run_dir = tmp_path / "workspaces" / station_id / "runs" / run_id
    poses = run_dir / "docked_poses" / "DEMO_TARGET"
    poses.mkdir(parents=True)
    (run_dir / "manifest.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "status": status,
                "project_name": "Medchem screen",
                "completed_at": "2026-07-13T12:00:00+00:00",
            }
        ),
        encoding="utf-8",
    )
    csv_path = poses / "DEMO_TARGET_screening_results.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh,
            fieldnames=[
                "ligand_name",
                "best_affinity",
                "target_name",
                "interactions_summary",
                "SMILES",
            ],
        )
        writer.writeheader()
        writer.writerow(
            {
                "ligand_name": "hit_a",
                "best_affinity": "-9.1",
                "target_name": "DEMO_TARGET",
                "interactions_summary": "H-bond A:217",
                "SMILES": "CCO",
            }
        )
        writer.writerow(
            {
                "ligand_name": "hit_b",
                "best_affinity": "-7.2",
                "target_name": "DEMO_TARGET",
                "interactions_summary": "",
                "SMILES": "CCN",
            }
        )
    return station_id, run_id


class _PushFake(ElnConnector):
    name = "benchling"

    def __init__(self, *, configured: bool = True) -> None:
        self._configured = configured
        self.pushed: list = []

    def is_configured(self) -> bool:
        return self._configured

    def push_hits(self, payload) -> ElnPushResult:
        self.pushed.append(payload)
        return ElnPushResult(ok=True, external_id="arslt_test123")


def test_results_capabilities_exposes_eln_on_enterprise(enterprise_client) -> None:
    created = enterprise_client.post(
        "/stations", json={"name": "Caps", "description": ""}, headers=HEADERS
    )
    station_id = created.json()["id"]
    res = enterprise_client.get(
        f"/stations/{station_id}/results/capabilities", headers=HEADERS
    )
    assert res.status_code == 200, res.text
    assert res.json()["features"]["eln_connectors"] is True


def test_preview_builds_from_screening_csv(
    enterprise_client, tmp_path, monkeypatch, _isolate_eln_registry
) -> None:
    monkeypatch.setenv(ELN_ENABLED_ENV, "benchling")
    fake = _PushFake(configured=True)
    register_connector("benchling", fake)
    station_id, run_id = _make_station_with_run(enterprise_client, tmp_path)

    res = enterprise_client.get(
        f"/stations/{station_id}/runs/{run_id}/eln/benchling/preview",
        headers=HEADERS,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["ready"] is True
    assert body["ligand_count"] == 2
    assert body["sample_ligands"][0]["ligand_name"] == "hit_a"
    assert body["sample_ligands"][0]["best_affinity"] == -9.1
    assert "H-bond" in (body["sample_ligands"][0]["interactions_summary"] or "")
    blob = json.dumps(body)
    assert "bl_" not in blob
    assert "API_KEY" not in blob
    assert "sk-" not in blob


def test_preview_not_ready_when_unconfigured(
    enterprise_client, tmp_path, monkeypatch, _isolate_eln_registry
) -> None:
    monkeypatch.setenv(ELN_ENABLED_ENV, "benchling")
    register_connector("benchling", _PushFake(configured=False))
    station_id, run_id = _make_station_with_run(enterprise_client, tmp_path)
    res = enterprise_client.get(
        f"/stations/{station_id}/runs/{run_id}/eln/benchling/preview",
        headers=HEADERS,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["ready"] is False
    assert "configured" in (body["disabled_reason"] or "").lower()


def test_push_requires_confirm(
    enterprise_client, tmp_path, monkeypatch, _isolate_eln_registry
) -> None:
    monkeypatch.setenv(ELN_ENABLED_ENV, "benchling")
    fake = _PushFake(configured=True)
    register_connector("benchling", fake)
    station_id, run_id = _make_station_with_run(enterprise_client, tmp_path)
    res = enterprise_client.post(
        f"/stations/{station_id}/runs/{run_id}/eln/benchling/push?confirm=false",
        headers=HEADERS,
    )
    assert res.status_code == 400
    assert "confirm" in res.json()["detail"].lower()
    assert fake.pushed == []


def test_push_succeeds_with_confirm(
    enterprise_client, tmp_path, monkeypatch, _isolate_eln_registry
) -> None:
    monkeypatch.setenv(ELN_ENABLED_ENV, "benchling")
    fake = _PushFake(configured=True)
    register_connector("benchling", fake)
    station_id, run_id = _make_station_with_run(enterprise_client, tmp_path)
    res = enterprise_client.post(
        f"/stations/{station_id}/runs/{run_id}/eln/benchling/push?confirm=true",
        headers=HEADERS,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["ok"] is True
    assert body["external_id"] == "arslt_test123"
    assert body["ligand_count"] == 2
    assert len(fake.pushed) == 1
    assert fake.pushed[0].run_id == run_id
    assert fake.pushed[0].ligands[0].ligand_name == "hit_a"

    manifest = json.loads(
        (tmp_path / "workspaces" / station_id / "runs" / run_id / "manifest.json").read_text(
            encoding="utf-8"
        )
    )
    assert manifest["eln_push"]["benchling"]["ok"] is True
    assert manifest["eln_push"]["benchling"]["external_id"] == "arslt_test123"


def test_push_audit_event_names_the_api_caller(
    enterprise_client, tmp_path, monkeypatch, _isolate_eln_registry
) -> None:
    """Review 04#10: the event recorded the server process, not who pushed."""
    from docking_pro.api import workspace_routes
    from docking_pro.api.auth import ApiCaller
    from docking_pro.licensing.rbac import Role

    monkeypatch.setenv(ELN_ENABLED_ENV, "benchling")
    register_connector("benchling", _PushFake(configured=True))
    station_id, run_id = _make_station_with_run(enterprise_client, tmp_path)
    caller = ApiCaller(
        email="chemist@example.com",
        role=Role.ADMIN,
        granted_station_ids=frozenset({station_id}),
        api_key=HEADERS["X-API-Key"],
    )
    monkeypatch.setattr(workspace_routes, "verify_and_resolve_api_caller", lambda _key: caller)
    users: list[str] = []
    monkeypatch.setattr(
        "docking_pro.compliance.audit_events.record_audit_event",
        lambda _event_type, user, _detail, *, user_source=None: users.append(user),
    )

    res = enterprise_client.post(
        f"/stations/{station_id}/runs/{run_id}/eln/benchling/push?confirm=true",
        headers=HEADERS,
    )

    assert res.status_code == 200, res.text
    assert users == ["chemist@example.com"]


def _run_manifest(tmp_path: Path, station_id: str, run_id: str) -> dict:
    path = tmp_path / "workspaces" / station_id / "runs" / run_id / "manifest.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_strict_audit_failure_still_records_the_push_on_the_manifest(
    enterprise_client, tmp_path, monkeypatch, _isolate_eln_registry
) -> None:
    """#164: the audit write ran before the manifest stamp, so under DOCKING_PRO_AUDIT_STRICT=1
    a push Benchling had already accepted answered 500 and left no external id on the run."""
    monkeypatch.setenv(ELN_ENABLED_ENV, "benchling")
    fake = _PushFake(configured=True)
    register_connector("benchling", fake)
    station_id, run_id = _make_station_with_run(enterprise_client, tmp_path)

    def _audit_down(*_args, **_kwargs):
        raise OSError("audit db down")

    monkeypatch.setenv("DOCKING_PRO_AUDIT_STRICT", "1")
    monkeypatch.setattr("docking_pro.compliance.audit_events.record_audit_event", _audit_down)
    strict_client = TestClient(enterprise_client.app, raise_server_exceptions=False)

    res = strict_client.post(
        f"/stations/{station_id}/runs/{run_id}/eln/benchling/push?confirm=true",
        headers=HEADERS,
    )

    # Strictness is not weakened: the failed audit write is still an error response...
    assert res.status_code == 500
    # ...but the push happened, so the manifest must say so, with its external id.
    assert len(fake.pushed) == 1
    stamp = _run_manifest(tmp_path, station_id, run_id)["eln_push"]["benchling"]
    assert (stamp["ok"], stamp["external_id"]) == (True, "arslt_test123")


def test_audit_failure_when_not_strict_is_still_a_clean_push(
    enterprise_client, tmp_path, monkeypatch, _isolate_eln_registry
) -> None:
    """Control for the test above: same failing audit write, STRICT off -> 200 and a stamp."""
    monkeypatch.setenv(ELN_ENABLED_ENV, "benchling")
    register_connector("benchling", _PushFake(configured=True))
    station_id, run_id = _make_station_with_run(enterprise_client, tmp_path)

    def _audit_down(*_args, **_kwargs):
        raise OSError("audit db down")

    monkeypatch.delenv("DOCKING_PRO_AUDIT_STRICT", raising=False)
    monkeypatch.setattr("docking_pro.compliance.audit_events.record_audit_event", _audit_down)

    res = enterprise_client.post(
        f"/stations/{station_id}/runs/{run_id}/eln/benchling/push?confirm=true",
        headers=HEADERS,
    )

    assert res.status_code == 200, res.text
    stamp = _run_manifest(tmp_path, station_id, run_id)["eln_push"]["benchling"]
    assert stamp["external_id"] == "arslt_test123"


def test_push_rejects_incomplete_run(
    enterprise_client, tmp_path, monkeypatch, _isolate_eln_registry
) -> None:
    monkeypatch.setenv(ELN_ENABLED_ENV, "benchling")
    fake = _PushFake(configured=True)
    register_connector("benchling", fake)
    station_id, run_id = _make_station_with_run(
        enterprise_client, tmp_path, status="running"
    )
    res = enterprise_client.post(
        f"/stations/{station_id}/runs/{run_id}/eln/benchling/push?confirm=true",
        headers=HEADERS,
    )
    assert res.status_code == 400
    assert "completed" in res.json()["detail"].lower()
    assert fake.pushed == []


def test_pro_tier_forbidden(pro_client, tmp_path) -> None:
    created = pro_client.post(
        "/stations", json={"name": "Pro Station", "description": ""}, headers=HEADERS
    )
    station_id = created.json()["id"]
    run_id = "run_x"
    run_dir = tmp_path / "workspaces" / station_id / "runs" / run_id
    run_dir.mkdir(parents=True)
    (run_dir / "manifest.json").write_text(
        json.dumps({"run_id": run_id, "status": "completed"}), encoding="utf-8"
    )
    preview = pro_client.get(
        f"/stations/{station_id}/runs/{run_id}/eln/benchling/preview",
        headers=HEADERS,
    )
    assert preview.status_code == 403
    push = pro_client.post(
        f"/stations/{station_id}/runs/{run_id}/eln/benchling/push?confirm=true",
        headers=HEADERS,
    )
    assert push.status_code == 403


def test_missing_config_clear_4xx(
    enterprise_client, tmp_path, monkeypatch, _isolate_eln_registry
) -> None:
    monkeypatch.delenv(ELN_ENABLED_ENV, raising=False)
    register_connector("benchling", _PushFake(configured=False))
    station_id, run_id = _make_station_with_run(enterprise_client, tmp_path)
    res = enterprise_client.post(
        f"/stations/{station_id}/runs/{run_id}/eln/benchling/push?confirm=true",
        headers=HEADERS,
    )
    assert res.status_code == 400
    detail = res.json()["detail"].lower()
    assert "enabled" in detail or "configured" in detail


def test_push_uses_real_connector_without_network(
    enterprise_client, tmp_path, monkeypatch, _isolate_eln_registry
) -> None:
    """Register real BenchlingConnector but mock requests — no live Benchling."""
    from unittest.mock import patch

    from docking_pro.integrations.eln.benchling import (
        BENCHLING_API_KEY_ENV,
        BENCHLING_BASE_URL_ENV,
        BENCHLING_SCHEMA_ID_ENV,
        BenchlingConnector,
    )

    monkeypatch.setenv(ELN_ENABLED_ENV, "benchling")
    monkeypatch.setenv(BENCHLING_BASE_URL_ENV, "https://example.benchling.com/api/v2")
    monkeypatch.setenv(BENCHLING_API_KEY_ENV, "bl_test_key")
    monkeypatch.setenv(BENCHLING_SCHEMA_ID_ENV, "assaysch_test")
    register_connector("benchling", BenchlingConnector())
    station_id, run_id = _make_station_with_run(enterprise_client, tmp_path)

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"assayResults": [{"id": "arslt_live_mock"}]}
    mock_resp.text = ""

    with patch(
        "docking_pro.integrations.eln.benchling.safe_post",
        return_value=mock_resp,
    ):
        res = enterprise_client.post(
            f"/stations/{station_id}/runs/{run_id}/eln/benchling/push?confirm=true",
            headers=HEADERS,
        )
    assert res.status_code == 200, res.text
    assert res.json()["external_id"] == "arslt_live_mock"
