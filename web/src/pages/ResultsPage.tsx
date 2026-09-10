import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  api,
  type BenchlingRunPreview,
  type ResultsCapabilities,
  type RunNotes,
} from "../api";
import { triggerDownload } from "../download";
import { ResultsAnalyticsPanel } from "../components/ResultsAnalyticsPanel";
import { ResultsOverviewPanel } from "../components/ResultsOverviewPanel";
import { LigandDetailDrawer } from "../components/LigandDetailDrawer";
import { PlipDetailCard } from "../components/PlipDetailCard";
import { RunNotesPanel } from "../components/RunNotesPanel";
import { StructureViewer } from "../components/StructureViewer";
import { useAppState } from "../state";
import { HELP } from "../helpTips";
import { Tip } from "../Tip";

type TabId = "overview" | "hits" | "interactions" | "structures" | "compare" | "analysis";

const COMPLETED_STATUSES = new Set([
  "completed",
  "success",
  "succeeded",
  "completed_with_errors",
]);

function cell(v: unknown): string {
  if (v == null || v === "") return "—";
  if (typeof v === "number") return Number.isFinite(v) ? String(v) : "—";
  return String(v);
}

function bandClass(band: unknown): string {
  const b = String(band || "").toLowerCase();
  if (b.includes("strong")) return "band-strong";
  if (b.includes("medium")) return "band-medium";
  if (b.includes("weak")) return "band-weak";
  return "";
}

function traffic(value: unknown): string {
  const v = String(value || "").toLowerCase();
  if (v === "true" || v === "pass" || v === "low" || v === "ok") return "tl-good";
  if (v === "medium" || v === "warn") return "tl-warn";
  if (v === "false" || v === "fail" || v === "high" || v === "alert") return "tl-bad";
  return "";
}

function truthyPass(v: unknown): boolean {
  return ["true", "1", "yes"].includes(String(v ?? "").toLowerCase());
}

function resolveBandCol(rows: Record<string, unknown>[], columns: string[]): string | null {
  for (const c of ["Heuristic_Binder_Band", "Binder_Band", "binder_band"]) {
    if (columns.includes(c) || rows.some((r) => r[c] != null)) return c;
  }
  return null;
}

export function ResultsPage() {
  const { stationId, tierHint, jobRun } = useAppState();
  const [searchParams] = useSearchParams();
  const beginnerMode = searchParams.get("mode") === "beginner";
  const requestedRunId =
    searchParams.get("runId") ||
    searchParams.get("run_id") ||
    (jobRun?.stationId === stationId ? jobRun.runId : null) ||
    "";
  const isProPlus = tierHint !== "academic";
  const isEnterprise = tierHint === "enterprise";
  const [tab, setTab] = useState<TabId>("overview");
  const [caps, setCaps] = useState<ResultsCapabilities | null>(null);
  const [rows, setRows] = useState<Record<string, unknown>[]>([]);
  const [total, setTotal] = useState(0);
  const [columns, setColumns] = useState<string[]>([]);
  const [runs, setRuns] = useState<Array<{ run_id: string; status?: string }>>([]);
  const [plipRows, setPlipRows] = useState<Record<string, string>[]>([]);
  const [admetRows, setAdmetRows] = useState<Record<string, string>[]>([]);
  const [poseTargets, setPoseTargets] = useState<
    Array<{
      target: string;
      pose_count: number;
      truncated: boolean;
      poses: Array<{ stem: string; ligand: string; model_count: number }>;
    }>
  >([]);
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [filter, setFilter] = useState("");
  const [viewScope, setViewScope] = useState<"comparable" | "all" | "latest" | "selected">(
    beginnerMode || requestedRunId ? "selected" : "comparable",
  );
  const [selectedRunId, setSelectedRunId] = useState<string>(requestedRunId);
  const [collapseByParent, setCollapseByParent] = useState(true);
  const [includeAllEnumerants, setIncludeAllEnumerants] = useState(false);
  const [targetFilter, setTargetFilter] = useState<string[]>([]);
  const [bandFilter, setBandFilter] = useState<string[]>([]);
  const [statusFilter, setStatusFilter] = useState<string[]>([]);
  const [hidePains, setHidePains] = useState(false);
  const [requireSa, setRequireSa] = useState(false);
  const [hbondResidues, setHbondResidues] = useState("");
  const [compareA, setCompareA] = useState("");
  const [compareB, setCompareB] = useState("");
  const [compareRows, setCompareRows] = useState<
    Array<{
      Ligand: string;
      Baseline_kcal_mol: number | null;
      Compare_kcal_mol: number | null;
      Delta_kcal_mol: number | null;
    }>
  >([]);
  const [compareWarnings, setCompareWarnings] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [previewTarget, setPreviewTarget] = useState("");
  const [showAllHits, setShowAllHits] = useState(false);
  const [detailKey, setDetailKey] = useState<string | null>(null);
  const [runNotes, setRunNotes] = useState<RunNotes | null>(null);
  const [runNotesError, setRunNotesError] = useState<string | null>(null);
  const [runNotesRunId, setRunNotesRunId] = useState<string>("");
  const [benchlingOpen, setBenchlingOpen] = useState(false);
  const [benchlingPreview, setBenchlingPreview] = useState<BenchlingRunPreview | null>(null);
  const [benchlingConfirm, setBenchlingConfirm] = useState(false);
  const [benchlingBusy, setBenchlingBusy] = useState(false);
  const [benchlingError, setBenchlingError] = useState<string | null>(null);
  const [benchlingResult, setBenchlingResult] = useState<string | null>(null);
  const [upgradeUrl, setUpgradeUrl] = useState(
    "mailto:sales@arenedocking.com?subject=Arene%20Docking%20Pro%20upgrade",
  );
  const hitLimit = showAllHits ? 5000 : 500;

  async function loadCore(): Promise<number> {
    if (!stationId) return 0;
    setError(null);
    try {
      const [capabilities, runList, poses] = await Promise.all([
        api.resultsCapabilities(stationId),
        api.runs(stationId),
        api.listPoses(stationId),
      ]);
      setCaps(capabilities);
      setRuns(runList.runs || []);
      setPoseTargets(poses.targets || []);
      const runIds = (runList.runs || []).map((r) => r.run_id);
      if (runIds.length) {
        setSelectedRunId((prev) => (prev && runIds.includes(prev) ? prev : runIds[0]));
        setCompareA((prev) => (prev && runIds.includes(prev) ? prev : runIds[Math.min(1, runIds.length - 1)]));
        setCompareB((prev) => (prev && runIds.includes(prev) ? prev : runIds[0]));
      }
      const firstTarget = poses.targets?.[0]?.target || "";
      setPreviewTarget((prev) => prev || firstTarget);
      return runIds.length;
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      return 0;
    }
  }

  async function loadExportTable(): Promise<number> {
    if (!stationId) return 0;
    if (viewScope === "selected" && !selectedRunId) return 0;
    try {
      const data = await api.resultsExport(stationId, {
        view_scope: viewScope,
        selected_run_id: viewScope === "selected" ? selectedRunId || null : null,
        collapse_by_parent: collapseByParent,
        include_all_enumerants: includeAllEnumerants,
        limit: hitLimit,
      });
      setRows(data.rows || []);
      const n = data.total || 0;
      setTotal(n);
      setColumns(data.columns || []);
      return n;
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      return 0;
    }
  }

  async function loadInteractions() {
    if (!stationId) return;
    try {
      const plip = await api.resultsPlip(stationId);
      setPlipRows(plip.rows || []);
      if (caps?.features.admet || isProPlus) {
        try {
          const admet = await api.resultsAdmet(stationId);
          setAdmetRows(admet.rows || []);
        } catch {
          setAdmetRows([]);
        }
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function load() {
    setBusy(true);
    setError(null);
    try {
      const nRuns = await loadCore();
      const nHits = await loadExportTable();
      setMsg(
        `Refreshed ${new Date().toLocaleTimeString()} — ${nRuns} run(s), ${nHits} hit row(s) reloaded.`,
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    void load();
  }, [stationId]);

  useEffect(() => {
    if (isProPlus) return;
    void api
      .tierComparison()
      .then((res) => {
        if (res.upgrade_url) setUpgradeUrl(res.upgrade_url);
      })
      .catch(() => undefined);
  }, [isProPlus]);

  useEffect(() => {
    void loadExportTable();
  }, [viewScope, selectedRunId, collapseByParent, includeAllEnumerants, hitLimit]);

  useEffect(() => {
    if (tab === "interactions") void loadInteractions();
  }, [tab, stationId, caps?.features.admet]);

  useEffect(() => {
    if (!jobRun?.jobId) return;
    if (!["completed", "completed_with_errors"].includes(jobRun.status)) return;
    void load();
  }, [jobRun?.jobId, jobRun?.status]);

  useEffect(() => {
    if (!stationId) {
      setRunNotes(null);
      setRunNotesError(null);
      setRunNotesRunId("");
      return;
    }
    const runId =
      viewScope === "selected"
        ? selectedRunId
        : viewScope === "latest"
          ? runs[0]?.run_id || jobRun?.runId || ""
          : runs[0]?.run_id || jobRun?.runId || "";
    if (!runId) {
      setRunNotes(null);
      setRunNotesError(null);
      setRunNotesRunId("");
      return;
    }
    setRunNotesRunId(runId);
    let cancelled = false;
    void api
      .runNotes(stationId, runId)
      .then((notes) => {
        if (cancelled) return;
        setRunNotes(notes);
        setRunNotesError(null);
      })
      .catch((e) => {
        if (cancelled) return;
        setRunNotes(null);
        setRunNotesError(e instanceof Error ? e.message : String(e));
      });
    return () => {
      cancelled = true;
    };
  }, [stationId, viewScope, selectedRunId, runs, jobRun?.runId]);

  const pushRunId = useMemo(() => {
    if (viewScope === "selected") return selectedRunId || "";
    return runs[0]?.run_id || jobRun?.runId || "";
  }, [viewScope, selectedRunId, runs, jobRun?.runId]);

  const pushRunStatus = useMemo(() => {
    if (!pushRunId) return "";
    const fromList = runs.find((r) => r.run_id === pushRunId)?.status;
    return String(fromList || "").toLowerCase();
  }, [pushRunId, runs]);

  const elnEnabled =
    Boolean(caps?.features.eln_connectors) || isEnterprise;

  useEffect(() => {
    if (!benchlingOpen || !elnEnabled || !stationId || !pushRunId) {
      return;
    }
    let cancelled = false;
    setBenchlingBusy(true);
    setBenchlingError(null);
    void api
      .benchlingRunPreview(stationId, pushRunId)
      .then((preview) => {
        if (cancelled) return;
        setBenchlingPreview(preview);
      })
      .catch((e) => {
        if (cancelled) return;
        setBenchlingPreview(null);
        setBenchlingError(e instanceof Error ? e.message : String(e));
      })
      .finally(() => {
        if (!cancelled) setBenchlingBusy(false);
      });
    return () => {
      cancelled = true;
    };
  }, [benchlingOpen, elnEnabled, stationId, pushRunId]);

  const bandCol = useMemo(() => resolveBandCol(rows, columns), [rows, columns]);

  const targetOptions = useMemo(() => {
    const set = new Set<string>();
    for (const r of rows) {
      if (r.Target != null) set.add(String(r.Target));
    }
    return [...set].sort();
  }, [rows]);

  const bandOptions = useMemo(() => {
    if (!bandCol) return [];
    const set = new Set<string>();
    for (const r of rows) {
      if (r[bandCol] != null) set.add(String(r[bandCol]));
    }
    return [...set].sort();
  }, [rows, bandCol]);

  const statusOptions = useMemo(() => {
    const set = new Set<string>();
    for (const r of rows) {
      if (r.Status != null) set.add(String(r.Status));
    }
    return [...set].sort();
  }, [rows]);

  useEffect(() => {
    if (targetOptions.length && !targetFilter.length) setTargetFilter(targetOptions);
  }, [targetOptions.join("|")]);

  useEffect(() => {
    if (bandOptions.length && !bandFilter.length) setBandFilter(bandOptions);
  }, [bandOptions.join("|")]);

  useEffect(() => {
    if (statusOptions.length && !statusFilter.length) setStatusFilter(statusOptions);
  }, [statusOptions.join("|")]);

  const filtered = useMemo(() => {
    let out = rows;
    if (targetFilter.length && targetOptions.length) {
      const allow = new Set(targetFilter);
      out = out.filter((r) => allow.has(String(r.Target ?? "")));
    }
    if (bandCol && bandFilter.length && bandOptions.length) {
      const allow = new Set(bandFilter);
      out = out.filter((r) => allow.has(String(r[bandCol] ?? "")));
    }
    if (statusFilter.length && statusOptions.length) {
      const allow = new Set(statusFilter);
      out = out.filter((r) => allow.has(String(r.Status ?? "")));
    }
    if (hidePains && columns.includes("PAINS_Pass")) {
      out = out.filter((r) => truthyPass(r.PAINS_Pass));
    }
    if (requireSa && columns.includes("SA_Pass")) {
      out = out.filter((r) => truthyPass(r.SA_Pass));
    }
    if (hbondResidues.trim()) {
      const needles = hbondResidues
        .split(/[,;\s]+/)
        .map((s) => s.trim().toLowerCase())
        .filter(Boolean);
      if (needles.length) {
        out = out.filter((r) => {
          const blob = `${r.Key_Interactions_PLIP || ""} ${r.Key_Interactions || ""}`.toLowerCase();
          return needles.every((n) => blob.includes(n));
        });
      }
    }
    if (filter.trim()) {
      const needle = filter.trim().toLowerCase();
      out = out.filter((r) => {
        const lid = String(r.Ligand_ID || "").toLowerCase();
        return lid.includes(needle) || JSON.stringify(r).toLowerCase().includes(needle);
      });
    }
    return out;
  }, [
    rows,
    targetFilter,
    bandFilter,
    statusFilter,
    hidePains,
    requireSa,
    hbondResidues,
    filter,
    bandCol,
    columns,
    targetOptions.length,
    bandOptions.length,
    statusOptions.length,
  ]);

  const hitColumns = useMemo(() => {
    const preferred = [
      "Ligand_ID",
      "Target",
      "Docking_Score_kcal_mol",
      "Heuristic_Binder_Band",
      "Key_Interactions_PLIP",
      "PLIP_Status",
      "Lipinski_Pass",
      "QED",
      "Scoring_Engine",
      "run_id",
    ];
    const available = preferred.filter((c) => columns.includes(c) || rows.some((r) => r[c] != null));
    return available.length ? available : columns.slice(0, 8);
  }, [columns, rows]);

  async function runCompare() {
    if (!stationId || !compareA || !compareB) return;
    setBusy(true);
    setError(null);
    try {
      const data = await api.runsCompare(stationId, compareA, compareB);
      setCompareRows(data.rows || []);
      setCompareWarnings(data.warnings || []);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function backfillPlip() {
    if (!stationId) return;
    setBusy(true);
    setMsg(null);
    setError(null);
    try {
      const res = await api.plipBackfill(stationId);
      setMsg(`PLIP backfill complete — ${res.count} pose(s) filled.`);
      await loadInteractions();
      await loadExportTable();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function pushToBenchling() {
    if (!stationId || !pushRunId || !benchlingConfirm) return;
    setBenchlingBusy(true);
    setBenchlingError(null);
    setBenchlingResult(null);
    try {
      const res = await api.benchlingRunPush(stationId, pushRunId, true);
      if (res.ok) {
        setBenchlingResult(
          res.external_id
            ? `Pushed ${res.ligand_count} hit(s) to Benchling. Id: ${res.external_id}`
            : `Pushed ${res.ligand_count} hit(s) to Benchling.`,
        );
        setMsg(res.external_id ? `Benchling push OK — ${res.external_id}` : "Benchling push OK.");
        const preview = await api.benchlingRunPreview(stationId, pushRunId);
        setBenchlingPreview(preview);
      } else {
        throw new Error(res.error || "Benchling push failed");
      }
    } catch (e) {
      setBenchlingError(e instanceof Error ? e.message : String(e));
    } finally {
      setBenchlingBusy(false);
    }
  }

  async function downloadBeginnerReport() {
    if (!stationId || !selectedRunId) return;
    setBusy(true);
    setError(null);
    try {
      const { blob, filename } = await api.downloadReportPdf(
        stationId,
        "selected",
        selectedRunId,
      );
      setMsg(triggerDownload(blob, filename));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function downloadBeginnerBackup() {
    if (!stationId) return;
    setBusy(true);
    setError(null);
    try {
      const { blob, filename } = await api.downloadStationZip(stationId);
      setMsg(triggerDownload(blob, filename));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function downloadBeginnerTable() {
    if (!stationId || !selectedRunId) return;
    setBusy(true);
    setError(null);
    try {
      const { blob, filename } = await api.downloadReportCsv(
        stationId,
        "selected",
        selectedRunId,
      );
      setMsg(triggerDownload(blob, filename));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  if (!stationId) return <div className="card">Select a station first.</div>;

  if (beginnerMode) {
    const topRows = rows.slice(0, 10);
    const topLigand = String(
      topRows[0]?.Ligand_ID ||
        topRows[0]?.ligand_id ||
        topRows[0]?.Ligand ||
        topRows[0]?.ligand ||
        "",
    );
    return (
      <>
        <div className="hero">
          <h2>Your docking results</h2>
          <p>
            Top-ranked compounds from run{" "}
            <code>{selectedRunId || "loading…"}</code>. This summary never combines runs.
          </p>
        </div>
        {error && <div className="error">{error}</div>}
        {msg && <div className="success">{msg}</div>}

        <div className="card">
          <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap" }}>
            <div>
              <h3 style={{ margin: 0 }}>Top-ranked compounds</h3>
              <p className="muted" style={{ marginBottom: 0 }}>
                More negative docking scores generally rank better within this run.
                This project stays on this PC until you delete it.
              </p>
            </div>
            <div className="row" style={{ flexWrap: "wrap" }}>
              <button
                type="button"
                disabled={busy || !selectedRunId}
                onClick={() => void downloadBeginnerReport()}
              >
                Download report (PDF)
              </button>
              <button
                type="button"
                className="secondary"
                disabled={busy || !selectedRunId}
                onClick={() => void downloadBeginnerTable()}
              >
                Download table (CSV)
              </button>
              <button
                type="button"
                className="secondary"
                disabled={busy}
                onClick={() => void downloadBeginnerBackup()}
              >
                Backup this project (ZIP)
              </button>
            </div>
          </div>
          <div style={{ overflowX: "auto", marginTop: "0.85rem" }}>
            <table>
              <thead>
                <tr>
                  <th>Rank</th>
                  <th>Compound</th>
                  <th>Score (kcal/mol)</th>
                  <th>Target</th>
                </tr>
              </thead>
              <tbody>
                {topRows.map((row, index) => (
                  <tr key={`${String(row.Ligand_ID || row.ligand_id || index)}-${index}`}>
                    <td>{index + 1}</td>
                    <td>{cell(row.Ligand_ID || row.ligand_id || row.Ligand || row.ligand)}</td>
                    <td>
                      {cell(
                        row.Docking_Score_kcal_mol ||
                          row.docking_score ||
                          row.Affinity ||
                          row.affinity ||
                          row.vina_affinity ||
                          row.Score ||
                          row.score,
                      )}
                    </td>
                    <td>{cell(row.Target || row.target || row.Receptor || row.receptor)}</td>
                  </tr>
                ))}
                {!topRows.length && (
                  <tr>
                    <td colSpan={4} className="muted">
                      {busy ? "Loading this run…" : "No ranked compounds were found for this run."}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>

        {poseTargets.length > 0 && (
          <div className="card">
            <h3>Selected pose</h3>
            <p className="muted">
              Showing the best available pose for the top-ranked compound when a matching pose is
              available.
            </p>
            <StructureViewer
              stationId={stationId}
              targets={poseTargets}
              preferredLigand={topLigand}
            />
          </div>
        )}

        <div className="warn-banner">
          <strong>Scientific limitations:</strong> docking scores are computational ranking
          estimates, not measured binding affinities. Review protonation, binding-site choice,
          pose plausibility, and experimental evidence before drawing conclusions.
        </div>

        <div className="card">
          <div className="row" style={{ flexWrap: "wrap" }}>
            <Link
              to={`/results${selectedRunId ? `?runId=${encodeURIComponent(selectedRunId)}` : ""}`}
            >
              Open full Results and advanced tabs
            </Link>
            <Link to="/first-run">Back to guided docking</Link>
          </div>
        </div>
      </>
    );
  }

  const tabs: Array<{ id: TabId; label: string; pro?: boolean }> = [
    { id: "overview", label: "Overview" },
    { id: "hits", label: "Hits" },
    { id: "interactions", label: "Interactions", pro: true },
    { id: "structures", label: "Structures" },
    { id: "compare", label: "Compare", pro: true },
    { id: "analysis", label: "Analysis", pro: true },
  ];

  function toggleMulti(current: string[], value: string, setter: (v: string[]) => void) {
    setter(current.includes(value) ? current.filter((x) => x !== value) : [...current, value]);
  }

  return (
    <>
      <div className="hero">
        <h2>4. Results</h2>
        <p>
          Overview dashboards, screening hits, PLIP / ADMET, pose gallery, run comparison, and
          enrichment / publication tools.
          {isProPlus && <span className="pill pro"> Pro+</span>}
        </p>
      </div>
      {error && <div className="error">{error}</div>}
      {msg && <div className="success">{msg}</div>}

      <div className="card">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <h3 style={{ margin: 0 }}>
            Scope <Tip text={HELP.results_scope} />
          </h3>
          <button
            type="button"
            className="secondary"
            onClick={() => void load()}
            disabled={busy}
            title="Reload run list, hit table, and overview data from the server"
          >
            {busy ? "Refreshing…" : "Refresh"}
          </button>
        </div>
        <div className="row" style={{ marginTop: "0.6rem" }}>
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
                  {r.run_id} ({r.status || "?"})
                </option>
              ))}
            </select>
          )}
          <span className="muted">{total} row(s)</span>
        </div>
        <div className="check-list" style={{ marginTop: "0.6rem" }}>
          <div className="check-row">
            <label className="check-row" style={{ margin: 0 }}>
              <input
                type="checkbox"
                checked={collapseByParent}
                onChange={(e) => setCollapseByParent(e.target.checked)}
              />
              Count one hit per parent compound (collapse tautomers/stereoisomers)
            </label>
            <Tip text="When enabled, only the best-scoring variant per Parent_Ligand_ID is kept for ranking." />
          </div>
          <div className="check-row">
            <label className="check-row" style={{ margin: 0 }}>
              <input
                type="checkbox"
                checked={includeAllEnumerants}
                onChange={(e) => setIncludeAllEnumerants(e.target.checked)}
              />
              Include all enumerated variants (pre-collapse)
            </label>
            <Tip text="Show tautomer/protomer rows from pre-collapse run CSVs when available." />
          </div>
        </div>
        <ul style={{ marginBottom: 0 }}>
          {runs.slice(0, 6).map((r) => (
            <li key={r.run_id}>
              <code>{r.run_id}</code> — {r.status || "unknown"}
            </li>
          ))}
          {!runs.length && <li className="muted">No runs yet.</li>}
        </ul>
      </div>

      <div className="card">
        <h3 style={{ marginTop: 0 }}>
          Push to Benchling{" "}
          <Tip text="Sends docking hit assay results for the scoped run into your Benchling project. Enterprise only — not a full notebook entry." />
        </h3>
        {!elnEnabled ? (
          <p className="muted" style={{ marginBottom: 0 }}>
            Enterprise: push hits to Benchling — assay scores and interaction blurbs for the
            selected run, without copying CSVs. Contact sales to upgrade.
          </p>
        ) : (
          <>
            <p className="muted" style={{ marginTop: 0 }}>
              Creates docking hit assay result rows in your Benchling tenant for{" "}
              {pushRunId ? (
                <>
                  run <code>{pushRunId}</code>
                  {viewScope === "all" ? " (latest run while scope is All)" : ""}.
                </>
              ) : (
                "the scoped run."
              )}{" "}
              See <code>docs/ELN_CONNECTORS.md</code>. Admin dry-run (synthetic demo) stays under
              Admin → ELN.
            </p>
            {!pushRunId ? (
              <p className="muted">No completed run selected — finish a docking run first.</p>
            ) : pushRunStatus && !COMPLETED_STATUSES.has(pushRunStatus) ? (
              <p className="muted">
                Run <code>{pushRunId}</code> status is <code>{pushRunStatus}</code> — push requires
                a completed run. Switch Scope to Selected and pick a finished run.
              </p>
            ) : (
              <div className="row">
                <button
                  type="button"
                  className={benchlingOpen ? "secondary" : undefined}
                  disabled={benchlingBusy}
                  onClick={() => {
                    setBenchlingOpen((v) => !v);
                    setBenchlingConfirm(false);
                    setBenchlingResult(null);
                    setBenchlingError(null);
                  }}
                >
                  {benchlingOpen ? "Hide preview" : "Push to Benchling"}
                </button>
              </div>
            )}
            {benchlingOpen && (
              <div style={{ marginTop: "0.75rem" }}>
                {benchlingBusy && !benchlingPreview && <p className="muted">Loading preview…</p>}
                {benchlingError && <div className="error">{benchlingError}</div>}
                {benchlingResult && <div className="success">{benchlingResult}</div>}
                {benchlingPreview && (
                  <>
                    <p style={{ marginBottom: "0.4rem" }}>
                      Readiness:{" "}
                      {benchlingPreview.ready ? (
                        <span className="tl-good">Benchling enabled and configured</span>
                      ) : (
                        <span className="tl-bad">
                          {benchlingPreview.disabled_reason || "Not ready"}
                        </span>
                      )}
                      {" · "}
                      {benchlingPreview.ligand_count} ligand(s) (cap{" "}
                      {benchlingPreview.max_ligands})
                    </p>
                    {benchlingPreview.last_push?.at && (
                      <p className="muted" style={{ marginTop: 0 }}>
                        Last push: {benchlingPreview.last_push.ok ? "ok" : "failed"} at{" "}
                        {benchlingPreview.last_push.at}
                        {benchlingPreview.last_push.external_id
                          ? ` (${benchlingPreview.last_push.external_id})`
                          : ""}
                      </p>
                    )}
                    {benchlingPreview.sample_ligands.length > 0 && (
                      <div className="table-wrap" style={{ marginBottom: "0.75rem" }}>
                        <table>
                          <thead>
                            <tr>
                              <th>Ligand</th>
                              <th>Affinity</th>
                              <th>Target</th>
                              <th>Interactions</th>
                            </tr>
                          </thead>
                          <tbody>
                            {benchlingPreview.sample_ligands.map((lig) => (
                              <tr key={lig.ligand_name}>
                                <td>{lig.ligand_name}</td>
                                <td>{cell(lig.best_affinity)}</td>
                                <td>{cell(lig.target)}</td>
                                <td className="muted">{cell(lig.interactions_summary)}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                    {benchlingPreview.warnings.map((w) => (
                      <p key={w} className="muted" style={{ margin: "0.25rem 0" }}>
                        {w}
                      </p>
                    ))}
                    <div className="check-list" style={{ marginTop: "0.6rem" }}>
                      <label className="check-row" style={{ margin: 0 }}>
                        <input
                          type="checkbox"
                          checked={benchlingConfirm}
                          onChange={(e) => setBenchlingConfirm(e.target.checked)}
                          disabled={!benchlingPreview.ready || benchlingBusy}
                        />
                        Create assay result rows in our Benchling tenant for this run
                      </label>
                    </div>
                    <div className="row" style={{ marginTop: "0.6rem" }}>
                      <button
                        type="button"
                        disabled={
                          benchlingBusy || !benchlingConfirm || !benchlingPreview.ready
                        }
                        onClick={() => void pushToBenchling()}
                      >
                        {benchlingBusy ? "Pushing…" : "Confirm push to Benchling"}
                      </button>
                    </div>
                  </>
                )}
              </div>
            )}
          </>
        )}
      </div>

      {runNotes && (
        <RunNotesPanel
          notes={runNotes}
          title={viewScope === "all" ? "Latest run notes" : "Run notes"}
        />
      )}
      {!runNotes && runNotesError && (
        <div className="card run-notes">
          <h3>
            Run notes {runNotesRunId ? <code>{runNotesRunId}</code> : null}
          </h3>
          <div className="warn-banner">
            Could not load run notes: {runNotesError}
          </div>
          <p className="muted">
            The API needs a restart to pick up the <code>/notes</code> route. Quit the desktop app,
            choose stop Docker, then reopen — or run{" "}
            <code>docker compose restart docking-pro-api</code> in the project folder.
          </p>
        </div>
      )}

      <div className="tab-bar">
        {tabs.map((t) => (
          <button
            key={t.id}
            type="button"
            className={tab === t.id ? "tab active" : "tab"}
            onClick={() => setTab(t.id)}
          >
            {t.label}
            {t.pro && !isProPlus ? " (Pro+)" : ""}
          </button>
        ))}
      </div>

      {tab === "overview" && (
        <ResultsOverviewPanel
          stationId={stationId}
          viewScope={viewScope}
          selectedRunId={selectedRunId}
        />
      )}

      {tab === "hits" && (
        <>
          <div className="card">
            <h3>
              Filters{" "}
              <Tip text="Client-side filters for target, binder band, status, PAINS, SA, and H-bond." />
            </h3>
            <div className="form-grid">
              <label style={{ gridColumn: "1 / -1" }}>
                Search ligand name
                <input
                  placeholder="Filter ligand / row text"
                  value={filter}
                  onChange={(e) => setFilter(e.target.value)}
                />
              </label>
              <label>
                Require H-bond with residue
                <input
                  placeholder="e.g. A:217"
                  value={hbondResidues}
                  onChange={(e) => setHbondResidues(e.target.value)}
                />
              </label>
            </div>
            {targetOptions.length > 0 && (
              <div style={{ marginTop: "0.6rem" }}>
                <strong>Target</strong>
                <div className="check-list two-col">
                  {targetOptions.map((t) => (
                    <label key={t} className="check-row">
                      <input
                        type="checkbox"
                        checked={targetFilter.includes(t)}
                        onChange={() => toggleMulti(targetFilter, t, setTargetFilter)}
                      />
                      {t}
                    </label>
                  ))}
                </div>
              </div>
            )}
            {bandOptions.length > 0 && (
              <div style={{ marginTop: "0.6rem" }}>
                <strong>Binder strength</strong>
                <div className="check-list two-col">
                  {bandOptions.map((b) => (
                    <label key={b} className="check-row">
                      <input
                        type="checkbox"
                        checked={bandFilter.includes(b)}
                        onChange={() => toggleMulti(bandFilter, b, setBandFilter)}
                      />
                      {b}
                    </label>
                  ))}
                </div>
              </div>
            )}
            {statusOptions.length > 0 && (
              <div style={{ marginTop: "0.6rem" }}>
                <strong>Status</strong>
                <div className="check-list two-col">
                  {statusOptions.map((s) => (
                    <label key={s} className="check-row">
                      <input
                        type="checkbox"
                        checked={statusFilter.includes(s)}
                        onChange={() => toggleMulti(statusFilter, s, setStatusFilter)}
                      />
                      {s}
                    </label>
                  ))}
                </div>
              </div>
            )}
            <div className="check-list" style={{ marginTop: "0.6rem" }}>
              {columns.includes("PAINS_Pass") && (
                <label className="check-row">
                  <input
                    type="checkbox"
                    checked={hidePains}
                    onChange={(e) => setHidePains(e.target.checked)}
                  />
                  Hide PAINS alerts
                </label>
              )}
              {columns.includes("SA_Pass") && (
                <label className="check-row">
                  <input
                    type="checkbox"
                    checked={requireSa}
                    onChange={(e) => setRequireSa(e.target.checked)}
                  />
                  Require synthesizable (SA_Score pass)
                </label>
              )}
            </div>
          </div>

          <div className="card">
            <div className="row" style={{ justifyContent: "space-between" }}>
              <span className="muted">
                Showing {Math.min(filtered.length, showAllHits ? filtered.length : 500)} / {total}
                {filtered.length > 500 && !showAllHits ? " (capped — enable Show all)" : ""}
              </span>
              <div className="check-row">
                <label className="check-row" style={{ margin: 0 }}>
                  <input
                    type="checkbox"
                    checked={showAllHits}
                    onChange={(e) => setShowAllHits(e.target.checked)}
                  />
                  Show all hits (up to 5000)
                </label>
                <Tip text="Loads up to 5000 export rows from the API (opt-in beyond the default 500-row display)." />
              </div>
            </div>
            <div style={{ overflowX: "auto", marginTop: "0.75rem" }}>
              <table>
                <thead>
                  <tr>
                    {hitColumns.map((c) => (
                      <th key={c}>{c.replace(/_/g, " ")}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {(showAllHits ? filtered : filtered.slice(0, 500)).map((r, i) => {
                    const lig = String(r.Ligand_ID || r.ligand_id || r.Ligand || "");
                    const target = String(r.Target || r.target || "");
                    const key = `${lig}@@${target}`;
                    return (
                      <tr
                        key={i}
                        className={detailKey === key ? "row-selected" : undefined}
                        style={{ cursor: "pointer" }}
                        onClick={() => setDetailKey(key)}
                      >
                        {hitColumns.map((c) => (
                          <td key={c} className={c.includes("Band") ? bandClass(r[c]) : undefined}>
                            {cell(r[c])}
                          </td>
                        ))}
                      </tr>
                    );
                  })}
                  {!filtered.length && (
                    <tr>
                      <td colSpan={Math.max(hitColumns.length, 1)} className="muted">
                        No screening rows yet.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>

          <LigandDetailDrawer
            stationId={stationId}
            rows={showAllHits ? filtered : filtered.slice(0, 500)}
            selectedKey={detailKey}
            onSelect={setDetailKey}
          />
        </>
      )}

      {tab === "interactions" && (
        <>
          {!isProPlus && !caps?.features.plip && !caps?.features.admet ? (
            <div className="card">
              <p className="muted" style={{ margin: 0 }}>
                ADMET dashboard and PLIP detail panels require Pro tier or higher.
              </p>
            </div>
          ) : (
            <>
              <div className="card">
                <div className="row" style={{ justifyContent: "space-between" }}>
                  <h3 style={{ margin: 0 }}>PLIP interactions</h3>
                  {caps?.features.plip && (
                    <button type="button" className="secondary" disabled={busy} onClick={() => void backfillPlip()}>
                      Analyze missing PLIP
                    </button>
                  )}
                </div>
                <div style={{ overflowX: "auto", marginTop: "0.75rem" }}>
                  <table>
                    <thead>
                      <tr>
                        <th>Receptor</th>
                        <th>Ligand</th>
                        <th>Status</th>
                        <th>Score</th>
                        <th>Contacts</th>
                        <th>Key interactions</th>
                      </tr>
                    </thead>
                    <tbody>
                      {plipRows.slice(0, showAllHits ? 2000 : 200).map((r, i) => (
                        <tr key={i}>
                          <td>{r.Receptor || "—"}</td>
                          <td>{r.Ligand || "—"}</td>
                          <td className={traffic(r.PLIP_Status)}>{r.PLIP_Status || "—"}</td>
                          <td>{r.Interaction_Score || "—"}</td>
                          <td>{r.Num_Total_Contacts || "—"}</td>
                          <td style={{ maxWidth: 320 }}>{r.Key_Interactions || "—"}</td>
                        </tr>
                      ))}
                      {!plipRows.length && (
                        <tr>
                          <td colSpan={6} className="muted">
                            No PLIP profile yet. Enable PLIP on the Run tab or backfill after docking.
                          </td>
                        </tr>
                      )}
                    </tbody>
                  </table>
                </div>
              </div>
              {(caps?.features.plip || isProPlus) && plipRows.length > 0 && (
                <PlipDetailCard
                  stationId={stationId}
                  plipRows={plipRows}
                  viewScope={viewScope}
                  selectedRunId={viewScope === "selected" ? selectedRunId || null : null}
                />
              )}
              {(caps?.features.admet || isProPlus) && (
                <div className="card">
                  <h3>ADMET dashboard</h3>
                  <p className="muted" style={{ marginTop: 0 }}>
                    Heuristic descriptors only — not regulatory ADMET predictions.
                  </p>
                  <div className="admet-grid">
                    {admetRows.slice(0, 48).map((r, i) => (
                      <div key={i} className="admet-card">
                        <strong>{r.Name || "Ligand"}</strong>
                        <div className="muted">MW {r.MW || "—"} · LogP {r.LogP || "—"} · QED {r.QED || "—"}</div>
                        <div className="row" style={{ gap: "0.4rem", marginTop: "0.35rem" }}>
                          <span className={`pill ${traffic(r.Lipinski)}`}>Lipinski {String(r.Lipinski ?? "—")}</span>
                          <span className={`pill ${traffic(r.heuristic_hERG_risk || r.hERG_risk)}`}>
                            hERG {r.heuristic_hERG_risk || r.hERG_risk || "—"}
                          </span>
                          <span className={`pill ${traffic(r.heuristic_cyp_inhibition_risk || r.cyp_inhibition_risk)}`}>
                            CYP {r.heuristic_cyp_inhibition_risk || r.cyp_inhibition_risk || "—"}
                          </span>
                        </div>
                      </div>
                    ))}
                    {!admetRows.length && <p className="muted">No ADMET profile yet.</p>}
                  </div>
                </div>
              )}
            </>
          )}
        </>
      )}

      {tab === "structures" && (
        <div className="card">
          <h3>Structure viewer / pose gallery</h3>
          <StructureViewer stationId={stationId} targets={poseTargets} />
        </div>
      )}

      {tab === "compare" && (
        <div className="card">
          <h3>Run comparison {caps?.features.run_compare ? "" : "(Pro+)"}</h3>
          {!caps?.features.run_compare ? (
            <p className="muted">
              Compare affinity deltas across two runs requires Pro tier or higher.{" "}
              <a href={upgradeUrl}>Upgrade to Pro — contact sales</a>
            </p>
          ) : runs.length < 2 ? (
            <p className="muted">Need at least two completed runs to compare.</p>
          ) : (
            <>
              <div className="row">
                <label>
                  Baseline
                  <select value={compareA} onChange={(e) => setCompareA(e.target.value)}>
                    {runs.map((r) => (
                      <option key={r.run_id} value={r.run_id}>
                        {r.run_id}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Compare
                  <select value={compareB} onChange={(e) => setCompareB(e.target.value)}>
                    {runs.map((r) => (
                      <option key={r.run_id} value={r.run_id}>
                        {r.run_id}
                      </option>
                    ))}
                  </select>
                </label>
                <button type="button" disabled={busy} onClick={() => void runCompare()}>
                  Compare
                </button>
              </div>
              <p className="muted" style={{ marginTop: "0.5rem", marginBottom: 0 }}>
                Delta = Compare − Baseline (kcal/mol), rounded to 3 decimals. Exact{" "}
                <code>0</code> is common when both runs used the same receptor, ligands, and seed
                (Vina is deterministic) — not a bug. Ligands only in one run show —.
              </p>
              {compareWarnings.map((w) => (
                <div key={w} className="error" style={{ marginTop: "0.6rem" }}>
                  {w}
                </div>
              ))}
              <div style={{ overflowX: "auto", marginTop: "0.75rem" }}>
                <table>
                  <thead>
                    <tr>
                      <th>Ligand</th>
                      <th>Baseline</th>
                      <th>Compare</th>
                      <th>Delta</th>
                    </tr>
                  </thead>
                  <tbody>
                    {compareRows.map((r) => (
                      <tr key={r.Ligand}>
                        <td>{r.Ligand}</td>
                        <td>{cell(r.Baseline_kcal_mol)}</td>
                        <td>{cell(r.Compare_kcal_mol)}</td>
                        <td>{cell(r.Delta_kcal_mol)}</td>
                      </tr>
                    ))}
                    {!compareRows.length && (
                      <tr>
                        <td colSpan={4} className="muted">
                          Pick two runs and click Compare.
                        </td>
                      </tr>
                    )}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      )}

      {tab === "analysis" && (
        <ResultsAnalyticsPanel
          stationId={stationId}
          isProPlus={isProPlus}
          benchmarkEnabled={Boolean(caps?.features.benchmark_pack)}
          medchemEnabled={Boolean(caps?.features.medchem_pack ?? isProPlus)}
          publicationFiguresEnabled={Boolean(caps?.features.publication_figures ?? isProPlus)}
          viewScope={viewScope}
          selectedRunId={selectedRunId}
          previewTarget={previewTarget || poseTargets[0]?.target || ""}
        />
      )}
    </>
  );
}
