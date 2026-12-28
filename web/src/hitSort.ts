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
import {
  LIGAND_EFFICIENCY_COLUMN,
  SCORE_COLUMN,
  SCORE_DERIVED_PREFIX,
  derivedColumn,
} from "./derivedColumns";
import { efficiencyScales } from "./sizeBias";

export type SortDirection = "asc" | "desc";

export interface HitSort {
  column: string;
  direction: SortDirection;
}

/** Columns where a *lower* number is the better compound. */
const LOWER_IS_BETTER = new Set([SCORE_COLUMN]);

/**
 * Columns where a *higher* number is the better compound.
 *
 * Both of these carry GNINA's CNN affinity, a predicted pK. They were in
 * `LOWER_IS_BETTER` until the columns were renamed off `_kcal_mol`, which is
 * where the wrong unit had put them: the set read as a deliberate declaration
 * that a bigger pK is a worse compound. Not reachable from the table today —
 * `ResultsPage`'s `hitColumns` is a fixed preferred list and neither column is
 * in it, so no header for either is ever drawn — but a latent wrong answer that
 * reads as considered is worse than an absent one, and whoever adds the column
 * to that list would have inherited a backwards first click.
 *
 * The Python side was never wrong: `_export_rank_key` negates CNN-ranked rows
 * before sorting, so the exported row order is correct.
 *
 * **Deleting these two entries is not the same fix as moving them.**
 * `bestFirstDirection` ends in `return "asc"`, so a column in no set at all gets
 * the same ascending first click the wrong `LOWER_IS_BETTER` membership gave it.
 * Removal would take away the sentence that made the error visible and leave the
 * behaviour exactly as it was. The direction has to be stated, not merely
 * un-stated.
 */
const HIGHER_IS_BETTER = new Set(["CNN_Affinity_pK", "GNINA_Ranking_Score_pK"]);

/**
 * The order the hit table opens in, given this run's measured size bias.
 *
 * `null` is the API's own engine-aware score order. When a run's own scores
 * track molecular size (Pearson r <= -0.5 between score and heavy-atom count)
 * the table opens on ligand efficiency instead: the order a chemist reads is
 * the order they act on, and a banner offering a better order is easy to
 * ignore. It is a measurement of this run, not a blanket preference - where
 * score does not track size, nothing changes - and one click puts the score
 * order back.
 *
 * The *export* order is deliberately untouched by this. `sort_export_dataframe`
 * still ranks on raw score, because that order is a shipped contract (the PDF's
 * top-25, the medchem pack's top-N, the API's first page) and because the same
 * function also decides which pose represents a compound in hit counting and
 * which compounds reach PLIP analysis. Changing a screen default is reversible;
 * changing those is not.
 */
export function initialHitSort(strongSizeBias: boolean): HitSort | null {
  if (!strongSizeBias) return null;
  return {
    column: LIGAND_EFFICIENCY_COLUMN,
    direction: bestFirstDirection(LIGAND_EFFICIENCY_COLUMN),
  };
}

/** Columns whose values are only comparable within one scoring function. */
const SCALE_LABELS: Record<string, string> = { vina: "Vina", vinardo: "Vinardo" };

/**
 * A warning when the active sort ranks values from two different score scales.
 *
 * The backend sorts *within* each engine group when a frame holds more than
 * one; this table sorts client-side across whatever rows are loaded, so nothing
 * else stops a chemist sorting a mixed Vina/Vinardo run by ligand efficiency and
 * reading the top of it as a ranking. The captions say those values are not
 * comparable, so the table has to say it at the moment it happens. The sort is
 * not blocked - comparing within a group is still legitimate - but it is never
 * silent.
 */
export function crossScaleWarning(
  rows: Record<string, unknown>[],
  sort: HitSort | null,
): string | null {
  if (!sort) return null;
  const derived = derivedColumn(sort.column);
  // Scale-dependence is read off the `Score_Derived_` prefix, not off the sort
  // direction: a column computed from the score inherits the score's scale,
  // while a derived column that is not (a pose RMSD, a scaffold id) is
  // engine-independent and must not raise this warning however it sorts.
  const scaleSensitive =
    sort.column === SCORE_COLUMN || sort.column.startsWith(SCORE_DERIVED_PREFIX);
  if (!scaleSensitive) return null;
  const scales = efficiencyScales(rows);
  if (scales.length < 2) return null;
  const names = scales.map((s) => SCALE_LABELS[s] ?? s).join(" and ");
  const what = derived ? derived.label : "docking score";
  return (
    `These rows were scored by ${names}, which sit on different scales. ` +
    `Sorting them together by ${what} ranks values that are not comparable — ` +
    `the Efficiency_Basis column gives each row's basis.`
  );
}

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
  if (HIGHER_IS_BETTER.has(column)) return "desc";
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
