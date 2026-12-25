"""Export page consistency: run status, timezone, empty downloads, permissions, tier gates."""

from __future__ import annotations

import json
from io import BytesIO
from unittest.mock import patch

import pandas as pd
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from docking_pro.api.auth import ApiCaller
from docking_pro.licensing.rbac import Role

HEADERS = {"X-API-Key": "test-workspace-key"}
needs_rdkit = pytest.mark.skipif(
    __import__("importlib").util.find_spec("rdkit") is None,
    reason="rdkit required for master config I/O",
)


def _root(monkeypatch, tmp_path) -> None:
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_STATION", raising=False)
    set_active_station(None)
    get_project_root.cache_clear()
    clear_paths_cache()


def _manifest(root, run_id: str, status: str) -> None:
    run_dir = root / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "manifest.json").write_text(
        json.dumps({"run_id": run_id, "status": status}), encoding="utf-8"
    )


def _client(monkeypatch, tmp_path, tier: str) -> TestClient:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", tier)
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-workspace-key")
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    from docking_pro.api.error_handlers import register_error_handlers
    from docking_pro.api.workspace_routes import create_workspace_router

    app = FastAPI()
    # What server.create_app registers: without it a coded refusal from these
    # routes is an unhandled 500 rather than its own status and body.
    register_error_handlers(app)
    app.include_router(create_workspace_router())
    return TestClient(app)


def _station(client: TestClient, name: str) -> str:
    created = client.post("/stations", json={"name": name, "description": "t"}, headers=HEADERS)
    assert created.status_code == 201, created.text
    return created.json()["id"]


# --- Same run, same status, every comparable export --------------------------------


@pytest.mark.parametrize("status", ["cancelled", "in_progress"])
def test_comparable_csv_excel_methods_share_run_status(monkeypatch, tmp_path, status) -> None:
    from openpyxl import load_workbook

    from docking_pro.export.methods_export import build_methods_paragraph
    from docking_pro.export.report_export import (
        export_csv_bytes,
        export_excel_bytes,
        resolve_scope_run_id,
    )

    _root(monkeypatch, tmp_path)
    _manifest(tmp_path, "run_partial", status)
    df = pd.DataFrame(
        [{"Ligand_ID": "lig1", "Docking_Score_kcal_mol": -7.0, "run_id": "run_partial"}]
    )

    assert resolve_scope_run_id("comparable", None, df) == "run_partial"

    csv_text = export_csv_bytes(df, view_scope="comparable").decode("utf-8")
    assert f"Run status: {status}" in csv_text
    assert "run_id: run_partial" in csv_text

    workbook = load_workbook(BytesIO(export_excel_bytes(df, view_scope="comparable")))
    caveats = [c.value for row in workbook["Run Caveats"].iter_rows() for c in row if c.value]
    assert any(f"Run status: {status}" in str(v) for v in caveats)

    methods = build_methods_paragraph({}, run_id=resolve_scope_run_id("comparable", None, df))
    assert f"Run status: {status}" in methods
    assert "Run run_partial:" in methods


def test_comparable_pdf_uses_scoped_run_status(monkeypatch, tmp_path) -> None:
    from docking_pro.export import pdf_export

    _root(monkeypatch, tmp_path)
    _manifest(tmp_path, "run_cancel", "cancelled")
    df = pd.DataFrame(
        [{"Ligand_ID": "lig1", "Target": "T", "Docking_Score_kcal_mol": -7.0, "run_id": "run_cancel"}]
    )
    rendered: list[str | None] = []
    monkeypatch.setattr(pdf_export, "build_export_dataframe", lambda **_: df)
    monkeypatch.setattr(
        pdf_export, "_render_run_caveats_section", lambda _pdf, run_id: rendered.append(run_id)
    )
    try:
        pdf_export.build_pdf_report("P", view_scope="comparable")
    except Exception:
        pass  # Later sections may need real files; the caveats section already ran.
    assert rendered and rendered[0] == "run_cancel"


def test_status_column_carries_incomplete_run_status(monkeypatch, tmp_path) -> None:
    from docking_pro.export.report_export import _row_status

    _root(monkeypatch, tmp_path)
    _manifest(tmp_path, "run_c", "cancelled")
    _manifest(tmp_path, "run_ok", "completed")
    cache: dict = {}
    assert _row_status(pd.Series({"success": True, "run_id": "run_c"}), cache) == "Success (run cancelled)"
    assert _row_status(pd.Series({"success": False, "run_id": "run_c"}), cache) == "Failed (run cancelled)"
    assert _row_status(pd.Series({"success": True, "run_id": "run_ok"}), cache) == "Success"
    assert _row_status(pd.Series({"success": True}), cache) == "Success"


# --- Excel keeps the client timezone --------------------------------------------------


def test_excel_records_generated_at_in_client_timezone(monkeypatch, tmp_path) -> None:
    from openpyxl import load_workbook

    from docking_pro.export.report_export import export_excel_bytes

    _root(monkeypatch, tmp_path)
    _manifest(tmp_path, "run_tz", "completed")
    df = pd.DataFrame([{"Ligand_ID": "lig1", "Docking_Score_kcal_mol": -7.0, "run_id": "run_tz"}])
    payload = export_excel_bytes(
        df, view_scope="selected", selected_run_id="run_tz", timezone_name="Asia/Kolkata"
    )
    sheet = load_workbook(BytesIO(payload))["Export Metadata"]
    fields = {row[0].value: row[1].value for row in sheet.iter_rows(min_row=2)}
    assert fields["run_id"] == "run_tz"
    assert "UTC+05:30" in fields["generated_at"]


# --- Routes ----------------------------------------------------------------------------


@needs_rdkit
def test_academic_capabilities_hide_zip_methods_chimerax(monkeypatch, tmp_path) -> None:
    client = _client(monkeypatch, tmp_path, "academic")
    sid = _station(client, "Academic Export")
    body = client.get(f"/stations/{sid}/results/capabilities", headers=HEADERS).json()
    assert body["tier"] == "academic"
    assert body["features"]["station_zip"] is False
    assert body["features"]["methods"] is False
    assert body["features"]["chimerax_export"] is False
    assert body["permissions"]["station_zip_import"] is False
    res = client.post(f"/stations/{sid}/results/chimerax-export", json={}, headers=HEADERS)
    assert res.status_code == 403


@needs_rdkit
def test_pro_capabilities_allow_zip_methods_chimerax(monkeypatch, tmp_path) -> None:
    client = _client(monkeypatch, tmp_path, "pro")
    sid = _station(client, "Pro Export")
    body = client.get(f"/stations/{sid}/results/capabilities", headers=HEADERS).json()
    assert body["tier"] == "pro"
    assert body["features"]["station_zip"] is True
    assert body["features"]["methods"] is True
    assert body["features"]["chimerax_export"] is True
    assert body["permissions"] == {
        "export": True,
        "export_reason": None,
        "station_zip_export": True,
        "station_zip_import": True,
    }
    zip_res = client.get(f"/stations/{sid}/export.zip", headers=HEADERS)
    assert zip_res.status_code == 200
    assert f'{sid}_backup.zip' in zip_res.headers["content-disposition"]


@needs_rdkit
def test_empty_summary_and_screening_csv_are_flagged(monkeypatch, tmp_path) -> None:
    client = _client(monkeypatch, tmp_path, "pro")
    sid = _station(client, "Empty Downloads")
    summary = client.get(f"/stations/{sid}/exports/summary.txt", headers=HEADERS)
    assert summary.status_code == 200
    assert summary.headers.get("x-arene-export-empty") == "1"
    screening = client.get(f"/stations/{sid}/exports/screening.csv", headers=HEADERS)
    assert screening.status_code == 200
    assert screening.headers.get("x-arene-export-empty") == "1"


@needs_rdkit
def test_selected_scope_without_run_asks_for_a_run(monkeypatch, tmp_path) -> None:
    client = _client(monkeypatch, tmp_path, "pro")
    sid = _station(client, "Selected Scope")
    for path in ("/results/export", "/exports/report.csv"):
        res = client.get(
            f"/stations/{sid}{path}", params={"view_scope": "selected"}, headers=HEADERS
        )
        assert res.status_code == 400
        assert res.json()["detail"] == "Choose a run to export."
    methods = client.get(
        f"/stations/{sid}/exports/methods.txt", params={"view_scope": "selected"}, headers=HEADERS
    )
    assert methods.status_code == 400
    assert methods.json()["detail"] == "Choose a run to export."


def _route(router, path: str, method: str):
    for route in router.routes:
        if getattr(route, "path", None) == path and method in getattr(route, "methods", set()):
            return route.endpoint
    raise AssertionError(f"No {method} {path}")


@pytest.mark.parametrize(
    "role,detail",
    [
        (Role.PENDING, "Account pending approval — export access is not permitted"),
    ],
)
def test_results_export_row_count_requires_export_permission(role, detail) -> None:
    from fastapi import APIRouter

    from docking_pro.api import results_export_routes as rer

    caller = ApiCaller(
        email="x@example.com",
        role=role,
        granted_station_ids=frozenset({"demo"}),
        api_key="k",
        rbac_enforced=True,
    )
    router = APIRouter()
    rer.register_results_export_routes(router, auth_fn=lambda _k: caller)
    fn = _route(router, "/stations/{station_id}/results/export", "GET")
    with patch.object(rer, "_station_guard", side_effect=lambda s, _c: s):
        with pytest.raises(HTTPException) as exc:
            fn(station_id="demo", x_api_key="k")
    assert exc.value.status_code == 403
    assert exc.value.detail == detail
