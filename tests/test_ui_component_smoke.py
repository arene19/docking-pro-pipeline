"""Smoke tests for UI component pure helpers (P12-001)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from docking_pro.ui.components.batch_run import _cloud_job_key
from docking_pro.ui.components.onboarding import _checklist_items


def test_cloud_job_key_scoped_to_station() -> None:
    assert _cloud_job_key("Alpha", "status") != _cloud_job_key("Beta", "status")
    assert _cloud_job_key(None, "job") != _cloud_job_key("Alpha", "job")


def test_checklist_items_empty_master_all_incomplete(tmp_path, monkeypatch) -> None:
    # Regression guard: with no active station, `_checklist_items` falls back to
    # `rel()` resolving against the project root. Without isolating
    # DOCKING_PRO_ROOT, this test previously read whatever real results/*
    # artifacts happened to exist in the dev repo's working tree and could
    # spuriously report "Complete a docking run"/"Export CSV or PDF report"
    # as done.
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()

    items = _checklist_items({"ligands": {}, "receptors": {}}, active_station=None)
    labels = [label for label, _done, _hint in items]
    assert "Create a Docking Station" in labels
    assert "Add at least one ligand" in labels
    assert all(not done for _label, done, _hint in items if "Create a Docking Station" not in _label)


def test_checklist_items_marks_active_ligand_and_target(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, set_active_station

    clear_paths_cache()
    station_id = "ChecklistStation"
    set_active_station(station_id)

    master = {
        "ligands": {"warfarin": {"smiles": "CCO", "active": True}},
        "receptors": {"VKORC1": {"active": True, "pdb_id": "6WV3"}},
    }
    items = {label: done for label, done, _hint in _checklist_items(master, station_id)}
    assert items["Add at least one ligand"] is True
    assert items["Enable an active ligand"] is True
    assert items["Configure a target protein"] is True
    assert items["Enable an active target"] is True
    assert items["Create a Docking Station"] is True

    set_active_station(None)
    clear_paths_cache()


def test_checklist_items_detects_summary_and_export_files(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, rel, set_active_station

    clear_paths_cache()
    station_id = "ExportCheck"
    set_active_station(station_id)

    results_dir = rel("results")
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / "docking_summary_report.txt").write_text("done\n", encoding="utf-8")
    (results_dir / "docking_pro_export.csv").write_text("Ligand_ID\naspirin\n", encoding="utf-8")

    master = {"ligands": {}, "receptors": {}}
    items = {label: done for label, done, _hint in _checklist_items(master, station_id)}
    assert items["Complete a docking run"] is True
    assert items["Export CSV or PDF report"] is True

    set_active_station(None)
    clear_paths_cache()


@patch("docking_pro.ui.components.export_panel.get_tier_manager")
@patch("docking_pro.ui.components.export_panel.export_pdf_bytes", return_value=b"%PDF-1.4")
@patch("docking_pro.ui.components.export_panel.export_excel_bytes", return_value=b"xlsx")
@patch("docking_pro.ui.components.export_panel.export_csv_bytes", return_value=b"csv")
@patch("docking_pro.ui.components.export_panel.st")
def test_render_export_panel_smoke(
    mock_st,
    _mock_csv,
    _mock_excel,
    _mock_pdf,
    mock_tier,
) -> None:
    from docking_pro.ui.components.export_panel import render_export_panel

    mock_st.columns.return_value = [MagicMock(), MagicMock(), MagicMock()]
    mock_tier.return_value.is_feature_enabled.return_value = False

    df = pd.DataFrame([{"Ligand_ID": "aspirin", "Docking_Score_kcal_mol": -7.5}])
    render_export_panel(project_name="SmokeTest", export_df=df)

    assert mock_st.button.call_count >= 1
    assert mock_st.caption.call_count >= 1
    mock_st.download_button.assert_not_called()


@patch("docking_pro.ui.components.export_panel._write_large_exports")
@patch("docking_pro.ui.components.export_panel.get_tier_manager")
@patch("docking_pro.ui.components.export_panel.st")
def test_render_export_panel_large_df_uses_prepare_then_download(
    mock_st,
    mock_tier,
    mock_write,
    tmp_path,
    monkeypatch,
) -> None:
    from pathlib import Path

    from docking_pro.ui.components.export_panel import render_export_panel

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()

    mock_tier.return_value.is_feature_enabled.return_value = False
    mock_st.session_state = {}
    mock_st.button.return_value = False

    rows = [{"Ligand_ID": f"lig_{index}", "Docking_Score_kcal_mol": -7.0} for index in range(2001)]
    render_export_panel(project_name="Large", export_df=pd.DataFrame(rows))

    caption_text = "\n".join(str(call.args[0]) for call in mock_st.caption.call_args_list)
    assert "2,001 rows" in caption_text or "2001 rows" in caption_text
    mock_st.download_button.assert_not_called()
    mock_write.assert_not_called()


def test_format_pipeline_lock_holder_smoke() -> None:
    from docking_pro.pipeline.run_lock import format_pipeline_lock_holder

    message = format_pipeline_lock_holder(
        {"station_id": "S1", "run_id": "run_1", "pid": 99, "user": "chemist@lab"}
    )
    assert "S1" in message
    assert "run_1" in message
    assert "chemist@lab" in message


def test_build_diagnostics_bundle_redacts_paths_and_secrets(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, rel

    clear_paths_cache()
    logs_dir = rel("logs")
    logs_dir.mkdir(parents=True, exist_ok=True)
    secret_line = "DOCKING_PRO_API_KEY=supersecret"
    path_line = f"Loaded config from {tmp_path}/workspaces/Alpha/config.yaml"
    (logs_dir / "docking_pro.log").write_text(f"{secret_line}\n{path_line}\n", encoding="utf-8")

    from docking_pro.ui.app import _build_diagnostics_bundle, _redact_diagnostics_text, _sanitize_diagnostics_log_lines

    sanitized = _sanitize_diagnostics_log_lines([secret_line, path_line])
    assert secret_line not in sanitized
    assert path_line in sanitized
    assert "[REDACTED]" in _redact_diagnostics_text(path_line)
    assert "supersecret" not in _build_diagnostics_bundle()


@patch("docking_pro.ui.components.export_panel.st")
def test_render_export_panel_empty_dataframe_shows_warning(mock_st) -> None:
    from docking_pro.ui.components.export_panel import render_export_panel

    render_export_panel(export_df=pd.DataFrame())
    mock_st.warning.assert_called_once()
    mock_st.download_button.assert_not_called()


@patch("docking_pro.ui.components.export_panel.build_export_dataframe")
@patch("docking_pro.ui.components.export_panel.st")
def test_render_export_panel_build_failure_surfaces_error(mock_st, mock_build) -> None:
    from docking_pro.ui.components.export_panel import render_export_panel

    mock_build.side_effect = FileNotFoundError("no results")
    render_export_panel()
    mock_st.error.assert_called_once()
    mock_st.download_button.assert_not_called()


@patch("docking_pro.ui.components.receptor_prep_badge.st")
def test_render_receptor_prep_badges_no_data_is_noop(mock_st) -> None:
    """Backward compat: old runs without receptor_prep must never crash the badge render."""
    from docking_pro.ui.components.receptor_prep_badge import render_receptor_prep_badges

    render_receptor_prep_badges(None)
    render_receptor_prep_badges({})

    mock_st.markdown.assert_not_called()
    mock_st.caption.assert_not_called()


@patch("docking_pro.ui.components.receptor_prep_badge.st")
def test_render_receptor_prep_badges_meeko_only_no_checklist_pointer(mock_st) -> None:
    from docking_pro.ui.components.receptor_prep_badge import render_receptor_prep_badges

    render_receptor_prep_badges({"VKORC1_Human": {"tool": "meeko", "heterogens_stripped": []}})

    mock_st.markdown.assert_called_once()
    caption_text = "\n".join(str(call.args[0]) for call in mock_st.caption.call_args_list)
    assert "VKORC1_Human" in caption_text
    assert "Meeko" in caption_text
    assert "VALIDATION_CHECKLIST" not in caption_text


@patch("docking_pro.ui.components.receptor_prep_badge.st")
def test_render_receptor_prep_badges_openbabel_fallback_shows_heterogens_and_checklist(mock_st) -> None:
    from docking_pro.ui.components.receptor_prep_badge import render_receptor_prep_badges

    render_receptor_prep_badges(
        {
            "HIV_Protease": {"tool": "openbabel", "heterogens_stripped": ["CRO", "OLC"]},
            "VKORC1_Human": {"tool": "meeko", "heterogens_stripped": []},
        }
    )

    caption_text = "\n".join(str(call.args[0]) for call in mock_st.caption.call_args_list)
    warning_text = "\n".join(str(call.args[0]) for call in mock_st.warning.call_args_list)
    assert "OpenBabel" in caption_text
    assert "CRO" in warning_text and "OLC" in warning_text
    assert "VALIDATION_CHECKLIST" in caption_text


@patch("docking_pro.ui.components.receptor_prep_badge.st")
def test_render_receptor_prep_badges_cofactor_conflict_error(mock_st) -> None:
    from docking_pro.ui.components.receptor_prep_badge import render_receptor_prep_badges

    render_receptor_prep_badges(
        {"HIV_Protease": {"tool": "meeko", "heterogens_stripped": ["ZN"]}},
        receptors_config={"HIV_Protease": {"require_cofactors": True}},
    )

    error_text = "\n".join(str(call.args[0]) for call in mock_st.error.call_args_list)
    assert "Cofactor conflict" in error_text
    assert "ZN" in error_text
    assert mock_st.warning.called


@patch("docking_pro.ui.components.receptor_prep_badge.st")
def test_render_receptor_prep_badges_unknown_tool_falls_back_gracefully(mock_st) -> None:
    """Cache entries from before this feature shipped record tool='unknown' — must not crash."""
    from docking_pro.ui.components.receptor_prep_badge import render_receptor_prep_badges

    render_receptor_prep_badges({"LegacyTarget": {"tool": "unknown", "heterogens_stripped": []}})

    caption_text = "\n".join(str(call.args[0]) for call in mock_st.caption.call_args_list)
    assert "Unknown" in caption_text


def test_load_receptor_prep_sidecar_missing_file_returns_empty_dict(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    from docking_pro.ui.components.receptor_prep_badge import load_receptor_prep_sidecar

    assert load_receptor_prep_sidecar() == {}


def test_load_receptor_prep_sidecar_reads_written_json(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, rel

    clear_paths_cache()
    results_dir = rel("results")
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / "receptor_prep.json").write_text(
        '{"VKORC1_Human": {"tool": "meeko", "heterogens_stripped": []}}', encoding="utf-8"
    )
    from docking_pro.ui.components.receptor_prep_badge import load_receptor_prep_sidecar

    data = load_receptor_prep_sidecar()
    assert data["VKORC1_Human"]["tool"] == "meeko"


def _seed_pdb_quality_sidecar(pdb_id: str, **fields) -> None:
    import json

    from docking_pro.paths import rel

    payload = {
        "resolution_angstrom": None,
        "r_free": None,
        "experimental_method": None,
        **fields,
    }
    sidecar = rel("results", "pdb_quality.json")
    sidecar.parent.mkdir(parents=True, exist_ok=True)
    existing = {}
    if sidecar.is_file():
        existing = json.loads(sidecar.read_text(encoding="utf-8"))
    existing[pdb_id.upper()] = payload
    sidecar.write_text(json.dumps(existing), encoding="utf-8")


@patch("docking_pro.ui.components.pdb_quality_badge.st")
def test_render_pdb_quality_badges_no_data_is_noop(mock_st) -> None:
    from docking_pro.ui.components.pdb_quality_badge import render_pdb_quality_badges

    render_pdb_quality_badges(None)
    render_pdb_quality_badges({})

    mock_st.markdown.assert_not_called()
    mock_st.caption.assert_not_called()


@patch("docking_pro.ui.components.pdb_quality_badge.st")
def test_render_pdb_quality_badges_high_res_shows_green_badge(mock_st, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    _seed_pdb_quality_sidecar("6WV3", resolution_angstrom=2.2, r_free=0.223, experimental_method="X-RAY DIFFRACTION")

    from docking_pro.ui.components.pdb_quality_badge import render_pdb_quality_badges

    render_pdb_quality_badges({"VKORC1_Human": {"pdb_id": "6WV3"}})

    caption_text = "\n".join(str(call.args[0]) for call in mock_st.caption.call_args_list)
    assert "VKORC1_Human" in caption_text
    assert "2.20" in caption_text
    assert "🟢" in caption_text


@patch("docking_pro.ui.components.pdb_quality_badge.st")
def test_render_pdb_quality_badges_coarse_resolution_shows_yellow_badge(mock_st, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    _seed_pdb_quality_sidecar("1BNA", resolution_angstrom=3.2, experimental_method="X-RAY DIFFRACTION")

    from docking_pro.ui.components.pdb_quality_badge import render_pdb_quality_badges

    render_pdb_quality_badges({"Target": {"pdb_id": "1BNA"}})

    caption_text = "\n".join(str(call.args[0]) for call in mock_st.caption.call_args_list)
    assert "🟡" in caption_text


@patch("docking_pro.ui.components.pdb_quality_badge.st")
def test_render_pdb_quality_badges_nmr_shows_neutral_badge(mock_st, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    _seed_pdb_quality_sidecar("1D3Z", experimental_method="SOLUTION NMR")

    from docking_pro.ui.components.pdb_quality_badge import render_pdb_quality_badges

    render_pdb_quality_badges({"Target": {"pdb_id": "1D3Z"}})

    caption_text = "\n".join(str(call.args[0]) for call in mock_st.caption.call_args_list)
    assert "⚪" in caption_text


@patch("docking_pro.ui.components.pdb_quality_badge.st")
def test_render_pdb_quality_badges_skips_custom_receptors(mock_st, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    from docking_pro.ui.components.pdb_quality_badge import render_pdb_quality_badges

    render_pdb_quality_badges({"Custom": {"pdb_id": "", "custom_pdb_path": "/tmp/custom.pdb"}})

    mock_st.markdown.assert_not_called()
    mock_st.caption.assert_not_called()


@patch("docking_pro.ui.components.pdb_quality_badge.st")
def test_render_pdb_quality_setup_info_custom_pdb_shows_neutral_caption(mock_st) -> None:
    from docking_pro.ui.components.pdb_quality_badge import render_pdb_quality_setup_info

    render_pdb_quality_setup_info("", custom_pdb=True)

    mock_st.caption.assert_called_once()
    assert "Custom uploaded receptor" in str(mock_st.caption.call_args_list[0].args[0])


@patch("docking_pro.ui.components.pdb_quality_badge.st")
def test_render_pdb_quality_setup_info_coarse_resolution_warns(mock_st, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    _seed_pdb_quality_sidecar("1BNA", resolution_angstrom=3.2, experimental_method="X-RAY DIFFRACTION")

    from docking_pro.ui.components.pdb_quality_badge import render_pdb_quality_setup_info

    render_pdb_quality_setup_info("1BNA")

    mock_st.warning.assert_called_once()
    assert "3.20" in str(mock_st.warning.call_args_list[0].args[0])


@patch("docking_pro.ui.components.pdb_quality_badge.st")
def test_render_pdb_quality_setup_info_nmr_shows_info_not_warning(mock_st, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    _seed_pdb_quality_sidecar("1D3Z", experimental_method="SOLUTION NMR")

    from docking_pro.ui.components.pdb_quality_badge import render_pdb_quality_setup_info

    render_pdb_quality_setup_info("1D3Z")

    mock_st.info.assert_called_once()
    mock_st.warning.assert_not_called()


@patch("docking_pro.ui.components.pdb_quality_badge.st")
def test_render_pdb_quality_setup_info_not_downloaded_shows_fetch_button(mock_st, tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    mock_st.button.return_value = False

    from docking_pro.ui.components.pdb_quality_badge import render_pdb_quality_setup_info

    render_pdb_quality_setup_info("9XYZ")

    mock_st.button.assert_called_once()
    mock_st.caption.assert_called_once()
