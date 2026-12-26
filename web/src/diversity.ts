/**
 * Chemotype diversity of the hit list on screen.
 *
 * The backend computes the Murcko scaffold and the fingerprint cluster for
 * every exported row (`src/docking_pro/chemistry/scaffolds.py` and
 * `.../diversity.py`); this module answers the questions a chemist asks of
 * those two columns — how many distinct ideas is my top 10, which rows would a
 * diverse top-N give me — without a round trip, the way `sizeBias.ts` mirrors
 * the score/size correlation.
 *
 * `diversitySummary` and `diverseTopN` mirror `diversity_summary` and
 * `diverse_top_n` in `src/docking_pro/chemistry/diversity.py`: same grouping,
 * same tie-breaks, same "rows already in ranking order" contract, so the
 * figures on screen match the ones in the CSV comment header.
 *
 * Pure functions, no React: the arithmetic is what the tests pin down.
 */

export const SCAFFOLD_COLUMN = "Murcko_Scaffold";
export const CLUSTER_ID_COLUMN = "Scaffold_Cluster_ID";
export const CLUSTER_SIZE_COLUMN = "Cluster_Size";
export const TANIMOTO_REFERENCE_COLUMN = "Tanimoto_To_Reference";

/** The label the backend gives a ligand with no ring system at all. */
export const ACYCLIC_LABEL = "ACYCLIC (no ring system)";

/** Default Tanimoto cutoff behind the cluster IDs (a convention, not a threshold). */
export const DEFAULT_TANIMOTO_CUTOFF = 0.6;

/** A top-10 with this many scaffolds or fewer is "really N ideas". */
export const COLLAPSED_TOP10_SCAFFOLDS = 3;

export type GroupBy = "scaffold" | "cluster";

export type HitRow = Record<string, unknown>;

export interface DiversitySummary {
  rows: number;
  scaffoldsTotal: number;
  clustersTotal: number;
  top1pctRows: number;
  top1pctScaffolds: number;
  top1pctClusters: number;
  top5pctRows: number;
  top5pctScaffolds: number;
  top5pctClusters: number;
  top10Rows: number;
  top10Scaffolds: number;
  top10Clusters: number;
  largestClusterSize: number;
  largestClusterId: string | null;
  largestScaffoldSize: number;
  largestScaffold: string | null;
  acyclicRows: number;
  /** Rows carrying neither a scaffold nor a cluster (SMILES unreadable). */
  ungroupedRows: number;
  /** True when the columns are absent altogether — nothing to show, not "0 ideas". */
  unavailable: boolean;
  /** The "your top 10 is really N ideas" line, or null when it has not collapsed. */
  note: string | null;
}

function text(value: unknown): string {
  if (value == null) return "";
  const out = String(value).trim();
  return out.toLowerCase() === "nan" ? "" : out;
}

/** The grouping key for one row, or null when the row carries no group. */
export function groupKey(row: HitRow, groupBy: GroupBy): string | null {
  if (groupBy === "scaffold") {
    const scaffold = text(row[SCAFFOLD_COLUMN]);
    return scaffold || null;
  }
  const cluster = text(row[CLUSTER_ID_COLUMN]);
  return cluster ? `cluster:${cluster}` : null;
}

function distinct(rows: HitRow[], column: string): number {
  const seen = new Set<string>();
  for (const row of rows) {
    const value = text(row[column]);
    if (value) seen.add(value);
  }
  return seen.size;
}

/** The top `fraction` of a ranked list — at least one row, never more than all. */
function topFraction(rows: HitRow[], fraction: number): HitRow[] {
  if (!rows.length) return [];
  const count = Math.max(1, Math.ceil(rows.length * fraction));
  return rows.slice(0, Math.min(count, rows.length));
}

function counts(rows: HitRow[], column: string): Map<string, number> {
  const out = new Map<string, number>();
  for (const row of rows) {
    const value = text(row[column]);
    if (!value) continue;
    out.set(value, (out.get(value) ?? 0) + 1);
  }
  return out;
}

/**
 * Summarise the chemotype diversity of an already-ranked hit list.
 *
 * `rows` must be in the order the user is looking at: the top-1%/5%/10 figures
 * are read off that order, not recomputed.
 */
export function diversitySummary(
  rows: HitRow[],
  cutoff = DEFAULT_TANIMOTO_CUTOFF,
): DiversitySummary {
  const empty: DiversitySummary = {
    rows: rows.length,
    scaffoldsTotal: 0,
    clustersTotal: 0,
    top1pctRows: 0,
    top1pctScaffolds: 0,
    top1pctClusters: 0,
    top5pctRows: 0,
    top5pctScaffolds: 0,
    top5pctClusters: 0,
    top10Rows: 0,
    top10Scaffolds: 0,
    top10Clusters: 0,
    largestClusterSize: 0,
    largestClusterId: null,
    largestScaffoldSize: 0,
    largestScaffold: null,
    acyclicRows: 0,
    ungroupedRows: 0,
    unavailable: true,
    note: null,
  };
  if (!rows.length) return empty;

  const scaffoldCounts = counts(rows, SCAFFOLD_COLUMN);
  const clusterCounts = counts(rows, CLUSTER_ID_COLUMN);
  if (scaffoldCounts.size === 0 && clusterCounts.size === 0) return empty;

  const top1 = topFraction(rows, 0.01);
  const top5 = topFraction(rows, 0.05);
  const top10 = rows.slice(0, Math.min(10, rows.length));

  let largestScaffold: string | null = null;
  let largestScaffoldSize = 0;
  for (const [scaffold, n] of [...scaffoldCounts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))) {
    largestScaffold = scaffold;
    largestScaffoldSize = n;
    break;
  }
  let largestClusterId: string | null = null;
  let largestClusterSize = 0;
  for (const [cluster, n] of [...clusterCounts].sort(
    (a, b) => b[1] - a[1] || Number(a[0]) - Number(b[0]),
  )) {
    largestClusterId = cluster;
    largestClusterSize = n;
    break;
  }

  let ungroupedRows = 0;
  for (const row of rows) {
    if (!text(row[SCAFFOLD_COLUMN]) && !text(row[CLUSTER_ID_COLUMN])) ungroupedRows += 1;
  }

  const summary: DiversitySummary = {
    rows: rows.length,
    scaffoldsTotal: scaffoldCounts.size,
    clustersTotal: clusterCounts.size,
    top1pctRows: top1.length,
    top1pctScaffolds: distinct(top1, SCAFFOLD_COLUMN),
    top1pctClusters: distinct(top1, CLUSTER_ID_COLUMN),
    top5pctRows: top5.length,
    top5pctScaffolds: distinct(top5, SCAFFOLD_COLUMN),
    top5pctClusters: distinct(top5, CLUSTER_ID_COLUMN),
    top10Rows: top10.length,
    top10Scaffolds: distinct(top10, SCAFFOLD_COLUMN),
    top10Clusters: distinct(top10, CLUSTER_ID_COLUMN),
    largestClusterSize,
    largestClusterId,
    largestScaffoldSize,
    largestScaffold,
    acyclicRows: scaffoldCounts.get(ACYCLIC_LABEL) ?? 0,
    ungroupedRows,
    unavailable: false,
    note: null,
  };
  return { ...summary, note: diversityNote(summary, cutoff) };
}

/**
 * "Your top 10 is really 2 ideas", or null when the top of the list has not
 * collapsed. Mirrors `diversity_note` in the Python module, thresholds included.
 */
export function diversityNote(
  summary: DiversitySummary,
  cutoff = DEFAULT_TANIMOTO_CUTOFF,
): string | null {
  if (summary.top10Rows < 4 || summary.top10Scaffolds === 0) return null;
  if (summary.top10Scaffolds > COLLAPSED_TOP10_SCAFFOLDS) return null;
  if (summary.top10Scaffolds >= summary.top10Rows) return null;
  const ideas = summary.top10Scaffolds;
  const plural = ideas === 1 ? "" : "s";
  return (
    `Your top ${summary.top10Rows} is really ${ideas} idea${plural}: those rows cover ` +
    `${ideas} distinct Murcko scaffold${plural} (${summary.top10Clusters} fingerprint ` +
    `cluster(s) at Tanimoto ${cutoff}). Order from the diverse top-N view, or per scaffold, ` +
    `if you want distinct chemotypes on the plate. Murcko scaffolds are a structural ` +
    `grouping, not a med-chem series definition.`
  );
}

/**
 * The first `n` rows, taking at most `perGroup` from each group first.
 *
 * Never re-ranks — the caller's order is preserved inside each group — so the
 * diverse top-5 of a list of twenty analogues plus three other chemotypes is
 * those three chemotypes plus the two best analogues. A shortfall (every group
 * exhausted, or `perGroup` reached) is filled from the remaining rows in rank
 * order: a diverse view thins the top of a list, it does not shorten it.
 *
 * Mirrors `diverse_top_n` in `src/docking_pro/chemistry/diversity.py`.
 */
export function diverseTopN(
  rows: HitRow[],
  n: number,
  { groupBy = "cluster", perGroup = 1 }: { groupBy?: GroupBy; perGroup?: number } = {},
): HitRow[] {
  const limit = Math.max(0, Math.floor(n));
  if (!limit || !rows.length) return [];
  const passes = Math.max(1, Math.floor(perGroup));

  const buckets = new Map<string, HitRow[]>();
  for (const row of rows) {
    const key = groupKey(row, groupBy);
    if (key == null) continue;
    const bucket = buckets.get(key);
    if (bucket) bucket.push(row);
    else buckets.set(key, [row]);
  }

  const selected: HitRow[] = [];
  const picked = new Set<HitRow>();
  for (let depth = 0; depth < passes; depth++) {
    for (const members of buckets.values()) {
      if (depth < members.length) {
        const row = members[depth];
        selected.push(row);
        picked.add(row);
        if (selected.length >= limit) return selected;
      }
    }
  }
  for (const row of rows) {
    if (selected.length >= limit) break;
    if (!picked.has(row)) {
      selected.push(row);
      picked.add(row);
    }
  }
  return selected;
}

/**
 * How the Hits table is showing the ranked list: every row, or a diverse top-N.
 *
 * Held by the Results page so the table, the controls and the detail drawer all
 * read one state. "off" is the default: a chemist who has not asked for a lens
 * sees the ranking the backend produced.
 */
export interface DiversityView {
  mode: "off" | "diverse";
  groupBy: GroupBy;
  perGroup: number;
  topN: number;
}

export const DEFAULT_DIVERSITY_VIEW: DiversityView = {
  mode: "off",
  groupBy: "cluster",
  perGroup: 1,
  topN: 25,
};

/** Apply a {@link DiversityView} to ranked rows; "off" returns them unchanged. */
export function applyDiversityView(rows: HitRow[], view: DiversityView): HitRow[] {
  if (view.mode === "off") return rows;
  return diverseTopN(rows, view.topN, { groupBy: view.groupBy, perGroup: view.perGroup });
}

/** Rows grouped for display: biggest group first, ranking order kept inside each. */
export function groupRows(
  rows: HitRow[],
  groupBy: GroupBy,
): { key: string; label: string; rows: HitRow[] }[] {
  const buckets = new Map<string, HitRow[]>();
  const ungrouped: HitRow[] = [];
  for (const row of rows) {
    const key = groupKey(row, groupBy);
    if (key == null) {
      ungrouped.push(row);
      continue;
    }
    const bucket = buckets.get(key);
    if (bucket) bucket.push(row);
    else buckets.set(key, [row]);
  }
  const groups = [...buckets.entries()]
    .map(([key, groupRowsList]) => ({
      key,
      label:
        groupBy === "scaffold"
          ? key
          : `Cluster ${key.replace(/^cluster:/, "")} — ${
              text(groupRowsList[0]?.[SCAFFOLD_COLUMN]) || "scaffold unknown"
            }`,
      rows: groupRowsList,
    }))
    .sort((a, b) => b.rows.length - a.rows.length || a.key.localeCompare(b.key));
  if (ungrouped.length) {
    groups.push({ key: "__ungrouped__", label: "No scaffold (SMILES unreadable)", rows: ungrouped });
  }
  return groups;
}
