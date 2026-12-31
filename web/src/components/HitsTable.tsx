/**
 * The ranked hit list.
 *
 * Extracted from `pages/ResultsPage.tsx` so that every column — the derived
 * efficiency columns above all — is sortable, and so that a test can click a
 * header and assert the order that comes back.
 *
 * The order is given by the caller: `initialHitSort` opens a size-biased run on
 * ligand efficiency, a third click on any header restores the API's own
 * engine-aware score order, and the export order is never changed from here.
 * When the loaded rows span more than one score scale, an efficiency sort over
 * them is warned about rather than blocked.
 */
import { bandClass, cell, columnCaption, columnLabel } from "../tableFormat";
import { type HitSort, crossScaleWarning, nextSort, sortHitRows } from "../hitSort";
import { derivedColumn } from "../derivedColumns";

function indicator(sort: HitSort | null, column: string): string {
  if (!sort || sort.column !== column) return "";
  return sort.direction === "asc" ? " ▲" : " ▼";
}

function ariaSort(sort: HitSort | null, column: string): "ascending" | "descending" | "none" {
  if (!sort || sort.column !== column) return "none";
  return sort.direction === "asc" ? "ascending" : "descending";
}

export function HitsTable({
  rows,
  columns,
  sort,
  onSortChange,
  selectedKey,
  onSelect,
  emptyText,
}: {
  rows: Record<string, unknown>[];
  columns: string[];
  sort: HitSort | null;
  onSortChange: (next: HitSort | null) => void;
  selectedKey: string | null;
  onSelect: (key: string) => void;
  emptyText: string;
}) {
  const ordered = sortHitRows(rows, sort);
  const crossScale = crossScaleWarning(rows, sort);
  return (
    <div style={{ overflowX: "auto", marginTop: "0.75rem" }}>
      <table>
        <thead>
          <tr>
            {columns.map((c) => {
              const caption = columnCaption(c);
              const derived = derivedColumn(c);
              return (
                <th key={c} aria-sort={ariaSort(sort, c)} scope="col">
                  <button
                    type="button"
                    className="linkish"
                    onClick={() => onSortChange(nextSort(sort, c, rows))}
                    title={
                      caption
                        ? `${caption}\n\nClick to sort; click again to reverse; a third click restores the score order.`
                        : "Click to sort; click again to reverse; a third click restores the score order."
                    }
                  >
                    {columnLabel(c)}
                    {derived ? " *" : ""}
                    {indicator(sort, c)}
                  </button>
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {ordered.map((r, i) => {
            const lig = String(r.Ligand_ID || r.ligand_id || r.Ligand || "");
            const target = String(r.Target || r.target || "");
            const key = `${lig}@@${target}`;
            return (
              <tr
                key={`${key}@@${i}`}
                className={selectedKey === key ? "row-selected" : undefined}
                style={{ cursor: "pointer" }}
                onClick={() => onSelect(key)}
              >
                {columns.map((c) => (
                  <td key={c} className={c.includes("Band") ? bandClass(r[c]) : undefined}>
                    {cell(r[c])}
                  </td>
                ))}
              </tr>
            );
          })}
          {!ordered.length && (
            <tr>
              <td colSpan={Math.max(columns.length, 1)} className="muted">
                {emptyText}
              </td>
            </tr>
          )}
        </tbody>
      </table>
      {crossScale && (
        <p className="warn-banner" data-testid="hits-cross-scale-warning" style={{ marginTop: "0.5rem" }}>
          {crossScale}
        </p>
      )}
      {columns.some((c) => derivedColumn(c)) && (
        <p className="muted" style={{ marginTop: "0.5rem" }}>
          * Computed from the docking score, not measured. Hover a starred header for what it means;
          the same captions ship in the CSV, Excel and PDF exports.
        </p>
      )}
    </div>
  );
}
