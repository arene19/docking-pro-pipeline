"""Validity result of every stored held-out pose, for a before/after comparison.

    python -I docs/validation/2027-01-01-validity-glue-fix/glue_free_unchanged.py \
        --workspace <...>/_heldout58 --out <file>

Read-only on the workspace (it only opens ``*_docked.pdbqt`` files for reading) and it
writes nothing but ``--out``.  For every docked pose model of every complex that has a pose
file it calls the shipped ``check_pose_from_pdbqt`` with the SMILES the benchmark stored in
``docs/validation/2026-12-30-heldout-58/heldout58-arm.json`` and writes one line per
(complex, model)::

    <PDB> <model> <glue types or -> <sha256 of the canonical JSON of PoseValidity.as_dict()>

Run it on the tree before the fix and on the tree after it, then compare the two files with
``cmp`` restricted to the complexes that carry no glue (``--only-glue-free``, which is what
the PR claims).  The hash covers every field of ``as_dict()``: ``valid``, ``checks``,
``failures``, ``skipped``, ``strain_kcal_mol``, ``notes`` and ``checker``.

Run with ``--compute-strain`` off (the default here) so the host result does not depend on
a torsion-strain estimate; pass ``--compute-strain`` to include it.

The 58 held-out poses exist in exactly one place (the sealed workspace), which is why this
script takes its path as an argument and the poses are not committed.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import logging
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "src"))

from rdkit import RDLogger, rdBase  # noqa: E402

rdBase.WrapLogs()
RDLogger.DisableLog("rdApp.warning")

from docking_pro.pipeline.pose_validity import check_pose_from_pdbqt  # noqa: E402
from docking_pro.validation.pose_levers import split_pdbqt_models  # noqa: E402

ARM = REPO / "docs" / "validation" / "2026-12-30-heldout-58" / "heldout58-arm.json"
GLUE = re.compile(r"^C?G[0-9]$")


def glue_types(block: str) -> list[str]:
    found = set()
    for line in block.splitlines():
        if line.startswith(("ATOM", "HETATM")):
            fields = line.split()
            if fields and GLUE.match(fields[-1]):
                found.add(fields[-1])
    return sorted(found)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True, type=Path, help="the _heldout58 folder (read-only)")
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--compute-strain", action="store_true")
    parser.add_argument("--only-glue-free", action="store_true",
                        help="skip every complex that has a glue atom in any model")
    args = parser.parse_args()

    # RDKit and the shipped logger write to stderr with timestamps; the answer is the file.
    sys.stderr = io.StringIO()
    logging.disable(logging.CRITICAL)

    runs = {r["pdb_id"]: r for r in json.loads(ARM.read_text(encoding="utf-8"))["runs"]}
    root = args.workspace / "validation" / "redocking"
    rows: list[str] = []
    for folder in sorted(root.glob("lever_heldout58_*")):
        pid = folder.name.rsplit("_", 1)[1]
        poses = sorted((folder / "docked_poses").glob("*_docked.pdbqt"))
        if len(poses) != 1 or pid not in runs:
            rows.append(f"{pid} - - NO-POSE-FILE-OR-NO-ARM-RECORD")
            continue
        smiles = runs[pid]["native_smiles"]
        blocks = split_pdbqt_models(poses[0])
        has_glue = any(glue_types(b) for b in blocks)
        if args.only_glue_free and has_glue:
            continue
        for index, block in enumerate(blocks):
            with tempfile.TemporaryDirectory() as tmp:
                one = Path(tmp) / "one.pdbqt"
                one.write_text("MODEL 1\n" + block + "ENDMDL\n", encoding="utf-8")
                verdict = check_pose_from_pdbqt(
                    one, reference_smiles=smiles, compute_strain=args.compute_strain
                ).as_dict()
            digest = hashlib.sha256(
                json.dumps(verdict, sort_keys=True, default=str).encode("utf-8")
            ).hexdigest()
            types = ",".join(glue_types(block)) or "-"
            rows.append(f"{pid} {index + 1} {types} {digest}")
    args.out.write_text("\n".join(rows) + "\n", encoding="utf-8", newline="\n")
    sys.stdout.write(f"wrote {len(rows)} rows to {args.out}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
