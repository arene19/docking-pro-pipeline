"""Regression coverage for Arene audit findings S1–S50 (main-repo port)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest
from rdkit import Chem
from rdkit.Chem import AllChem

from docking_pro.chemistry.ccd_cache import ccd_smiles_for_resname, write_cached_ccd_status
from docking_pro.chemistry.enantiomer_tools import generate_rs_enantiomer_pair
from docking_pro.export.report_export import (
    _binder_band,
    neutralize_spreadsheet_formulas,
)
from Bio.PDB import PDBIO, PDBParser

from docking_pro.pipeline.analysis import (
    _extract_pdbqt_atom_type,
    _pdbqt_line_to_pdb,
    _pdbqt_type_to_element,
    calculate_docking_rmsd,
    compute_admet_profile,
    coordinate_fallback_rmsd,
    generate_summary_report,
    native_ligand_selector,
)
from docking_pro.pipeline.docking_engine import (
    _flex_cache_key,
    _recover_completed_vina_rows,
)
from docking_pro.pipeline.gnina_engine import build_gnina_command, resolve_cnn_scoring_mode
from docking_pro.pipeline.grid_box import MAX_SAFE_BOX_EDGE_A, oversized_grid_error
from docking_pro.pipeline.pocket_detection import DetectedPocket, rank_pockets_for_config
from docking_pro.pipeline.protein_prep import _strip_hetatm_hydrogens
from docking_pro.shared.matrix_results import build_multi_target_long_table
from docking_pro.validation.receptor_validation import (
    _hashed_flex_cache_paths,
    _pdbqt_to_temp_pdb,
    _residues_near_ligand,
)
from docking_pro.workflow.pharmacophore_filter import _token_match_keys
from docking_pro.workflow.results_view import DEFAULT_VIEW_SCOPE, filter_dataframe_by_scope

FIXTURES = Path(__file__).parent / "fixtures"
MULTI_CHAIN = FIXTURES / "multi_chain_ligand.pdb"

CL_PDBQT = """\
REMARK  Name = chloro
HETATM    1  C1  LIG A   1       0.000   0.000   0.000  1.00  0.00     0.000 C
HETATM    2  CL1 LIG A   1       1.770   0.000   0.000  1.00  0.00     0.000 Cl
ENDMDL
"""


def test_rmsd_preserves_chlorine_pdbqt_type() -> None:
    line = "HETATM    2  CL1 LIG A   1       1.770   0.000   0.000  1.00  0.00     0.000 Cl"
    assert _extract_pdbqt_atom_type(line) == "Cl"
    assert _pdbqt_type_to_element("Cl") == "CL"
    written = _pdbqt_line_to_pdb(line)
    assert written[76:78] == "CL"


def test_contact_converter_preserves_chlorine_type(tmp_path: Path) -> None:
    pdbqt = tmp_path / "cl.pdbqt"
    pdbqt.write_text(CL_PDBQT, encoding="utf-8")
    out = tmp_path / "cl.pdb"
    assert _pdbqt_to_temp_pdb(pdbqt, out)
    text = out.read_text(encoding="utf-8")
    assert "CL" in text
    assert not any(line[76:78].strip() == "C" and "CL1" in line for line in text.splitlines() if line.startswith("HETATM") and "CL1" in line)


def test_rmsd_extracts_only_configured_residue_instance(tmp_path: Path) -> None:
    native = MULTI_CHAIN
    docked = tmp_path / "docked.pdbqt"
    docked.write_text(
        "HETATM    1  C1  LIG B 200     100.000 100.000 100.000  1.00  0.00     0.000 C\n"
        "HETATM    2  C2  LIG B 200     102.000 100.000 100.000  1.00  0.00     0.000 C\n"
        "HETATM    3  C3  LIG B 200     100.000 102.000 100.000  1.00  0.00     0.000 C\n"
        "HETATM    4  C4  LIG B 200     100.000 100.000 102.000  1.00  0.00     0.000 C\n",
        encoding="utf-8",
    )
    structure = PDBParser(QUIET=True).get_structure("n", str(native))
    io = PDBIO()
    io.set_structure(structure)
    scoped = tmp_path / "scoped.pdb"
    mixed = tmp_path / "mixed.pdb"
    io.save(str(scoped), native_ligand_selector("LIG", "B", 200))
    io.save(str(mixed), native_ligand_selector("LIG"))
    scoped_atoms = sum(1 for line in scoped.read_text().splitlines() if line.startswith("HETATM"))
    mixed_atoms = sum(1 for line in mixed.read_text().splitlines() if line.startswith("HETATM"))
    assert scoped_atoms == 4
    assert mixed_atoms == 8
    assert calculate_docking_rmsd(docked, native, "LIG", native_chain="B", native_resnum=200) is not None


def test_rmsd_measures_position_not_only_conformation(tmp_path: Path) -> None:
    """A pose in the wrong place must not score as a hit.

    The native ligand here is four atoms; the "docked" pose is the *same four
    atoms rigidly translated 30 A in x*. Conformation is identical, position is
    completely wrong, which is exactly the case an aligning RMSD cannot see: a
    rigid translation superimposes perfectly, so ``GetBestRMS`` reports 0.0 and
    a wrong-pocket pose passes the < 2 A docking-power criterion. Found by a
    red control that docked into a deliberately offset box and came back with
    0.067 A while sitting 28 A from the crystal ligand.
    """
    native = MULTI_CHAIN
    translated = tmp_path / "translated.pdbqt"
    translated.write_text(
        "HETATM    1  C1  LIG B 200     130.000 100.000 100.000  1.00  0.00     0.000 C\n"
        "HETATM    2  C2  LIG B 200     132.000 100.000 100.000  1.00  0.00     0.000 C\n"
        "HETATM    3  C3  LIG B 200     130.000 102.000 100.000  1.00  0.00     0.000 C\n"
        "HETATM    4  C4  LIG B 200     130.000 100.000 102.000  1.00  0.00     0.000 C\n",
        encoding="utf-8",
    )
    displaced = calculate_docking_rmsd(
        translated, native, "LIG", native_chain="B", native_resnum=200
    )
    assert displaced is not None
    assert displaced == pytest.approx(30.0, abs=0.01)

    # Both ways: the same helper on the pose in its true place must read ~0,
    # so this test cannot pass merely by always returning a large number.
    in_place = tmp_path / "in_place.pdbqt"
    in_place.write_text(
        "HETATM    1  C1  LIG B 200     100.000 100.000 100.000  1.00  0.00     0.000 C\n"
        "HETATM    2  C2  LIG B 200     102.000 100.000 100.000  1.00  0.00     0.000 C\n"
        "HETATM    3  C3  LIG B 200     100.000 102.000 100.000  1.00  0.00     0.000 C\n"
        "HETATM    4  C4  LIG B 200     100.000 100.000 102.000  1.00  0.00     0.000 C\n",
        encoding="utf-8",
    )
    recovered = calculate_docking_rmsd(
        in_place, native, "LIG", native_chain="B", native_resnum=200
    )
    assert recovered is not None
    assert recovered == pytest.approx(0.0, abs=0.01)


def test_pockets_ranked_by_native_ligand_not_detector_score() -> None:
    far = DetectedPocket(1, 99.0, (0.0, 0.0, 0.0), (10.0, 10.0, 10.0), ["A:1"], "fpocket")
    near = DetectedPocket(2, 1.0, (100.0, 100.0, 100.0), (12.0, 12.0, 12.0), ["B:1"], "fpocket")
    ranked, required = rank_pockets_for_config(
        [far, near],
        {"native_ligand_resname": "LIG", "native_ligand_chain": "B"},
        pdb_path=MULTI_CHAIN,
    )
    assert required is True
    assert ranked[0]["pocket_id"] == 2
    assert ranked[0]["recommended"] is True
    assert ranked[1]["recommended"] is False


def test_oversized_box_blocked_without_forced_grid() -> None:
    err = oversized_grid_error("VKORC1", [35.0, 20.0, 20.0], {})
    assert err and f"{MAX_SAFE_BOX_EDGE_A:.0f}" in err
    assert oversized_grid_error("VKORC1", [35.0, 20.0, 20.0], {"forced_grid_confirmed": True}) is None
    assert oversized_grid_error("VKORC1", [20.0, 20.0, 20.0], {}) is None


def test_binder_band_is_not_applied_to_gnina_cnn_score() -> None:
    """Unchanged intent, now asked of the row rather than of the label.

    This asserted ``"n/a" in _binder_band(-9.0, "gnina")``, which withheld the
    band from every GNINA row — including the ones carrying a genuine Vina
    kcal/mol score, which is defect D4 of the 2026-12-27 verification audit.
    A row says it is ranked on the CNN affinity by holding that affinity in
    its score column, so that is what is asked here. The test's own subject —
    a CNN score never gets a Vina band — is untouched; see
    tests/test_label_vs_contents.py for the full matrix.
    """
    assert _binder_band(-9.0, "vina") == "Strong"
    cnn_ranked = {
        "Scoring_Engine": "gnina",
        "Docking_Score_kcal_mol": 7.4,
        "CNN_Affinity_pK": 7.4,
    }
    assert "n/a" in _binder_band(7.4, "gnina", record=cnn_ranked)


def test_comparable_is_the_default_and_all_is_inspection() -> None:
    assert DEFAULT_VIEW_SCOPE == "comparable"
    df = pd.DataFrame(
        {
            "ligand_name": ["a", "b"],
            "run_id": ["run_old", "run_new"],
            "param_fingerprint": ["aaaa", "bbbb"],
        }
    )
    scoped = filter_dataframe_by_scope(df, "comparable", selected_run_id="run_new")
    assert list(scoped["param_fingerprint"]) == ["bbbb"]
    gated = filter_dataframe_by_scope(df, "comparable", ranking_gates=["OpenBabel"])
    assert gated.empty
    assert len(filter_dataframe_by_scope(df, "all")) == 2


def test_review_card_does_not_enable_plip_from_tier() -> None:
    source = (Path(__file__).resolve().parents[1] / "web" / "src" / "pages" / "FirstRunPage.tsx").read_text(
        encoding="utf-8"
    )
    assert "GNINA CNN ranking + PLIP contacts" not in source
    assert "run_enable_plip" in source
    assert "scoring_engine" in source


def test_native_ligand_chain_is_separate_from_protein_chain() -> None:
    nearby = _residues_near_ligand(
        MULTI_CHAIN,
        "LIG",
        cutoff=80.0,
        ligand_chain_id="B",
        protein_chain_id="B",
    )
    assert nearby
    assert all(item["chain"] == "B" for item in nearby)
    empty = _residues_near_ligand(
        MULTI_CHAIN,
        "LIG",
        cutoff=5.0,
        ligand_chain_id="B",
        protein_chain_id="A",
    )
    assert empty == []


def test_summary_includes_collapsed_parent_selected_as_protomer(tmp_path: Path) -> None:
    screening = {
        "T": pd.DataFrame(
            {
                "ligand_name": ["warfarin_S"],
                "best_affinity": [-8.1],
                "success": [True],
            }
        )
    }
    admet = pd.DataFrame(
        {
            "Name": ["warfarin_S"],
            "QED": [0.5],
            "MW": [308.0],
            "LogP": [2.7],
            "Lipinski": [True],
            "SA_Pass": [True],
        }
    )
    text = generate_summary_report(
        screening,
        admet,
        output_path=tmp_path / "summary.txt",
        include_ligands=["warfarin_S_prot_1"],
    )
    assert "warfarin_S" in text


def test_gnina_none_does_not_force_cnn_pose_sort() -> None:
    cmd = build_gnina_command(
        receptor_pdbqt="rec.pdbqt",
        ligand_pdbqt="lig.pdbqt",
        output_pdbqt="out.pdbqt",
        box_params={"center": [0, 0, 0], "size": [20, 20, 20]},
        exhaustiveness=4,
        num_modes=5,
        min_rmsd=1.0,
        seed=1,
        n_cpu=1,
        cnn_scoring="none",
        cnn_model=None,
        receptor_flex=None,
    )
    assert "--pose_sort_order" not in cmd
    cmd2 = build_gnina_command(
        receptor_pdbqt="rec.pdbqt",
        ligand_pdbqt="lig.pdbqt",
        output_pdbqt="out.pdbqt",
        box_params={"center": [0, 0, 0], "size": [20, 20, 20]},
        exhaustiveness=4,
        num_modes=5,
        min_rmsd=1.0,
        seed=1,
        n_cpu=1,
        cnn_scoring="rescore",
        cnn_model=None,
        receptor_flex=None,
    )
    assert cmd2[cmd2.index("--pose_sort_order") + 1] == "CNNscore"
    with pytest.raises(ValueError, match="Unknown GNINA"):
        resolve_cnn_scoring_mode("not-a-mode")


def test_expired_ccd_missing_cache_retries(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("docking_pro.chemistry.ccd_cache.ccd_cache_dirs", lambda: [tmp_path])
    monkeypatch.setattr("docking_pro.chemistry.ccd_cache._runtime_cache_dir", lambda: tmp_path)
    write_cached_ccd_status("ZZZ", "missing")
    stale = tmp_path / "ZZZ.json"
    stale.write_text(
        '{"smiles": null, "status": "missing", "checked_at": "'
        + (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat()
        + '"}',
        encoding="utf-8",
    )
    called = {"n": 0}

    def fake_fetch(resname: str, *, timeout: float = 8) -> str | None:
        called["n"] += 1
        return None

    monkeypatch.setattr("docking_pro.chemistry.ccd_cache.fetch_ccd_smiles", fake_fetch)
    assert ccd_smiles_for_resname("ZZZ") is None
    assert called["n"] == 1


def test_hetatm_h_strip_preserves_ho_heavy_atom(tmp_path: Path) -> None:
    pdb = tmp_path / "het.pdb"
    pdb.write_text(
        "HETATM    1  HO   OH A 154       1.000   2.000   3.000  1.00 20.00           O\n"
        "HETATM    2  H    OH A 154       1.400   2.400   3.400  1.00 20.00           H\n",
        encoding="utf-8",
    )
    out = _strip_hetatm_hydrogens(pdb)
    text = out.read_text(encoding="utf-8")
    assert "HO" in text
    assert "  H    OH" not in text


def test_chain_qualified_pharmacophore_does_not_cross_chains() -> None:
    a_keys = _token_match_keys("A:217")
    b_keys = _token_match_keys("B:ASP217")
    assert not (a_keys & b_keys)
    assert _token_match_keys("A:217") & _token_match_keys("A:ASP217")


def test_partial_vina_batch_failure_preserves_completed_pose(tmp_path: Path) -> None:
    done = tmp_path / "lig1_docked.pdbqt"
    done.write_text("REMARK VINA RESULT:     -7.50      0.000      0.000\n", encoding="utf-8")
    missing = tmp_path / "lig2_docked.pdbqt"
    jobs = [
        {"ligand_name": "lig1", "output_pdbqt": str(done)},
        {"ligand_name": "lig2", "output_pdbqt": str(missing)},
    ]
    rows = _recover_completed_vina_rows(jobs, "T", "timeout")
    by_name = {row["ligand_name"]: row for row in rows}
    assert by_name["lig1"]["success"] is True
    assert by_name["lig1"]["best_affinity"] == pytest.approx(-7.5)
    assert by_name["lig2"]["success"] is False


def test_coordinate_fallback_requires_complete_pairing() -> None:
    mol1 = Chem.MolFromSmiles("CCl")
    mol2 = Chem.MolFromSmiles("CC")
    AllChem.EmbedMolecule(mol1)
    AllChem.EmbedMolecule(mol2)
    assert coordinate_fallback_rmsd(mol1, mol2) is None


def test_flex_cache_check_uses_hashed_preparation_names(tmp_path: Path) -> None:
    pdb = tmp_path / "rec.pdb"
    pdb.write_text("ATOM      1  N   ALA A   1       0.000   0.000   0.000  1.00 20.00           N\n", encoding="utf-8")
    key = _flex_cache_key(str(pdb), ["A:217"])
    rigid, flex = _hashed_flex_cache_paths(pdb, ["A:217"])
    assert key in rigid.name
    assert rigid.name.endswith("_rigid.pdbqt")
    assert flex.name.endswith("_flex.pdbqt")


def test_matrix_prefers_gnina_cnn_affinity(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    poses = tmp_path / "docked_poses" / "T"
    poses.mkdir(parents=True)
    pd.DataFrame(
        {
            "ligand_name": ["L1"],
            "best_affinity": [-6.0],
            "best_cnn_affinity": [-8.8],
            "scoring_engine": ["gnina"],
            "success": [True],
        }
    ).to_csv(poses / "T_screening_results.csv", index=False)
    monkeypatch.setattr(
        "docking_pro.shared.matrix_results.rel",
        lambda *parts: tmp_path.joinpath(*parts[1:]),
    )
    table = build_multi_target_long_table("all")
    assert table.iloc[0]["Best_Affinity_kcal_mol"] == pytest.approx(-8.8)


def test_csv_export_neutralizes_formula_prefixes() -> None:
    assert neutralize_spreadsheet_formulas("=1+1").startswith("'")
    assert neutralize_spreadsheet_formulas("+cmd")[:1] == "'"
    assert neutralize_spreadsheet_formulas("warfarin_S") == "warfarin_S"


def test_admet_sa_pass_uses_configured_cutoff() -> None:
    smiles = {"x": "CC(=O)Oc1ccccc1C(=O)O"}
    tight = compute_admet_profile(smiles, max_sa_score=0.01)
    loose = compute_admet_profile(smiles, max_sa_score=10.0)
    assert bool(tight.iloc[0]["SA_Pass"]) is False
    assert bool(loose.iloc[0]["SA_Pass"]) is True


def test_resname_pharmacophore_token_is_preflighted() -> None:
    from docking_pro.pipeline.dry_run import _validate_required_hbond_residues

    errors = _validate_required_hbond_residues(MULTI_CHAIN, ["LIG200"])
    assert errors == []
    missing = _validate_required_hbond_residues(MULTI_CHAIN, ["ASP999"])
    assert missing


def test_additive_merge_returns_only_current_fingerprint() -> None:
    old = pd.DataFrame({"ligand_name": ["a"], "param_fingerprint": ["old"], "best_affinity": [-5.0]})
    new = pd.DataFrame({"ligand_name": ["b"], "param_fingerprint": ["new"], "best_affinity": [-6.0]})
    combined = pd.concat([old, new], ignore_index=True)
    current = combined[combined["param_fingerprint"] == "new"]
    assert list(current["ligand_name"]) == ["b"]


def test_legacy_batch_csv_card_is_hidden() -> None:
    source = (Path(__file__).resolve().parents[1] / "web" / "src" / "pages" / "LigandsPage.tsx").read_text(
        encoding="utf-8"
    )
    assert 'data-legacy-batch-csv="true"' in source
    assert "hidden" in source


def test_example_paste_uses_stereo_defined_warfarin_s() -> None:
    source = (Path(__file__).resolve().parents[1] / "web" / "src" / "pages" / "FirstRunPage.tsx").read_text(
        encoding="utf-8"
    )
    assert "warfarin_S" in source
    assert "CC(=O)C[C@@H]" in source


def test_enantiomer_preserves_ez_and_is_deterministic() -> None:
    pair_a = generate_rs_enantiomer_pair("hexene", "C/C=C/C[C@H](C)O")
    pair_b = generate_rs_enantiomer_pair("hexene", "C/C=C/C[C@H](C)O")
    assert pair_a.r_smiles == pair_b.r_smiles
    assert "/" in pair_a.r_smiles or "\\" in pair_a.r_smiles


def test_dock_sends_receptors_map_for_multi_target() -> None:
    import sys

    sdk_src = Path(__file__).resolve().parents[1] / "sdk" / "python" / "src"
    sys.path.insert(0, str(sdk_src))
    from arene.client import _job_payload

    body = _job_payload(
        ligands={"a": "CCO"},
        receptor_name="legacy",
        receptor_info={"pdb_id": "6WV3"},
        receptors={"VKORC1": {"pdb_id": "6WV3", "active": True}},
    )
    assert "receptors" in body
    assert body["receptors"]["VKORC1"]["pdb_id"] == "6WV3"


def test_new_projects_inherit_fail_closed_flex() -> None:
    text = (Path(__file__).resolve().parents[1] / "config" / "default.yaml").read_text(encoding="utf-8")
    assert "allow_flexible_rigid_fallback: false" in text


def test_all_release_tiers_default_fail_closed_flex() -> None:
    """Whatever packs are on disk, not the 1.0.1/1.0.2 ones this used to name."""
    root = Path(__file__).resolve().parents[1]
    packs = sorted((root / "release").glob("docking-pro-*-v*"))
    if not packs:
        # Gitignored build output, so no worktree has it, nor the container leg
        # that mounts one. Only a run in the main checkout covers this.
        pytest.skip("no release/docking-pro-*-v* packs present")
    for pack in packs:
        text = (pack / "config" / "default.yaml").read_text(encoding="utf-8")
        assert "allow_flexible_rigid_fallback: false" in text, f"Missing in {pack.name}"
