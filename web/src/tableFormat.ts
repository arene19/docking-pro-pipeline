/**
 * Cell and header formatting shared by the Results tables.
 *
 * Lifted out of `pages/ResultsPage.tsx` when the hit table became a component
 * of its own (`components/HitsTable.tsx`) so both render a cell the same way.
 */
import { derivedColumn } from "./derivedColumns";

/** Hit-table header text; the score column is a docking score, not a binding affinity. */
export function columnLabel(c: string): string {
  if (c === "Docking_Score_kcal_mol") return "Docking score (kcal/mol)";
  const derived = derivedColumn(c);
  if (derived) return derived.units ? `${derived.label} [${derived.units}]` : derived.label;
  return c.replace(/_/g, " ");
}

/**
 * The caption a column must carry, or "" when it needs none.
 *
 * Derived columns are computed from a docking score, so their caption is not
 * decoration: it is the difference between a reader taking "LE" as this app's
 * size-normalised score and taking it as an assay-derived ligand efficiency.
 */
export function columnCaption(c: string): string {
  return derivedColumn(c)?.caption ?? "";
}

export function cell(v: unknown): string {
  if (v == null || v === "") return "—";
  if (typeof v === "number") return Number.isFinite(v) ? String(v) : "—";
  return String(v);
}

export function bandClass(band: unknown): string {
  const b = String(band || "").toLowerCase();
  if (b.includes("strong")) return "band-strong";
  if (b.includes("medium")) return "band-medium";
  if (b.includes("weak")) return "band-weak";
  return "";
}
