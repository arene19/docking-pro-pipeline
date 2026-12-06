"""Per-pose viewer data, interaction diagram and pose exports (SDF / PyMOL)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pytest

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("rdkit") is None or importlib.util.find_spec("meeko") is None,
    reason="rdkit and meeko required",
)

HEADERS = {"X-API-Key": "test-workspace-key"}
# Benzoate anion: one aromatic ring and one charged carboxylate.
LIGAND_SMILES = "[O-]C(=O)c1ccccc1"


def _ligand_pdbqt(n_models: int = 2) -> tuple[str, object]:
    """A Meeko-written pose file (with REMARK SMILES) and the RDKit mol it came from."""
    from meeko import MoleculePreparation, PDBQTWriterLegacy
    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles(LIGAND_SMILES))
    AllChem.EmbedMolecule(mol, randomSeed=7)
    AllChem.MMFFOptimizeMolecule(mol)
    setups = MoleculePreparation().prepare(mol)
    body, ok, err = PDBQTWriterLegacy.write_string(setups[0])
    assert ok, err
    models = []
    for i in range(n_models):
        models.append(f"MODEL {i + 1}\nREMARK VINA RESULT:    {-7.5 + i:.3f}      0.000      0.000\n{body}ENDMDL\n")
    return "".join(models), mol


def _receptor_around(mol) -> str:
    """Hand-placed residues: LYS NZ near O-, SER OG H-bond, PHE ring stacked, LEU contact."""
    conf = mol.GetConformer()
    pos = lambda i: np.array(list(conf.GetAtomPosition(i)))  # noqa: E731
    o_minus = next(a.GetIdx() for a in mol.GetAtoms() if a.GetFormalCharge() == -1)
    o_dbl = next(
        a.GetIdx() for a in mol.GetAtoms() if a.GetSymbol() == "O" and a.GetFormalCharge() == 0
    )
    ring = [a.GetIdx() for a in mol.GetAtoms() if a.GetIsAromatic()]
    ring_xyz = np.array([pos(i) for i in ring])
    center = ring_xyz.mean(axis=0)
    _, _, vt = np.linalg.svd(ring_xyz - center)
    normal = vt[2]
    carb_c = next(a.GetIdx() for a in mol.GetAtoms() if a.GetSymbol() == "C" and not a.GetIsAromatic())
    out_dir = pos(o_minus) - pos(carb_c)
    out_dir /= np.linalg.norm(out_dir)
    lines = []
    serial = 0

    def atom(name, resn, resi, xyz, elem):
        nonlocal serial
        serial += 1
        lines.append(
            f"ATOM  {serial:>5} {name:<4} {resn} A{resi:>4}    {xyz[0]:8.3f}{xyz[1]:8.3f}{xyz[2]:8.3f}  1.00  0.00          {elem:>2}"
        )

    atom("NZ", "LYS", 10, pos(o_minus) + out_dir * 3.0, "N")
    side = np.cross(out_dir, normal)
    atom("OG", "SER", 20, pos(o_dbl) + (pos(o_dbl) - pos(carb_c)) / np.linalg.norm(pos(o_dbl) - pos(carb_c)) * 2.8, "O")
    # PHE ring: same shape as the ligand ring, shifted 3.8 Å along the ring normal.
    for name, xyz in zip(("CG", "CD1", "CE1", "CZ", "CE2", "CD2"), ring_xyz):
        atom(name, "PHE", 30, xyz + normal * 3.8, "C")
    far_c = max(ring, key=lambda i: np.linalg.norm(pos(i) - pos(carb_c)))
    atom("CD1", "LEU", 40, pos(far_c) + (pos(far_c) - center) / np.linalg.norm(pos(far_c) - center) * 3.7, "C")
    atom("CA", "GLY", 99, center + side * 30.0, "C")  # far away, not in the pocket
    return "\n".join(lines) + "\nEND\n"


@pytest.fixture()
def pose_files(tmp_path):
    text, mol = _ligand_pdbqt()
    pdbqt = tmp_path / "benzoate_T1_docked.pdbqt"
    pdbqt.write_text(text, encoding="utf-8")
    from docking_pro.viz import pose_interactions as pi

    pose = pi.load_pose(pdbqt, 0)
    assert pose is not None
    return pdbqt, _receptor_around(pose.mol), pose


def test_ad_type_mapping_is_elements_not_types() -> None:
    from docking_pro.viz.pose_interactions import ad_type_to_element, pdbqt_line_to_pdb

    assert ad_type_to_element("A") == "C"
    assert ad_type_to_element("OA") == "O"
    assert ad_type_to_element("HD") == "H"
    assert ad_type_to_element("NA") == "N"
    assert ad_type_to_element("Cl") == "Cl"
    line = "ATOM      1  C1  UNL     1       1.000   2.000   3.000  1.00  0.00     0.000 A \n"
    assert pdbqt_line_to_pdb(line).rstrip().endswith(" C")
    cl = "ATOM      2 CL1  UNL     1       1.000   2.000   3.000  1.00  0.00     0.000 Cl\n"
    assert pdbqt_line_to_pdb(cl).rstrip().endswith("CL")


def test_load_pose_uses_meeko_smiles_and_reads_scores(pose_files) -> None:
    pdbqt, _rec, pose = pose_files
    from rdkit import Chem

    from docking_pro.viz import pose_interactions as pi

    assert pose.bond_source == "pdbqt_smiles"
    assert pose.model_count == 2
    assert pose.scores["vina_kcal_mol"] == pytest.approx(-7.5)
    assert Chem.MolToSmiles(Chem.RemoveHs(pose.mol)) == Chem.CanonSmiles(LIGAND_SMILES)
    second = pi.load_pose(pdbqt, 1)
    assert second.scores["vina_kcal_mol"] == pytest.approx(-6.5)


def test_load_pose_without_smiles_falls_back_to_template(tmp_path, pose_files) -> None:
    pdbqt, _rec, _pose = pose_files
    stripped = "\n".join(l for l in pdbqt.read_text().splitlines() if "REMARK SMILES" not in l)
    bare = tmp_path / "bare.pdbqt"
    bare.write_text(stripped + "\n", encoding="utf-8")
    from docking_pro.viz import pose_interactions as pi

    with_hint = pi.load_pose(bare, 0, smiles_hint="OC(=O)c1ccccc1")
    assert with_hint is not None and with_hint.bond_source == "smiles_template"
    no_hint = pi.load_pose(bare, 0)
    assert no_hint is not None and no_hint.bond_source == "connectivity_only"
    assert no_hint.warnings, "connectivity-only poses must say so"


def test_geometric_detector_finds_each_placed_contact(pose_files) -> None:
    _pdbqt, receptor, pose = pose_files
    from docking_pro.viz import pose_interactions as pi

    found = pi.detect_interactions_geometric(pi.parse_receptor_pdb(receptor), pose.mol)
    kinds = {(i["type"], i["resname"]) for i in found}
    assert ("salt_bridge", "LYS") in kinds
    assert ("hbond", "SER") in kinds
    assert ("pi_stacking", "PHE") in kinds
    assert ("hydrophobic", "LEU") in kinds
    assert not any(i["resname"] == "GLY" for i in found)
    stack = next(i for i in found if i["type"] == "pi_stacking")
    assert stack["stacking"] == "parallel"
    assert len(stack["ligand_atoms"]) == 6
    for item in found:
        assert len(item["protein_point"]) == 3 and len(item["ligand_point"]) == 3


def test_pocket_residues_excludes_far_residues(pose_files) -> None:
    _pdbqt, receptor, pose = pose_files
    from docking_pro.viz import pose_interactions as pi

    pocket = pi.pocket_residues(pi.parse_receptor_pdb(receptor), pose.heavy_coords())
    labels = {r["label"] for r in pocket}
    assert {"A:LYS10", "A:SER20", "A:PHE30", "A:LEU40"} <= labels
    assert "A:GLY99" not in labels


def test_ligand_2d_ids_point_at_heavy_atoms(pose_files) -> None:
    _pdbqt, _rec, pose = pose_files
    from docking_pro.viz import pose_interactions as pi

    layout = pi.ligand_2d(pose.mol)
    heavy = {a.GetIdx() for a in pose.mol.GetAtoms() if a.GetAtomicNum() > 1}
    assert {a["id"] for a in layout["atoms"]} == heavy
    assert len(layout["bonds"]) == 9
    assert any(b["order"] == 1.5 for b in layout["bonds"])


def test_sdf_block_has_scores_and_clean_properties(pose_files) -> None:
    _pdbqt, _rec, pose = pose_files
    from rdkit import Chem

    from docking_pro.viz import pose_interactions as pi

    block = pi.pose_sdf_block(pose, "benzoate", {"Pose_Vina_Score_kcal_mol": -7.5, "bad key\n": "a\n\nb", "empty": None})
    assert block.endswith("$$$$\n")
    mol = Chem.MolFromMolBlock(block)
    assert mol is not None
    supplier = Chem.SDMolSupplier()
    supplier.SetData(block)
    rec = next(iter(supplier))
    assert rec.GetProp("Pose_Vina_Score_kcal_mol") == "-7.5"
    assert rec.GetProp("bad_key") == "a b"
    assert not rec.HasProp("empty")
    assert not rec.HasProp("meeko")


def test_pymol_script_embeds_data_and_focuses_pocket(pose_files) -> None:
    _pdbqt, receptor, pose = pose_files
    from rdkit import Chem

    from docking_pro.viz import pose_interactions as pi

    pocket = pi.pocket_residues(pi.parse_receptor_pdb(receptor), pose.heavy_coords())
    script = pi.pymol_script(
        receptor_name="T1",
        receptor_pdb=receptor,
        poses=[("benzoate pose1", Chem.MolToMolBlock(pose.mol)), ("benzoate pose1", "x")],
        pocket_selection=pocket,
        title="t",
    )
    assert "cmd.read_pdbstr(" in script and "'T1'" in script
    assert "'benzoate_pose1'" in script and "'benzoate_pose1_2'" in script
    assert "select pocket, T1 and (" in script
    assert "orient benzoate_pose1 or benzoate_pose1_2" in script
    assert "disable benzoate_pose1_2" in script
    # The embedded python block must compile.
    body = script.split("\npython\n", 1)[1].split("\npython end\n", 1)[0]
    compile(body, "<pml>", "exec")


# ----------------------------------------------------------------- routes


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-workspace-key")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from docking_pro.api.workspace_routes import create_workspace_router
    from docking_pro.paths import clear_paths_cache
    from docking_pro.viz import pose_interactions as pi

    # Deterministic: use the built-in rules even where PLIP is installed.
    monkeypatch.setattr(pi, "plip_available", lambda: False)
    clear_paths_cache()
    app = FastAPI()
    app.include_router(create_workspace_router())
    return TestClient(app)


def _station_with_pose(client, tmp_path, *, manifest: dict | None = None) -> str:
    created = client.post("/stations", json={"name": "Pose Station", "description": "t"}, headers=HEADERS)
    assert created.status_code == 201, created.text
    station_id = created.json()["id"]
    root = tmp_path / "workspaces" / station_id
    text, _mol = _ligand_pdbqt()
    pose_dir = root / "results" / "docked_poses" / "T1"
    pose_dir.mkdir(parents=True, exist_ok=True)
    pdbqt = pose_dir / "benzoate_T1_docked.pdbqt"
    pdbqt.write_text(text, encoding="utf-8")
    from docking_pro.viz import pose_interactions as pi

    receptor = _receptor_around(pi.load_pose(pdbqt, 0).mol)
    rec_dir = root / "proteins" / "protonated"
    rec_dir.mkdir(parents=True, exist_ok=True)
    (rec_dir / "T1_chainA_protonated.pdb").write_text(receptor, encoding="utf-8")
    if manifest is not None:
        import json

        run_dir = root / "runs" / "run_20260101_000000"
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return station_id


def test_pose_pdb_returns_pocket_and_scores(client, tmp_path) -> None:
    station_id = _station_with_pose(client, tmp_path)
    res = client.get(
        f"/stations/{station_id}/poses/T1/benzoate_T1_docked/pdb?include_receptor=true", headers=HEADERS
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["scores"]["vina_kcal_mol"] == pytest.approx(-7.5)
    assert body["ligand_center"] and len(body["ligand_center"]) == 3
    labels = {r["label"] for r in body["pocket_residues"]}
    assert "A:PHE30" in labels and "A:GLY99" not in labels
    assert body["run_context"] == {}
    # Element column holds elements, never AutoDock types such as "A" or "OA".
    elements = {line[76:78].strip() for line in body["ligand_pdb"].splitlines()}
    assert elements <= {"C", "O", "H"}


def test_pose_pdb_reads_optional_run_context(client, tmp_path) -> None:
    manifest = {
        "warnings": ["Target T1 used a fallback grid", "Target T9 failed"],
        "targets": {"T1": {"binding_site_source": "co-crystal ligand", "prep_steps_applied": ["protonate pH 7.4"]}},
    }
    station_id = _station_with_pose(client, tmp_path, manifest=manifest)
    res = client.get(
        f"/stations/{station_id}/poses/T1/benzoate_T1_docked/pdb?run_id=run_20260101_000000", headers=HEADERS
    )
    assert res.status_code == 200, res.text
    ctx = res.json()["run_context"]
    assert ctx["binding_site_source"] == "co-crystal ligand"
    assert ctx["prep_steps_applied"] == ["protonate pH 7.4"]
    assert ctx["warnings"] == ["Target T1 used a fallback grid"]


def test_pose_interactions_route(client, tmp_path) -> None:
    station_id = _station_with_pose(client, tmp_path)
    res = client.get(f"/stations/{station_id}/poses/T1/benzoate_T1_docked/interactions", headers=HEADERS)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["engine"] == "geometric"
    assert body["bond_source"] == "pdbqt_smiles"
    types = {i["type"] for i in body["interactions"]}
    assert {"hbond", "hydrophobic", "pi_stacking", "salt_bridge"} <= types
    atom_ids = {a["id"] for a in body["ligand_2d"]["atoms"]}
    for item in body["interactions"]:
        assert set(item["ligand_atoms"]) <= atom_ids
    missing = client.get(f"/stations/{station_id}/poses/T1/nope/interactions", headers=HEADERS)
    assert missing.status_code == 404


def test_poses_sdf_for_one_pose_has_scores(client, tmp_path) -> None:
    station_id = _station_with_pose(client, tmp_path)
    res = client.get(
        f"/stations/{station_id}/exports/poses.sdf?target=T1&stem=benzoate_T1_docked&models=0,1",
        headers=HEADERS,
    )
    assert res.status_code == 200, res.text
    assert res.headers.get("X-Arene-Export-Empty") is None
    assert res.headers["X-Arene-Export-Count"] == "2"
    assert res.headers["content-disposition"].endswith('.sdf"')
    from rdkit import Chem

    supplier = Chem.SDMolSupplier()
    supplier.SetData(res.text)
    mols = [m for m in supplier]
    assert len(mols) == 2
    assert [m.GetProp("Pose_Rank") for m in mols] == ["1", "2"]
    assert mols[1].GetProp("Pose_Vina_Score_kcal_mol") == "-6.5"
    assert mols[0].GetProp("Target") == "T1"


def test_pymol_export_for_one_pose(client, tmp_path) -> None:
    station_id = _station_with_pose(client, tmp_path)
    res = client.get(
        f"/stations/{station_id}/exports/pymol.pml?target=T1&stem=benzoate_T1_docked&models=0",
        headers=HEADERS,
    )
    assert res.status_code == 200, res.text
    assert res.headers["content-disposition"].endswith('.pml"')
    assert "cmd.read_pdbstr(" in res.text
    assert "benzoate_T1_pose1" in res.text
    assert "select pocket" in res.text


def test_scope_exports_with_no_rows_report_empty_with_reason(client, tmp_path) -> None:
    created = client.post("/stations", json={"name": "Empty", "description": "t"}, headers=HEADERS)
    station_id = created.json()["id"]
    for path in ("exports/poses.sdf", "exports/pymol.pml", "exports/report.csv"):
        res = client.get(f"/stations/{station_id}/{path}", headers=HEADERS)
        assert res.status_code == 200, (path, res.text)
        assert res.headers.get("X-Arene-Export-Empty") == "1", path
        assert res.headers.get("X-Arene-Export-Empty-Reason"), path
        assert res.content == b""


def test_explicit_pose_export_requires_target(client, tmp_path) -> None:
    station_id = _station_with_pose(client, tmp_path)
    res = client.get(f"/stations/{station_id}/exports/poses.sdf?stem=benzoate_T1_docked", headers=HEADERS)
    assert res.status_code == 400
