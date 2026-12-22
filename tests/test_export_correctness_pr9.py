"""PR 9 (export correctness) regressions: review findings 03#2, 03#3, 03#4, D8 (03#5 + 14#6).

Each test drives the real code path that was broken (API route or export
builder), not only a helper, so it fails on the pre-fix code.
"""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

STATION = "StationA"
OTHER = "StationB"
OTHER_RUN = "run_20260101_000000"
MARKER = "SECRET-OTHER-STATION-7731"


@pytest.fixture
def two_stations(tmp_path, monkeypatch):
    """Project root with StationA (the caller's) and StationB holding a marked run."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_STATION", raising=False)
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station(None)
    station_a = tmp_path / "workspaces" / STATION
    (station_a / "runs").mkdir(parents=True)
    (station_a / "results").mkdir(parents=True)
    run_b = tmp_path / "workspaces" / OTHER / "runs" / OTHER_RUN
    run_b.mkdir(parents=True)
    manifest = {
        "run_id": OTHER_RUN,
        "status": "completed",
        "warnings": [MARKER],
        "inputs": {
            "docking_params": {"exhaustiveness": 31, "seed": 7731, "scoring_engine": MARKER},
            "workflow": {"scoring_engine": MARKER},
        },
    }
    (run_b / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (run_b / "config_snapshot.yaml").write_text(f"project_name: {MARKER}\n", encoding="utf-8")
    yield tmp_path, station_a
    set_active_station(None)
    get_project_root.cache_clear()
    clear_paths_cache()


def _client(monkeypatch):
    from fastapi import APIRouter, FastAPI
    from fastapi.testclient import TestClient

    from docking_pro.api import results_export_routes
    from docking_pro.licensing.rbac import Role

    monkeypatch.setattr(results_export_routes, "_station_guard", lambda station_id, _caller: station_id)
    monkeypatch.setattr(results_export_routes, "_require_feature", lambda _feature, _label: None)
    monkeypatch.setattr(results_export_routes, "_load_master", lambda _sid: {"project_name": "ProjA"})
    caller = SimpleNamespace(
        email="chemist@lab.edu",
        role=Role.ADMIN,
        granted_station_ids=frozenset({STATION}),
        rbac_enforced=False,
    )
    router = APIRouter()
    results_export_routes.register_results_export_routes(router, auth_fn=lambda _key: caller)
    app = FastAPI()
    app.include_router(router)
    return TestClient(app, raise_server_exceptions=False)


# ---------------------------------------------------------------------------
# 03#2: med-chem pack endpoints always returned 500
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("url", "builder", "magic"),
    [
        ("/stations/StationA/exports/medchem-pack.pdf", "build_medchem_pack_pdf", b"%PDF-fake"),
        ("/stations/StationA/exports/medchem-pack.zip", "build_medchem_pack_zip", b"PK-fake"),
    ],
)
def test_medchem_pack_endpoints_do_not_500(two_stations, monkeypatch, url, builder, magic) -> None:
    from docking_pro.export import medchem_pack

    calls: list[tuple[tuple, dict]] = []

    def _fake(*args, **kwargs):
        calls.append((args, kwargs))
        return magic

    monkeypatch.setattr(medchem_pack, builder, _fake)
    response = _client(monkeypatch).get(url, params={"view_scope": "all", "top_n": 7})
    assert response.status_code == 200, response.text
    assert response.content == magic
    assert len(calls) == 1
    args, kwargs = calls[0]
    # The station's project name reaches the builder, as its first argument.
    assert args == ("ProjA",)
    assert kwargs["view_scope"] == "all"
    assert kwargs["top_n"] == 7


def test_medchem_wrappers_accept_project_positionally(monkeypatch) -> None:
    from docking_pro.export import medchem_pack

    seen: list[tuple] = []
    monkeypatch.setattr(medchem_pack, "build_medchem_pack_pdf", lambda *a, **k: seen.append((a, k)) or b"pdf")
    monkeypatch.setattr(medchem_pack, "build_medchem_pack_zip", lambda *a, **k: seen.append((a, k)) or b"zip")
    assert medchem_pack.export_medchem_pack_pdf_bytes("P", view_scope="all") == b"pdf"
    assert medchem_pack.export_medchem_pack_zip_bytes(project_name="Q", pdf_filename="x.pdf") == b"zip"
    assert seen[0] == (("P",), {"view_scope": "all"})
    assert seen[1] == (("Q",), {"pdf_filename": "x.pdf"})


# ---------------------------------------------------------------------------
# 03#3: run_id / selected_run_id path traversal into another station
# ---------------------------------------------------------------------------

_TRAVERSAL = f"../../{OTHER}/runs/{OTHER_RUN}"


@pytest.mark.parametrize(
    ("url", "params"),
    [
        ("/stations/StationA/exports/methods.txt", {"run_id": _TRAVERSAL}),
        ("/stations/StationA/exports/methods.txt", {"run_id": _TRAVERSAL, "view_scope": "selected"}),
        ("/stations/StationA/exports/methods.txt/download", {"run_id": _TRAVERSAL}),
        ("/stations/StationA/exports/report.csv", {"view_scope": "selected", "selected_run_id": _TRAVERSAL}),
        ("/stations/StationA/exports/report.xlsx", {"view_scope": "selected", "selected_run_id": _TRAVERSAL}),
        ("/stations/StationA/exports/report.pdf", {"view_scope": "selected", "selected_run_id": _TRAVERSAL}),
        ("/stations/StationA/exports/medchem-pack.pdf", {"view_scope": "selected", "selected_run_id": _TRAVERSAL}),
        ("/stations/StationA/results/overview", {"view_scope": "selected", "selected_run_id": _TRAVERSAL}),
        ("/stations/StationA/results/overview", {"view_scope": "comparable", "selected_run_id": _TRAVERSAL}),
        ("/stations/StationA/poses/T/foo/pdbqt", {"run_id": _TRAVERSAL}),
        # Same sink (build_export_dataframe reads runs/<id>/manifest.json) behind other routes.
        ("/stations/StationA/results/export", {"view_scope": "selected", "selected_run_id": _TRAVERSAL}),
        ("/stations/StationA/results/vs-metrics/template", {"view_scope": "selected", "selected_run_id": _TRAVERSAL}),
        ("/stations/StationA/results/plip", {"view_scope": "selected", "selected_run_id": _TRAVERSAL}),
        ("/stations/StationA/results/admet", {"view_scope": "selected", "selected_run_id": _TRAVERSAL}),
        ("/stations/StationA/poses", {"view_scope": "selected", "selected_run_id": _TRAVERSAL}),
        ("/stations/StationA/exports/poses.sdf", {"view_scope": "selected", "selected_run_id": _TRAVERSAL}),
        ("/stations/StationA/results/plip/shared-pocket", {"view_scope": "selected", "selected_run_id": _TRAVERSAL}),
    ],
)
def test_run_id_traversal_to_other_station_is_refused(two_stations, monkeypatch, url, params) -> None:
    response = _client(monkeypatch).get(url, params=params)
    assert response.status_code == 400, (response.status_code, response.text[:300])
    assert MARKER not in response.text


def test_absolute_run_id_is_refused(two_stations, monkeypatch) -> None:
    tmp_path, _ = two_stations
    absolute = str(tmp_path / "workspaces" / OTHER / "runs" / OTHER_RUN)
    response = _client(monkeypatch).get(
        "/stations/StationA/exports/methods.txt", params={"run_id": absolute}
    )
    assert response.status_code == 400
    assert MARKER not in response.text


def test_valid_run_id_still_accepted_by_methods(two_stations, monkeypatch) -> None:
    _, station_a = two_stations
    own_run = station_a / "runs" / "run_20260202_000000"
    own_run.mkdir()
    (own_run / "manifest.json").write_text(json.dumps({"run_id": own_run.name}), encoding="utf-8")
    response = _client(monkeypatch).get(
        "/stations/StationA/exports/methods.txt", params={"run_id": own_run.name}
    )
    assert response.status_code == 200, response.text
    assert response.json()["run_id"] == own_run.name


# ---------------------------------------------------------------------------
# 03#4: formula-injection escaping skipped for string-dtype columns
# ---------------------------------------------------------------------------

_DANGEROUS = ['=HYPERLINK("http://evil","x")', "+cmd|'/c calc'!A1", "-2+3", "@SUM(A1:A9)"]


def _frame(dtype: str | None) -> pd.DataFrame:
    names = [*_DANGEROUS, "safe_ligand"]
    ligand = pd.Series(names, dtype=dtype) if dtype else pd.Series(names)
    return pd.DataFrame(
        {
            "Ligand_ID": ligand,
            "SMILES": pd.Series(["=1+1", "CCO", "CCN", "CCC", "C"], dtype=dtype) if dtype else ["=1+1", "CCO", "CCN", "CCC", "C"],
            "Target": pd.Series(["T"] * 5, dtype="category"),
            "Docking_Score_kcal_mol": [-7.1, -6.5, -6.0, -5.5, -5.0],
        }
    )


def _csv_rows(payload: bytes) -> list[dict[str, str]]:
    text = payload.decode("utf-8")
    body = "\n".join(line for line in text.splitlines() if not line.startswith("#"))
    return list(csv.DictReader(io.StringIO(body)))


# "string" is StringDtype on every pandas version (the pandas 3 default for text);
# None is the default inference (object on pandas 2, str on pandas 3).
@pytest.mark.parametrize("dtype", ["string", None])
def test_csv_export_escapes_formula_cells(two_stations, monkeypatch, dtype) -> None:
    from docking_pro.export.report_export import export_csv_bytes

    monkeypatch.setenv("DOCKING_PRO_STATION", STATION)
    rows = _csv_rows(export_csv_bytes(df=_frame(dtype), view_scope="latest"))
    ligands = [row["Ligand_ID"] for row in rows]
    assert ligands[:4] == ["'" + value for value in _DANGEROUS]
    assert ligands[4] == "safe_ligand"
    assert rows[0]["SMILES"] == "'=1+1"
    # Numeric columns stay numeric: a negative score is not text to escape.
    assert rows[0]["Docking_Score_kcal_mol"] == "-7.1"


def test_neutralize_frame_covers_string_and_category_dtypes() -> None:
    from docking_pro.export.report_export import _neutralize_export_frame

    df = pd.DataFrame(
        {
            "s": pd.Series(["=a", "b"], dtype="string"),
            "c": pd.Series(["+x", "y"], dtype="category"),
            "o": pd.Series(["@z", 1], dtype=object),
            "n": [-1.0, 2.0],
        }
    )
    out = _neutralize_export_frame(df)
    assert list(out["s"]) == ["'=a", "b"]
    assert list(out["c"]) == ["'+x", "y"]
    assert list(out["o"]) == ["'@z", 1]
    assert list(out["n"]) == [-1.0, 2.0]


@pytest.mark.parametrize("dtype", ["string", None])
def test_excel_export_escapes_formula_cells(two_stations, monkeypatch, dtype) -> None:
    openpyxl = pytest.importorskip("openpyxl")
    from docking_pro.export.report_export import export_excel_bytes

    monkeypatch.setenv("DOCKING_PRO_STATION", STATION)
    payload = export_excel_bytes(df=_frame(dtype), view_scope="latest")
    sheet = openpyxl.load_workbook(io.BytesIO(payload))["Docking Results"]
    header = [cell.value for cell in sheet[1]]
    col = header.index("Ligand_ID")
    values = [row[col].value for row in sheet.iter_rows(min_row=2)]
    data_types = [row[col].data_type for row in sheet.iter_rows(min_row=2)]
    assert values[:4] == ["'" + value for value in _DANGEROUS]
    assert "f" not in data_types  # no cell stored as a formula


# ---------------------------------------------------------------------------
# D8 (03#5 + 14#6): pose download matched by prefix and ignored the run
# ---------------------------------------------------------------------------


def _write_pose(folder: Path, name: str, body: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(f"REMARK {body}\nMODEL 1\nENDMDL\n".encode())


def test_pose_download_does_not_return_longer_named_ligand(two_stations, monkeypatch) -> None:
    _, station_a = two_stations
    poses = station_a / "results" / "docked_poses" / "T"
    _write_pose(poses, "foo_bar_T_docked.pdbqt", "foo_bar")  # foo itself has no pose (failed dock)
    response = _client(monkeypatch).get("/stations/StationA/poses/T/foo/pdbqt")
    assert response.status_code == 404
    assert "foo_bar" not in response.text


def test_pose_download_picks_exact_ligand_not_prefix_sibling(two_stations, monkeypatch) -> None:
    _, station_a = two_stations
    poses = station_a / "results" / "docked_poses" / "T"
    _write_pose(poses, "lig1_T_docked.pdbqt", "lig1")
    _write_pose(poses, "lig10_T_docked.pdbqt", "lig10")  # sorts before lig1_ ('0' < '_')
    response = _client(monkeypatch).get("/stations/StationA/poses/T/lig1/pdbqt")
    assert response.status_code == 200
    assert response.text.startswith("REMARK lig1\n")


def test_pose_download_uses_the_rows_run(two_stations, monkeypatch) -> None:
    _, station_a = two_stations
    _write_pose(station_a / "results" / "docked_poses" / "T", "foo_T_docked.pdbqt", "latest-run")
    _write_pose(
        station_a / "runs" / "run_20251201_000000" / "docked_poses" / "T", "foo_T_docked.pdbqt", "older-run"
    )
    client = _client(monkeypatch)
    older = client.get("/stations/StationA/poses/T/foo/pdbqt", params={"run_id": "run_20251201_000000"})
    assert older.status_code == 200
    assert older.text.startswith("REMARK older-run\n")
    latest = client.get("/stations/StationA/poses/T/foo/pdbqt")
    assert latest.status_code == 200
    assert latest.text.startswith("REMARK latest-run\n")


def test_pose_download_still_accepts_full_pose_stem(two_stations, monkeypatch) -> None:
    _, station_a = two_stations
    _write_pose(station_a / "results" / "docked_poses" / "T", "foo_T_docked.pdbqt", "foo")
    response = _client(monkeypatch).get("/stations/StationA/poses/T/foo_T_docked/pdbqt")
    assert response.status_code == 200
    assert response.text.startswith("REMARK foo\n")


def test_drawer_sends_row_run_id() -> None:
    root = Path(__file__).resolve().parents[1]
    drawer = (root / "web" / "src" / "components" / "LigandDetailDrawer.tsx").read_text(encoding="utf-8")
    api = (root / "web" / "src" / "api.ts").read_text(encoding="utf-8")
    assert "downloadPosePdbqt(stationId, target, stem, runId)" in drawer
    assert "selected.row.run_id" in drawer
    assert "run_id: runId" in api


# Same prefix-glob defect at other ligand-name call sites.


def _station_poses(station_a: Path) -> Path:
    poses = station_a / "results" / "docked_poses" / "T"
    _write_pose(poses, "foo_T_docked.pdbqt", "foo")
    _write_pose(poses, "foo_bar_T_docked.pdbqt", "foo_bar")
    _write_pose(poses, "foo_taut_1_T_docked.pdbqt", "foo_taut_1")
    return poses


def test_cache_lookup_does_not_list_longer_named_ligands_pose(two_stations, monkeypatch) -> None:
    from docking_pro.workflow.cache_manager import find_ligand_cache_files

    _, station_a = two_stations
    _station_poses(station_a)
    monkeypatch.setenv("DOCKING_PRO_STATION", STATION)
    poses = [Path(e["path"]).name for e in find_ligand_cache_files("foo") if "Docked pose" in e["category"]]
    assert poses == ["foo_T_docked.pdbqt"]


def test_rerun_clear_keeps_unrelated_prefix_ligand_pose(two_stations, monkeypatch) -> None:
    from docking_pro.workflow.results_policy import _clear_run_scoped_artifacts

    _, station_a = two_stations
    poses = _station_poses(station_a)
    monkeypatch.setenv("DOCKING_PRO_STATION", STATION)
    _clear_run_scoped_artifacts(["foo"], ["T"])
    remaining = sorted(p.name for p in poses.iterdir())
    # foo and its tautomer go; foo_bar is a different compound and stays.
    assert remaining == ["foo_bar_T_docked.pdbqt"]


def test_streamlit_pose_finders_need_exact_name(two_stations, monkeypatch) -> None:
    pytest.importorskip("streamlit")
    from docking_pro.ui.components.ligand_detail import _find_pose_file
    from docking_pro.ui.components.plip_panel import _exact_pose

    _, station_a = two_stations
    poses = station_a / "results" / "docked_poses" / "T"
    _write_pose(poses, "foo_bar_T_docked.pdbqt", "foo_bar")
    monkeypatch.setenv("DOCKING_PRO_STATION", STATION)
    assert _find_pose_file("foo") is None
    assert _find_pose_file("foo_bar").name == "foo_bar_T_docked.pdbqt"
    with pytest.raises(ValueError):
        _exact_pose([str(poses / "foo_bar_T_docked.pdbqt")], "foo")
    assert _exact_pose([str(poses / "foo_bar_T_docked.pdbqt")], "foo_bar").endswith("foo_bar_T_docked.pdbqt")
