import { useEffect, useState } from "react";
import { api, type ResultsCapabilities } from "../api";
import { useAppState } from "../state";
import { Tip, LabelWithTip } from "../Tip";
import { HELP } from "../helpTips";
import { triggerDownload } from "../download";

export function ExportPage() {
  const { stationId, setStationId, tierHint } = useAppState();
  const isEnt = tierHint === "enterprise";
  const canBackupStation = tierHint === "pro" || isEnt;
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [caps, setCaps] = useState<ResultsCapabilities | null>(null);
  const [runs, setRuns] = useState<Array<{ run_id: string; status?: string }>>([]);
  const [viewScope, setViewScope] = useState<"comparable" | "all" | "latest" | "selected">("comparable");
  const [selectedRunId, setSelectedRunId] = useState("");
  const [plipCutoffA, setPlipCutoffA] = useState(4.0);
  const [methods, setMethods] = useState("");
  const [importName, setImportName] = useState("");
  const [rowCount, setRowCount] = useState(0);

  async function load() {
    if (!stationId) return;
    setError(null);
    try {
      const [capabilities, runList, methodsData] = await Promise.all([
        api.resultsCapabilities(stationId),
        api.runs(stationId),
        api.methodsParagraph(
          stationId,
          viewScope === "selected" ? selectedRunId || null : null,
        ),
      ]);
      setCaps(capabilities);
      setRuns(runList.runs || []);
      setMethods(methodsData.text || "");
      const runIds = (runList.runs || []).map((r) => r.run_id);
      if (runIds.length) {
        setSelectedRunId((prev) => (prev && runIds.includes(prev) ? prev : runIds[0]));
      }
      try {
        const exportTable = await api.resultsExport(stationId, {
          view_scope: viewScope,
          selected_run_id: viewScope === "selected" ? selectedRunId || null : null,
          limit: 1,
        });
        setRowCount(exportTable.total || 0);
      } catch (exportErr) {
        setRowCount(0);
        setError(
          `Export table failed: ${exportErr instanceof Error ? exportErr.message : String(exportErr)}. Downloads may still work after a refresh once scores are cleaned.`,
        );
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  useEffect(() => {
    void load();
  }, [stationId]);

  useEffect(() => {
    if (!stationId) return;
    void (async () => {
      try {
        const methodsData = await api.methodsParagraph(
          stationId,
          viewScope === "selected" ? selectedRunId || null : null,
        );
        setMethods(methodsData.text || "");
      } catch {
        /* keep previous methods text */
      }
      try {
        const exportTable = await api.resultsExport(stationId, {
          view_scope: viewScope,
          selected_run_id: viewScope === "selected" ? selectedRunId || null : null,
          limit: 1,
        });
        setRowCount(exportTable.total || 0);
        setError(null);
      } catch (e) {
        setRowCount(0);
        setError(e instanceof Error ? e.message : String(e));
      }
    })();
  }, [viewScope, selectedRunId, stationId]);

  if (!stationId) return <div className="card">Select a station first.</div>;

  const runId = viewScope === "selected" ? selectedRunId || null : null;
  const large =
    caps != null && rowCount > (caps.large_export_row_threshold || 2000);

  async function withDownload(
    _label: string,
    fn: () => Promise<{ blob: Blob; filename: string; exportPath?: string }>,
  ) {
    setBusy(true);
    setError(null);
    setMsg(null);
    try {
      const { blob, filename, exportPath } = await fn();
      setMsg(triggerDownload(blob, filename, exportPath));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function onImportZip(file: File | null) {
    if (!file || !stationId) return;
    setBusy(true);
    setError(null);
    setMsg(null);
    try {
      const res = await api.importStationZip(file, importName.trim() || undefined);
      setMsg(`Imported station ${res.station_id}.`);
      setStationId(res.station_id);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <div className="hero">
        <h2>5. Export</h2>
        <p>Merged CSV / Excel / PDF, methods paragraph, and station backup ZIP.</p>
      </div>
      {error && <div className="error">{error}</div>}
      {msg && <div className="success">{msg}</div>}

      <div className="card">
        <h3>
          Export scope <Tip text={HELP.results_scope} />
        </h3>
        <div className="row">
          <select
            value={viewScope}
            onChange={(e) => setViewScope(e.target.value as typeof viewScope)}
          >
            <option value="comparable">Comparable setup</option>
            <option value="all">All runs (inspection only)</option>
            <option value="latest">Latest run</option>
            <option value="selected">Selected run</option>
          </select>
          {viewScope === "selected" && (
            <select value={selectedRunId} onChange={(e) => setSelectedRunId(e.target.value)}>
              {runs.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.run_id}
                </option>
              ))}
            </select>
          )}
          <span className="muted">{rowCount} result row(s)</span>
        </div>
        {rowCount === 0 && (
          <p className="muted" style={{ marginBottom: 0 }}>
            No docking results yet for this scope. Run a screen on the Run tab (or finish First-run),
            then return here to download CSV / Excel / PDF.
          </p>
        )}
        {large && (
          <p className="muted" style={{ marginBottom: 0 }}>
            Large export (&gt;{caps?.large_export_row_threshold} rows) — downloads may take a moment.
          </p>
        )}
      </div>

      <div className="card">
        <h3>Reports</h3>
        <div className="row">
          <label>
            <LabelWithTip tip="Residues farther than this distance from the ligand are omitted from the PDF table counts and detail list. Maestro-style default is 4.0 Å. CSV/Excel still include the full unfiltered PLIP lists.">
              PLIP distance cutoff (PDF)
            </LabelWithTip>
            <select
              value={String(plipCutoffA)}
              onChange={(e) => setPlipCutoffA(Number(e.target.value))}
              disabled={busy}
            >
              <option value="3.5">3.5 Å</option>
              <option value="4">4.0 Å (default)</option>
              <option value="5">5.0 Å</option>
              <option value="6">6.0 Å</option>
            </select>
          </label>
        </div>
        <div className="row">
          <span className="btn-with-tip">
            <button
              type="button"
              disabled={busy || rowCount === 0}
              onClick={() =>
                void withDownload("Merged CSV", () => api.downloadReportCsv(stationId, viewScope, runId))
              }
            >
              Download merged CSV
            </button>
            <Tip text={HELP.export_csv} />
          </span>
          <span className="btn-with-tip">
            <button
              type="button"
              className="secondary"
              disabled={busy || rowCount === 0}
              onClick={() =>
                void withDownload("Excel", () => api.downloadReportXlsx(stationId, viewScope, runId))
              }
            >
              Download Excel
            </button>
            <Tip text={HELP.export_excel} />
          </span>
          <button
            type="button"
            className="secondary"
            disabled={busy || rowCount === 0}
            onClick={() =>
              void withDownload("PDF", () =>
                api.downloadReportPdf(stationId, viewScope, runId, plipCutoffA),
              )
            }
          >
            Download PDF
          </button>
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={() =>
              void withDownload("Summary", async () => {
                const text = await api.downloadExportSummary(stationId);
                return {
                  blob: new Blob([text], { type: "text/plain" }),
                  filename: `${stationId}_summary.txt`,
                };
              })
            }
          >
            Download summary.txt
          </button>
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={() =>
              void withDownload("Raw screening CSV", async () => {
                const blob = await api.downloadExportCsv(stationId);
                return { blob, filename: `${stationId}_screening.csv` };
              })
            }
          >
            Raw screening CSV
          </button>
        </div>
      </div>

      <div className="card">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <h3 style={{ margin: 0 }}>Methods paragraph</h3>
          <button
            type="button"
            className="secondary"
            disabled={busy || !methods}
            onClick={() =>
              void withDownload("Methods", () => api.downloadMethods(stationId, runId))
            }
          >
            Download .txt
          </button>
        </div>
        <textarea
          readOnly
          value={methods}
          rows={10}
          style={{ width: "100%", marginTop: "0.75rem", fontFamily: "ui-monospace, monospace" }}
        />
      </div>

      {canBackupStation ? (
        <div className="card">
          <h3>Project backup ZIP</h3>
          <p className="muted" style={{ marginTop: 0 }}>
            Download this project (protein, ligands, results) or restore a zip into a new
            project. Closing the app does not delete this data; this zip is an extra copy.
          </p>
          <div className="row">
            <button
              type="button"
              disabled={busy}
              onClick={() =>
                void withDownload("Station ZIP", () => api.downloadStationZip(stationId))
              }
            >
              Download station ZIP
            </button>
          </div>
          <div className="row" style={{ marginTop: "0.75rem" }}>
            <input
              placeholder="Optional new station name"
              value={importName}
              onChange={(e) => setImportName(e.target.value)}
            />
            <input
              type="file"
              accept=".zip"
              disabled={busy}
              onChange={(e) => void onImportZip(e.target.files?.[0] || null)}
            />
          </div>
        </div>
      ) : (
        <div className="card">
          <h3>Project backup ZIP</h3>
          <p className="muted" style={{ margin: 0 }}>
            In-app project zip is available on Pro and Enterprise. You can also
            double-click <code>backup-projects.bat</code> in the install folder.
          </p>
        </div>
      )}
    </>
  );
}
