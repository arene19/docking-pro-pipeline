"""Tests for station-scoped Streamlit session keys."""

from __future__ import annotations

from pathlib import Path

import pytest

from docking_pro.pipeline.config_utils import read_dry_run_passed, write_dry_run_passed
from docking_pro.ui.session_keys import (
    STATION_SCOPED_LOGICAL_KEYS,
    batch_csv_path_key,
    batch_csv_upload_id_key,
    batch_csv_upload_key,
    pocket_cache_key,
    receptor_widget_key,
    selected_pocket_cache_key,
    station_key,
    validation_cache_key,
    validation_text_key,
)
from docking_pro.workspace.manager import create_station, delete_station


def test_station_key_unique_per_station() -> None:
    assert station_key("Station_A", "batch_target_sel") != station_key("Station_B", "batch_target_sel")
    assert station_key("Station_A", "batch_target_sel").startswith("st_Station_A_")


def test_station_key_none_station() -> None:
    assert station_key(None, "results_filter_search") == "st_none_results_filter_search"


SIDEBAR_RUN_SETTING_WIDGETS = (
    "project_name",
    "exhaustiveness",
    "num_modes",
    "energy_range",
    "min_rmsd",
    "num_conformers",
    "random_seed",
    "n_cpu",
    "dock_timeout_s",
    "scoring_engine",
    "cnn_scoring",
    "docking_mode",
    "enable_flexible",
    "force_reprotonation",
    "enable_plip",
    "report_current_only",
    "results_policy",
    "physiological_protonation",
    "protonation_dominant_only",
    "tautomer_enum",
    "pre_dock_filter_pains",
    "pre_dock_filter_sa",
    "pre_dock_max_sa",
    "required_hbond_residues",
    "post_dock_enforce_hbond",
    "batch_cloud_backend",
)


@pytest.mark.parametrize("widget", SIDEBAR_RUN_SETTING_WIDGETS)
def test_sidebar_run_settings_keys_unique_per_station(widget: str) -> None:
    key_a = station_key("Alpha", widget)
    key_b = station_key("Beta", widget)
    assert key_a != key_b
    assert key_a.startswith("st_Alpha_")
    assert key_b.startswith("st_Beta_")


def test_receptor_widget_keys_station_and_target_scoped() -> None:
    key_a = receptor_widget_key("Station_A", "Target1", "pdb_id")
    key_b = receptor_widget_key("Station_B", "Target1", "pdb_id")
    key_other_target = receptor_widget_key("Station_A", "Target2", "pdb_id")
    assert key_a != key_b
    assert key_a != key_other_target
    assert "receptor_Target1_pdb_id" in key_a
    assert "receptor_Target2_pdb_id" in key_other_target


def test_pocket_and_validation_cache_keys_station_scoped() -> None:
    station_a, station_b = "Station_A", "Station_B"
    target = "VKORC1"
    assert pocket_cache_key(station_a, target) != pocket_cache_key(station_b, target)
    assert selected_pocket_cache_key(station_a, target) != selected_pocket_cache_key(station_b, target)
    assert validation_cache_key(station_a) != validation_cache_key(station_b)
    assert validation_text_key(station_a) != validation_text_key(station_b)


def test_complexity_and_batch_csv_keys_station_scoped() -> None:
    station_a, station_b = "Alpha", "Beta"
    assert station_key(station_a, "complexity_cloud_offload") != station_key(station_b, "complexity_cloud_offload")
    assert station_key(station_a, "complexity_cloud_offload_toggle") != station_key(station_b, "complexity_cloud_offload_toggle")
    assert batch_csv_upload_key(station_a) != batch_csv_upload_key(station_b)
    assert batch_csv_path_key(station_a) != batch_csv_path_key(station_b)
    assert batch_csv_upload_id_key(station_a) != batch_csv_upload_id_key(station_b)
    assert station_key(station_a, "batch_csv_import_btn") != station_key(station_b, "batch_csv_import_btn")


@pytest.mark.parametrize("logical_key", STATION_SCOPED_LOGICAL_KEYS)
def test_station_scoped_registry_keys_unique_per_station(logical_key: str) -> None:
    assert station_key("Station_A", logical_key) != station_key("Station_B", logical_key)


def test_switch_station_keys_do_not_overlap() -> None:
    """Simulated station switch: no shared widget/cache keys between stations."""
    stations = ("Campaign_A", "Campaign_B")
    logical_keys = (
        *SIDEBAR_RUN_SETTING_WIDGETS,
        "validate_target_sel",
        "validate_ref_sel",
        "last_validation",
        "last_validation_text",
        "complexity_cloud_offload",
        "ligand_csv_legacy",
        "dry_run_btn",
        "run_btn",
    )
    all_keys: set[str] = set()
    for station in stations:
        for logical in logical_keys:
            scoped = station_key(station, logical)
            assert scoped not in all_keys, f"Key collision on switch: {scoped}"
            all_keys.add(scoped)
        for target in ("TargetX", "TargetY"):
            assert pocket_cache_key(station, target) not in all_keys
            all_keys.add(pocket_cache_key(station, target))
            widget = receptor_widget_key(station, target, "padding")
            assert widget not in all_keys
            all_keys.add(widget)


def test_app_sidebar_widgets_use_station_key() -> None:
    source = Path(__file__).resolve().parents[1] / "src" / "docking_pro" / "ui" / "app.py"
    text = source.read_text(encoding="utf-8")
    start = text.index('sk = lambda name: station_key(active_station, name)')
    end = text.index('st.caption("Select or create a Docking Station to configure run settings.")')
    sidebar_block = text[start:end]
    required = [w for w in SIDEBAR_RUN_SETTING_WIDGETS if w != "cnn_scoring"]
    for widget in required:
        assert f'key=sk("{widget}")' in sidebar_block, f"Missing station_key for sidebar widget {widget}"
    assert 'key=sk("cnn_scoring")' in text


def test_app_ligand_tab_widgets_use_station_key() -> None:
    source = Path(__file__).resolve().parents[1] / "src" / "docking_pro" / "ui" / "app.py"
    text = source.read_text(encoding="utf-8")
    start = text.index('lk = lambda name: station_key(active_station, name)')
    end = text.index('with st.expander("Batch CSV upload (legacy)")')
    ligand_block = text[start:end]
    for widget in (
        "stereo_enum_base",
        "stereo_enum_smiles",
        "stereo_enum_max",
        "stereo_enum_btn",
        "tautomer_preview_base",
        "tautomer_preview_smiles",
        "tautomer_preview_max",
        "tautomer_preview_btn",
        "tautomer_preview_rows",
        "tautomer_add_btn",
    ):
        assert f'key=lk("{widget}")' in ligand_block or f"lk(\"{widget}\")" in ligand_block, widget


def test_app_batch_csv_uses_station_scoped_upload_key() -> None:
    source = Path(__file__).resolve().parents[1] / "src" / "docking_pro" / "ui" / "app.py"
    text = source.read_text(encoding="utf-8")
    assert 'legacy_csv_key = station_key(active_station, "ligand_csv_legacy")' in text
    assert "render_csv_batch_upload(key=legacy_csv_key)" in text
    assert 'st.session_state.pop(f"{legacy_csv_key}_path", None)' in text


def test_receptor_input_widgets_use_target_scoped_keys() -> None:
    source = Path(__file__).resolve().parents[1] / "src" / "docking_pro" / "ui" / "components" / "receptor_input.py"
    text = source.read_text(encoding="utf-8")
    assert "wk = lambda name: receptor_widget_key(station_id, target_name, name)" in text
    for widget in (
        "source_mode",
        "pdb_id",
        "pdb_upload",
        "chain_mode",
        "protein_chain",
        "native_ligand_resname",
        "padding",
        "ensemble_zip",
    ):
        assert f'key=wk("{widget}")' in text, widget


def test_grid_override_passes_station_id_to_receptor_input() -> None:
    source = Path(__file__).resolve().parents[1] / "src" / "docking_pro" / "ui" / "app.py"
    text = source.read_text(encoding="utf-8")
    block_start = text.index("def _render_grid_override")
    block_end = text.index("def _render_validate_target")
    block = text[block_start:block_end]
    assert "render_receptor_input(" in block
    assert "station_id=station_id" in block
    assert "pocket_cache_key(station_id, target_name)" in block


def test_validate_target_uses_station_scoped_cache() -> None:
    source = Path(__file__).resolve().parents[1] / "src" / "docking_pro" / "ui" / "app.py"
    text = source.read_text(encoding="utf-8")
    block_start = text.index("def _render_validate_target")
    block_end = text.index("def _render_smiles_add_expander")
    block = text[block_start:block_end]
    assert "validation_cache_key(station_id)" in block
    assert "validation_text_key(station_id)" in block
    assert 'st.session_state["last_validation"]' not in block


def test_onboarding_uses_read_dry_run_passed_not_session_flag() -> None:
    source = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "docking_pro"
        / "ui"
        / "components"
        / "onboarding.py"
    )
    text = source.read_text(encoding="utf-8")
    assert "read_dry_run_passed(active_station)" in text
    assert 'st.session_state["dry_run_passed"]' not in text


def test_station_switch_clears_batch_csv_ephemeral_state() -> None:
    source = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "docking_pro"
        / "ui"
        / "components"
        / "station_selector.py"
    )
    text = source.read_text(encoding="utf-8")
    assert "_clear_station_ephemeral_state" in text
    assert "_clear_station_ephemeral_state(st.session_state.get(\"active_station\"))" in text
    assert "batch_csv_path_key" in text


@pytest.fixture
def two_stations(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"), encoding="utf-8")
    station_a = create_station("Alpha")
    station_b = create_station("Beta")
    yield station_a, station_b
    from docking_pro.paths import set_active_station

    set_active_station(None)
    delete_station(station_a)
    delete_station(station_b)


def test_onboarding_dry_run_is_per_station(two_stations) -> None:
    from docking_pro.ui.components.onboarding import _checklist_items

    station_a, station_b = two_stations
    master = {"ligands": {}, "receptors": {}}
    write_dry_run_passed(station_a, True)
    assert read_dry_run_passed(station_a)
    assert not read_dry_run_passed(station_b)

    dry_a = next(ok for label, ok, _ in _checklist_items(master, station_a) if "dry-run" in label.lower())
    dry_b = next(ok for label, ok, _ in _checklist_items(master, station_b) if "dry-run" in label.lower())
    assert dry_a is True
    assert dry_b is False


def test_validation_cache_keys_isolated_per_station() -> None:
    """Each station keeps its own validation report in session state."""
    report_a = {"target_name": "TargetA", "overall_pass": True, "checks": []}
    report_b = {"target_name": "TargetB", "overall_pass": False, "checks": []}
    session: dict[str, object] = {
        validation_cache_key("Alpha"): report_a,
        validation_cache_key("Beta"): report_b,
        validation_text_key("Alpha"): "Alpha log",
        validation_text_key("Beta"): "Beta log",
    }
    assert session[validation_cache_key("Alpha")] != session[validation_cache_key("Beta")]
    assert session[validation_text_key("Alpha")] != session[validation_text_key("Beta")]


def test_validation_banner_requires_matching_station_and_target() -> None:
    """Station B must not show Station A validation banner for the same target name."""
    target = "VKORC1"
    report_a = {"target_name": target, "overall_pass": True, "checks": []}
    session = {validation_cache_key("Alpha"): report_a}
    cached_b = session.get(validation_cache_key("Beta"), {})
    assert cached_b.get("target_name") != target or not cached_b.get("overall_pass")
