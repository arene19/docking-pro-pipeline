"""End-to-end integration smoke tests (dry-run + demo config)."""

from __future__ import annotations

from pathlib import Path

import pytest

from docking_pro.paths import set_active_station
from docking_pro.pipeline.dry_run import validate_pipeline_config
from docking_pro.workspace.demo_loader import load_demo_project
from docking_pro.workspace.manager import create_station, delete_station, load_station_config


@pytest.fixture
def demo_station(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"))

    examples = Path(__file__).resolve().parents[1] / "data" / "examples" / "sample_report_pack"
    if examples.is_dir():
        target_examples = tmp_path / "data" / "examples" / "sample_report_pack"
        target_examples.mkdir(parents=True, exist_ok=True)
        for item in examples.iterdir():
            if item.is_file():
                target_examples.joinpath(item.name).write_text(item.read_text(encoding="utf-8"), encoding="utf-8")

    station_id = create_station("IntegrationDemo")
    set_active_station(station_id)
    load_demo_project(station_id, include_sample_results=True)
    yield station_id, tmp_path
    set_active_station(None)
    delete_station(station_id)


def test_demo_project_loads_config_and_only_real_sample_results(demo_station):
    station_id, tmp_path = demo_station
    config = load_station_config(station_id)
    assert config.get("ligands")
    assert config.get("receptors")

    # The hand-written sample pack described a molecule that was not the demo's
    # aspirin and was removed (2026-12-28). Results appear only when a pack
    # exists to copy, which must be one regenerated from a real run.
    pack = Path(__file__).resolve().parents[1] / "data" / "examples" / "sample_report_pack"
    summary = tmp_path / "workspaces" / station_id / "results" / "docking_summary_report.txt"
    assert summary.is_file() == pack.is_dir()


def test_integration_dry_run_passes_with_fixture_pdb(demo_station):
    config = load_station_config(demo_station[0])
    for receptor in (config.get("receptors") or {}).values():
        receptor["flexible_residues"] = []
    tmp_path = demo_station[1]
    raw_dir = tmp_path / "workspaces" / demo_station[0] / "proteins" / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    fixture_pdb = Path(__file__).resolve().parent / "fixtures" / "minimal_receptor.pdb"
    (raw_dir / "6WV3.pdb").write_text(fixture_pdb.read_text(encoding="utf-8"))

    result = validate_pipeline_config(config, download_missing_pdb=False)
    assert result.ok, result.errors


def test_integration_export_csv_smoke_on_demo(demo_station, monkeypatch) -> None:
    """P12-012: export CSV bytes from demo/sample screening via station-scoped paths."""
    import pandas as pd

    from docking_pro.export.report_export import build_export_dataframe
    from docking_pro.paths import rel, set_active_station

    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    station_id, _tmp_path = demo_station
    set_active_station(station_id)
    # Export loader globs results/docked_poses/<target>/*_screening_results.csv
    poses_dir = rel("results", "docked_poses", "TargetA")
    poses_dir.mkdir(parents=True, exist_ok=True)
    path = poses_dir / "TargetA_screening_results.csv"
    pd.DataFrame(
        {
            "ligand_name": ["lig_a"],
            "best_affinity": [-7.5],
            "success": [True],
        }
    ).to_csv(path, index=False)

    df = build_export_dataframe()
    assert not df.empty
    csv_bytes = df.to_csv(index=False).encode("utf-8")
    assert len(csv_bytes) > 20
    assert b"ligand" in csv_bytes.lower() or b"Ligand" in csv_bytes


def test_integration_results_scope_on_demo(demo_station, monkeypatch) -> None:
    """P12-012: results-scope helper resolves from session state."""
    from unittest.mock import MagicMock

    import docking_pro.ui.components.results_scope as scope_mod

    fake_st = MagicMock()
    fake_st.session_state = {"results_view_scope": "latest", "results_selected_run": None}
    monkeypatch.setattr(scope_mod, "st", fake_st)
    monkeypatch.setattr(scope_mod, "latest_run_id", lambda: "run_demo_01")
    view_scope, selected = scope_mod.resolve_scope_from_session("results")
    assert view_scope == "latest"
    assert selected == "run_demo_01"