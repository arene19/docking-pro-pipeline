"""Reproducible screening-power benchmark (enrichment of actives over decoys).

Docking power asks "can the app put a known ligand in the right place?" and
:mod:`docking_pro.validation.benchmark_redocking` measures it. Screening power
asks the question a customer actually buys the product to answer: **when a
library holds a few binders among many non-binders, do the binders come out on
top?** This module measures that.

How it works
------------
For each target in a screening set the harness builds a normal project config
and calls :func:`docking_pro.pipeline.orchestrator.run_pipeline` — the same
entry point the UI's Run button and the REST API use. Nothing here reimplements
docking, scoring or preparation, so the measured number describes the shipped
pipeline rather than a benchmark-only shortcut.

Metrics come from :mod:`docking_pro.chemistry.vs_metrics` and are assembled by
:func:`docking_pro.benchmark.pipeline.build_benchmark_report`, the same code
that produces a customer's Benchmark pack. ``docs/BENCHMARK_PACK.md`` forbids
forking that math and this module does not.

Honesty rules baked in
----------------------
* **Per target, always.** A pooled AUC can hide a target at 0.5 behind two at
  0.9, so every summary reports each target separately and the pooled figure
  is labelled as score-scale-confounded.
* **Compounds that never got a score are counted, not dropped**, and counted
  separately for actives and decoys — if actives fail to prepare more often
  than decoys, silently excluding them would flatter the number.
* **The BEDROC random baseline travels with the BEDROC.** Its floor moves with
  the active fraction, so the number means nothing alone.
* **Engine-agnostic.** The score column is resolved by name through the shared
  alias list or named explicitly, and any engine label is accepted. Nothing in
  here assumes Vina.
"""

from __future__ import annotations

import json
import math
import statistics
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

from docking_pro.logging_config import get_logger

logger = get_logger(__name__)

#: Screening sets live beside the redocking sets.
BENCHMARK_SETS_DIR = Path(__file__).resolve().parent / "benchmark_sets"

#: Column names a docking result frame may use for the compound id and for the
#: score, in priority order. Mirrors ``docking_pro.shared.vs_metrics`` so a
#: future engine that adds a column there is understood here too.
ID_COLUMN_ALIASES: tuple[str, ...] = ("ligand_name", "ligand_id", "Ligand_ID", "Name")
SCORE_COLUMN_ALIASES: tuple[str, ...] = (
    "best_affinity",
    "score",
    "Docking_Score_kcal_mol",
    "consensus_score",
    "best_cnn_affinity",
)

#: Enrichment cut-offs reported for every target.
EF_FRACTIONS: tuple[float, ...] = (0.01, 0.05)

#: Compounds sent to the pipeline in one ``run_pipeline`` call.
#:
#: Chunking began as a workaround. Until the argv fix landed, the Vina batch
#: path handed its whole job list to a worker subprocess as a single argv
#: string, Linux capped one argument at 128 KiB (``MAX_ARG_STRLEN``), and a
#: single run of roughly 500 ligands died with ``[Errno 7] Argument list too
#: long`` before docking started. That is fixed; the payload now goes in a
#: file. ``docs/VALIDATION.md`` keeps the account, because the published
#: numbers were measured before the fix.
#:
#: The benchmark still chunks, now for two reasons of its own. A chunk
#: boundary is the only point at which a run of several hours reports
#: progress, and a failure costs one chunk rather than a whole target. The
#: size is taken from ``docking_pro.batch.queue_runner.BATCH_CHUNK_SIZE`` so
#: that the benchmark divides work the way the product's own Batch queue
#: does, rather than inventing a figure.
def _default_chunk_size() -> int:
    try:
        from docking_pro.batch.queue_runner import BATCH_CHUNK_SIZE

        return max(1, int(BATCH_CHUNK_SIZE))
    except Exception:  # noqa: BLE001 - the constant is the product's, not ours
        return 50


@dataclass
class ScreeningCompound:
    """One library member with its ground-truth label."""

    compound_id: str
    label: int
    smiles: str
    ccd_id: str = ""
    name: str = ""
    properties: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ScreeningTarget:
    """One protein plus the actives/decoys library screened against it."""

    key: str
    label: str = ""
    uniprot: str = ""
    pdb_id: str = ""
    native_ligand_resname: str = ""
    resolution_angstrom: float | None = None
    chain_mode: str = "all"
    chains: list[str] = field(default_factory=list)
    prep_overrides: dict[str, Any] = field(default_factory=dict)
    notes: str = ""
    decoy_exclusion: dict[str, Any] = field(default_factory=dict)
    selection_stats: dict[str, Any] = field(default_factory=dict)
    compounds: list[ScreeningCompound] = field(default_factory=list)

    @property
    def n_actives(self) -> int:
        return sum(1 for c in self.compounds if c.label == 1)

    @property
    def n_decoys(self) -> int:
        return sum(1 for c in self.compounds if c.label == 0)

    def as_dict(self, *, with_compounds: bool = False) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "key": self.key,
            "label": self.label,
            "uniprot": self.uniprot,
            "pdb_id": self.pdb_id,
            "native_ligand_resname": self.native_ligand_resname,
            "resolution_angstrom": self.resolution_angstrom,
            "chain_mode": self.chain_mode,
            "chains": list(self.chains),
            "prep_overrides": dict(self.prep_overrides),
            "notes": self.notes,
            "decoy_exclusion": dict(self.decoy_exclusion),
            "selection_stats": dict(self.selection_stats),
            "n_actives": self.n_actives,
            "n_decoys": self.n_decoys,
        }
        if with_compounds:
            payload["compounds"] = [c.as_dict() for c in self.compounds]
        return payload


@dataclass
class ScreeningSet:
    """A named actives/decoys benchmark with its provenance and licence."""

    name: str
    description: str = ""
    source: str = ""
    source_url: str = ""
    licence: str = ""
    citation: str = ""
    built_at: str = ""
    definitions: dict[str, Any] = field(default_factory=dict)
    parameters: dict[str, Any] = field(default_factory=dict)
    targets: list[ScreeningTarget] = field(default_factory=list)

    def as_dict(self, *, with_compounds: bool = False) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "source": self.source,
            "source_url": self.source_url,
            "licence": self.licence,
            "citation": self.citation,
            "built_at": self.built_at,
            "definitions": dict(self.definitions),
            "parameters": dict(self.parameters),
            "n_targets": len(self.targets),
            "targets": [t.as_dict(with_compounds=with_compounds) for t in self.targets],
        }


@dataclass
class CompoundOutcome:
    """What happened to one compound on one target with one engine."""

    target: str
    engine: str
    compound_id: str
    label: int
    status: str
    score: float | None = None
    ccd_id: str = ""
    seconds: float | None = None
    seconds_implausible: bool = False
    detail: str = ""

    @property
    def scored(self) -> bool:
        return self.score is not None and not math.isnan(float(self.score))

    def as_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["scored"] = self.scored
        return payload


# ---------------------------------------------------------------- set loading


def list_screening_sets() -> list[str]:
    """Names of shipped set files that look like screening sets."""
    if not BENCHMARK_SETS_DIR.is_dir():
        return []
    names: list[str] = []
    for path in sorted(BENCHMARK_SETS_DIR.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(payload, dict) and payload.get("targets"):
            names.append(path.stem)
    return names


def load_screening_set(name_or_path: str | Path) -> ScreeningSet:
    """Load a shipped screening set by name, or any JSON set file by path."""
    candidate = Path(name_or_path)
    if not candidate.is_file():
        candidate = BENCHMARK_SETS_DIR / f"{name_or_path}.json"
    if not candidate.is_file():
        available = ", ".join(list_screening_sets()) or "none"
        raise FileNotFoundError(
            f"Screening set '{name_or_path}' not found. Available sets: {available}"
        )

    payload = json.loads(candidate.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"Screening set {candidate} is not a JSON object")

    targets: list[ScreeningTarget] = []
    for entry in payload.get("targets") or []:
        compounds: list[ScreeningCompound] = []
        seen: set[str] = set()
        for row in entry.get("compounds") or []:
            compound_id = str(row.get("compound_id") or "").strip()
            smiles = str(row.get("smiles") or "").strip()
            if not compound_id or not smiles:
                continue
            if compound_id in seen:
                raise ValueError(
                    f"Duplicate compound_id {compound_id!r} in target "
                    f"{entry.get('key')!r} — labels would be ambiguous"
                )
            seen.add(compound_id)
            compounds.append(
                ScreeningCompound(
                    compound_id=compound_id,
                    label=1 if int(row.get("label") or 0) != 0 else 0,
                    smiles=smiles,
                    ccd_id=str(row.get("ccd_id") or ""),
                    name=str(row.get("name") or ""),
                    properties={
                        key: row[key]
                        for key in (
                            "mw",
                            "logp",
                            "rotatable_bonds",
                            "hbd",
                            "hba",
                            "formal_charge",
                            "heavy_atoms",
                            "matched_active",
                            "max_tanimoto_to_actives",
                        )
                        if key in row
                    },
                )
            )
        if not compounds:
            raise ValueError(f"Target {entry.get('key')!r} lists no compounds")
        targets.append(
            ScreeningTarget(
                key=str(entry.get("key") or entry.get("pdb_id") or "target"),
                label=str(entry.get("label") or ""),
                uniprot=str(entry.get("uniprot") or ""),
                pdb_id=str(entry.get("pdb_id") or "").upper(),
                native_ligand_resname=str(entry.get("native_ligand_resname") or "").upper(),
                resolution_angstrom=entry.get("resolution_angstrom"),
                chain_mode=str(entry.get("chain_mode") or "all"),
                chains=[str(c) for c in (entry.get("chains") or [])],
                prep_overrides=dict(entry.get("prep_overrides") or {}),
                notes=str(entry.get("notes") or ""),
                decoy_exclusion=dict(entry.get("decoy_exclusion") or {}),
                selection_stats=dict(entry.get("selection_stats") or {}),
                compounds=compounds,
            )
        )
    if not targets:
        raise ValueError(f"Screening set {candidate} lists no targets")

    return ScreeningSet(
        name=str(payload.get("name") or candidate.stem),
        description=str(payload.get("description", "")),
        source=str(payload.get("source", "")),
        source_url=str(payload.get("source_url", "")),
        licence=str(payload.get("licence", "")),
        citation=str(payload.get("citation", "")),
        built_at=str(payload.get("built_at", "")),
        definitions=dict(payload.get("definitions") or {}),
        parameters=dict(payload.get("parameters") or {}),
        targets=targets,
    )


# ---------------------------------------------------------------- scoring


def resolve_score_column(columns: Sequence[str], preferred: str | None = None) -> str:
    """Pick the score column by name — never by engine.

    ``preferred`` wins when present. Otherwise the first of
    :data:`SCORE_COLUMN_ALIASES` that the frame carries is used, so a result
    frame from any engine (or from a consensus rank added later) is read
    without this module knowing which engine produced it.
    """
    available = list(columns)
    if preferred:
        if preferred not in available:
            raise ValueError(
                f"Score column {preferred!r} is not in the result frame. "
                f"Available: {', '.join(available) or 'none'}"
            )
        return preferred
    for alias in SCORE_COLUMN_ALIASES:
        if alias in available:
            return alias
    raise ValueError(
        "No known score column in the result frame. Pass an explicit score "
        f"column. Available: {', '.join(available) or 'none'}"
    )


def resolve_id_column(columns: Sequence[str]) -> str:
    """Pick the compound-id column by name."""
    for alias in ID_COLUMN_ALIASES:
        if alias in columns:
            return alias
    raise ValueError(
        "No known compound-id column in the result frame. "
        f"Available: {', '.join(columns) or 'none'}"
    )


def _oriented_scores(scores: "Any", direction: str) -> "Any":
    """Return scores in lower-is-better orientation."""
    import numpy as np

    array = np.asarray(scores, dtype=float)
    if direction == "higher_is_better":
        return -array
    if direction != "lower_is_better":
        raise ValueError(
            f"score_direction must be 'lower_is_better' or 'higher_is_better', got {direction!r}"
        )
    return array


def _throughput_spread(chunk_timings: list[dict[str, Any]] | None) -> dict[str, Any] | None:
    """Summarise how much per-chunk throughput varied, and how parallel it ran.

    A single seconds-per-compound figure for a run whose chunks ranged from 8
    to 64 seconds a compound tells the reader nothing true.

    The spread is mostly chemistry. Vina's cost rises with the size and
    flexibility of the ligand, so a chunk of large flexible molecules is
    genuinely slower than a chunk of fragments; on the first full run of this
    set, per-chunk throughput correlated with the chunk's mean heavy-atom
    count at r = +0.92, which leaves little for anything else to explain.
    ``effective_workers`` -- engine seconds over elapsed -- is reported beside
    it so the other candidate can be checked rather than argued about: if it
    holds steady across chunks, the run's own parallelism did not vary and is
    not the cause.
    """
    rates = [
        entry["seconds_per_compound"]
        for entry in (chunk_timings or [])
        if entry.get("seconds_per_compound")
    ]
    workers = [
        entry["effective_workers"]
        for entry in (chunk_timings or [])
        if entry.get("effective_workers")
    ]
    if len(rates) < 2:
        return None
    rates_sorted = sorted(rates)
    middle = len(rates_sorted) // 2
    median = (
        rates_sorted[middle]
        if len(rates_sorted) % 2
        else (rates_sorted[middle - 1] + rates_sorted[middle]) / 2
    )
    return {
        "n_chunks": len(rates),
        "min_seconds_per_compound": round(min(rates), 2),
        "median_seconds_per_compound": round(median, 2),
        "max_seconds_per_compound": round(max(rates), 2),
        "spread_factor": round(max(rates) / min(rates), 2) if min(rates) else None,
        "min_effective_workers": round(min(workers), 2) if workers else None,
        "max_effective_workers": round(max(workers), 2) if workers else None,
        "note": (
            "Per-chunk throughput, not a benchmark of speed. Chunks differ in "
            "the size and flexibility of the molecules they hold, and Vina "
            "costs more on both, so most of this spread is the chemistry "
            "rather than the machine. Check effective_workers before blaming "
            "contention: if it is steady across chunks the run's parallelism "
            "did not vary. Read these together, never as a single mean."
        ),
    }


def _implausible_runtimes(
    chunk_seconds: dict[str, float], chunk_elapsed: float
) -> dict[str, float]:
    """Per-compound runtimes that exceed the window they were measured in.

    A compound cannot take longer than the chunk that contains it, however
    many cores the chunk used: the chunk's elapsed time is the whole window.
    A runtime above it is not a slow dock, it is a clock artefact, and this
    benchmark met a clear one. The pipeline times a compound on a clock that
    keeps running while the Docker VM is suspended; the harness times a chunk
    with ``time.monotonic()``, which does not. When the host slept for eleven
    and a half hours mid-run, the single ligand in flight absorbed the whole
    sleep as its own docking time -- 41 583 s inside a chunk that the monotonic
    clock says took 1 198 s.

    Such a value is excluded from the timing aggregates and reported, never
    quietly corrected: the raw figure stays on the outcome so the artefact can
    still be seen.
    """
    if chunk_elapsed <= 0:
        return {}
    ceiling = chunk_elapsed + 1.0  # a second of slack for rounding
    return {
        name: value for name, value in chunk_seconds.items() if float(value) > ceiling
    }


def require_benchmark_pack() -> None:
    """Fail before docking if the metrics cannot be computed afterwards.

    ``summarize_target`` deliberately reuses ``build_benchmark_report``, the
    product's own enrichment code, rather than forking the maths -- and that
    function is gated on ``Feature.BENCHMARK_PACK``. Without the feature the
    gate raises, but it raises at the *summarise* step, which on a full run is
    about 24 hours after the point where the problem could have been reported.
    Losing a day's docking to a missing environment variable is not an
    acceptable way to find out, so the check runs first.
    """
    from docking_pro.licensing.tier_manager import Feature, get_tier_manager

    if not get_tier_manager().is_feature_enabled(Feature.BENCHMARK_PACK):
        raise PermissionError(
            "The screening-power benchmark needs the benchmark/enrichment pack "
            "(Feature.BENCHMARK_PACK, Pro or Enterprise), because it computes "
            "its metrics with the product's own build_benchmark_report rather "
            "than a private copy. Install a vendor-signed Pro or Enterprise "
            "DOCKING_PRO_LICENSE_KEY and run it again. Checked now, before any docking, so a long run "
            "cannot be lost at the summarise step."
        )


def _receptor_prep_record(target: "ScreeningTarget") -> dict[str, Any] | None:
    """What actually prepared this target's receptor, read from its own sidecar.

    Not cosmetic. Meeko cannot assign a covalent radius to every element -- a
    receptor carrying mercury, for instance, makes it raise -- and the pipeline
    then falls back to ADFR ``prepare_receptor``, whose own warning concedes
    that atom typing and charges may differ. A benchmark that compares targets
    to each other can therefore be comparing two toolchains, and if that fact
    lives only in a log line nobody reads it, so it goes in the results file
    beside the number it qualifies.

    Returns ``None`` when no sidecar is found, rather than guessing a tool.
    """
    from docking_pro.paths import rel

    try:
        directory = rel("pdbqt_receptors")
    except Exception:  # noqa: BLE001 - a path we cannot build is a missing record
        return None
    if not directory.is_dir():
        return None
    matches = sorted(directory.glob(f"*{target.pdb_id}*.prep_tool.json"))
    if not matches:
        return None
    try:
        raw = json.loads(matches[0].read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    prep = raw.get("preparation") or {}
    return {
        "tool": raw.get("tool"),
        "heterogens_stripped": raw.get("heterogens_stripped") or [],
        "ions_kept": prep.get("ions_kept") or [],
        "ions_removed": prep.get("ions_removed") or [],
        "cofactors_removed": prep.get("cofactors_removed") or [],
        "waters_removed": prep.get("waters_removed"),
    }


def summarize_target(
    outcomes: Sequence[CompoundOutcome],
    *,
    target: ScreeningTarget,
    engine: str,
    score_direction: str = "lower_is_better",
    run_id: str | None = None,
    wall_clock_seconds: float | None = None,
    chunk_timings: list[dict[str, Any]] | None = None,
    receptor_prep: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Per-target metrics, with the unscored compounds reported beside them.

    Metrics are computed over the compounds that produced a score. The
    compounds that did not are counted here, split by label, because an
    actives-biased failure rate would otherwise quietly improve the number.
    """
    import pandas as pd

    from docking_pro.benchmark.pipeline import build_benchmark_report
    from docking_pro.chemistry.vs_metrics import bedroc, bedroc_random_expectation

    relevant = [o for o in outcomes if o.target == target.key and o.engine == engine]
    scored = [o for o in relevant if o.scored]
    unscored = [o for o in relevant if not o.scored]

    # Every compound costs time, scored or not, so the numerator covers them
    # all; the rate is per compound that produced a score, which is what the
    # field has always meant. Runtimes judged impossible are out of both.
    timed = [o for o in relevant if not o.seconds_implausible]
    timed_seconds = sum(o.seconds or 0.0 for o in timed)
    timed_scored = [o for o in timed if o.scored]

    n_actives_total = sum(1 for o in relevant if o.label == 1)
    n_decoys_total = sum(1 for o in relevant if o.label == 0)
    n_actives_scored = sum(1 for o in scored if o.label == 1)
    n_decoys_scored = sum(1 for o in scored if o.label == 0)

    summary: dict[str, Any] = {
        "target": target.key,
        "target_label": target.label,
        "engine": engine,
        "pdb_id": target.pdb_id,
        "prep_overrides": dict(target.prep_overrides),
        "n_compounds_in_set": len(relevant),
        "n_actives_in_set": n_actives_total,
        "n_decoys_in_set": n_decoys_total,
        "n_scored": len(scored),
        "n_unscored": len(unscored),
        "n_actives_scored": n_actives_scored,
        "n_decoys_scored": n_decoys_scored,
        "n_actives_unscored": n_actives_total - n_actives_scored,
        "n_decoys_unscored": n_decoys_total - n_decoys_scored,
        "unscored_compound_ids": sorted(o.compound_id for o in unscored),
        "score_direction": score_direction,
        # Engine time, and the time a customer actually waits. The second is
        # larger: it includes receptor prep, ligand embedding, protonation,
        # pose IO and reporting, and it is what the performance gate uses.
        # Timing aggregates skip runtimes the harness judged impossible (a
        # compound cannot outlast the chunk containing it). They are listed
        # below rather than deleted: the raw value stays on the outcome.
        "engine_seconds": round(timed_seconds, 1),
        "seconds_per_compound": (
            round(timed_seconds / len(timed_scored), 2) if timed_scored else None
        ),
        "n_runtimes_excluded_as_implausible": len(relevant) - len(timed),
        "implausible_runtime_compound_ids": sorted(
            o.compound_id for o in relevant if o.seconds_implausible
        ),
        "receptor_prep": receptor_prep,
        "chunk_timings": list(chunk_timings or []),
        "throughput_spread": _throughput_spread(chunk_timings),
        "wall_clock_seconds": (
            round(float(wall_clock_seconds), 1) if wall_clock_seconds is not None else None
        ),
        "wall_clock_seconds_per_compound": (
            round(float(wall_clock_seconds) / len(relevant), 2)
            if wall_clock_seconds is not None and relevant
            else None
        ),
    }

    if n_actives_scored == 0 or n_decoys_scored == 0:
        summary["metrics_computable"] = False
        summary["detail"] = (
            "Enrichment is undefined without at least one scored active and one "
            f"scored decoy (got {n_actives_scored} and {n_decoys_scored})."
        )
        summary["roc_auc"] = None
        summary["ef_1pct"] = None
        summary["ef_5pct"] = None
        summary["bedroc_alpha20"] = None
        summary["bedroc_random_baseline"] = None
        return summary

    oriented = _oriented_scores([float(o.score) for o in scored], score_direction)
    labels_df = pd.DataFrame(
        {
            "ligand_id": [o.compound_id for o in scored],
            "score": oriented,
            "label": [o.label for o in scored],
        }
    )

    # Same report builder as the customer-facing Benchmark pack: AUC, EF@1 %
    # and EF at the chosen fraction all come from chemistry.vs_metrics there.
    report = build_benchmark_report(
        labels_df,
        source="screening_plus_labels",
        is_demo=False,
        target_name=target.key,
        run_id=run_id,
        ef_fraction=0.05,
    )
    payload = report.to_dict()

    labels_array = labels_df["label"].to_numpy()
    summary["metrics_computable"] = True
    summary["roc_auc"] = payload["roc_auc"]
    summary["ef_1pct"] = payload["ef_1pct"]
    summary["ef_5pct"] = payload["ef_xpct"]
    summary["bedroc_alpha20"] = _finite(bedroc(oriented, labels_array))
    summary["bedroc_random_baseline"] = _finite(
        bedroc_random_expectation(len(scored), n_actives_scored)
    )
    summary["ef_1pct_cut_size"] = max(1, math.ceil(len(scored) * 0.01))
    summary["ef_5pct_cut_size"] = max(1, math.ceil(len(scored) * 0.05))
    summary["ef_1pct_ceiling"] = round(
        min(summary["ef_1pct_cut_size"], n_actives_scored)
        / summary["ef_1pct_cut_size"]
        / (n_actives_scored / len(scored)),
        2,
    )
    summary["benchmark_report"] = payload
    return summary


def _finite(value: float | None) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    return round(number, 6)


def summarize_screening(
    outcomes: Sequence[CompoundOutcome],
    *,
    screening_set: ScreeningSet,
    engines: Sequence[str],
    score_direction: str = "lower_is_better",
    wall_clock: dict[tuple[str, str], float] | None = None,
    chunk_timings: dict[tuple[str, str], list[dict[str, Any]]] | None = None,
    receptor_prep: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Per-target summaries plus a clearly-labelled across-target roll-up."""
    by_key = {t.key: t for t in screening_set.targets}
    per_target: list[dict[str, Any]] = []
    for engine in engines:
        for key in sorted({o.target for o in outcomes if o.engine == engine}):
            target = by_key.get(key)
            if target is None:
                continue
            per_target.append(
                summarize_target(
                    outcomes,
                    target=target,
                    engine=engine,
                    score_direction=score_direction,
                    wall_clock_seconds=(wall_clock or {}).get((key, engine)),
                    chunk_timings=(chunk_timings or {}).get((key, engine)),
                    receptor_prep=(receptor_prep or {}).get(key),
                )
            )

    overall: dict[str, Any] = {}
    for engine in engines:
        rows = [r for r in per_target if r["engine"] == engine and r["metrics_computable"]]
        aucs = [r["roc_auc"] for r in rows if r["roc_auc"] is not None]
        ef1s = [r["ef_1pct"] for r in rows if r["ef_1pct"] is not None]
        ef5s = [r["ef_5pct"] for r in rows if r["ef_5pct"] is not None]
        bedrocs = [r["bedroc_alpha20"] for r in rows if r["bedroc_alpha20"] is not None]
        overall[engine] = {
            "n_targets_measured": len(rows),
            "n_targets_in_set": len(screening_set.targets),
            "mean_roc_auc": round(statistics.fmean(aucs), 4) if aucs else None,
            "worst_roc_auc": round(min(aucs), 4) if aucs else None,
            "best_roc_auc": round(max(aucs), 4) if aucs else None,
            "mean_ef_1pct": round(statistics.fmean(ef1s), 2) if ef1s else None,
            "worst_ef_1pct": round(min(ef1s), 2) if ef1s else None,
            "mean_ef_5pct": round(statistics.fmean(ef5s), 2) if ef5s else None,
            "worst_ef_5pct": round(min(ef5s), 2) if ef5s else None,
            "mean_bedroc_alpha20": round(statistics.fmean(bedrocs), 4) if bedrocs else None,
            "worst_bedroc_alpha20": round(min(bedrocs), 4) if bedrocs else None,
            "targets_below_random_auc": sorted(
                r["target"] for r in rows if (r["roc_auc"] or 0.0) < 0.5
            ),
            "engine_seconds": round(
                sum(r["engine_seconds"] for r in per_target if r["engine"] == engine), 1
            ),
            "wall_clock_seconds": round(
                sum(
                    r["wall_clock_seconds"] or 0.0
                    for r in per_target
                    if r["engine"] == engine
                ),
                1,
            ),
            "note": (
                "Means are over targets, not over compounds: a target with more "
                "compounds does not weigh more. There is deliberately no pooled "
                "across-target AUC — docking scores are not comparable between "
                "receptors, so pooling them measures the receptors, not the "
                "method."
            ),
        }
    return {"per_target": per_target, "overall": overall}


# ---------------------------------------------------------------- run


def _ensure_config_template() -> None:
    """Make sure ``<root>/config/default.yaml`` exists before building a config.

    ``build_config_from_inputs`` reads that file as its template. In an
    isolated benchmark workspace there is none, and the read raises before any
    docking happens. The harness overrides every value the template would
    supply, so an empty mapping is a correct template — but it has to be
    there. Seeding it here keeps the harness self-sufficient instead of
    relying on a caller having run the right setup first.
    """
    from docking_pro.paths import rel_global

    template = rel_global("config", "default.yaml")
    if template.is_file():
        return
    # Create the config directory, but never the root itself. A root that does
    # not exist means DOCKING_PRO_ROOT is wrong — a typo, or a Windows path
    # that reached a POSIX tool unconverted. Left to mkdir(parents=True) that
    # becomes a tree of empty directories at the bad path and a benchmark that
    # runs into the void; this way it is one legible error.
    root = template.parent.parent
    if not root.is_dir():
        raise FileNotFoundError(
            f"The workspace root {str(root)!r} does not exist, so there is nowhere to "
            "put the benchmark's config. Check DOCKING_PRO_ROOT (or --workspace)."
        )
    shipped = Path(__file__).resolve().parents[3] / "config" / "default.yaml"
    template.parent.mkdir(parents=True, exist_ok=True)
    if shipped.is_file():
        template.write_text(shipped.read_text(encoding="utf-8"), encoding="utf-8")
        logger.info("Seeded benchmark config template from %s", shipped)
    else:
        template.write_text("{}\n", encoding="utf-8")
        logger.info("Seeded an empty benchmark config template at %s", template)


def _build_target_config(
    target: ScreeningTarget,
    compounds: Sequence[ScreeningCompound],
    *,
    engine: str,
    padding: float,
    dock_overrides: dict[str, Any] | None,
    prep_overrides: dict[str, Any] | None,
    workflow_overrides: dict[str, Any] | None,
) -> dict[str, Any]:
    from docking_pro.pipeline.config_utils import build_config_from_inputs
    from docking_pro.pipeline.run_defaults import DEFAULT_DOCKING_PARAMS, DEFAULT_WORKFLOW

    receptor_info: dict[str, Any] = {
        "pdb_id": target.pdb_id,
        "chain_mode": target.chain_mode,
        "chains": list(target.chains),
        "padding": float(padding),
        "flexible_residues": [],
        "ensemble_enabled": False,
        "ensemble_members": [],
        "active": True,
    }
    if target.native_ligand_resname:
        receptor_info["native_ligand_resname"] = target.native_ligand_resname

    docking_params = {
        **DEFAULT_DOCKING_PARAMS,
        "scoring_engine": engine,
        **(dock_overrides or {}),
    }
    workflow = {
        **DEFAULT_WORKFLOW,
        # A screening benchmark needs every compound to reach the engine: the
        # shipped PAINS / synthetic-accessibility pre-filters would silently
        # shrink the library and change the denominator of every metric. The
        # count they *would* have removed is reported separately.
        "pre_dock_filter_pains": False,
        "pre_dock_filter_sa": False,
        "post_dock_enforce_hbond": False,
        "run_enable_plip": False,
        **dict(target.prep_overrides),
        **(prep_overrides or {}),
        **(workflow_overrides or {}),
    }
    return build_config_from_inputs(
        ligands={c.compound_id: c.smiles for c in compounds},
        receptor_name=f"{target.key}_{target.pdb_id}",
        receptor_info=receptor_info,
        docking_params=docking_params,
        project_name=f"Screening-power benchmark — {target.key}",
        workflow=workflow,
    )


def run_screening_benchmark(
    screening_set: ScreeningSet,
    *,
    engines: Iterable[str] = ("vina",),
    padding: float = 6.0,
    dock_overrides: dict[str, Any] | None = None,
    prep_overrides: dict[str, Any] | None = None,
    workflow_overrides: dict[str, Any] | None = None,
    score_column: str | None = None,
    score_direction: str = "lower_is_better",
    target_keys: Sequence[str] | None = None,
    limit: int | None = None,
    chunk_size: int | None = None,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Screen every target's actives/decoys library and summarise enrichment.

    ``limit`` caps the compounds screened **per target** (the CI gate uses it);
    actives are kept first so a cut-down run still has both classes, and the
    cut is recorded in the payload so a limited run can never be mistaken for
    a full one. A target that fails outright is recorded as a target-level
    failure and the rest of the set still runs.
    """
    import yaml

    from docking_pro.paths import rel
    from docking_pro.pipeline.orchestrator import run_pipeline
    from docking_pro.pipeline.run_defaults import DEFAULT_DOCKING_PARAMS, DEFAULT_WORKFLOW
    from docking_pro.workflow.run_manager import snapshot_environment_versions

    # Before anything is docked: the metrics at the end need a licensed
    # feature, and finding that out after a day of docking is not acceptable.
    require_benchmark_pack()

    engine_list = [str(e).strip().lower() for e in engines if str(e).strip()]
    if not engine_list:
        raise ValueError("At least one docking engine is required")
    chunk = _default_chunk_size() if chunk_size is None else int(chunk_size)
    if chunk < 1:
        raise ValueError("chunk_size must be at least 1")

    targets = list(screening_set.targets)
    if target_keys:
        wanted = {str(k).strip() for k in target_keys}
        targets = [t for t in targets if t.key in wanted]
        if not targets:
            raise ValueError(f"No target in {screening_set.name} matches {sorted(wanted)}")

    def _say(message: str) -> None:
        logger.info("%s", message)
        if progress is not None:
            progress(message)

    started = datetime.now(timezone.utc)
    outcomes: list[CompoundOutcome] = []
    target_failures: list[dict[str, Any]] = []
    wall_clock: dict[tuple[str, str], float] = {}
    chunk_timing_log: dict[tuple[str, str], list[dict[str, Any]]] = {}
    receptor_prep_log: dict[str, dict[str, Any]] = {}

    for index, target in enumerate(targets, start=1):
        compounds = _select_compounds(target, limit)
        for engine in engine_list:
            _say(
                f"[{index}/{len(targets)}] {target.key} ({target.pdb_id}) / {engine}: "
                f"{len(compounds)} compounds "
                f"({sum(1 for c in compounds if c.label == 1)} actives) "
                f"in chunks of {chunk}"
            )
            clock = time.monotonic()
            chunks = [
                compounds[start : start + chunk]
                for start in range(0, len(compounds), chunk)
            ]
            scores: dict[str, float] = {}
            per_compound_seconds: dict[str, float] = {}
            chunk_timings: list[dict[str, Any]] = []
            implausible_ids: dict[str, float] = {}
            errors: dict[str, str] = {}
            chunk_failures: list[str] = []
            fatal: str | None = None

            for number, piece in enumerate(chunks, start=1):
                try:
                    _ensure_config_template()
                    config = _build_target_config(
                        target,
                        piece,
                        engine=engine,
                        padding=padding,
                        dock_overrides=dock_overrides,
                        prep_overrides=prep_overrides,
                        workflow_overrides=workflow_overrides,
                    )
                    config_path = rel("config.yaml")
                    config_path.parent.mkdir(parents=True, exist_ok=True)
                    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
                    frames = run_pipeline(
                        config_path=config_path, enable_plip=False, enable_flexible=False
                    )
                except Exception as exc:  # noqa: BLE001 - a bad chunk must not lose the rest
                    message = f"chunk {number}/{len(chunks)}: {exc}"
                    _say(f"    {target.key}/{engine}: {message}")
                    chunk_failures.append(message)
                    for compound in piece:
                        errors[compound.compound_id] = str(exc)
                    # A licence or quota refusal will refuse every later chunk
                    # too; stop rather than logging the same error N times.
                    if isinstance(exc, PermissionError):
                        fatal = str(exc)
                        break
                    continue

                chunk_scores, chunk_seconds, chunk_errors = _scores_from_frames(
                    frames, score_column=score_column
                )
                scores.update(chunk_scores)
                per_compound_seconds.update(chunk_seconds)
                errors.update(chunk_errors)

                # Record what this chunk cost and how parallel it actually ran.
                #
                # Throughput on a shared machine varies several-fold between
                # chunks, and a bare seconds-per-compound figure cannot say
                # whether that is contention from other work or the run using
                # a different number of cores. Dividing the engine seconds the
                # chunk reports by the time it actually took gives the
                # effective worker count, so the spread can be read rather
                # than merely gawped at. Both numbers are already measured;
                # this only divides them.
                chunk_elapsed = time.monotonic() - clock - sum(
                    entry["seconds"] for entry in chunk_timings
                )
                bad = _implausible_runtimes(chunk_seconds, chunk_elapsed)
                implausible_ids.update(bad)
                chunk_engine_seconds = float(
                    sum(v for k, v in chunk_seconds.items() if k not in bad)
                )
                if bad:
                    _say(
                        f"    {target.key}/{engine}: chunk {number} reported "
                        f"{len(bad)} runtime(s) longer than the chunk itself "
                        f"({', '.join(sorted(bad))}); excluded from the timing "
                        "aggregates as a clock artefact, scores are unaffected"
                    )
                chunk_timings.append(
                    {
                        "chunk": number,
                        "of": len(chunks),
                        "n_compounds": len(piece),
                        "n_scored": len(chunk_scores),
                        "seconds": round(chunk_elapsed, 1),
                        "engine_seconds": round(chunk_engine_seconds, 1),
                        "implausible_runtimes": {
                            name: round(float(value), 1) for name, value in sorted(bad.items())
                        },
                        "seconds_per_compound": (
                            round(chunk_elapsed / len(chunk_scores), 2)
                            if chunk_scores
                            else None
                        ),
                        "effective_workers": (
                            round(chunk_engine_seconds / chunk_elapsed, 2)
                            if chunk_elapsed > 0 and chunk_engine_seconds > 0
                            else None
                        ),
                    }
                )
                if len(chunks) > 1:
                    workers = chunk_timings[-1]["effective_workers"]
                    _say(
                        f"    {target.key}/{engine}: chunk {number}/{len(chunks)} "
                        f"— {len(scores)}/{len(compounds)} scored so far "
                        f"({time.monotonic() - clock:.0f}s"
                        + (f", ~{workers:g} workers)" if workers else ")")
                    )

            elapsed = time.monotonic() - clock
            if not scores:
                reason = fatal or (
                    "; ".join(chunk_failures)
                    if chunk_failures
                    else "the pipeline returned no score for any compound"
                )
                _say(f"    {target.key}/{engine}: FAILED after {elapsed:.0f}s — {reason}")
                target_failures.append(
                    {
                        "target": target.key,
                        "engine": engine,
                        "error": reason,
                        "n_chunks": len(chunks),
                        "seconds": round(elapsed, 1),
                    }
                )
                for compound in compounds:
                    outcomes.append(
                        CompoundOutcome(
                            target=target.key,
                            engine=engine,
                            compound_id=compound.compound_id,
                            label=compound.label,
                            ccd_id=compound.ccd_id,
                            status="target_failed",
                            detail=str(reason)[:300],
                        )
                    )
                continue
            if chunk_failures:
                target_failures.append(
                    {
                        "target": target.key,
                        "engine": engine,
                        "error": (
                            f"{len(chunk_failures)} of {len(chunks)} chunks failed; the "
                            "compounds in them are counted as unscored: "
                            + "; ".join(chunk_failures[:3])
                        ),
                        "n_chunks": len(chunks),
                        "partial": True,
                        "seconds": round(elapsed, 1),
                    }
                )

            wall_clock[(target.key, engine)] = elapsed
            chunk_timing_log[(target.key, engine)] = chunk_timings
            prep_record = _receptor_prep_record(target)
            if prep_record is not None:
                receptor_prep_log[target.key] = prep_record
            fallback_seconds = elapsed / max(1, len(compounds))
            for compound in compounds:
                score = scores.get(compound.compound_id)
                outcomes.append(
                    CompoundOutcome(
                        target=target.key,
                        engine=engine,
                        compound_id=compound.compound_id,
                        label=compound.label,
                        ccd_id=compound.ccd_id,
                        status="scored" if score is not None else "not_scored",
                        score=score,
                        seconds=round(
                            per_compound_seconds.get(compound.compound_id, fallback_seconds), 2
                        ),
                        seconds_implausible=compound.compound_id in implausible_ids,
                        detail=(
                            ""
                            if score is not None
                            else errors.get(
                                compound.compound_id,
                                "No score in the result frame — preparation or docking "
                                "dropped this compound.",
                            )[:300]
                        ),
                    )
                )
            n_scored = sum(1 for c in compounds if scores.get(c.compound_id) is not None)
            _say(
                f"    {target.key}/{engine}: {n_scored}/{len(compounds)} scored "
                f"in {elapsed:.0f}s ({elapsed / max(1, len(compounds)):.1f}s/compound)"
            )

    completed = datetime.now(timezone.utc)
    summary = summarize_screening(
        outcomes,
        screening_set=screening_set,
        engines=engine_list,
        score_direction=score_direction,
        wall_clock=wall_clock,
        chunk_timings=chunk_timing_log,
        receptor_prep=receptor_prep_log,
    )

    return {
        "schema_version": 1,
        "benchmark_kind": "screening_power",
        "screening_set": screening_set.as_dict(),
        "started_at": started.isoformat(),
        "completed_at": completed.isoformat(),
        "wall_clock_seconds": round((completed - started).total_seconds(), 1),
        "settings": {
            "engines": engine_list,
            "padding_angstrom": float(padding),
            "score_column": score_column or "auto (first of %s present)"
            % ", ".join(SCORE_COLUMN_ALIASES),
            "score_direction": score_direction,
            "compounds_per_target_limit": limit,
            "chunk_size": chunk,
            "chunk_size_note": (
                "Compounds are sent to run_pipeline in chunks, at the size the "
                "app's own Batch queue uses (BATCH_CHUNK_SIZE). A chunk boundary "
                "is where a multi-hour run reports progress and is the blast "
                "radius of a failure. Chunking originally worked around an argv "
                "size limit that made a single ~500-ligand run fail outright; "
                "that defect is fixed, and these numbers were measured before "
                "the fix. See docs/VALIDATION.md."
            ),
            "target_keys": [t.key for t in targets],
            "docking_params": {**DEFAULT_DOCKING_PARAMS, **(dock_overrides or {})},
            "workflow_overrides": {
                **{
                    "pre_dock_filter_pains": False,
                    "pre_dock_filter_sa": False,
                    "post_dock_enforce_hbond": False,
                    "run_enable_plip": False,
                },
                **(workflow_overrides or {}),
            },
            "workflow_defaults": DEFAULT_WORKFLOW,
            "receptor_prep_overrides": dict(prep_overrides or {}),
        },
        "environment": snapshot_environment_versions(),
        "target_failures": target_failures,
        "outcomes": [o.as_dict() for o in outcomes],
        "summary": summary,
    }


def _select_compounds(
    target: ScreeningTarget, limit: int | None
) -> list[ScreeningCompound]:
    """Compounds to screen, actives first when the run is cut down.

    A ``--limit`` run that happened to take only decoys would have no metric
    at all, so actives are taken first and decoys fill the remainder.
    """
    if limit is None or limit >= len(target.compounds):
        return list(target.compounds)
    actives = [c for c in target.compounds if c.label == 1]
    decoys = [c for c in target.compounds if c.label == 0]
    keep_actives = actives[: max(1, min(len(actives), limit // 2))]
    keep_decoys = decoys[: max(0, limit - len(keep_actives))]
    return keep_actives + keep_decoys


def _scores_from_frames(
    frames: dict[str, Any], *, score_column: str | None
) -> tuple[dict[str, float], dict[str, float], dict[str, str]]:
    """Flatten ``run_pipeline``'s per-target frames into score/time/error maps."""
    import pandas as pd

    scores: dict[str, float] = {}
    seconds: dict[str, float] = {}
    errors: dict[str, str] = {}
    for frame in (frames or {}).values():
        if frame is None or not isinstance(frame, pd.DataFrame) or frame.empty:
            continue
        id_column = resolve_id_column(list(frame.columns))
        resolved = resolve_score_column(list(frame.columns), score_column)
        for _, row in frame.iterrows():
            name = str(row[id_column])
            value = pd.to_numeric(row[resolved], errors="coerce")
            if "runtime_seconds" in frame.columns:
                runtime = pd.to_numeric(row["runtime_seconds"], errors="coerce")
                if pd.notna(runtime):
                    seconds[name] = float(runtime)
            if "error" in frame.columns and pd.notna(row.get("error")) and str(row["error"]):
                errors[name] = str(row["error"])
            if pd.isna(value):
                continue
            # Keep the best (most negative after orientation is applied later);
            # a compound should appear once, but protomer collapse can race.
            if name not in scores or float(value) < scores[name]:
                scores[name] = float(value)
    return scores, seconds, errors


# ---------------------------------------------------------------- output


def outcomes_to_csv(payload: dict[str, Any]) -> str:
    """Flat per-compound CSV of a screening run."""
    header = "target,engine,compound_id,ccd_id,label,status,score,scored,seconds,detail"
    lines = [header]
    for row in payload.get("outcomes") or []:
        detail = str(row.get("detail") or "").replace('"', "'").replace("\n", " ")
        score = row.get("score")
        lines.append(
            ",".join(
                [
                    str(row.get("target", "")),
                    str(row.get("engine", "")),
                    str(row.get("compound_id", "")),
                    str(row.get("ccd_id", "")),
                    str(row.get("label", "")),
                    str(row.get("status", "")),
                    "" if score is None else f"{float(score):.3f}",
                    "1" if row.get("scored") else "0",
                    "" if row.get("seconds") is None else str(row.get("seconds")),
                    f'"{detail}"',
                ]
            )
        )
    return "\n".join(lines) + "\n"


def _fmt(value: Any, spec: str = ".3f") -> str:
    if value is None:
        return "n/a"
    try:
        return format(float(value), spec)
    except (TypeError, ValueError):
        return str(value)


def render_markdown_report(payload: dict[str, Any]) -> str:
    """Human-readable screening-power report, per target and in summary."""
    sset = payload.get("screening_set") or {}
    settings = payload.get("settings") or {}
    summary = payload.get("summary") or {}
    per_target = summary.get("per_target") or []
    overall = summary.get("overall") or {}
    engines = list(settings.get("engines") or sorted(overall))

    lines: list[str] = []
    lines.append(f"# Screening-power benchmark — {sset.get('name', 'unnamed set')}")
    lines.append("")
    lines.append(f"- Completed: {payload.get('completed_at', '')}")
    lines.append(f"- Targets: {sset.get('n_targets', 0)}")
    lines.append(f"- Engines: {', '.join(engines)}")
    lines.append(f"- Score column: {settings.get('score_column', '')}")
    lines.append(f"- Wall clock: {payload.get('wall_clock_seconds', 0)} s")
    if settings.get("compounds_per_target_limit"):
        lines.append(
            f"- **Cut-down run**: at most "
            f"{settings['compounds_per_target_limit']} compounds per target. "
            "Not a publishable number."
        )
    lines.append("")

    lines.append("## Per target")
    lines.append("")
    lines.append(
        "| Target | Engine | Scored | Actives | ROC-AUC | EF@1% | EF@5% | "
        "BEDROC(a=20) | random BEDROC | s/compound |"
    )
    lines.append("|---|---|---|---|---|---|---|---|---|---|")
    for row in per_target:
        lines.append(
            "| {target} | {engine} | {scored}/{total} | {na} | {auc} | {ef1} | {ef5} | "
            "{bed} | {bedr} | {spc} |".format(
                target=row.get("target", ""),
                engine=row.get("engine", ""),
                scored=row.get("n_scored", 0),
                total=row.get("n_compounds_in_set", 0),
                na=row.get("n_actives_scored", 0),
                auc=_fmt(row.get("roc_auc")),
                ef1=_fmt(row.get("ef_1pct"), ".2f"),
                ef5=_fmt(row.get("ef_5pct"), ".2f"),
                bed=_fmt(row.get("bedroc_alpha20")),
                bedr=_fmt(row.get("bedroc_random_baseline")),
                spc=_fmt(
                    row.get("wall_clock_seconds_per_compound")
                    or row.get("seconds_per_compound"),
                    ".1f",
                ),
            )
        )
    lines.append("")

    lines.append("## Across targets")
    lines.append("")
    lines.append(
        "| Engine | Targets | Mean AUC | Worst AUC | Mean EF@1% | Worst EF@1% | "
        "Mean EF@5% | Mean BEDROC |"
    )
    lines.append("|---|---|---|---|---|---|---|---|")
    for engine in engines:
        row = overall.get(engine) or {}
        lines.append(
            "| {engine} | {n}/{total} | {mauc} | {wauc} | {mef1} | {wef1} | {mef5} | {mbed} |".format(
                engine=engine,
                n=row.get("n_targets_measured", 0),
                total=row.get("n_targets_in_set", 0),
                mauc=_fmt(row.get("mean_roc_auc")),
                wauc=_fmt(row.get("worst_roc_auc")),
                mef1=_fmt(row.get("mean_ef_1pct"), ".2f"),
                wef1=_fmt(row.get("worst_ef_1pct"), ".2f"),
                mef5=_fmt(row.get("mean_ef_5pct"), ".2f"),
                mbed=_fmt(row.get("mean_bedroc_alpha20")),
            )
        )
    lines.append("")

    unscored_rows = [r for r in per_target if r.get("n_unscored")]
    if unscored_rows:
        lines.append("## Compounds that never produced a score")
        lines.append("")
        lines.append("| Target | Engine | Unscored actives | Unscored decoys |")
        lines.append("|---|---|---|---|")
        for row in unscored_rows:
            lines.append(
                "| {t} | {e} | {a} | {d} |".format(
                    t=row.get("target", ""),
                    e=row.get("engine", ""),
                    a=row.get("n_actives_unscored", 0),
                    d=row.get("n_decoys_unscored", 0),
                )
            )
        lines.append("")
        lines.append(
            "These are counted, not dropped: the metrics above are over scored "
            "compounds, and an actives-biased failure rate would flatter them."
        )
        lines.append("")

    if payload.get("target_failures"):
        lines.append("## Targets that failed outright")
        lines.append("")
        for failure in payload["target_failures"]:
            lines.append(
                f"- **{failure.get('target')}** / {failure.get('engine')}: "
                f"{str(failure.get('error'))[:200]}"
            )
        lines.append("")

    definitions = sset.get("definitions") or {}
    if definitions:
        lines.append("## What 'active' and 'decoy' mean here")
        lines.append("")
        for key in ("active", "decoy", "property_matching", "not_dude"):
            if definitions.get(key):
                lines.append(f"- **{key}**: {definitions[key]}")
        lines.append("")
    if sset.get("licence"):
        lines.append(f"Set licence: {sset['licence']}")
        lines.append("")
    return "\n".join(lines)


def write_screening_outputs(payload: dict[str, Any], out_dir: str | Path) -> dict[str, str]:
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
