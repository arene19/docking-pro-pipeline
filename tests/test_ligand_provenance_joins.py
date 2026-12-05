"""Focused tests for BETA-SCI-010/011/012/013 provenance and export joins."""

from __future__ import annotations

import pandas as pd

from docking_pro.export.ligand_provenance import (
    is_enumerant_of,
    ligand_id_from_docked_pdbqt,
    resolve_enum_type,
    resolve_parent_ligand_id,
    rewrite_admet_names_for_winners,
)
from docking_pro.pipeline.analysis import match_plip_rows
from docking_pro.workflow.results_policy import drop_old_rows_sharing_parent


def test_resolve_parent_peels_stacked_prot_taut_stereo_iso() -> None:
    """BETA-SCI-012: recursively peel known suffixes until stable."""
    assert resolve_parent_ligand_id("lig_prot_1_taut_2") == "lig"
    assert resolve_parent_ligand_id("warfarin_S_prot_2") == "warfarin"
    assert resolve_parent_ligand_id("probe_iso3") == "probe"
    assert resolve_parent_ligand_id("probe_taut_1_prot_2") == "probe"
    assert resolve_parent_ligand_id("plain") == "plain"
    assert resolve_enum_type("lig_prot_1_taut_2") == "tautomer"
    assert resolve_enum_type("probe_iso2") == "stereoisomer"


def test_is_enumerant_of_rejects_bare_prefix_collisions() -> None:
    """BETA-SCI-013: only known enum suffixes, not bare startswith."""
    assert is_enumerant_of("warfarin", "warfarin_S")
    assert is_enumerant_of("warfarin", "warfarin_S_prot_1")
    assert is_enumerant_of("warfarin_S", "warfarin_S_prot_1")
    assert not is_enumerant_of("warfarin", "warfarin_extra")
    assert not is_enumerant_of("warfarin", "warfarin_analog")
    assert not is_enumerant_of("warfarin", "ibuprofen")


def test_drop_old_rows_sharing_parent_stacked_enumerant() -> None:
    """BETA-SCI-012: merge/clear sees stacked prot+taut as same parent."""
    df_old = pd.DataFrame(
        [
            {"ligand_name": "lig", "best_affinity": -8.0},
            {"ligand_name": "lig_prot_1_taut_2", "best_affinity": -7.5},
            {"ligand_name": "other", "best_affinity": -6.0},
        ]
    )
    kept = drop_old_rows_sharing_parent(df_old, ["lig_prot_2_taut_1"])
    assert kept["ligand_name"].astype(str).tolist() == ["other"]


def test_ligand_id_from_docked_pdbqt_strips_target() -> None:
    path = "/app/results/docked_poses/TargetA/lig_prot_1_taut_2_TargetA_docked.pdbqt"
    assert ligand_id_from_docked_pdbqt(path, "TargetA") == "lig_prot_1_taut_2"
    assert ligand_id_from_docked_pdbqt(path, None) == "lig_prot_1_taut_2_TargetA"


def test_rewrite_admet_names_for_winners_maps_pose_to_parent() -> None:
    """BETA-SCI-010: winning enumerant ADMET Name → collapsed parent."""
    screening = pd.DataFrame(
        [
            {
                "ligand_name": "aspirin",
                "docked_pdbqt": "/tmp/aspirin_prot_2_TargetA_docked.pdbqt",
                "best_affinity": -8.0,
            }
        ]
    )
    admet = pd.DataFrame(
        [
            {"Name": "aspirin_prot_1", "MW": 100, "SMILES": "OLD"},
            {"Name": "aspirin_prot_2", "MW": 200, "SMILES": "WIN"},
            {"Name": "other", "MW": 50, "SMILES": "C"},
        ]
    )
    rewritten = rewrite_admet_names_for_winners(admet, screening, target_name="TargetA")
    names = rewritten["Name"].astype(str).tolist()
    assert "aspirin" in names
    assert "aspirin_prot_2" not in names
    assert "aspirin_prot_1" in names  # loser left for now
    winner = rewritten[rewritten["Name"] == "aspirin"].iloc[0]
    assert winner["MW"] == 200
    assert winner["SMILES"] == "WIN"


def test_match_plip_rows_prefers_pose_ligand_over_other_enumerants() -> None:
    """BETA-SCI-011: attach PLIP for the winning pose, not iloc[-1] sibling."""
    plip = pd.DataFrame(
        [
            {
                "Ligand": "lig_prot_1",
                "Receptor": "TargetA",
                "H_Bond_Residues": "ASP1",
                "Num_Total_Contacts": 1,
            },
            {
                "Ligand": "lig_prot_2",
                "Receptor": "TargetA",
                "H_Bond_Residues": "SER2",
                "Num_Total_Contacts": 9,
            },
        ]
    )
    match = match_plip_rows(plip, "lig", "TargetA", pose_ligand_id="lig_prot_1")
    assert len(match) == 1
    assert match.iloc[0]["H_Bond_Residues"] == "ASP1"


def test_match_plip_rows_rejects_unrelated_bare_prefix() -> None:
    """BETA-SCI-013: warfarin must not pick up warfarin_extra via startswith."""
    plip = pd.DataFrame(
        [
            {"Ligand": "warfarin_extra", "Receptor": "TargetA", "Num_Total_Contacts": 3},
            {"Ligand": "warfarin_S", "Receptor": "TargetA", "Num_Total_Contacts": 5},
        ]
    )
    bare = match_plip_rows(plip, "warfarin", "TargetA")
    assert len(bare) == 1
    assert bare.iloc[0]["Ligand"] == "warfarin_S"

    none = match_plip_rows(
        plip[plip["Ligand"] == "warfarin_extra"],
        "warfarin",
        "TargetA",
    )
    assert none.empty


def test_export_joins_admet_and_plip_after_collapse(monkeypatch, tmp_path) -> None:
    """BETA-SCI-010/011: collapsed parent row joins enumerant ADMET + winning PLIP."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "CollapseJoin")
    from docking_pro.export.report_export import build_export_dataframe
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("CollapseJoin")

    station = tmp_path / "workspaces" / "CollapseJoin"
    pose_dir = station / "results" / "docked_poses" / "TargetA"
    pose_dir.mkdir(parents=True)
    pd.DataFrame(
        [
            {
                "ligand_name": "aspirin",
                "best_affinity": -8.5,
                "success": True,
                "target_name": "TargetA",
                "docked_pdbqt": str(pose_dir / "aspirin_prot_2_TargetA_docked.pdbqt"),
                "scoring_engine": "vina",
            }
        ]
    ).to_csv(pose_dir / "TargetA_screening_results.csv", index=False)

    results = station / "results"
    pd.DataFrame(
        [
            {"Name": "aspirin_prot_1", "SMILES": "LOSE", "MW": 111, "LogP": 1.0, "QED": 0.4, "Lipinski": True},
            {"Name": "aspirin_prot_2", "SMILES": "WIN", "MW": 222, "LogP": 2.0, "QED": 0.6, "Lipinski": True},
        ]
    ).to_csv(results / "admet_profile.csv", index=False)
    pd.DataFrame(
        [
            {
                "Ligand": "aspirin_prot_1",
                "Receptor": "TargetA",
                "H_Bond_Residues": "LOSER(1.0A)",
                "Key_Interactions": "H-bond LOSER",
                "Num_Total_Contacts": 1,
                "Interaction_Score": 1.0,
                "PLIP_Status": "ok",
            },
            {
                "Ligand": "aspirin_prot_2",
                "Receptor": "TargetA",
                "H_Bond_Residues": "WINNER(2.8A)",
                "Key_Interactions": "H-bond WINNER",
                "Num_Total_Contacts": 4,
                "Interaction_Score": 8.0,
                "PLIP_Status": "ok",
            },
        ]
    ).to_csv(results / "interaction_profile.csv", index=False)

    df = build_export_dataframe(collapse_by_parent=False)
    assert len(df) == 1
    assert df.iloc[0]["Ligand_ID"] == "aspirin"
    assert df.iloc[0]["MW"] == 222
    assert df.iloc[0]["SMILES"] == "WIN"
    assert "WINNER" in str(df.iloc[0]["H_Bond_Residues"])
