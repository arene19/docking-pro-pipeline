import { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  type BatchCapabilities,
  type BatchCheckpointSummary,
  type BatchStatus,
} from "../api";
import { Tip } from "../Tip";
import { triggerDownload } from "../download";

function plainBatchText(value: string): string {
  return value.replace(/\*\*/g, "").replace(/`/g, "");
}

/** Label for the cloud submit button, or null when this backend stays on Run local. */
export function cloudBatchButtonLabel(backend: string): string | null {
  const name = backend.trim().toLowerCase();
  if (name === "aws") return "Submit cloud batch (AWS)";
  if (name === "slurm") return "Submit cloud batch (Slurm)";
  return null;
}

function cloudPollKind(status: Record<string, string> | null | undefined): "running" | "done" | "failed" {
  const name = String(status?.status || "");
  const message = String(status?.message || "");
  if (name === "completed") return "done";
  if (name === "failed" || name === "submitted_stub") return "failed";
  if (/missing (slurm|aws batch) job id/i.test(message)) return "failed";
  return "running";
}

function listedCloudStatus(job: Record<string, unknown>): string {
  const poll = job.poll_status;
  let name = "";
  if (poll && typeof poll === "object") {
    name = String((poll as { status?: unknown }).status || "");
  }
  if (!name) name = String(job.status || "");
  if (name === "submitted_stub") return "failed";
  return name;
}

function batchHeadline(status: BatchStatus, statusPollError: string | null): string {
  if (statusPollError) return "Status unavailable";
  const rows = status.results_total ?? status.results.length;
  if (status.running) {
    return `Running ${status.progress?.current ?? 0}/${status.progress?.total ?? "?"} — ${status.progress?.ligand_id || ""} (${status.progress?.status || ""})`;
  }
  const error = status.error || "";
  if (
    status.outcome === "cancelled" ||
    status.error_type === "PipelineCancelledError" ||
    /cancelled by user/i.test(error)
  ) {
    return "Cancelled";
  }
  if (
    status.outcome === "locked" ||
    status.error_type === "PipelineLockError" ||
    /pipeline already running/i.test(error)
  ) {
    return "Stopped — pipeline lock";
  }
  if (status.outcome === "failed" || status.error_type === "BatchChunkError" || (Boolean(error) && status.done)) {
    return rows > 0 ? `Failed — ${rows} row(s)` : "Failed";
  }
  if (status.done) return `Done — ${rows} row(s)`;
  return "Idle";
}

type Props = {
  stationId: string;
  receptorOptions: string[];
  defaultReceptor: string;
  cloudBackend: string;
  enablePlip: boolean;
  /** Persists the run settings shown on screen; awaited before a batch starts
   *  (the server builds the batch from the saved config). Throws to refuse. */
  saveRunSettings: () => Promise<void>;
  onMessage: (msg: string | null) => void;
  onError: (err: string | null) => void;
};

export function BatchPanel({
  stationId,
  receptorOptions,
  defaultReceptor,
  cloudBackend,
  enablePlip,
  saveRunSettings,
  onMessage,
  onError,
}: Props) {
  const [caps, setCaps] = useState<BatchCapabilities | null>(null);
  const [capsPhase, setCapsPhase] = useState<"loading" | "ready" | "error">("loading");
  const [capsError, setCapsError] = useState<string | null>(null);
  const [receptor, setReceptor] = useState(defaultReceptor);
  const [topN, setTopN] = useState(0);
  const [checkpoint, setCheckpoint] = useState<BatchCheckpointSummary | null>(null);
  const [ligands, setLigands] = useState<Record<string, string>>({});
  const [parseMeta, setParseMeta] = useState<{
    errors: string[];
    warnings: string[];
    skip_messages: string[];
    skip_count: number;
    count: number;
    filtered_count: number;
  } | null>(null);
  const [status, setStatus] = useState<BatchStatus | null>(null);
  const [cloudJobs, setCloudJobs] = useState<Record<string, unknown>[]>([]);
  const [activeCloudId, setActiveCloudId] = useState<string | null>(null);
  const [cloudStatus, setCloudStatus] = useState<Record<string, string> | null>(null);
  const [busy, setBusy] = useState(false);
  const [statusPollError, setStatusPollError] = useState<string | null>(null);
  const batchBanner = useRef<string | null>(null);
  const pollErrorNotified = useRef(false);
  const [upgradeUrl, setUpgradeUrl] = useState(
    "mailto:arene.docking.support@gmail.com?subject=Arene%20Docking%20Pro%20upgrade",
  );

  const refresh = useCallback(async () => {
    if (!stationId) return;
    try {
      const [c, ck, st] = await Promise.all([
        api.batchCapabilities(stationId),
        api.batchCheckpoint(stationId).catch(() => ({ checkpoint: null, raw: null })),
        api.batchStatus(stationId).catch(() => null),
      ]);
      setCaps(c);
      setCapsPhase("ready");
      setCapsError(null);
      setCheckpoint(ck.checkpoint);
      if (st) setStatus(st);
      if (c.features.cloud_batch) {
        const jobs = await api.listCloudJobs(stationId);
        setCloudJobs(jobs.jobs || []);
      }
    } catch (e) {
      const message = e instanceof Error ? e.message : String(e);
      setCaps(null);
      setCapsPhase("error");
      setCapsError(message);
      onError(message);
    }
  }, [stationId, onError]);

  useEffect(() => {
    setCaps(null);
    setCapsPhase("loading");
    setCapsError(null);
    setStatus(null);
    setCheckpoint(null);
    setStatusPollError(null);
  }, [stationId]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    void api
      .tierComparison()
      .then((res) => {
        if (res.upgrade_url) setUpgradeUrl(res.upgrade_url);
      })
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    if (defaultReceptor && (!receptor || !receptorOptions.includes(receptor))) {
      setReceptor(defaultReceptor);
    }
  }, [defaultReceptor, receptor, receptorOptions]);

  useEffect(() => {
    if (!status?.running) return;
    const id = window.setInterval(() => {
      void api
        .batchStatus(stationId)
        .then((st) => {
          pollErrorNotified.current = false;
          setStatusPollError(null);
          setStatus(st);
          setCheckpoint(st.checkpoint);
        })
        .catch((e) => {
          const message = e instanceof Error ? e.message : String(e);
          setStatusPollError(message);
          if (!pollErrorNotified.current) {
            pollErrorNotified.current = true;
            onError(message);
          }
        });
    }, 1500);
    return () => window.clearInterval(id);
  }, [status?.running, stationId, onError]);

  useEffect(() => {
    if (!status || status.running || statusPollError) return;
    const terminal = Boolean(status.done || status.outcome || status.error);
    if (!terminal) return;
    const current = batchBanner.current;
    if (current && /^(Local batch started|Cancellation requested)/.test(current)) {
      batchBanner.current = null;
      onMessage(null);
    }
  }, [status, statusPollError, onMessage]);

  function mergeCloudPoll(jobId: string, res: { job?: Record<string, unknown>; status: Record<string, string> }) {
    setCloudStatus(res.status);
    const statusName = String(res.status?.status || "");
    setCloudJobs((jobs) =>
      jobs.map((job) => {
        if (String(job.job_id) !== jobId) return job;
        return {
          ...job,
          ...(res.job || {}),
          poll_status: res.status,
          status: statusName || job.status,
        };
      }),
    );
  }

  useEffect(() => {
    if (!activeCloudId || !caps?.features.cloud_batch) return;
    const id = window.setInterval(() => {
      void api
        .pollCloudJob(stationId, activeCloudId)
        .then((res) => {
          mergeCloudPoll(activeCloudId, res);
          const kind = cloudPollKind(res.status);
          if (kind === "running") return;
          window.clearInterval(id);
          setActiveCloudId(null);
          if (kind === "failed") {
            const message = String(res.status?.message || "Cloud batch failed.");
            batchBanner.current = null;
            onMessage(null);
            onError(message);
          }
        })
        .catch((e) => {
          const message = e instanceof Error ? e.message : String(e);
          window.clearInterval(id);
          setActiveCloudId(null);
          setCloudStatus({ status: "failed", message });
          setCloudJobs((jobs) =>
            jobs.map((job) =>
              String(job.job_id) === activeCloudId
                ? { ...job, status: "failed", poll_status: { status: "failed", message } }
                : job,
            ),
          );
          onError(message);
        });
    }, 5000);
    return () => window.clearInterval(id);
  }, [activeCloudId, caps?.features.cloud_batch, stationId, onError, onMessage]);

  if (capsPhase !== "ready" || !caps) {
    return (
      <div className="card">
        <h3>Batch screening (CSV queue)</h3>
        <p className={capsPhase === "error" ? "error" : "muted"} style={{ margin: 0 }}>
          {capsPhase === "error" ? capsError || "Could not load batch options." : "Loading batch options…"}
        </p>
      </div>
    );
  }

  if (!caps.features.local_batch) {
    return (
      <div className="card">
        <h3>Batch screening (CSV queue)</h3>
        <p className="muted" style={{ margin: 0 }}>
          Batch CSV queue requires Pro tier or higher.{" "}
          <a href={upgradeUrl}>Upgrade to Pro — contact sales</a>
        </p>
      </div>
    );
  }

  if (!receptorOptions.length) {
    return (
      <div className="card">
        <h3>Batch screening (CSV queue)</h3>
        <p className="muted" style={{ margin: 0 }}>
          Enable at least one target in Setup before batch screening.
        </p>
      </div>
    );
  }

  async function onCsv(file: File | null) {
    if (!file) return;
    setBusy(true);
    onError(null);
    // 14#8: the previous CSV's ligands and counts used to survive a failed
    // parse — bad encoding, a 400 from the parser, a 413 over the upload limit,
    // a dropped connection — so the panel still read "N/N ligands ready" and
    // "Run local batch" stayed enabled. Clicking it screened the old file while
    // the user believed the new one was loaded, and the result was attributed
    // to the new upload. Disarm before parsing, so no path through this
    // function can leave a runnable stale set behind.
    setLigands({});
    setParseMeta(null);
    try {
      const parsed = await api.parseBatchCsv(stationId, file);
      setLigands(parsed.filtered_ligands || parsed.ligands || {});
      setParseMeta({
        errors: parsed.errors || [],
        warnings: parsed.warnings || [],
        skip_messages: parsed.skip_messages || [],
        skip_count: parsed.skip_count || 0,
        count: parsed.count,
        filtered_count: parsed.filtered_count,
      });
      onMessage(
        `Parsed ${parsed.count} ligand(s); ${parsed.filtered_count} pass pre-dock filter.`,
      );
    } catch (e) {
      setLigands({});
      setParseMeta(null);
      onError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function start(resume: boolean, forceCloud?: boolean) {
    setBusy(true);
    onError(null);
    try {
      const cloudLabel = cloudBatchButtonLabel(cloudBackend);
      if (forceCloud === true && !cloudLabel) {
        onError("Select Slurm or AWS before submitting a cloud batch.");
        return;
      }
      const wantCloud = forceCloud === true && Boolean(cloudLabel);
      // 14#3: what is on screen is what runs — save it before the batch reads it.
      await saveRunSettings();
      const body = {
        receptor_name: receptor,
        ligands: resume ? undefined : ligands,
        resume,
        top_n: topN,
        enable_plip: enablePlip,
        cloud: wantCloud ? true : false,
        cloud_backend: wantCloud ? cloudBackend : "local",
      };
      const res = await api.startBatch(stationId, body);
      if (res.mode === "cloud" && res.submission) {
        const submission = res.submission;
        const jobId = String(submission.job_id || "");
        const submissionStatus = String(submission.status || "");
        if (submissionStatus === "submitted_stub" || cloudPollKind({
          status: submissionStatus,
          message: String(submission.message || ""),
        }) === "failed") {
          setActiveCloudId(null);
          const message = String(submission.message || "Cloud batch submission failed.");
          setCloudStatus({ status: "failed", message });
          batchBanner.current = null;
          onMessage(null);
          onError(message);
        } else {
          setActiveCloudId(jobId || null);
          onMessage(String(submission.message || "Cloud batch submitted."));
        }
        await refresh();
      } else {
        const message = `Local batch started (${res.ligand_count || "?"} ligands).`;
        batchBanner.current = message;
        onMessage(message);
        const st = await api.batchStatus(stationId);
        setStatus(st);
      }
    } catch (e) {
      onError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function resumeFromDisk() {
    setBusy(true);
    onError(null);
    try {
      const ck = await api.batchCheckpoint(stationId);
      setCheckpoint(ck.checkpoint);
      if (!ck.checkpoint) {
        onError("No batch checkpoint to resume");
        return;
      }
    } catch (e) {
      onError(e instanceof Error ? e.message : String(e));
      return;
    } finally {
      setBusy(false);
    }
    await start(true, false);
  }

  const progressPct =
    status?.progress && status.progress.total > 0
      ? Math.round((100 * status.progress.current) / status.progress.total)
      : 0;

  return (
    <>
      <div className="card">
        <h3>
          Batch screening (CSV queue) <Tip text="Upload ligand_id,smiles CSV; resume from checkpoint if interrupted." />
        </h3>
        <div className="row" style={{ gap: "1rem", flexWrap: "wrap" }}>
          <label>
            Batch target
            <select value={receptor} onChange={(e) => setReceptor(e.target.value)}>
              {receptorOptions.map((r) => (
                <option key={r} value={r}>
                  {r}
                </option>
              ))}
            </select>
          </label>
          <label>
            Keep top N (0 = all)
            <input
              type="number"
              min={0}
              value={topN}
              onChange={(e) => setTopN(Number(e.target.value) || 0)}
            />
          </label>
          <label>
            Batch CSV
            <input
              type="file"
              accept=".csv,text/csv"
              disabled={busy || Boolean(status?.running)}
              onChange={(e) => void onCsv(e.target.files?.[0] || null)}
            />
          </label>
        </div>

        {parseMeta && (
          <div style={{ marginTop: "0.75rem" }}>
            <p className="muted" style={{ margin: 0 }}>
              {parseMeta.filtered_count}/{parseMeta.count} ligands ready
              {Object.keys(ligands).length
                ? ` · sample: ${Object.keys(ligands).slice(0, 5).join(", ")}`
                : ""}
            </p>
            {parseMeta.errors.map((err) => (
              <p key={err} className="error" style={{ margin: "0.25rem 0" }}>
                {err}
              </p>
            ))}
            {parseMeta.warnings.slice(0, 5).map((w) => (
              <p key={w} className="muted" style={{ margin: "0.25rem 0" }}>
                {w}
              </p>
            ))}
            {parseMeta.skip_count > 0 && (
              <p className="muted" style={{ margin: "0.25rem 0" }}>
                Pre-dock filter would skip {parseMeta.skip_count} ligand(s)
                {parseMeta.skip_messages[0] ? `: ${parseMeta.skip_messages[0]}` : ""}
              </p>
            )}
          </div>
        )}

        {checkpoint && !status?.running && (
          <div className="card" style={{ marginTop: "0.75rem", background: "var(--surface-2, #f6f6f4)" }}>
            <p style={{ margin: 0 }}>
              Checkpoint: {checkpoint.completed}/{checkpoint.total} ({checkpoint.status})
              {checkpoint.receptor_name ? ` · ${checkpoint.receptor_name}` : ""}
            </p>
            <div className="row" style={{ marginTop: "0.5rem" }}>
              <button
                type="button"
                disabled={
                  busy ||
                  !caps.permissions.run_jobs ||
                  (checkpoint.remaining_count || 0) + (checkpoint.pending_count || 0) === 0
                }
                onClick={() => void resumeFromDisk()}
              >
                Resume batch
              </button>
              <button
                type="button"
                className="secondary"
                disabled={busy || !caps.permissions.run_jobs}
                onClick={() =>
                  void api
                    .clearBatchCheckpoint(stationId)
                    .then(() => {
                      setCheckpoint(null);
                      onMessage("Checkpoint cleared.");
                    })
                    .catch((e) => onError(e instanceof Error ? e.message : String(e)))
                }
              >
                Clear checkpoint
              </button>
            </div>
          </div>
        )}

        <div className="row" style={{ marginTop: "0.75rem" }}>
          <button
            type="button"
            disabled={
              busy ||
              Boolean(status?.running) ||
              !caps.permissions.run_jobs ||
              Object.keys(ligands).length === 0
            }
            onClick={() => void start(false, false)}
          >
            Run local batch
          </button>
          {caps.features.cloud_batch && cloudBatchButtonLabel(cloudBackend) && (
            <button
              type="button"
              className="secondary"
              disabled={
                busy ||
                Boolean(status?.running) ||
                !caps.permissions.manage_cloud_batch ||
                !Object.keys(ligands).length
              }
              onClick={() => void start(false, true)}
            >
              {cloudBatchButtonLabel(cloudBackend)}
            </button>
          )}
          {status?.running && (
            <button
              type="button"
              className="secondary"
              disabled={busy}
              onClick={() =>
                void api
                  .cancelBatch(stationId)
                  .then((r) => {
                    const message = r.message || "Cancellation requested — finishing current ligand, then stopping.";
                    batchBanner.current = message;
                    onMessage(message);
                  })
                  .catch((e) => onError(e instanceof Error ? e.message : String(e)))
              }
            >
              Cancel batch
            </button>
          )}
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={() =>
              void api
                .downloadBatchResults(stationId, topN)
                .then(({ blob, filename }) => onMessage(triggerDownload(blob, filename)))
                .catch((e) => onError(e instanceof Error ? e.message : String(e)))
            }
          >
            Download batch CSV
          </button>
        </div>

        {(status?.running || status?.progress || status?.done || status?.error || statusPollError) && (
          <div style={{ marginTop: "0.75rem" }}>
            <div className="muted">{status ? batchHeadline(status, statusPollError) : "Status unavailable"}</div>
            <div
              style={{
                height: 8,
                background: "#e5e5e0",
                borderRadius: 4,
                marginTop: 6,
                overflow: "hidden",
              }}
            >
              <div
                style={{
                  width: `${progressPct}%`,
                  height: "100%",
                  background: "var(--accent, #2a6f5f)",
                }}
              />
            </div>
            {statusPollError && <p className="error">{statusPollError}</p>}
            {status?.error && <p className="error">{plainBatchText(status.error)}</p>}
          </div>
        )}

        {status?.done && status.results.length > 0 && (
          <div style={{ overflowX: "auto", marginTop: "0.75rem" }}>
            {(() => {
              const allCols = Object.keys(status.results[0]);
              const visibleCols = allCols.slice(0, 8);
              const visibleRows = status.results.slice(0, 50);
              const totalRows = status.results_total ?? status.results.length;
              const hiddenRows = totalRows - visibleRows.length;
              const hiddenCols = allCols.length - visibleCols.length;
              return (
                <>
                  {(hiddenRows > 0 || hiddenCols > 0) && (
                    <p className="muted" style={{ marginTop: 0 }}>
                      {hiddenRows > 0
                        ? `Showing ${visibleRows.length} of ${totalRows} rows.`
                        : `Showing all ${visibleRows.length} rows.`}
                      {hiddenCols > 0
                        ? ` Showing ${visibleCols.length} of ${allCols.length} columns.`
                        : ""}{" "}
                      Download the CSV for the full table.
                    </p>
                  )}
                  <table>
                    <thead>
                      <tr>
                        {visibleCols.map((k) => (
                          <th key={k}>{k}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {visibleRows.map((row, i) => (
                        <tr key={i}>
                          {visibleCols.map((k) => (
                            <td key={k}>{String((row as Record<string, unknown>)[k] ?? "—")}</td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </>
              );
            })()}
          </div>
        )}
      </div>

      {caps.features.cloud_batch && (
        <div className="card">
          <h3>
            Cloud batch jobs <Tip text="Slurm / AWS submissions for this station. Poll refreshes remote state." />
          </h3>
          {!cloudJobs.length ? (
            <p className="muted" style={{ margin: 0 }}>
              No cloud jobs yet. Set workflow cloud backend to slurm/aws and submit from the batch panel.
            </p>
          ) : (
            <ul style={{ margin: 0, paddingLeft: "1.2rem" }}>
              {cloudJobs.slice(0, 10).map((job) => {
                const id = String(job.job_id || "");
                const lineStatus = listedCloudStatus(job);
                const stubMessage =
                  String(job.status || "") === "submitted_stub" ? String(job.message || "") : "";
                return (
                  <li key={id} style={{ marginBottom: "0.4rem" }}>
                    <strong>{id}</strong> · {String(job.backend || "")} · {lineStatus}
                    {stubMessage ? <div className="error">{stubMessage}</div> : null}
                    <button
                      type="button"
                      className="secondary"
                      style={{ marginLeft: 8 }}
                      onClick={() => {
                        void api
                          .pollCloudJob(stationId, id)
                          .then((r) => {
                            mergeCloudPoll(id, r);
                            const kind = cloudPollKind(r.status);
                            if (kind === "failed") {
                              setActiveCloudId(null);
                              batchBanner.current = null;
                              onMessage(null);
                              onError(String(r.status?.message || "Cloud batch failed."));
                            } else if (kind === "done") {
                              setActiveCloudId(null);
                              onMessage(`Polled ${id}: ${r.status?.status || "completed"}`);
                            } else {
                              setActiveCloudId(id);
                              onMessage(`Polled ${id}: ${r.status?.status || "?"}`);
                            }
                          })
                          .catch((e) => {
                            const message = e instanceof Error ? e.message : String(e);
                            setActiveCloudId(null);
                            setCloudStatus({ status: "failed", message });
                            setCloudJobs((jobs) =>
                              jobs.map((row) =>
                                String(row.job_id) === id
                                  ? { ...row, status: "failed", poll_status: { status: "failed", message } }
                                  : row,
                              ),
                            );
                            onError(message);
                          });
                      }}
                    >
                      Poll
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
          {cloudStatus && cloudPollKind(cloudStatus) === "failed" ? (
            <p className="error" style={{ marginTop: "0.75rem" }}>
              {cloudStatus.message || "Cloud batch failed."}
            </p>
          ) : cloudStatus ? (
            <pre className="log-pane" style={{ marginTop: "0.75rem", maxHeight: 160 }}>
              {JSON.stringify(cloudStatus, null, 2)}
            </pre>
          ) : null}
        </div>
      )}
    </>
  );
}
