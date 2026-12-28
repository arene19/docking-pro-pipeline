"""Reproducible multi-complex redocking benchmark (docking power).

Measures the only docking metric that has an objective right answer: redock a
co-crystal ligand into its own receptor and see whether the top-ranked pose
recovers the crystal pose to within 2.0 A RMSD. This is the CASF/PDBbind
"docking power" protocol.

The harness deliberately drives :func:`validate_target_redocking`, the same
code path the app's own "validate this target" button uses, which in turn
calls the production receptor prep, grid-box derivation and docking engine.
Running a separate simplified pipeline here would measure something the users
never execute.

Honesty rules baked into the summary:

* the denominator for a success rate is the number of complexes where an RMSD
  was actually computed; complexes that errored or had no usable ligand are
  counted and listed separately, never quietly dropped;
* every complex that was attempted appears in the per-complex table with its
  outcome, including failures;
* the ligand residue the harness chose is recorded per complex, so a reader
  can check it docked what they think it docked;
* the SHA-256 of the structure each complex was docked against is recorded per
  complex, so a reader can tell a changed *input* from a changed *pipeline*;
* the receptor-prep toolchain that actually ran is recorded per complex, so a
  figure measured on a Meeko prep is not compared with one measured on an
  OpenBabel fallback without anyone noticing.
"""

from __future__ import annotations

import hashlib
import json
import statistics
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from Bio.PDB import PDBParser

from docking_pro.logging_config import get_logger
from docking_pro.pipeline.prep_policy import SOLVENT_RESNAMES

logger = get_logger(__name__)

#: Directory holding the shipped benchmark set definitions.
BENCHMARK_SETS_DIR = Path(__file__).resolve().parent / "benchmark_sets"

#: A ligand smaller than this is a buffer component or a fragment, not a
#: drug-like co-crystal ligand worth a redocking test.
MIN_LIGAND_HEAVY_ATOMS = 12

#: Pose is "recovered" below this RMSD — the CASF docking-power criterion.
SUCCESS_RMSD_ANGSTROM = 2.0


@dataclass
class BenchmarkComplex:
    """One protein-ligand complex in a benchmark set."""

    pdb_id: str
    native_ligand_resname: str | None = None
    chain_mode: str = "all"
    chains: list[str] = field(default_factory=list)
    notes: str = ""

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class BenchmarkSet:
    """A named, fully enumerated list of complexes plus its provenance."""

    name: str
    description: str = ""
    source: str = ""
    source_url: str = ""
    citation: str = ""
    complexes: list[BenchmarkComplex] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "source": self.source,
            "source_url": self.source_url,
            "citation": self.citation,
            "n_complexes": len(self.complexes),
            "complexes": [c.as_dict() for c in self.complexes],
        }


def source_pdb_sha256(path: str | Path) -> str | None:
    """SHA-256 of a structure file's bytes, or ``None`` when it cannot be read.

    Deliberately *not*
    :func:`docking_pro.workflow.cache_fingerprint.file_content_fingerprint`, which
    mixes ``size`` and ``st_mtime_ns`` into its digest. That is right for a cache
    key — a touched file should re-prepare — and wrong here: this value exists to
    answer "were the two runs docking the same structure?", and a file restored
    from a backup or re-copied into the workspace is the same structure. Content
    only, so the answer survives a workspace rebuild.
    """
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError as exc:  # noqa: BLE001 - an unreadable input is a data problem
        logger.warning("Could not fingerprint %s: %s", path, exc)
        return None


@dataclass
class RedockOutcome:
    """Result of redocking one complex with one engine."""

    pdb_id: str
    engine: str
    status: str
    rmsd_angstrom: float | None = None
    native_ligand_resname: str | None = None
    native_ligand_chain: str | None = None
    ligand_heavy_atoms: int | None = None
    ligand_chemistry_source: str = ""
    #: SHA-256 of the structure file this complex was docked against.
    #:
    #: ``download_pdb`` fetches ``files.rcsb.org/download/{ID}.pdb`` with no
    #: version pin, and ``run-validation-benchmark.sh`` passes ``--fresh``, so
    #: every published figure is measured against whatever RCSB served that day.
    #: Without this, a re-run that disagrees with a published number cannot be
    #: told apart from a re-run whose *input* was revised in the meantime, and
    #: the published record held nothing that would say which it was. ``None``
    #: when the structure could not be fetched or read.
    source_pdb_sha256: str | None = None
    #: Which receptor-prep toolchain prepared the receptor this complex docked
    #: against — ``"meeko"``, ``"adfr"``, ``"openbabel"``, ``"unknown"`` for a
    #: pre-sidecar cache hit, or ``""`` when prep never ran.
    #:
    #: Chosen from ``PATH`` at run time, so it is a property of the *image*, not
    #: of the benchmark set or the seed. `docs/VALIDATION.md` records five of the
    #: nineteen 2026-12-06 receptors falling back to OpenBabel because ADFR was
    #: not installed, and the run record held nothing that said so: the fallback
    #: had to be reconstructed from prose afterwards. This is the discrimination
    #: those figures turn on, so it belongs beside the RMSD.
    receptor_prep_tool: str = ""
    #: Which engine protonated the receptor: ``"pdbfixer"`` or ``"openbabel"``.
    #: The second silent fallback -- ``add_hydrogens_pdbfixer`` catches
    #: ``ImportError`` and protonates with OpenBabel, warning that missing
    #: residues and atoms will not be rebuilt, which is upstream of the receptor
    #: that Meeko then types. ``""`` means not recorded, never "OpenBabel".
    protonation_engine: str = ""
    detail: str = ""
    seconds: float | None = None

    @property
    def evaluated(self) -> bool:
        """True when an RMSD number exists — i.e. this complex counts."""
        return self.rmsd_angstrom is not None

    @property
    def success(self) -> bool:
        return self.evaluated and float(self.rmsd_angstrom) < SUCCESS_RMSD_ANGSTROM

    def as_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["evaluated"] = self.evaluated
        payload["success"] = self.success
        return payload


def list_benchmark_sets() -> list[str]:
    """Names of the benchmark sets shipped with the package."""
    if not BENCHMARK_SETS_DIR.is_dir():
        return []
    return sorted(path.stem for path in BENCHMARK_SETS_DIR.glob("*.json"))


def load_benchmark_set(name_or_path: str | Path) -> BenchmarkSet:
    """Load a shipped benchmark set by name, or any JSON set file by path."""
    candidate = Path(name_or_path)
    if not candidate.is_file():
        candidate = BENCHMARK_SETS_DIR / f"{name_or_path}.json"
    if not candidate.is_file():
        available = ", ".join(list_benchmark_sets()) or "none"
        raise FileNotFoundError(
            f"Benchmark set '{name_or_path}' not found. Available sets: {available}"
        )

    payload = json.loads(candidate.read_text(encoding="utf-8"))
    complexes: list[BenchmarkComplex] = []
    for entry in payload.get("complexes") or []:
        if isinstance(entry, str):
            complexes.append(BenchmarkComplex(pdb_id=entry.upper()))
            continue
        complexes.append(
            BenchmarkComplex(
                pdb_id=str(entry["pdb_id"]).upper(),
                native_ligand_resname=(
                    str(entry["native_ligand_resname"]).upper()
                    if entry.get("native_ligand_resname")
                    else None
                ),
                chain_mode=str(entry.get("chain_mode", "all")),
                chains=[str(c) for c in (entry.get("chains") or [])],
                notes=str(entry.get("notes", "")),
            )
        )
    if not complexes:
        raise ValueError(f"Benchmark set {candidate} lists no complexes")

    return BenchmarkSet(
        name=str(payload.get("name") or candidate.stem),
        description=str(payload.get("description", "")),
        source=str(payload.get("source", "")),
        source_url=str(payload.get("source_url", "")),
        citation=str(payload.get("citation", "")),
        complexes=complexes,
    )


def discover_native_ligand(pdb_path: str | Path) -> dict[str, Any] | None:
    """Pick the largest drug-like HETATM residue in a structure.

    Benchmark set files list PDB ids only; the ligand is discovered from the
    deposited structure and then *recorded* in the results, so the set file
    never encodes a remembered (and possibly wrong) ligand code. Solvent,
    buffer and ion residues are skipped, as are residues below
    :data:`MIN_LIGAND_HEAVY_ATOMS` heavy atoms.
    """
    parser = PDBParser(QUIET=True)
    try:
        structure = parser.get_structure("bench", str(pdb_path))
    except Exception as exc:  # noqa: BLE001 - malformed PDB is a data problem
        logger.warning("Could not parse %s: %s", pdb_path, exc)
        return None

    best: dict[str, Any] | None = None
    for model in structure:
        for chain in model:
            for residue in chain:
                hetflag = str(residue.get_id()[0]).strip()
                if not hetflag or hetflag == "W":
                    continue
                resname = residue.get_resname().strip().upper()
                if resname in SOLVENT_RESNAMES:
                    continue
                n_heavy = sum(
                    1
                    for atom in residue
                    if (atom.element or "").strip().upper() not in {"H", "D", ""}
                )
                if n_heavy < MIN_LIGAND_HEAVY_ATOMS:
                    continue
                if best is None or n_heavy > best["n_heavy"]:
                    best = {
                        "resname": resname,
                        "chain": str(chain.id),
                        "resnum": residue.get_id()[1],
                        "n_heavy": n_heavy,
                    }
        break  # first model only
    return best


def _receptor_info_for(
    entry: BenchmarkComplex,
    ligand: dict[str, Any] | None,
    *,
    padding: float,
    prep_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    info: dict[str, Any] = {
        "pdb_id": entry.pdb_id,
        "chain_mode": entry.chain_mode,
        "chains": list(entry.chains),
        "padding": float(padding),
        "active": True,
    }
    if ligand:
        info["native_ligand_resname"] = ligand["resname"]
        info["native_ligand_chain"] = ligand["chain"]
    info.update(prep_overrides or {})
    return info


def run_redocking_benchmark(
    benchmark_set: BenchmarkSet,
    *,
    engines: Iterable[str] = ("vina",),
    padding: float = 6.0,
    dock_overrides: dict[str, Any] | None = None,
    prep_overrides: dict[str, Any] | None = None,
    workflow: dict[str, Any] | None = None,
    limit: int | None = None,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Redock every complex in ``benchmark_set`` with each engine.

    Returns the full run payload (environment, settings, per-complex outcomes
    and the summary). Never raises for a single bad complex — the failure is
    recorded as that complex's outcome so the published numbers include it.
    """
    from docking_pro.pipeline.protein_prep import download_pdb
    from docking_pro.pipeline.run_defaults import DEFAULT_DOCKING_PARAMS, DEFAULT_WORKFLOW
    from docking_pro.paths import rel
    from docking_pro.validation.receptor_validation import validate_target_redocking
    from docking_pro.workflow.run_manager import snapshot_environment_versions

    engine_list = [str(e).strip().lower() for e in engines if str(e).strip()]
    if not engine_list:
        raise ValueError("At least one docking engine is required")

    entries = list(benchmark_set.complexes)
    if limit is not None:
        entries = entries[: int(limit)]

    merged_workflow = {**DEFAULT_WORKFLOW, **(workflow or {})}
    started = datetime.now(timezone.utc)
    outcomes: list[RedockOutcome] = []

    def _say(message: str) -> None:
        logger.info("%s", message)
        if progress is not None:
            progress(message)

    for index, entry in enumerate(entries, start=1):
        _say(f"[{index}/{len(entries)}] {entry.pdb_id}: fetching structure")
        try:
            raw_pdb = Path(download_pdb(entry.pdb_id, rel("proteins", "raw")))
        except Exception as exc:  # noqa: BLE001
            for engine in engine_list:
                outcomes.append(
                    RedockOutcome(
                        pdb_id=entry.pdb_id,
                        engine=engine,
                        status="error",
                        detail=f"Could not download {entry.pdb_id} from RCSB: {exc}",
                    )
                )
            continue
        # Taken once, here, rather than per engine: every engine in this run
        # docks the file that was just fetched, and taking it after the run
        # would fingerprint whatever prep left behind instead of the input.
        source_fp = source_pdb_sha256(raw_pdb)

        ligand = None
        if entry.native_ligand_resname:
            ligand = {"resname": entry.native_ligand_resname, "chain": None}
        else:
            ligand = discover_native_ligand(raw_pdb)
        if ligand is None:
            for engine in engine_list:
                outcomes.append(
                    RedockOutcome(
                        pdb_id=entry.pdb_id,
                        engine=engine,
                        status="no_native_ligand",
                        source_pdb_sha256=source_fp,
                        detail=(
                            "No drug-like co-crystal ligand found "
                            f"(>= {MIN_LIGAND_HEAVY_ATOMS} heavy atoms, excluding solvent/buffer)"
                        ),
                    )
                )
            continue

        receptor_info = _receptor_info_for(
            entry, ligand, padding=padding, prep_overrides=prep_overrides
        )

        for engine in engine_list:
            dock_cfg = {
                **DEFAULT_DOCKING_PARAMS,
                "scoring_engine": engine,
                **(dock_overrides or {}),
            }
            target_name = f"bench_{entry.pdb_id}_{engine}"
            _say(
                f"[{index}/{len(entries)}] {entry.pdb_id}: redocking {ligand['resname']} "
                f"with {engine}"
            )
            clock = time.monotonic()
            try:
                result = validate_target_redocking(
                    target_name,
                    receptor_info,
                    dock_cfg=dock_cfg,
                    download_if_missing=True,
                    workflow=merged_workflow,
                    library_ligands={},
                )
                outcome = RedockOutcome(
                    pdb_id=entry.pdb_id,
                    engine=engine,
                    status=result.status,
                    rmsd_angstrom=result.rmsd_angstrom,
                    source_pdb_sha256=source_fp,
                    native_ligand_resname=result.native_ligand_resname or ligand["resname"],
                    native_ligand_chain=result.native_ligand_chain or ligand.get("chain"),
                    ligand_heavy_atoms=ligand.get("n_heavy"),
                    ligand_chemistry_source=result.ligand_chemistry_source,
                    receptor_prep_tool=result.receptor_prep_tool,
                    protonation_engine=result.protonation_engine,
                    detail=result.detail,
                )
            except Exception as exc:  # noqa: BLE001 - one bad complex must not abort the set
                outcome = RedockOutcome(
                    pdb_id=entry.pdb_id,
                    engine=engine,
                    status="error",
                    source_pdb_sha256=source_fp,
                    native_ligand_resname=ligand["resname"],
                    native_ligand_chain=ligand.get("chain"),
                    ligand_heavy_atoms=ligand.get("n_heavy"),
                    detail=f"Unhandled error: {exc}",
                )
            outcome.seconds = round(time.monotonic() - clock, 1)
            _say(
                f"[{index}/{len(entries)}] {entry.pdb_id}/{engine}: {outcome.status}"
                + (
                    f" RMSD {outcome.rmsd_angstrom:.2f} A"
                    if outcome.rmsd_angstrom is not None
                    else ""
                )
                + f" ({outcome.seconds:.0f}s)"
            )
            outcomes.append(outcome)

    completed = datetime.now(timezone.utc)
    return {
        "schema_version": 1,
        "benchmark_set": benchmark_set.as_dict(),
        "started_at": started.isoformat(),
        "completed_at": completed.isoformat(),
        "wall_clock_seconds": round((completed - started).total_seconds(), 1),
        "settings": {
            "engines": engine_list,
            "padding_angstrom": float(padding),
            "success_rmsd_angstrom": SUCCESS_RMSD_ANGSTROM,
            "docking_params": {**DEFAULT_DOCKING_PARAMS, **(dock_overrides or {})},
            "receptor_prep_overrides": dict(prep_overrides or {}),
            "workflow": merged_workflow,
        },
        "environment": snapshot_environment_versions(),
        "outcomes": [o.as_dict() for o in outcomes],
        "summary": summarize_outcomes(outcomes),
    }


def summarize_outcomes(outcomes: Iterable[RedockOutcome]) -> dict[str, Any]:
    """Per-engine docking-power summary.

    ``success_rate_pct`` is over complexes that produced an RMSD. Complexes
    that errored or had no usable ligand are reported in ``n_errors`` /
    ``n_no_ligand`` and listed by id, so the excluded set is always visible
    next to the headline number.
    """
    by_engine: dict[str, list[RedockOutcome]] = {}
    for outcome in outcomes:
        by_engine.setdefault(outcome.engine, []).append(outcome)

    summary: dict[str, Any] = {}
    for engine, items in sorted(by_engine.items()):
        evaluated = [o for o in items if o.evaluated]
        rmsds = sorted(float(o.rmsd_angstrom) for o in evaluated)
        passed = [o for o in evaluated if o.success]
        errors = [o for o in items if o.status == "error"]
        no_ligand = [o for o in items if o.status == "no_native_ligand"]
        summary[engine] = {
            "n_attempted": len(items),
            "n_evaluated": len(evaluated),
            "n_pass": len(passed),
            "n_errors": len(errors),
            "n_no_ligand": len(no_ligand),
            "success_rate_pct": (
                round(100.0 * len(passed) / len(evaluated), 1) if evaluated else None
            ),
            "median_rmsd_angstrom": round(statistics.median(rmsds), 2) if rmsds else None
            ,
            "mean_rmsd_angstrom": round(statistics.fmean(rmsds), 2) if rmsds else None,
            "worst_rmsd_angstrom": round(rmsds[-1], 2) if rmsds else None,
            "best_rmsd_angstrom": round(rmsds[0], 2) if rmsds else None,
            "failed_complexes": sorted(
                o.pdb_id for o in evaluated if not o.success
            ),
            "errored_complexes": sorted(o.pdb_id for o in errors),
            "no_ligand_complexes": sorted(o.pdb_id for o in no_ligand),
            "total_seconds": round(sum(o.seconds or 0.0 for o in items), 1),
        }
    return summary


def outcomes_to_csv(payload: dict[str, Any]) -> str:
    """Flat per-complex CSV of a benchmark run."""
    header = (
        "pdb_id,engine,status,rmsd_angstrom,success,native_ligand_resname,"
        "native_ligand_chain,ligand_heavy_atoms,ligand_chemistry_source,seconds,"
        "source_pdb_sha256,receptor_prep_tool,protonation_engine,detail"
    )
    lines = [header]
    for row in payload.get("outcomes") or []:
        detail = str(row.get("detail") or "").replace('"', "'").replace("\n", " ")
        rmsd = row.get("rmsd_angstrom")
        lines.append(
            ",".join(
                [
                    str(row.get("pdb_id", "")),
                    str(row.get("engine", "")),
                    str(row.get("status", "")),
                    "" if rmsd is None else f"{float(rmsd):.3f}",
                    "1" if row.get("success") else "0",
                    str(row.get("native_ligand_resname") or ""),
                    str(row.get("native_ligand_chain") or ""),
                    str(row.get("ligand_heavy_atoms") or ""),
                    str(row.get("ligand_chemistry_source") or ""),
                    "" if row.get("seconds") is None else str(row.get("seconds")),
                    str(row.get("source_pdb_sha256") or ""),
                    str(row.get("receptor_prep_tool") or ""),
                    str(row.get("protonation_engine") or ""),
                    f'"{detail}"',
                ]
            )
        )
    return "\n".join(lines) + "\n"


def _count_tools(
    outcomes: Iterable[dict[str, Any]], field_name: str, order: list[str]
) -> dict[str, int]:
    """Tally one toolchain field over a run's outcomes, best fidelity first.

    Outcomes with no recorded value are left out rather than bucketed as
    ``"unknown"``: prep legitimately never ran for a complex that had no usable
    ligand, and counting those as an unknown toolchain would overstate how much
    of a run is unaccounted for.

    One function for both toolchains on purpose. Two tallies written separately
    drift, and the property that matters -- that tiers are never collapsed into
    each other -- has to hold for both of them.
    """
    tally: dict[str, int] = {}
    for row in outcomes:
        tool = str(row.get(field_name) or "").strip().lower()
        if not tool:
            continue
        tally[tool] = tally.get(tool, 0) + 1
    ranked = [t for t in order if t in tally]
    ranked += sorted(t for t in tally if t not in order)
    return {t: tally[t] for t in ranked}


def count_receptor_prep_tools(outcomes: Iterable[dict[str, Any]]) -> dict[str, int]:
    """Tally the receptor PDBQT toolchains a run used, best fidelity first."""
    return _count_tools(outcomes, "receptor_prep_tool", ["meeko", "adfr", "openbabel", "unknown"])


def count_protonation_engines(outcomes: Iterable[dict[str, Any]]) -> dict[str, int]:
    """Tally the protonation engines a run used, best fidelity first."""
    return _count_tools(outcomes, "protonation_engine", ["pdbfixer", "openbabel", "unknown"])


def render_markdown_report(payload: dict[str, Any]) -> str:
    """Human-readable summary table for a benchmark run."""
    bset = payload.get("benchmark_set") or {}
    settings = payload.get("settings") or {}
    summary = payload.get("summary") or {}
    engines = list(settings.get("engines") or sorted(summary))

    lines: list[str] = []
    lines.append(f"# Redocking benchmark — {bset.get('name', 'unnamed set')}")
    lines.append("")
    lines.append(f"- Completed: {payload.get('completed_at', '')}")
    lines.append(f"- Complexes in set: {bset.get('n_complexes', 0)}")
    lines.append(f"- Engines: {', '.join(engines)}")
    lines.append(
        f"- Success criterion: top-ranked pose RMSD < "
        f"{settings.get('success_rmsd_angstrom', SUCCESS_RMSD_ANGSTROM)} A vs. the crystal pose"
    )
    lines.append(f"- Wall clock: {payload.get('wall_clock_seconds', 0)} s")
    prep_counts = count_receptor_prep_tools(payload.get("outcomes") or [])
    if prep_counts:
        lines.append(
            "- Receptor prep: "
            + ", ".join(f"{tool} {count}" for tool, count in prep_counts.items())
        )
        if len(prep_counts) > 1:
            lines.append(
                "  - **This figure mixes receptor-preparation toolchains.** They are not "
                "equivalent: OpenBabel does not assign AutoDock atom types the way Meeko "
                "does, so a complex prepared by the fallback is not measuring the same "
                "pipeline as one prepared by Meeko."
            )
    proton_counts = count_protonation_engines(payload.get("outcomes") or [])
    if proton_counts:
        lines.append(
            "- Protonation: "
            + ", ".join(f"{tool} {count}" for tool, count in proton_counts.items())
        )
        if len(proton_counts) > 1:
            lines.append(
                "  - **This figure mixes protonation engines.** The OpenBabel fallback "
                "does not rebuild missing residues or atoms, so a complex protonated by "
                "it was docked into a structure with gaps the PDBFixer path would have "
                "modelled -- and it is the protonated receptor that Meeko then types."
            )
    lines.append("")

    lines.append("## Docking power")
    lines.append("")
    lines.append(
        "| Engine | Evaluated | Pass (<2 A) | Success rate | Median RMSD | Mean RMSD | "
        "Worst RMSD | Errors | No ligand |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for engine in engines:
        row = summary.get(engine) or {}
        rate = row.get("success_rate_pct")
        lines.append(
            "| {engine} | {ev}/{att} | {npass} | {rate} | {med} | {mean} | {worst} | {err} | {nolig} |".format(
                engine=engine,
                ev=row.get("n_evaluated", 0),
                att=row.get("n_attempted", 0),
                npass=row.get("n_pass", 0),
                rate=f"{rate:.1f}%" if isinstance(rate, (int, float)) else "n/a",
                med=row.get("median_rmsd_angstrom", "n/a"),
                mean=row.get("mean_rmsd_angstrom", "n/a"),
                worst=row.get("worst_rmsd_angstrom", "n/a"),
                err=row.get("n_errors", 0),
                nolig=row.get("n_no_ligand", 0),
            )
        )
    lines.append("")

    lines.append("## Per-complex results")
    lines.append("")
    lines.append("| PDB | Ligand | Engine | Prep | Status | RMSD (A) | Note |")
    lines.append("|---|---|---|---|---|---|---|")
    for row in payload.get("outcomes") or []:
        rmsd = row.get("rmsd_angstrom")
        note = str(row.get("detail") or "")
        if len(note) > 90:
            note = note[:87] + "..."
        lines.append(
            "| {pdb} | {lig} | {engine} | {prep} | {status} | {rmsd} | {note} |".format(
                pdb=row.get("pdb_id", ""),
                lig=row.get("native_ligand_resname") or "-",
                engine=row.get("engine", ""),
                prep=row.get("receptor_prep_tool") or "-",
                status=row.get("status", ""),
                rmsd=f"{float(rmsd):.2f}" if rmsd is not None else "-",
                note=note.replace("|", "/"),
            )
        )
    lines.append("")
    return "\n".join(lines)


def write_benchmark_outputs(payload: dict[str, Any], out_dir: str | Path) -> dict[str, str]:
    """Write ``results.json``, ``results.csv`` and ``summary.md`` into ``out_dir``."""
    directory = Path(out_dir)
    directory.mkdir(parents=True, exist_ok=True)
    paths = {
        "json": directory / "results.json",
        "csv": directory / "results.csv",
        "markdown": directory / "summary.md",
    }
    paths["json"].write_text(json.dumps(payload, indent=2), encoding="utf-8")
    paths["csv"].write_text(outcomes_to_csv(payload), encoding="utf-8")
    paths["markdown"].write_text(render_markdown_report(payload), encoding="utf-8")
    return {key: str(value) for key, value in paths.items()}
