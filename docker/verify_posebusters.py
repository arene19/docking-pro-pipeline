"""Build-time proof that PoseBusters actually works in the image.

Run from the Dockerfile with no ``|| true`` and no ``-`` prefix: if this exits
non-zero the build fails, which is the point.  ``docs/VALIDATION.md`` records
what the alternative costs — the GNINA binary shipped broken for a release
because its install step was allowed to fail quietly, and the app advertised a
scoring engine that could not start.  A pose-validity checker that silently
degrades to "nothing was checked" would be the same failure with a worse
consequence, because an unchecked pose and a valid pose must never look alike.

An import is not enough on its own: the wheel can import and still be unable to
run a check (a missing data file, an incompatible RDKit).  So this builds a
real molecule, embeds a real conformer, runs the real check set, and asserts
every check the app relies on came back true for a clean conformer.
"""

from __future__ import annotations

import sys


def main() -> int:
    from posebusters import PoseBusters
    from rdkit import Chem
    from rdkit.Chem import AllChem

    mol = Chem.AddHs(Chem.MolFromSmiles("c1ccc(cc1)C(=O)N[C@@H](C)CO"))
    params = AllChem.ETKDGv3()
    params.randomSeed = 20261226
    if AllChem.EmbedMolecule(mol, params) != 0:
        print("FAIL: RDKit could not embed the probe molecule", file=sys.stderr)
        return 1
    AllChem.MMFFOptimizeMolecule(mol, mmffVariant="MMFF94s", maxIters=2000)

    table = PoseBusters(config="mol").bust([Chem.RemoveHs(mol)])
    if table is None or len(table) != 1:
        print("FAIL: PoseBusters returned no result for the probe pose", file=sys.stderr)
        return 1

    # The columns docking_pro.pipeline.pose_validity consumes. A missing column
    # means the installed PoseBusters does not supply a check the app reports,
    # which must fail the build rather than silently become "not checked".
    from docking_pro.pipeline.pose_validity import (
        _POSEBUSTERS_COLUMN_MAP,
        _POSEBUSTERS_LOAD_COLUMNS,
    )

    required = (*_POSEBUSTERS_COLUMN_MAP, *_POSEBUSTERS_LOAD_COLUMNS)
    missing = [column for column in required if column not in table.columns]
    if missing:
        print(f"FAIL: PoseBusters is missing expected checks: {missing}", file=sys.stderr)
        return 1

    row = table.iloc[0]
    failed = [column for column in required if not bool(row[column])]
    if failed:
        print(
            "FAIL: PoseBusters rejected a clean MMFF94s-relaxed conformer on "
            f"{failed} — the install works but disagrees with the app's expectations",
            file=sys.stderr,
        )
        return 1

    # And the app's own entry point, end to end, on the same molecule.
    from docking_pro.pipeline.pose_validity import check_pose

    result = check_pose(Chem.RemoveHs(mol), reference_smiles="c1ccc(cc1)C(=O)N[C@@H](C)CO")
    if result.checker != "posebusters":
        print(
            f"FAIL: check_pose fell back to '{result.checker}' instead of using PoseBusters",
            file=sys.stderr,
        )
        return 1
    if result.valid is not True:
        print(
            f"FAIL: check_pose rejected a clean conformer: {result.failures} / {result.notes}",
            file=sys.stderr,
        )
        return 1
    if result.strain_kcal_mol is None:
        print("FAIL: torsional strain could not be computed", file=sys.stderr)
        return 1

    print(
        f"PoseBusters OK: {len(required)} checks verified, "
        f"strain {result.strain_kcal_mol:.2f} kcal/mol on the probe conformer"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
