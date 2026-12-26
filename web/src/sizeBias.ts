/**
 * The heavy-atom bias in raw docking scores, measured for the loaded run.
 *
 * A Vina score grows more negative as a ligand grows, so the top of a list
 * sorted on `Docking_Score_kcal_mol` is largely the list's largest compounds.
 * This module measures that for the rows on screen so the Results page can
 * *show* the bias (a score-vs-heavy-atom scatter with a fitted trend) rather
 * than only correcting for it behind a new column.
 *
 * Pure functions, no React: the arithmetic is what the tests pin down.
 * `score_size_correlation` in `src/docking_pro/export/derived_columns.py`
 * computes the same Pearson r over the same two columns, with the same
 * engine restriction, so the number on screen matches the one in the PDF.
 */

import { HEAVY_ATOM_COLUMN, SCORE_COLUMN, SCORING_ENGINE_COLUMN } from "./derivedColumns";

/** Engines whose primary score is an AutoDock-style kcal/mol docking score. */
const KCAL_SCORE_ENGINES = new Set(["", "vina", "vinardo"]);

export interface BiasPoint {
  heavyAtoms: number;
  score: number;
  ligand: string;
  target: string;
  engine: string;
}

export interface SizeBias {
  points: BiasPoint[];
  /** Pearson r between heavy-atom count and docking score, or null. */
  r: number | null;
  n: number;
  /** Least-squares fit of score on heavy-atom count, or null when undefined. */
  trend: { slope: number; intercept: number } | null;
  /** True when the score order is substantially a size order (r <= -0.5). */
  strong: boolean;
  /** Run-level note, or null when there is nothing to say. */
  note: string | null;
}

function toNumber(value: unknown): number | null {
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

function engineOf(row: Record<string, unknown>): string {
  const raw = row[SCORING_ENGINE_COLUMN];
  if (raw == null) return "";
  const text = String(raw).trim().toLowerCase();
  return text === "nan" ? "" : text;
}

/** Pearson correlation coefficient, or null when either variable has no spread. */
export function pearson(xs: number[], ys: number[]): number | null {
  const n = Math.min(xs.length, ys.length);
  if (n < 3) return null;
  let meanX = 0;
  let meanY = 0;
  for (let i = 0; i < n; i++) {
    meanX += xs[i];
    meanY += ys[i];
  }
  meanX /= n;
  meanY /= n;
  let sxy = 0;
  let sxx = 0;
  let syy = 0;
  for (let i = 0; i < n; i++) {
    const dx = xs[i] - meanX;
    const dy = ys[i] - meanY;
    sxy += dx * dy;
    sxx += dx * dx;
    syy += dy * dy;
  }
  if (sxx <= 0 || syy <= 0) return null;
  return sxy / Math.sqrt(sxx * syy);
}

/** Least-squares line of y on x, or null when x has no spread. */
export function leastSquares(
  xs: number[],
  ys: number[],
): { slope: number; intercept: number } | null {
  const n = Math.min(xs.length, ys.length);
  if (n < 2) return null;
  let meanX = 0;
  let meanY = 0;
  for (let i = 0; i < n; i++) {
    meanX += xs[i];
    meanY += ys[i];
  }
  meanX /= n;
  meanY /= n;
  let sxy = 0;
  let sxx = 0;
  for (let i = 0; i < n; i++) {
    sxy += (xs[i] - meanX) * (ys[i] - meanY);
    sxx += (xs[i] - meanX) ** 2;
  }
  if (sxx <= 0) return null;
  const slope = sxy / sxx;
  return { slope, intercept: meanY - slope * meanX };
}

/** r at or below this counts as "the score order is a size order". */
export const STRONG_BIAS_R = -0.5;

/**
 * Measure the score/size relationship for the rows currently loaded.
 *
 * Only rows from a kcal/mol engine that carry both a score and a heavy-atom
 * count are used: mixing a GNINA CNN affinity into the same fit would make the
 * correlation meaningless.
 */
export function scoreSizeBias(rows: Record<string, unknown>[]): SizeBias {
  const points: BiasPoint[] = [];
  for (const row of rows) {
    const engine = engineOf(row);
    if (!KCAL_SCORE_ENGINES.has(engine)) continue;
    const score = toNumber(row[SCORE_COLUMN]);
    const heavyAtoms = toNumber(row[HEAVY_ATOM_COLUMN]);
    if (score == null || heavyAtoms == null) continue;
    points.push({
      heavyAtoms,
      score,
      engine,
      ligand: String(row.Ligand_ID ?? ""),
      target: String(row.Target ?? ""),
    });
  }
  const xs = points.map((p) => p.heavyAtoms);
  const ys = points.map((p) => p.score);
  const r = pearson(xs, ys);
  const trend = r == null ? null : leastSquares(xs, ys);
  const strong = r != null && r <= STRONG_BIAS_R;
  const note = strong
    ? `Docking score tracks molecular size in this run (Pearson r = ${r.toFixed(2)} between ` +
      `score and heavy-atom count, n = ${points.length}). The top of a list sorted on raw ` +
      `score is largely the largest compounds — sort by ligand efficiency as well before ` +
      `choosing what to make.`
    : null;
  return { points, r, n: points.length, trend, strong, note };
}
