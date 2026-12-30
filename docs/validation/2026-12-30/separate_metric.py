"""Re-measure the SAME docked poses under each RMSD path.

The 2026-12-30 run changed two things at once against the 2026-12-06
publication: the RMSD metric (PR 281) and the receptor-preparation path (ADFR
is in the image now). Holding the pose fixed and varying only the metric
separates them.

Columns, all on one fixed pose pair per complex:
  B = GetBestRMS on coordinate-perceived mols -- the pre-281 code exactly.
      Chem.AssignBondOrdersFromTemplate did not exist, so the template branch
      raised AttributeError and a bare except swallowed it.
  C = CalcRMS on coordinate-perceived mols -- same mols as B, so B <= C is
      guaranteed (GetBestRMS minimises over mappings AND superposition, a
      strict superset). A violation is a bug in this harness, not a finding.
  D = CalcRMS on template-assigned mols -- what the run published.
Plus a metric-independent control: the heavy-atom centroid separation. A large
RMSD with no comparable centroid shift would mean a bad atom mapping rather
than a displaced pose.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

WS = os.environ.get("BENCH_WS", "/app/workspaces/_validation_benchmark")
os.environ["DOCKING_PRO_ROOT"] = WS
os.environ.pop("DOCKING_PRO_STATION", None)
sys.path.insert(0, "/app/src")

import numpy as np
from Bio.PDB import PDBIO, PDBParser
from rdkit import Chem
from rdkit.Chem import AllChem, rdMolAlign

from docking_pro.pipeline import analysis
from docking_pro.pipeline.analysis import _pdbqt_line_to_pdb, native_ligand_selector
from docking_pro.validation.benchmark_redocking import discover_native_ligand
from docking_pro.validation.receptor_validation import resolve_native_ligand_chemistry

ws = Path(WS)
results = json.loads(
    (ws / "benchmark" / "casf2013_core_subset20" / "results.json").read_text()
)

real_calc = rdMolAlign.CalcRMS
real_assign = AllChem.AssignBondOrdersFromTemplate


def _old_assign(*_a, **_k):
    raise AttributeError(
        "module 'rdkit.Chem' has no attribute 'AssignBondOrdersFromTemplate'"
    )


def _r(v):
    return None if v is None else round(float(v), 3)


def _centroid_gap(pose, raw, resname, native):
    nh = tempfile.NamedTemporaryFile(prefix="ctr_nat_", suffix=".pdb", delete=False)
    dh = tempfile.NamedTemporaryFile(prefix="ctr_doc_", suffix=".pdb", delete=False)
    nh.close()
    dh.close()
    st = PDBParser(QUIET=True).get_structure("n", str(raw))
    io = PDBIO()
    io.set_structure(st)
    io.save(nh.name, native_ligand_selector(resname, native.get("chain"), native.get("resnum")))
    with open(pose, encoding="utf-8") as fin, open(dh.name, "w", encoding="utf-8") as fo:
        for line in fin:
            if line.startswith("ENDMDL"):
                break
            if line.startswith(("ATOM", "HETATM")):
                fo.write(_pdbqt_line_to_pdb(line))
    nm = Chem.MolFromPDBFile(nh.name, removeHs=True)
    dm = Chem.MolFromPDBFile(dh.name, removeHs=True)
    if nm is None or dm is None:
        return None
    a = nm.GetConformer().GetPositions().mean(axis=0)
    b = dm.GetConformer().GetPositions().mean(axis=0)
    return _r(np.linalg.norm(a - b))


rows = []
for out in results["outcomes"]:
    pdb = out["pdb_id"]
    resname = out.get("native_ligand_resname")
    raw = ws / "proteins" / "raw" / f"{pdb}.pdb"
    if not resname or not raw.is_file():
        rows.append({"pdb_id": pdb, "note": out.get("status")})
        continue
    hits = sorted(ws.glob(f"**/__redock_native_{resname}_bench_{pdb}_vina_docked.pdbqt"))
    if not hits:
        rows.append({"pdb_id": pdb, "note": "pose file not found"})
        continue
    pose = hits[0]

    native = discover_native_ligand(raw) or {}
    smiles, source = resolve_native_ligand_chemistry(
        raw, resname, native.get("chain"), native.get("resnum")
    )
    kwargs = dict(
        docked_pdbqt_path=str(pose),
        native_pdb_path=str(raw),
        resname=resname,
        ref_smiles=smiles,
        native_chain=native.get("chain"),
        native_resnum=native.get("resnum"),
    )

    d_val = analysis.calculate_docking_rmsd(**kwargs)

    AllChem.AssignBondOrdersFromTemplate = _old_assign
    rdMolAlign.CalcRMS = AllChem.GetBestRMS
    try:
        b_val = analysis.calculate_docking_rmsd(**kwargs)
    finally:
        AllChem.AssignBondOrdersFromTemplate = real_assign
        rdMolAlign.CalcRMS = real_calc

    AllChem.AssignBondOrdersFromTemplate = _old_assign
    try:
        c_val = analysis.calculate_docking_rmsd(**kwargs)
    finally:
        AllChem.AssignBondOrdersFromTemplate = real_assign

    try:
        centroid = _centroid_gap(pose, raw, resname, native)
    except Exception as exc:
        centroid = f"error: {exc}"

    rows.append({
        "pdb_id": pdb,
        "published_D": out.get("rmsd_angstrom"),
        "D_calcrms_template": _r(d_val),
        "C_calcrms_perceived": _r(c_val),
        "B_getbestrms_perceived": _r(b_val),
        "centroid_shift": centroid,
        "chemistry_source": source,
        "prep": out.get("receptor_prep_tool"),
    })

print(json.dumps(rows, indent=1))
