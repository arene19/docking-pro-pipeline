"""Per-complex size of the mapping set each RMSD path minimises over.

A symmetry-aware RMSD is a minimum over admissible atom mappings, so the size
of that set is what can move the number between the perceived-bond-order path
and the template-assigned one. There is no nesting between the two graphs and
therefore no theorem -- this is a per-row *prediction* to check C -> D against,
not a guarantee. Credit for the idea: the session that raised #281.

Reports, for each complex, the number of substructure matches of the native
onto the docked pose (the set CalcRMS actually minimises over) under both
bond-order treatments, plus each mol's self-automorphism count.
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

from Bio.PDB import PDBIO, PDBParser  # noqa: E402
from rdkit import Chem  # noqa: E402
from rdkit.Chem import AllChem  # noqa: E402

from docking_pro.pipeline.analysis import (  # noqa: E402
    _pdbqt_line_to_pdb,
    native_ligand_selector,
)
from docking_pro.validation.benchmark_redocking import discover_native_ligand  # noqa: E402
from docking_pro.validation.receptor_validation import (  # noqa: E402
    resolve_native_ligand_chemistry,
)

ws = Path(WS)
results = json.loads((ws / "benchmark" / "casf2013_core_subset20" / "results.json").read_text())


def _matches(probe, ref):
    if probe is None or ref is None:
        return None
    return len(probe.GetSubstructMatches(ref, uniquify=False, useChirality=False))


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

    nh = tempfile.NamedTemporaryFile(prefix="am_nat_", suffix=".pdb", delete=False)
    dh = tempfile.NamedTemporaryFile(prefix="am_doc_", suffix=".pdb", delete=False)
    nh.close()
    dh.close()
    native = discover_native_ligand(raw) or {}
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

    nat_p = Chem.MolFromPDBFile(nh.name, removeHs=True)
    doc_p = Chem.MolFromPDBFile(dh.name, removeHs=True)

    smiles, source = resolve_native_ligand_chemistry(
        raw, resname, native.get("chain"), native.get("resnum")
    )
    nat_t = doc_t = None
    assign_error = None
    if smiles:
        tpl = Chem.MolFromSmiles(smiles)
        if tpl is not None:
            tpl = Chem.RemoveHs(tpl)
            try:
                nat_t = AllChem.AssignBondOrdersFromTemplate(tpl, nat_p)
                doc_t = AllChem.AssignBondOrdersFromTemplate(tpl, doc_p)
            except Exception as exc:
                assign_error = str(exc)

    def _arom(m):
        return None if m is None else sum(1 for b in m.GetBonds() if b.GetIsAromatic())

    rows.append({
        "pdb_id": pdb,
        "resname": resname,
        "chemistry_source": source,
        "heavy_atoms": None if nat_p is None else nat_p.GetNumAtoms(),
        "mappings_perceived": _matches(doc_p, nat_p),
        "mappings_template": _matches(doc_t, nat_t),
        "automorphisms_native_perceived": _matches(nat_p, nat_p),
        "automorphisms_native_template": _matches(nat_t, nat_t),
        "aromatic_bonds_perceived": _arom(nat_p),
        "aromatic_bonds_template": _arom(nat_t),
        "assign_error": assign_error,
    })

print(json.dumps(rows, indent=1))
