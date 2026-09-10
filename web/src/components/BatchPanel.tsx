import { useCallback, useEffect, useState } from "react";
import {
  api,
  type BatchCapabilities,
  type BatchCheckpointSummary,
  type BatchStatus,
} from "../api";
import { Tip } from "../Tip";
import { triggerDownload } from "../download";

type Props = {
  stationId: string;
  receptorOptions: string[];
  defaultReceptor: string;
  cloudBackend: string;
  enablePlip: boolean;
  onMessage: (msg: string | null) => void;
  onError: (err: string | null) => void;
};

export function BatchPanel({
  stationId,
  receptorOptions,
  defaultReceptor,
  cloudBackend,
  enablePlip,
  onMessage,
  onError,
}: Props) {
  const [caps, setCaps] = useState<BatchCapabilities | null>(null);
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
  const [upgradeUrl, setUpgradeUrl] = useState(
    "mailto:sales@arenedocking.com?subject=Arene%20Docking%20Pro%20upgrade",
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
      setCheckpoint(ck.checkpoint);
      if (st) setStatus(st);
      if (c.features.cloud_batch) {
        const jobs = await api.listCloudJobs(stationId);
        setCloudJobs(jobs.jobs || []);
      }
    } catch (e) {
      onError(e instanceof Error ? e.message : String(e));
    }
  }, [stationId, onError]);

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
      void api.batchStatus(stationId).then(setStatus).catch(() => undefined);
    }, 1500);
    return () => window.clearInterval(id);
  }, [status?.running, stationId]);

  useEffect(() => {
    if (!activeCloudId || !caps?.features.cloud_batch) return;
    const id = window.setInterval(() => {
      void api
        .pollCloudJob(stationId, activeCloudId)
        .then((res) => {
          setCloudStatus(res.status);
          if (["completed", "failed", "submitted_stub"].includes(String(res.status?.status || ""))) {
            window.clearInterval(id);
          }
        })
        .catch(() => undefined);
    }, 5000);
    return () => window.clearInterval(id);
  }, [activeCloudId, caps?.features.cloud_batch, stationId]);

  if (!caps?.features.local_batch) {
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
      onError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function start(resume: boolean, forceCloud?: boolean) {
    setBusy(true);
    onError(null);
    try {
      const wantCloud =
        forceCloud === true ||
        (forceCloud !== false && cloudBackend && cloudBackend !== "local");
      const body = {
        receptor_name: receptor,
        ligands: resume ? undefined : ligands,
        resume,
        top_n: topN,
        enable_plip: enablePlip,
        cloud: wantCloud ? true : false,
        cloud_backend: wantCloud ? cloudBackend || "slurm" : "local",
      };
      const res = await api.startBatch(stationId, body);
      if (res.mode === "cloud" && res.submission) {
        const jobId = String(res.submission.job_id || "");
        setActiveCloudId(jobId || null);
        onMessage(String(res.submission.message || "Cloud batch submitted."));
        await refresh();
      } else {
        onMessage(`Local batch started (${res.ligand_count || "?"} ligands).`);
        const st = await api.batchStatus(stationId);
        setStatus(st);
      }
    } catch (e) {
      onError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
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
              <button type="button" disabled={busy} onClick={() => void start(true, false)}>
                Resume batch
              </button>
              <button
                type="button"
                className="secondary"
                disabled={busy}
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
              (!Object.keys(ligands).length && !checkpoint)
            }
            onClick={() => void start(false, false)}
          >
            Run local batch
          </button>
          {caps.features.cloud_batch && (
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
              Submit cloud batch ({cloudBackend === "aws" ? "AWS" : "Slurm"})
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
                  .then((r) => onMessage(r.message || "Cancel requested."))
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

        {(status?.running || status?.progress) && (
          <div style={{ marginTop: "0.75rem" }}>
            <div className="muted">
              {status.running
                ? `Running ${status.progress?.current ?? 0}/${status.progress?.total ?? "?"} — ${status.progress?.ligand_id || ""} (${status.progress?.status || ""})`
                : status.done
                  ? `Done — ${status.results_total ?? status.results.length} row(s)`
                  : "Idle"}
            </div>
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
            {status.error && <p className="error">{status.error}</p>}
          </div>
        )}

        {status?.done && status.results.length > 0 && (
          <div style={{ overflowX: "auto", marginTop: "0.75rem" }}>
            <table>
              <thead>
                <tr>
                  {Object.keys(status.results[0])
                    .slice(0, 8)
                    .map((k) => (
                      <th key={k}>{k}</th>
                    ))}
                </tr>
              </thead>
              <tbody>
                {status.results.slice(0, 50).map((row, i) => (
                  <tr key={i}>
                    {Object.keys(status.results[0])
                      .slice(0, 8)
                      .map((k) => (
                        <td key={k}>{String((row as Record<string, unknown>)[k] ?? "—")}</td>
                      ))}
                  </tr>
                ))}
              </tbody>
            </table>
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
                return (
                  <li key={id} style={{ marginBottom: "0.4rem" }}>
                    <strong>{id}</strong> · {String(job.backend || "")} · {String(job.status || "")}
                    <button
                      type="button"
                      className="secondary"
                      style={{ marginLeft: 8 }}
                      onClick={() => {
                        setActiveCloudId(id);
                        void api
                          .pollCloudJob(stationId, id)
                          .then((r) => {
                            setCloudStatus(r.status);
                            onMessage(`Polled ${id}: ${r.status?.status || "?"}`);
                          })
                          .catch((e) => onError(e instanceof Error ? e.message : String(e)));
                      }}
                    >
                      Poll
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
          {cloudStatus && (
            <pre className="log-pane" style={{ marginTop: "0.75rem", maxHeight: 160 }}>
              {JSON.stringify(cloudStatus, null, 2)}
            </pre>
          )}
        </div>
      )}
    </>
  );
}
