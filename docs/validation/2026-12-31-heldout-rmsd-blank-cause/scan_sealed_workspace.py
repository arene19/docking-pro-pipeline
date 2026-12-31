"""Does the glue atom explain the blank RMSDs across ALL 58 held-out complexes, not just four?

    python -I docs/validation/2026-12-31-heldout-rmsd-blank-cause/scan_sealed_workspace.py \
        --workspace C:/Users/Admin/AppData/Local/DockingProBuild/repo/.claude/worktrees/heldout-58-benchmark-f0a94c/workspaces/_heldout58

READ-ONLY on the sealed workspace: it opens docked PDBQTs as text and writes nothing there.
Unlike ``reproduce.py`` it cannot run from the repo alone, because 54 of the 58 pose files are
deliberately not copied here; its output is committed beside it.

Two readings per complex, which are different questions and are kept apart:
  * glue  - does the pose FILE contain a Meeko ring-closure atom type (text scan, any mode)?
  * blank - did the benchmark STORE no RMSD for it (from ``heldout58-arm.json``, every pose)?
The claim under test is that the two coincide: glue <=> every stored RMSD is None, over the
complexes that have a pose file at all.  Exit 0 only if they do.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "src"))

from docking_pro.pipeline.rmsd_verdict import pose_glue_atom_types  # noqa: E402

ARM = REPO / "docs" / "validation" / "2026-12-30-heldout-58" / "heldout58-arm.json"


def _closure(lines: list[str]) -> float:
    cg = [
        (float(ln[30:38]), float(ln[38:46]), float(ln[46:54]))
        for ln in lines
        if ln.startswith(("ATOM", "HETATM")) and re.fullmatch(r"CG[0-9]", ln.split()[-1])
    ]
    return math.dist(cg[0], cg[1])


def _modes(pose: Path) -> list[str]:
    from docking_pro.validation.pose_levers import split_pdbqt_models

    return split_pdbqt_models(pose)


def main() -> int:
    sys.stdout.reconfigure(newline="\n")  # same bytes on Windows and Linux
    ap = argparse.ArgumentParser()
    ap.add_argument("--workspace", required=True, type=Path)
    ws: Path = ap.parse_args().workspace

    runs = json.loads(ARM.read_text(encoding="utf-8"))["runs"]
    print(f"complexes in the arm record: {len(runs)}")
    print(f"{'complex':8} {'pose file':>9} {'modes':>5} {'stored RMSD None':>16} {'glue types in file':>20}")
    rows = []
    for run in sorted(runs, key=lambda r: r["pdb_id"]):
        pid = run["pdb_id"]
        pose = None
        if run.get("docked_pdbqt"):
            rel = run["docked_pdbqt"].split("/_heldout58/", 1)[1]
            cand = ws / rel
            pose = cand if cand.is_file() else None
        stored = [p["rmsd_angstrom"] for p in run.get("poses", [])]
        glue = pose_glue_atom_types(pose) if pose else []
        rows.append((pid, pose is not None, len(stored), sum(s is None for s in stored), glue))

    for pid, has, n, nnone, glue in rows:
        # print only the interesting rows plus the control, to keep the table readable
        if glue or not has or nnone or pid == "1KEL":
            print(f"{pid:8} {str(has):>9} {n:>5} {f'{nnone}/{n}':>16} {','.join(glue) or '-':>20}")
    print("(all other complexes: pose file present, stored RMSD present on every mode, no glue type)")

    with_pose = [r for r in rows if r[1]]
    glued = sorted(r[0] for r in with_pose if r[4])
    blank = sorted(r[0] for r in with_pose if r[2] and r[3] == r[2])
    no_pose = sorted(r[0] for r in rows if not r[1])
    partial = sorted(r[0] for r in with_pose if 0 < r[3] < r[2])
    print()
    print(f"complexes with a pose file:                    {len(with_pose)}")
    print(f"  carrying a glue atom type in the file:       {len(glued)}  {glued}")
    print(f"  with every stored RMSD None:                 {len(blank)}  {blank}")
    print(f"  with SOME but not all stored RMSDs None:     {len(partial)}  {partial}")
    print(f"complexes with no pose file / never docked:    {len(no_pose)}  {no_pose}")

    # Where does an open macrocycle come from: the prepared ligand, or the docking?
    print()
    print("ring-closure distance between the two CG0 carbons (a closed bond is ~1.5 A):")
    print(f"{'complex':8} {'prepared ligand':>16} {'docked modes (min-max)':>26}")
    closure: dict[str, tuple[float, float, float]] = {}
    for run in sorted(runs, key=lambda r: r["pdb_id"]):
        pid = run["pdb_id"]
        if pid not in {"2IWX", "2XYS", "3GNW", "3SU3"}:
            continue
        rel = run["docked_pdbqt"].split("/_heldout58/", 1)[1]
        pose = ws / rel
        lig = pose.parent.parent / "ligand_pdbqt" / f"__redock_native_{run['native_ligand_resname']}.pdbqt"
        d_in = _closure(lig.read_text(encoding="utf-8").splitlines())
        d_modes = [_closure(m.splitlines()) for m in _modes(pose)]
        closure[pid] = (d_in, min(d_modes), max(d_modes))
        print(f"{pid:8} {d_in:>13.2f} A {min(d_modes):>14.2f} - {max(d_modes):.2f} A  ({len(d_modes)} modes)")
    ok_closure = (
        all(1.3 < c[0] < 1.7 for c in closure.values())
        and all(1.3 < closure[k][1] and closure[k][2] < 1.7 for k in ("2IWX", "2XYS", "3GNW"))
        and closure["3SU3"][1] > 10
    )
    print(f"[{'PASS' if ok_closure else 'FAIL'}] every prepared ligand is closed; the docked poses are closed for "
          "2IWX, 2XYS, 3GNW and open by >10 A in every mode for 3SU3")

    ok = glued == blank == ["2IWX", "2XYS", "3GNW", "3SU3"] and not partial and no_pose == ["1IGJ"]
    ok_scored = all(not r[4] for r in with_pose if r[3] == 0)
    print()
    print(f"[{'PASS' if ok else 'FAIL'}] glue-in-file == every-RMSD-None == exactly 2IWX, 2XYS, 3GNW, 3SU3; "
          "none partial; the only complex without a pose is 1IGJ")
    print(f"[{'PASS' if ok_scored else 'FAIL'}] none of the {sum(r[3] == 0 for r in with_pose)} complexes "
          "with a stored RMSD on every mode carries a glue type")
    return 0 if ok and ok_scored and ok_closure else 1


if __name__ == "__main__":
    raise SystemExit(main())
