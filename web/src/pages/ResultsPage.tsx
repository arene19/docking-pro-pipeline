import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { reconcileFilterSelection } from "../filterReconcile";
import {
  api,
  apiErrorStatus,
  type BenchlingRunPreview,
  type ResultsCapabilities,
  type RunNotes,
  type StationRunSummary,
} from "../api";
import { finishDownload, type DownloadOutcome } from "../download";
import { canStationZip } from "../tierRules";
import { DiverseHitsPanel } from "../components/DiverseHitsPanel";
import { HitsTable } from "../components/HitsTable";
import { ScaffoldDiversityCard } from "../components/ScaffoldDiversityCard";
import {
  DEFAULT_DIVERSITY_VIEW,
  type DiversityView,
  applyDiversityView,
} from "../diversity";
import { ResultsAnalyticsPanel } from "../components/ResultsAnalyticsPanel";
import { ResultsOverviewPanel } from "../components/ResultsOverviewPanel";
import { PoseValiditySummaryCard } from "../components/PoseValiditySummaryCard";
import { poseValidityOf, type PoseValidityState } from "../poseValidity";
import { LigandDetailDrawer } from "../components/LigandDetailDrawer";
import { PlipDetailCard } from "../components/PlipDetailCard";
import { RunNotesPanel } from "../components/RunNotesPanel";
import { StructureViewer } from "../components/StructureViewer";
import { useAppState } from "../state";
import { HELP } from "../helpTips";
import { Tip } from "../Tip";
import { NoStationCard } from "../components/NoStationNotice";
import ErrorNotice from "../components/ErrorNotice";
import { cell, columnLabel } from "../tableFormat";
import { type HitSort, bestFirstDirection, initialHitSort, sortHitRows } from "../hitSort";
import { scoreSizeBias } from "../sizeBias";
import { LIGAND_EFFICIENCY_COLUMN, derivedColumnNames } from "../derivedColumns";

type TabId = "overview" | "hits" | "interactions" | "structures" | "compare" | "analysis";

const COMPLETED_STATUSES = new Set([
  "completed",
  "success",
  "succeeded",
  "completed_with_errors",
]);

/** Job states after which the open Results page reloads. */
const JOB_TERMINAL = new Set(["completed", "completed_with_errors", "failed", "cancelled"]);

function errText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

function formatRunTime(value: unknown): string {
  if (!value) return "";
  const d = new Date(String(value));
  return Number.isNaN(d.getTime()) ? String(value) : d.toLocaleString();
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

/** Run `reconcileFilterSelection` whenever a filter's options change (14#7).
 *
 * Only the previous options live here; the decision itself is pure and lives in
 * `../filterReconcile`, where it is covered by tests.
 */
function useFilterReconciler(
  options: string[],
  selected: string[],
  setSelected: (next: string[]) => void,
): void {
  const previousOptionsRef = useRef<string[] | null>(null);
  const optionsKey = options.join("|");
  useEffect(() => {
    const previous = previousOptionsRef.current;
    previousOptionsRef.current = options;
    if (!options.length) return;
    const resolved = reconcileFilterSelection(previous, options, selected);
    if (resolved.join("|") !== selected.join("|")) setSelected(resolved);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [optionsKey]);
}

export function ResultsPage() {
  const { stationId, tierHint, tierKnown, noteServerTier, jobRun } = useAppState();
  const [searchParams] = useSearchParams();
  const beginnerMode = searchParams.get("mode") === "beginner";
  const urlRunId = searchParams.get("runId") || searchParams.get("run_id") || "";
  const requestedRunId =
    urlRunId || (jobRun?.stationId === stationId ? jobRun.runId : null) || "";
  const isProPlus = tierHint !== "academic";
  const isEnterprise = tierHint === "enterprise";
  const [tab, setTab] = useState<TabId>("overview");
  const [caps, setCaps] = useState<ResultsCapabilities | null>(null);
  const [rows, setRows] = useState<Record<string, unknown>[]>([]);
  const [total, setTotal] = useState(0);
  const [columns, setColumns] = useState<string[]>([]);
  /** null = the API's own engine-aware score order (the default). */
  const [hitSort, setHitSort] = useState<HitSort | null>(null);
  /** True once the user has picked an order; the measured-bias default then stops. */
  const [hitSortTouched, setHitSortTouched] = useState(false);
  const [runs, setRuns] = useState<StationRunSummary[]>([]);
  const [runsLoaded, setRunsLoaded] = useState(false);
  const [runsError, setRunsError] = useState<string | null>(null);
  const [posesError, setPosesError] = useState<string | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  /** The single run the loaded hit rows belong to (null when they span runs). */
  const [scopedRunId, setScopedRunId] = useState<string | null>(null);
  const [gateReasons, setGateReasons] = useState<string[]>([]);
  const exportSeq = useRef(0);
  /** Which table the loaded hit rows are (scope, and the run when the scope is one run). */
  const hitTableKey = useRef<string | null>(null);
  const poseSeq = useRef(0);
  const interactionsSeq = useRef(0);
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
  // `unknown`, not a string: a coded failure has to reach ErrorNotice whole,
  // or its code, its ref and the Report button are lost on the way to the box.
  const [error, setError] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  /** Result of the last download: saved, or the reason nothing was saved. */
  const [dlOutcome, setDlOutcome] = useState<DownloadOutcome | null>(null);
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
  const [compareScoreLabel, setCompareScoreLabel] = useState<string | null>(null);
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
  const [benchlingWarning, setBenchlingWarning] = useState<string | null>(null);
  const [upgradeUrl, setUpgradeUrl] = useState(
    "mailto:arene.docking.support@gmail.com?subject=Arene%20Docking%20Pro%20upgrade",
  );
  const hitLimit = showAllHits ? 5000 : 500;

  const scopeQuery = useMemo(
    () => ({
      view_scope: viewScope,
      selected_run_id: viewScope === "selected" ? selectedRunId || null : null,
    }),
    [viewScope, selectedRunId],
  );
  const scopeReady = viewScope !== "selected" || Boolean(selectedRunId);

  /** Run list + capabilities. Returns the run count, or null when the run list failed. */
  async function loadCore(): Promise<number | null> {
    if (!stationId) return null;
    const [capsRes, runsRes] = await Promise.allSettled([
      api.resultsCapabilities(stationId),
      api.runs(stationId),
    ]);
    if (capsRes.status === "fulfilled") {
      setCaps(capsRes.value);
      noteServerTier(capsRes.value.tier);
    } else setError(capsRes.reason);
    if (runsRes.status === "rejected") {
      setRuns([]);
      setRunsLoaded(false);
      setRunsError(errText(runsRes.reason));
      return null;
    }
    const list = runsRes.value.runs || [];
    setRuns(list);
    setRunsLoaded(true);
    setRunsError(null);
    const runIds = list.map((r) => r.run_id);
    if (runIds.length) {
      // A requested run id that is not in the list stays selected and is labelled unknown.
      setSelectedRunId((prev) => prev || runIds[0]);
      setCompareA((prev) => (prev && runIds.includes(prev) ? prev : runIds[Math.min(1, runIds.length - 1)]));
      setCompareB((prev) => (prev && runIds.includes(prev) ? prev : runIds[0]));
    }
    return runIds.length;
  }

  /** Pose gallery for the current scope (export permission required). */
  async function loadPoses() {
    if (!stationId || !scopeReady) return;
    const seq = ++poseSeq.current;
    try {
      const poses = await api.listPoses(stationId, scopeQuery);
      if (seq !== poseSeq.current) return;
      const targets = poses.targets || [];
      setPoseTargets(targets);
      setPosesError(null);
      const firstTarget = targets[0]?.target || "";
      setPreviewTarget((prev) => (prev && targets.some((t) => t.target === prev) ? prev : firstTarget));
    } catch (e) {
      if (seq !== poseSeq.current) return;
      setPoseTargets([]);
      setPosesError(errText(e));
    }
  }

  /** Hit table. Returns the row total, null when the route failed, undefined when skipped. */
  async function loadExportTable(): Promise<number | null | undefined> {
    if (!stationId || !scopeReady) return undefined;
    const seq = ++exportSeq.current;
    try {
      const data = await api.resultsExport(stationId, {
        ...scopeQuery,
        collapse_by_parent: collapseByParent,
        include_all_enumerants: includeAllEnumerants,
        limit: hitLimit,
      });
      if (seq !== exportSeq.current) return undefined;
      setRows(data.rows || []);
      const n = data.total || 0;
      setTotal(n);
      setColumns(data.columns || []);
      const scoped = data.scoped_run_id || (viewScope === "selected" ? selectedRunId || null : null);
      setScopedRunId(scoped);
      // The order belongs to the table it was chosen on. A different scope or run is a
      // different table (its score column can even run the other way: a Vina kcal/mol
      // energy, lower is better, or GNINA's CNN pK, higher is better), so it opens on
      // its own default and the measured-bias default is decided again for its rows.
      // Reloading the same table (Refresh, row cap, checkboxes) keeps the user's choice.
      // Done here, with the rows, not in an effect on the selectors: until the reply
      // lands `rows` are still the old run's, and the default would be re-applied from them.
      const tableKey = `${viewScope}|${viewScope === "comparable" || viewScope === "all" ? "" : scoped ?? ""}`;
      if (hitTableKey.current !== null && hitTableKey.current !== tableKey) {
        setHitSort(null);
        setHitSortTouched(false);
      }
      hitTableKey.current = tableKey;
      setGateReasons(data.ranking_gate_reasons || []);
      setExportError(null);
      return n;
    } catch (e) {
      if (seq !== exportSeq.current) return undefined;
      // Do not leave the previous scope's rows or count on screen after a failed load.
      setRows([]);
      setTotal(0);
      setColumns([]);
      setScopedRunId(null);
      setGateReasons([]);
      setExportError(errText(e));
      return null;
    }
  }

  async function loadInteractions() {
    if (!stationId || !scopeReady) return;
    const seq = ++interactionsSeq.current;
    try {
      const plip = await api.resultsPlip(stationId, 500, scopeQuery);
      if (seq !== interactionsSeq.current) return;
      setPlipRows(plip.rows || []);
    } catch (e) {
      if (seq !== interactionsSeq.current) return;
      setPlipRows([]);
      setError(e);
    }
    if (caps?.features.admet || isProPlus) {
      try {
        const admet = await api.resultsAdmet(stationId, 500, scopeQuery);
        if (seq !== interactionsSeq.current) return;
        setAdmetRows(admet.rows || []);
      } catch {
        if (seq === interactionsSeq.current) setAdmetRows([]);
      }
    }
  }

  async function load() {
    setBusy(true);
    setError(null);
    try {
      const nRuns = await loadCore();
      const [nHits] = await Promise.all([
        loadExportTable(),
        loadPoses(),
        tab === "interactions" ? loadInteractions() : Promise.resolve(),
      ]);
      const parts = [nRuns == null ? "run list failed to load" : `${nRuns} run(s)`];
      if (nHits === null) parts.push("hit table failed to load");
      else if (nHits !== undefined) parts.push(`${nHits} hit row(s)`);
      setMsg(`Refreshed ${new Date().toLocaleTimeString()} — ${parts.join(", ")}.`);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  useEffect(() => {
    // A new station starts from the requested run (URL or this station's job), not the old one.
    setSelectedRunId(requestedRunId);
    setScopedRunId(null);
    void load();
  }, [stationId]);

  useEffect(() => {
    if (!urlRunId) return;
    setSelectedRunId(urlRunId);
    setViewScope("selected");
  }, [urlRunId]);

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
    void loadPoses();
  }, [viewScope, selectedRunId]);

  useEffect(() => {
    if (tab === "interactions") void loadInteractions();
  }, [tab, stationId, caps?.features.admet, viewScope, selectedRunId]);

  // Reload when this station's job starts a run, finishes, fails, or is cancelled.
  const jobRunHere = jobRun && jobRun.stationId === stationId ? jobRun : null;
  useEffect(() => {
    if (!jobRunHere?.jobId) return;
    if (!JOB_TERMINAL.has(jobRunHere.status)) return;
    void load();
  }, [jobRunHere?.jobId, jobRunHere?.status]);

  useEffect(() => {
    if (!jobRunHere?.runId) return;
    void load();
  }, [jobRunHere?.runId]);

  const runIdSet = useMemo(() => new Set(runs.map((r) => r.run_id)), [runs]);
  const selectedRunUnknown =
    viewScope === "selected" && Boolean(selectedRunId) && runsLoaded && !runIdSet.has(selectedRunId);

  // Notes follow the rows on screen: the selected/latest run, or the one run the table holds.
  const notesRunId =
    viewScope === "selected"
      ? selectedRunId || ""
      : viewScope === "latest"
        ? scopedRunId || ""
        : total > 0
          ? scopedRunId || ""
          : "";
  const notesTitle =
    viewScope === "latest"
      ? "Latest run notes"
      : viewScope === "comparable"
        ? "Run notes (comparable rows)"
        : viewScope === "all"
          ? "Run notes (every row in All is from this run)"
          : "Run notes";

  useEffect(() => {
    if (!stationId) {
      setRunNotes(null);
      setRunNotesError(null);
      setRunNotesRunId("");
      return;
    }
    const runId = notesRunId;
    if (!runId) {
      setRunNotes(null);
      setRunNotesError(null);
      setRunNotesRunId("");
      return;
    }
    setRunNotesRunId(runId);
    setRunNotes(null);
    setRunNotesError(null);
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
        setRunNotesError(
          apiErrorStatus(e) === 404
            ? `Run ${runId} was not found on this station (no run manifest).`
            : `Could not load run notes: ${errText(e)}`,
        );
      });
    return () => {
      cancelled = true;
    };
  }, [stationId, notesRunId]);

  // Push the run the hit table is showing — never a different run from the list.
  // A gate-emptied comparable view shows no run, so there is nothing to push from it.
  const pushRunId =
    viewScope === "selected"
      ? selectedRunId || ""
      : total > 0 || viewScope === "latest"
        ? scopedRunId || ""
        : "";
  const pushRunIdRef = useRef(pushRunId);
  pushRunIdRef.current = pushRunId;

  const pushRunStatus = useMemo(() => {
    if (!pushRunId) return "";
    // The live job knows about an in-progress / cancelled run before the run list is reloaded.
    if (jobRunHere?.runId === pushRunId && jobRunHere.status) {
      const live = jobRunHere.status.toLowerCase();
      if (!COMPLETED_STATUSES.has(live)) return live;
    }
    const fromList = runs.find((r) => r.run_id === pushRunId)?.status;
    return String(fromList || "").toLowerCase();
  }, [pushRunId, runs, jobRunHere?.runId, jobRunHere?.status]);
  const canPush = Boolean(pushRunId) && COMPLETED_STATUSES.has(pushRunStatus);

  const elnEnabled =
    Boolean(caps?.features.eln_connectors) || isEnterprise;

  // Switching runs (or a run leaving the completed state) drops the old preview and result.
  useEffect(() => {
    setBenchlingPreview(null);
    setBenchlingResult(null);
    setBenchlingWarning(null);
    setBenchlingError(null);
    setBenchlingConfirm(false);
  }, [stationId, pushRunId]);

  useEffect(() => {
    if (!canPush) setBenchlingOpen(false);
  }, [canPush]);

  useEffect(() => {
    if (!benchlingOpen || !elnEnabled || !stationId || !pushRunId || !canPush) {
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
  }, [benchlingOpen, elnEnabled, stationId, pushRunId, canPush]);

  /** Whether the Hits table is showing every ranked row or a diverse top-N. */
  const [diversityView, setDiversityView] = useState<DiversityView>(DEFAULT_DIVERSITY_VIEW);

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

  // 14#7: these effects only ever filled an *empty* filter, so a selection made
  // for one run survived a switch of run, scope or station. Rows carrying a
  // target that was not in the old selection were then filtered out and the
  // table read "No rows match the current filters" — or, with several targets,
  // only the new ones vanished and nothing said so. Reconcile instead: keep
  // what the user deselected among options that still exist, and show options
  // that have only just appeared.
  useFilterReconciler(targetOptions, targetFilter, setTargetFilter);
  useFilterReconciler(bandOptions, bandFilter, setBandFilter);
  useFilterReconciler(statusOptions, statusFilter, setStatusFilter);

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

  const sizeBias = useMemo(() => scoreSizeBias(rows), [rows]);

  /** The filtered rows in display order, before the row cap.
   *
   * A diverse top-N is taken from the *sorted* list, because "N per cluster"
   * means the N best of each cluster by whatever the user is sorting on. With
   * the view off this is just the sorted list.
   */
  const diversified = useMemo(
    () => applyDiversityView(sortHitRows(filtered, hitSort), diversityView),
    [filtered, hitSort, diversityView],
  );

  /** Pose-validity verdicts by ligand name, for the 3D viewer.
   *
   * The pose files the viewer loads carry no verdict of their own; it comes
   * from the results rows, which is what this map is for. A ligand with no
   * entry gets no banner — the viewer must not imply a pass it was never told
   * about.
   */
  const validityByLigand = useMemo(() => {
    const map: Record<string, PoseValidityState | null> = {};
    for (const row of rows) {
      const name = String(row.Ligand_ID ?? row.ligand_name ?? "").trim();
      if (!name) continue;
      const state = poseValidityOf(row);
      if (state) map[name] = state;
    }
    return map;
  }, [rows]);

  /** Jump from the overview's pose-validity card to the failing rows.
   *
   * It narrows the existing free-text filter to the encoded failure marker
   * ("<check>=fail" appears in Pose_Validity_Checks on exactly the failing
   * rows), so this is the same operation a user could type by hand. Nothing is
   * dropped from the underlying results — clearing the filter brings every row
   * straight back.
   */
  function showOnlyFailingPoses() {
    setTab("hits");
    setFilter("=fail");
  }

  /** The rows on screen, in the order they are shown.
   *
   * `HitsTable` applies the same `sortHitRows` to render its body (it owns the
   * header controls); re-running a stable sort on already-sorted rows is a
   * no-op, and computing it here keeps the detail drawer's previous/next
   * walking the order the user is actually looking at.
   */
  const visibleHits = useMemo(
    () => sortHitRows(showAllHits ? diversified : diversified.slice(0, 500), hitSort),
    [diversified, showAllHits, hitSort],
  );

  /**
   * Open the hit table on ligand efficiency when THIS run's scores track size.
   *
   * The reasoning, and why the export order is untouched, is in
   * `initialHitSort`. It applies once: the moment the user picks any order
   * themselves (a header, or "Back to score order") their choice stands.
   */
  useEffect(() => {
    if (hitSortTouched || hitSort || !sizeBias.strong) return;
    setHitSort(initialHitSort(true));
  }, [hitSortTouched, hitSort, sizeBias.strong]);

  /** Every order the user picks, from a header or from the bias banner. */
  function changeHitSort(next: HitSort | null) {
    setHitSortTouched(true);
    setHitSort(next);
  }

  /** Switch the hit table to the diverse top-N view (and show it).
   *
   * Deliberately does NOT set `hitSortTouched`. That flag means "the user has
   * chosen an order", and the diverse view is not an order: it re-selects rows
   * and never re-ranks them, as the panel says on screen. Suppressing the
   * measured-bias default here would be the worst of both — the diverse top-N
   * would be taken from the raw score order, i.e. the N largest compounds of
   * each cluster, on exactly the runs where that order is known to be a size
   * order. The two compose instead: on a size-biased run the table opens on
   * ligand efficiency AND thins to distinct chemotypes, and both the bias
   * banner and the diversity panel say so.
   */
  function showDiverseHits() {
    setDiversityView((prev) => ({ ...prev, mode: "diverse" }));
    setTab("hits");
  }

  /** Put the hit table on the size-normalised column (and show it). */
  function sortByLigandEfficiency() {
    changeHitSort({
      column: LIGAND_EFFICIENCY_COLUMN,
      direction: bestFirstDirection(LIGAND_EFFICIENCY_COLUMN),
    });
    setTab("hits");
  }

  const hitColumns = useMemo(() => {
    const preferred = [
      "Ligand_ID",
      "Target",
      "Docking_Score_kcal_mol",
      "Heuristic_Binder_Band",
      // Size-normalised ranking metrics sit next to the score they normalise,
      // so the bias and its correction are read together.
      ...derivedColumnNames(),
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
      setCompareScoreLabel(data.score_label ?? null);
    } catch (e) {
      setError(e);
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
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  async function pushToBenchling() {
    if (!stationId || !pushRunId || !benchlingConfirm || !canPush) return;
    const runId = pushRunId;
    setMsg(null);
    setBenchlingBusy(true);
    setBenchlingError(null);
    setBenchlingResult(null);
    setBenchlingWarning(null);
    try {
      const res = await api.benchlingRunPush(stationId, runId, true);
      if (!res.ok) {
        setBenchlingError(res.error ? `Benchling push failed: ${res.error}` : "Benchling push failed.");
      } else if (!res.ligand_count) {
        setBenchlingWarning(
          `Benchling accepted run ${runId}, but no hit rows were sent — this run has 0 screening rows, so only run metadata was pushed.`,
        );
      } else {
        setBenchlingResult(
          res.external_id
            ? `Pushed ${res.ligand_count} hit(s) to Benchling. Id: ${res.external_id}`
            : `Pushed ${res.ligand_count} hit(s) to Benchling.`,
        );
        setMsg(res.external_id ? `Benchling push OK — ${res.external_id}` : "Benchling push OK.");
      }
    } catch (e) {
      setBenchlingError(errText(e));
    } finally {
      // Re-read the run so "Last push" matches the push that just finished, ok or not.
      try {
        const preview = await api.benchlingRunPreview(stationId, runId);
        if (pushRunIdRef.current === runId) setBenchlingPreview(preview);
      } catch {
        /* keep the error above */
      }
      setBenchlingBusy(false);
    }
  }

  async function downloadBeginnerReport() {
    if (!stationId || !selectedRunId) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.downloadReportPdf(stationId, "selected", selectedRunId);
      setDlOutcome(finishDownload(res, "this run has no report to export."));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  async function downloadBeginnerBackup() {
    if (!stationId) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.downloadStationZip(stationId);
      setDlOutcome(finishDownload(res, "the project backup was empty."));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  async function downloadBeginnerTable() {
    if (!stationId || !selectedRunId) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.downloadReportCsv(stationId, "selected", selectedRunId);
      setDlOutcome(finishDownload(res, "this run has no result rows."));
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  async function downloadScope(kind: "csv" | "sdf") {
    if (!stationId) return;
    const runId = viewScope === "selected" ? selectedRunId || null : null;
    if (viewScope === "selected" && !runId) {
      setDlOutcome({ kind: "notice", text: "Choose a run to export." });
      return;
    }
    setBusy(true);
    setError(null);
    setDlOutcome(null);
    try {
      const res =
        kind === "csv"
          ? await api.downloadReportCsv(stationId, viewScope, runId)
          : await api.downloadPosesSdf(stationId, { view_scope: viewScope, selected_run_id: runId });
      setDlOutcome(
        finishDownload(
          res,
          kind === "csv" ? "this scope has no result rows." : "this scope has no docked poses.",
        ),
      );
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  const gateSentence = gateReasons.length
    ? `Comparable setup is empty because a ranking gate applies: ${gateReasons.join(" ")} Switch Scope to "All runs" or "Selected run" to inspect these rows.`
    : "";
  const emptyHitsText = exportError
    ? `Hit table could not load: ${exportError}`
    : gateSentence
      ? gateSentence
      : rows.length
        ? "No rows match the current filters."
        : selectedRunUnknown
          ? `Run ${selectedRunId} is not in this station's run list.`
          : viewScope === "selected" && selectedRunId
            ? `Run ${selectedRunId} has no hit rows.`
            : runs.length
              ? `No hit rows for this scope (${runs.length} run(s) on this station). Try "Selected run" or "All runs".`
              : runsError
                ? runsError
                : "No screening rows yet.";

  if (!stationId) return <NoStationCard />;

  if (beginnerMode) {
    // Same rule as Export and Streamlit: one-project ZIP is Pro and Enterprise,
    // and only once a server response has said which tier this is.
    const canBeginnerZip =
      tierKnown &&
      canStationZip(tierHint) &&
      caps?.permissions?.station_zip_export !== false;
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
            <code>{selectedRunId || (busy ? "loading…" : "none")}</code>
            {selectedRunUnknown ? " (unknown run — not in this station's run list)" : ""}. This
            summary never combines runs.
          </p>
        </div>
        <ErrorNotice error={error} runId={selectedRunId} onDismiss={() => setError(null)} />
        {msg && <div className="success">{msg}</div>}
        {dlOutcome && (
          <div className={dlOutcome.kind === "success" ? "success" : "warn-banner"}>{dlOutcome.text}</div>
        )}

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
              {canBeginnerZip && (
                <button
                  type="button"
                  className="secondary"
                  disabled={busy}
                  onClick={() => void downloadBeginnerBackup()}
                >
                  Backup this project (ZIP)
                </button>
              )}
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
                      {busy
                        ? "Loading this run…"
                        : exportError
                          ? `Could not load this run: ${exportError}`
                          : selectedRunUnknown
                            ? `Run ${selectedRunId} is not in this station's run list.`
                            : "No ranked compounds were found for this run."}
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>

        {posesError && (
          <div className="card">
            <h3>Selected pose</h3>
            <p className="muted" style={{ margin: 0 }}>
              Pose viewer unavailable: {posesError}
            </p>
          </div>
        )}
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
              validityByLigand={validityByLigand}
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
          Hits, interactions, poses and run comparison for this project.
        </p>
      </div>
      <ErrorNotice error={error} runId={selectedRunId} onDismiss={() => setError(null)} />
      {msg && <div className="success">{msg}</div>}
      {dlOutcome && (
        <div className={dlOutcome.kind === "success" ? "success" : "warn-banner"}>{dlOutcome.text}</div>
      )}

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
        <div className="row" style={{ marginTop: "0.6rem", flexWrap: "wrap" }}>
          <span className="muted">Export this scope:</span>
          <button type="button" className="secondary" disabled={busy} onClick={() => void downloadScope("csv")}>
            Results table (CSV)
          </button>
          <button type="button" className="secondary" disabled={busy} onClick={() => void downloadScope("sdf")}>
            Best poses with scores (SDF)
          </button>
          <Link to="/export">More exports…</Link>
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
              {selectedRunId && !runIdSet.has(selectedRunId) && (
                <option value={selectedRunId}>
                  {selectedRunId} ({runsLoaded ? "unknown — not in this station's run list" : "loading…"})
                </option>
              )}
              {runs.map((r) => (
                <option key={r.run_id} value={r.run_id}>
                  {r.run_id} ({r.status || "?"})
                </option>
              ))}
            </select>
          )}
          <span className="muted">
            {exportError ? "hit table unavailable" : `${total} row(s)`}
          </span>
        </div>
        {selectedRunUnknown && (
          <div className="warn-banner" style={{ marginTop: "0.6rem" }}>
            Run <code>{selectedRunId}</code> is unknown — it is not in this station&apos;s run list.
          </div>
        )}
        {gateSentence && (
          <div className="warn-banner" style={{ marginTop: "0.6rem" }}>
            {gateSentence}
          </div>
        )}
        {exportError && (
          <div className="error" style={{ marginTop: "0.6rem" }}>
            Hit table could not load: {exportError}
          </div>
        )}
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
          {runs.slice(0, 6).map((r) => {
            const finished = formatRunTime(r.completed_at || r.finished_at);
            return (
              <li key={r.run_id}>
                <code>{r.run_id}</code> — {r.status || "unknown"}
                {finished ? <span className="muted"> · finished {finished}</span> : null}
              </li>
            );
          })}
          {!runs.length && runsError && <li className="error-text">{runsError}</li>}
          {!runs.length && !runsError && <li className="muted">{runsLoaded ? "No runs yet." : "Loading runs…"}</li>}
        </ul>
        {posesError && (
          <p className="muted" style={{ marginBottom: 0 }}>
            Pose gallery unavailable: {posesError}
          </p>
        )}
      </div>

      {/* Only shown where the feature is on; other tiers see no upsell box here. */}
      {elnEnabled && (
      <div className="card">
        <h3 style={{ marginTop: 0 }}>
          Push to Benchling{" "}
          <Tip text="Sends docking hit assay results for the scoped run into your Benchling project. Enterprise only — not a full notebook entry." />
        </h3>
          <>
            <p className="muted" style={{ marginTop: 0 }}>
              Creates docking hit assay result rows in your Benchling tenant for{" "}
              {pushRunId ? (
                <>
                  run <code>{pushRunId}</code>
                  {viewScope !== "selected" ? " (the run the hit table is showing)" : ""}.
                </>
              ) : (
                "the scoped run."
              )}{" "}
              See <code>docs/ELN_CONNECTORS.md</code>. Admin dry-run (synthetic demo) stays under
              Admin → ELN.
            </p>
            {!pushRunId ? (
              <p className="muted">
                {total > 0
                  ? "The hit table spans more than one run — switch Scope to Selected run to push one run."
                  : gateReasons.length
                    ? "The comparable view is empty (ranking gate) — switch Scope to Selected run to push one run."
                    : "No completed run in this scope — finish a docking run first."}
              </p>
            ) : !pushRunStatus ? (
              <p className="muted">
                Run <code>{pushRunId}</code> is not in this station&apos;s run list — push needs a
                completed run.
              </p>
            ) : !canPush ? (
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
                    setBenchlingWarning(null);
                    setBenchlingError(null);
                  }}
                >
                  {benchlingOpen ? "Hide preview" : "Push to Benchling"}
                </button>
              </div>
            )}
            {benchlingOpen && canPush && (
              <div style={{ marginTop: "0.75rem" }}>
                {benchlingBusy && !benchlingPreview && <p className="muted">Loading preview…</p>}
                {benchlingError && <div className="error">{benchlingError}</div>}
                {benchlingResult && <div className="success">{benchlingResult}</div>}
                {benchlingWarning && <div className="warn-banner">{benchlingWarning}</div>}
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
                        {formatRunTime(benchlingPreview.last_push.at)}
                        {benchlingPreview.last_push.external_id
                          ? ` (${benchlingPreview.last_push.external_id})`
                          : ""}
                        {benchlingPreview.last_push.ok &&
                        benchlingPreview.last_push.ligand_count === 0
                          ? " — 0 hit rows sent"
                          : ""}
                        {!benchlingPreview.last_push.ok && benchlingPreview.last_push.error
                          ? ` — ${benchlingPreview.last_push.error}`
                          : ""}
                      </p>
                    )}
                    {benchlingPreview.sample_ligands.length > 0 && (
                      <div className="table-wrap" style={{ marginBottom: "0.75rem" }}>
                        <table>
                          <thead>
                            <tr>
                              <th>Ligand</th>
                              <th>Docking score (kcal/mol)</th>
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
      </div>
      )}

      {runNotes && runNotes.run_id === runNotesRunId && (
        <RunNotesPanel notes={runNotes} title={notesTitle} />
      )}
      {!runNotes && runNotesError && (
        <div className="card run-notes">
          <h3>
            {notesTitle} {runNotesRunId ? <code>{runNotesRunId}</code> : null}
          </h3>
          <div className="warn-banner">{runNotesError}</div>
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
            {t.pro && !isProPlus ? <span className="tier-mark" title="Pro and Enterprise">Pro</span> : null}
          </button>
        ))}
      </div>

      {tab === "overview" && (
        <>
          {/* Above the charts: if some of this run's top poses are not
              physically possible, that governs how every figure below should
              be read. */}
          <PoseValiditySummaryCard rows={rows} onShowFailing={showOnlyFailingPoses} />
          <ScaffoldDiversityCard
            rows={rows}
            stationId={stationId}
            viewScope={viewScope}
            selectedRunId={selectedRunId}
            diverseExportEnabled={Boolean(caps?.features.diversity_export ?? isProPlus)}
            upgradeUrl={upgradeUrl}
            onShowDiverseHits={showDiverseHits}
          />
          <ResultsOverviewPanel
            stationId={stationId}
            viewScope={viewScope}
            selectedRunId={selectedRunId}
          />
        </>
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

          <DiverseHitsPanel
            rows={filtered}
            view={diversityView}
            onViewChange={setDiversityView}
            shownCount={visibleHits.length}
          />

          <div className="card">
            <div className="row" style={{ justifyContent: "space-between" }}>
              <span className="muted">
                Showing {Math.min(diversified.length, showAllHits ? diversified.length : 500)} /{" "}
                {total}
                {diversified.length > 500 && !showAllHits ? " (capped — enable Show all)" : ""}
                {diversityView.mode === "diverse"
                  ? ` (diverse top-${diversityView.topN}, ${filtered.length} filtered)`
                  : ""}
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
            {sizeBias.note && (
              <div className="warn-banner" data-testid="hits-size-bias-banner" style={{ marginTop: "0.75rem" }}>
                {sizeBias.note}{" "}
                {hitSort?.column === LIGAND_EFFICIENCY_COLUMN ? (
                  <>
                    This list is sorted by ligand efficiency; the CSV, Excel and PDF exports are
                    unchanged and still come back in score order.{" "}
                    <button type="button" className="linkish" onClick={() => changeHitSort(null)}>
                      Back to score order
                    </button>
                  </>
                ) : (
                  <>
                    <button type="button" className="linkish" onClick={sortByLigandEfficiency}>
                      Sort by ligand efficiency
                    </button>
                    {hitSort && (
                      <>
                        {" · "}
                        <button type="button" className="linkish" onClick={() => changeHitSort(null)}>
                          Back to score order
                        </button>
                      </>
                    )}
                  </>
                )}
              </div>
            )}
            {hitSort && !sizeBias.note && (
              <p className="muted" style={{ marginTop: "0.75rem", marginBottom: 0 }}>
                Sorted by {columnLabel(hitSort.column)}.{" "}
                <button type="button" className="linkish" onClick={() => changeHitSort(null)}>
                  Back to score order
                </button>
              </p>
            )}
            <HitsTable
              rows={visibleHits}
              columns={hitColumns}
              sort={hitSort}
              onSortChange={changeHitSort}
              selectedKey={detailKey}
              onSelect={setDetailKey}
              emptyText={emptyHitsText}
            />
          </div>

          <LigandDetailDrawer
            stationId={stationId}
            rows={visibleHits}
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
                            No PLIP rows for this scope yet. Enable PLIP on the Run tab or backfill after docking.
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
          {posesError ? (
            <p className="muted">Pose gallery unavailable: {posesError}</p>
          ) : (
            <StructureViewer
              stationId={stationId}
              targets={poseTargets}
              validityByLigand={validityByLigand}
            />
          )}
        </div>
      )}

      {tab === "compare" && (
        <div className="card">
          <h3>Run comparison</h3>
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
                Delta = Compare − Baseline ({compareScoreLabel || "kcal/mol"}), rounded to 3 decimals;
                best improvements first
                {compareScoreLabel?.startsWith("CNN") ? " (higher CNN affinity is better)" : ""}. Exact{" "}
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
          rows={rows}
          onSortByEfficiency={sortByLigandEfficiency}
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
