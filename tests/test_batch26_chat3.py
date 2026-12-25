"""Batch 26 Chat 3 — high-signal test debt + UI QoL regressions."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest
import yaml
from rdkit import Chem

from docking_pro.chemistry.enantiomer_tools import (
    canonicalize_ligand_smiles,
    count_chiral_centers,
    format_stereocenters,
    generate_rs_enantiomer_pair,
)
from docking_pro.chemistry.ensemble_tools import collapse_ensemble_screening_results
from docking_pro.chemistry.reference_ligands import WARFARIN_R_SMILES, WARFARIN_S_SMILES
from docking_pro.chemistry.tautomer_tools import enumerate_tautomers
from docking_pro.chemistry.vs_metrics import enrichment_factor, roc_auc
from docking_pro.pipeline.run_defaults import DEFAULT_DOCKING_PARAMS, DEFAULT_WORKFLOW, merge_run_defaults
from docking_pro.validation.pdb_validator import PDB_PARSE_FAILED, validate_pdb_file
from docking_pro.validation.smiles_validator import SMILES_SANITIZE_FAILED, validate_smiles

FIXTURE_PDB = Path(__file__).resolve().parent / "fixtures" / "minimal_receptor.pdb"
ROOT = Path(__file__).resolve().parents[1]


# --- P2-012 / P2-020 / P2-023 -------------------------------------------------


def test_canonicalize_ligand_smiles_retains_stereo() -> None:
    """P2-012: chiral SMILES round-trip keeps tetrahedral stereo tags."""
    chiral = "C[C@H](O)C(=O)O"
    canon = canonicalize_ligand_smiles(chiral)
    assert "@" in canon
    mol = Chem.MolFromSmiles(canon)
    Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
    centers = Chem.FindMolChiralCenters(mol, includeUnassigned=False, useLegacyImplementation=False)
    assert centers
    assert all(lab in ("R", "S") for _, lab in centers)

    # Opposite enantiomer must remain distinct after canonicalize.
    opposite = canonicalize_ligand_smiles("C[C@@H](O)C(=O)O")
    assert canon != opposite


def test_format_stereocenters_and_count() -> None:
    """P2-020: format_stereocenters / count_chiral_centers helpers."""
    assert format_stereocenters([]) == "none"
    assert format_stereocenters([(4, "R"), (11, "S")]) == "atom 4:R, atom 11:S"
    assert count_chiral_centers("CCO") == 0
    assert count_chiral_centers("C[C@H](O)C(=O)O") == 1
    assert count_chiral_centers("not-a-smiles") == 0


def test_generate_rs_pair_multi_center_warning() -> None:
    """Multi-center inputs use CIP-at-every-center names, not _R/_S."""
    pair = generate_rs_enantiomer_pair("ephedrine_like", "C[C@H](O)[C@H](C)N")
    assert pair.warnings
    assert any("stereoisomer" in w.lower() or "chiral centers" in w.lower() for w in pair.warnings)
    assert pair.r_name != "ephedrine_like_R"
    assert pair.s_name != "ephedrine_like_S"
    suffixes = {pair.r_name.split("_")[-1], pair.s_name.split("_")[-1]}
    assert all(len(s) >= 2 and set(s) <= {"R", "S"} for s in suffixes)
    assert "atom" in format_stereocenters(pair.r_chiral_centers)


def test_warfarin_r_s_constants_are_enantiomers() -> None:
    """P2-023: WARFARIN_R_SMILES vs S are distinct with opposite CIP."""
    assert WARFARIN_R_SMILES != WARFARIN_S_SMILES
    r_pair = generate_rs_enantiomer_pair("warfarin", WARFARIN_R_SMILES)
    s_pair = generate_rs_enantiomer_pair("warfarin", WARFARIN_S_SMILES)
    assert r_pair.r_smiles == s_pair.r_smiles
    assert r_pair.s_smiles == s_pair.s_smiles
    assert r_pair.r_smiles != r_pair.s_smiles
    r_labs = {lab for _, lab in r_pair.r_chiral_centers}
    s_labs = {lab for _, lab in r_pair.s_chiral_centers}
    assert r_labs == {"R"} or "R" in r_labs
    assert s_labs == {"S"} or "S" in s_labs


# --- P2-018 -------------------------------------------------------------------


def test_roc_auc_all_positive_returns_nan() -> None:
    scores = np.array([-9.0, -8.0, -7.0])
    labels = np.array([1, 1, 1])
    assert np.isnan(roc_auc(scores, labels))


def test_roc_auc_all_negative_returns_nan() -> None:
    scores = np.array([-9.0, -8.0, -7.0])
    labels = np.array([0, 0, 0])
    assert np.isnan(roc_auc(scores, labels))


def test_enrichment_factor_zero_actives_returns_nan() -> None:
    scores = np.array([-10.0, -9.0, -1.0])
    labels = np.array([0, 0, 0])
    assert np.isnan(enrichment_factor(scores, labels))


def test_enrichment_factor_default_fraction_is_one_percent() -> None:
    """Default fraction=0.01: with 100 compounds, top slice is 1 row."""
    scores = np.concatenate([np.array([-10.0]), np.full(99, -1.0)])
    labels = np.concatenate([np.array([1]), np.zeros(99, dtype=int)])
    ef_default = enrichment_factor(scores, labels)
    ef_explicit = enrichment_factor(scores, labels, fraction=0.01)
    assert ef_default == ef_explicit
    # 1 active in top 1 of 100 vs 1/100 overall → EF = 100
    assert ef_default == pytest.approx(100.0)


# --- P2-021 -------------------------------------------------------------------


def test_collapse_ensemble_scoring_worst() -> None:
    """P2-021: scoring='worst' keeps the least-favorable affinity per ligand."""
    df = pd.DataFrame(
        [
            {"ligand_name": "lig1", "best_affinity": -7.0, "ensemble_member": "frame_a"},
            {"ligand_name": "lig1", "best_affinity": -8.5, "ensemble_member": "frame_b"},
        ]
    )
    collapsed = collapse_ensemble_screening_results(df, scoring="worst")
    assert len(collapsed) == 1
    assert collapsed.iloc[0]["best_affinity"] == -7.0
    assert collapsed.iloc[0]["ensemble_member"] == "frame_a"


def test_collapse_ensemble_gnina_prefers_best_cnn_affinity() -> None:
    """P2-021: GNINA path sorts on best_cnn_affinity, highest (pK) first (D2)."""
    df = pd.DataFrame(
        [
            {
                "ligand_name": "lig1",
                "best_affinity": -9.0,
                "best_cnn_affinity": 6.0,
                "ensemble_member": "frame_a",
            },
            {
                "ligand_name": "lig1",
                "best_affinity": -8.0,
                "best_cnn_affinity": 7.5,
                "ensemble_member": "frame_b",
            },
        ]
    )
    # ``scoring="best"`` is explicit now that the default is ``mean``: this test
    # is about the CNN direction, not about which aggregation is the default.
    collapsed = collapse_ensemble_screening_results(df, scoring="best", scoring_engine="gnina")
    assert len(collapsed) == 1
    assert collapsed.iloc[0]["best_cnn_affinity"] == 7.5
    assert collapsed.iloc[0]["ensemble_member"] == "frame_b"


# --- P2-022 -------------------------------------------------------------------


def test_enumerate_tautomers_invalid_smiles_raises() -> None:
    with pytest.raises(ValueError, match="Could not parse SMILES"):
        enumerate_tautomers("??")


# --- P3-014 -------------------------------------------------------------------


def test_merge_run_defaults_fills_and_preserves_overrides() -> None:
    merged = merge_run_defaults(
        {
            "docking_params": {"exhaustiveness": 8},
            "workflow": {"tautomer_enum": True},
            "ligands": {"a": {"smiles": "CCO"}},
        }
    )
    assert merged["docking_params"]["exhaustiveness"] == 8
    assert merged["docking_params"]["num_modes"] == DEFAULT_DOCKING_PARAMS["num_modes"]
    assert merged["workflow"]["tautomer_enum"] is True
    assert merged["workflow"]["physiological_protonation"] == DEFAULT_WORKFLOW["physiological_protonation"]
    assert merged["ligands"]["a"]["smiles"] == "CCO"


def test_validate_pipeline_config_file_missing_and_valid(tmp_path, monkeypatch) -> None:
    from docking_pro.pipeline.dry_run import validate_pipeline_config_file

    missing = validate_pipeline_config_file(tmp_path / "nope.yaml")
    assert missing.errors
    assert "not found" in missing.errors[0].lower()

    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    cfg_path = tmp_path / "cfg.yaml"
    cfg_path.write_text(
        yaml.safe_dump(
            {
                "ligands": {"aspirin": {"smiles": "CC(=O)OC1=CC=CC=C1C(=O)O", "active": True}},
                "receptors": {
                    "T1": {
                        "pdb_id": "6WV3",
                        "chain": "A",
                        "active": True,
                        "native_ligand_resname": "SWF",
                    }
                },
                "docking_params": {"scoring_engine": "vina"},
                "workflow": {},
            }
        ),
        encoding="utf-8",
    )
    result = validate_pipeline_config_file(cfg_path, download_missing_pdb=False)
    # Wrapper must load YAML and return a DryRunResult (may have PDB-missing errors).
    assert isinstance(result.errors, list)
    assert isinstance(result.messages, list)
    assert result.ok is (not result.errors)


# --- P3-012 -------------------------------------------------------------------


def test_cache_manager_remove_csv_row_and_pose_glob(station_cache) -> None:
    """P3-012: remove_csv_row + docked-pose glob + find_archivable_results."""
    from docking_pro.paths import rel
    from docking_pro.workflow.cache_manager import (
        clear_ligand_cache,
        find_archivable_results,
        find_ligand_cache_files,
    )

    pose_dir = rel("results", "docked_poses", "T1")
    pose_dir.mkdir(parents=True, exist_ok=True)
    pose = pose_dir / "clear_me_T1_docked.pdbqt"
    pose.write_text("POSE", encoding="utf-8")
    csv_path = pose_dir / "T1_screening_results.csv"
    pd.DataFrame(
        [
            {"ligand_name": "clear_me", "best_affinity": -7.0},
            {"ligand_name": "keep_me", "best_affinity": -6.0},
        ]
    ).to_csv(csv_path, index=False)
    summary = rel("results", "docking_summary_report.txt")
    summary.parent.mkdir(parents=True, exist_ok=True)
    summary.write_text("summary", encoding="utf-8")

    entries = find_ligand_cache_files("clear_me")
    assert any(e["action"] == "remove_csv_row" for e in entries)
    assert any(e["category"].startswith("Docked pose") for e in entries)

    archivable = find_archivable_results()
    assert str(csv_path) in archivable
    assert str(summary) in archivable

    manifest, errors = clear_ligand_cache("clear_me")
    assert not errors
    assert not pose.exists()
    remaining = pd.read_csv(csv_path)
    assert list(remaining["ligand_name"]) == ["keep_me"]
    assert any(e["action"] == "remove_csv_row" for e in manifest)


@pytest.fixture
def station_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    template = ROOT / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"))
    from docking_pro.paths import clear_paths_cache, set_active_station
    from docking_pro.workspace.manager import create_station, delete_station

    clear_paths_cache()
    station_id = create_station(f"CacheChat3_{tmp_path.name}")
    set_active_station(station_id)
    yield station_id
    set_active_station(None)
    delete_station(station_id)
    clear_paths_cache()


# --- P12-004 ------------------------------------------------------------------


def test_validate_receptor_fixture_pass_and_fail(tmp_path, monkeypatch) -> None:
    """P12-004: validate_receptor end-to-end on fixture PDB (pass + fail)."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root
    from docking_pro.validation.receptor_validation import validate_receptor

    get_project_root.cache_clear()
    clear_paths_cache()

    custom = tmp_path / "custom_ok.pdb"
    custom.write_text(FIXTURE_PDB.read_text(encoding="utf-8"), encoding="utf-8")

    # Pass path: PDB present, native ligand + grid resolve, flex residue exists.
    # Cache_* checks may still fail (not yet built) — those are non-blocking for
    # the science checklist we care about here.
    ok_report = validate_receptor(
        "FixtureTarget",
        {
            "pdb_id": "XXXX",
            "chain": "A",
            "native_ligand_resname": "SWF",
            "custom_pdb_path": str(custom),
            "flexible_residues": ["A:1"],
        },
        download_if_missing=False,
    )
    by_id = {c.check_id: c for c in ok_report.checks}
    assert by_id["pdb_file"].passed
    assert by_id["native_ligand"].passed
    assert by_id["grid_box"].passed
    assert by_id["flex_residues"].passed
    assert ok_report.overall_pass
    assert all(not c.check_id.startswith("cache_") for c in ok_report.checks)

    fail_report = validate_receptor(
        "MissingTarget",
        {
            "pdb_id": "ZZZZ",
            "chain": "A",
            "native_ligand_resname": "SWF",
        },
        download_if_missing=False,
    )
    assert not fail_report.overall_pass
    assert any(c.check_id == "pdb_file" and not c.passed for c in fail_report.checks)

    bad_flex = validate_receptor(
        "FixtureTarget",
        {
            "pdb_id": "XXXX",
            "chain": "A",
            "native_ligand_resname": "SWF",
            "custom_pdb_path": str(custom),
            "flexible_residues": ["A:999"],
        },
        download_if_missing=False,
    )
    flex = next(c for c in bad_flex.checks if c.check_id == "flex_residues")
    assert not flex.passed
    assert not bad_flex.overall_pass


def test_validate_receptor_library_smiles_and_smarter_ref(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root
    from docking_pro.validation.receptor_validation import suggest_ref_ligand, validate_receptor

    get_project_root.cache_clear()
    clear_paths_cache()
    custom = tmp_path / "custom_ok.pdb"
    custom.write_text(FIXTURE_PDB.read_text(encoding="utf-8"), encoding="utf-8")
    ligands = {
        "ibuprofen": {"smiles": "CC(C)Cc1ccc(cc1)C(C)C(=O)O", "active": True},
        "broken": {"smiles": "C(", "active": True},
    }
    report = validate_receptor(
        "FixtureTarget",
        {
            "pdb_id": "XXXX",
            "chain": "A",
            "native_ligand_resname": "SWF",
            "custom_pdb_path": str(custom),
        },
        download_if_missing=False,
        ligands=ligands,
    )
    by_id = {c.check_id: c for c in report.checks}
    assert not by_id["library_smiles"].passed
    assert not report.overall_pass
    assert any("ibuprofen" in w and "chiral" in w.lower() for w in report.warnings)
    # 09#3: an ordinary library compound is NOT a re-dock reference. Returning
    # the first active parseable SMILES made the documented *_ref branch
    # unreachable and produced a guaranteed-FAIL "Re-dock RMSD vs crystal" check
    # on correctly configured receptors.
    name, smi = suggest_ref_ligand("FixtureTarget", {"good": {"smiles": "CCO", "active": True}})
    assert name is None
    assert smi is None
    name, smi = suggest_ref_ligand(
        "FixtureTarget",
        {
            "good": {"smiles": "CCO", "active": True},
            "FixtureTarget_ref": {"smiles": "CC(=O)O", "active": True},
        },
    )
    assert name == "FixtureTarget_ref"
    assert smi == "CC(=O)O"
    name, smi = suggest_ref_ligand(
        "FixtureTarget",
        {"flagged": {"smiles": "CCO", "active": True, "is_reference": True}},
    )
    assert name == "flagged"


# --- P5-011 -------------------------------------------------------------------


def test_smiles_sanitize_error_redacts_exception_text(monkeypatch) -> None:
    """P5-011: user-visible SMILES sanitize errors never include library exc text."""

    def _boom(_mol):
        raise ValueError("INTERNAL_SECRET_VALENCE_DETAIL_xyz")

    monkeypatch.setattr("docking_pro.validation.smiles_validator.Chem.SanitizeMol", _boom)
    result = validate_smiles("CCO")
    assert not result.ok
    assert result.message == SMILES_SANITIZE_FAILED
    assert "INTERNAL_SECRET" not in result.message
    assert "xyz" not in result.message


def test_pdb_parse_error_redacts_exception_text(tmp_path, monkeypatch) -> None:
    path = tmp_path / "bad.pdb"
    path.write_text(
        "ATOM      1  N   ALA A   1      11.104   6.134  -6.504  1.00  0.00           N\nEND\n",
        encoding="utf-8",
    )

    class _BoomParser:
        def __init__(self, *args, **kwargs):
            pass

        def get_structure(self, *args, **kwargs):
            raise RuntimeError("INTERNAL_BIOPYTHON_TRACE_abc")

    monkeypatch.setattr("docking_pro.validation.pdb_validator.PDBParser", _BoomParser)
    result = validate_pdb_file(path)
    assert not result.ok
    assert result.message == PDB_PARSE_FAILED
    assert "INTERNAL_BIOPYTHON" not in result.message


# --- P5-015 -------------------------------------------------------------------


def test_checklist_split_setup_vs_after_first_run() -> None:
    from docking_pro.ui.components.onboarding import _SETUP_LABELS, _checklist_items, _split_checklist_sections

    items = _checklist_items({"ligands": {}, "receptors": {}}, active_station=None)
    setup, after = _split_checklist_sections(items)
    assert {label for label, _, _ in setup} == _SETUP_LABELS
    assert {label for label, _, _ in after} == {
        "Complete a docking run",
        "Export CSV or PDF report",
    }


# --- P6-013 -------------------------------------------------------------------


def test_scores_df_to_vs_template_prefills_ids_and_scores() -> None:
    from docking_pro.ui.components.vs_metrics_panel import scores_df_to_vs_template

    df = pd.DataFrame(
        [
            {"ligand_name": "lig_a", "best_affinity": -8.1},
            {"ligand_name": "lig_b", "best_affinity": -6.2},
        ]
    )
    template = scores_df_to_vs_template(df)
    assert list(template.columns) == ["ligand_id", "score", "label"]
    assert list(template["ligand_id"]) == ["lig_a", "lig_b"]
    assert template["label"].tolist() == ["", ""]
    assert template["score"].tolist() == [-8.1, -6.2]


# --- P6-015 (Chat 1 already landed; regression) --------------------------------


@patch("docking_pro.ui.components.batch_run.st")
def test_show_capped_dataframe_limits_rows(mock_st) -> None:
    from docking_pro.ui.components.batch_run import MAX_BATCH_DISPLAY_ROWS, _show_capped_dataframe

    df = pd.DataFrame({"a": range(MAX_BATCH_DISPLAY_ROWS + 50)})
    _show_capped_dataframe(df)
    mock_st.caption.assert_called_once()
    assert str(MAX_BATCH_DISPLAY_ROWS) in mock_st.caption.call_args[0][0]
    shown = mock_st.dataframe.call_args[0][0]
    assert len(shown) == MAX_BATCH_DISPLAY_ROWS
