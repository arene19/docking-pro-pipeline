#!/usr/bin/env python3
"""Does the SMILES-template branch change any RMSD on this subset?

`rmsd_metric` in each arm file is derived from `calculate_docking_rmsd`'s source
text, so it names the RMSD calls *present and reachable*, not the branch that
ran.  Two routes can take the perceived-bond-order pair instead of the template:

  1. `AssignBondOrdersFromTemplate` raises -> the `except` logs through
     `get_logger` (a real `logging.Logger`) and falls through to
     `CalcRMS(docked_mol, native_mol)`.
  2. `Chem.MolFromSmiles(ref_smiles)` returns None -> `if template is not None`
     has **no else**, so the body is skipped, nothing is raised, nothing is
     logged, and control falls through to the same line.

Route 2 is silent, so no log can exclude it.  And neither route can be excluded
by the RMSDs agreeing, because a fallback *returns* the no-template value: equal
RMSDs are what a fallback predicts.  So this script measures the three things
that do settle it, each with a control shown able to fail.

Run from the repo root, with the pose workspace present:

    python -I docs/validation/2026-12-30-selection-levers/template_check.py

Writes template_check.json beside this file.  Needs the docked poses the arm
files name; their stored paths are container paths (`/app/...`) and are remapped
to the tree root here.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

HERE = Path(__file__).resolve().parent
ARM = HERE / "baseline_arm.json"
OUT = HERE / "template_check.json"


def main() -> int:
    import sys

    sys.path.insert(0, "src")
    from rdkit import Chem
    from rdkit.Chem import AllChem

    from docking_pro.validation.pose_levers import per_mode_rmsds

    captured: list[str] = []

    class Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            captured.append(record.getMessage())

    root = logging.getLogger()
    root.addHandler(Capture())
    root.setLevel(logging.DEBUG)

    # --- control: the handler must be able to see the fallback warning, or its
    # --- silence during the real run would mean nothing at all.
    from docking_pro.pipeline.analysis import logger as analysis_logger

    analysis_logger.warning("synthetic probe: template-assigned path failed")
    handler_works = len(captured) >= 1
    captured.clear()

    arm = json.loads(ARM.read_text(encoding="utf-8"))
    rows: list[dict] = []
    template_none: list[str] = []

    for run in arm["runs"]:
        pdb_id = run["pdb_id"]
        smiles = run.get("native_smiles")

        # route 2: would MolFromSmiles hand back None and skip the body silently?
        if smiles:
            if Chem.MolFromSmiles(smiles) is None:
                template_none.append(pdb_id)
        else:
            template_none.append(pdb_id)

        docked = (run.get("docked_pdbqt") or "").replace("/app/", "")
        raw = (run.get("raw_pdb") or "").replace("/app/", "")
        if not docked or not raw or not Path(docked).exists() or not Path(raw).exists():
            rows.append({"pdb_id": pdb_id, "status": "pose or pdb file absent"})
            continue

        kw = {
            "resname": run["native_ligand_resname"],
            "native_chain": run.get("native_ligand_chain"),
            "native_resnum": run.get("native_ligand_resnum"),
        }
        with_template = per_mode_rmsds(docked, raw, ref_smiles=smiles, **kw)
        without = per_mode_rmsds(docked, raw, ref_smiles=None, **kw)
        stored = [pose.get("rmsd_angstrom") for pose in run["poses"]]
        rows.append(
            {
                "pdb_id": pdb_id,
                "status": "measured",
                "with_template": with_template,
                "without_template": without,
                "stored": stored,
                "reproduces_stored": with_template == stored,
                "poses_template_changes": sum(
                    1 for a, b in zip(with_template, without) if a != b
                ),
            }
        )

    measured = [r for r in rows if r["status"] == "measured"]
    n_poses = sum(len(r["with_template"]) for r in measured)

    # --- controls on the comparators themselves: an equality test that has never
    # --- reported an inequality is not yet an instrument.
    sample = next(r for r in measured if r["pdb_id"] == "10GS")
    mutated = list(sample["stored"])
    mutated[0] = round(mutated[0] + 0.001, 3)
    shifted = [None if v is None else round(v + 0.001, 3) for v in sample["with_template"]]
    other = next(r for r in measured if r["pdb_id"] == "1BCU")

    # --- is the assignment a no-op on the molecule?  (oversight's original ask)
    first = arm["runs"][0]
    sample_raw = first["raw_pdb"].replace("/app/", "")
    want = first["native_ligand_resname"]
    with open(sample_raw, encoding="utf-8") as fh:
        lines = [
            ln
            for ln in fh
            if ln.startswith(("ATOM", "HETATM")) and ln[17:20].strip() == want
        ]
    native = Chem.MolFromPDBBlock("".join(lines) + "END\n", sanitize=False)
    template = Chem.RemoveHs(Chem.MolFromSmiles(first["native_smiles"]))

    def census(mol):
        out: dict[str, int] = {}
        for bond in mol.GetBonds():
            key = str(bond.GetBondType())
            out[key] = out.get(key, 0) + 1
        return out

    before = census(native)
    after = census(AllChem.AssignBondOrdersFromTemplate(template, native))

    result = {
        "question": "does the SMILES-template branch change any RMSD on this subset",
        "arm": arm.get("arm"),
        "source_pdb_for_bond_census": first["pdb_id"],
        "rdkit_version": __import__("rdkit").__version__,
        "ran_on": "host",
        "n_complexes_measured": len(measured),
        "n_poses_measured": n_poses,
        "poses_whose_rmsd_the_template_changes": sum(
            r["poses_template_changes"] for r in measured
        ),
        "complexes_reproducing_the_stored_column": sum(
            1 for r in measured if r["reproduces_stored"]
        ),
        "complexes_where_MolFromSmiles_returns_None": template_none,
        "fallback_warnings_captured": len(captured),
        "bond_order_census_before_assignment": before,
        "bond_order_census_after_assignment": after,
        "assignment_alters_the_molecule": before != after,
        "controls": {
            "handler_can_see_a_fallback_warning": handler_works,
            "equality_test_reports_false_on_a_0.001_perturbation": sample["with_template"]
            != mutated,
            "change_counter_reports_a_shifted_pass": sum(
                1 for a, b in zip(sample["with_template"], shifted) if a != b
            ),
            "cross_complex_columns_compare_unequal": sample["with_template"]
            != other["stored"],
            "MolFromSmiles_returns_None_for_an_invalid_smiles": Chem.MolFromSmiles("C1CC")
            is None,
            "MolFromSmiles_returns_a_mol_for_a_valid_one": Chem.MolFromSmiles("CCO")
            is not None,
        },
        "per_complex": rows,
    }
    OUT.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "per_complex"}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
