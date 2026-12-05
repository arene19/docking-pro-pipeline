#!/usr/bin/env python3
"""Sanity-check receptor prep (Meeko/ADFR/OpenBabel) against common demo PDB IDs.

Context: 1HSG (HIV protease) was found to fail Meeko's receptor typing due to
PDBFixer occasionally placing the C-terminal OXT atom implausibly close to CA
(~1.8 A instead of ~2.2-2.5 A), which RDKit misreads as a real bond. That was
fixed in ``_fix_implausible_terminal_oxt`` (src/docking_pro/pipeline/protein_prep.py).

This script re-runs the real receptor prep pipeline (download -> clean_protein
-> add_hydrogens_pdbfixer -> protein_to_pdbqt) against a handful of other
commonly-referenced benchmark/demo PDB IDs to check whether that bug class is
fully closed, or whether other structures trip a *different* root cause.

Requirements (deliberately NOT part of the pytest suite — this needs live
network access to RCSB plus the real PDBFixer/Meeko/OpenBabel toolchain, none
of which pytest mocks):

    /home/amar/miniconda3/envs/docking/bin/python scripts/sanity_check_receptor_prep_pdbs.py

Re-run this after bumping PDBFixer, OpenMM, RDKit, or Meeko versions to catch
regressions or newly-surfaced geometry edge cases before they reach customers.
"""

from __future__ import annotations

import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from docking_pro.pipeline.protein_prep import (  # noqa: E402
    add_hydrogens_pdbfixer,
    clean_protein,
    download_pdb,
    protein_to_pdbqt,
)

# Already used by the product (workspaces/*/config.yaml, docs quickstarts) and
# known-good as of the last check — kept here for regression comparison only.
KNOWN_GOOD = ["6WV3", "1HSG"]

# Other commonly-referenced benchmark/demo PDB IDs (kinase, GPCR, protease,
# classic AutoDock tutorial targets) that are plausible candidates for demos,
# sales calls, or customer onboarding but were not yet verified against this
# pipeline.
CANDIDATES = ["1M17", "3PTB", "4HHB", "2RH1", "6LU7"]

GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
RESET = "\033[0m"


def check_pdb(pdb_id: str, workdir: Path) -> None:
    print(f"\n=== {pdb_id} ===")
    try:
        raw = download_pdb(pdb_id, workdir / "raw")
        clean = clean_protein(raw, chain_ids=["A"], output_suffix="chainA", output_dir=workdir / "clean")
        protonated = workdir / "protonated" / f"{pdb_id}_chainA_protonated.pdb"
        _, heterogens = add_hydrogens_pdbfixer(clean, protonated)
        result = protein_to_pdbqt(protonated, output_dir=workdir / "pdbqt")
        color = GREEN if result.tool == "meeko" else YELLOW
        print(
            f"{color}tool={result.tool}{RESET} heterogens_stripped={heterogens} "
            f"pdbqt={result.pdbqt_path}"
        )
    except Exception as exc:  # noqa: BLE001 - diagnostic script, want full traceback
        print(f"{RED}EXCEPTION: {type(exc).__name__}: {exc}{RESET}")
        traceback.print_exc()


def main() -> int:
    workdir = Path(tempfile.gettempdir()) / "receptor_prep_sanity_check"
    workdir.mkdir(parents=True, exist_ok=True)
    for pdb_id in KNOWN_GOOD + CANDIDATES:
        check_pdb(pdb_id, workdir)
    print(f"\nWorking files left under {workdir} for inspection (not auto-cleaned).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
