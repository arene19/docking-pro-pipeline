"""Regression tests for summary PR 18 — validation and interaction reporting.

Findings fixed here (docs/reviews/09-validation-viz.md):

* 09#3 the Setup checklist re-dock RMSD compared an arbitrary library ligand's
  pose against the crystal native ligand, failing a correct receptor
* 09#4 pocket residues were measured to the ligand's centroid but reported and
  thresholded as a nearest-atom distance
* 09#6 a failed redock was rendered ``[PASS]`` with ``passed: true``
* 09#7 halogen bonds were detected on distance alone, with every protein N
  counted as an acceptor
* 09#8 every protein nitrogen was treated as an H-bond donor, proline backbone
  N included
* 09#9 the hydrophobic whitelist and the formal-charge salt-bridge rule
  under-reported contacts the module claims to mirror from PLIP

Every test in this module fails on ``main`` @ 9e884a7.
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

rdkit_missing = importlib.util.find_spec("rdkit") is None

FIXTURE_PDB = Path(__file__).resolve().parent / "fixtures" / "minimal_receptor.pdb"


# --------------------------------------------------------------------------
# Receptor-PDB helper
# --------------------------------------------------------------------------


class _PdbBuilder:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self._serial = 0

    def atom(
        self,
        name: str,
        resname: str,
        resnum: int,
        xyz,
        element: str,
        chain: str = "A",
        hetatm: bool = False,
    ) -> "_PdbBuilder":
        self._serial += 1
        record = "HETATM" if hetatm else "ATOM  "
        x, y, z = (float(v) for v in xyz)
        # Columns matter: 13-16 name, 17 altLoc, 18-20 resName, 22 chainID,
        # 23-26 resSeq, 31-54 xyz, 77-78 element.
        self.lines.append(
            f"{record}{self._serial:>5} {name:<4} {resname:>3} {chain}{resnum:>4}    "
            f"{x:>8.3f}{y:>8.3f}{z:>8.3f}  1.00  0.00          {element:>2}"
        )
        return self

    def text(self) -> str:
        return "\n".join(self.lines) + "\nEND\n"


def _receptor(builder: _PdbBuilder):
    from docking_pro.viz.pose_interactions import parse_receptor_pdb

    return parse_receptor_pdb(builder.text())


def _types(entries, kind: str):
    return [e for e in entries if e.get("type") == kind]


# --------------------------------------------------------------------------
# 09#4 — pocket residues: nearest atom, not centroid
# --------------------------------------------------------------------------


def test_pocket_residues_measure_to_the_nearest_ligand_atom(tmp_path) -> None:
    """09#4: the ligand was collapsed to one centroid.

    For an elongated ligand, residues packed against its ends sit far from the
    centroid and were dropped, while ``distance_A`` and the check label both
    claim a ligand-to-residue distance. The required ``pocket_contacts`` check
    is built from this list, so a correct pose was scored against a truncated
    or empty residue set.
    """
    from docking_pro.validation.receptor_validation import _residues_near_ligand

    builder = _PdbBuilder()
    # A 16 Å long ligand lying along x, centroid at x = 8.
    for i in range(9):
        builder.atom(f"C{i + 1}", "LIG", 900, (i * 2.0, 0.0, 0.0), "C", hetatm=True)
    # Packed against the far end of the ligand: 3 Å from the last ligand atom,
    # but 8.5 Å from its centroid.
    builder.atom("N", "ARG", 10, (16.0, 3.0, 0.0), "N")
    builder.atom("CA", "ARG", 10, (17.0, 3.2, 0.0), "C")
    # Packed against the middle: close on either metric, so it is the control.
    builder.atom("N", "SER", 20, (8.0, 3.0, 0.0), "N")
    builder.atom("CA", "SER", 20, (9.0, 3.2, 0.0), "C")

    pdb = tmp_path / "elongated.pdb"
    pdb.write_text(builder.text(), encoding="utf-8")

    nearby = _residues_near_ligand(
        pdb, "LIG", cutoff=5.0, ligand_chain_id="A", protein_chain_id="A"
    )
    found = {item["resnum"]: item for item in nearby}

    assert 20 in found, "the control residue should be found on either metric"
    assert 10 in found, "a residue 3 Å from the ligand's far end was dropped"
    assert found[10]["distance_A"] == pytest.approx(3.0, abs=0.05)


# --------------------------------------------------------------------------
# 09#6 — a failed redock is not a pass
# --------------------------------------------------------------------------


@pytest.mark.skipif(rdkit_missing, reason="rdkit required")
def test_failed_redock_is_not_rendered_as_pass(tmp_path, monkeypatch) -> None:
    """09#6: ``passed`` included ``"fail"``.

    The report then printed ``[PASS] Setup native-ligand redock`` with
    ``status=fail RMSD=7.20 Å`` on the next line, and the JSON ``checks`` entry
    carried ``passed: true`` — a pass next to the one check that says the grid
    box or pocket is wrong.
    """
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()

    from docking_pro.validation.receptor_validation import (
        RedockingResult,
        format_report_text,
        save_redocking_result,
        validate_receptor,
    )

    save_redocking_result(
        RedockingResult(
            target_name="FixtureTarget",
            status="fail",
            rmsd_angstrom=7.2,
            native_ligand_resname="SWF",
            native_ligand_chain="A",
            detail="pose not recovered",
            ligand_chemistry_source="ccd",
        )
    )

    custom = tmp_path / "custom_ok.pdb"
    custom.write_text(FIXTURE_PDB.read_text(encoding="utf-8"), encoding="utf-8")
    report = validate_receptor(
        "FixtureTarget",
        {
            "pdb_id": "XXXX",
            "chain": "A",
            "native_ligand_resname": "SWF",
            "custom_pdb_path": str(custom),
        },
        download_if_missing=False,
        ligands={},
    )
    by_id = {c.check_id: c for c in report.checks}
    assert "optional_redock" in by_id
    assert by_id["optional_redock"].passed is False
    text = format_report_text(report)
    assert "[FAIL] Setup native-ligand redock" in text


# --------------------------------------------------------------------------
# 09#3 — the re-dock RMSD check needs the co-crystal ligand
# --------------------------------------------------------------------------


@pytest.mark.skipif(rdkit_missing, reason="rdkit required")
def test_suggest_ref_ligand_does_not_return_an_arbitrary_library_compound() -> None:
    """09#3: the first branch returned the first active parseable SMILES.

    That made the documented ``*_ref`` branch unreachable whenever any active
    ligand parsed, so RMSD was computed for screening compound X's pose against
    crystal ligand Y.
    """
    from docking_pro.validation.receptor_validation import suggest_ref_ligand

    ligands = {
        "screening_cpd_1": {"smiles": "CCO", "active": True},
        "screening_cpd_2": {"smiles": "CCC", "active": True},
        "T1_ref": {"smiles": "CC(=O)O", "active": True},
    }
    name, smiles = suggest_ref_ligand("T1", ligands)
    assert name == "T1_ref"
    assert smiles == "CC(=O)O"

    # With no declared reference and no docked pose, there is nothing to
    # compare against the crystal ligand.
    name, smiles = suggest_ref_ligand("T1", {"screening_cpd_1": {"smiles": "CCO", "active": True}})
    assert name is None
    assert smiles is None


@pytest.mark.skipif(rdkit_missing, reason="rdkit required")
def test_non_reference_pose_does_not_fail_the_checklist(tmp_path, monkeypatch) -> None:
    """09#3: the ``rmsd`` check is required, so a meaningless RMSD failed the receptor.

    ``rmsd`` does not start with ``optional_``, so ``overall_pass`` went False
    and the report printed ``[FAIL] Re-dock RMSD vs crystal <RES>`` for a
    receptor that is set up correctly. Any station that has docked one library
    compound and then opens the checklist saw this.
    """
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()

    from docking_pro.validation.receptor_validation import validate_receptor

    custom = tmp_path / "custom_ok.pdb"
    custom.write_text(FIXTURE_PDB.read_text(encoding="utf-8"), encoding="utf-8")

    # A pose file for an ordinary screening compound.
    pose = rel("results", "docked_poses", "FixtureTarget", "screening_cpd_1_out.pdbqt")
    pose.parent.mkdir(parents=True, exist_ok=True)
    pose.write_text("REMARK pose\n", encoding="utf-8")

    report = validate_receptor(
        "FixtureTarget",
        {
            "pdb_id": "XXXX",
            "chain": "A",
            "native_ligand_resname": "SWF",
            "custom_pdb_path": str(custom),
        },
        ref_ligand_name="screening_cpd_1",
        ref_ligand_smiles="CCO",
        docked_pose_path=str(pose),
        download_if_missing=False,
        ligands={"screening_cpd_1": {"smiles": "CCO", "active": True}},
    )
    by_id = {c.check_id: c for c in report.checks}

    # The comparison still appears, but as an optional_ check, so it cannot fail
    # a correctly configured receptor.
    assert "rmsd" not in by_id
    assert "optional_rmsd" in by_id
    assert by_id["optional_rmsd"].passed is True
    assert "not marked as the co-crystal reference" in by_id["optional_rmsd"].detail
    assert any("not the co-crystal ligand" in w or "no co-crystal reference" in w
               for w in report.warnings)


@pytest.mark.skipif(rdkit_missing, reason="rdkit required")
def test_reference_pose_still_gives_a_required_rmsd_check(tmp_path, monkeypatch) -> None:
    """The fix must not disable the check for a genuine co-crystal reference."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()

    from docking_pro.validation.receptor_validation import validate_receptor

    custom = tmp_path / "custom_ok.pdb"
    custom.write_text(FIXTURE_PDB.read_text(encoding="utf-8"), encoding="utf-8")
    pose = rel("results", "docked_poses", "FixtureTarget", "FixtureTarget_ref_out.pdbqt")
    pose.parent.mkdir(parents=True, exist_ok=True)
    pose.write_text("REMARK pose\n", encoding="utf-8")

    report = validate_receptor(
        "FixtureTarget",
        {
            "pdb_id": "XXXX",
            "chain": "A",
            "native_ligand_resname": "SWF",
            "custom_pdb_path": str(custom),
        },
        ref_ligand_name="FixtureTarget_ref",
        ref_ligand_smiles="CC(=O)O",
        docked_pose_path=str(pose),
        download_if_missing=False,
        ligands={"FixtureTarget_ref": {"smiles": "CC(=O)O", "active": True}},
    )
    by_id = {c.check_id: c for c in report.checks}
    assert "rmsd" in by_id
    assert "optional_rmsd" not in by_id


# --------------------------------------------------------------------------
# 09#7 — halogen bonds are directional
# --------------------------------------------------------------------------


def _chlorobenzene():
    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles("Clc1ccccc1"))
    assert AllChem.EmbedMolecule(mol, randomSeed=11) == 0
    AllChem.MMFFOptimizeMolecule(mol)
    return mol


def _halogen_geometry(mol):
    conf = mol.GetConformer()
    cl = next(a.GetIdx() for a in mol.GetAtoms() if a.GetSymbol() == "Cl")
    carbon = next(n.GetIdx() for n in mol.GetAtomWithIdx(cl).GetNeighbors())
    cl_xyz = np.array(list(conf.GetAtomPosition(cl)), dtype=float)
    c_xyz = np.array(list(conf.GetAtomPosition(carbon)), dtype=float)
    axis = cl_xyz - c_xyz
    axis /= np.linalg.norm(axis)
    # Any unit vector perpendicular to the C-Cl axis.
    seed = np.array([1.0, 0.0, 0.0]) if abs(axis[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    perp = np.cross(axis, seed)
    perp /= np.linalg.norm(perp)
    return cl_xyz, axis, perp


@pytest.mark.skipif(rdkit_missing, reason="rdkit required")
def test_side_on_halogen_contact_is_not_a_halogen_bond() -> None:
    """09#7: the block checked only ``d <= HALOGEN_DIST_MAX``.

    A chlorine packed side-on against a backbone carbonyl — the common case,
    since Cl is also hydrophobic — was reported as a halogen bond, and drawn in
    the interaction diagram next to genuine PLIP-grade contacts.
    """
    from docking_pro.viz.pose_interactions import detect_interactions_geometric

    mol = _chlorobenzene()
    cl_xyz, _axis, perp = _halogen_geometry(mol)

    # Acceptor sitting at ~90 deg to the C-Cl axis: well inside 4.0 Å.
    o_xyz = cl_xyz + perp * 3.2
    builder = _PdbBuilder()
    builder.atom("O", "GLY", 50, o_xyz, "O")
    builder.atom("C", "GLY", 50, o_xyz + perp * 1.23, "C")

    found = _types(detect_interactions_geometric(_receptor(builder), mol), "halogen")
    assert found == [], f"side-on contact reported as a halogen bond: {found}"


@pytest.mark.skipif(rdkit_missing, reason="rdkit required")
def test_linear_halogen_contact_is_still_detected() -> None:
    """The angle tests must not remove genuine sigma-hole contacts."""
    from docking_pro.viz.pose_interactions import detect_interactions_geometric

    mol = _chlorobenzene()
    cl_xyz, axis, perp = _halogen_geometry(mol)

    # Acceptor on the sigma hole: C-Cl...O is ~180 deg.
    o_xyz = cl_xyz + axis * 3.1
    # Its attached carbon placed so X...O-C is ~120 deg.
    # O->Cl is -axis, so O->C at +60 deg from +axis makes the X...A-Y angle 120.
    c_dir = axis * np.cos(np.deg2rad(60.0)) + perp * np.sin(np.deg2rad(60.0))
    builder = _PdbBuilder()
    builder.atom("O", "GLY", 50, o_xyz, "O")
    builder.atom("C", "GLY", 50, o_xyz + c_dir * 1.23, "C")

    found = _types(detect_interactions_geometric(_receptor(builder), mol), "halogen")
    assert len(found) == 1, f"genuine halogen bond lost: {found}"
    assert found[0]["resnr"] == 50


@pytest.mark.skipif(rdkit_missing, reason="rdkit required")
def test_donor_nitrogen_is_not_a_halogen_acceptor() -> None:
    """09#7: ``ra.element in {"O", "N"}`` with no further test.

    Backbone amide N (a donor), LYS NZ and ARG NH1/NH2 (cationic donors) were
    all treated as halogen-bond acceptors.
    """
    from docking_pro.viz.pose_interactions import detect_interactions_geometric

    mol = _chlorobenzene()
    cl_xyz, axis, perp = _halogen_geometry(mol)
    n_xyz = cl_xyz + axis * 3.1
    c_dir = axis * np.cos(np.deg2rad(60.0)) + perp * np.sin(np.deg2rad(60.0))

    builder = _PdbBuilder()
    builder.atom("NZ", "LYS", 60, n_xyz, "N")
    builder.atom("CE", "LYS", 60, n_xyz + c_dir * 1.47, "C")

    found = _types(detect_interactions_geometric(_receptor(builder), mol), "halogen")
    assert found == [], f"a cationic donor N was used as a halogen acceptor: {found}"


# --------------------------------------------------------------------------
# 09#8 — proline backbone N cannot donate
# --------------------------------------------------------------------------


@pytest.mark.skipif(rdkit_missing, reason="rdkit required")
def test_proline_backbone_nitrogen_is_not_an_hbond_donor() -> None:
    """09#8: ``prot_donor`` was ``ra.element == "N"``, unconditionally true.

    Proline's ring nitrogen carries no hydrogen in any protonation state, so
    any ligand acceptor packed against a PRO backbone N was reported as a
    hydrogen bond.
    """
    from rdkit import Chem
    from rdkit.Chem import AllChem

    from docking_pro.viz.pose_interactions import detect_interactions_geometric

    # Acetone: one clean carbonyl acceptor, no donors.
    mol = Chem.AddHs(Chem.MolFromSmiles("CC(C)=O"))
    assert AllChem.EmbedMolecule(mol, randomSeed=5) == 0
    AllChem.MMFFOptimizeMolecule(mol)
    conf = mol.GetConformer()
    o_idx = next(a.GetIdx() for a in mol.GetAtoms() if a.GetSymbol() == "O")
    o_xyz = np.array(list(conf.GetAtomPosition(o_idx)), dtype=float)

    pro = _PdbBuilder()
    pro.atom("N", "PRO", 70, o_xyz + np.array([3.0, 0.0, 0.0]), "N")
    pro.atom("CA", "PRO", 70, o_xyz + np.array([4.2, 0.6, 0.0]), "C")
    assert _types(detect_interactions_geometric(_receptor(pro), mol), "hbond") == []

    # Control: an ASN side-chain amide N at the same distance is a real donor.
    asn = _PdbBuilder()
    asn.atom("ND2", "ASN", 71, o_xyz + np.array([3.0, 0.0, 0.0]), "N")
    asn.atom("CG", "ASN", 71, o_xyz + np.array([4.2, 0.6, 0.0]), "C")
    control = _types(detect_interactions_geometric(_receptor(asn), mol), "hbond")
    assert len(control) == 1, f"a genuine protein donor was lost: {control}"


# --------------------------------------------------------------------------
# 09#9 — hydrophobic neighbours and charged groups
# --------------------------------------------------------------------------


@pytest.mark.skipif(rdkit_missing, reason="rdkit required")
def test_aliphatic_stem_of_a_polar_residue_is_hydrophobic() -> None:
    """09#9(a): the protein side had to be in a 10-residue whitelist.

    PLIP's rule is any carbon whose neighbours are only C/H, so contacts with
    the aliphatic stems of LYS, ARG, GLU, GLN and THR — a large share of real
    pocket packing — were never reported.
    """
    from rdkit import Chem
    from rdkit.Chem import AllChem

    from docking_pro.viz.pose_interactions import detect_interactions_geometric

    mol = Chem.AddHs(Chem.MolFromSmiles("CCCC"))
    assert AllChem.EmbedMolecule(mol, randomSeed=3) == 0
    AllChem.MMFFOptimizeMolecule(mol)
    conf = mol.GetConformer()
    c_idx = [a.GetIdx() for a in mol.GetAtoms() if a.GetSymbol() == "C"]
    anchor = np.array(list(conf.GetAtomPosition(c_idx[1])), dtype=float)

    # LYS CG, bonded only to CB and CD: carbon neighbours only.
    builder = _PdbBuilder()
    builder.atom("CG", "LYS", 80, anchor + np.array([3.6, 0.0, 0.0]), "C")
    builder.atom("CB", "LYS", 80, anchor + np.array([3.6, 1.52, 0.0]), "C")
    builder.atom("CD", "LYS", 80, anchor + np.array([3.6, -1.52, 0.0]), "C")

    found = _types(detect_interactions_geometric(_receptor(builder), mol), "hydrophobic")
    assert len(found) == 1, f"LYS aliphatic stem contact not reported: {found}"
    assert found[0]["resnr"] == 80


@pytest.mark.skipif(rdkit_missing, reason="rdkit required")
def test_carbon_bonded_to_a_heteroatom_is_not_hydrophobic() -> None:
    """09#9(a): TYR CZ (bonded to OH) was counted though it fails PLIP's own test."""
    from rdkit import Chem
    from rdkit.Chem import AllChem

    from docking_pro.viz.pose_interactions import detect_interactions_geometric

    mol = Chem.AddHs(Chem.MolFromSmiles("CCCC"))
    assert AllChem.EmbedMolecule(mol, randomSeed=3) == 0
    AllChem.MMFFOptimizeMolecule(mol)
    conf = mol.GetConformer()
    c_idx = [a.GetIdx() for a in mol.GetAtoms() if a.GetSymbol() == "C"]
    anchor = np.array(list(conf.GetAtomPosition(c_idx[1])), dtype=float)

    builder = _PdbBuilder()
    builder.atom("CZ", "TYR", 90, anchor + np.array([3.6, 0.0, 0.0]), "C")
    builder.atom("OH", "TYR", 90, anchor + np.array([3.6, 1.38, 0.0]), "O")
    # The ring carbons are kept out of contact range so only CZ is in play.
    builder.atom("CE1", "TYR", 90, anchor + np.array([5.0, -1.39, 0.0]), "C")

    found = _types(detect_interactions_geometric(_receptor(builder), mol), "hydrophobic")
    assert [e for e in found if e["protein_atom"] == "CZ"] == [], (
        f"a carbon bonded to OH was reported as hydrophobic: {found}"
    )


@pytest.mark.skipif(rdkit_missing, reason="rdkit required")
def test_neutral_carboxylate_still_forms_a_salt_bridge() -> None:
    """09#9(b): salt bridges required ``GetFormalCharge() != 0`` on the ligand.

    PLIP matches charged *groups*. Docking SMILES are routinely written neutral
    (``C(=O)O``), and in the ``connectivity_only`` path every formal charge is 0
    by construction, so a ligand whose carboxylate clearly bridges to an ARG
    yielded zero salt bridges.
    """
    from rdkit import Chem
    from rdkit.Chem import AllChem

    from docking_pro.viz.pose_interactions import detect_interactions_geometric

    # Propanoic acid, written neutral — as a library SMILES normally is.
    mol = Chem.AddHs(Chem.MolFromSmiles("CCC(=O)O"))
    assert AllChem.EmbedMolecule(mol, randomSeed=9) == 0
    AllChem.MMFFOptimizeMolecule(mol)
    assert all(a.GetFormalCharge() == 0 for a in mol.GetAtoms())

    conf = mol.GetConformer()
    o_idx = [a.GetIdx() for a in mol.GetAtoms() if a.GetSymbol() == "O"]
    o_xyz = np.array(list(conf.GetAtomPosition(o_idx[0])), dtype=float)

    builder = _PdbBuilder()
    builder.atom("NH1", "ARG", 100, o_xyz + np.array([3.0, 0.0, 0.0]), "N")
    builder.atom("CZ", "ARG", 100, o_xyz + np.array([4.3, 0.5, 0.0]), "C")

    found = _types(detect_interactions_geometric(_receptor(builder), mol), "salt_bridge")
    assert len(found) == 1, f"neutral carboxylate bridged to ARG was not reported: {found}"
    assert found[0]["resnr"] == 100
    assert found[0]["ligand_charge"] == "negative"


# --------------------------------------------------------------------------
# The checklist says WHY there is no RMSD, in the same words as the run warning
# --------------------------------------------------------------------------


def _checklist_without_rmsd(tmp_path, monkeypatch, *, ref_smiles, pose_body):
    """Drive ``validate_receptor`` to the branch where no RMSD comes out."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()

    from docking_pro.validation.receptor_validation import validate_receptor

    custom = tmp_path / "custom_ok.pdb"
    custom.write_text(FIXTURE_PDB.read_text(encoding="utf-8"), encoding="utf-8")
    pose = rel("results", "docked_poses", "FixtureTarget", "FixtureTarget_ref_out.pdbqt")
    pose.parent.mkdir(parents=True, exist_ok=True)
    pose.write_text(pose_body, encoding="utf-8")

    report = validate_receptor(
        "FixtureTarget",
        {
            "pdb_id": "XXXX",
            "chain": "A",
            "native_ligand_resname": "SWF",
            "custom_pdb_path": str(custom),
        },
        ref_ligand_name="FixtureTarget_ref",
        ref_ligand_smiles=ref_smiles,
        docked_pose_path=str(pose),
        download_if_missing=False,
        ligands={"FixtureTarget_ref": {"smiles": ref_smiles or "", "active": True}},
    )
    by_id = {c.check_id: c for c in report.checks}
    check = by_id.get("rmsd") or by_id["optional_rmsd"]
    return check.detail


@pytest.mark.skipif(rdkit_missing, reason="rdkit required")
def test_the_checklist_states_a_reason_not_a_file_path(tmp_path, monkeypatch) -> None:
    """It used to print "Could not compute RMSD for <absolute path>".

    A path is not a reason, and this is the screen somebody doing a sanity
    check reads. These two lines in ``receptor_validation`` were asserted
    nowhere until now: the orchestrator tests cover a different call site.
    """
    from docking_pro.pipeline import rmsd_verdict as rv

    detail = _checklist_without_rmsd(
        tmp_path, monkeypatch, ref_smiles="CC(=O)O", pose_body="REMARK pose\n"
    )
    assert detail.startswith(rv.RMSD_NOT_COMPUTED_PREFIX), detail
    assert str(tmp_path) not in detail, "the detail still leaks a filesystem path: " + detail


@pytest.mark.skipif(rdkit_missing, reason="rdkit required")
def test_a_missing_library_smiles_is_not_blamed_on_the_crystal_ligand(
    tmp_path, monkeypatch
) -> None:
    """``ref_ligand_smiles`` is the DOCKED compound's, not the crystal ligand's.

    ``suggest_ref_ligand``'s second branch returns any ligand that merely has a
    pose, SMILES unchecked, so this fires on the ordinary UI path. A first
    version reported its absence as "the crystal ligand SWF's chemistry could
    not be resolved" — a claim about a lookup this path never performs.
    """
    detail = _checklist_without_rmsd(
        tmp_path, monkeypatch, ref_smiles=None, pose_body="REMARK pose\n"
    )
    assert "chemistry could not be resolved" not in detail, detail
    assert "no SMILES stored" in detail, detail

    # Control: with a SMILES present the wording changes, so the assertion
    # above is not passing because the detail never mentions SMILES at all.
    with_smiles = _checklist_without_rmsd(
        tmp_path, monkeypatch, ref_smiles="CC(=O)O", pose_body="REMARK pose\n"
    )
    assert "no SMILES stored" not in with_smiles, with_smiles


@pytest.mark.skipif(rdkit_missing, reason="rdkit required")
def test_the_checklist_names_macrocycle_glue_atoms_when_the_pose_carries_them(
    tmp_path, monkeypatch
) -> None:
    """Both surfaces name the one cause that can be named, in the same words."""
    glued = (
        "MODEL 1\n"
        "HETATM    1  C1  LIG A   1       1.100   0.000   0.000  1.00  0.00     0.000 C\n"
        "HETATM    2  G1  LIG A   1       4.100   0.000   0.000  1.00  0.00     0.000 CG0\n"
        "ENDMDL\n"
    )
    detail = _checklist_without_rmsd(
        tmp_path, monkeypatch, ref_smiles="CC(=O)O", pose_body=glued
    )
    assert "ring-closure pseudo-atoms (CG0)" in detail, detail

    without = _checklist_without_rmsd(
        tmp_path, monkeypatch, ref_smiles="CC(=O)O", pose_body="REMARK pose\n"
    )
    assert "ring-closure" not in without, without
