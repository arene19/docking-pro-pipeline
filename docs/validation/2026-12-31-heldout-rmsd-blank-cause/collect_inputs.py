"""One-off: copy the five docked poses and their crystal ligands out of the sealed workspace.

READ-ONLY on the sealed workspace.  Writes only under ``inputs/`` beside this file.

    python -I docs/validation/2026-12-31-heldout-rmsd-blank-cause/collect_inputs.py \
        --workspace C:/Users/Admin/AppData/Local/DockingProBuild/repo/.claude/worktrees/heldout-58-benchmark-f0a94c/workspaces/_heldout58

What is copied, and why this much:
  * ``<ID>_docked.pdbqt`` - the pose file Vina wrote, byte for byte.  These exist nowhere else.
  * ``<ID>_crystal_ligand.pdb`` - ONLY the crystal ligand residue, cut from the raw PDB with
    the shipped ``native_ligand_selector`` + ``PDBIO``, i.e. the same extraction
    ``calculate_docking_rmsd`` does into a temp file before it parses.  The raw PDBs are public
    and 0.2-1.5 MB each; the ligand is what the metric reads from them.
  * ``MANIFEST.json`` - sha256 of every sealed original and every copy, so a later chat can
    prove the copies are the poses and not a lookalike.

After copying, the script checks the trimmed ligand is a faithful stand-in: the shipped
``calculate_docking_rmsd`` must return the same value (a float or None) from the full raw PDB
as from the trimmed one, for every complex, on every model.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "src"))

ARM = REPO / "docs" / "validation" / "2026-12-30-heldout-58" / "heldout58-arm.json"
CASES = ["2IWX", "2XYS", "3GNW", "3SU3", "1KEL"]


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace", required=True, type=Path)
    args = ap.parse_args()
    ws: Path = args.workspace

    from Bio.PDB import PDBIO, PDBParser

    from docking_pro.pipeline.analysis import calculate_docking_rmsd, native_ligand_selector
    from docking_pro.validation.pose_levers import split_pdbqt_models

    arm = json.loads(ARM.read_text(encoding="utf-8"))
    runs = {r["pdb_id"]: r for r in arm["runs"]}
    out = HERE / "inputs"
    out.mkdir(exist_ok=True)
    manifest: dict[str, dict] = {}
    bad = 0
    for pid in CASES:
        run = runs[pid]
        resname = run["native_ligand_resname"]
        chain = run["native_ligand_chain"]
        resnum = run["native_ligand_resnum"]
        pose_src = ws / "validation" / "redocking" / f"lever_heldout58_{pid}" / "docked_poses" / (
            f"__redock_native_{resname}_lever_heldout58_{pid}_docked.pdbqt"
        )
        raw_src = ws / "proteins" / "raw" / f"{pid}.pdb"
        pose_dst = out / f"{pid}_docked.pdbqt"
        lig_dst = out / f"{pid}_crystal_ligand.pdb"
        pose_dst.write_bytes(pose_src.read_bytes())

        structure = PDBParser(QUIET=True).get_structure("native", str(raw_src))
        io = PDBIO()
        io.set_structure(structure)
        io.save(str(lig_dst), native_ligand_selector(resname, chain, resnum))
        # PDBIO writes text-mode, so on Windows it emits CRLF; store LF so the bytes are the same everywhere.
        lig_dst.write_bytes(lig_dst.read_bytes().replace(b"\r\n", b"\n"))

        # Faithfulness check: full raw PDB vs trimmed ligand, every model.
        models = split_pdbqt_models(pose_dst)
        import tempfile
        diffs = 0
        for block in models:
            with tempfile.NamedTemporaryFile("w", suffix=".pdbqt", delete=False, encoding="utf-8") as h:
                h.write(block)
            a = calculate_docking_rmsd(h.name, raw_src, resname, ref_smiles=run["native_smiles"],
                                       native_chain=chain, native_resnum=resnum)
            b = calculate_docking_rmsd(h.name, lig_dst, resname, ref_smiles=run["native_smiles"],
                                       native_chain=chain, native_resnum=resnum)
            Path(h.name).unlink()
            if a != b:
                diffs += 1
        if diffs:
            bad += 1
        manifest[pid] = {
            "resname": resname, "chain": chain, "resnum": resnum,
            "pose_sealed_sha256": sha(pose_src), "pose_copy_sha256": sha(pose_dst),
            "raw_pdb_sealed_sha256": sha(raw_src), "raw_pdb_bytes": raw_src.stat().st_size,
            "crystal_ligand_copy_sha256": sha(lig_dst),
            "models": len(models), "trimmed_vs_full_rmsd_mismatches": diffs,
        }
        print(f"{pid}: {len(models)} models, trimmed-vs-full mismatches = {diffs}")
    (out / "MANIFEST.json").write_bytes((json.dumps(manifest, indent=2) + "\n").encode("utf-8"))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
