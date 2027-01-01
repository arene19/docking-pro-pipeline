"""Validity of the four held-out complexes that carry Meeko glue, before and after the fix.

    python -I docs/validation/2027-01-01-validity-glue-fix/decode_glue_poses.py --workspace <..>/_heldout58

"before" is the shipped reader with the one new step switched off (``_without_glue_dummies``
replaced by the identity), which is the reader as it was; "after" is the shipped reader.
Read-only on the workspace.  Built-in geometry checker, no strain: PoseBusters is not in this
machine's shared host python, and is deliberately kept out of it (see README.md, which has a venv
recipe and the PoseBusters confirmation of the 2IWX result).
"""
from __future__ import annotations

import argparse
import io
import json
import logging
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "src"))

from rdkit import RDLogger, rdBase  # noqa: E402

rdBase.WrapLogs()
RDLogger.DisableLog("rdApp.warning")

from docking_pro.pipeline import pose_validity as pv  # noqa: E402
from docking_pro.validation.pose_levers import split_pdbqt_models  # noqa: E402

parser = argparse.ArgumentParser()
parser.add_argument("--workspace", required=True, type=Path)
root = parser.parse_args().workspace / "validation" / "redocking"
sys.stderr = io.StringIO()
logging.disable(logging.CRITICAL)

arm = json.loads(
    (REPO / "docs/validation/2026-12-30-heldout-58/heldout58-arm.json").read_text(encoding="utf-8")
)
smiles = {r["pdb_id"]: r["native_smiles"] for r in arm["runs"]}


def summarise(tag: str) -> None:
    for pid in ("2IWX", "2XYS", "3GNW", "3SU3"):
        pose = next((root / f"lever_heldout58_{pid}" / "docked_poses").glob("*_docked.pdbqt"))
        modes = len(split_pdbqt_models(pose))
        seen: dict[tuple, int] = {}
        for index in range(modes):
            result = pv.check_pose_from_pdbqt(
                pose, reference_smiles=smiles[pid], model_index=index, compute_strain=False
            )
            key = (result.checks.get("pose_parsed"), tuple(result.failures))
            seen[key] = seen.get(key, 0) + 1
        text = "; ".join(
            f"{n}x pose_parsed={parsed} failures={list(failures)}"
            for (parsed, failures), n in seen.items()
        )
        print(f"{tag:6} {pid}: {modes} modes -> {text}")


shipped = pv._without_glue_dummies
pv._without_glue_dummies = lambda path, into: path
summarise("before")
pv._without_glue_dummies = shipped
summarise("after")
