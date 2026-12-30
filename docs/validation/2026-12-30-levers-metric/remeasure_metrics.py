"""Re-measure every pose of a levers arm under each RMSD path.

The 2026-12-28 baseline arm's poses are still on disk.  Re-measuring THOSE
poses, rather than docking again, is what isolates the metric change: a fresh
run would change the pose ensemble and the metric at once, and section 4.3 of
the levers page measured the pose ensemble moving the pass count by two
complexes between runs of identical code.

Columns, all on the same fixed pose:
  B = GetBestRMS on coordinate-perceived mols -- the pre-281 quantity, and so
      the quantity the arm itself stored.  Reproducing the stored value is the
      control that these pose files are the published ones.
  C = CalcRMS   on coordinate-perceived mols -- same mols as B, so B <= C is
      guaranteed (GetBestRMS minimises over mappings AND superposition, a
      strict superset).  A violation is a bug in this harness, not a finding.
  D = CalcRMS   on template-assigned mols    -- what the product reports today.
      There is no nesting between C and D: the mapping set depends on the bond
      orders, so D may land either side of C.
Plus centroid_gap, the metric-independent heavy-atom centroid separation: a
large RMSD with no comparable centroid shift is a rotation, not a displacement.

B and C are reached by passing ref_smiles=None (the perceived branch) rather
than by breaking AssignBondOrdersFromTemplate as docs/validation/2026-12-30/
separate_metric.py did.  The mols compared are the same either way; only a
warning line differs.

Usage: remeasure_metrics.py <arm.json> <out.json>
Env:   LEVER_POSES  -- what to substitute for the recorded /app/workspaces/
                       _pose_levers prefix, so another tree's poses can be
                       mounted read-only.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

ARM = Path(sys.argv[1])
OUT = Path(sys.argv[2])
WS = os.environ.get("LEVER_WS", "/app/workspaces/_pose_levers_rmsd")
RECORDED_PREFIX = os.environ.get("RECORDED_PREFIX", "/app/workspaces/_pose_levers")
POSES = os.environ.get("LEVER_POSES", "")
os.environ["DOCKING_PRO_ROOT"] = WS
os.environ.pop("DOCKING_PRO_STATION", None)
sys.path.insert(0, os.environ.get("SRC_DIR", "/app/src"))

import numpy as np
from Bio.PDB import PDBIO, PDBParser
from rdkit import Chem
from rdkit.Chem import AllChem, rdMolAlign

from docking_pro.pipeline.analysis import _pdbqt_line_to_pdb, native_ligand_selector
from docking_pro.validation.benchmark_redocking import discover_native_ligand
from docking_pro.validation import pose_levers as pl

REAL_CALC = rdMolAlign.CalcRMS


def remap(path):
    if not path:
        return path
    if POSES and path.startswith(RECORDED_PREFIX):
        return POSES + path[len(RECORDED_PREFIX):]
    return path


def _r(v):
    return None if v is None else round(float(v), 3)


def native_centroid(raw_pdb, resname, chain, resnum):
    handle = tempfile.NamedTemporaryFile(prefix="ctr_nat_", suffix=".pdb", delete=False)
    handle.close()
    value = None
    try:
        structure = PDBParser(QUIET=True).get_structure("n", str(raw_pdb))
        io = PDBIO()
        io.set_structure(structure)
        io.save(handle.name, native_ligand_selector(resname, chain, resnum))
        mol = Chem.MolFromPDBFile(handle.name, removeHs=True)
        if mol is not None:
            value = mol.GetConformer().GetPositions().mean(axis=0)
    except Exception as exc:  # noqa: BLE001 - recorded, never fatal
        print(f"  centroid(native) failed: {exc}", flush=True)
    finally:
        try:
            Path(handle.name).unlink()
        except OSError:
            pass
    return value


def pose_centroids(docked_pdbqt):
    out = []
    for block in pl.split_pdbqt_models(docked_pdbqt):
        handle = tempfile.NamedTemporaryFile(
            prefix="ctr_doc_", suffix=".pdb", delete=False, mode="w", encoding="utf-8"
        )
        try:
            for line in block.splitlines(True):
                if line.startswith(("ATOM", "HETATM")):
                    handle.write(_pdbqt_line_to_pdb(line))
            handle.close()
            mol = Chem.MolFromPDBFile(handle.name, removeHs=True)
            out.append(None if mol is None else mol.GetConformer().GetPositions().mean(axis=0))
        except Exception as exc:  # noqa: BLE001
            print(f"  centroid(pose) failed: {exc}", flush=True)
            out.append(None)
        finally:
            try:
                Path(handle.name).unlink()
            except OSError:
                pass
    return out


def column(docked, raw, resname, smiles, chain, resnum, *, metric, template):
    rdMolAlign.CalcRMS = REAL_CALC if metric == "calcrms" else AllChem.GetBestRMS
    try:
        return pl.per_mode_rmsds(
            docked, raw, resname,
            ref_smiles=smiles if template else None,
            native_chain=chain, native_resnum=resnum,
        )
    finally:
        rdMolAlign.CalcRMS = REAL_CALC


payload = json.loads(ARM.read_text(encoding="utf-8"))
rows = []


def flush():
    OUT.write_text(json.dumps({
        "arm": payload.get("arm"),
        "arm_file": str(ARM),
        "arm_started_at": payload.get("started_at"),
        "poses_root": POSES or RECORDED_PREFIX,
        "set": payload.get("set"),
        "subset": payload.get("subset"),
        "n_runs": len(payload["runs"]),
        "rows": rows,
    }, indent=1), encoding="utf-8")


for run in payload["runs"]:
    pdb = run["pdb_id"]
    resname = run.get("native_ligand_resname")
    docked = remap(run.get("docked_pdbqt"))
    raw = remap(run.get("raw_pdb"))
    if not (resname and docked and raw and Path(docked).is_file() and Path(raw).is_file()):
        rows.append({"pdb_id": pdb, "note": f"no pose file (status {run.get('status')})",
                     "docked_pdbqt": docked, "raw_pdb": raw})
        print(f"{pdb}: skipped - no pose file at {docked}", flush=True)
        flush()
        continue

    t0 = time.monotonic()
    # The arm records resname and chain but not resnum, while run_arm passed the
    # resnum discover_native_ligand found.  Re-discovering it keeps this probe on
    # the same ligand copy; the stored-vs-B check is what proves it.
    native = discover_native_ligand(raw) or {}
    chain = native.get("chain") or run.get("native_ligand_chain")
    resnum = native.get("resnum")
    smiles = run.get("native_smiles")

    args = (docked, raw, resname, smiles, chain, resnum)
    b = column(*args, metric="getbestrms", template=False)
    c = column(*args, metric="calcrms", template=False)
    d = column(*args, metric="calcrms", template=True)

    nat = native_centroid(raw, resname, chain, resnum)
    gaps = [None if (cen is None or nat is None) else _r(np.linalg.norm(cen - nat))
            for cen in pose_centroids(docked)]

    stored = [p.get("rmsd_angstrom") for p in (run.get("poses") or [])]
    rows.append({
        "pdb_id": pdb,
        "native_chain": chain,
        "native_resnum": resnum,
        "native_smiles": smiles,
        "n_modes": len(d),
        "stored_rmsd": [_r(v) for v in stored],
        "B_getbestrms_perceived": [_r(v) for v in b],
        "C_calcrms_perceived": [_r(v) for v in c],
        "D_calcrms_template": [_r(v) for v in d],
        "centroid_gap": gaps,
        "vina_affinity": [p.get("vina_affinity") for p in (run.get("poses") or [])],
        "seconds": round(time.monotonic() - t0, 1),
    })
    flush()
    print(f"{pdb}: modes={len(d)} stored[0]={stored[0] if stored else None} "
          f"B[0]={b[0] if b else None} C[0]={c[0] if c else None} D[0]={d[0] if d else None} "
          f"({rows[-1]['seconds']}s)", flush=True)

flush()
print(f"\nwrote {OUT}", flush=True)
