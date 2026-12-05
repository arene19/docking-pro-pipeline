"""Tests for VKORC1-only receptor prep flags, receptor prep-tool tracking,
and the 1HSG Meeko/OXT regression fix (Task 3)."""

from __future__ import annotations

import math
from pathlib import Path

from docking_pro.pipeline.config_utils import is_vkorc1_target, receptor_prep_flags
from docking_pro.pipeline.protein_prep import (
    ReceptorPrepResult,
    _fix_implausible_terminal_oxt,
    receptor_basename,
)


def test_is_vkorc1_target_by_name():
    assert is_vkorc1_target("VKORC1_Human", {"pdb_id": "1ABC"})


def test_is_vkorc1_target_by_pdb_id():
    assert is_vkorc1_target("MyTarget", {"pdb_id": "6WV3"})


def test_is_vkorc1_target_false_for_other_proteins():
    assert not is_vkorc1_target("EGFR", {"pdb_id": "1M17"})


def test_receptor_prep_flags_vkorc1_passes_through():
    info = {"pdb_id": "6WV3", "strip_disulfides": True, "relax_sterics": True}
    assert receptor_prep_flags("VKORC1_Human", info) == (True, True)


def test_receptor_prep_flags_non_vkorc1_forced_off():
    warnings: list[str] = []
    info = {"pdb_id": "1M17", "strip_disulfides": True, "relax_sterics": True}
    flags = receptor_prep_flags("EGFR", info, warn_callback=warnings.append)
    assert flags == (False, False)
    assert len(warnings) == 1
    assert "ignored" in warnings[0]


def test_receptor_basename_reduced_suffix():
    oxidized = receptor_basename("VKORC1_Human", "single", ["A"], reduced=False)
    reduced = receptor_basename("VKORC1_Human", "single", ["A"], reduced=True)
    assert oxidized == "VKORC1_Human_chainA_protonated"
    assert reduced == "VKORC1_Human_chainA_protonated_reduced"
    assert oxidized != reduced


def test_receptor_prep_result_defaults_to_empty_heterogens():
    result = ReceptorPrepResult("out.pdbqt", "meeko")
    assert result.pdbqt_path == "out.pdbqt"
    assert result.tool == "meeko"
    assert result.heterogens_stripped == []


def _atom_line(
    serial: int,
    name: str,
    resname: str,
    chain: str,
    resseq: int,
    x: float,
    y: float,
    z: float,
    element: str = "C",
) -> str:
    """Build a fixed-column PDB ATOM record for synthetic prep-fix fixtures."""
    line = [" "] * 80
    line[0:6] = list("ATOM  ")
    line[6:11] = list(f"{serial:>5}")
    name_field = f" {name:<3}" if len(name) < 4 else f"{name:<4}"
    line[12:16] = list(name_field[:4])
    line[17:20] = list(f"{resname:>3}")
    line[21] = chain
    line[22:26] = list(f"{resseq:>4}")
    line[30:38] = list(f"{x:8.3f}")
    line[38:46] = list(f"{y:8.3f}")
    line[46:54] = list(f"{z:8.3f}")
    line[76:78] = list(f"{element:>2}")
    return "".join(line) + "\n"


# Minimal reproduction of the 1HSG (HIV protease chain A, residue PHE99)
# structural issue from Task 3: PDBFixer's addMissingAtoms() placed a new
# C-terminal OXT atom only ~1.8 Å from CA (expected ~2.2-2.5 Å), which
# Meeko's RDKit-based bond-order perception misreads as a real CA-OXT bond,
# inflating CA to 5 bonds and raising an AtomValenceException. Coordinates
# below are the exact ones from that residue (a handful of floats, not a
# full structure) so the regression test exercises the real failure mode.
_BAD_OXT_RESIDUE = {
    "CA": (25.376, 33.754, -8.172),
    "C": (25.726, 34.383, -9.544),
    "O": (24.797, 34.890, -10.226),
    "OXT": (26.805, 34.047, -9.229),  # ~1.80 Å from CA — implausibly short
}

# Same residue shape but with a correctly-placed OXT (as seen on 6WV3 HIS380,
# which never triggered the Meeko failure) — must be left untouched.
_GOOD_OXT_RESIDUE = {
    "CA": (30.058, 24.343, 32.520),
    "C": (31.578, 24.172, 32.456),
    "O": (32.210, 24.501, 31.449),
    "OXT": (31.768, 23.505, 33.642),  # ~2.21 Å from CA
}


def _write_terminal_residue_pdb(tmp_path, coords: dict[str, tuple[float, float, float]]) -> Path:
    lines = [
        _atom_line(1, "N", "PHE", "A", 99, 24.539, 34.602, -7.287, "N"),
        _atom_line(2, "CA", "PHE", "A", 99, *coords["CA"]),
        _atom_line(3, "C", "PHE", "A", 99, *coords["C"]),
        _atom_line(4, "O", "PHE", "A", 99, *coords["O"]),
        _atom_line(5, "OXT", "PHE", "A", 99, *coords["OXT"]),
    ]
    path = Path(tmp_path) / "terminal_residue.pdb"
    path.write_text("".join(lines), encoding="utf-8")
    return path


def _angle_degrees(
    a: tuple[float, float, float], vertex: tuple[float, float, float], c: tuple[float, float, float]
) -> float:
    """Angle a-vertex-c in degrees."""
    v1 = tuple(a[i] - vertex[i] for i in range(3))
    v2 = tuple(c[i] - vertex[i] for i in range(3))
    n1 = math.sqrt(sum(x * x for x in v1))
    n2 = math.sqrt(sum(x * x for x in v2))
    cos_theta = sum(v1[i] * v2[i] for i in range(3)) / (n1 * n2)
    return math.degrees(math.acos(max(-1.0, min(1.0, cos_theta))))


def test_fix_implausible_terminal_oxt_corrects_short_ca_oxt_distance(tmp_path):
    """Regression for Task 3: the 1HSG/HIV-protease Meeko AtomValenceException."""
    path = _write_terminal_residue_pdb(tmp_path, _BAD_OXT_RESIDUE)

    fixed = _fix_implausible_terminal_oxt(path)
    assert fixed == 1, "must detect and correct the implausible OXT placement"

    lines = path.read_text(encoding="utf-8").splitlines()
    oxt_line = next(line for line in lines if line[12:16].strip() == "OXT")
    ca_line = next(line for line in lines if line[12:16].strip() == "CA")
    c_line = next(line for line in lines if line[12:16].strip() == "C")
    o_line = next(line for line in lines if line[12:16].strip() == "O")

    def _xyz(line: str) -> tuple[float, float, float]:
        return (float(line[30:38]), float(line[38:46]), float(line[46:54]))

    new_oxt, ca, c, o = _xyz(oxt_line), _xyz(ca_line), _xyz(c_line), _xyz(o_line)

    # (b) corrected CA-OXT distance must land in the plausible non-bonded 1-3
    # contact range for a carboxylate, not merely "no longer implausible".
    new_ca_oxt_distance = math.dist(ca, new_oxt)
    assert 2.2 <= new_ca_oxt_distance <= 2.5, (
        f"corrected CA-OXT distance {new_ca_oxt_distance:.3f} A falls outside the "
        "plausible ~2.2-2.5 A range for a non-bonded 1-3 contact"
    )

    # (c) the fix mirrors the existing C-O bond across the CA-C axis: the new
    # C-OXT bond length must match the existing C-O bond length, and OXT must
    # be positioned symmetrically to O (equal C-CA-OXT / C-CA-O... i.e. equal
    # angles from the shared CA-C and O-C directions), coplanar with CA/C/O —
    # not just "moved somewhere that happens to clear the distance check".
    c_o_length = math.dist(c, o)
    c_oxt_length = math.dist(c, new_oxt)
    assert math.isclose(c_o_length, c_oxt_length, abs_tol=1e-3), (
        "new OXT must preserve the C-O carboxylate bond length "
        f"(C-O={c_o_length:.3f} A, C-OXT={c_oxt_length:.3f} A)"
    )

    # Mirror/bisector symmetry: OXT is placed along the negated bisector of
    # the CA-C and O-C bond directions, so it makes an equal angle with each
    # of them (the defining property of "mirroring O across the CA-C axis").
    angle_ca_c_oxt = _angle_degrees(ca, c, new_oxt)
    angle_o_c_oxt = _angle_degrees(o, c, new_oxt)
    assert math.isclose(angle_ca_c_oxt, angle_o_c_oxt, abs_tol=0.5), (
        "new OXT must make equal angles with the CA-C and O-C bonds (mirror symmetry), "
        f"got angle(CA-C-OXT)={angle_ca_c_oxt:.2f} deg vs angle(O-C-OXT)={angle_o_c_oxt:.2f} deg"
    )

    # Coplanarity: the reflected OXT must stay in the CA-C-O plane (a true
    # mirror across the CA-C axis cannot leave that plane).
    def _sub(a, b):
        return tuple(a[i] - b[i] for i in range(3))

    def _cross(a, b):
        return (
            a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0],
        )

    normal = _cross(_sub(ca, c), _sub(o, c))
    normal_len = math.sqrt(sum(x * x for x in normal)) or 1.0
    normal = tuple(x / normal_len for x in normal)
    out_of_plane = sum(normal[i] * (new_oxt[i] - c[i]) for i in range(3))
    assert abs(out_of_plane) < 1e-2, (
        f"new OXT position ({out_of_plane:.4f} A out of plane) is not coplanar with "
        "the existing CA-C-O plane, so it cannot be a mirror of the C-O bond"
    )


def test_fix_implausible_terminal_oxt_leaves_good_geometry_untouched(tmp_path):
    """No false positives: a receptor whose OXT was already placed well (e.g. 6WV3) is a no-op."""
    path = _write_terminal_residue_pdb(tmp_path, _GOOD_OXT_RESIDUE)
    original = path.read_text(encoding="utf-8")

    fixed = _fix_implausible_terminal_oxt(path)

    assert fixed == 0
    assert path.read_text(encoding="utf-8") == original


def test_fix_implausible_terminal_oxt_missing_file_is_noop(tmp_path):
    assert _fix_implausible_terminal_oxt(Path(tmp_path) / "does_not_exist.pdb") == 0


# ---------------------------------------------------------------------------
# Sanity-check findings: is the OXT/Meeko bug class closed for other common
# demo PDBs? (see scripts/sanity_check_receptor_prep_pdbs.py to re-run live)
# ---------------------------------------------------------------------------
#
# The 1HSG fix above was diagnosed and verified for that one structure. Before
# assuming the whole bug *class* is closed, `scripts/sanity_check_receptor_prep_pdbs.py`
# was run against the two PDB IDs already used in this codebase (workspaces/*/
# config.yaml, docs/*_QUICKSTART.md) plus 5 other commonly-referenced
# benchmark/demo targets, driving the real pipeline (download -> clean_protein
# -> add_hydrogens_pdbfixer -> protein_to_pdbqt) with the real PDBFixer/Meeko/
# OpenBabel toolchain (not mocked — this needs network + the `docking` conda
# env; it is intentionally not a pytest test for that reason).
#
# Results (chain A, single-chain default prep):
#
#   PDB   | tool     | notes
#   ------|----------|---------------------------------------------------------
#   6WV3  | meeko    | already known-good (product default target, VKORC1)
#   1HSG  | meeko    | known-good *because* of the OXT fix above (still
#         |          | triggers "corrected 1 implausible terminal OXT
#         |          | placement" every run — confirms the fix keeps firing)
#   1M17  | meeko    | NEW: also hit the *same* short-CA-OXT geometry bug
#         |          | (EGFR kinase, C-terminal residue) — already-shipped fix
#         |          | covers it with no code changes needed
#   3PTB  | meeko    | clean; BEN + CA (calcium) stripped as heterogens
#         |          | (expected PDBFixer behavior, unrelated to OXT)
#   2RH1  | meeko    | clean; several lipid/cholesterol heterogens stripped
#         |          | (expected for a GPCR solved in lipidic cubic phase)
#   6LU7  | meeko    | NEW: also hit the *same* short-CA-OXT geometry bug
#         |          | (SARS-CoV-2 Mpro) — already-shipped fix covers it
#   4HHB  | openbabel| FALLS BACK — but for a *different, unrelated* root
#         |          | cause (see below). Not covered, and should NOT be
#         |          | covered, by `_fix_implausible_terminal_oxt`.
#
# 4HHB root cause (deliberately NOT auto-fixed in this session):
#   Meeko raises `AtomValenceException: Explicit valence for atom # 6 C, 5`
#   while parsing chain A. This is unrelated to any C-terminal atom: VAL A/96
#   in the *deposited* 4HHB coordinates has its CB-CG1 and CB-CG2 bond
#   distances collapsed to ~1.11 A and ~1.02 A (a normal C-C single bond is
#   ~1.53 A), with abnormally high crystallographic B-factors (CB=29.8,
#   CG1=48.4, CG2=70.9) — i.e. genuine electron-density disorder in the 1984
#   deposit itself, reproducible from the raw PDB download before this
#   pipeline touches it (PDBFixer/protonation do not alter those coordinates).
#
#   This differs from the OXT bug in a way that matters for whether it's
#   safely auto-fixable: the OXT fix works because exactly one substituent
#   (OXT) is bad while the other two (CA, O) are trustworthy, so the ideal sp2
#   mirror position is well-determined. For VAL96, *both* branch atoms (CG1
#   and CG2) are simultaneously implausible off a single sp3 center (CB) with
#   only one trustworthy reference bond (CB-CA) — there isn't enough good
#   geometry left to re-derive two ideal tetrahedral substituent positions
#   without extra assumptions (e.g. an arbitrary reference dihedral/rotamer),
#   which would make the "fix" a geometry guess rather than a geometry repair.
#   Extending `_fix_implausible_terminal_oxt` (or writing a generic version of
#   it) to paper over this would be exactly the kind of broad, under-verified
#   hack this sanity check was meant to avoid. OpenBabel's fallback conversion
#   already produces a usable (if lower-fidelity) PDBQT, so the existing
#   Meeko -> ADFR -> OpenBabel fallback chain and the "🟠 OpenBabel" prep
#   badge are the correct behavior here, not a bug to silently mask.
#
# Net: the short-CA-OXT bug class is confirmed fixed generically (2/5 fresh
# PDBs hit it and were auto-corrected transparently), and one additional,
# unrelated receptor-prep fallback cause was identified and documented rather
# than papered over.
