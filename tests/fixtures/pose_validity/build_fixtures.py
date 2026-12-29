"""Regenerate the pose-validity fixtures.

Run inside the app image, with the 1GPK PDB entry alongside it:

    docker run --rm -v <repo>:/repo docking-pro:1.0.4 \
        python /repo/tests/fixtures/pose_validity/build_fixtures.py /path/to/1GPK.pdb

The fixtures are committed, so this script is not part of the test run — it is
here so a reader can see exactly how each invalid pose was constructed and
regenerate it.  Every perturbation below is chosen to break one check and
leave the others alone: torsions are rotated rather than atoms displaced where
that is possible, because rotating a dihedral leaves every bond length and
bond angle in the molecule untouched.
"""

from __future__ import annotations

import sys
from pathlib import Path

from rdkit import Chem
from rdkit.Chem import AllChem, rdMolTransforms

OUT = Path(__file__).resolve().parent

#: Huperzine A, the co-crystal ligand of 1GPK (CASF-2013 core set, and one of
#: the complexes in src/docking_pro/validation/benchmark_sets/
#: casf2013_core_subset20.json). SMILES from the RCSB chemical-component
#: record for HUP.
HUP_SMILES = r"C/C=C/1\[C@@H]2CC3=C([C@]1(CC(=C2)C)N)C=CC(=O)N3"

#: A small flexible amide used for the geometry fixtures: one aromatic ring,
#: one defined stereocentre, three rotatable bonds.
PROBE_SMILES = "c1ccc(cc1)C(=O)N[C@@H](C)CCCCOc1ccccc1"


def write_pdbqt(mol: Chem.Mol, path: Path, *, remark: str) -> None:
    """Write a single-model PDBQT with AutoDock atom types in columns 77-78.

    Minimal on purpose: the pose-validity path only ever reads ATOM/HETATM
    coordinates and the atom-type column, so a full torsion tree would be
    decoration.  Column positions follow the PDB specification exactly (x
    starts at column 31) because ``_pdbqt_model_to_pdb`` passes columns 1-66
    straight through, and RDKit then parses them as a PDB file.  Atom names are
    made unique (``C1``, ``C2``, ...) for the same reason: a PDB residue with
    several atoms of the same name is ambiguous.
    """
    conf = mol.GetConformer()
    # MODEL/ENDMDL wrappers, because that is what Vina writes and what
    # _pdbqt_model_to_pdb counts models by: a file without them has no model 0.
    lines = [f"REMARK  {remark}", "MODEL        1", "ROOT"]
    counts: dict[str, int] = {}
    for index, atom in enumerate(mol.GetAtoms()):
        position = conf.GetAtomPosition(index)
        symbol = atom.GetSymbol().upper()
        counts[symbol] = counts.get(symbol, 0) + 1
        name = f"{symbol}{counts[symbol]}"
        ad_type = {"C": "C", "N": "NA", "O": "OA", "S": "SA"}.get(symbol, symbol)
        if symbol == "C" and atom.GetIsAromatic():
            ad_type = "A"
        lines.append(
            f"ATOM  {index + 1:>5} {name:<4} UNL A   1    "
            f"{position.x:>8.3f}{position.y:>8.3f}{position.z:>8.3f}"
            f"  1.00  0.00     0.000 {ad_type:<2}"
        )
    lines += ["ENDROOT", "TORSDOF 0", "ENDMDL", ""]
    path.write_text("\n".join(lines), encoding="utf-8")


def embed(smiles: str, seed: int = 20261226) -> Chem.Mol:
    """A clean, MMFF-relaxed 3D conformer, heavy atoms only."""
    mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
    params = AllChem.ETKDGv3()
    params.randomSeed = seed
    if AllChem.EmbedMolecule(mol, params) != 0:
        raise SystemExit(f"could not embed {smiles}")
    AllChem.MMFFOptimizeMolecule(mol, mmffVariant="MMFF94s", maxIters=2000)
    return Chem.RemoveHs(mol)


def rotatable_torsions(mol: Chem.Mol) -> list[tuple[int, int, int, int]]:
    """Every rotatable single bond, as four atom indices spanning it."""
    pattern = Chem.MolFromSmarts("[!$(*#*)&!D1]-&!@[!$(*#*)&!D1]")
    torsions: list[tuple[int, int, int, int]] = []
    for begin, end in mol.GetSubstructMatches(pattern):
        before = [n.GetIdx() for n in mol.GetAtomWithIdx(begin).GetNeighbors() if n.GetIdx() != end]
        after = [n.GetIdx() for n in mol.GetAtomWithIdx(end).GetNeighbors() if n.GetIdx() != begin]
        if before and after:
            torsions.append((before[0], begin, end, after[0]))
    if not torsions:
        raise SystemExit("no rotatable bond found")
    return torsions


def closest_nonbonded(mol: Chem.Mol) -> float:
    """Shortest distance between atoms more than three bonds apart."""
    conf = mol.GetConformer()
    positions = [conf.GetAtomPosition(i) for i in range(mol.GetNumAtoms())]
    paths = Chem.GetDistanceMatrix(mol)
    return min(
        (positions[i] - positions[j]).Length()
        for i in range(mol.GetNumAtoms())
        for j in range(i + 1, mol.GetNumAtoms())
        if paths[i][j] > 3
    )


def translate(mol: Chem.Mol, offset: tuple[float, float, float]) -> Chem.Mol:
    moved = Chem.Mol(mol)
    conf = moved.GetConformer()
    for index in range(moved.GetNumAtoms()):
        position = conf.GetAtomPosition(index)
        conf.SetAtomPosition(
            index,
            (position.x + offset[0], position.y + offset[1], position.z + offset[2]),
        )
    return moved


def centre_on_origin(mol: Chem.Mol) -> Chem.Mol:
    conf = mol.GetConformer()
    points = [conf.GetAtomPosition(i) for i in range(mol.GetNumAtoms())]
    cx = sum(p.x for p in points) / len(points)
    cy = sum(p.y for p in points) / len(points)
    cz = sum(p.z for p in points) / len(points)
    return translate(mol, (-cx, -cy, -cz))


def build_geometry_fixtures() -> None:
    base = centre_on_origin(embed(PROBE_SMILES))
    write_pdbqt(base, OUT / "valid_pose.pdbqt", remark="Clean MMFF94s-relaxed conformer; the control.")

    # --- self clash: fold the molecule onto itself by rotating torsions.
    # A dihedral rotation moves atoms without changing any bond length or any
    # bond angle, so the only thing that can fail is the internal clash check.
    #
    # The target window matters. RDKit perceives a PDB file's bonds by
    # proximity, so two non-bonded carbons driven closer than ~2.2 A would be
    # perceived as *bonded* and the pose would no longer match its SMILES —
    # the checker would report an unreadable pose rather than a clash. Real
    # Vina output sits in the same regime for the same reason (its repulsion
    # term is steep), so the fixture is built where a real bad pose lives:
    # closer than the 0.75 x (1.70 + 1.70) = 2.55 A carbon-carbon clash limit,
    # but no closer than CLASH_TARGET_FLOOR.
    CLASH_TARGET_CEILING = 2.45
    CLASH_TARGET_FLOOR = 2.25
    clash = Chem.Mol(base)
    conf = clash.GetConformer()
    applied: list[str] = []
    best = closest_nonbonded(clash)
    for torsion in rotatable_torsions(clash):
        start = rdMolTransforms.GetDihedralDeg(conf, *torsion)
        chosen, chosen_distance = None, best
        for angle in range(0, 360, 5):
            rdMolTransforms.SetDihedralDeg(conf, *torsion, float(angle))
            distance = closest_nonbonded(clash)
            # Prefer the angle that lands inside the window; failing that, the
            # one that gets closest to it from above.
            if distance < CLASH_TARGET_FLOOR:
                continue
            if distance < chosen_distance:
                chosen, chosen_distance = angle, distance
        if chosen is None:
            rdMolTransforms.SetDihedralDeg(conf, *torsion, start)
            continue
        rdMolTransforms.SetDihedralDeg(conf, *torsion, float(chosen))
        best = chosen_distance
        applied.append(f"{'-'.join(str(i) for i in torsion)}={chosen} deg")
        if best <= CLASH_TARGET_CEILING:
            break
    if not (CLASH_TARGET_FLOOR <= best <= CLASH_TARGET_CEILING):
        raise SystemExit(f"no torsion combination landed in the clash window (best {best:.2f} A)")
    write_pdbqt(
        clash,
        OUT / "invalid_self_clash.pdbqt",
        remark="Torsions " + ", ".join(applied) + f": non-bonded atoms {best:.2f} A apart, "
        "inside the 2.55 A C-C clash limit. Bond lengths and angles are untouched by a "
        "dihedral rotation.",
    )

    # --- broken bond: compress one terminal bond along its own direction.
    # Moving a terminal atom along the bond vector changes that bond's length
    # and nothing else: every angle at its neighbour keeps its direction, and
    # the atom's 1-3 and 1-4 neighbours are excluded from the clash test.
    #
    # Compressed rather than stretched, and for the same reason the self-clash
    # fixture is kept above 2.25 A: a bond stretched past ~1.85 A stops being
    # perceived as a bond at all, which reads as an unreadable pose instead of
    # a bad bond length. 0.85 A puts the bond at ~0.68 x PoseBusters' lower
    # distance-geometry bound for a C-O single bond, inside its 0.75 cutoff
    # (1.05 A was tried first and came out at 0.84 x, which passes).
    compressed = Chem.Mol(base)
    conf = compressed.GetConformer()
    terminal, neighbour = next(
        (atom.GetIdx(), atom.GetNeighbors()[0].GetIdx())
        for atom in compressed.GetAtoms()
        if atom.GetDegree() == 1 and atom.GetSymbol() == "O"
    )
    tip = conf.GetAtomPosition(terminal)
    root = conf.GetAtomPosition(neighbour)
    direction = tip - root
    direction.Normalize()
    conf.SetAtomPosition(
        terminal,
        (root.x + direction.x * 0.85, root.y + direction.y * 0.85, root.z + direction.z * 0.85),
    )
    write_pdbqt(
        compressed,
        OUT / "invalid_broken_bond.pdbqt",
        remark=f"Terminal O{terminal}-C{neighbour} bond compressed to 0.85 A along its own "
        "direction, so no bond angle changes.",
    )

    # --- non-planar aromatic ring: displace one ring carbon perpendicular to
    # the ring plane. This is the one perturbation that cannot be made
    # orthogonal: buckling a ring necessarily strains the bonds and angles at
    # the displaced atom, so the displacement is kept as small as will trip the
    # flatness check (see the test, which asserts the flatness failure by name
    # rather than asserting it is the only failure).
    buckled = Chem.Mol(base)
    conf = buckled.GetConformer()
    ring = next(
        r for r in buckled.GetRingInfo().AtomRings()
        if all(buckled.GetAtomWithIdx(i).GetIsAromatic() for i in r)
    )
    import numpy as np

    coords = np.array([[*conf.GetAtomPosition(i)] for i in ring])
    centred = coords - coords.mean(axis=0)
    normal = np.linalg.svd(centred, full_matrices=False)[2][-1]
    target = ring[0]
    position = conf.GetAtomPosition(target)
    conf.SetAtomPosition(
        target,
        (
            position.x + float(normal[0]) * 0.55,
            position.y + float(normal[1]) * 0.55,
            position.z + float(normal[2]) * 0.55,
        ),
    )
    write_pdbqt(
        buckled,
        OUT / "invalid_nonplanar_aromatic.pdbqt",
        remark=f"Aromatic carbon {target} displaced 0.55 A along the ring normal.",
    )

    # --- inverted stereocentre: a clean conformer of the epimer. Every
    # geometry check passes; only the comparison with the input SMILES fails.
    epimer_smiles = PROBE_SMILES.replace("[C@@H]", "[C@H]")
    epimer = centre_on_origin(embed(epimer_smiles, seed=99))
    write_pdbqt(
        epimer,
        OUT / "invalid_inverted_stereocentre.pdbqt",
        remark=f"Clean conformer of the epimer {epimer_smiles}; checked against {PROBE_SMILES}.",
    )

    # --- outside the grid box: the control pose, translated 20 A away.
    write_pdbqt(
        translate(base, (20.0, 0.0, 0.0)),
        OUT / "invalid_outside_grid_box.pdbqt",
        remark="The control pose translated +20 A along x, outside a 20 A box at the origin.",
    )

    # --- receptor overlap: the control pose, translated onto the receptor
    # slab below. Internal geometry is identical to the control.
    write_pdbqt(
        translate(base, (0.0, 0.0, -6.0)),
        OUT / "invalid_receptor_overlap.pdbqt",
        remark="The control pose translated -6 A along z, into clash_receptor.pdb's carbon slab.",
    )

    # --- strained conformer: eclipse the saturated-linker torsions, leaving
    # the control's bond lengths and angles alone. Only the torsions whose four
    # atoms are all sp3 are touched, so no conjugated or amide torsion is
    # twisted out of plane (which would fail double_bond_flatness rather than
    # register as strain). The result must still be a *valid* pose: the point
    # of the fixture is that strain is reported separately from the verdict,
    # so it has to be readable and clash-free to prove that.
    strained = Chem.Mol(base)
    conf = strained.GetConformer()
    eclipsed: list[str] = []
    for torsion in rotatable_torsions(strained):
        if not all(
            strained.GetAtomWithIdx(index).GetHybridization() == Chem.HybridizationType.SP3
            for index in torsion
        ):
            continue
        start = rdMolTransforms.GetDihedralDeg(conf, *torsion)
        rdMolTransforms.SetDihedralDeg(conf, *torsion, 0.0)
        if closest_nonbonded(strained) < CLASH_TARGET_FLOOR + 0.3:
            rdMolTransforms.SetDihedralDeg(conf, *torsion, start)
            continue
        eclipsed.append("-".join(str(i) for i in torsion))
    if not eclipsed:
        raise SystemExit("no sp3 torsion could be eclipsed without clashing")
    write_pdbqt(
        strained,
        OUT / "strained_pose.pdbqt",
        remark="sp3 torsions " + ", ".join(eclipsed) + " forced to 0 deg (eclipsed); "
        "same bond lengths and angles as valid_pose.pdbqt.",
    )


def build_receptors() -> None:
    """Two synthetic receptors: a plain carbon slab, and a zinc site."""
    # A flat sheet of carbons at z = -8, below the control pose's position, so
    # a pose translated down by 6 A overlaps it and the control pose does not.
    lines = []
    serial = 0
    for xi in range(-4, 5):
        for yi in range(-4, 5):
            serial += 1
            lines.append(
                f"ATOM  {serial:>5}  CA  ALA A{serial:>4}    "
                f"{xi * 2.0:>8.3f}{yi * 2.0:>8.3f}{-8.0:>8.3f}  1.00 20.00           C"
            )
    lines.append("END")
    (OUT / "clash_receptor.pdb").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # A zinc site: one Zn, with three coordinating histidine-like N atoms at
    # 2.1 A, far enough from the origin that only a ligand atom placed at the
    # coordination distance meets it.
    zinc = [
        "HETATM    1 ZN    ZN A 301       0.000   0.000   0.000  1.00 15.00          ZN",
        "ATOM      2  NE2 HIS A  94       2.100   0.000   0.000  1.00 15.00           N",
        "ATOM      3  NE2 HIS A  96       0.000   2.100   0.000  1.00 15.00           N",
        "ATOM      4  ND1 HIS A 119       0.000   0.000  -2.100  1.00 15.00           N",
        "END",
    ]
    (OUT / "zinc_receptor.pdb").write_text("\n".join(zinc) + "\n", encoding="utf-8")


#: The flexible-docking pose F11 was found on: unmodified Vina output from a
#: real Academic install, committed beside the review that demonstrated it.
#: The fixture below is built from this file rather than from a second pose,
#: so the receptor and the pose cannot drift apart.
FLEXIBLE_POSE = (
    OUT.parents[2] / "docs" / "reviews" / "a5-pose-validity-repro" / "aspirin_flexible_docked.pdbqt"
)


def build_flexible_receptor() -> None:
    """The receptor that the flexible pose was docked into, as it was INPUT.

    What this fixture is for: once the ligand/side-chain split is right, the
    clash check is reached for the first time on a flexible pose, and it is
    handed the receptor file — which holds every side-chain in its *input*
    rotamer, including the ones Vina then moved.  Flexible docking exists
    because the ligand wants the space such a side-chain vacates, so testing
    the ligand against the input rotamer reports a clash with a conformation
    the protein is not in.  This receptor makes that concrete: the two
    flexible residues are written with their side-chains swung into the
    ligand, which is what "the rotamer Vina moved out of the way" means.

    Construction, and why each part of it:

    * the backbone N, C and O of each flexible residue are written at
      plausible offsets from CA and are NOT displaced -- a backbone does not
      move in side-chain docking, the ``BEGIN_RES`` block does not carry it,
      and the merge must therefore keep it rather than drop the whole residue;
    * CA is written at the pose's own CA, unmoved, because CA is the anchor
      Vina rotates the side-chain about;
    * CB and beyond are rigidly translated so that the closest side-chain
      atom sits ``CLASH_DISTANCE`` from a ligand heavy atom.  A rigid
      translation keeps the side-chain's own geometry intact, so the only
      thing wrong with this receptor is where the side-chain points.

    1.30 A is far inside 0.75 x (1.70 + 1.70) = 2.55 A for a carbon-carbon
    pair, so a clash check that is handed this receptor and does not
    substitute the docked rotamer must report a clash.  That is the control
    the test asserts before asserting the fix.

    What this fixture is NOT: a physical protein.  Translating the side-chain
    while CA stays put stretches the CA-CB bond (7.3 A for the tyrosine), and
    no rotamer library would produce it.  That is deliberate and harmless —
    the clash check reads coordinates and elements, never bonds, and the
    alternative (moving CA too) would drag the backbone onto the ligand and
    leave a clash that survives the substitution, which would test nothing.
    """
    CLASH_DISTANCE = 1.30
    #: Backbone offsets from CA, in Angstrom. Real N-CA, CA-C and C=O
    #: distances; direction is arbitrary, because what matters is only that
    #: these atoms exist, are not in the BEGIN_RES block, and are too far from
    #: the ligand to clash on their own.
    BACKBONE = {"N": (-1.46, 0.0, 0.0), "C": (0.0, -1.52, 0.0), "O": (0.0, -2.52, 1.0)}

    text = FLEXIBLE_POSE.read_text(encoding="utf-8")
    ligand: list[tuple[float, float, float]] = []
    residues: dict[tuple[str, str, str], list[tuple[str, tuple[float, float, float]]]] = {}
    in_flexible = False
    for line in text.splitlines():
        if line.startswith("ENDMDL"):
            break  # model 1 only: the residues are the same in every model
        if line.startswith("BEGIN_RES"):
            in_flexible = True
            continue
        if line.startswith("END_RES"):
            in_flexible = False
            continue
        if not line.startswith(("ATOM", "HETATM")):
            continue
        element = line[76:].strip().split()[0].upper() if len(line) > 76 else ""
        if element in {"H", "HD", "HS"}:
            continue
        point = (float(line[30:38]), float(line[38:46]), float(line[46:54]))
        if in_flexible:
            key = (line[17:20].strip(), line[21:22].strip(), line[22:26].strip())
            residues.setdefault(key, []).append((line[12:16].strip(), point))
        else:
            ligand.append(point)

    def distance(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
        return sum((p - q) ** 2 for p, q in zip(a, b)) ** 0.5

    lines: list[str] = []
    serial = 0
    for (resname, chain, resnum), atoms in residues.items():
        ca = next(point for name, point in atoms if name == "CA")
        side_chain = [(name, point) for name, point in atoms if name != "CA"]
        # Translate the side-chain so its first atom lands CLASH_DISTANCE from
        # the ligand atom it is already nearest to: the smallest displacement
        # that makes this residue's input rotamer overlap the ligand.
        anchor_name, anchor = side_chain[0]
        target = min(ligand, key=lambda p: distance(anchor, p))
        span = distance(anchor, target)
        scale = (span - CLASH_DISTANCE) / span
        shift = tuple((target[i] - anchor[i]) * scale for i in range(3))
        placed = [("CA", ca)]
        placed += [
            (name, (point[0] + shift[0], point[1] + shift[1], point[2] + shift[2]))
            for name, point in side_chain
        ]
        placed += [
            (name, (ca[0] + dx, ca[1] + dy, ca[2] + dz))
            for name, (dx, dy, dz) in BACKBONE.items()
        ]
        for name, (x, y, z) in placed:
            serial += 1
            element = name[0]
            padded = f" {name:<3}" if len(name) < 4 else name
            lines.append(
                f"ATOM  {serial:>5} {padded}{resname:>4} {chain}{resnum:>4}    "
                f"{x:>8.3f}{y:>8.3f}{z:>8.3f}  1.00 20.00          {element:>2}"
            )
    lines.append("END")
    (OUT / "flexible_input_rotamer_receptor.pdb").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )


def build_metal_ligand() -> None:
    """An acetate whose carboxylate oxygen coordinates the zinc at 2.05 A.

    2.05 A is a textbook Zn-O(carboxylate) distance and is far inside
    0.75 x (r_vdW(Zn) + r_vdW(O)) = 2.18 A, so a naive clash check calls it a
    violation. That is the whole point of the metal exemption.
    """
    mol = embed("CC(=O)[O-]")
    conf = mol.GetConformer()
    oxygens = [a.GetIdx() for a in mol.GetAtoms() if a.GetSymbol() == "O"]
    anchor = oxygens[0]
    position = conf.GetAtomPosition(anchor)
    # Put the coordinating oxygen 2.05 A from the zinc, along +z (the zinc's
    # one free coordination direction given the three histidine nitrogens).
    mol = translate(
        mol,
        (-position.x, -position.y, -position.z + 2.05),
    )
    write_pdbqt(
        mol,
        OUT / "metal_coordinating_pose.pdbqt",
        remark="Acetate with a carboxylate O 2.05 A from zinc_receptor.pdb's Zn.",
    )


def build_crystal_pose(source_pdb: Path) -> None:
    """Extract 1GPK's huperzine A pose and its pocket, straight from the deposit.

    The pose is the deposited crystallographic conformer — not a docked one —
    so a validity checker that rejects it is broken, which is exactly what the
    test asserts.
    """
    ligand: list[str] = []
    protein: list[tuple[float, float, float, str]] = []
    for line in source_pdb.read_text(encoding="utf-8").splitlines():
        if not line.startswith(("ATOM", "HETATM")):
            continue
        resname = line[17:20].strip().upper()
        element = line[76:78].strip().upper()
        if element in {"H", "D"}:
            continue
        if resname == "HUP":
            ligand.append(line)
        elif resname not in {"HOH", "NAG"}:
            protein.append((float(line[30:38]), float(line[38:46]), float(line[46:54]), line))
    if not ligand:
        raise SystemExit("no HUP atoms in the source PDB")

    centre = [
        sum(float(line[30 + 8 * axis : 38 + 8 * axis]) for line in ligand) / len(ligand)
        for axis in range(3)
    ]
    pocket = [
        line
        for x, y, z, line in protein
        if (x - centre[0]) ** 2 + (y - centre[1]) ** 2 + (z - centre[2]) ** 2 <= 12.0**2
    ]
    (OUT / "1gpk_pocket.pdb").write_text(
        "REMARK  1GPK pocket: protein heavy atoms within 12 A of the HUP ligand.\n"
        + "\n".join(pocket)
        + "\nEND\n",
        encoding="utf-8",
    )

    body = []
    for index, line in enumerate(ligand, start=1):
        element = line[76:78].strip().upper()
        ad_type = {"C": "C", "N": "NA", "O": "OA"}.get(element, element)
        # Columns 1-66 are the deposited record, unmodified; only the serial is
        # renumbered from 1 so the fixture reads as a standalone pose.
        record = f"ATOM  {index:>5}" + line[11:66]
        body.append(f"{record:<76}{ad_type:<2}")
    (OUT / "1gpk_crystal_pose.pdbqt").write_text(
        "REMARK  1GPK co-crystal ligand HUP (huperzine A), deposited coordinates.\n"
        "MODEL        1\nROOT\n" + "\n".join(body) + "\nENDROOT\nTORSDOF 0\nENDMDL\n",
        encoding="utf-8",
    )
    (OUT / "1gpk_grid_box.txt").write_text(
        f"center {centre[0]:.3f} {centre[1]:.3f} {centre[2]:.3f}\nsize 22.0 22.0 22.0\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    build_geometry_fixtures()
    build_receptors()
    build_flexible_receptor()
    build_metal_ligand()
    if len(sys.argv) > 1:
        build_crystal_pose(Path(sys.argv[1]))
    print(f"fixtures written to {OUT}")
