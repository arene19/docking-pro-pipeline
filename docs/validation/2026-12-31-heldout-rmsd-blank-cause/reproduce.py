"""Why four held-out complexes came back with no RMSD.  One command, no arguments:

    python -I docs/validation/2026-12-31-heldout-rmsd-blank-cause/reproduce.py

Exit 0 only if every labelled check below holds; any FAIL line exits 1.  Output is
deterministic (no timestamps, no temp paths) so two runs can be compared with ``cmp``.

What it touches: ONLY ``inputs/`` beside this file (read) and the system temp dir (scratch,
deleted).  It never reads the sealed workspace and changes no pipeline code: the shipped
functions are imported and called as they are.  A "glue-cleaned" pose is a TEXT edit of a
copy of the pose file, made here, never a change to ``calculate_docking_rmsd`` or any reader.

Deliberate omission: for the glue-cleaned poses the script reports whether the shipped metric
returns a number (``float`` / ``None``), never the number.  The held-out set was measured
once and sealed; a post-hoc RMSD under a metric that is not the shipped one is not
something to read off it.  The figure printed at the end is a bound from counts, not an
estimate.
"""
from __future__ import annotations

import hashlib
import inspect
import io
import json
import logging
import math
import platform
import re
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "src"))

from rdkit import Chem, RDLogger, rdBase  # noqa: E402
from rdkit import __version__ as RDKIT_VERSION  # noqa: E402
from rdkit.Chem import AllChem  # noqa: E402

rdBase.WrapLogs()
RDLogger.DisableLog("rdApp.warning")

from docking_pro.pipeline.analysis import (  # noqa: E402
    _pdbqt_line_to_pdb,
    calculate_docking_rmsd,
)
from docking_pro.pipeline.pose_validity import (  # noqa: E402
    check_pose_from_pdbqt,
    pose_mol_from_pdbqt,
)
from docking_pro.pipeline.rmsd_verdict import (  # noqa: E402
    GLUE_ATOM_TYPE_PATTERN,
    pose_glue_atom_types,
)
from docking_pro.validation.pose_levers import (  # noqa: E402
    clopper_pearson_interval,
    split_pdbqt_models,
)

# RDKit's C++ error log and the shipped logger both write to stderr with timestamps; this
# script's answer is its stdout, which must be identical run to run.  An uncaught exception
# still reaches the real stderr.
sys.stdout.reconfigure(newline="\n")  # same bytes on Windows and Linux
sys.stderr = io.StringIO()
sys.excepthook = lambda *exc: (setattr(sys, "stderr", sys.__stderr__), sys.__excepthook__(*exc))
logging.getLogger("docking_pro.pipeline.analysis").propagate = False

INPUTS = HERE / "inputs"
ARM = REPO / "docs" / "validation" / "2026-12-30-heldout-58" / "heldout58-arm.json"
FAILING = ["2IWX", "2XYS", "3GNW", "3SU3"]
CONTROL = "1KEL"

_arm = json.loads(ARM.read_text(encoding="utf-8"))
RUNS = {r["pdb_id"]: r for r in _arm["runs"]}
MANIFEST = json.loads((INPUTS / "MANIFEST.json").read_text(encoding="utf-8"))

failures: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}" + (f" -- {detail}" if detail else ""))
    if not ok:
        failures.append(label)


# --- helpers ---------------------------------------------------------------------------


def atom_lines(block: str) -> list[str]:
    return [ln for ln in block.splitlines() if ln.startswith(("ATOM", "HETATM"))]


def ad_type(line: str) -> str:
    return line.split()[-1]


def is_glue(line: str) -> bool:
    return bool(GLUE_ATOM_TYPE_PATTERN.match(ad_type(line)))


def variant(block: str, *, retype_cg: bool, drop_g: bool) -> str:
    """Text edit of a copy: ``CGn`` -> plain ``C`` (a real carbon), ``Gn`` lines dropped."""
    out = []
    for ln in block.splitlines(True):
        if ln.startswith(("ATOM", "HETATM")):
            t = ad_type(ln)
            if re.fullmatch(r"CG[0-9]", t) and retype_cg:
                ln = ln[:77] + "C \n"
            elif re.fullmatch(r"G[0-9]", t) and drop_g:
                continue
        out.append(ln)
    return "".join(out)


def cleaned(block: str) -> str:
    return variant(block, retype_cg=True, drop_g=True)


def xyz(line: str) -> tuple[float, float, float]:
    return float(line[30:38]), float(line[38:46]), float(line[46:54])


def closure_distance(block: str) -> float | None:
    cg = [xyz(ln) for ln in atom_lines(block) if re.fullmatch(r"CG[0-9]", ad_type(ln))]
    return math.dist(cg[0], cg[1]) if len(cg) == 2 else None


class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


_cap = _Capture()
logging.getLogger("docking_pro.pipeline.analysis").addHandler(_cap)


def rmsd_of(block: str, pid: str) -> tuple[float | None, list[str]]:
    run = RUNS[pid]
    _cap.messages.clear()
    with tempfile.NamedTemporaryFile("w", suffix=".pdbqt", delete=False, encoding="utf-8") as h:
        h.write("MODEL 1\n" + block + "ENDMDL\n")
    try:
        value = calculate_docking_rmsd(
            h.name,
            INPUTS / f"{pid}_crystal_ligand.pdb",
            run["native_ligand_resname"],
            ref_smiles=run["native_smiles"],
            native_chain=run["native_ligand_chain"],
            native_resnum=run["native_ligand_resnum"],
        )
    finally:
        Path(h.name).unlink()
    return value, list(_cap.messages)


def reader_of(block: str, pid: str) -> tuple[bool, str]:
    with tempfile.NamedTemporaryFile("w", suffix=".pdbqt", delete=False, encoding="utf-8") as h:
        h.write("MODEL 1\n" + block + "ENDMDL\n")
    try:
        mol, why = pose_mol_from_pdbqt(h.name, RUNS[pid]["native_smiles"])
    finally:
        Path(h.name).unlink()
    return mol is not None, why


def parse_pdb_text(text: str, *, remove_hs: bool = True) -> tuple[Chem.Mol | None, str]:
    """Parse PDB text exactly as ``calculate_docking_rmsd`` does; return (mol, RDKit message)."""
    with tempfile.NamedTemporaryFile("w", suffix=".pdb", delete=False, encoding="utf-8") as h:
        h.write(text)
    old, sys.stderr = sys.stderr, io.StringIO()
    try:
        mol = Chem.MolFromPDBFile(h.name, removeHs=remove_hs)
        msg = sys.stderr.getvalue()
    finally:
        sys.stderr = old
        Path(h.name).unlink()
    hit = re.search(r"Element '([^']+)' not found", msg)
    return mol, (hit.group(0) if hit else "")


def pdb_from_pdbqt_block(block: str) -> str:
    """The same conversion ``calculate_docking_rmsd`` applies (first model, ATOM/HETATM)."""
    return "".join(_pdbqt_line_to_pdb(ln + "\n") for ln in atom_lines(block))


def kind(v: float | None) -> str:
    return "None " if v is None else "float"


# --- 0. provenance ---------------------------------------------------------------------

print("0. PROVENANCE")
print(f"  python {platform.python_version()}, rdkit {RDKIT_VERSION} "
      f"(benchmark container: python {_arm['environment']['python']}, "
      f"rdkit {_arm['environment']['rdkit']})")
src = inspect.getsource(calculate_docking_rmsd)
digest = hashlib.sha256(src.encode("utf-8")).hexdigest()[:12]
check("calculate_docking_rmsd source hash equals the one recorded by the benchmark arm",
      digest == _arm["rmsd_metric"]["source_sha256_12"],
      f"{digest} vs {_arm['rmsd_metric']['source_sha256_12']}")
for pid in FAILING + [CONTROL]:
    got = hashlib.sha256((INPUTS / f"{pid}_docked.pdbqt").read_bytes()).hexdigest()
    check(f"{pid} committed pose is byte-identical to the sealed original",
          got == MANIFEST[pid]["pose_sealed_sha256"])
    got_lig = hashlib.sha256((INPUTS / f"{pid}_crystal_ligand.pdb").read_bytes()).hexdigest()
    check(f"{pid} committed crystal ligand matches the hash recorded when it was cut out",
          got_lig == MANIFEST[pid]["crystal_ligand_copy_sha256"])

# --- 1. the glue atoms are in the pose files, and only in the failing ones -------------

print("\n1. GLUE ATOMS IN THE DOCKED POSE (text scan of the PDBQT; shipped detector cross-checked)")
models: dict[str, list[str]] = {}
for pid in FAILING + [CONTROL]:
    models[pid] = split_pdbqt_models(INPUTS / f"{pid}_docked.pdbqt")
    per_model = []
    for block in models[pid]:
        types = sorted(ad_type(ln) for ln in atom_lines(block) if is_glue(ln))
        per_model.append(types)
    shipped = pose_glue_atom_types(INPUTS / f"{pid}_docked.pdbqt")
    uniq = sorted({t for m in per_model for t in m})
    print(f"  {pid}: {len(models[pid])} modes; glue types per mode "
          f"{sorted({tuple(m) for m in per_model})}; pose_glue_atom_types -> {shipped}")
    if pid == CONTROL:
        check(f"{pid} (control, scored) carries no glue atom in any mode",
              all(not m for m in per_model) and shipped == [])
    else:
        check(f"{pid} carries exactly two CG0 and two G0 lines in every mode",
              all(m == ["CG0", "CG0", "G0", "G0"] for m in per_model) and shipped == ["CG0", "G0"],
              f"types {uniq}")

# --- 2. which side of the comparison is None -------------------------------------------

print("\n2. WHICH SIDE OF `if native_mol is None or docked_mol is None` FIRES (mode 1)")
for pid in FAILING + [CONTROL]:
    native_text = (INPUTS / f"{pid}_crystal_ligand.pdb").read_text(encoding="utf-8")
    nat, nat_msg = parse_pdb_text(native_text)
    dk, dk_msg = parse_pdb_text(pdb_from_pdbqt_block(models[pid][0]))
    print(f"  {pid}: crystal ligand parses={nat is not None} ({nat.GetNumAtoms()} heavy atoms; "
          f"arm says {RUNS[pid]['ligand_heavy_atoms']}); docked pose parses={dk is not None}"
          f"{' [' + dk_msg + ']' if dk_msg else ''}")
    check(f"{pid} crystal ligand is NOT the None side", nat is not None
          and nat.GetNumAtoms() == RUNS[pid]["ligand_heavy_atoms"])
    if pid == CONTROL:
        check(f"{pid} docked pose parses", dk is not None)
    else:
        check(f"{pid} docked pose is the None side, RDKit says \"Element 'Cg' not found\"",
              dk is None and dk_msg == "Element 'Cg' not found", dk_msg)

# --- 3. the shipped metric, as shipped, against what the benchmark stored --------------

print("\n3. SHIPPED calculate_docking_rmsd, AS-IS, EVERY MODE, vs the per-pose value the benchmark stored")
for pid in FAILING + [CONTROL]:
    stored = [p["rmsd_angstrom"] for p in RUNS[pid]["poses"]]
    got = [rmsd_of(b, pid)[0] for b in models[pid]]
    if pid == CONTROL:
        same = len(got) == len(stored) and all(
            g is not None and s is not None and abs(g - s) < 5e-4 for g, s in zip(got, stored))
        print(f"  {pid}: mode 1 = {got[0]:.3f} (stored {stored[0]:.3f}); {len(got)} modes")
    else:
        same = got == stored and all(g is None for g in got)
        print(f"  {pid}: {len(got)} modes, as-is -> {sorted({kind(g) for g in got})}, stored -> "
              f"{sorted({'None ' if s is None else 'float' for s in stored})}")
    check(f"{pid} host as-is result equals the benchmark's stored per-pose RMSD, all modes", same)

# --- 4. minimal pairs on the two glue atom types ---------------------------------------

print("\n4. MINIMAL PAIRS, MODE 1: which of the two glue atom types is enough to cause the None")
print("  (text edit of a copy of the pose; 'retype' = CG0 -> C; 'drop' = delete the G0 lines)")
print(f"  {'complex':8} {'CG0 kept,G0 kept':>18} {'CG0 kept,G0 drop':>18} {'CG0->C,G0 kept':>16} {'CG0->C,G0 drop':>16}")
for pid in FAILING + [CONTROL]:
    b = models[pid][0]
    cells = {
        (rc, dg): kind(rmsd_of(variant(b, retype_cg=rc, drop_g=dg), pid)[0])
        for rc in (False, True) for dg in (False, True)
    }
    print(f"  {pid:8} {cells[(False, False)]:>18} {cells[(False, True)]:>18} "
          f"{cells[(True, False)]:>16} {cells[(True, True)]:>16}")
    if pid == CONTROL:
        check(f"{pid} (no glue) is a number under all four edits, so the edit alone breaks nothing",
              all(v == "float" for v in cells.values()))
        check(f"{pid} the 'cleaned' edit is a byte no-op on a pose with no glue",
              cleaned(b) == b)
    else:
        check(f"{pid} None unless BOTH types are handled: only CG0->C with G0 dropped gives a number",
              cells == {(False, False): "None ", (False, True): "None ",
                        (True, False): "None ", (True, True): "float"})
# G0 alone, by RDKit's own message
b = models["2IWX"][0]
g_only = "".join(_pdbqt_line_to_pdb(ln + "\n") for ln in atom_lines(variant(b, retype_cg=True, drop_g=False)))
_, g_msg = parse_pdb_text(g_only)
check("with CG0 retyped and G0 left, RDKit's complaint moves to the G0 atom", g_msg == "Element 'G' not found", g_msg)

# --- 5. after glue handling: is each complex then scorable? ----------------------------

print("\n5. GLUE-CLEANED POSE, EVERY MODE, through the UNCHANGED shipped metric (type only, values not read)")
fell_back: dict[str, bool] = {}
for pid in FAILING:
    kinds, fb = [], []
    for block in models[pid]:
        v, msgs = rmsd_of(cleaned(block), pid)
        kinds.append(kind(v))
        fb.append(any("template-assigned path failed" in m for m in msgs))
    fell_back[pid] = all(fb)
    print(f"  {pid}: {len(kinds)} modes -> {sorted(set(kinds))}; template-assigned path failed on "
          f"{sum(fb)}/{len(fb)} modes")
    check(f"{pid} returns a number for every mode once the glue is handled",
          all(k == "float" for k in kinds))
for pid in ("2IWX", "2XYS", "3GNW"):
    check(f"{pid} is measured by the template-assigned path, no fallback", not any(
        any("template-assigned path failed" in m for m in rmsd_of(cleaned(b), pid)[1])
        for b in models[pid]))
check("3SU3 is measured ONLY through the fallback (the template path fails on every mode)",
      fell_back["3SU3"])

# --- 6. the macrocycle ring in the pose: closed or open --------------------------------

print("\n6. RING CLOSURE IN THE POSE (distance between the two CG0 carbons; a closed bond is ~1.5 A)")
for pid in FAILING:
    d = [closure_distance(b) for b in models[pid]]
    print(f"  {pid}: min {min(d):.2f}  max {max(d):.2f}  over {len(d)} modes")
    if pid == "3SU3":
        check(f"{pid} ring is open by >10 A in every mode", all(x > 10 for x in d))
    else:
        check(f"{pid} ring is closed (1.3-1.7 A) in every mode", all(1.3 < x < 1.7 for x in d))
print()
print("  distance from each G0 dummy to the NEAREST CG0 carbon, all modes (~0 A: the dummy sits on the "
      "carbon at the other end of the cut ring bond; ~1.5 A: it only reaches its own carbon):")
for pid in FAILING:
    off = []
    for b in models[pid]:
        a = atom_lines(b)
        cg = [xyz(ln) for ln in a if re.fullmatch(r"CG[0-9]", ad_type(ln))]
        g = [xyz(ln) for ln in a if re.fullmatch(r"G[0-9]", ad_type(ln))]
        off += [min(math.dist(gx, c) for c in cg) for gx in g]
    print(f"  {pid}: {min(off):.3f} - {max(off):.3f} A over {len(off)} dummies")
    if pid == "3SU3":
        check(f"{pid} dummies are NOT on a carbon (nearest CG0 is a bond length away or more)", min(off) > 1.0)
    else:
        check(f"{pid} every dummy sits within 0.1 A of a CG0 carbon", max(off) < 0.1)
print()
print(f"  {'complex':8} {'pose heavy/bonds':>18} {'template heavy/bonds':>22} {'closure atoms bonded':>22}")
for pid in FAILING:
    tmpl = Chem.RemoveHs(Chem.MolFromSmiles(RUNS[pid]["native_smiles"]))
    text = pdb_from_pdbqt_block(cleaned(models[pid][0]))
    heavy, _ = parse_pdb_text(text)
    full, _ = parse_pdb_text(text, remove_hs=False)
    # indices of the former CG0 atoms in the H-retaining mol: file order, G0 lines already dropped
    orig = [ln for ln in atom_lines(models[pid][0]) if ad_type(ln) != "G0"]
    cg_idx = [i for i, ln in enumerate(orig) if ad_type(ln) == "CG0"]
    bonded = full.GetBondBetweenAtoms(cg_idx[0], cg_idx[1]) is not None
    print(f"  {pid:8} {heavy.GetNumAtoms():>10}/{heavy.GetNumBonds():<7} "
          f"{tmpl.GetNumAtoms():>13}/{tmpl.GetNumBonds():<8} {str(bonded):>22}")
    if pid == "3SU3":
        check(f"{pid} pose has one bond fewer than the ligand and the closure atoms are not bonded",
              heavy.GetNumBonds() == tmpl.GetNumBonds() - 1 and not bonded)
    else:
        check(f"{pid} pose graph equals the ligand's and the closure atoms are bonded",
              heavy.GetNumBonds() == tmpl.GetNumBonds() and heavy.GetNumAtoms() == tmpl.GetNumAtoms()
              and bonded)

# --- 7. the validity pass: same cause or a second one ----------------------------------

print("\n7. VALIDITY PASS: `pose_mol_from_pdbqt` (the reader behind validity.pose_parsed), EVERY MODE")
print("   as-is vs glue-cleaned, and against the pose_parsed + note the benchmark stored")
for pid in FAILING:
    stored = [p["validity"]["checks"].get("pose_parsed") for p in RUNS[pid]["poses"]]
    stored_notes = [p["validity"]["notes"] for p in RUNS[pid]["poses"]]
    asis = [reader_of(b, pid) for b in models[pid]]
    clean = [reader_of(cleaned(b), pid) for b in models[pid]]
    print(f"  {pid}: stored pose_parsed {sorted(set(map(str, stored)))}; host as-is "
          f"{sorted({str(a[0]) for a in asis})}; host glue-cleaned {sorted({str(c[0]) for c in clean})}")
    check(f"{pid} host as-is pose_parsed equals the stored one on every mode",
          [a[0] for a in asis] == stored)
    if pid != "2IWX":
        check(f"{pid} host as-is reason text equals the stored note on every mode",
              all(a[1] in notes[0] for a, notes in zip(asis, stored_notes)),
              asis[0][1].split(" (")[1].rstrip(")") if " (" in asis[0][1] else "")
    if pid == "3SU3":
        check(f"{pid} stays unread after the glue is handled: a SECOND cause (open ring)",
              all(not c[0] for c in clean))
    else:
        check(f"{pid} reads on every mode once the glue is handled: the SAME cause",
              all(c[0] for c in clean))

print("\n   2IWX parses as-is but its geometry check fails; same text edit, built-in checker, mode 1")
print("   (PoseBusters, which the benchmark used, is not installed on this host)")
for pid in FAILING:
    out = []
    for label, block in (("as-is", models[pid][0]), ("glue-cleaned", cleaned(models[pid][0]))):
        with tempfile.NamedTemporaryFile("w", suffix=".pdbqt", delete=False, encoding="utf-8") as h:
            h.write("MODEL 1\n" + block + "ENDMDL\n")
        try:
            v = check_pose_from_pdbqt(h.name, reference_smiles=RUNS[pid]["native_smiles"],
                                      compute_strain=False).as_dict()
        finally:
            Path(h.name).unlink()
        out.append((label, v["failures"]))
    print(f"  {pid}: " + "; ".join(f"{lab} failures={f}" for lab, f in out))
    if pid == "2IWX":
        check("2IWX geometry failure (bond_angles) disappears when the two G0 phantoms are removed",
              out[0][1] == ["bond_angles"] and out[1][1] == [])

# --- 8. what it prices ------------------------------------------------------------------

print("\n8. WHAT MAKING THEM SCORABLE COULD DO TO THE PUBLISHED FIGURE (bounds from counts, not estimates)")
base = 34
for n, label in ((base, "published, shipped metric"),
                 (base + 3, "if 2IWX, 2XYS, 3GNW all scored < 2 A"),
                 (base + 4, "if 3SU3 (open ring) also scored < 2 A")):
    lo, hi = clopper_pearson_interval(n, 58)
    print(f"  {n}/58 = {100 * n / 58:.1f} %  (exact Clopper-Pearson 95 % {lo:.1f} - {hi:.1f})  {label}")

print()
if failures:
    print(f"RESULT: FAIL ({len(failures)} check(s) failed)")
    for f in failures:
        print("  - " + f)
    raise SystemExit(1)
print("RESULT: PASS (every check above held)")
