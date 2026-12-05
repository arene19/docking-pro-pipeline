"""Tests for results accumulation policy."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from docking_pro.paths import rel, set_active_station
from docking_pro.workflow.results_policy import (
    DEFAULT_RESULTS_POLICY,
    apply_results_policy_before_run,
    get_results_policy,
    merge_mode_for_policy,
)
from docking_pro.workflow.results_view import filter_dataframe_by_scope, latest_run_id, scope_filter_warning
from docking_pro.workspace.manager import create_station, delete_station


@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    station_id = create_station("PolicyTest")
    set_active_station(station_id)
    yield station_id, tmp_path
    set_active_station(None)
    delete_station(station_id)


def test_get_results_policy_defaults():
    assert get_results_policy({}) == DEFAULT_RESULTS_POLICY
    assert get_results_policy({"workflow": {"results_policy": "fresh"}}) == "fresh"


def test_merge_mode_for_policy():
    assert merge_mode_for_policy("additive") == "additive"
    assert merge_mode_for_policy("fresh") == "replace"


def test_replace_run_clears_scoped_rows(station):
    target_dir = rel("results", "docked_poses", "VKORC1_Human")
    target_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        [{"ligand_name": "warfarin_S", "best_affinity": -8.0}, {"ligand_name": "other", "best_affinity": -6.0}]
    ).to_csv(target_dir / "VKORC1_Human_screening_results.csv", index=False)

    apply_results_policy_before_run("replace_run", ["warfarin_S"], ["VKORC1_Human"])
    df = pd.read_csv(target_dir / "VKORC1_Human_screening_results.csv")
    assert "warfarin_S" not in df["ligand_name"].astype(str).tolist()
    assert "other" in df["ligand_name"].astype(str).tolist()


def test_replace_run_trims_admet_profile(station):
    admet_path = rel("results", "admet_profile.csv")
    admet_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        [
            {"Name": "warfarin_S", "SMILES": "CC(=O)C", "MW": 300},
            {"Name": "other", "SMILES": "C", "MW": 100},
        ]
    ).to_csv(admet_path, index=False)

    apply_results_policy_before_run("replace_run", ["warfarin_S"], ["VKORC1_Human"])
    df = pd.read_csv(admet_path)
    assert "warfarin_S" not in df["Name"].astype(str).tolist()
    assert "other" in df["Name"].astype(str).tolist()


def test_replace_run_clears_parent_siblings(station):
    target_dir = rel("results", "docked_poses", "VKORC1_Human")
    target_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        [
            {"ligand_name": "probe", "best_affinity": -8.0},
            {"ligand_name": "probe_taut_1", "best_affinity": -7.5},
            {"ligand_name": "other", "best_affinity": -6.0},
        ]
    ).to_csv(target_dir / "VKORC1_Human_screening_results.csv", index=False)

    apply_results_policy_before_run("replace_run", ["probe"], ["VKORC1_Human"])
    df = pd.read_csv(target_dir / "VKORC1_Human_screening_results.csv")
    names = df["ligand_name"].astype(str).tolist()
    assert "probe" not in names
    assert "probe_taut_1" not in names
    assert "other" in names


def test_additive_param_fingerprint_warns_when_column_missing():
    from docking_pro.workflow.results_policy import additive_param_fingerprint_warning

    df_old = pd.DataFrame([{"ligand_name": "a", "best_affinity": -7.0}])
    warning = additive_param_fingerprint_warning(
        df_old, current_fingerprint="abc123", target_name="T1"
    )
    assert warning is not None
    assert "lack a param_fingerprint column" in warning


def test_drop_old_rows_sharing_parent():
    from docking_pro.workflow.results_policy import drop_old_rows_sharing_parent

    df_old = pd.DataFrame(
        [
            {"ligand_name": "lig", "best_affinity": -8.0},
            {"ligand_name": "lig_taut_1", "best_affinity": -7.0},
            {"ligand_name": "other", "best_affinity": -6.0},
        ]
    )
    kept = drop_old_rows_sharing_parent(df_old, ["lig_taut_2"])
    assert kept["ligand_name"].astype(str).tolist() == ["other"]


def test_filter_by_latest_run_id(station):
    df = pd.DataFrame(
        [
            {"ligand_name": "a", "run_id": "run_old"},
            {"ligand_name": "b", "run_id": "run_new"},
        ]
    )
    runs_dir = rel("runs")
    runs_dir.mkdir(parents=True, exist_ok=True)
    (runs_dir / "run_new").mkdir()
    (runs_dir / "run_new" / "manifest.json").write_text('{"run_id":"run_new"}', encoding="utf-8")
    filtered = filter_dataframe_by_scope(df, "latest", latest_run_id())
    assert len(filtered) == 1
    assert filtered.iloc[0]["ligand_name"] == "b"


def test_scope_filter_warning_without_run_id():
    df = pd.DataFrame([{"ligand_name": "a", "best_affinity": -7.0}])
    warning = scope_filter_warning(df, "latest")
    assert warning is not None
    assert "showing no rows" in warning
    assert filter_dataframe_by_scope(df, "latest").empty
    assert filter_dataframe_by_scope(df, "selected", "run_1").empty
