/**
 * The diverse top-N control, and the hit list grouped by chemotype.
 *
 * Two views of the same two columns:
 *
 * * **Diverse top-N** thins the table above it to at most N rows per scaffold
 *   or per cluster. It never re-ranks — the order inside each group is the
 *   order the user chose — so turning it on moves distinct chemotypes up the
 *   list rather than inventing a new score.
 * * **Grouped** lists the chemotypes themselves, biggest pile first, with the
 *   best-scoring member of each: the answer to "what are my actual options".
 *
 * Deliberately a separate component from `HitsTable`: the table is the ranked
 * list, and diversity is a lens over it, not a column in it.
 */
import { Tip } from "../Tip";
import { cell } from "../tableFormat";
import {
  type DiversityView,
  type GroupBy,
  type HitRow,
  CLUSTER_ID_COLUMN,
  SCAFFOLD_COLUMN,
  TANIMOTO_REFERENCE_COLUMN,
  diversitySummary,
  groupRows,
} from "../diversity";

const SCORE_COLUMN = "Docking_Score_kcal_mol";

export function DiverseHitsPanel({
  rows,
  view,
  onViewChange,
  shownCount,
}: {
  /** The filtered hit rows, in ranking order, before diversity is applied. */
  rows: HitRow[];
  view: DiversityView;
  onViewChange: (next: DiversityView) => void;
  /** How many rows the table is showing once the view is applied. */
  shownCount: number;
}) {
  const summary = diversitySummary(rows);
  const groups = groupRows(rows, view.groupBy);

  if (summary.unavailable) {
    return (
      <div className="card">
        <h3>
          Chemotype diversity{" "}
          <Tip text="Needs the Murcko_Scaffold / Scaffold_Cluster_ID columns, which are computed from the exported SMILES." />
        </h3>
        <p className="muted" style={{ margin: 0 }}>
          These rows carry no scaffold or cluster columns yet, so there is nothing to group by.
        </p>
      </div>
    );
  }

  return (
    <div className="card">
      <h3>
        Chemotype diversity{" "}
        <Tip text="Murcko scaffolds and Butina fingerprint clusters are structural groupings, not med-chem series definitions. The Tanimoto cutoff behind the clusters is a convention." />
      </h3>
      <p className="muted" style={{ marginTop: 0 }}>
        {rows.length} filtered row(s): {summary.scaffoldsTotal} distinct scaffold(s),{" "}
        {summary.clustersTotal} cluster(s). Largest cluster holds {summary.largestClusterSize} of
        them.
      </p>
      {summary.note && (
        <div className="warn-banner" data-testid="diverse-hits-note">
          {summary.note}
        </div>
      )}
      <div className="row" style={{ flexWrap: "wrap", alignItems: "flex-end" }}>
        <label>
          Group by
          <select
            value={view.groupBy}
            onChange={(e) => onViewChange({ ...view, groupBy: e.target.value as GroupBy })}
          >
            <option value="cluster">Fingerprint cluster</option>
            <option value="scaffold">Murcko scaffold</option>
          </select>
        </label>
        <label>
          Table shows
          <select
            value={view.mode}
            onChange={(e) =>
              onViewChange({ ...view, mode: e.target.value as DiversityView["mode"] })
            }
          >
            <option value="off">Every ranked row</option>
            <option value="diverse">Diverse top-N (N per group)</option>
          </select>
        </label>
        <label>
          Rows per group
          <select
            value={view.perGroup}
            onChange={(e) => onViewChange({ ...view, perGroup: Number(e.target.value) })}
            disabled={view.mode === "off"}
          >
            {[1, 2, 3, 5].map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
        </label>
        <label>
          Diverse top-N
          <select
            value={view.topN}
            onChange={(e) => onViewChange({ ...view, topN: Number(e.target.value) })}
            disabled={view.mode === "off"}
          >
            {[5, 10, 25, 50, 100].map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
        </label>
      </div>
      <p className="muted" style={{ marginBottom: "0.5rem" }} data-testid="diverse-hits-state">
        {view.mode === "diverse"
          ? `Table thinned to ${shownCount} row(s): at most ${view.perGroup} per ${
              view.groupBy === "scaffold" ? "scaffold" : "cluster"
            }, capped at ${view.topN}. Nothing is re-ranked — rows keep the order you sorted them in.`
          : `Table shows all ${shownCount} filtered row(s), ranked as sorted.`}
      </p>

      <details>
        <summary>
          Chemotypes in this list ({groups.length} group{groups.length === 1 ? "" : "s"})
        </summary>
        <div style={{ overflowX: "auto", marginTop: "0.5rem" }}>
          <table>
            <thead>
              <tr>
                <th scope="col">Group</th>
                <th scope="col">Rows</th>
                <th scope="col">Best in group</th>
                <th scope="col">Best score</th>
                <th scope="col" title="Tanimoto to the target's reference / co-crystal ligand">
                  Tc ref
                </th>
              </tr>
            </thead>
            <tbody>
              {groups.map((group) => {
                const best = group.rows[0];
                return (
                  <tr key={group.key}>
                    <td style={{ maxWidth: "22rem", wordBreak: "break-all" }}>
                      {group.label}
                      {view.groupBy === "cluster" && (
                        <div className="muted" style={{ fontSize: "0.78rem" }}>
                          {String(best?.[SCAFFOLD_COLUMN] ?? "")}
                        </div>
                      )}
                      {view.groupBy === "scaffold" && best?.[CLUSTER_ID_COLUMN] != null && (
                        <div className="muted" style={{ fontSize: "0.78rem" }}>
                          cluster {String(best[CLUSTER_ID_COLUMN])}
                        </div>
                      )}
                    </td>
                    <td>{group.rows.length}</td>
                    <td>{String(best?.Ligand_ID ?? "")}</td>
                    <td>{cell(best?.[SCORE_COLUMN])}</td>
                    <td>{cell(best?.[TANIMOTO_REFERENCE_COLUMN])}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </details>
    </div>
  );
}
