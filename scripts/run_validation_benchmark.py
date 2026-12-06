#!/usr/bin/env python
"""CLI for the redocking benchmark. See docs/VALIDATION.md.

Runs in an isolated workspace so a benchmark never touches a user's projects:
``DOCKING_PRO_ROOT`` is pointed at ``workspaces/_validation_benchmark`` unless
``--workspace`` says otherwise.

Examples
--------
    # Vina and GNINA on the shipped 20-complex subset
    python scripts/run_validation_benchmark.py --engines vina,gnina

    # Smoke test: two complexes, Vina only, low exhaustiveness
    python scripts/run_validation_benchmark.py --limit 2 --exhaustiveness 8

    # Your own set file (e.g. the registered CASF-2016 core set)
    python scripts/run_validation_benchmark.py --set /path/to/casf2016_core.json
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument(
        "--set",
        dest="benchmark_set",
        default="casf2013_core_subset20",
        help="Shipped set name or path to a JSON set file (default: casf2013_core_subset20)",
    )
    parser.add_argument("--engines", default="vina", help="Comma-separated: vina,gnina")
    parser.add_argument("--limit", type=int, default=None, help="Only the first N complexes")
    parser.add_argument("--padding", type=float, default=6.0, help="Grid padding in Angstrom (default 6.0)")
    parser.add_argument("--exhaustiveness", type=int, default=None, help="Override Vina exhaustiveness")
    parser.add_argument("--num-conformers", type=int, default=None, help="Override ligand conformer count")
    parser.add_argument("--seed", type=int, default=None, help="Override the random seed")
    parser.add_argument(
        "--n-cpu",
        type=int,
        default=None,
        help="CPU threads for the docking engine. Use 1 for a bit-reproducible run: "
        "AutoDock Vina is only reproducible for a given seed when single-threaded.",
    )
    parser.add_argument(
        "--keep-ions",
        action="store_true",
        help="Prepare receptors with ions kept (metalloprotein-friendly). Off by default so the "
        "benchmark measures the app's shipped defaults.",
    )
    parser.add_argument(
        "--keep-cofactors",
        action="store_true",
        help="Prepare receptors with non-ion cofactors kept.",
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="Clear the benchmark workspace's derived artifacts first. Recommended, and "
        "what the shell wrapper does: results have been observed to depend on leftover "
        "workspace state, so a published number should come from a clean workspace.",
    )
    parser.add_argument("--workspace", default=None, help="Workspace root for benchmark artifacts")
    parser.add_argument("--out", default=None, help="Output directory (default: <workspace>/benchmark/<set>)")
    parser.add_argument("--list-sets", action="store_true", help="List shipped benchmark sets and exit")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)

    workspace = Path(args.workspace) if args.workspace else REPO_ROOT / "workspaces" / "_validation_benchmark"
    workspace.mkdir(parents=True, exist_ok=True)

    if args.fresh:
        # Only ever the benchmark workspace's own derived artifacts — never a
        # user project, and never the downloaded structures (those are inputs
        # and re-downloading them hammers RCSB for no benefit).
        import shutil as _shutil

        for derived in ("pdbqt_receptors", "pdbqt_ligands", "validation", "runs", "results"):
            target = workspace / derived
            if target.is_dir():
                _shutil.rmtree(target, ignore_errors=True)
        for derived in ("proteins/protonated", "proteins/clean"):
            target = workspace / derived
            if target.is_dir():
                _shutil.rmtree(target, ignore_errors=True)
        print(f"Cleared derived artifacts under {workspace}")
    # Set before importing anything that resolves project paths.
    os.environ["DOCKING_PRO_ROOT"] = str(workspace)
    os.environ.pop("DOCKING_PRO_STATION", None)

    from docking_pro.validation.benchmark_redocking import (
        list_benchmark_sets,
        load_benchmark_set,
        render_markdown_report,
        run_redocking_benchmark,
        write_benchmark_outputs,
    )

    if args.list_sets:
        for name in list_benchmark_sets():
            print(name)
        return 0

    benchmark_set = load_benchmark_set(args.benchmark_set)
    engines = [e.strip().lower() for e in str(args.engines).split(",") if e.strip()]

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
    if args.keep_cofactors:
        prep_overrides["prep_cofactors"] = "keep"

    print(f"Benchmark set : {benchmark_set.name} ({len(benchmark_set.complexes)} complexes)")
    print(f"Engines       : {', '.join(engines)}")
    print(f"Workspace     : {workspace}")
    print("", flush=True)

    payload = run_redocking_benchmark(
        benchmark_set,
        engines=engines,
        padding=args.padding,
        dock_overrides=dock_overrides,
        prep_overrides=prep_overrides,
        limit=args.limit,
        progress=lambda message: print(message, flush=True),
    )

    out_dir = Path(args.out) if args.out else workspace / "benchmark" / benchmark_set.name
    paths = write_benchmark_outputs(payload, out_dir)

    print("")
    print(render_markdown_report(payload))
    print(f"Wrote: {paths['json']}")
    print(f"       {paths['csv']}")
    print(f"       {paths['markdown']}")

    # Non-zero only when nothing could be evaluated at all — a low success
    # rate is a finding to publish, not a script failure.
    summary = payload.get("summary") or {}
    if not any((row or {}).get("n_evaluated") for row in summary.values()):
        print("ERROR: no complex produced an RMSD", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
