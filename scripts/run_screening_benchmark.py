#!/usr/bin/env python
"""CLI for the screening-power benchmark (enrichment). See docs/VALIDATION.md.

Measures whether known binders rank above property-matched presumed
non-binders — the question a virtual screen is actually asked. Companion to
``run_validation_benchmark.py``, which measures docking power (pose accuracy).

Runs in an isolated workspace so a benchmark never touches a user's projects:
``DOCKING_PRO_ROOT`` is pointed at ``workspaces/_validation_benchmark`` unless
``--workspace`` says otherwise.

**Needs ``DOCKING_PRO_TIER=pro`` (or ``enterprise``).** The metrics are computed
with the product's own ``build_benchmark_report``, not a private copy of the
maths, and that is gated on ``Feature.BENCHMARK_PACK``. The check runs before
anything is docked, so a missing variable costs a second rather than a day.

Examples
--------
    # The shipped set, Vina
    python scripts/run_screening_benchmark.py --engines vina

    # CI smoke: one target, 40 compounds, low exhaustiveness
    python scripts/run_screening_benchmark.py --targets cdk2 --limit 40 --exhaustiveness 8

    # Another engine, or a consensus column a different build adds
    python scripts/run_screening_benchmark.py --engines vinardo
    python scripts/run_screening_benchmark.py --score-column consensus_score

Nothing in the harness is Vina-specific: ``--engines`` is passed through to the
pipeline's ``scoring_engine`` and the score column is resolved by name.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

DERIVED_SUBDIRS = (
    "pdbqt_receptors",
    "pdbqt_ligands",
    "validation",
    "runs",
    "results",
    "ligands",
    "figures",
    "proteins/protonated",
    "proteins/clean",
)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--set",
        dest="screening_set",
        default="pdb_ccd_screen_v1",
        help="Shipped set name or path to a JSON set file (default: pdb_ccd_screen_v1)",
    )
    parser.add_argument(
        "--engines",
        default="vina",
        help="Comma-separated scoring engines. Any label the pipeline accepts.",
    )
    parser.add_argument("--targets", default="", help="Comma-separated target keys (default: all)")
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Cap compounds screened PER TARGET (actives first). For CI only — a "
        "limited run is marked as such in every output and must not be published.",
    )
    parser.add_argument("--padding", type=float, default=6.0, help="Grid padding in Angstrom")
    parser.add_argument("--exhaustiveness", type=int, default=None, help="Override Vina exhaustiveness")
    parser.add_argument("--num-conformers", type=int, default=None, help="Override conformer count")
    parser.add_argument("--seed", type=int, default=None, help="Override the random seed")
    parser.add_argument(
        "--n-cpu",
        type=int,
        default=None,
        help="CPU threads for the docking engine. 1 is bit-reproducible but far slower.",
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=None,
        help="Compounds per run_pipeline call. Defaults to the app's own "
        "BATCH_CHUNK_SIZE: a single run of ~500 ligands fails with "
        "[Errno 7] Argument list too long, so the benchmark chunks like the Batch queue.",
    )
    parser.add_argument(
        "--score-column",
        default=None,
        help="Result-frame column to rank by. Default: the first known alias present.",
    )
    parser.add_argument(
        "--score-direction",
        default="lower_is_better",
        choices=("lower_is_better", "higher_is_better"),
        help="Whether a better compound has a lower score (docking energies) or a higher one.",
    )
    parser.add_argument(
        "--keep-ions",
        action="store_true",
        help="Force ions kept for every target, overriding each target's own policy. "
        "The set already keeps ions where the science requires it (metalloenzymes).",
    )
    parser.add_argument(
        "--remove-ions",
        action="store_true",
        help="Force ions removed for every target, overriding the set. Use to measure "
        "what the app's default prep costs on a metalloenzyme.",
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="Clear the benchmark workspace's derived artifacts first. What the shell "
        "wrapper does: a published number must come from a clean workspace.",
    )
    parser.add_argument("--workspace", default=None, help="Workspace root for benchmark artifacts")
    parser.add_argument("--out", default=None, help="Output directory (default: <workspace>/screening/<set>)")
    parser.add_argument("--list-sets", action="store_true", help="List shipped screening sets and exit")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)

    if args.keep_ions and args.remove_ions:
        print("ERROR: --keep-ions and --remove-ions are mutually exclusive", file=sys.stderr)
        return 2

    workspace = (
        Path(args.workspace)
        if args.workspace
        else REPO_ROOT / "workspaces" / "_validation_benchmark"
    )
    workspace.mkdir(parents=True, exist_ok=True)

    if args.fresh:
        # Only the benchmark workspace's own derived artifacts — never a user
        # project, and never the downloaded structures (inputs, and
        # re-downloading them hammers RCSB for no benefit).
        for derived in DERIVED_SUBDIRS:
            target = workspace / derived
            if target.is_dir():
                shutil.rmtree(target, ignore_errors=True)
        print(f"Cleared derived artifacts under {workspace}")

    # build_config_from_inputs reads <root>/config/default.yaml as its template;
    # an isolated workspace has none until we seed it from the repo.
    workspace_config = workspace / "config" / "default.yaml"
    if not workspace_config.is_file():
        workspace_config.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / "config" / "default.yaml", workspace_config)

    # Set before importing anything that resolves project paths.
    os.environ["DOCKING_PRO_ROOT"] = str(workspace)
    os.environ.pop("DOCKING_PRO_STATION", None)
    os.environ.setdefault("MPLBACKEND", "Agg")

    from docking_pro.validation.screening_power import (
        list_screening_sets,
        load_screening_set,
        render_markdown_report,
        run_screening_benchmark,
        write_screening_outputs,
    )

    if args.list_sets:
        for name in list_screening_sets():
            print(name)
        return 0

    screening_set = load_screening_set(args.screening_set)
    engines = [e.strip().lower() for e in str(args.engines).split(",") if e.strip()]
    target_keys = [t.strip() for t in str(args.targets).split(",") if t.strip()] or None

    dock_overrides: dict[str, object] = {}
    if args.exhaustiveness is not None:
        dock_overrides["exhaustiveness"] = int(args.exhaustiveness)
    if args.num_conformers is not None:
        dock_overrides["num_conformers"] = int(args.num_conformers)
    if args.seed is not None:
        dock_overrides["random_seed"] = int(args.seed)
    if args.n_cpu is not None:
        dock_overrides["n_cpu"] = int(args.n_cpu)

    prep_overrides: dict[str, object] = {}
    if args.keep_ions:
        prep_overrides["prep_ions"] = "keep"
    if args.remove_ions:
        prep_overrides["prep_ions"] = "remove"

    n_compounds = sum(len(t.compounds) for t in screening_set.targets)
    print(f"Screening set : {screening_set.name}")
    print(f"Targets       : {len(screening_set.targets)} ({', '.join(t.key for t in screening_set.targets)})")
    print(f"Compounds     : {n_compounds}")
    print(f"Engines       : {', '.join(engines)}")
    print(f"Workspace     : {workspace}")
    if args.limit:
        print(f"LIMIT         : {args.limit} compounds per target — NOT a publishable run")
    print("", flush=True)

    payload = run_screening_benchmark(
        screening_set,
        engines=engines,
        padding=args.padding,
        dock_overrides=dock_overrides,
        prep_overrides=prep_overrides or None,
        score_column=args.score_column,
        score_direction=args.score_direction,
        target_keys=target_keys,
        limit=args.limit,
        chunk_size=args.chunk_size,
        progress=lambda message: print(message, flush=True),
    )

    out_dir = Path(args.out) if args.out else workspace / "screening" / screening_set.name
    paths = write_screening_outputs(payload, out_dir)

    print("")
    print(render_markdown_report(payload))
    print(f"Wrote: {paths['json']}")
    print(f"       {paths['csv']}")
    print(f"       {paths['markdown']}")

    # Non-zero only when no target produced a metric at all. A bad enrichment
    # number is a finding to publish, not a script failure — the release gate
    # (scripts/check_release_gates.py) is what turns a number into a verdict.
    per_target = (payload.get("summary") or {}).get("per_target") or []
    if not any(row.get("metrics_computable") for row in per_target):
        print("ERROR: no target produced a computable enrichment metric", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
