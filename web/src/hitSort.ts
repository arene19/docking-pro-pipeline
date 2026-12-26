/**
 * Sorting for the hit table.
 *
 * The point of the whole workstream: a chemist must be able to take the list
 * off raw docking score — which tracks molecular size — and onto a
 * size-normalised column, and back again. So sorting is explicit state rather
 * than something the table does to itself, and `null` means "the order the API
 * sent", which is the engine-aware score order the backend already computes
 * (`sort_export_dataframe`). That order stays the default; the user chooses to
 * leave it, and one click puts them back.
 */
import { SCORE_COLUMN, derivedColumn } from "./derivedColumns";

export type SortDirection = "asc" | "desc";

export interface HitSort {
  column: string;
  direction: SortDirection;
}

/** Columns where a *lower* number is the better compound. */
const LOWER_IS_BETTER = new Set([SCORE_COLUMN, "CNN_Affinity_kcal_mol", "GNINA_Ranking_Score_kcal_mol"]);

/**
 * The direction a first click on *column* should use: best compounds first.
 *
 * Derived columns declare this in the registry; the raw score is lower-is-
 * better; everything else is a plain A→Z / small-to-large ascending sort.
 */
export function bestFirstDirection(column: string): SortDirection {
  const derived = derivedColumn(column);
  if (derived?.sort === "higher_is_better") return "desc";
  if (derived?.sort === "lower_is_better") return "asc";
  if (LOWER_IS_BETTER.has(column)) return "asc";
  return "asc";
}

/**
 * The sort state after clicking *column*.
 *
 * First click sorts best-first; clicking the active column again reverses it;
 * a third click clears the sort and restores the API's own order, so the
 * default is always one click away.
 */
export function nextSort(current: HitSort | null, column: string): HitSort | null {
  if (!current || current.column !== column) {
    return { column, direction: bestFirstDirection(column) };
  }
  if (current.direction === bestFirstDirection(column)) {
    return { column, direction: current.direction === "asc" ? "desc" : "asc" };
  }
  return null;
}

function numberOf(value: unknown): number | null {
  if (value == null || typeof value === "boolean") return null;
  if (typeof value === "string") {
    const text = value.trim();
    if (!text) return null;
    const parsed = Number(text);
    return Number.isFinite(parsed) ? parsed : null;
  }
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

/**
 * Sort a copy of *rows*; `null` sort returns them untouched.
 *
 * Blank cells always sort last, in either direction: a compound with no ligand
 * efficiency must never appear to top the efficiency ranking.
 */
export function sortHitRows(
  rows: Record<string, unknown>[],
  sort: HitSort | null,
): Record<string, unknown>[] {
  if (!sort) return rows;
  const sign = sort.direction === "asc" ? 1 : -1;
  return [...rows].sort((a, b) => {
    const av = a[sort.column];
    const bv = b[sort.column];
    const an = numberOf(av);
    const bn = numberOf(bv);
    if (an != null && bn != null) return (an - bn) * sign;
    if (an != null) return -1;
    if (bn != null) return 1;
    const as = av == null ? "" : String(av);
    const bs = bv == null ? "" : String(bv);
    if (!as && !bs) return 0;
    if (!as) return 1;
    if (!bs) return -1;
    return as.localeCompare(bs) * sign;
  });
}
