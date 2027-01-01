import { useEffect, useMemo, useState } from "react";
import { api, type ResultsOverview } from "../api";
import { Tip } from "../Tip";

function AssetThumb({
  stationId,
  kind,
  filename,
  label,
}: {
  stationId: string;
  kind: "figures" | "plots";
  filename: string;
  label: string;
}) {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    let revoked: string | null = null;
    void api
      .fetchResultsAsset(stationId, kind, filename)
      .then((url) => {
        revoked = url;
        setSrc(url);
      })
      .catch(() => setSrc(null));
    return () => {
      if (revoked) URL.revokeObjectURL(revoked);
    };
  }, [stationId, kind, filename]);
  if (!src) return <p className="muted">Loading {label}…</p>;
  return <img src={src} alt={label} className="preview-thumb" />;
}

function finiteScores(rows: Array<{ ligand: string; score: number }>) {
  return rows.filter((r) => Number.isFinite(r.score));
}

/** Affinity distribution — scales to large libraries. */
function AffinityHistogram({
  rows,
  scoreLabel = "ΔG (kcal/mol)",
}: {
  rows: Array<{ ligand: string; score: number }>;
  scoreLabel?: string;
}) {
  const clean = finiteScores(rows);
  if (!clean.length) return <p className="muted">No affinities in this scope.</p>;
  const scores = clean.map((r) => r.score);
  const min = Math.min(...scores);
  const max = Math.max(...scores);
  const bins = 10;
  const span = max - min || 1;
  const counts = Array.from({ length: bins }, () => 0);
  for (const s of scores) {
    const idx = Math.min(bins - 1, Math.floor(((s - min) / span) * bins));
    counts[idx] += 1;
  }
  const peak = Math.max(...counts, 1);
  return (
    <div className="affinity-hist">
      <div className="affinity-hist-bars">
        {counts.map((c, i) => {
          const lo = min + (span * i) / bins;
          const hi = min + (span * (i + 1)) / bins;
          return (
            <div
              key={i}
              className="affinity-hist-col"
              title={`${lo.toFixed(1)} to ${hi.toFixed(1)}: ${c} ligand(s)`}
            >
              <div className="affinity-hist-fill" style={{ height: `${Math.max(4, (c / peak) * 100)}%` }} />
            </div>
          );
        })}
      </div>
      <div className="affinity-hist-axis">
        <span>{min.toFixed(1)}</span>
        <span className="muted">{scoreLabel}</span>
        <span>{max.toFixed(1)}</span>
      </div>
      <p className="muted" style={{ margin: "0.35rem 0 0", fontSize: "0.82rem" }}>
        {clean.length} scored ligand(s) — bars show how many fall in each affinity range.
      </p>
    </div>
  );
}

/** Named top hits for follow-up. */
function TopHitsBars({
  rows,
  limit = 20,
  higherIsBetter = false,
}: {
  rows: Array<{ ligand: string; score: number }>;
  limit?: number;
  /** GNINA CNN affinity: a higher score is the better hit. */
  higherIsBetter?: boolean;
}) {
  const clean = finiteScores(rows)
    .slice()
    .sort((a, b) => (higherIsBetter ? b.score - a.score : a.score - b.score))
    .slice(0, limit);
  if (!clean.length) return <p className="muted">No top hits yet.</p>;
  const scores = clean.map((r) => r.score);
  const min = Math.min(...scores);
  const max = Math.max(...scores);
  const span = max - min || 1;
  return (
    <div className="mini-bars">
      {clean.map((r) => {
        // Longest bar = best hit, whichever direction the score runs.
        const pct = Math.max(8, ((higherIsBetter ? r.score - min : max - r.score) / span) * 100);
        return (
          <div key={r.ligand} className="mini-bar-row" title={`${r.ligand}: ${r.score.toFixed(2)}`}>
            <span className="mini-bar-label">{r.ligand}</span>
            <div className="mini-bar-track">
              <div className="mini-bar-fill" style={{ width: `${pct}%` }} />
            </div>
            <span className="mini-bar-val">{r.score.toFixed(1)}</span>
          </div>
        );
      })}
    </div>
  );
}

/** Caption under the affinity histogram: direction follows the score (energy vs GNINA pK). */
export function affinityCaption(higherIsBetter?: boolean | null): string {
  return higherIsBetter
    ? "How scores spread across the library (higher = stronger)."
    : "How scores spread across the library (lower / more negative = stronger).";
}

export function ResultsOverviewPanel({
  stationId,
  viewScope,
  selectedRunId,
}: {
  stationId: string;
  viewScope: "comparable" | "all" | "latest" | "selected";
  selectedRunId: string;
}) {
  const [data, setData] = useState<ResultsOverview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [previewTarget, setPreviewTarget] = useState("");

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const overview = await api.resultsOverview(stationId, {
          view_scope: viewScope,
          selected_run_id: viewScope === "selected" ? selectedRunId || null : null,
        });
        if (cancelled) return;
        setData(overview);
        setError(null);
        const targets = [
          ...new Set([
            ...overview.affinity_assets.map((a) => a.target),
            ...overview.heatmap_assets.map((a) => a.target),
            ...Object.keys(overview.scoped_affinity_series || {}),
            ...overview.matrix.targets,
          ]),
        ].sort();
        setPreviewTarget((prev) => (prev && targets.includes(prev) ? prev : targets[0] || ""));
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [stationId, viewScope, selectedRunId]);

  const affinity = useMemo(
    () => data?.affinity_assets.find((a) => a.target === previewTarget),
    [data, previewTarget],
  );
  const heatmap = useMemo(
    () => data?.heatmap_assets.find((a) => a.target === previewTarget),
    [data, previewTarget],
  );
  const scoped = data?.scoped_affinity_series?.[previewTarget] || [];
  const scopedMeta = data?.scoped_affinity_series_meta?.[previewTarget];

  if (error) return <div className="error">{error}</div>;
  if (!data) return <div className="card muted">Loading overview…</div>;

  const targets = [
    ...new Set([
      ...data.affinity_assets.map((a) => a.target),
      ...data.heatmap_assets.map((a) => a.target),
      ...Object.keys(data.scoped_affinity_series || {}),
    ]),
  ].sort();

  return (
    <>
      <div className="card">
        <h3>
          Results dashboard{" "}
          <Tip text="Histogram shows the full affinity distribution; top-20 lists the strongest named hits. Full libraries stay in the Hits table / export." />
        </h3>
        {!targets.length && !data.matrix.rows.length && !data.pdb_quality.length ? (
          <p className="muted" style={{ margin: 0 }}>
            Run docking to generate affinity previews, interaction heatmaps, and quality badges.
          </p>
        ) : (
          <>
            {targets.length > 0 && (
              <label>
                Preview target
                <select value={previewTarget} onChange={(e) => setPreviewTarget(e.target.value)}>
                  {targets.map((t) => (
                    <option key={t} value={t}>
                      {t}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <div className="preview-grid" style={{ marginTop: "0.75rem" }}>
              <div>
                <strong>Affinity distribution</strong>
                <p className="muted" style={{ marginTop: 0 }}>
                  {affinityCaption(scopedMeta?.higher_is_better)}
                </p>
                {scoped.length > 0 ? (
                  <AffinityHistogram rows={scoped} scoreLabel={scopedMeta?.score_label} />
                ) : affinity && viewScope === "all" ? (
                  <AssetThumb
                    stationId={stationId}
                    kind="figures"
                    filename={affinity.filename}
                    label={`${previewTarget} affinities`}
                  />
                ) : (
                  <p className="muted">No affinity data yet for this target.</p>
                )}
              </div>
              <div>
                <strong>Top 20 hits</strong>
                <p className="muted" style={{ marginTop: 0 }}>
                  Strongest named ligands in this scope — open Hits / Export for the full list.
                </p>
                {scoped.length > 0 ? (
                  <TopHitsBars rows={scoped} limit={20} higherIsBetter={Boolean(scopedMeta?.higher_is_better)} />
                ) : (
                  <p className="muted">No scored ligands in this scope yet.</p>
                )}
              </div>
            </div>
            <div className="preview-grid" style={{ marginTop: "0.75rem" }}>
              <div>
                <strong>Interaction heatmap</strong>
                <p className="muted" style={{ marginTop: 0 }}>
                  PLIP residue × ligand contact map when available.
                </p>
                {heatmap && viewScope === "all" ? (
                  <AssetThumb
                    stationId={stationId}
                    kind="plots"
                    filename={heatmap.filename}
                    label={`${previewTarget} heatmap`}
                  />
                ) : (
                  <p className="muted">
                    {viewScope !== "all"
                      ? "Cached heatmaps reflect the full campaign — switch scope to All runs to view."
                      : "No heatmap yet for this target."}
                  </p>
                )}
              </div>
            </div>
          </>
        )}
      </div>

      {(data.receptor_prep.length > 0 || data.pdb_quality.length > 0) && (
        <div className="card">
          <h3>Receptor prep &amp; PDB quality</h3>
          {data.receptor_prep.length > 0 && (
            <ul>
              {data.receptor_prep.map((r) => (
                <li key={r.target}>
                  <span className={`pill tl-${r.level === "good" ? "good" : r.level === "warn" ? "warn" : "bad"}`}>
                    {r.label}
                  </span>{" "}
                  <strong>{r.target}</strong> — {r.blurb}
                  {r.cofactor_conflict && (
                    <div className="error" style={{ marginTop: "0.35rem" }}>
                      Cofactor conflict — require_cofactors is on but heterogens were stripped (
                      {r.heterogens_stripped.join(", ")}).
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
          {data.pdb_quality.length > 0 && (
            <>
              <h4>Structural quality (resolution / R-free)</h4>
              <ul>
                {data.pdb_quality.map((q) => (
                  <li key={q.target}>
                    <span
                      className={`pill ${
                        q.level === "good" ? "tl-good" : q.level === "coarse" ? "tl-warn" : ""
                      }`}
                    >
                      {q.level}
                    </span>{" "}
                    <strong>{q.target}</strong> ({q.pdb_id}) — {q.text}
                  </li>
                ))}
              </ul>
            </>
          )}
        </div>
      )}

      {data.matrix.targets.length > 1 && data.matrix.rows.length > 0 && (
        <div className="card">
          <h3>
            Multi-target affinity matrix{" "}
            <Tip text="Best affinity (kcal/mol) per ligand × target for the current view scope." />
          </h3>
          <div style={{ overflowX: "auto" }}>
            <table>
              <thead>
                <tr>
                  <th>Ligand</th>
                  {data.matrix.targets.map((t) => (
                    <th key={t}>{t}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.matrix.rows.slice(0, 100).map((row) => (
                  <tr key={row.ligand}>
                    <td>{row.ligand}</td>
                    {data.matrix.targets.map((t) => {
                      const v = row.scores[t];
                      return <td key={t}>{v == null ? "—" : v.toFixed(2)}</td>;
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </>
  );
}
