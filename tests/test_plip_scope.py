"""PLIP panel scope integration tests (DP-014 follow-up)."""

from __future__ import annotations

import pandas as pd

from docking_pro.ui.components.plip_panel import _plip_row_for_ligand, _scoped_plip_df


def test_scoped_plip_df_filters_by_run_id() -> None:
    plip_df = pd.DataFrame(
        [
            {"Ligand": "warfarin_S", "Receptor": "VKORC1", "run_id": "run_a", "Num_H_Bonds": 2},
            {"Ligand": "warfarin_S", "Receptor": "VKORC1", "run_id": "run_b", "Num_H_Bonds": 1},
            {"Ligand": "aspirin", "Receptor": "VKORC1", "run_id": "run_a", "Num_H_Bonds": 0},
        ]
    )
    scoped = _scoped_plip_df(plip_df, "selected", "run_a")
    assert len(scoped) == 2
    assert set(scoped["Ligand"].astype(str)) == {"warfarin_S", "aspirin"}
    assert set(scoped["run_id"].astype(str)) == {"run_a"}


def test_scoped_plip_df_all_scope_returns_full_frame() -> None:
    plip_df = pd.DataFrame([{"Ligand": "a", "run_id": "run_1"}, {"Ligand": "b", "run_id": "run_2"}])
    scoped = _scoped_plip_df(plip_df, "all", None)
    assert len(scoped) == 2


def test_plip_row_for_ligand_matches_ligand_and_target() -> None:
    plip_df = pd.DataFrame(
        [
            {"Ligand": "aspirin", "Receptor": "HIV_Protease", "Num_Total_Contacts": 3},
            {"Ligand": "aspirin", "Receptor": "VKORC1_Human", "Num_Total_Contacts": 1},
        ]
    )
    hiv_row = _plip_row_for_ligand(plip_df, "aspirin", "HIV_Protease", "all", None)
    vkor_row = _plip_row_for_ligand(plip_df, "aspirin", "VKORC1_Human", "all", None)
    assert hiv_row is not None
    assert vkor_row is not None
    assert int(hiv_row["Num_Total_Contacts"]) == 3
    assert int(vkor_row["Num_Total_Contacts"]) == 1
