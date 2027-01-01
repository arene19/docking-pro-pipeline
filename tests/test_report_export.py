"""Tests for export report builder."""

from io import BytesIO

import pandas as pd

from docking_pro.export.limitations import LIMITATIONS_BULLETS, SCIENTIFIC_LIMITATIONS_DOC
from docking_pro.export.report_export import (
    EXPORT_COLUMNS,
    binder_band_value,
    build_export_dataframe,
    build_run_caveats,
    export_csv_bytes,
    export_excel_bytes,
    has_run_caveats,
    resolve_binder_band_column,
    run_caveats_lines,
)


def test_export_merge(monkeypatch, tmp_path):
    root = tmp_path
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(root))
    monkeypatch.setenv("DOCKING_PRO_STATION", "TestStation")
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("TestStation")

    station_root = root / "workspaces" / "TestStation"
    pose_dir = station_root / "results" / "docked_poses" / "VKORC1_Human"
    pose_dir.mkdir(parents=True)
    pd.DataFrame(
        [
            {
                "ligand_name": "warfarin_S",
                "best_affinity": -8.5,
                "success": True,
                "target_name": "VKORC1_Human",
            }
        ]
    ).to_csv(pose_dir / "VKORC1_Human_screening_results.csv", index=False)

    admet_dir = station_root / "results"
    admet_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        [
            {
                "Name": "warfarin_S",
                "SMILES": "CCO",
                "MW": 300,
                "LogP": 2.1,
                "QED": 0.5,
                "Lipinski": True,
                "HBD": 1,
                "HBA": 4,
                "TPSA": 60,
            }
        ]
    ).to_csv(admet_dir / "admet_profile.csv", index=False)

    df = build_export_dataframe()
    assert len(df) == 1
    assert df.iloc[0]["Ligand_ID"] == "warfarin_S"
    assert df.iloc[0]["Docking_Score_kcal_mol"] == -8.5


def test_export_columns_when_empty(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import get_project_root

    get_project_root.cache_clear()
    df = build_export_dataframe()
    for column in (
        "Ligand_ID",
        "Parent_Ligand_ID",
        "Enum_Type",
        "Docking_Score_kcal_mol",
        "Heuristic_Binder_Band",
        "Target",
        "Scoring_Engine",
    ):
        assert column in EXPORT_COLUMNS or column in df.columns
    assert df.empty


def test_export_includes_scoring_engine_and_gnina_primary_score(monkeypatch, tmp_path) -> None:
    root = tmp_path
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(root))
    monkeypatch.setenv("DOCKING_PRO_STATION", "GninaExport")
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("GninaExport")

    station_root = root / "workspaces" / "GninaExport"
    pose_dir = station_root / "results" / "docked_poses" / "TargetA"
    pose_dir.mkdir(parents=True)
    pd.DataFrame(
        [
            {
                "ligand_name": "lig_gnina",
                "best_affinity": -6.0,
                "best_cnn_affinity": -8.2,
                "scoring_engine": "gnina",
                "success": True,
                "target_name": "TargetA",
            }
        ]
    ).to_csv(pose_dir / "TargetA_screening_results.csv", index=False)

    df = build_export_dataframe()
    assert len(df) == 1
    assert df.iloc[0]["Scoring_Engine"] == "gnina"
    assert df.iloc[0]["Docking_Score_kcal_mol"] == -8.2


def test_export_provenance_columns_for_tautomer(monkeypatch, tmp_path) -> None:
    root = tmp_path
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(root))
    monkeypatch.setenv("DOCKING_PRO_STATION", "ProvenanceExport")
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("ProvenanceExport")

    station_root = root / "workspaces" / "ProvenanceExport"
    pose_dir = station_root / "results" / "docked_poses" / "TargetA"
    pose_dir.mkdir(parents=True)
    pd.DataFrame(
        [
            {
                "ligand_name": "aspirin_taut_2",
                "best_affinity": -7.5,
                "success": True,
                "target_name": "TargetA",
                "scoring_engine": "vina",
            }
        ]
    ).to_csv(pose_dir / "TargetA_screening_results.csv", index=False)

    df = build_export_dataframe(collapse_by_parent=False)
    assert df.iloc[0]["Parent_Ligand_ID"] == "aspirin"
    assert df.iloc[0]["Enum_Type"] == "tautomer"


def test_export_provenance_columns_for_protomer(monkeypatch, tmp_path) -> None:
    root = tmp_path
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(root))
    monkeypatch.setenv("DOCKING_PRO_STATION", "ProtomerExport")
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("ProtomerExport")

    station_root = root / "workspaces" / "ProtomerExport"
    pose_dir = station_root / "results" / "docked_poses" / "TargetA"
    pose_dir.mkdir(parents=True)
    pd.DataFrame(
        [
            {
                "ligand_name": "aspirin_prot_1",
                "best_affinity": -7.1,
                "success": True,
                "target_name": "TargetA",
                "scoring_engine": "vina",
            }
        ]
    ).to_csv(pose_dir / "TargetA_screening_results.csv", index=False)

    df = build_export_dataframe(collapse_by_parent=False)
    assert df.iloc[0]["Parent_Ligand_ID"] == "aspirin"
    assert df.iloc[0]["Enum_Type"] == "protomer"


def test_resolve_enum_type_labels() -> None:
    from docking_pro.export.ligand_provenance import resolve_enum_type, resolve_parent_ligand_id

    assert resolve_enum_type("lig") == "original"
    assert resolve_enum_type("lig_taut_2") == "tautomer"
    assert resolve_enum_type("lig_prot_1") == "protomer"
    assert resolve_enum_type("lig_R") == "stereoisomer"
    assert resolve_enum_type("lig_iso3") == "stereoisomer"
    assert resolve_parent_ligand_id("lig_prot_1_taut_2") == "lig"
    assert resolve_parent_ligand_id("lig_iso2") == "lig"


def test_export_merge_legacy_plip_ligand_name(monkeypatch, tmp_path) -> None:
    root = tmp_path
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(root))
    monkeypatch.setenv("DOCKING_PRO_STATION", "LegacyPlip")
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("LegacyPlip")

    station_root = root / "workspaces" / "LegacyPlip"
    pose_dir = station_root / "results" / "docked_poses" / "TargetA"
    pose_dir.mkdir(parents=True)
    pd.DataFrame(
        [
            {
                "ligand_name": "aspirin",
                "best_affinity": -7.2,
                "success": True,
                "target_name": "TargetA",
            }
        ]
    ).to_csv(pose_dir / "TargetA_screening_results.csv", index=False)

    results_dir = station_root / "results"
    pd.DataFrame(
        [
            {
                "Ligand": "aspirin_TargetA",
                "Receptor": "TargetA",
                "H_Bond_Residues": "ASP29(2.8A)",
                "Key_Interactions": "H-bond ASP29",
                "Num_Total_Contacts": 2,
                "Interaction_Score": 4.0,
                "PLIP_Status": "ok",
            }
        ]
    ).to_csv(results_dir / "interaction_profile.csv", index=False)

    df = build_export_dataframe()
    assert len(df) == 1
    assert df.iloc[0]["Ligand_ID"] == "aspirin"
    assert df.iloc[0]["H_Bond_Residues"] == "ASP29(2.8A)"
    assert df.iloc[0]["Num_Total_Contacts"] == 2


def test_export_merge_multi_target_same_ligand_id(monkeypatch, tmp_path) -> None:
    """P6-001/P6-002 regression: duplicate Ligand_ID across targets must not
    merge the wrong PLIP row or docking score."""
    root = tmp_path
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(root))
    monkeypatch.setenv("DOCKING_PRO_STATION", "MultiTargetExport")
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("MultiTargetExport")

    station_root = root / "workspaces" / "MultiTargetExport"
    for target, score, plip_residue in (
        ("TargetA", -8.0, "ASP29(2.8A)"),
        ("TargetB", -6.5, "SER160(3.1A)"),
    ):
        pose_dir = station_root / "results" / "docked_poses" / target
        pose_dir.mkdir(parents=True)
        pd.DataFrame(
            [
                {
                    "ligand_name": "aspirin",
                    "best_affinity": score,
                    "success": True,
                    "target_name": target,
                }
            ]
        ).to_csv(pose_dir / f"{target}_screening_results.csv", index=False)

    results_dir = station_root / "results"
    pd.DataFrame(
        [
            {
                "Ligand": "aspirin",
                "Receptor": "TargetA",
                "H_Bond_Residues": "ASP29(2.8A)",
                "Key_Interactions": "H-bond ASP29",
                "Num_Total_Contacts": 2,
                "Interaction_Score": 4.0,
                "PLIP_Status": "ok",
            },
            {
                "Ligand": "aspirin",
                "Receptor": "TargetB",
                "H_Bond_Residues": "SER160(3.1A)",
                "Key_Interactions": "H-bond SER160",
                "Num_Total_Contacts": 1,
                "Interaction_Score": 2.0,
                "PLIP_Status": "ok",
            },
        ]
    ).to_csv(results_dir / "interaction_profile.csv", index=False)

    df = build_export_dataframe()
    assert len(df) == 2
    by_target = df.set_index("Target")
    assert by_target.loc["TargetA", "Docking_Score_kcal_mol"] == -8.0
    assert by_target.loc["TargetB", "Docking_Score_kcal_mol"] == -6.5
    assert "ASP29" in str(by_target.loc["TargetA", "H_Bond_Residues"])
    assert "SER160" in str(by_target.loc["TargetB", "H_Bond_Residues"])


def test_export_tolerates_corrupt_admet_and_plip(monkeypatch, tmp_path):
    root = tmp_path
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(root))
    monkeypatch.setenv("DOCKING_PRO_STATION", "CorruptExport")
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("CorruptExport")

    station_root = root / "workspaces" / "CorruptExport"
    pose_dir = station_root / "results" / "docked_poses" / "TargetA"
    pose_dir.mkdir(parents=True)
    pd.DataFrame(
        [
            {
                "ligand_name": "aspirin",
                "best_affinity": -7.2,
                "success": True,
                "target_name": "TargetA",
            }
        ]
    ).to_csv(pose_dir / "TargetA_screening_results.csv", index=False)

    results_dir = station_root / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / "admet_profile.csv").write_text("not,a,valid\n1,2", encoding="utf-8")
    (results_dir / "interaction_profile.csv").write_text("{broken json", encoding="utf-8")

    df = build_export_dataframe()
    assert len(df) == 1
    assert df.iloc[0]["Ligand_ID"] == "aspirin"
    assert df.iloc[0]["Docking_Score_kcal_mol"] == -7.2


def test_export_admet_scoped_to_latest_run(monkeypatch, tmp_path) -> None:
    root = tmp_path
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(root))
    monkeypatch.setenv("DOCKING_PRO_STATION", "ScopeStation")
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("ScopeStation")

    station_root = root / "workspaces" / "ScopeStation"
    pose_dir = station_root / "results" / "docked_poses" / "TargetA"
    pose_dir.mkdir(parents=True)
    pd.DataFrame(
        [
            {
                "ligand_name": "aspirin",
                "best_affinity": -7.0,
                "success": True,
                "target_name": "TargetA",
                "run_id": "run_old",
            },
            {
                "ligand_name": "aspirin",
                "best_affinity": -8.0,
                "success": True,
                "target_name": "TargetA",
                "run_id": "run_new",
            },
        ]
    ).to_csv(pose_dir / "TargetA_screening_results.csv", index=False)

    results_dir = station_root / "results"
    results_dir.mkdir(parents=True, exist_ok=True)
    (station_root / "runs").mkdir(parents=True, exist_ok=True)
    (station_root / "runs" / "run_new").mkdir(parents=True, exist_ok=True)
    (station_root / "runs" / "run_new" / "manifest.json").write_text(
        '{"run_id":"run_new","status":"completed"}', encoding="utf-8"
    )

    pd.DataFrame(
        [
            {"Name": "aspirin", "SMILES": "OLD", "MW": 100},
            {"Name": "aspirin", "SMILES": "NEW", "MW": 200},
        ]
    ).to_csv(results_dir / "admet_profile.csv", index=False)

    df = build_export_dataframe(view_scope="selected", selected_run_id="run_new")
    assert len(df) == 1
    assert df.iloc[0]["MW"] == 200


def test_export_columns_use_heuristic_admet_names() -> None:
    """Regression guard for P7-004: ADMET columns must be the heuristic_* names.

    ``pdf_export.py`` must read the same column names that
    ``build_export_dataframe`` actually produces, not the legacy
    hERG_risk/cyp_inhibition_risk/logS_estimate names.
    """
    assert "heuristic_hERG_risk" in EXPORT_COLUMNS
    assert "heuristic_cyp_inhibition_risk" in EXPORT_COLUMNS
    assert "heuristic_logS_estimate" in EXPORT_COLUMNS
    assert "hERG_risk" not in EXPORT_COLUMNS
    assert "cyp_inhibition_risk" not in EXPORT_COLUMNS
    assert "logS_estimate" not in EXPORT_COLUMNS


def test_export_csv_bytes_includes_limitations_metadata() -> None:
    """P7-005/P7-009: CSV exports must carry limitations and export metadata."""
    df = pd.DataFrame(
        [
            {
                "Ligand_ID": "aspirin",
                "Docking_Score_kcal_mol": -7.2,
                "Heuristic_Binder_Band": "Weak",
            }
        ]
    )
    csv_bytes = export_csv_bytes(df)
    text = csv_bytes.decode("utf-8")

    lines = text.splitlines()
    comment_lines = [line for line in lines if line.startswith("#")]
    assert comment_lines, "expected leading comment metadata lines in CSV export"
    comment_text = "\n".join(comment_lines)
    assert "app_version:" in comment_text
    assert "tier:" in comment_text
    assert "run_id:" in comment_text
    assert "generated_at:" in comment_text
    assert SCIENTIFIC_LIMITATIONS_DOC in comment_text
    for bullet in LIMITATIONS_BULLETS:
        snippet = " ".join(bullet.split()[:6])
        assert snippet in comment_text.replace("\n", " ")

    # The metadata header must not corrupt the underlying data: parsing with
    # comment="#" should recover the original rows.
    reparsed = pd.read_csv(BytesIO(csv_bytes), comment="#")
    assert len(reparsed) == 1
    assert reparsed.iloc[0]["Ligand_ID"] == "aspirin"
    assert reparsed.iloc[0]["Heuristic_Binder_Band"] == "Weak"


def test_resolve_binder_band_column_prefers_export_name() -> None:
    export_df = pd.DataFrame({"Heuristic_Binder_Band": ["Strong"]})
    legacy_df = pd.DataFrame({"Binder_Strength": ["Weak"]})
    assert resolve_binder_band_column(export_df) == "Heuristic_Binder_Band"
    assert resolve_binder_band_column(legacy_df) == "Binder_Strength"
    assert resolve_binder_band_column(pd.DataFrame({"Ligand_ID": ["x"]})) is None


def test_binder_band_value_reads_either_column() -> None:
    export_row = pd.Series({"Heuristic_Binder_Band": "Medium"})
    legacy_row = pd.Series({"Binder_Strength": "Weak"})
    assert binder_band_value(export_row) == "Medium"
    assert binder_band_value(legacy_row) == "Weak"
    assert binder_band_value(pd.Series({"Ligand_ID": "aspirin"})) == "Unknown"


def _write_manifest(root, run_id: str, manifest: dict) -> None:
    import json

    run_dir = root / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_build_run_caveats_defaults_when_no_run_id(no_development_licence) -> None:
    caveats = build_run_caveats(None)
    assert caveats["warnings"] == []
    assert caveats["status"] is None
    assert has_run_caveats(caveats) is False


def test_build_run_caveats_reads_warnings_status_and_hbond_skips(monkeypatch, tmp_path) -> None:
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_STATION", raising=False)
    set_active_station(None)
    get_project_root.cache_clear()
    clear_paths_cache()

    _write_manifest(
        tmp_path,
        "run_caveat_test",
        {
            "run_id": "run_caveat_test",
            "status": "completed_with_errors",
            "error": "Target TargetB failed and was skipped: boom",
            "warnings": ["Meeko fallback used for lig1", "Multi-fragment SMILES desalted for lig2"],
            "workflow": {"post_dock_hbond_skips": ["lig3 on TargetA: missing required H-bond to ASP29"]},
        },
    )

    caveats = build_run_caveats("run_caveat_test")
    assert caveats["status"] == "completed_with_errors"
    assert "boom" in caveats["error"]
    assert len(caveats["warnings"]) == 2
    assert len(caveats["post_dock_hbond_skips"]) == 1
    assert has_run_caveats(caveats) is True

    lines = run_caveats_lines(caveats)
    assert any("Run status: completed_with_errors" in line for line in lines)
    assert any("Meeko fallback" in line for line in lines)
    assert any("missing required H-bond" in line for line in lines)


def test_build_run_caveats_missing_manifest_returns_defaults(monkeypatch, tmp_path, no_development_licence) -> None:
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_STATION", raising=False)
    set_active_station(None)
    get_project_root.cache_clear()
    clear_paths_cache()

    caveats = build_run_caveats("run_does_not_exist")
    assert caveats["warnings"] == []
    assert has_run_caveats(caveats) is False


def test_export_csv_bytes_includes_run_caveats_when_present(monkeypatch, tmp_path) -> None:
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_STATION", raising=False)
    set_active_station(None)
    get_project_root.cache_clear()
    clear_paths_cache()

    _write_manifest(
        tmp_path,
        "run_csv_caveat",
        {"run_id": "run_csv_caveat", "status": "completed", "warnings": ["OpenBabel fallback used for lig1"]},
    )

    df = pd.DataFrame([{"Ligand_ID": "lig1", "Docking_Score_kcal_mol": -7.0}])
    csv_bytes = export_csv_bytes(df, selected_run_id="run_csv_caveat")
    text = csv_bytes.decode("utf-8")
    assert "Run caveats" in text
    assert "OpenBabel fallback used for lig1" in text


def test_export_csv_bytes_states_no_caveats_when_clean(monkeypatch, tmp_path, no_development_licence) -> None:
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_STATION", raising=False)
    set_active_station(None)
    get_project_root.cache_clear()
    clear_paths_cache()

    _write_manifest(tmp_path, "run_clean", {"run_id": "run_clean", "status": "completed"})

    df = pd.DataFrame([{"Ligand_ID": "lig1", "Docking_Score_kcal_mol": -7.0}])
    csv_bytes = export_csv_bytes(df, selected_run_id="run_clean")
    text = csv_bytes.decode("utf-8")
    assert "Run caveats: none recorded for this run." in text


def test_export_excel_bytes_includes_run_caveats_sheet(monkeypatch, tmp_path) -> None:
    from openpyxl import load_workbook

    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_STATION", raising=False)
    set_active_station(None)
    get_project_root.cache_clear()
    clear_paths_cache()

    _write_manifest(
        tmp_path,
        "run_xlsx_caveat",
        {"run_id": "run_xlsx_caveat", "status": "completed", "warnings": ["Desalted lig2 (salt form)"]},
    )

    df = pd.DataFrame([{"Ligand_ID": "lig2", "Docking_Score_kcal_mol": -6.5}])
    xlsx_bytes = export_excel_bytes(df, selected_run_id="run_xlsx_caveat")
    workbook = load_workbook(BytesIO(xlsx_bytes))
    assert "Run Caveats" in workbook.sheetnames
    caveats_sheet = workbook["Run Caveats"]
    values = [cell.value for row in caveats_sheet.iter_rows() for cell in row if cell.value]
    assert any("Desalted lig2" in str(v) for v in values)
