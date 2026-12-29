"""F11: a flexible-docked pose is reported physically implausible, because the
receptor's own flexible side-chains are read as part of the ligand.

The input beside this file is unmodified output from a real Academic install
(run_20261229_112804, VKORC1_Human/aspirin, Vina, flexible side-chain docking
on, which is the Run page's default). It carries BEGIN_RES/END_RES blocks for
ASN A 217 and TYR A 276; pose_validity.py has no handling for them.

Run it inside the shipped image, where PoseBusters is installed:

    docker run --rm -v "$PWD:/w:ro" -w /w docking-pro:1.0.4 \
        python docs/reviews/a5-pose-validity-repro/reproduce.py

Expected: as docked -> valid=False, pose_parsed=fail, every check skipped.
          ligand atoms only -> valid=True, every geometry check pass.
"""

from __future__ import annotations

import pathlib
import tempfile

from docking_pro.pipeline.pose_validity import check_pose_from_pdbqt

ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"
HERE = pathlib.Path(__file__).resolve().parent
DOCKED = HERE / "aspirin_flexible_docked.pdbqt"


def strip_flexible_residues(text: str) -> str:
    """Drop every BEGIN_RES..END_RES block: the receptor's own side-chains."""
    out, skipping = [], False
    for line in text.splitlines(keepends=True):
        if line.startswith("BEGIN_RES"):
            skipping = True
        elif line.startswith("END_RES"):
            skipping = False
        elif not skipping:
            out.append(line)
    return "".join(out)


def report(label: str, path: pathlib.Path) -> None:
    result = check_pose_from_pdbqt(path, reference_smiles=ASPIRIN)
    checks = ";".join(f"{k}={v}" for k, v in sorted(result.checks.items()))
    print(f"{label}\n  valid={result.valid}\n  {checks}\n  notes={result.notes}\n")


def main() -> None:
    text = DOCKED.read_text(encoding="utf-8")
    print(f"{DOCKED.name}: {text.count('BEGIN_RES')} BEGIN_RES blocks\n")
    report("as docked (flexible side-chains present)", DOCKED)

    with tempfile.TemporaryDirectory() as tmp:
        stripped = pathlib.Path(tmp) / "ligand_only.pdbqt"
        stripped.write_text(strip_flexible_residues(text), encoding="utf-8")
        report("ligand atoms only (control)", stripped)


if __name__ == "__main__":
    main()
