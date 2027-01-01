import { useEffect, useMemo, useRef, useState } from "react";
import {
  api,
  apiErrorStatus,
  finishedJobStatus,
  validationFailureText,
  type MasterConfig,
  type RunNotes,
  type RunPreflight,
} from "../api";
import { RunNotesPanel } from "../components/RunNotesPanel";
import {
  activeLigandNames,
  activeReceptorNames,
  COVALENT_UNAVAILABLE_MESSAGE,
  dockingFormToParams,
  dockingModeHelp,
  formsForRun,
  GNINA_COVALENT_MESSAGE,
  ligandSmilesMap,
  readDockingForm,
  readScoringEngine,
  readWorkflowForm,
  SCORE_SCALE_MESSAGE,
  VINARDO_COVALENT_MESSAGE,
  workflowFormToParams,
  type DockingForm,
  type EnsembleAggregation,
  type WorkflowForm,
} from "../runConfig";
import { JOB_NOT_FOUND, liveJobWord, useAppState } from "../state";
import { HELP } from "../helpTips";
import { LabelWithTip, Tip } from "../Tip";
import { webhookUrlProblem } from "../webhookUrl";
import { BatchPanel } from "../components/BatchPanel";
import { NoStationCard } from "../components/NoStationNotice";
import ErrorNotice from "../components/ErrorNotice";

const TERMINAL_STATUSES = new Set(["completed", "completed_with_errors", "failed", "cancelled", JOB_NOT_FOUND]);
/** 14#4: until the server reports the tier, nothing may be saved or submitted. */
const TIER_UNKNOWN_MESSAGE =
  "Still waiting for the server to report this install's tier — try again in a moment.";

export function RunPage() {
  const {
    stationId,
    tierHint,
    tierKnown,
    noteServerTier,
    jobRun,
    appendJobLog,
    startTrackedJob,
    setJobBusy,
    settleJob,
    clearJobRun,
    licenseStatus,
  } = useAppState();
  const [master, setMaster] = useState<MasterConfig | null>(null);
  const [projectName, setProjectName] = useState("Docking project");
  const [selectedTargets, setSelectedTargets] = useState<Set<string>>(new Set());
  const [selectedLigands, setSelectedLigands] = useState<Set<string>>(new Set());
  const [docking, setDocking] = useState<DockingForm>(readDockingForm({}));
  const [workflow, setWorkflow] = useState<WorkflowForm>(readWorkflowForm({}));
  // `unknown`, not a string: a coded failure has to reach ErrorNotice whole,
  // or its code, its ref and the Report button are lost on the way to the box.
  const [error, setError] = useState<unknown>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [localBusy, setLocalBusy] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [preflight, setPreflight] = useState<RunPreflight | null>(null);
  const [runNotes, setRunNotes] = useState<RunNotes | null>(null);

  const isProPlus = tierHint === "pro" || tierHint === "enterprise";
  const busy = localBusy || Boolean(jobRun?.busy);

  async function loadPreflight(_m?: MasterConfig | null, w?: WorkflowForm, d?: DockingForm) {
    if (!stationId) return;
    const wf = w || workflow;
    const dk = d || docking;
    try {
      const pf = await api.runPreflight(stationId, {
        tautomer_enum: wf.tautomer_enum,
        n_cpu: dk.n_cpu > 0 ? dk.n_cpu : undefined,
        cloud_backend: wf.cloud_backend,
      });
      setPreflight(pf);
    } catch {
      /* non-blocking polish */
    }
  }

  async function load() {
    if (!stationId) return;
    setError(null);
    try {
      const data = await api.getConfig(stationId);
      const m = data.master || {};
      setMaster(m);
      setProjectName(String(m.project_name || "Docking project"));
      // 14#4: before the tier is known, show the saved settings as they are;
      // tier gating (formsForRun) would rewrite a Pro station's to Academic.
      const loaded = tierKnown
        ? formsForRun(readDockingForm(m), readWorkflowForm(m), isProPlus)
        : { docking: readDockingForm(m), workflow: readWorkflowForm(m) };
      const dForm = loaded.docking;
      const wForm = loaded.workflow;
      setDocking(dForm);
      setWorkflow(wForm);
      const receptors = activeReceptorNames(m);
      setSelectedTargets(new Set(receptors));
      const ligands = activeLigandNames(m);
      setSelectedLigands(new Set(ligands));
      await loadPreflight(m, wForm, dForm);
    } catch (e) {
      setError(e);
    }
  }

  useEffect(() => {
    void load();
  }, [stationId]);

  // 14#4: the app asks for the tier once at startup. If that failed (API still
  // starting), keep asking so Save / Start do not stay disabled until a reload.
  useEffect(() => {
    if (tierKnown) return;
    let cancelled = false;
    const t = window.setInterval(() => {
      api
        .clientConfig()
        .then((cfg) => {
          if (!cancelled) noteServerTier(cfg.tier || "academic");
        })
        .catch(() => undefined);
    }, 5000);
    return () => {
      cancelled = true;
      window.clearInterval(t);
    };
  }, [tierKnown, noteServerTier]);

  useEffect(() => {
    if (!stationId || !master) return;
    const t = window.setTimeout(() => void loadPreflight(), 400);
    return () => window.clearTimeout(t);
  }, [stationId, workflow.tautomer_enum, workflow.cloud_backend, docking.n_cpu, selectedLigands.size]);

  // While the station lock is held, re-check it so Start docking enables as soon
  // as the lock file is gone (not only when an unrelated form field changes).
  const lockActive = Boolean(preflight?.pipeline_lock?.active);
  useEffect(() => {
    if (!stationId || !lockActive) return;
    const t = window.setInterval(() => void loadPreflight(), 3000);
    return () => window.clearInterval(t);
  }, [stationId, lockActive]);

  // Clear stale "pipeline already running" banner when the tracked job finishes.
  useEffect(() => {
    if (!stationId) return;
    if (!jobRun) return;
    if (jobRun.busy) return;
    if (!TERMINAL_STATUSES.has(jobRun.status)) {
      return;
    }
    void loadPreflight();
  }, [stationId, jobRun?.busy, jobRun?.status, jobRun?.jobId]);

  // Load run warnings + receptor prep for the just-finished job, or else latest run.
  useEffect(() => {
    if (!stationId) {
      setRunNotes(null);
      return;
    }
    if (jobRun?.busy) return;

    let cancelled = false;
    const load = async () => {
      let runId = jobRun?.runId || null;
      if (
        runId &&
        jobRun &&
        !TERMINAL_STATUSES.has(jobRun.status) &&
        jobRun.status !== "cancelled"
      ) {
        runId = null;
      }
      if (!runId) {
        try {
          const listed = await api.runs(stationId);
          runId = listed.runs?.[0]?.run_id || null;
        } catch {
          runId = null;
        }
      }
      if (!runId || cancelled) {
        if (!cancelled) setRunNotes(null);
        return;
      }
      try {
        const notes = await api.runNotes(stationId, runId);
        if (!cancelled) setRunNotes(notes);
      } catch {
        if (!cancelled) setRunNotes(null);
      }
    };
    void load();
    return () => {
      cancelled = true;
    };
  }, [stationId, jobRun?.runId, jobRun?.busy, jobRun?.status]);

  const logPaneRef = useRef<HTMLPreElement | null>(null);
  useEffect(() => {
    const el = logPaneRef.current;
    if (!el) return;
    // Stick to bottom unless the user scrolled up more than ~80px.
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    if (distanceFromBottom < 80) {
      el.scrollTop = el.scrollHeight;
    }
  }, [jobRun?.logs]);

  const ligandRows = useMemo(() => activeLigandNames(master || {}), [master]);
  const receptorRows = useMemo(() => activeReceptorNames(master || {}), [master]);
  // 14#4: `isProPlus` is false until the tier answer arrives (tierHint starts
  // "academic"), so only apply tier gating once the tier is known.
  const runForms = tierKnown ? formsForRun(docking, workflow, isProPlus) : { docking, workflow };
  // GNINA ships only in the GPU edition; older servers omit the field (treat as available).
  const gninaUnavailable = isProPlus && preflight?.gnina_available === false;
  const gninaBlocked = gninaUnavailable && runForms.docking.scoring_engine === "gnina";
  const gninaCovalent =
    runForms.docking.scoring_engine === "gnina" && runForms.docking.docking_mode === "covalent";
  // Covalent docking is refused on every tier in this build, whatever engine is
  // chosen: the shipped Vina cannot search the tethered conjugate at all.
  const covalentSelected = runForms.docking.docking_mode === "covalent";
  // Vinardo is Pro+ and CPU-only-friendly; consensus needs two engines, so it
  // is refused for covalent runs for the same reason Vinardo itself is.
  const consensusOn = runForms.docking.consensus_scoring;
  const vinardoInRun =
    runForms.docking.scoring_engine === "vinardo" ||
    (consensusOn && runForms.docking.scoring_engine !== "gnina");
  const vinardoCovalent = vinardoInRun && runForms.docking.docking_mode === "covalent";
  const consensusWithGnina = consensusOn && runForms.docking.scoring_engine === "gnina";
  const ensembleTargets = useMemo(
    () =>
      activeReceptorNames(master || {}).filter((name) =>
        Boolean(((master?.receptors || {}) as Record<string, { ensemble_enabled?: boolean }>)[name]
          ?.ensemble_enabled),
      ),
    [master],
  );
  const plipOn = runForms.workflow.run_enable_plip;

  if (!stationId) return <NoStationCard />;

  function toggleLigand(id: string) {
    setSelectedLigands((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function toggleTarget(id: string) {
    setSelectedTargets((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  async function saveSettings() {
    if (!stationId || !master) return;
    setLocalBusy(true);
    setError(null);
    try {
      if (!tierKnown) throw new Error(TIER_UNKNOWN_MESSAGE);
      if (tierHint === "enterprise") {
        const whErr = validateWebhook(workflow.webhook_url);
        if (whErr) throw new Error(whErr);
      }
      const updated = await api.putConfig(stationId, {
        project_name: projectName.trim() || "Docking project",
        docking_params: {
          ...(master.docking_params || {}),
          ...dockingFormToParams(runForms.docking),
        },
        workflow: {
          ...(master.workflow || {}),
          ...workflowFormToParams(runForms.workflow),
        },
      });
      setDocking(runForms.docking);
      setWorkflow(runForms.workflow);
      setMaster(updated.master);
      setMsg("Run settings saved to station config.");
      appendJobLog("Saved run settings to station config.");
    } catch (e) {
      setError(e);
    } finally {
      setLocalBusy(false);
    }
  }

  function buildPayload() {
    if (!tierKnown) throw new Error(TIER_UNKNOWN_MESSAGE);
    if (!master) throw new Error("Config not loaded");
    const targetNames = [...selectedTargets].filter((n) => receptorRows.includes(n));
    if (!targetNames.length) {
      throw new Error("Select at least one active target (Setup tab → Active).");
    }
    const ligands = ligandSmilesMap(master, selectedLigands);
    if (!Object.keys(ligands).length) {
      throw new Error("Select at least one active ligand (Ligands tab → Active).");
    }
    const receptors: Record<string, Record<string, unknown>> = {};
    for (const name of targetNames) {
      const info = (master.receptors || {})[name];
      if (!info) throw new Error(`Unknown receptor: ${name}`);
      receptors[name] = { ...(info as Record<string, unknown>), active: true };
    }
    const docking_params = dockingFormToParams(runForms.docking);
    const workflowParams = workflowFormToParams(runForms.workflow);
    const primary = targetNames[0];
    return {
      station_id: stationId,
      ligands,
      receptor_name: primary,
      receptor_info: receptors[primary],
      receptors,
      docking_params,
      workflow: workflowParams,
      project_name: projectName.trim() || "Docking project",
      enable_plip: Boolean(runForms.workflow.run_enable_plip),
      enable_flexible: Boolean(workflow.run_enable_flexible),
      force_reprotonation: Boolean(workflow.run_force_reprotonation),
      report_current_only: Boolean(workflow.run_report_current_only),
    };
  }

  function rejectGninaCovalent(): boolean {
    if (!gninaCovalent) return false;
    setError(GNINA_COVALENT_MESSAGE);
    setMsg(null);
    return true;
  }

  /** The combinations the dry run refuses, refused here too rather than only shown. */
  function rejectUnsupportedScoring(): boolean {
    if (covalentSelected) {
      setError(COVALENT_UNAVAILABLE_MESSAGE);
      setMsg(null);
      return true;
    }
    if (vinardoCovalent) {
      setError(VINARDO_COVALENT_MESSAGE);
      setMsg(null);
      return true;
    }
    if (consensusWithGnina) {
      setError(
        "Consensus scoring pairs the two physics-based functions (Vina and Vinardo). " +
          "Switch the scoring engine off GNINA to use it.",
      );
      setMsg(null);
      return true;
    }
    return false;
  }

  async function dryRun() {
    if (rejectGninaCovalent() || rejectUnsupportedScoring()) return;
    setLocalBusy(true);
    setError(null);
    setMsg(null);
    try {
      await saveSettingsSilent();
      const payload = buildPayload();
      appendJobLog(
        `Dry-run: targets=${Object.keys(payload.receptors || {}).join(",") || payload.receptor_name}, ligands=${Object.keys(payload.ligands).length}`,
      );
      const result = await api.dryRun(payload);
      if (result.ok) {
        setMsg("Dry-run OK — ready to start docking. Last dry-run: passed (saved on disk).");
        appendJobLog("Dry-run OK (saved on disk)");
        await loadPreflight();
      } else {
        const detail = validationFailureText(result);
        setError(`Dry-run failed: ${detail}`);
        appendJobLog(`Dry-run failed: ${detail}`);
        await loadPreflight();
      }
    } catch (e) {
      setError(e);
    } finally {
      setLocalBusy(false);
    }
  }

  async function saveSettingsSilent() {
    if (!tierKnown) throw new Error(TIER_UNKNOWN_MESSAGE);
    if (!stationId || !master) return;
    const updated = await api.putConfig(stationId, {
      project_name: projectName.trim() || "Docking project",
      docking_params: {
        ...(master.docking_params || {}),
        ...dockingFormToParams(runForms.docking),
      },
      workflow: {
        ...(master.workflow || {}),
        ...workflowFormToParams(runForms.workflow),
      },
    });
    setDocking(runForms.docking);
    setWorkflow(runForms.workflow);
    setMaster(updated.master);
  }

  async function startJob() {
    if (rejectGninaCovalent() || rejectUnsupportedScoring()) return;
    if (preflight?.pipeline_lock?.active) {
      setError(
        preflight.pipeline_lock.message ||
          "Pipeline already running on this station — wait for it to finish or cancel it.",
      );
      return;
    }
    if (preflight?.duplicates?.length) {
      const ok = window.confirm(
        `Duplicate SMILES across active ligands:\n${preflight.duplicates
          .map((d) => d.names.join(", "))
          .join("\n")}\n\nStart anyway?`,
      );
      if (!ok) return;
    }
    setLocalBusy(true);
    setError(null);
    setMsg(null);
    try {
      await saveSettingsSilent();
      const payload = buildPayload();
      appendJobLog(
        `Starting job: targets=${Object.keys(payload.receptors || {}).join(",") || payload.receptor_name}, ligands=${Object.keys(payload.ligands).join(", ")}`,
      );
      const job = await api.submitJob({ ...payload, run_validation: true });
      startTrackedJob(job.job_id, stationId);
      setMsg(`Job ${job.job_id} queued — you can switch tabs; the run keeps going.`);
      await loadPreflight();
    } catch (e) {
      setError(e);
      setJobBusy(false);
    } finally {
      setLocalBusy(false);
    }
  }

  function validateWebhook(url: string): string | null {
    return webhookUrlProblem(url, Boolean(licenseStatus?.production));
  }

  // Clear cancelling flag once the job reaches a terminal status.
  useEffect(() => {
    if (!jobRun?.busy || TERMINAL_STATUSES.has(jobRun.status)) {
      setCancelling(false);
    }
  }, [jobRun?.busy, jobRun?.status]);

  async function cancelJob() {
    if (!jobRun?.jobId) return;
    if (!window.confirm(`Cancel job ${jobRun.jobId}?`)) return;
    setLocalBusy(true);
    setError(null);
    try {
      await api.cancelJob(jobRun.jobId);
      setCancelling(true);
      appendJobLog(`Cancel requested for ${jobRun.jobId} — waiting for worker to stop.`);
      setMsg("Cancelling… waiting for the job to reach a terminal status.");
      // Keep jobRun.busy true so polling continues until cancelled/completed/failed.
    } catch (e) {
      const finished = finishedJobStatus(e);
      if (finished) {
        // Nothing failed: the job had already stopped. Show that, not an error.
        settleJob(jobRun.jobId, finished);
        setMsg(`Job ${jobRun.jobId} is already ${finished}.`);
      } else if (apiErrorStatus(e) === 404) {
        settleJob(jobRun.jobId, JOB_NOT_FOUND, "Job not found");
      } else {
        // The error itself, not its message: a coded failure has to reach
        // ErrorNotice whole for the Report button to carry the code and ref.
        setError(e);
      }
      setCancelling(false);
    } finally {
      setLocalBusy(false);
    }
  }

  return (
    <>
      <div className="hero">
        <h2>3. Run</h2>
        <p>
          Choose targets and ligands, set docking options, then
          dry-run / start. Jobs keep running if you leave this tab.
        </p>
      </div>
      <ErrorNotice error={error} jobId={jobRun?.jobId ?? ""} onDismiss={() => setError(null)} />
      {msg && <div className="success">{msg}</div>}

      {jobRun && !jobRun.busy && jobRun.jobId && TERMINAL_STATUSES.has(jobRun.status) && (
        <div
          className={
            jobRun.status === "completed"
              ? "success"
              : jobRun.status === "completed_with_errors"
                ? "warn-banner"
                : "error"
          }
        >
          {jobRun.status === "completed" && (
            <>Job {jobRun.jobId} completed successfully{jobRun.runId ? ` (run ${jobRun.runId})` : ""}.</>
          )}
          {jobRun.status === "completed_with_errors" && (
            <>
              Job {jobRun.jobId} finished with errors
              {jobRun.error ? `: ${jobRun.error}` : "."} Check Results and the live log.
            </>
          )}
          {jobRun.status === "failed" && (
            <>Job {jobRun.jobId} failed{jobRun.error ? `: ${jobRun.error}` : "."}</>
          )}
          {jobRun.status === "cancelled" && (
            <>Job {jobRun.jobId} cancelled{jobRun.error ? `: ${jobRun.error}` : "."}</>
          )}
          {jobRun.status === JOB_NOT_FOUND && <>Job not found: {jobRun.jobId}. Polling stopped.</>}
        </div>
      )}

      {runNotes && <RunNotesPanel notes={runNotes} />}

      {tierHint === "academic" && (
        <p className="muted">
          Academic tier: Vina scoring only, fpocket pocket detection. Upgrade to Pro for Vinardo
          plus consensus ranking (second physics-based scoring function, no GPU needed), GNINA,
          PLIP, batch CSV screening, ensemble docking, and deeper analysis.
        </p>
      )}

      {preflight?.duplicates?.map((d) => (
        <div key={d.canonical} className="warn-banner">
          Duplicate SMILES detected across active ligands: {d.names.join(", ")}
        </div>
      ))}

      {preflight?.pipeline_lock?.active && (
        <div className="warn-banner">
          {preflight.pipeline_lock.message || "Pipeline already running on this station."}
        </div>
      )}

      {preflight && (preflight.receptor_prep?.length > 0 || preflight.complexity) && (
        <div className="card">
          <h3>Pre-run checks</h3>
          {preflight.receptor_prep?.length > 0 && (
            <>
              <strong>Receptor prep quality (prior runs)</strong>
              <ul className="prep-list">
                {preflight.receptor_prep.map((r) => (
                  <li key={r.target}>
                    <span className={`prep-badge ${r.level}`}>{r.label}</span> {r.target} — {r.blurb}
                    {r.heterogens_stripped?.length > 0 && (
                      <div className="warn-text">
                        Cofactors/metals removed: {r.heterogens_stripped.join(", ")}
                      </div>
                    )}
                    {r.cofactor_conflict && (
                      <div className="error-text">
                        Cofactor conflict — require_cofactors is enabled but heterogens were stripped.
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            </>
          )}
          {preflight.complexity && (
            <>
              <strong style={{ display: "block", marginTop: "0.75rem" }}>
                Pre-run computational load
              </strong>
              <div className="metric-row">
                <div>
                  <div className="metric-val">{preflight.complexity.active_ligands}</div>
                  <div className="muted">Active ligands</div>
                </div>
                <div>
                  <div className="metric-val">×{preflight.complexity.protonation_multiplier}</div>
                  <div className="muted">Protonation</div>
                </div>
                <div>
                  <div className="metric-val">×{preflight.complexity.tautomer_multiplier}</div>
                  <div className="muted">Tautomers</div>
                </div>
                <div>
                  <div className="metric-val">×{preflight.complexity.receptor_conformations}</div>
                  <div className="muted">Receptor confs</div>
                </div>
                <div>
                  <div className="metric-val">{preflight.complexity.total_tasks.toLocaleString()}</div>
                  <div className="muted">Total tasks</div>
                </div>
                {preflight.complexity.eta_seconds_low != null &&
                  preflight.complexity.eta_seconds_high != null && (
                    <div>
                      <div className="metric-val">
                        ~{Math.max(1, Math.round(preflight.complexity.eta_seconds_low / 60))}–
                        {Math.max(1, Math.round(preflight.complexity.eta_seconds_high / 60))} min
                      </div>
                      <div className="muted">ETA band</div>
                    </div>
                  )}
              </div>
              {preflight.complexity.eta_caption ? (
                <p className="muted" style={{ marginBottom: 0 }}>
                  {preflight.complexity.eta_caption}
                </p>
              ) : (
                <p className="muted" style={{ marginBottom: 0 }}>
                  Task-count proxy only — not wall-clock or cloud cost. Omits conformer generation,
                  exhaustiveness, PLIP, and GNINA CNN work.
                </p>
              )}
              {preflight.complexity_warnings?.map((w) => (
                <div key={w} className="warn-banner" style={{ marginTop: "0.5rem" }}>
                  {w}
                </div>
              ))}
            </>
          )}
        </div>
      )}

      <div className="card">
        <h3>What to dock</h3>
        <div className="form-grid">
          <label>
            Project name
            <input value={projectName} onChange={(e) => setProjectName(e.target.value)} />
          </label>
        </div>
        <div style={{ marginTop: "0.85rem" }}>
          <div className="row" style={{ justifyContent: "space-between" }}>
            <strong>
              Targets ({selectedTargets.size} selected)
              <Tip text="Select one or more Active targets for a multi-target run in a single job." />
            </strong>
            <div className="row">
              <button
                type="button"
                className="secondary"
                onClick={() => setSelectedTargets(new Set(receptorRows))}
              >
                Select all
              </button>
              <button type="button" className="secondary" onClick={() => setSelectedTargets(new Set())}>
                Clear
              </button>
            </div>
          </div>
          <div className="check-list">
            {receptorRows.map((name) => (
              <label key={name} className="check-row">
                <input
                  type="checkbox"
                  checked={selectedTargets.has(name)}
                  onChange={() => toggleTarget(name)}
                />
                <span>{name}</span>
              </label>
            ))}
            {!receptorRows.length && (
              <p className="muted">No active targets — enable them on the Setup tab.</p>
            )}
          </div>
        </div>
        <div style={{ marginTop: "0.85rem" }}>
          <div className="row" style={{ justifyContent: "space-between" }}>
            <strong>Ligands ({selectedLigands.size} selected)</strong>
            <div className="row">
              <button
                type="button"
                className="secondary"
                onClick={() => setSelectedLigands(new Set(ligandRows))}
              >
                Select all
              </button>
              <button type="button" className="secondary" onClick={() => setSelectedLigands(new Set())}>
                Clear
              </button>
              <button type="button" className="secondary" onClick={() => void load()}>
                Reload library
              </button>
            </div>
          </div>
          <div className="check-list">
            {ligandRows.map((id) => (
              <label key={id} className="check-row">
                <input
                  type="checkbox"
                  checked={selectedLigands.has(id)}
                  onChange={() => toggleLigand(id)}
                />
                <span>{id}</span>
              </label>
            ))}
            {!ligandRows.length && (
              <p className="muted">No active ligands — add/enable them on the Ligands tab.</p>
            )}
          </div>
        </div>
      </div>

      <div className="card">
        <h3>Docking parameters</h3>
        <div className="form-grid">
          <label>
            <LabelWithTip tip={HELP.exhaustiveness}>
              Exhaustiveness
            </LabelWithTip>
            <input
              type="number"
              min={4}
              max={64}
              value={docking.exhaustiveness}
              onChange={(e) => setDocking({ ...docking, exhaustiveness: Number(e.target.value) })}
            />
          </label>
          <label>
            <LabelWithTip tip={HELP.num_modes}>
              Number of poses
            </LabelWithTip>
            <input
              type="number"
              min={1}
              max={32}
              value={docking.num_modes}
              onChange={(e) => setDocking({ ...docking, num_modes: Number(e.target.value) })}
            />
          </label>
          <label>
            <LabelWithTip tip={HELP.energy_range}>
              ΔG range (kcal/mol)
            </LabelWithTip>
            <input
              type="number"
              step={0.5}
              value={docking.energy_range}
              onChange={(e) => setDocking({ ...docking, energy_range: Number(e.target.value) })}
            />
          </label>
          <label>
            <LabelWithTip tip={HELP.min_rmsd}>
              Pose min RMSD (Å)
            </LabelWithTip>
            <input
              type="number"
              step={0.1}
              value={docking.min_rmsd}
              onChange={(e) => setDocking({ ...docking, min_rmsd: Number(e.target.value) })}
            />
          </label>
          <label>
            <LabelWithTip tip={HELP.num_conformers}>
              Conformers / ligand
            </LabelWithTip>
            <input
              type="number"
              value={docking.num_conformers}
              onChange={(e) => setDocking({ ...docking, num_conformers: Number(e.target.value) })}
            />
          </label>
          <label>
            <LabelWithTip tip="Seed for conformer generation — same seed makes runs more reproducible.">
              Random seed
            </LabelWithTip>
            <input
              type="number"
              value={docking.random_seed}
              onChange={(e) => setDocking({ ...docking, random_seed: Number(e.target.value) })}
            />
          </label>
          <label>
            <LabelWithTip tip={HELP.n_cpu}>
              CPU cores (0 = all)
            </LabelWithTip>
            <input
              type="number"
              min={0}
              value={docking.n_cpu}
              onChange={(e) => setDocking({ ...docking, n_cpu: Number(e.target.value) })}
            />
          </label>
          <label>
            <LabelWithTip tip={HELP.dock_timeout_s}>
              Dock timeout (s)
            </LabelWithTip>
            <input
              type="number"
              value={docking.dock_timeout_s}
              onChange={(e) => setDocking({ ...docking, dock_timeout_s: Number(e.target.value) })}
            />
          </label>
          <label>
            <LabelWithTip tip="Vina: classical docking for quick tests, Academic, and a valid paper baseline. Vinardo (Pro+): a second physics-based function with re-fitted terms — runs on CPU, no GPU needed; its kcal/mol are NOT Vina kcal/mol and the Vina binder band is suppressed for it. GNINA (Pro+): CNN ranking on the same protein after the pocket/redock looks sane. Use one engine per ranking table. Scores are not Kd/IC50 and do not compare across proteins. Academic is Vina only. GNINA needs the GPU edition (NVIDIA GPU); the standard CPU edition is Vina only.">
              Scoring engine {isProPlus ? "" : "(Pro+)"}
            </LabelWithTip>
            <select
              disabled={!isProPlus}
              value={runForms.docking.scoring_engine}
              onChange={(e) =>
                setDocking({ ...docking, scoring_engine: readScoringEngine(e.target.value) })
              }
            >
              <option value="vina">AutoDock Vina</option>
              <option value="vinardo">Vinardo (Pro+, runs on CPU)</option>
              <option value="gnina" disabled={gninaUnavailable}>
                {gninaUnavailable ? "GNINA (GPU edition only)" : "GNINA (AI rescoring)"}
              </option>
            </select>
          </label>
          {gninaUnavailable && (
            <p className={runForms.docking.scoring_engine === "gnina" ? "error-text" : "muted"} style={{ gridColumn: "1 / -1", margin: 0 }}>
              GNINA needs the GPU edition of Arene Docking (a computer with an NVIDIA GPU). This
              installation is the standard CPU edition, so runs use AutoDock Vina.
            </p>
          )}
          <p className="muted" style={{ gridColumn: "1 / -1", margin: 0 }}>
            Vina = quick tests and a valid paper baseline. GNINA (Pro+) = CNN ranking after redock
            looks sane. Switch to GNINA, then hover ? on AI scoring mode: rescore (use this),
            refinement (slow), none (no CNN), all (skip). Do not mix engines in one table.
          </p>
          {runForms.docking.scoring_engine === "gnina" && (
            <>
              {preflight && (
                <p className={preflight.gnina_gpu ? "success-text" : "muted"} style={{ gridColumn: "1 / -1" }}>
                  {preflight.gnina_gpu
                    ? "GPU acceleration is active — AI refinement runs faster."
                    : "AI scoring runs on CPU. Use rescore for tests and screens; refinement and all take much longer."}
                </p>
              )}
              <label>
                <LabelWithTip tip="How much CNN GNINA uses (this does not turn GNINA on). rescore (default): dock classically, then CNN re-ranks poses — fastest CNN; use for a quick GNINA test and most papers. refinement: CNN also nudges poses after search — about 10x slower than rescore, similar pose quality; skip for first screens. none: CNN off (switch Scoring engine back to Vina instead). all: CNN at every step — extremely slow, not recommended. Do not mix modes in one ranking table.">
                  AI scoring mode
                </LabelWithTip>
                <select
                  value={docking.cnn_scoring}
                  onChange={(e) => setDocking({ ...docking, cnn_scoring: e.target.value })}
                >
                  <option value="rescore">rescore (recommended)</option>
                  <option value="refinement">refinement (slow)</option>
                  <option value="none">none (no CNN)</option>
                  <option value="all">all (not recommended)</option>
                </select>
              </label>
              <label>
                <LabelWithTip tip="Leave default (GNINA built-in ensemble) unless you trained a custom CNN. A different model is a different score scale — do not mix models in one CSV.">
                  CNN model
                </LabelWithTip>
                <input
                  value={docking.cnn_model}
                  onChange={(e) => setDocking({ ...docking, cnn_model: e.target.value || "default" })}
                  placeholder="default"
                />
              </label>
              {["refinement", "all"].includes(docking.cnn_scoring) && preflight && !preflight.gnina_gpu && (
                <p className="muted" style={{ gridColumn: "1 / -1", margin: 0 }}>
                  Refinement can take several minutes per ligand on CPU. Try Rescore first if runs feel too
                  slow.
                </p>
              )}
            </>
          )}
          <label>
            <LabelWithTip tip="Dock every ligand a second time with the other physics-based scoring function, then rank by the consensus of the two rank orders. Ranks are aggregated, never scores. Roughly doubles dock time — see Pre-run computational load above. Not a default.">
              Consensus scoring {isProPlus ? "" : "(Pro+)"}
            </LabelWithTip>
            <select
              disabled={!isProPlus || runForms.docking.scoring_engine === "gnina"}
              value={runForms.docking.consensus_scoring ? "on" : "off"}
              onChange={(e) =>
                setDocking({ ...docking, consensus_scoring: e.target.value === "on" })
              }
            >
              <option value="off">Off (one scoring function)</option>
              <option value="on">On (Vina + Vinardo rank consensus)</option>
            </select>
          </label>
          {consensusOn && (
            <label>
              <LabelWithTip tip="mean_rank (Borda): the mean of a ligand's per-engine ranks — uses the whole ordering, so the mid-list stays meaningful. reciprocal_rank (RRF): weights the head of each list heavily and compresses the rest; pick it only if you care about the top few.">
                Rank aggregation
              </LabelWithTip>
              <select
                value={runForms.docking.consensus_method}
                onChange={(e) =>
                  setDocking({
                    ...docking,
                    consensus_method:
                      e.target.value === "reciprocal_rank" ? "reciprocal_rank" : "mean_rank",
                  })
                }
              >
                <option value="mean_rank">Mean rank / Borda (recommended)</option>
                <option value="reciprocal_rank">Reciprocal rank (RRF)</option>
              </select>
            </label>
          )}
          {(runForms.docking.scoring_engine === "vinardo" || consensusOn) && (
            <p className="muted" style={{ gridColumn: "1 / -1", margin: 0 }}>
              {SCORE_SCALE_MESSAGE} Rank_Disagreement reports the spread of the per-engine ranks —
              a ligand both functions put 3rd is a different proposition from one they rank 1st and
              40th. Consensus improves enrichment on average; it does not calibrate affinity. Where
              the consensus columns live: the run’s screening_results.csv file and the Python API.
              They are not in this app’s results table or its CSV, Excel and PDF exports, because
              consensus is off by default and an exported column is filled on every row — see
              docs/decisions/DERIVED_COLUMN_SURFACES.md.
            </p>
          )}
          {consensusOn && preflight?.complexity?.scoring_engine_multiplier != null &&
            preflight.complexity.scoring_engine_multiplier > 1 && (
              <p className="warn-text" style={{ gridColumn: "1 / -1", margin: 0 }}>
                Consensus docks every ligand {preflight.complexity.scoring_engine_multiplier}× (
                {(preflight.complexity.scoring_engines || []).join(" + ")}):{" "}
                {preflight.complexity.total_tasks.toLocaleString()} tasks in total.
              </p>
            )}
          {consensusWithGnina && (
            <p className="error" style={{ gridColumn: "1 / -1", margin: 0 }}>
              Consensus scoring pairs the two physics-based functions (Vina and Vinardo). Switch the
              scoring engine off GNINA to use it.
            </p>
          )}
          {ensembleTargets.length > 0 && (
            <label>
              <LabelWithTip tip="How the per-frame scores of an ensemble receptor collapse to one number. mean (default): the average across frames; the retained pose is the frame nearest it. best: the best-scoring frame — optimistic, the reported score improves as frames are added even when binding does not. worst: a conservative lower bound. Every mode reports ensemble_score_spread next to the score.">
                Ensemble frame score
              </LabelWithTip>
              <select
                value={runForms.docking.ensemble_scoring}
                onChange={(e) =>
                  setDocking({
                    ...docking,
                    ensemble_scoring: e.target.value as EnsembleAggregation,
                  })
                }
              >
                <option value="mean">Mean across frames (recommended)</option>
                <option value="best">Best frame (optimistic)</option>
                <option value="worst">Worst frame (conservative)</option>
              </select>
            </label>
          )}
          {ensembleTargets.length > 0 && runForms.docking.ensemble_scoring === "best" && (
            <p className="warn-text" style={{ gridColumn: "1 / -1", margin: 0 }}>
              Best-of-N across receptor frames inflates the headline score: adding frames improves
              it whether or not the ligand binds better. Read ensemble_score_spread alongside it.
            </p>
          )}
          <label>
            <LabelWithTip tip={dockingModeHelp(runForms.docking.scoring_engine)}>
              Docking mode {isProPlus ? "" : "(Pro+)"}
            </LabelWithTip>
            <select
              disabled={!isProPlus}
              value={runForms.docking.docking_mode}
              onChange={(e) =>
                setDocking({
                  ...docking,
                  docking_mode: e.target.value === "covalent" ? "covalent" : "standard",
                })
              }
            >
              <option value="standard">Standard</option>
              <option value="covalent">Covalent (not in this build)</option>
            </select>
          </label>
          {covalentSelected && (
            <p className="error" style={{ gridColumn: "1 / -1", margin: 0 }}>
              {COVALENT_UNAVAILABLE_MESSAGE}
            </p>
          )}
          {gninaCovalent && (
            <p className="error" style={{ gridColumn: "1 / -1", margin: 0 }}>
              {GNINA_COVALENT_MESSAGE}
            </p>
          )}
          {vinardoCovalent && (
            <p className="error" style={{ gridColumn: "1 / -1", margin: 0 }}>
              {VINARDO_COVALENT_MESSAGE}
            </p>
          )}
        </div>
      </div>

      <div className="card">
        <h3>Workflow options</h3>
        <div className="check-list two-col">
          <label className="check-row">
            <input
              type="checkbox"
              checked={workflow.physiological_protonation}
              onChange={(e) =>
                setWorkflow({ ...workflow, physiological_protonation: e.target.checked })
              }
            />
            Physiological pH protonation (Dimorphite-DL)
            <Tip text="Enumerate protonation states near physiological pH before docking." />
          </label>
          <label className="check-row">
            <input
              type="checkbox"
              checked={workflow.protonation_dominant_only}
              disabled={!workflow.physiological_protonation}
              onChange={(e) =>
                setWorkflow({ ...workflow, protonation_dominant_only: e.target.checked })
              }
            />
            Dock dominant protomer only
            <Tip text={HELP.protonation_dominant_only} />
          </label>
          <label className="check-row">
            <input
              type="checkbox"
              checked={workflow.run_force_reprotonation}
              onChange={(e) =>
                setWorkflow({ ...workflow, run_force_reprotonation: e.target.checked })
              }
            />
            Force re-protonation
            <Tip text={HELP.force_reprotonation} />
          </label>
          <label className="check-row">
            <input
              type="checkbox"
              checked={workflow.run_enable_flexible}
              onChange={(e) => setWorkflow({ ...workflow, run_enable_flexible: e.target.checked })}
            />
            Flexible side-chain docking
            <Tip text={HELP.enable_flexible} />
          </label>
          <label className="check-row">
            <input
              type="checkbox"
              checked={workflow.allow_flexible_rigid_fallback}
              disabled={!workflow.run_enable_flexible}
              onChange={(e) =>
                setWorkflow({ ...workflow, allow_flexible_rigid_fallback: e.target.checked })
              }
            />
            Allow rigid fallback if flexible prep fails
            <Tip text="Off (default): if Meeko flexible receptor prep fails for a target, abort the run. On: dock that receptor rigidly and record a run warning." />
          </label>
          <label className="check-row">
            <input
              type="checkbox"
              checked={runForms.workflow.tautomer_enum}
              disabled={!isProPlus}
              onChange={(e) => setWorkflow({ ...workflow, tautomer_enum: e.target.checked })}
            />
            Enumerate tautomers before docking {isProPlus ? "" : "(Pro+)"}
            <Tip text="Generate tautomer forms of each ligand and dock them (Pro+)." />
          </label>
          <label className="check-row">
            <input
              type="checkbox"
              checked={plipOn}
              disabled={!isProPlus}
              onChange={(e) =>
                setWorkflow({
                  ...workflow,
                  run_enable_plip: e.target.checked,
                  post_dock_enforce_hbond: e.target.checked
                    ? workflow.post_dock_enforce_hbond
                    : false,
                })
              }
            />
            Run PLIP interaction profiling {isProPlus ? "" : "(Pro+)"}
            <Tip text={HELP.enable_plip} />
          </label>
          <label className="check-row">
            <input
              type="checkbox"
              checked={workflow.pre_dock_filter_pains}
              onChange={(e) =>
                setWorkflow({ ...workflow, pre_dock_filter_pains: e.target.checked })
              }
            />
            Pre-dock PAINS filter
            <Tip text="Skip ligands matching PAINS substructures before docking." />
          </label>
          <label className="check-row">
            <input
              type="checkbox"
              checked={workflow.pre_dock_filter_sa}
              onChange={(e) =>
                setWorkflow({ ...workflow, pre_dock_filter_sa: e.target.checked })
              }
            />
            Filter by synthetic accessibility (SA)
            <Tip text="Skip hard-to-synthesize ligands before docking (Ertl SA). Turn off for known actives, fragments, or SAR. SA is still computed for results/export either way." />
          </label>
          <label className="check-row">
            <input
              type="checkbox"
              checked={workflow.run_report_current_only}
              onChange={(e) =>
                setWorkflow({ ...workflow, run_report_current_only: e.target.checked })
              }
            />
            Summary report: this run only
            <Tip text={HELP.report_current_only} />
          </label>
          <label className="check-row">
            <input
              type="checkbox"
              checked={runForms.workflow.post_dock_enforce_hbond}
              disabled={!isProPlus}
              onChange={(e) =>
                setWorkflow({ ...workflow, post_dock_enforce_hbond: e.target.checked })
              }
            />
            Enforce H-bond pharmacophore after docking {isProPlus ? "" : "(Pro+)"}
            <Tip
              text={
                plipOn
                  ? "Require poses to keep H-bonds to listed residues. The PLIP box is checked, and this run will execute PLIP."
                  : "Require poses to keep H-bonds to listed residues. The PLIP box is off, and this run will not execute PLIP."
              }
            />
          </label>
        </div>
        <div className="form-grid" style={{ marginTop: "0.75rem" }}>
          <label>
            <LabelWithTip tip="Reject ligands harder to synthesize than this SA_Score before docking (only when SA filter is on).">
              Max SA_Score (pre-dock)
            </LabelWithTip>
            <input
              type="number"
              step={0.5}
              min={1}
              max={10}
              disabled={!workflow.pre_dock_filter_sa}
              value={workflow.pre_dock_max_sa}
              onChange={(e) =>
                setWorkflow({ ...workflow, pre_dock_max_sa: Number(e.target.value) })
              }
            />
          </label>
          <label>
            <LabelWithTip tip={HELP.results_policy}>
              Results handling
            </LabelWithTip>
            <select
              value={workflow.results_policy}
              onChange={(e) => setWorkflow({ ...workflow, results_policy: e.target.value })}
            >
              <option value="additive">additive</option>
              <option value="replace_run">replace_run</option>
              <option value="fresh">fresh</option>
            </select>
          </label>
          {tierHint === "enterprise" && (
            <label>
              <LabelWithTip tip="Enterprise cloud offload for batch CSV queue (Slurm or AWS Batch).">
                Cloud backend
              </LabelWithTip>
              <select
                value={workflow.cloud_backend}
                onChange={(e) =>
                  setWorkflow({
                    ...workflow,
                    cloud_backend: e.target.value as "local" | "slurm" | "aws",
                  })
                }
              >
                <option value="local">local</option>
                <option value="slurm">slurm</option>
                <option value="aws">aws</option>
              </select>
            </label>
          )}
          {tierHint === "enterprise" && (
            <label style={{ gridColumn: "1 / -1" }}>
              <LabelWithTip tip="HTTPS webhook notified on job completion/failure (Slack/Teams incoming webhooks or custom endpoints).">
                Completion webhook URL (Enterprise)
              </LabelWithTip>
              <input
                type="url"
                placeholder="https://hooks.example.com/..."
                title={
                  licenseStatus?.production
                    ? "A public https address. http and localhost addresses are refused on this install."
                    : undefined
                }
                value={workflow.webhook_url}
                onChange={(e) => setWorkflow({ ...workflow, webhook_url: e.target.value })}
              />
            </label>
          )}
          <label style={{ gridColumn: "1 / -1" }}>
            <LabelWithTip tip="Residue ids that must form H-bonds (e.g. SER16, HIS35). Used with post-dock pharmacophore enforcement.">
              Required H-bond residues (pharmacophore)
            </LabelWithTip>
            <input
              placeholder="e.g. SER16, HIS35"
              value={workflow.required_hbond_residues}
              onChange={(e) =>
                setWorkflow({ ...workflow, required_hbond_residues: e.target.value })
              }
            />
          </label>
        </div>
      </div>

      <div className="card row">
        <span className="btn-with-tip">
          <button type="button" className="secondary" disabled={busy || !tierKnown} onClick={() => void saveSettings()}>
            Save run settings
          </button>
          <Tip text={HELP.save_run_settings} />
        </span>
        <span className="btn-with-tip">
          <button
            type="button"
            disabled={
              busy || !tierKnown || gninaCovalent || gninaBlocked || vinardoCovalent || consensusWithGnina
            }
            onClick={() => void dryRun()}
          >
            Dry-run validation
          </button>
          <Tip text={HELP.dry_run_validation} />
        </span>
        <span className="btn-with-tip">
          <button
            type="button"
            disabled={
              busy ||
              !tierKnown ||
              gninaCovalent ||
              gninaBlocked ||
              vinardoCovalent ||
              consensusWithGnina ||
              Boolean(preflight?.pipeline_lock?.active)
            }
            onClick={() => void startJob()}
          >
            Start docking
          </button>
          <Tip text={HELP.start_docking} />
        </span>
        {!tierKnown && <span className="muted">{TIER_UNKNOWN_MESSAGE}</span>}
        {jobRun?.busy && jobRun.jobId && (
          <button
            type="button"
            className="danger"
            disabled={localBusy || cancelling}
            onClick={() => void cancelJob()}
          >
            {cancelling ? "Cancelling…" : `Cancel ${liveJobWord(jobRun.status).toLowerCase()} job`}
          </button>
        )}
        {jobRun?.jobId && (
          <button type="button" className="secondary" onClick={() => clearJobRun()}>
            Clear log panel
          </button>
        )}
      </div>
      {preflight?.dry_run_passed && (
        <p className="muted" style={{ marginTop: "-0.5rem" }}>
          Last dry-run for this station: <strong>passed</strong> (saved on disk).
        </p>
      )}

      <div className="card">
        <h3>Live run log</h3>
        <p className="muted" style={{ marginTop: 0 }}>
          {jobRun?.busy
            ? `${cancelling ? "Cancelling… · " : ""}${jobRun.progressLabel || jobRun.status}${
                jobRun.etaSeconds != null
                  ? ` · ~${Math.max(1, Math.round(jobRun.etaSeconds / 60))} min left (estimate)`
                  : ""
              } — switching tabs will not stop this job.`
            : jobRun?.jobId
              ? jobRun.status === "completed" || jobRun.status === "completed_with_errors"
                ? `Finished — job ${jobRun.jobId} (${jobRun.status}).`
                : jobRun.status === JOB_NOT_FOUND
                  ? `Job not found: ${jobRun.jobId}.`
                  : `Last job ${jobRun.jobId}: ${jobRun.status}`
              : "No active job."}
        </p>
        <pre className="log-pane" ref={logPaneRef}>
          {(jobRun?.logs || []).join("\n") || "No activity yet."}
        </pre>
      </div>

      <BatchPanel
        stationId={stationId}
        receptorOptions={receptorRows}
        defaultReceptor={[...selectedTargets][0] || receptorRows[0] || ""}
        cloudBackend={workflow.cloud_backend}
        enablePlip={plipOn}
        saveRunSettings={async () => {
          // 14#3: a batch runs the station's saved settings, so save what is on
          // screen first (as Start docking does), or refuse.
          if (!master) throw new Error("Config not loaded");
          await saveSettingsSilent();
        }}
        onMessage={setMsg}
        onError={setError}
      />
    </>
  );
}
