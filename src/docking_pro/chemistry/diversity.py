"""Fingerprint clustering, diverse selection, and the one number that matters.

Three layers, cheapest first
---------------------------
1. **Scaffold grouping** (``docking_pro.chemistry.scaffolds``) — structural,
   interpretable, no parameters.
2. **Fingerprint clustering** — Butina on Morgan fingerprints, this module.
   Catches the analogue series that scaffold grouping splits (one extra ring
   changes the Murcko scaffold but not the idea) at the cost of a cutoff.
3. **Diverse selection** — "top N per group", which is the thing a chemist
   actually uses: it turns a top-50 that is three ideas into a top-50 that is
   fifty candidate ideas, ranked.

The cutoff is a convention, not a threshold of meaning
------------------------------------------------------
Tanimoto similarity is **fingerprint-dependent**: the same two molecules score
differently on Morgan radius 2 than on radius 3, on 2048 bits than on 1024, and
differently again on a path-based fingerprint. :data:`DEFAULT_TANIMOTO_CUTOFF`
(0.6 on Morgan radius 2, 2048 bits) is the widely used screening convention,
not a line above which two compounds are biologically the same. It is exposed
on every entry point for exactly that reason — a user who changes it is not
breaking anything, they are choosing a different convention.

Determinism
-----------
A cluster ID that appears in an export a chemist cites in a paper must mean the
same thing when the export is regenerated. Butina itself is deterministic given
a fixed input order, so this module fixes the order: compounds are clustered in
canonical-SMILES order, and the resulting clusters are relabelled by
(descending size, then lexicographically smallest member) before IDs are handed
out. The assignment therefore does not depend on the row order of the frame it
came from. :func:`cluster_assignments` is the function to point a reviewer at.

The fingerprint generator
-------------------------
:func:`morgan_generator` is the single definition of "the Morgan fingerprint
this app uses"; ``pipeline/analysis.py``'s chemical-space map calls it too
rather than building a second generator with its own parameters.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from docking_pro.chemistry.scaffolds import (
    ACYCLIC_LABEL,
    assign_scaffold,
    normalise_for_scaffold,
    scaffold_for_row,
)
from docking_pro.logging_config import get_logger

logger = get_logger(__name__)

#: Export column names. Declared here, next to the code that computes them, and
#: imported by the derived-column registry (one direction, no import cycle).
SCAFFOLD_COLUMN = "Murcko_Scaffold"
CLUSTER_ID_COLUMN = "Scaffold_Cluster_ID"
CLUSTER_SIZE_COLUMN = "Cluster_Size"
TANIMOTO_REFERENCE_COLUMN = "Tanimoto_To_Reference"

#: Morgan fingerprint parameters — one definition for the whole app.
MORGAN_RADIUS = 2
MORGAN_BITS = 2048

#: Decimals the reference-similarity column is rounded to. The registry entry
#: reads this constant, so the value written into a frame by
#: :func:`annotate_rows` and the value a per-row export pass would round to are
#: the same number.
TANIMOTO_DECIMALS = 3

#: Tanimoto similarity at or above which two compounds are neighbours for
#: Butina clustering. A convention (see the module docstring), exposed on every
#: entry point, not a threshold of biological meaning.
DEFAULT_TANIMOTO_CUTOFF = 0.6

#: Butina needs the full pairwise distance matrix, and RDKit's implementation
#: expands the condensed form into a dense n x n float64 array — 200 MB at
#: 5,000 compounds. Above this many *distinct* compounds the clustering layer is
#: skipped: scaffold grouping, the cheap layer, still runs and still answers
#: "how many ideas is this list". Blank cluster cells with a logged reason beat
#: an export that runs a workstation out of memory.
MAX_CLUSTER_COMPOUNDS = 5000

#: How the cluster column reads when clustering ran but the row had no usable
#: SMILES. Kept as ``None`` rather than a sentinel, per the derived-column
#: contract.
UNCLUSTERED: int | None = None


def morgan_generator(*, include_chirality: bool = False):
    """The app's Morgan fingerprint generator.

    ``include_chirality`` is False for diversity work on purpose: a pair of
    enantiomers is one idea to buy, so they should cluster together.
    """
    from rdkit.Chem import rdFingerprintGenerator

    try:
        return rdFingerprintGenerator.GetMorganGenerator(
            radius=MORGAN_RADIUS, fpSize=MORGAN_BITS, includeChirality=include_chirality
        )
    except TypeError:  # pragma: no cover - older RDKit without includeChirality
        return rdFingerprintGenerator.GetMorganGenerator(radius=MORGAN_RADIUS, fpSize=MORGAN_BITS)


def fingerprint(smiles: str, *, include_chirality: bool = False):
    """Morgan fingerprint for one SMILES, or ``None`` when it cannot be parsed."""
    normalised = normalise_for_scaffold(smiles)
    if normalised is None:
        return None
    from rdkit import Chem

    mol = Chem.MolFromSmiles(normalised)
    if mol is None:  # pragma: no cover - already parsed once
        return None
    return morgan_generator(include_chirality=include_chirality).GetFingerprint(mol)


def tanimoto(smiles_a: Any, smiles_b: Any) -> float | None:
    """Tanimoto similarity between two SMILES, or ``None`` when either fails.

    Identical input gives exactly 1.0 — the property the reference-similarity
    column is tested on.
    """
    if smiles_a is None or smiles_b is None:
        return None
    fp_a = fingerprint(str(smiles_a))
    fp_b = fingerprint(str(smiles_b))
    if fp_a is None or fp_b is None:
        return None
    from rdkit import DataStructs

    return float(DataStructs.TanimotoSimilarity(fp_a, fp_b))


@dataclass(frozen=True)
class ClusterAssignment:
    """Butina clustering of a compound set, keyed by canonical SMILES.

    Attributes:
        cluster_of: canonical SMILES -> 1-based cluster ID.
        members: cluster ID -> the canonical SMILES in it, in canonical order.
        cutoff: the Tanimoto cutoff this assignment used.
        unparseable: input SMILES RDKit could not read (no cluster).
    """

    cluster_of: dict[str, int]
    members: dict[int, tuple[str, ...]]
    cutoff: float
    unparseable: tuple[str, ...] = field(default_factory=tuple)

    @property
    def cluster_count(self) -> int:
        return len(self.members)

    def size_of(self, cluster_id: int | None) -> int | None:
        """Number of distinct compounds in a cluster (``None`` when unknown)."""
        if cluster_id is None:
            return None
        members = self.members.get(int(cluster_id))
        return len(members) if members else None

    def cluster_for_smiles(self, smiles: Any) -> int | None:
        """Cluster ID for one SMILES, or ``None`` when it was not clustered."""
        if smiles is None:
            return UNCLUSTERED
        key = normalise_for_scaffold(str(smiles))
        if key is None:
            return UNCLUSTERED
        return self.cluster_of.get(key, UNCLUSTERED)


def cluster_assignments(
    smiles: Iterable[Any],
    *,
    cutoff: float = DEFAULT_TANIMOTO_CUTOFF,
) -> ClusterAssignment:
    """Butina-cluster a compound set; deterministic for a given input *set*.

    Input order does not affect the result: compounds are deduplicated to
    canonical SMILES, clustered in sorted order, and the clusters relabelled by
    (descending size, then smallest member) so that cluster 1 is always the
    largest. Two runs on the same compounds therefore give the same IDs, which
    is the property an export that gets cited needs.

    Never raises: with RDKit unavailable or every SMILES unparseable, the
    result is an empty assignment and every cluster cell stays blank.
    """
    try:
        safe_cutoff = float(cutoff)
    except (TypeError, ValueError):
        safe_cutoff = DEFAULT_TANIMOTO_CUTOFF
    if not 0.0 < safe_cutoff <= 1.0:
        logger.warning("Tanimoto cutoff %r out of range; using %s", cutoff, DEFAULT_TANIMOTO_CUTOFF)
        safe_cutoff = DEFAULT_TANIMOTO_CUTOFF

    keys: set[str] = set()
    unparseable: list[str] = []
    for item in smiles:
        if item is None:
            continue
        text = str(item).strip()
        if not text or text.lower() in {"nan", "none"}:
            continue
        key = normalise_for_scaffold(text)
        if key is None:
            unparseable.append(text)
        else:
            keys.add(key)

    ordered = sorted(keys)
    if not ordered:
        return ClusterAssignment({}, {}, safe_cutoff, tuple(sorted(set(unparseable))))
    if len(ordered) > MAX_CLUSTER_COMPOUNDS:
        logger.warning(
            "Skipping fingerprint clustering: %d distinct compounds exceeds the %d-compound "
            "cap (the pairwise distance matrix is O(n^2)); scaffold grouping still applies",
            len(ordered),
            MAX_CLUSTER_COMPOUNDS,
        )
        return ClusterAssignment({}, {}, safe_cutoff, tuple(sorted(set(unparseable))))

    try:
        from rdkit import DataStructs
        from rdkit.Chem import MolFromSmiles
        from rdkit.ML.Cluster import Butina
    except Exception as exc:  # pragma: no cover - RDKit is a hard dependency
        logger.warning("Clustering unavailable (%s); cluster columns stay blank", exc)
        return ClusterAssignment({}, {}, safe_cutoff, tuple(sorted(set(unparseable))))

    generator = morgan_generator()
    fps = []
    usable: list[str] = []
    for key in ordered:
        mol = MolFromSmiles(key)
        if mol is None:  # pragma: no cover - canonical SMILES parse back
            unparseable.append(key)
            continue
        fps.append(generator.GetFingerprint(mol))
        usable.append(key)

    if not usable:
        return ClusterAssignment({}, {}, safe_cutoff, tuple(sorted(set(unparseable))))

    # Butina takes the lower triangle of a DISTANCE matrix; distance = 1 - Tanimoto,
    # so a similarity cutoff of 0.6 is a distance cutoff of 0.4.
    # A preallocated numpy array rather than a Python list: 12.5M boxed floats
    # for a 5,000-compound library is ~400 MB before Butina has started.
    import numpy as np

    count = len(fps)
    distances = np.empty(count * (count - 1) // 2, dtype=float)
    position = 0
    for i in range(1, count):
        sims = np.asarray(DataStructs.BulkTanimotoSimilarity(fps[i], fps[:i]), dtype=float)
        distances[position : position + i] = 1.0 - sims
        position += i

    raw = Butina.ClusterData(
        distances,
        count,
        1.0 - safe_cutoff,
        isDistData=True,
        reordering=True,
    )

    # Relabel for determinism and for readability: cluster 1 is the largest, and
    # ties break on the smallest canonical SMILES so the IDs do not depend on
    # Butina's internal ordering.
    groups = [tuple(sorted(usable[idx] for idx in group)) for group in raw]
    groups.sort(key=lambda members: (-len(members), members[0]))

    cluster_of: dict[str, int] = {}
    members: dict[int, tuple[str, ...]] = {}
    for position, group in enumerate(groups, start=1):
        members[position] = group
        for key in group:
            cluster_of[key] = position

    return ClusterAssignment(cluster_of, members, safe_cutoff, tuple(sorted(set(unparseable))))


# ---------------------------------------------------------------------------
# Frame annotation — the whole-list columns
# ---------------------------------------------------------------------------


def annotate_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    cutoff: float = DEFAULT_TANIMOTO_CUTOFF,
    smiles_lookup: dict[str, str] | None = None,
    references: Mapping[str, str] | None = None,
) -> list[dict[str, Any]]:
    """Return *rows* as dicts carrying the four whole-list diversity columns.

    ``Cluster_Size`` counts the **exported rows** in the cluster, not the
    distinct compounds in it: the question it answers is "how many of the hits
    I am looking at are the same idea", and that is a property of the list on
    screen. The caption says so.

    ``references`` maps target name -> reference ligand SMILES; omitted, it is
    read from the active station's receptor configuration. A target with no
    reference leaves ``Tanimoto_To_Reference`` blank rather than guessing one.
    """
    out = [dict(row) for row in rows]
    if not out:
        return out

    scaffolds = [scaffold_for_row(row, smiles_lookup=smiles_lookup) for row in out]
    from docking_pro.chemistry.scaffolds import parent_smiles_for_row

    parents = [parent_smiles_for_row(row, smiles_lookup=smiles_lookup) for row in out]
    assignment = cluster_assignments(parents, cutoff=cutoff)

    cluster_ids = [assignment.cluster_for_smiles(smiles) for smiles in parents]
    row_counts: dict[int, int] = {}
    for cluster_id in cluster_ids:
        if cluster_id is not None:
            row_counts[cluster_id] = row_counts.get(cluster_id, 0) + 1

    if references is None:
        from docking_pro.chemistry.reference_ligands import reference_smiles_by_target

        try:
            references = reference_smiles_by_target()
        except Exception:  # pragma: no cover - config read is already best-effort
            references = {}

    for row, scaffold, cluster_id, parent in zip(out, scaffolds, cluster_ids, parents):
        row[SCAFFOLD_COLUMN] = scaffold
        row[CLUSTER_ID_COLUMN] = cluster_id
        row[CLUSTER_SIZE_COLUMN] = row_counts.get(cluster_id) if cluster_id is not None else None
        row[TANIMOTO_REFERENCE_COLUMN] = _reference_similarity(row, parent, references)
    return out


def _reference_similarity(
    row: Mapping[str, Any],
    parent_smiles: str | None,
    references: Mapping[str, str],
) -> float | None:
    """Tanimoto to the row's target reference ligand, or ``None``.

    ``None`` whenever the answer is unknown — no target on the row, no
    reference configured for that target, or a SMILES RDKit cannot read — never
    a 0.0 that would read as "nothing like the known binder".
    """
    if not references or parent_smiles is None:
        return None
    target = str(row.get("Target") or row.get("target_name") or "").strip()
    if not target:
        return None
    reference = references.get(target)
    if not reference:
        return None
    similarity = tanimoto(parent_smiles, reference)
    return None if similarity is None else round(similarity, TANIMOTO_DECIMALS)


#: The columns :func:`annotate_frame` owns, in export order.
DIVERSITY_COLUMNS: tuple[str, ...] = (
    SCAFFOLD_COLUMN,
    CLUSTER_ID_COLUMN,
    CLUSTER_SIZE_COLUMN,
    TANIMOTO_REFERENCE_COLUMN,
)


def annotate_frame(
    df: Any,
    *,
    cutoff: float = DEFAULT_TANIMOTO_CUTOFF,
    smiles_lookup: dict[str, str] | None = None,
    references: Mapping[str, str] | None = None,
) -> Any:
    """Fill the diversity columns on an export frame.

    Returns the same frame with :data:`DIVERSITY_COLUMNS` written. Never
    raises: a clustering failure leaves the columns blank, because a diversity
    metric must not be able to fail an export.
    """
    if df is None or getattr(df, "empty", True):
        return df
    try:
        annotated = annotate_rows(
            df.to_dict("records"),
            cutoff=cutoff,
            smiles_lookup=smiles_lookup,
            references=references,
        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("Scaffold diversity annotation failed: %s", exc)
        return df
    import pandas as pd

    for column in DIVERSITY_COLUMNS:
        values = [row.get(column) for row in annotated]
        # object dtype on purpose: a column holding both integers and None
        # becomes float64 otherwise, and a cluster ID that exports as "1.0" is
        # not an ID a chemist can cite.
        df[column] = pd.Series(values, dtype="object", index=df.index)
    return df


# ---------------------------------------------------------------------------
# Diverse selection — the thing a chemist uses on Monday morning
# ---------------------------------------------------------------------------


def group_key(row: Mapping[str, Any], group_by: str = "cluster") -> str | None:
    """The grouping key for one row: its cluster ID, or its scaffold."""
    if group_by == "scaffold":
        value = row.get(SCAFFOLD_COLUMN)
        text = "" if value is None else str(value).strip()
        return text or None
    value = row.get(CLUSTER_ID_COLUMN)
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    text = str(value).strip()
    return f"cluster:{text}" if text and text.lower() != "nan" else None


def diverse_top_n(
    rows: Sequence[Mapping[str, Any]],
    n: int,
    *,
    group_by: str = "cluster",
    per_group: int = 1,
) -> list[Mapping[str, Any]]:
    """The first *n* rows, taking at most *per_group* from each group first.

    *rows* must already be in ranking order — this function never re-ranks, it
    only re-selects, so the chemist's own sort is preserved inside each group.
    It walks the ranked list in passes: the best row of each group, then the
    second of each, up to *per_group* passes. If that leaves fewer than *n*
    rows (every group exhausted, or the cap reached), the shortfall is filled
    from the remaining rows **in rank order** — a diverse view thins the top of
    a list, it does not shorten it.

    A row with no group (a blank cluster ID, from a SMILES RDKit could not
    read) takes no part in the passes, because nothing says it is a duplicate
    of anything; it can still be picked up by the fill phase at its own rank.

    With ``per_group=1`` on a list of twenty analogues of one scaffold plus
    three distinct chemotypes, the top 5 is the three chemotypes plus the two
    best analogues — the test this feature exists to pass.
    """
    limit = max(0, int(n))
    if limit == 0 or not rows:
        return []
    passes = max(1, int(per_group))

    buckets: dict[str, list[Mapping[str, Any]]] = {}
    order: list[str] = []
    for row in rows:
        key = group_key(row, group_by)
        if key is None:
            continue
        if key not in buckets:
            buckets[key] = []
            order.append(key)
        buckets[key].append(row)

    selected: list[Mapping[str, Any]] = []
    picked: set[int] = set()
    for depth in range(passes):
        for key in order:
            members = buckets[key]
            if depth < len(members):
                row = members[depth]
                selected.append(row)
                picked.add(id(row))
                if len(selected) >= limit:
                    return selected

    for row in rows:
        if len(selected) >= limit:
            break
        if id(row) not in picked:
            selected.append(row)
            picked.add(id(row))
    return selected


# ---------------------------------------------------------------------------
# The run-level summary — "your top 50 is really 3 ideas"
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DiversitySummary:
    """Chemotype diversity of a ranked hit list.

    Attributes:
        rows: how many ranked rows the summary covers.
        scaffolds_total / clusters_total: distinct groups across all rows.
        top1pct_rows / top1pct_scaffolds / top1pct_clusters: the same counts for
            the top 1% of the ranked list (at least one row).
        top5pct_rows / top5pct_scaffolds / top5pct_clusters: ditto, top 5%.
        top10_rows / top10_scaffolds / top10_clusters: ditto, top 10 rows —
            the slice a chemist actually orders from.
        largest_cluster_size / largest_cluster_id: the biggest analogue pile.
        largest_scaffold_size / largest_scaffold: the biggest scaffold group.
        single_ring_scaffolds: how many scaffold groups are a bare single ring
            (a defined but weak grouping — see ``scaffolds.py``).
        acyclic_rows: rows with no ring system at all.
        cutoff: the Tanimoto cutoff the cluster IDs came from.
    """

    rows: int = 0
    scaffolds_total: int = 0
    clusters_total: int = 0
    top1pct_rows: int = 0
    top1pct_scaffolds: int = 0
    top1pct_clusters: int = 0
    top5pct_rows: int = 0
    top5pct_scaffolds: int = 0
    top5pct_clusters: int = 0
    top10_rows: int = 0
    top10_scaffolds: int = 0
    top10_clusters: int = 0
    largest_cluster_size: int = 0
    largest_cluster_id: int | None = None
    largest_scaffold_size: int = 0
    largest_scaffold: str | None = None
    single_ring_scaffolds: int = 0
    acyclic_rows: int = 0
    cutoff: float = DEFAULT_TANIMOTO_CUTOFF

    def as_dict(self) -> dict[str, Any]:
        from dataclasses import asdict

        return asdict(self)


def _slice_counts(rows: Sequence[Mapping[str, Any]]) -> tuple[int, int]:
    scaffolds = {
        str(row.get(SCAFFOLD_COLUMN)).strip()
        for row in rows
        if row.get(SCAFFOLD_COLUMN) not in (None, "")
    }
    clusters = {
        str(row.get(CLUSTER_ID_COLUMN)).strip()
        for row in rows
        if row.get(CLUSTER_ID_COLUMN) is not None
        and str(row.get(CLUSTER_ID_COLUMN)).strip().lower() not in {"", "nan"}
    }
    return len(scaffolds), len(clusters)


def _top_fraction(rows: Sequence[Mapping[str, Any]], fraction: float) -> Sequence[Mapping[str, Any]]:
    """The top *fraction* of a ranked list — at least one row, never more than all."""
    if not rows:
        return []
    count = max(1, int(math.ceil(len(rows) * fraction)))
    return rows[: min(count, len(rows))]


def diversity_summary(
    rows: Sequence[Mapping[str, Any]],
    *,
    cutoff: float = DEFAULT_TANIMOTO_CUTOFF,
) -> DiversitySummary:
    """Summarise the chemotype diversity of an already-ranked hit list.

    *rows* must carry the scaffold/cluster columns (``annotate_rows`` or the
    export frame) and be in ranking order: the top-1%/5% figures are read off
    the order given, not recomputed.
    """
    if not rows:
        return DiversitySummary(cutoff=cutoff)

    scaffolds_total, clusters_total = _slice_counts(rows)

    top1 = _top_fraction(rows, 0.01)
    top5 = _top_fraction(rows, 0.05)
    top10 = rows[: min(10, len(rows))]
    top1_scaffolds, top1_clusters = _slice_counts(top1)
    top5_scaffolds, top5_clusters = _slice_counts(top5)
    top10_scaffolds, top10_clusters = _slice_counts(top10)

    cluster_counts: dict[str, int] = {}
    scaffold_counts: dict[str, int] = {}
    acyclic_rows = 0
    for row in rows:
        cluster = row.get(CLUSTER_ID_COLUMN)
        if cluster is not None and str(cluster).strip().lower() not in {"", "nan"}:
            key = str(cluster).strip()
            cluster_counts[key] = cluster_counts.get(key, 0) + 1
        scaffold = row.get(SCAFFOLD_COLUMN)
        if scaffold not in (None, ""):
            text = str(scaffold).strip()
            scaffold_counts[text] = scaffold_counts.get(text, 0) + 1
            if text == ACYCLIC_LABEL:
                acyclic_rows += 1

    largest_cluster_id: int | None = None
    largest_cluster_size = 0
    if cluster_counts:
        key, largest_cluster_size = max(cluster_counts.items(), key=lambda kv: (kv[1], -float(kv[0] or 0)))
        try:
            largest_cluster_id = int(float(key))
        except (TypeError, ValueError):
            largest_cluster_id = None

    largest_scaffold: str | None = None
    largest_scaffold_size = 0
    if scaffold_counts:
        largest_scaffold, largest_scaffold_size = max(scaffold_counts.items(), key=lambda kv: (kv[1], kv[0]))

    single_ring = 0
    for text in scaffold_counts:
        if text == ACYCLIC_LABEL:
            continue
        if assign_scaffold(text).kind == "single_ring":
            single_ring += 1

    return DiversitySummary(
        rows=len(rows),
        scaffolds_total=scaffolds_total,
        clusters_total=clusters_total,
        top1pct_rows=len(top1),
        top1pct_scaffolds=top1_scaffolds,
        top1pct_clusters=top1_clusters,
        top5pct_rows=len(top5),
        top5pct_scaffolds=top5_scaffolds,
        top5pct_clusters=top5_clusters,
        top10_rows=len(top10),
        top10_scaffolds=top10_scaffolds,
        top10_clusters=top10_clusters,
        largest_cluster_size=largest_cluster_size,
        largest_cluster_id=largest_cluster_id,
        largest_scaffold_size=largest_scaffold_size,
        largest_scaffold=largest_scaffold,
        single_ring_scaffolds=single_ring,
        acyclic_rows=acyclic_rows,
        cutoff=cutoff,
    )


#: A top-10 with this many scaffolds or fewer is "really N ideas", and the
#: Results overview says so rather than leaving it to a column.
COLLAPSED_TOP10_SCAFFOLDS = 3


def diversity_note(summary: DiversitySummary) -> str | None:
    """One line for the Results overview, or ``None`` when there is nothing to say.

    Said only when the top of the list really has collapsed: a top-10 covering
    :data:`COLLAPSED_TOP10_SCAFFOLDS` scaffolds or fewer, with more than one row
    per scaffold on average.
    """
    if summary.top10_rows < 4 or summary.top10_scaffolds == 0:
        return None
    if summary.top10_scaffolds > COLLAPSED_TOP10_SCAFFOLDS:
        return None
    if summary.top10_scaffolds >= summary.top10_rows:
        return None
    ideas = summary.top10_scaffolds
    plural = "" if ideas == 1 else "s"
    return (
        f"Your top {summary.top10_rows} is really {ideas} idea{plural}: those rows cover "
        f"{ideas} distinct Murcko scaffold{plural} "
        f"({summary.top10_clusters} fingerprint cluster(s) at Tanimoto {summary.cutoff:g}). "
        "Order from the diverse top-N view, or per scaffold, if you want distinct chemotypes "
        "on the plate. Murcko scaffolds are a structural grouping, not a med-chem series "
        "definition."
    )


def summary_lines(summary: DiversitySummary) -> list[str]:
    """The summary as plain lines, for a CSV comment block or a methods note."""
    if not summary.rows:
        return ["Chemotype diversity: no ranked rows."]
    lines = [
        f"Chemotype diversity over {summary.rows} ranked rows: "
        f"{summary.scaffolds_total} distinct Murcko scaffolds, "
        f"{summary.clusters_total} fingerprint clusters "
        f"(Butina on Morgan r{MORGAN_RADIUS}/{MORGAN_BITS} bits, Tanimoto {summary.cutoff:g}).",
        f"Top 1% ({summary.top1pct_rows} rows): {summary.top1pct_scaffolds} scaffolds, "
        f"{summary.top1pct_clusters} clusters. "
        f"Top 5% ({summary.top5pct_rows} rows): {summary.top5pct_scaffolds} scaffolds, "
        f"{summary.top5pct_clusters} clusters.",
        f"Largest cluster: {summary.largest_cluster_size} of {summary.rows} rows"
        + (f" (cluster {summary.largest_cluster_id})." if summary.largest_cluster_id else "."),
    ]
    if summary.single_ring_scaffolds:
        lines.append(
            f"{summary.single_ring_scaffolds} of the scaffold groups are a single ring — a "
            "defined but weak grouping."
        )
    if summary.acyclic_rows:
        lines.append(
            f"{summary.acyclic_rows} row(s) have no ring system and so no Murcko scaffold; "
            f"they are grouped under '{ACYCLIC_LABEL}'."
        )
    note = diversity_note(summary)
    if note:
        lines.append(note)
    return lines
