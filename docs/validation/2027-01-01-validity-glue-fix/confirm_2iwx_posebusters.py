"""Confirm the 2IWX glue fix under PoseBusters, the checker the held-out benchmark used.

    <venv>/Scripts/python.exe -I docs/validation/2027-01-01-validity-glue-fix/confirm_2iwx_posebusters.py

PoseBusters is NOT installed in this machine's shared host python and must stay out of it:
installing it there would un-skip ~50 host tests and move the documented host baseline under
every other chat.  The README beside this file has the one-command venv recipe.

"before" is the shipped reader with its one new step switched off (``_without_glue_dummies``
replaced by the identity), i.e. the reader as it was before PR #359; "after" is the shipped
reader.  Reads only the poses committed in ``../2026-12-31-heldout-rmsd-blank-cause/inputs/``
and writes nothing.  Exit 0 only if the claim holds.

Three controls, because a green result means nothing until the instrument is shown to be the
one named and able to go red:

* ``posebusters_available()`` must be True, and 2IWX's verdicts must carry
  ``checker: "posebusters"`` on every mode -- 2IWX parses in BOTH arms, so if its geometry
  verdict came from the built-in checker this script would be re-confirming the fallback
  under PoseBusters' name.  Every other verdict must say ``posebusters`` exactly when the
  pose parsed, and ``none`` exactly when it did not.
* 1KEL carries no glue atom: its verdict must be identical before and after.
* 3SU3's ring is open in all 9 poses: it must STAY unreadable, or the fix would be papering
  over a true failure.
"""
from __future__ import annotations

import io
import json
import logging
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "src"))

from rdkit import RDLogger, rdBase  # noqa: E402
from rdkit import __version__ as RDKIT_VERSION  # noqa: E402

rdBase.WrapLogs()
RDLogger.DisableLog("rdApp.warning")

from docking_pro.pipeline import pose_validity as pv  # noqa: E402
from docking_pro.validation.pose_levers import split_pdbqt_models  # noqa: E402

INPUTS = REPO / "docs/validation/2026-12-31-heldout-rmsd-blank-cause/inputs"
ARM = REPO / "docs/validation/2026-12-30-heldout-58/heldout58-arm.json"
SMILES = {
    r["pdb_id"]: r["native_smiles"]
    for r in json.loads(ARM.read_text(encoding="utf-8"))["runs"]
}

real_stderr, sys.stderr = sys.stderr, io.StringIO()
logging.disable(logging.CRITICAL)
# Put the real stderr back before any traceback, or a failure in here prints nowhere.
sys.excepthook = lambda *e: (setattr(sys, "stderr", real_stderr), sys.__excepthook__(*e))

failures: list[str] = []


def check(label: str, ok: bool) -> None:
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    if not ok:
        failures.append(label)


print(f"RDKit {RDKIT_VERSION}, posebusters_available() = {pv.posebusters_available()}")
if not pv.posebusters_available():
    sys.stderr = real_stderr
    print("\nPoseBusters is not importable, so nothing below would be its result. "
          "See the venv recipe in README.md.")
    raise SystemExit(2)


def verdicts(pdb_id: str) -> list[dict]:
    pose = INPUTS / f"{pdb_id}_docked.pdbqt"
    out = []
    for index in range(len(split_pdbqt_models(pose))):
        out.append(
            pv.check_pose_from_pdbqt(
                pose, reference_smiles=SMILES[pdb_id], model_index=index, compute_strain=True
            ).as_dict()
        )
    return out


shipped = pv._without_glue_dummies
rows: dict[str, dict[str, list[dict]]] = {}
for pdb_id in ("2IWX", "2XYS", "3GNW", "3SU3", "1KEL"):
    pv._without_glue_dummies = lambda path, into: path
    before = verdicts(pdb_id)
    pv._without_glue_dummies = shipped
    rows[pdb_id] = {"before": before, "after": verdicts(pdb_id)}
sys.stderr = real_stderr

print("\n1. EVERY MODE, BEFORE vs AFTER")
for pdb_id, side in rows.items():
    for label in ("before", "after"):
        seen: dict[tuple, int] = {}
        for v in side[label]:
            key = (v["checks"].get("pose_parsed"), tuple(v["failures"]), v["checker"])
            seen[key] = seen.get(key, 0) + 1
        text = "; ".join(
            f"{n}x parsed={parsed} failures={list(f)} checker={checker}"
            for (parsed, f, checker), n in seen.items()
        )
        print(f"  {pdb_id:5} {label:6} ({len(side[label])} modes): {text}")
    fmt = lambda s: "None" if s is None else f"{s:.4g}"
    print(f"  {pdb_id:5} mode-1 strain: {fmt(side['before'][0]['strain_kcal_mol'])}"
          f" -> {fmt(side['after'][0]['strain_kcal_mol'])} kcal/mol")

print("\n2. THE INSTRUMENT IS THE ONE NAMED")
iwx_checkers = {v["checker"] for row in rows["2IWX"].values() for v in row}
check(f"2IWX checked by PoseBusters in both arms (saw {sorted(iwx_checkers)})",
      iwx_checkers == {"posebusters"})
check("every verdict says posebusters exactly when the pose parsed",
      all((v["checker"] == "posebusters") == (v["checks"].get("pose_parsed") is True)
          for side in rows.values() for row in side.values() for v in row))

print("\n3. CONTROLS")
check("1KEL (no glue atom) is identical before and after",
      rows["1KEL"]["before"] == rows["1KEL"]["after"])
check("3SU3 (open ring) stays unreadable after the fix",
      all(v["checks"].get("pose_parsed") is False for v in rows["3SU3"]["after"]))

print("\n4. THE CLAIM")
check("2IWX bond_angles failed on EVERY mode before the fix",
      all("bond_angles" in v["failures"] for v in rows["2IWX"]["before"]))
check("2IWX bond_angles fails on NO mode after it",
      not any("bond_angles" in v["failures"] for v in rows["2IWX"]["after"]))
check("2XYS and 3GNW read on every mode after it",
      all(v["checks"].get("pose_parsed") is True
          for pid in ("2XYS", "3GNW") for v in rows[pid]["after"]))

print()
if failures:
    print(f"RESULT: FAIL ({len(failures)} check(s) failed)")
    for f in failures:
        print("  - " + f)
    raise SystemExit(1)
print("RESULT: PASS (every check above held)")
