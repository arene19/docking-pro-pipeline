/**
 * "Your top 50 is really 3 ideas" — the one number this feature exists for.
 *
 * A ranked list sorted on a docking score routinely puts twenty analogues of
 * one chemotype at the top. The columns say so row by row; this card says it
 * in one sentence, on the Results overview, before a chemist has started
 * picking compounds to order.
 *
 * It also carries the cluster-aware export: the CSV a purchasing list is built
 * from, already thinned to distinct chemotypes (Pro+).
 */
import { useState } from "react";
import { Tip } from "../Tip";
import { api } from "../api";
import { finishDownload, type DownloadOutcome } from "../download";
import {
  DEFAULT_TANIMOTO_CUTOFF,
  diversitySummary,
  type GroupBy,
  type HitRow,
} from "../diversity";

/** One figure and what it counts. Plain markup: the app ships no stat-tile class. */
function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div title={hint} style={{ minWidth: "7.5rem", marginRight: "1.25rem" }}>
      <div style={{ fontSize: "1.45rem", fontWeight: 600, lineHeight: 1.1 }}>{value}</div>
      <div className="muted" style={{ fontSize: "0.8rem" }}>
        {label}
      </div>
    </div>
  );
}

export function ScaffoldDiversityCard({
  rows,
  stationId,
  viewScope,
  selectedRunId,
  diverseExportEnabled,
  upgradeUrl,
  onShowDiverseHits,
}: {
  /** The loaded export rows, in the order the results page ranks them. */
  rows: HitRow[];
  stationId: string;
  viewScope: string;
  selectedRunId: string;
  /** Pro+ gate for the cluster-aware CSV; the summary itself is every tier. */
  diverseExportEnabled: boolean;
  upgradeUrl: string;
  /** Takes the user to the diverse top-N view on the Hits tab. */
  onShowDiverseHits?: () => void;
}) {
  const summary = diversitySummary(rows);
  const [groupBy, setGroupBy] = useState<GroupBy>("cluster");
  const [perGroup, setPerGroup] = useState(1);
  const [topN, setTopN] = useState(50);
  const [busy, setBusy] = useState(false);
  const [outcome, setOutcome] = useState<DownloadOutcome | null>(null);
  const [error, setError] = useState<string | null>(null);

  if (summary.unavailable) {
    return (
      <div className="card">
        <h3>
          Chemotype diversity{" "}
          <Tip text="How many distinct scaffolds and fingerprint clusters your hit list actually contains." />
        </h3>
        <p className="muted" style={{ margin: 0 }}>
          No scaffold or cluster columns on these rows yet. They are computed from the exported
          SMILES, so they appear once a run has produced hits with structures.
        </p>
      </div>
    );
  }

  async function downloadDiverse() {
    setBusy(true);
    setError(null);
    setOutcome(null);
    try {
      const res = await api.downloadReportCsv(
        stationId,
        viewScope,
        viewScope === "selected" ? selectedRunId || null : null,
        { mode: groupBy === "scaffold" ? "per_scaffold" : "per_cluster", perGroup, topN },
      );
      setOutcome(finishDownload(res, "this scope has no result rows."));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card">
      <h3>
        Chemotype diversity{" "}
        <Tip text="Murcko scaffolds group rows by their ring systems; clusters group them by Morgan fingerprint similarity. Both are structural groupings, not med-chem series." />
      </h3>
      <div className="row" style={{ flexWrap: "wrap", alignItems: "flex-start" }}>
        <Stat
          label={`scaffolds in ${summary.rows} rows`}
          value={String(summary.scaffoldsTotal)}
          hint="Distinct Bemis-Murcko scaffolds across the loaded rows."
        />
        <Stat
          label="fingerprint clusters"
          value={String(summary.clustersTotal)}
          hint={`Butina clusters at Tanimoto ${DEFAULT_TANIMOTO_CUTOFF} on Morgan r2/2048 bits.`}
        />
        <Stat
          label={`scaffolds in the top ${summary.top1pctRows} (1%)`}
          value={String(summary.top1pctScaffolds)}
          hint="Distinct scaffolds in the top 1% of the ranked list."
        />
        <Stat
          label={`scaffolds in the top ${summary.top5pctRows} (5%)`}
          value={String(summary.top5pctScaffolds)}
          hint="Distinct scaffolds in the top 5% of the ranked list."
        />
        <Stat
          label="largest cluster (rows)"
          value={String(summary.largestClusterSize)}
          hint={
            summary.largestClusterId
              ? `Cluster ${summary.largestClusterId} is the biggest analogue pile in this list.`
              : undefined
          }
        />
      </div>

      {summary.note ? (
        <div className="warn-banner" data-testid="diversity-note">
          {summary.note}
          {onShowDiverseHits && (
            <>
              {" "}
              <button type="button" className="linkish" onClick={onShowDiverseHits}>
                Show the diverse top-N instead
              </button>
            </>
          )}
        </div>
      ) : (
        <p className="muted" data-testid="diversity-ok">
          The top of this list is not dominated by one chemotype
          {summary.top10Rows ? ` (${summary.top10Scaffolds} scaffolds in the top ${summary.top10Rows})` : ""}.
        </p>
      )}

      {summary.acyclicRows > 0 && (
        <p className="muted" style={{ marginTop: 0 }}>
          {summary.acyclicRows} row(s) have no ring system, so no Murcko scaffold; they are grouped
          under “ACYCLIC (no ring system)” rather than silently sharing a blank cell.
        </p>
      )}
      {summary.ungroupedRows > 0 && (
        <p className="muted" style={{ marginTop: 0 }}>
          {summary.ungroupedRows} row(s) carry no scaffold at all — their SMILES could not be read.
          They are never promoted into a diverse selection, and never dropped from it either.
        </p>
      )}

      <h4 style={{ marginBottom: "0.35rem" }}>
        Diverse export{" "}
        <Tip text="A CSV already thinned to distinct chemotypes — the purchasing list, not the full ranking. The file's comment header says how many rows were left out." />
      </h4>
      {!diverseExportEnabled ? (
        <p className="muted" style={{ margin: 0 }}>
          Pro: cluster-aware export — top N per scaffold or per cluster, so the CSV you build a
          purchasing list from is diversified. The scaffold and cluster columns above are on every
          tier. <a href={upgradeUrl}>Upgrade to Pro — contact sales</a>
        </p>
      ) : (
        <>
          <div className="row" style={{ flexWrap: "wrap", alignItems: "flex-end" }}>
            <label>
              Group by
              <select
                value={groupBy}
                onChange={(e) => setGroupBy(e.target.value as GroupBy)}
                disabled={busy}
              >
                <option value="cluster">Fingerprint cluster</option>
                <option value="scaffold">Murcko scaffold</option>
              </select>
            </label>
            <label>
              Rows per group
              <select
                value={perGroup}
                onChange={(e) => setPerGroup(Number(e.target.value))}
                disabled={busy}
              >
                {[1, 2, 3, 5].map((n) => (
                  <option key={n} value={n}>
                    {n}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Cap at
              <select value={topN} onChange={(e) => setTopN(Number(e.target.value))} disabled={busy}>
                {[10, 25, 50, 100, 0].map((n) => (
                  <option key={n} value={n}>
                    {n === 0 ? "no cap" : `${n} rows`}
                  </option>
                ))}
              </select>
            </label>
            <button type="button" disabled={busy} onClick={() => void downloadDiverse()}>
              {busy ? "Preparing…" : "Download diverse CSV"}
            </button>
          </div>
          <p className="muted" style={{ marginBottom: 0 }}>
            The ranking is unchanged — this is a selection. The full list is the ordinary results
            CSV, and the diverse file names in its header how many rows it left out.
          </p>
        </>
      )}
      {error && <div className="error">{error}</div>}
      {outcome && (
        <div className={outcome.kind === "success" ? "success" : "warn-banner"}>{outcome.text}</div>
      )}
    </div>
  );
}
