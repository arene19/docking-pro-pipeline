import { useEffect, useState } from "react";
import { api, type ResultsCapabilities } from "../api";
import { useAppState } from "../state";
import { Tip, LabelWithTip } from "../Tip";
import { HELP } from "../helpTips";
import { finishDownload } from "../download";
import { canDownloadMethods, canStationZip } from "../tierRules";
import { NoStationCard } from "../components/NoStationNotice";

type DownloadResult = {
  blob: Blob;
  filename: string;
  exportPath?: string;
  /** Server reported nothing to export; carries the reason sentence. */
  empty?: boolean;
  emptyReason?: string;
  note?: string;
};

const CHOOSE_RUN = "Choose a run to export.";

export function ExportPage() {
  const { stationId, setStationId, tierHint, tierKnown, noteServerTier } = useAppState();
  const [error, setError] = useState<string | null>(null);
  const [tableError, setTableError] = useState<string | null>(null);
  const [methodsError, setMethodsError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [caps, setCaps] = useState<ResultsCapabilities | null>(null);
  const [runs, setRuns] = useState<Array<{ run_id: string; status?: string }>>([]);
  const [viewScope, setViewScope] = useState<"comparable" | "all" | "latest" | "selected">("comparable");
  const [selectedRunId, setSelectedRunId] = useState("");
  const [plipCutoffA, setPlipCutoffA] = useState(4.0);
  const [methods, setMethods] = useState("");
  const [importName, setImportName] = useState("");
  const [rowCount, setRowCount] = useState(0);
  const [gateReasons, setGateReasons] = useState<string[]>([]);
  const [poseTargets, setPoseTargets] = useState<string[]>([]);
  const [poseTarget, setPoseTarget] = useState("");
  const [poseTopN, setPoseTopN] = useState(10);
  const [posesPerLigand, setPosesPerLigand] = useState(1);

  const exportReason =
    caps?.permissions && !caps.permissions.export
      ? caps.permissions.export_reason || "export_data permission required"
      : null;
  const zipTier = tierKnown && canStationZip(tierHint);
  const methodsTier = tierKnown && canDownloadMethods(tierHint);
  const canImport = zipTier && caps?.permissions?.station_zip_import === true;
  const needsRun = viewScope === "selected" && !selectedRunId;

  // Capabilities + runs: once per station. Capabilities also tells us the tier,
  // so a Pro install never shows the Academic card while client-config is slow or failed.
  useEffect(() => {
    if (!stationId) return;
    let cancelled = false;
    setCaps(null);
    setError(null);
    void (async () => {
      try {
        const [capabilities, runList] = await Promise.all([
          api.resultsCapabilities(stationId),
          api.runs(stationId),
        ]);
        if (cancelled) return;
        setCaps(capabilities);
        noteServerTier(capabilities.tier);
        setRuns(runList.runs || []);
        const runIds = (runList.runs || []).map((r) => r.run_id);
        setSelectedRunId((prev) => (prev && runIds.includes(prev) ? prev : runIds[0] || ""));
      } catch (e) {
        if (!cancelled) setError(e instanceof Error ? e.message : String(e));
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [stationId, noteServerTier]);

  // Row count + methods for the chosen scope. Each keeps its own error on screen.
  useEffect(() => {
    if (!stationId || !caps) return;
    let cancelled = false;
    const runId = viewScope === "selected" ? selectedRunId || null : null;
    void (async () => {
      if (exportReason) {
        setRowCount(0);
        setGateReasons([]);
        setTableError(`Export is not available for this account: ${exportReason}.`);
        setMethods("");
        setMethodsError(null);
        return;
      }
      if (viewScope === "selected" && !runId) {
        setRowCount(0);
        setGateReasons([]);
        setTableError(null);
        setMethods("");
        setMethodsError(null);
        return;
      }
      try {
        const exportTable = await api.resultsExport(stationId, {
          view_scope: viewScope,
          selected_run_id: runId,
          limit: 1,
        });
        if (cancelled) return;
        setRowCount(exportTable.total || 0);
        setGateReasons(exportTable.ranking_gate_reasons || []);
        setTableError(null);
      } catch (e) {
        if (cancelled) return;
        setRowCount(0);
        setGateReasons([]);
        setTableError(
          `Export table failed: ${e instanceof Error ? e.message : String(e)}`,
        );
      }
      if (!methodsTier) {
        setMethods("");
        setMethodsError(null);
        return;
      }
      try {
        const methodsData = await api.methodsParagraph(stationId, runId, viewScope);
        if (cancelled) return;
        setMethods(methodsData.text || "");
        setMethodsError(null);
      } catch (e) {
        if (cancelled) return;
        setMethods("");
        setMethodsError(
          `Methods paragraph could not load: ${e instanceof Error ? e.message : String(e)}`,
        );
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [viewScope, selectedRunId, stationId, caps, exportReason, methodsTier]);

  // Targets that have poses in this scope (a PyMOL script shows one protein).
  useEffect(() => {
    if (!stationId || !caps || exportReason || (viewScope === "selected" && !selectedRunId)) {
      setPoseTargets([]);
      return;
    }
    let cancelled = false;
    api
      .listPoses(stationId, {
        view_scope: viewScope,
        selected_run_id: viewScope === "selected" ? selectedRunId : null,
      })
      .then((res) => {
        if (cancelled) return;
        const names = (res.targets || []).map((t) => t.target);
        setPoseTargets(names);
        setPoseTarget((prev) => (prev && names.includes(prev) ? prev : names[0] || ""));
      })
      .catch(() => {
        if (!cancelled) setPoseTargets([]);
      });
    return () => {
      cancelled = true;
    };
  }, [stationId, caps, exportReason, viewScope, selectedRunId]);

  if (!stationId) return <NoStationCard />;

  const runId = viewScope === "selected" ? selectedRunId || null : null;
  const large =
    caps != null && rowCount > (caps.large_export_row_threshold || 2000);
  const mergedDisabled = busy || rowCount === 0 || Boolean(exportReason) || needsRun || !caps;

  async function withDownload(emptyReason: string, fn: () => Promise<DownloadResult>) {
    setBusy(true);
    setError(null);
    setMsg(null);
    setNotice(null);
    try {
      const outcome = finishDownload(await fn(), emptyReason);
      if (outcome.kind === "notice") setNotice(outcome.text);
      else setMsg(outcome.text);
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
    setNotice(null);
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
        <p>Merged CSV / Excel / PDF, poses as SDF or a PyMOL script, methods paragraph, and project backup.</p>
      </div>
      {error && <div className="error">{error}</div>}
      {notice && <div className="warn-banner">{notice}</div>}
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
            <select
              aria-label="Run to export"
              value={selectedRunId}
              onChange={(e) => setSelectedRunId(e.target.value)}
            >
              <option value="">Choose a run</option>
              {runs.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.run_id}
                  {r.status ? ` · ${r.status}` : ""}
                </option>
              ))}
            </select>
          )}
          {!exportReason && !needsRun && (
            <span className="muted">{rowCount} result row(s)</span>
          )}
        </div>
        {tableError && <div className="error" style={{ marginBottom: 0 }}>{tableError}</div>}
        {needsRun && (
          <p className="muted" style={{ marginBottom: 0 }}>
            {runs.length ? CHOOSE_RUN : "No runs yet. Run a screen first, then choose it here."}
          </p>
        )}
        {!tableError && !needsRun && rowCount === 0 && gateReasons.length > 0 && (
          <div className="warn-banner" style={{ marginBottom: 0 }}>
            Comparable setup is empty because a ranking gate applies: {gateReasons.join(" ")} Switch
            Scope to &quot;All runs&quot; or &quot;Selected run&quot; to export these rows.
          </div>
        )}
        {!tableError && !needsRun && caps && rowCount === 0 && gateReasons.length === 0 && (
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
              disabled={mergedDisabled}
              onClick={() =>
                void withDownload("this scope has no result rows.", () =>
                  api.downloadReportCsv(stationId, viewScope, runId),
                )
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
              disabled={mergedDisabled}
              onClick={() =>
                void withDownload("this scope has no result rows.", () =>
                  api.downloadReportXlsx(stationId, viewScope, runId),
                )
              }
            >
              Download Excel
            </button>
            <Tip text={HELP.export_excel} />
          </span>
          <button
            type="button"
            className="secondary"
            disabled={mergedDisabled}
            onClick={() =>
              void withDownload("this scope has no result rows.", () =>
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
              void withDownload("this project has no summary report yet.", () =>
                api.downloadExportSummary(stationId),
              )
            }
          >
            Download summary.txt
          </button>
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={() =>
              void withDownload("this project has no screening rows yet.", () =>
                api.downloadExportCsv(stationId),
              )
            }
          >
            Raw screening CSV
          </button>
        </div>
        {exportReason && (
          <p className="muted" style={{ marginBottom: 0 }}>
            Merged CSV, Excel and PDF need the export_data permission ({exportReason}).
          </p>
        )}
      </div>

      <div className="card">
        <h3>
          Poses for 3D tools{" "}
          <Tip text="SDF opens in Maestro, MOE, ChimeraX, PyMOL, DataWarrior and RDKit; each record carries the pose's own score plus the results-table columns (prefixed Table_). The PyMOL script embeds the protein and poses, so it opens on its own." />
        </h3>
        <div className="row" style={{ flexWrap: "wrap" }}>
          <label>
            Target
            <select
              value={poseTarget}
              onChange={(e) => setPoseTarget(e.target.value)}
              disabled={busy || !poseTargets.length}
            >
              {!poseTargets.length && <option value="">No poses in this scope</option>}
              {poseTargets.map((t) => (
                <option key={t} value={t}>
                  {t}
                </option>
              ))}
            </select>
          </label>
          <label>
            Top-ranked ligands
            <select value={String(poseTopN)} onChange={(e) => setPoseTopN(Number(e.target.value))} disabled={busy}>
              {[5, 10, 25, 50, 100].map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
              <option value="0">All (SDF only)</option>
            </select>
          </label>
          <label>
            Poses per ligand
            <select
              value={String(posesPerLigand)}
              onChange={(e) => setPosesPerLigand(Number(e.target.value))}
              disabled={busy}
            >
              {[1, 3, 5, 9].map((n) => (
                <option key={n} value={n}>
                  {n === 1 ? "1 (best)" : n}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="row">
          <button
            type="button"
            disabled={busy || Boolean(exportReason) || needsRun || !caps || !poseTargets.length}
            onClick={() =>
              void withDownload("this scope has no docked poses.", () =>
                api.downloadPosesSdf(stationId, {
                  view_scope: viewScope,
                  selected_run_id: runId,
                  target: poseTarget || null,
                  top_n: poseTopN,
                  poses_per_ligand: posesPerLigand,
                }),
              )
            }
          >
            Download poses (SDF)
          </button>
          <button
            type="button"
            className="secondary"
            disabled={busy || Boolean(exportReason) || needsRun || !caps || !poseTarget}
            onClick={() =>
              void withDownload("this scope has no docked poses for the chosen target.", () =>
                api.downloadPymolScript(stationId, {
                  view_scope: viewScope,
                  selected_run_id: runId,
                  target: poseTarget,
                  top_n: poseTopN || 200,
                  poses_per_ligand: posesPerLigand,
                }),
              )
            }
          >
            PyMOL script (.pml)
          </button>
        </div>
        <p className="muted" style={{ marginBottom: 0 }}>
          {!caps
            ? "Loading…"
            : exportReason
              ? `Pose exports need the export_data permission (${exportReason}).`
              : poseTargets.length
                ? "Open the .pml in PyMOL with File › Run Script. Only the best pose is shown at first; the others are listed in the object panel."
                : "No docked poses in this scope yet."}
        </p>
      </div>

      <div className="card">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <h3 style={{ margin: 0 }}>Methods paragraph {tierKnown && !methodsTier ? "(Pro+)" : ""}</h3>
          {methodsTier && (
            <button
              type="button"
              className="secondary"
              disabled={busy || !methods || needsRun}
              onClick={() =>
                void withDownload("no methods paragraph for this scope.", () =>
                  api.downloadMethods(stationId, runId, viewScope),
                )
              }
            >
              Download .txt
            </button>
          )}
        </div>
        {!tierKnown ? (
          <p className="muted" style={{ marginBottom: 0 }}>Checking license tier…</p>
        ) : !methodsTier ? (
          <p className="muted" style={{ marginBottom: 0 }}>
            The methods paragraph download requires Pro, the same as on New docking.
          </p>
        ) : (
          <>
            {methodsError && (
              <div className="error" style={{ marginTop: "0.75rem", marginBottom: 0 }}>
                {methodsError}
              </div>
            )}
            <textarea
              readOnly
              value={methods}
              rows={10}
              style={{ width: "100%", marginTop: "0.75rem", fontFamily: "ui-monospace, monospace" }}
            />
          </>
        )}
      </div>

      {!tierKnown ? (
        <div className="card">
          <h3>Project backup</h3>
          <p className="muted" style={{ margin: 0 }}>Checking license tier…</p>
        </div>
      ) : zipTier ? (
        <div className="card">
          <h3>Project backup ZIP</h3>
          <p className="muted" style={{ marginTop: 0 }}>
            Download this project (protein, ligands, results)
            {canImport ? " or restore a zip into a new project" : ""}. Closing the app does not
            delete this data; this zip is an extra copy.
          </p>
          <div className="row">
            <button
              type="button"
              disabled={busy || Boolean(exportReason) || !caps}
              onClick={() =>
                void withDownload("the project backup was empty.", () =>
                  api.downloadStationZip(stationId),
                )
              }
            >
              Download project ZIP
            </button>
          </div>
          {exportReason && (
            <p className="muted" style={{ marginBottom: 0 }}>
              Project ZIP download needs the export_data permission ({exportReason}).
            </p>
          )}
          {canImport ? (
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
          ) : (
            caps && (
              <p className="muted" style={{ marginBottom: 0 }}>
                Restoring a project ZIP requires the Admin role. Ask an administrator to import it.
              </p>
            )
          )}
        </div>
      ) : (
        <div className="card">
          <h3>All-project archive</h3>
          <p className="muted" style={{ margin: 0 }}>
            A one-project backup ZIP is available on Pro and Enterprise. To keep a copy of
            everything, close the app and double-click <code>backup-projects.bat</code> in the
            install folder: it zips every project&apos;s workspaces, runs and results into one
            archive under <code>backups\</code>.
          </p>
        </div>
      )}
    </>
  );
}
