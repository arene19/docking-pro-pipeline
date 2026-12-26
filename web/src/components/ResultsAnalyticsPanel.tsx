import { useEffect, useState } from "react";
import { api, type PublicationFigurePlanItem } from "../api";
import { Tip } from "../Tip";
import { figuresMessage, nothingExported, triggerDownload } from "../download";
import { ScoreSizeBiasCard } from "./ScoreSizeBiasCard";

function b64ToBlob(b64: string, mime: string) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new Blob([bytes], { type: mime });
}

export function ResultsAnalyticsPanel({
  rows,
  onSortByEfficiency,
  stationId,
  isProPlus,
  benchmarkEnabled,
  medchemEnabled,
  publicationFiguresEnabled,
  viewScope,
  selectedRunId,
  previewTarget,
}: {
  /** The loaded export rows, for the score-vs-size figure. */
  rows: Record<string, unknown>[];
  onSortByEfficiency?: () => void;
  stationId: string;
  isProPlus: boolean;
  benchmarkEnabled: boolean;
  medchemEnabled: boolean;
  publicationFiguresEnabled: boolean;
  viewScope: string;
  selectedRunId: string;
  previewTarget: string;
}) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [benchMode, setBenchMode] = useState<"demo" | "labeled_csv">("demo");
  const [includeRedock, setIncludeRedock] = useState(true);
  const [benchReport, setBenchReport] = useState<Record<string, unknown> | null>(null);
  const [benchMd, setBenchMd] = useState<string | null>(null);
  const [benchPdf, setBenchPdf] = useState<string | null>(null);
  const [vsMetrics, setVsMetrics] = useState<{ roc_auc: number | null; ef_1pct: number | null } | null>(
    null,
  );
  const [pubFiles, setPubFiles] = useState<string[]>([]);
  const [figurePlan, setFigurePlan] = useState<PublicationFigurePlanItem[]>([]);
  const [chimeraxNote, setChimeraxNote] = useState<string | null>(null);
  const [medchemTopN, setMedchemTopN] = useState(10);
  const [upgradeUrl, setUpgradeUrl] = useState(
    "mailto:arene.docking.support@gmail.com?subject=Arene%20Docking%20Pro%20upgrade",
  );

  const runId = viewScope === "selected" ? selectedRunId || null : null;

  useEffect(() => {
    if (isProPlus && medchemEnabled && benchmarkEnabled && publicationFiguresEnabled) return;
    void api
      .tierComparison()
      .then((res) => {
        if (res.upgrade_url) setUpgradeUrl(res.upgrade_url);
      })
      .catch(() => undefined);
  }, [isProPlus, medchemEnabled, benchmarkEnabled, publicationFiguresEnabled]);

  useEffect(() => {
    if (!publicationFiguresEnabled || !stationId) return;
    let cancelled = false;
    void api
      .publicationFiguresPlan(stationId)
      .then((res) => {
        if (!cancelled) setFigurePlan(res.items || []);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [publicationFiguresEnabled, stationId, selectedRunId]);

  async function withBusy(fn: () => Promise<void>) {
    setBusy(true);
    setError(null);
    setMsg(null);
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {error && <div className="error">{error}</div>}
      {msg && <div className="success">{msg}</div>}

      <ScoreSizeBiasCard rows={rows} onSortByEfficiency={onSortByEfficiency} />

      <div className="card">
        <h3>
          Medchem pack{" "}
          <Tip text="One ZIP for tomorrow’s meeting: landscape PDF + PNGs (top poses, methods line, interaction maps when available). Not Benchmark AUC/EF and not ELN push." />
        </h3>
        {!medchemEnabled ? (
          <p className="muted" style={{ margin: 0 }}>
            Pro: one-click medchem pack — top poses, 2D maps when available, and a methods line ready for
            PowerPoint / Google Slides.{" "}
            <a href={upgradeUrl}>Upgrade to Pro — contact sales</a>
          </p>
        ) : (
          <>
            <p className="muted" style={{ marginTop: 0 }}>
              Download a slide-ready ZIP (PDF + individual PNGs) for the current Results scope. Docking
              scores are ranking proxies — not clinical validation.
            </p>
            <div className="row" style={{ flexWrap: "wrap", alignItems: "flex-end" }}>
              <label>
                Top N
                <select
                  value={medchemTopN}
                  onChange={(e) => setMedchemTopN(Number(e.target.value))}
                  disabled={busy}
                >
                  {[5, 10, 15, 20].map((n) => (
                    <option key={n} value={n}>
                      {n}
                    </option>
                  ))}
                </select>
              </label>
              <button
                type="button"
                disabled={busy}
                onClick={() =>
                  void withBusy(async () => {
                    const { blob, filename } = await api.downloadMedchemPackZip(
                      stationId,
                      viewScope,
                      runId,
                      medchemTopN,
                    );
                    setMsg(triggerDownload(blob, filename));
                  })
                }
              >
                Download medchem pack
              </button>
              <button
                type="button"
                className="secondary"
                disabled={busy}
                onClick={() =>
                  void withBusy(async () => {
                    const { blob, filename } = await api.downloadMedchemPackPdf(
                      stationId,
                      viewScope,
                      runId,
                      medchemTopN,
                    );
                    setMsg(triggerDownload(blob, filename));
                  })
                }
              >
                PDF only
              </button>
            </div>
          </>
        )}
      </div>

      <div className="card">
        <h3>
          Benchmark / enrichment{" "}
          <Tip text="ROC-AUC and enrichment factors from labeled actives/decoys — triage only, not clinical validation. Separate from the Medchem pack." />
        </h3>
        {!benchmarkEnabled ? (
          <p className="muted" style={{ margin: 0 }}>
            Enrichment reports (ROC-AUC, EF, optional redock summary, Markdown/PDF) require Pro tier.{" "}
            <a href={upgradeUrl}>Upgrade to Pro — contact sales</a>
          </p>
        ) : (
          <>
            <div className="row" style={{ flexWrap: "wrap" }}>
              <label>
                Input
                <select
                  value={benchMode}
                  onChange={(e) => setBenchMode(e.target.value as "demo" | "labeled_csv")}
                >
                  <option value="demo">Built-in demo data</option>
                  <option value="labeled_csv">Upload labeled CSV</option>
                </select>
              </label>
              <label className="check-row">
                <input
                  type="checkbox"
                  checked={includeRedock}
                  onChange={(e) => setIncludeRedock(e.target.checked)}
                />
                Include redock for {previewTarget || "target"}
              </label>
              {benchMode === "labeled_csv" && (
                <label className="check-row">
                  Labeled CSV
                  <input
                    type="file"
                    accept=".csv"
                    disabled={busy}
                    onChange={(e) => {
                      const file = e.target.files?.[0];
                      if (!file) return;
                      void withBusy(async () => {
                        const res = await api.runBenchmark(stationId, {
                          mode: "labeled_csv",
                          target_name: previewTarget || null,
                          run_id: viewScope === "selected" ? selectedRunId || null : null,
                          include_redock: includeRedock,
                          file,
                        });
                        setBenchReport(res.report);
                        setBenchMd(res.markdown_b64);
                        setBenchPdf(res.pdf_b64);
                        setMsg("Enrichment report ready.");
                      });
                    }}
                  />
                </label>
              )}
              {benchMode === "demo" && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    void withBusy(async () => {
                      const res = await api.runBenchmark(stationId, {
                        mode: "demo",
                        target_name: previewTarget || null,
                        run_id: viewScope === "selected" ? selectedRunId || null : null,
                        include_redock: includeRedock,
                      });
                      setBenchReport(res.report);
                      setBenchMd(res.markdown_b64);
                      setBenchPdf(res.pdf_b64);
                      setMsg("Demo enrichment report ready.");
                    })
                  }
                >
                  Generate enrichment report
                </button>
              )}
            </div>
            {benchReport && (
              <div style={{ marginTop: "0.75rem" }}>
                <div className="row" style={{ gap: "1rem" }}>
                  <div>
                    <strong>ROC-AUC</strong>
                    <div>{String(benchReport.roc_auc ?? "N/A")}</div>
                  </div>
                  <div>
                    <strong>EF @ 1%</strong>
                    <div>{String(benchReport.ef_1pct ?? "N/A")}</div>
                  </div>
                  <div>
                    <strong>n</strong>
                    <div>
                      {String(benchReport.n_compounds ?? "—")} (
                      {String(benchReport.n_actives ?? "—")} actives)
                    </div>
                  </div>
                </div>
                <p className="muted">{String(benchReport.disclaimer || "")}</p>
                <div className="row">
                  <button
                    type="button"
                    className="secondary"
                    disabled={!benchMd}
                    onClick={() => {
                      if (!benchMd) return;
                      setMsg(triggerDownload(b64ToBlob(benchMd, "text/markdown"), "benchmark_report.md"));
                    }}
                  >
                    Download Markdown
                  </button>
                  <button
                    type="button"
                    className="secondary"
                    disabled={!benchPdf}
                    onClick={() => {
                      if (!benchPdf) return;
                      setMsg(triggerDownload(b64ToBlob(benchPdf, "application/pdf"), "benchmark_report.pdf"));
                    }}
                  >
                    Download PDF
                  </button>
                </div>
              </div>
            )}
          </>
        )}
      </div>

      <div className="card">
        <h3>
          Virtual screening metrics{" "}
          <Tip text="Upload ligand_id, score, label (1=active, 0=decoy) to compute ROC-AUC and EF@1%." />
        </h3>
        <div className="row" style={{ flexWrap: "wrap" }}>
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={() =>
              void withBusy(async () => {
                const { blob, filename } = await api.downloadVsMetricsTemplate(
                  stationId,
                  viewScope,
                  viewScope === "selected" ? selectedRunId || null : null,
                );
                setMsg(
                  `${triggerDownload(blob, filename)} Add labels (1=active, 0=decoy) and re-upload.`,
                );
              })
            }
          >
            Download scores template
          </button>
          <label className="check-row">
            Actives/decoys CSV
            <input
              type="file"
              accept=".csv"
              disabled={busy}
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (!file) return;
                void withBusy(async () => {
                  setVsMetrics(await api.computeVsMetrics(stationId, file));
                  setMsg("VS metrics computed.");
                });
              }}
            />
          </label>
        </div>
        {vsMetrics && (
          <p style={{ marginTop: "0.75rem" }}>
            ROC-AUC <strong>{vsMetrics.roc_auc == null ? "N/A" : Number(vsMetrics.roc_auc).toFixed(3)}</strong>
            {" · "}
            EF@1% <strong>{vsMetrics.ef_1pct == null ? "N/A" : Number(vsMetrics.ef_1pct).toFixed(2)}</strong>
          </p>
        )}
      </div>

      <div className="card">
        <h3>
          Post-docking analysis suite{" "}
          <Tip text="Publication figures and ChimeraX session scripts for docked poses." />
        </h3>
        {!publicationFiguresEnabled ? (
          <p className="muted" style={{ marginTop: 0 }}>
            Publication figures (CNN ranking heatmap, per-target CNN bars, Vina heatmap,
            stereoselectivity, ADMET table, PLIP fingerprint, chemical space) and ChimeraX
            session export require Pro.{" "}
            <a href={upgradeUrl}>Upgrade to Pro — contact sales</a>
          </p>
        ) : figurePlan.length > 0 ? (
          <ul style={{ marginTop: 0 }}>
            {figurePlan.map((item) => (
              <li key={item.id}>
                <strong>{item.ready ? "Ready" : "Waiting"}:</strong> {item.title}
                <span className="muted"> — {item.reason}</span>
              </li>
            ))}
          </ul>
        ) : null}
        <div className="row" style={{ flexWrap: "wrap" }}>
          {publicationFiguresEnabled && (
            <>
              <button
                type="button"
                disabled={busy}
                onClick={() =>
                  void withBusy(async () => {
                    const res = await api.generatePublicationFigures(stationId);
                    setPubFiles(res.files || []);
                    if (res.plan) setFigurePlan(res.plan);
                    setMsg(figuresMessage(res.files?.length || 0, res.caption));
                  })
                }
              >
                Generate publication figures
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() =>
                  void withBusy(async () => {
                    const res = await api.exportChimeraX(stationId);
                    setChimeraxNote(
                      `Wrote ${res.success}/${res.total} ChimeraX session script(s). ${res.caption}`,
                    );
                    setMsg(
                      res.success > 0
                        ? `ChimeraX export complete under ${res.output_dir}.`
                        : nothingExported("no docked poses were available for ChimeraX sessions."),
                    );
                  })
                }
              >
                Build ChimeraX sessions &amp; PDB files
              </button>
            </>
          )}
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={() =>
              void withBusy(async () => {
                const res = await api.publicationAssets(stationId);
                setPubFiles(res.publication_files || []);
                setChimeraxNote(
                  res.chimerax_script_count
                    ? `${res.chimerax_script_count} ChimeraX script(s) under ${res.visualizations_dir || "results/visualizations"}`
                    : "No ChimeraX scripts yet.",
                );
              })
            }
          >
            Refresh asset list
          </button>
        </div>
        {pubFiles.length > 0 && (
          <ul style={{ marginTop: "0.75rem" }}>
            {pubFiles.map((f) => (
              <li key={f}>
                <button
                  type="button"
                  className="linkish"
                  onClick={() =>
                    void api
                      .fetchResultsAsset(stationId, "publication", f)
                      .then((url) => {
                        const a = document.createElement("a");
                        a.href = url;
                        a.download = f;
                        a.click();
                        URL.revokeObjectURL(url);
                      })
                      .catch((e) => setError(e instanceof Error ? e.message : String(e)))
                  }
                >
                  {f}
                </button>
              </li>
            ))}
          </ul>
        )}
        {chimeraxNote && <p className="muted">{chimeraxNote}</p>}
      </div>
    </>
  );
}
