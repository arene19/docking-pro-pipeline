#!/usr/bin/env python
"""Copy benchmark results into docs/validation/<date>/ and refresh latest.json.

``docs/validation/latest.json`` is the machine-readable citation surface: the
sales/benchmark pack, the release checklist and CI can all read the published
numbers from it without parsing Markdown, and because it is *derived* from the
same ``results.json`` files that are committed beside it, it cannot drift from
the prose on ``docs/VALIDATION.md``.

It also records what is still **unmeasured**, so a reader who finds no GNINA
accuracy number there knows that is a fact about the product and not a gap in
the file.

Usage
-----
    python scripts/publish_validation_results.py \\
        --date 2026-12-26 \\
        --redock  workspaces/_validation_benchmark/benchmark/casf2013_core_subset20 \\
        --redock-name default \\
        --screening workspaces/_validation_benchmark/screening/pdb_ccd_screen_v1 \\
        --screening-name screening

Pass ``--latest-only`` to rebuild ``latest.json`` from what is already
committed under ``docs/validation/``, without copying anything new.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
DOCS_VALIDATION = REPO_ROOT / "docs" / "validation"

#: Measurements this product does NOT have. Published alongside the ones it
#: does, so an absent number is visibly absent rather than merely missing.
UNMEASURED: list[dict[str, str]] = [
    {
        "what": "GNINA accuracy (docking power or screening power)",
        "why": (
            "The CPU image cannot start GNINA at all: the upstream binary is "
            "linked against CUDA/cuDNN libraries NVIDIA licenses only for "
            "systems with NVIDIA GPUs. GNINA is a GPU-edition feature and has "
            "never been benchmarked on it."
        ),
        "how_to_measure": (
            "On the GPU edition: ./scripts/run-validation-benchmark.sh "
            "--engines gnina, and ./scripts/run-validation-benchmark.sh "
            "--screening --engines gnina"
        ),
    },
    {
        "what": "Scoring power / ranking power (correlation with measured affinity)",
        "why": "Not run. Docking scores are for ranking within one target.",
        "how_to_measure": "Needs a registered CASF-2016 download; no set file ships for it.",
    },
    {
        "what": "Cross-docking (a ligand into a different structure of the same protein)",
        "why": "Not run. Materially harder than the self-docking that is measured.",
        "how_to_measure": "Needs a cross-docking set file; none ships.",
    },
    {
        "what": "Pocket-detection accuracy",
        "why": (
            "Not measured. Every run that places the box on an fpocket/p2rank "
            "prediction is flagged \"guessed\": true in its manifest."
        ),
        "how_to_measure": "Needs a set with annotated true pockets; none ships.",
    },
]

CITATION_RULES = [
    "Quote a number only with the n it was measured on and the set it came from.",
    "The screening set is NOT DUD-E or LIT-PCBA; never compare its figures with published DUD-E numbers.",
    "No CASF-2016 number exists for this app. Do not quote one.",
    "An entry whose value is null is unmeasured, not zero and not pending.",
]


def _load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _copy_bundle(source: Path, destination: Path, prefix: str) -> list[str]:
    """Copy results.json/.csv/summary.md as ``<prefix>_*`` into ``destination``."""
    destination.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for name, target in (
        ("results.json", f"{prefix}_results.json"),
        ("results.csv", f"{prefix}_results.csv"),
        ("summary.md", f"{prefix}_summary.md"),
    ):
        candidate = source / name
        if not candidate.is_file():
            raise SystemExit(f"Missing {candidate}")
        shutil.copy2(candidate, destination / target)
        written.append(target)
    return written


def _docking_power_block(path: Path, *, date: str, results_dir: str) -> dict[str, Any]:
    payload = _load(path)
    bset = payload.get("benchmark_set") or {}
    summary = payload.get("summary") or {}
    engines: dict[str, Any] = {}
    for engine, row in summary.items():
        engines[engine] = {
            "n_attempted": row.get("n_attempted"),
            "n_evaluated": row.get("n_evaluated"),
            "n_pass": row.get("n_pass"),
            "success_rate_pct": row.get("success_rate_pct"),
            "median_rmsd_angstrom": row.get("median_rmsd_angstrom"),
            "mean_rmsd_angstrom": row.get("mean_rmsd_angstrom"),
            "worst_rmsd_angstrom": row.get("worst_rmsd_angstrom"),
            "failed_complexes": row.get("failed_complexes"),
            "errored_complexes": row.get("errored_complexes"),
            "no_ligand_complexes": row.get("no_ligand_complexes"),
            "seconds_per_complex": (
                round(float(row["total_seconds"]) / int(row["n_attempted"]), 1)
                if row.get("total_seconds") and row.get("n_attempted")
                else None
            ),
        }
    return {
        "measured_on": date,
        "set": bset.get("name"),
        "n_complexes": bset.get("n_complexes"),
        "success_criterion": "top-ranked pose RMSD < 2.0 A vs. the crystal pose, symmetry-corrected",
        "protocol": payload.get("settings", {}).get("docking_params"),
        "environment": payload.get("environment"),
        "wall_clock_seconds": payload.get("wall_clock_seconds"),
        "engines": engines,
        "results_dir": results_dir,
    }


def _screening_power_block(path: Path, *, date: str, results_dir: str) -> dict[str, Any]:
    payload = _load(path)
    sset = payload.get("screening_set") or {}
    summary = payload.get("summary") or {}
    per_target = summary.get("per_target") or []
    settings = payload.get("settings") or {}

    targets = [
        {
            "target": row.get("target"),
            "label": row.get("target_label"),
            "pdb_id": row.get("pdb_id"),
            "engine": row.get("engine"),
            "n_compounds": row.get("n_compounds_in_set"),
            "n_actives": row.get("n_actives_in_set"),
            "n_scored": row.get("n_scored"),
            "n_actives_unscored": row.get("n_actives_unscored"),
            "n_decoys_unscored": row.get("n_decoys_unscored"),
            "roc_auc": row.get("roc_auc"),
            "ef_1pct": row.get("ef_1pct"),
            "ef_1pct_ceiling": row.get("ef_1pct_ceiling"),
            "ef_5pct": row.get("ef_5pct"),
            "bedroc_alpha20": row.get("bedroc_alpha20"),
            "bedroc_random_baseline": row.get("bedroc_random_baseline"),
            "wall_clock_seconds_per_compound": row.get("wall_clock_seconds_per_compound"),
        }
        for row in per_target
    ]
    return {
        "measured_on": date,
        "set": sset.get("name"),
        "set_licence": sset.get("licence"),
        "n_targets": sset.get("n_targets"),
        "n_compounds": sum(int(t.get("n_compounds") or 0) for t in targets),
        "is_cut_down_run": bool(settings.get("compounds_per_target_limit")),
        "compounds_per_target_limit": settings.get("compounds_per_target_limit"),
        "definitions": sset.get("definitions"),
        "protocol": settings.get("docking_params"),
        "environment": payload.get("environment"),
        "wall_clock_seconds": payload.get("wall_clock_seconds"),
        "overall": summary.get("overall"),
        "per_target": targets,
        "results_dir": results_dir,
        "comparability_warning": (
            "This set is not DUD-E and not LIT-PCBA. Its decoys come from the PDB "
            "Chemical Component Dictionary and are presumed inactive, not measured "
            "inactive. Do not compare these figures with published DUD-E numbers."
        ),
    }


def _reproducibility_block(first: Path, second: Path) -> dict[str, Any]:
    sys.path.insert(0, str(REPO_ROOT / "src"))
    from docking_pro.validation.release_gate import rmsd_by_key

    left = rmsd_by_key(_load(first))
    right = rmsd_by_key(_load(second))
    shared = left.keys() & right.keys()
    drifted = [k for k in shared if round(left[k], 3) != round(right[k], 3)]
    return {
        "independent_runs": 2,
        "rmsd_agreement_decimals": 3,
        "complexes_compared": len(shared),
        "complexes_that_drifted": len(drifted),
        "drifted": sorted(f"{k[0]}/{k[1]}" for k in drifted),
        "largest_difference_angstrom": (
            round(max(abs(left[k] - right[k]) for k in shared), 6) if shared else None
        ),
    }


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--date", default=None, help="Publication date folder (default: today, UTC)")
    parser.add_argument("--redock", default=None, help="Redocking output directory to publish")
    parser.add_argument("--redock-name", default="default", help="File prefix for the redocking bundle")
    parser.add_argument("--redock-repeat", default=None, help="Second redocking run, for reproducibility")
    parser.add_argument("--redock-repeat-name", default="default_repeat")
    parser.add_argument("--screening", default=None, help="Screening output directory to publish")
    parser.add_argument("--screening-name", default="screening")
    parser.add_argument(
        "--from-docking-power",
        default=None,
        help="Existing docs/validation/<date>/<prefix>_results.json to cite for docking power "
        "when this publish only adds screening results",
    )
    parser.add_argument(
        "--from-docking-power-repeat",
        default=None,
        help="Its reproducibility re-run, for the reproducibility block",
    )
    parser.add_argument("--latest-only", action="store_true", help="Only rebuild latest.json")
    parser.add_argument(
        "--latest-out",
        default=None,
        help="Write latest.json here instead of docs/validation/latest.json. For "
        "checking what the publisher would produce without touching the committed "
        "copy — a test that rewrites a published artifact leaves the tree dirty.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    date = args.date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    out_dir = DOCS_VALIDATION / date

    docking_json: Path | None = None
    docking_repeat_json: Path | None = None
    screening_json: Path | None = None
    docking_dir = screening_dir = ""

    if not args.latest_only:
        if args.redock:
            _copy_bundle(Path(args.redock), out_dir, args.redock_name)
            docking_json = out_dir / f"{args.redock_name}_results.json"
            docking_dir = f"docs/validation/{date}/"
            print(f"Published redocking bundle → {out_dir} ({args.redock_name}_*)")
        if args.redock_repeat:
            _copy_bundle(Path(args.redock_repeat), out_dir, args.redock_repeat_name)
            docking_repeat_json = out_dir / f"{args.redock_repeat_name}_results.json"
            print(f"Published reproducibility bundle ({args.redock_repeat_name}_*)")
        if args.screening:
            _copy_bundle(Path(args.screening), out_dir, args.screening_name)
            screening_json = out_dir / f"{args.screening_name}_results.json"
            screening_dir = f"docs/validation/{date}/"
            print(f"Published screening bundle ({args.screening_name}_*)")

    if docking_json is None and args.from_docking_power:
        docking_json = Path(args.from_docking_power)
        docking_dir = str(docking_json.parent.relative_to(REPO_ROOT)).replace("\\", "/") + "/"
    if docking_repeat_json is None and args.from_docking_power_repeat:
        docking_repeat_json = Path(args.from_docking_power_repeat)

    version_file = REPO_ROOT / "VERSION"
    latest: dict[str, Any] = {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "product": "Arene Docking",
        "product_version": version_file.read_text(encoding="utf-8").strip()
        if version_file.is_file()
        else None,
        "generated_by": "scripts/publish_validation_results.py",
        "source_of_truth": (
            "Derived from the results.json files committed under docs/validation/. "
            "docs/VALIDATION.md is the prose for the same numbers."
        ),
        "docking_power": None,
        "screening_power": None,
        "reproducibility": None,
        "unmeasured": UNMEASURED,
        "citation_rules": CITATION_RULES,
    }

    if docking_json and docking_json.is_file():
        measured_on = docking_json.parent.name
        latest["docking_power"] = _docking_power_block(
            docking_json, date=measured_on, results_dir=docking_dir
        )
    if docking_json and docking_repeat_json and docking_repeat_json.is_file():
        latest["reproducibility"] = _reproducibility_block(docking_json, docking_repeat_json)
    if screening_json and screening_json.is_file():
        latest["screening_power"] = _screening_power_block(
            screening_json, date=date, results_dir=screening_dir
        )

    latest_path = (
        Path(args.latest_out) if args.latest_out else DOCS_VALIDATION / "latest.json"
    )
    latest_path.parent.mkdir(parents=True, exist_ok=True)
    latest_path.write_text(json.dumps(latest, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {latest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
