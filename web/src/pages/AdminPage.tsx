import { useCallback, useEffect, useState } from "react";
import { api, type AdminCapabilities } from "../api";
import { useAppState } from "../state";
import { Tip } from "../Tip";
import { triggerDownload } from "../download";

type Section =
  | "overview"
  | "audit"
  | "retention"
  | "compliance"
  | "usage"
  | "identity"
  | "eln"
  | "users"
  | "history";

function fmtBytes(n: number) {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

export function AdminPage() {
  const { stationId, tierHint } = useAppState();
  const isEnt = tierHint === "enterprise";
  const [caps, setCaps] = useState<AdminCapabilities | null>(null);
  const [section, setSection] = useState<Section>("overview");
  const [error, setError] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [teamRuns, setTeamRuns] = useState<Record<string, unknown>[]>([]);
  const [auditRunId, setAuditRunId] = useState("");
  const [esignMeaning, setEsignMeaning] = useState("reviewed");
  const [esignToken, setEsignToken] = useState("");
  const [esignRunId, setEsignRunId] = useState("");
  const [auditStart, setAuditStart] = useState(() => {
    const d = new Date();
    d.setDate(1);
    return d.toISOString().slice(0, 10);
  });
  const [auditEnd, setAuditEnd] = useState(() => new Date().toISOString().slice(0, 10));
  const [auditFmt, setAuditFmt] = useState<"jsonl" | "csv">("jsonl");
  const [auditPrep, setAuditPrep] = useState<string | null>(null);

  const [retentionDays, setRetentionDays] = useState(90);
  const [retentionScope, setRetentionScope] = useState<"all" | "station">("station");
  const [retentionCandidates, setRetentionCandidates] = useState<
    Array<{
      station_id: string;
      run_id: string;
      age_days: number;
      status: string;
      user: string;
      project_name: string;
      purgeable_bytes: number;
    }>
  >([]);
  const [retentionBytes, setRetentionBytes] = useState(0);

  const [holds, setHolds] = useState<Record<string, unknown>[]>([]);
  const [holdRunId, setHoldRunId] = useState("");
  const [holdReason, setHoldReason] = useState("legal hold");
  const [iqoq, setIqoq] = useState<Record<string, unknown>[] | null>(null);

  const [usage, setUsage] = useState<Record<string, unknown> | null>(null);
  const [saml, setSaml] = useState<Record<string, unknown> | null>(null);
  const [scim, setScim] = useState<Record<string, unknown> | null>(null);
  const [metering, setMetering] = useState<Record<string, unknown> | null>(null);
  const [eln, setEln] = useState<Record<string, unknown>[]>([]);
  const [elnPreview, setElnPreview] = useState<Record<string, unknown> | null>(null);
  const [elnPushConfirm, setElnPushConfirm] = useState(false);

  const [users, setUsers] = useState<Record<string, unknown>[]>([]);
  const [pendingUsers, setPendingUsers] = useState<Record<string, unknown>[]>([]);
  const [pendingRoleByEmail, setPendingRoleByEmail] = useState<Record<string, string>>({});
  const [ssoEnabled, setSsoEnabled] = useState(false);
  const [selectedUser, setSelectedUser] = useState("");
  const [userRole, setUserRole] = useState("chemist");
  const [userStations, setUserStations] = useState<string[]>([]);
  const [allStations, setAllStations] = useState<Array<{ id: string; name: string }>>([]);
  const [mintedKey, setMintedKey] = useState<string | null>(null);
  const [apiKeys, setApiKeys] = useState<Record<string, unknown>[]>([]);
  const [history, setHistory] = useState<Record<string, unknown>[]>([]);

  const loadCaps = useCallback(async () => {
    try {
      const c = await api.adminCapabilities();
      setCaps(c);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    void loadCaps();
  }, [loadCaps]);

  async function withBusy(fn: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  if (!isEnt) {
    return (
      <>
        <div className="hero">
          <h2>6. Admin</h2>
          <p>
            Server tier is <strong>{tierHint}</strong>. Enterprise Admin (SSO users, ELN, audit,
            retention) requires the Enterprise desktop shortcut / license.
          </p>
        </div>
        <div className="card">
          <h3>Available on this tier</h3>
          <ul>
            <li>Log in / Log out, stations, Setup / Ligands / Run / Results / Export</li>
            {tierHint !== "academic" && <li>Pro+: batch CSV queue on the Run tab</li>}
          </ul>
        </div>
      </>
    );
  }

  const f = caps?.features;
  const p = caps?.permissions || {};

  const nav: Array<{ id: Section; label: string; show: boolean }> = [
    { id: "overview", label: "Overview", show: true },
    { id: "audit", label: "Audit", show: Boolean(f?.audit_trail) },
    { id: "retention", label: "Retention", show: Boolean(f?.audit_trail) },
    { id: "compliance", label: "Compliance pack", show: Boolean(f?.compliance_pack) },
    { id: "usage", label: "Usage / cloud", show: Boolean(f?.cloud_batch) },
    { id: "identity", label: "Identity", show: Boolean(f?.identity_metering) },
    { id: "eln", label: "ELN", show: Boolean(f?.eln_connectors) },
    { id: "users", label: "Users / SSO", show: Boolean(f?.team_workspace) },
    { id: "history", label: "Run history", show: true },
  ];

  return (
    <>
      <div className="hero">
        <h2>6. Admin</h2>
        <p>
          Enterprise compliance, team workspace, SSO users, ELN connectors, and retention.
          {caps?.caller?.email ? (
            <>
              {" "}
              Signed in as <strong>{caps.caller.email}</strong>
              {caps.caller.role ? ` (${caps.caller.role})` : ""}.
            </>
          ) : null}
        </p>
      </div>

      {error && <div className="card error">{error}</div>}
      {msg && <div className="card success">{msg}</div>}

      <div className="card row" style={{ flexWrap: "wrap", gap: "0.5rem" }}>
        {nav
          .filter((n) => n.show)
          .map((n) => (
            <button
              key={n.id}
              type="button"
              className={section === n.id ? undefined : "secondary"}
              onClick={() => setSection(n.id)}
            >
              {n.label}
            </button>
          ))}
      </div>

      {section === "overview" && (
        <div className="card">
          <h3>Feature flags</h3>
          <ul>
            {Object.entries(f || {}).map(([k, v]) => (
              <li key={k}>
                {k}: {v ? "on" : "off"}
              </li>
            ))}
          </ul>
          <p className="muted">
            SSO {caps?.sso_enabled ? "enabled" : "disabled"} · RBAC{" "}
            {caps?.rbac_active ? "active" : "inactive"} · Station {stationId || "(none)"}
          </p>
        </div>
      )}

      {section === "audit" && f?.audit_trail && (
        <>
          <div className="card">
            <h3>
              Team runs / certificates <Tip text="Download per-run audit certificates (PDF/TXT)." />
            </h3>
            <div className="row">
              <button
                type="button"
                disabled={busy}
                onClick={() =>
                  void withBusy(async () => {
                    const res = await api.adminTeamRuns(stationId, 50);
                    setTeamRuns(res.runs || []);
                    setMsg(`Loaded ${res.runs?.length || 0} team run(s).`);
                  })
                }
              >
                Load team runs
              </button>
            </div>
            {teamRuns.length > 0 && (
              <div style={{ overflowX: "auto", marginTop: "0.75rem" }}>
                <table>
                  <thead>
                    <tr>
                      <th>run_id</th>
                      <th>station</th>
                      <th>user</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {teamRuns.slice(0, 30).map((r) => {
                      const id = String(r.run_id || "");
                      return (
                        <tr key={id}>
                          <td>{id}</td>
                          <td>{String(r.station_id || "")}</td>
                          <td>{String(r.user_id || "")}</td>
                          <td>
                            <button
                              type="button"
                              className="secondary"
                              onClick={() =>
                                void api
                                  .downloadAuditCertificatePdf(id)
                                  .then(({ blob, filename }) => {
                                    setError(null);
                                    setMsg(triggerDownload(blob, filename));
                                  })
                                  .catch((e) => setError(e instanceof Error ? e.message : String(e)))
                              }
                            >
                              PDF
                            </button>{" "}
                            <button
                              type="button"
                              className="secondary"
                              onClick={() =>
                                void api
                                  .downloadAuditCertificateTxt(id)
                                  .then(({ blob, filename }) => {
                                    setError(null);
                                    setMsg(triggerDownload(blob, filename));
                                  })
                                  .catch((e) => setError(e instanceof Error ? e.message : String(e)))
                              }
                            >
                              TXT
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
            <div className="row" style={{ marginTop: "0.75rem" }}>
              <label>
                Run ID
                <input value={auditRunId} onChange={(e) => setAuditRunId(e.target.value)} />
              </label>
              <button
                type="button"
                className="secondary"
                disabled={!auditRunId}
                onClick={() =>
                  void api
                    .downloadAuditCertificatePdf(auditRunId)
                    .then(({ blob, filename }) => {
                      setError(null);
                      setMsg(triggerDownload(blob, filename));
                    })
                    .catch((e) => setError(e instanceof Error ? e.message : String(e)))
                }
              >
                Download certificate PDF
              </button>
            </div>
          </div>

          {f?.compliance_pack && (
            <div className="card">
              <h3>
                E-sign audit certificate{" "}
                <Tip text="21 CFR Part 11-style electronic signature on an audit certificate (Compliance pack)." />
              </h3>
              {!p.view_audit_trail ? (
                <p className="muted">Requires Manager or Admin (view_audit_trail).</p>
              ) : (
                <div className="row" style={{ flexWrap: "wrap" }}>
                  <label>
                    Run ID
                    <input
                      value={esignRunId}
                      onChange={(e) => setEsignRunId(e.target.value)}
                      placeholder={auditRunId || "run id"}
                    />
                  </label>
                  <label>
                    Meaning
                    <select value={esignMeaning} onChange={(e) => setEsignMeaning(e.target.value)}>
                      <option value="reviewed">reviewed</option>
                      <option value="approved">approved</option>
                      <option value="authored">authored</option>
                    </select>
                  </label>
                  <label>
                    Re-auth token / password
                    <input
                      type="password"
                      value={esignToken}
                      onChange={(e) => setEsignToken(e.target.value)}
                      placeholder="optional if policy allows"
                    />
                  </label>
                  <button
                    type="button"
                    disabled={busy || !(esignRunId || auditRunId)}
                    onClick={() =>
                      void withBusy(async () => {
                        const runId = esignRunId || auditRunId;
                        const res = await api.auditEsign({
                          run_id: runId,
                          station_id: stationId,
                          meaning: esignMeaning,
                          password_or_reauth_token: esignToken || null,
                          fmt: "pdf",
                        });
                        const bin = atob(res.bytes_b64);
                        const bytes = new Uint8Array(bin.length);
                        for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
                        triggerDownload(
                          new Blob([bytes], { type: "application/pdf" }),
                          `audit_${runId}_signed.pdf`,
                        );
                        setMsg(
                          `E-signed certificate for ${runId}. Saved as audit_${runId}_signed.pdf — check your Downloads folder (or the browser download bar).`,
                        );
                      })
                    }
                  >
                    Sign &amp; download PDF
                  </button>
                </div>
              )}
            </div>
          )}

          <div className="card">
            <h3>
              Central audit event export <Tip text="SIEM-ready JSONL/CSV after HMAC integrity check." />
            </h3>
            {!p.view_audit_trail ? (
              <p className="muted">Requires Manager or Admin.</p>
            ) : (
              <>
                <div className="row" style={{ flexWrap: "wrap" }}>
                  <label>
                    From
                    <input type="date" value={auditStart} onChange={(e) => setAuditStart(e.target.value)} />
                  </label>
                  <label>
                    To
                    <input type="date" value={auditEnd} onChange={(e) => setAuditEnd(e.target.value)} />
                  </label>
                  <label>
                    Format
                    <select
                      value={auditFmt}
                      onChange={(e) => setAuditFmt(e.target.value as "jsonl" | "csv")}
                    >
                      <option value="jsonl">jsonl</option>
                      <option value="csv">csv</option>
                    </select>
                  </label>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() =>
                      void withBusy(async () => {
                        const start = `${auditStart}T00:00:00+00:00`;
                        const end = `${auditEnd}T23:59:59+00:00`;
                        const prep = await api.prepareAuditExport({
                          start,
                          end,
                          fmt: auditFmt,
                        });
                        if (prep.integrity_error) {
                          setAuditPrep(`Integrity failure: ${prep.integrity_error}`);
                          return;
                        }
                        if (!prep.total) {
                          setAuditPrep("No events in range.");
                          return;
                        }
                        setAuditPrep(`OK ${prep.verified}/${prep.total} verified.`);
                        const { blob, filename } = await api.downloadAuditEvents(
                          start,
                          end,
                          auditFmt,
                        );
                        setMsg(triggerDownload(blob, filename));
                      })
                    }
                  >
                    Prepare & download
                  </button>
                </div>
                {auditPrep && <p className="muted">{auditPrep}</p>}
              </>
            )}
          </div>
        </>
      )}

      {section === "retention" && f?.audit_trail && (
        <div className="card">
          <h3>
            Data retention <Tip text="Manual preview-then-confirm purge of bulk run artifacts. Legal holds are skipped." />
          </h3>
          {!p.delete_stations ? (
            <p className="muted">Applying retention requires Admin (delete_stations).</p>
          ) : (
            <>
              <div className="row" style={{ flexWrap: "wrap" }}>
                <label>
                  Threshold (days)
                  <input
                    type="number"
                    min={1}
                    value={retentionDays}
                    onChange={(e) => setRetentionDays(Number(e.target.value) || 90)}
                  />
                </label>
                <label>
                  Scope
                  <select
                    value={retentionScope}
                    onChange={(e) => setRetentionScope(e.target.value as "all" | "station")}
                  >
                    <option value="station">Active station</option>
                    <option value="all">All stations</option>
                  </select>
                </label>
                <button
                  type="button"
                  disabled={busy || (retentionScope === "station" && !stationId)}
                  onClick={() =>
                    void withBusy(async () => {
                      const cfg = await api.retentionConfig();
                      if (cfg.retention_days) setRetentionDays(cfg.retention_days);
                      const preview = await api.retentionPreview({
                        retention_days: retentionDays,
                        station_id: retentionScope === "station" ? stationId : null,
                      });
                      setRetentionCandidates(preview.candidates || []);
                      setRetentionBytes(preview.total_purgeable_bytes || 0);
                      setMsg(
                        `${preview.candidates?.length || 0} run(s) eligible (${fmtBytes(preview.total_purgeable_bytes || 0)}).`,
                      );
                    })
                  }
                >
                  Preview
                </button>
                <button
                  type="button"
                  disabled={busy || !retentionCandidates.length}
                  onClick={() =>
                    void withBusy(async () => {
                      const result = await api.retentionApply({
                        retention_days: retentionDays,
                        station_id: retentionScope === "station" ? stationId : null,
                        run_ids: retentionCandidates.map((c) => c.run_id),
                      });
                      setRetentionCandidates([]);
                      setMsg(
                        `Purged ${result.purged.length} run(s) (${fmtBytes(result.total_bytes_freed)}).`,
                      );
                    })
                  }
                >
                  Confirm purge
                </button>
              </div>
              {retentionCandidates.length > 0 && (
                <div style={{ overflowX: "auto", marginTop: "0.75rem" }}>
                  <p className="muted">{fmtBytes(retentionBytes)} reclaimable</p>
                  <table>
                    <thead>
                      <tr>
                        <th>Station</th>
                        <th>Run</th>
                        <th>Age</th>
                        <th>Status</th>
                        <th>Bytes</th>
                      </tr>
                    </thead>
                    <tbody>
                      {retentionCandidates.map((c) => (
                        <tr key={`${c.station_id}:${c.run_id}`}>
                          <td>{c.station_id}</td>
                          <td>{c.run_id}</td>
                          <td>{c.age_days}</td>
                          <td>{c.status}</td>
                          <td>{fmtBytes(c.purgeable_bytes)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}
        </div>
      )}

      {section === "compliance" && f?.compliance_pack && (
        <>
          <div className="card">
            <h3>Legal holds</h3>
            <div className="row" style={{ flexWrap: "wrap" }}>
              <button
                type="button"
                disabled={busy}
                onClick={() =>
                  void withBusy(async () => {
                    const res = await api.listLegalHolds(stationId);
                    setHolds(res.holds || []);
                  })
                }
              >
                Refresh holds
              </button>
              <label>
                Run ID (optional = station-wide)
                <input value={holdRunId} onChange={(e) => setHoldRunId(e.target.value)} />
              </label>
              <label>
                Reason
                <input value={holdReason} onChange={(e) => setHoldReason(e.target.value)} />
              </label>
              <button
                type="button"
                disabled={busy || !stationId}
                onClick={() =>
                  void withBusy(async () => {
                    await api.setLegalHold({
                      station_id: stationId!,
                      run_id: holdRunId || null,
                      reason: holdReason,
                    });
                    const res = await api.listLegalHolds(stationId);
                    setHolds(res.holds || []);
                    setMsg("Legal hold set.");
                  })
                }
              >
                Set hold
              </button>
              <button
                type="button"
                className="secondary"
                disabled={busy || !stationId}
                onClick={() =>
                  void withBusy(async () => {
                    await api.clearLegalHold(stationId!, holdRunId || null);
                    const res = await api.listLegalHolds(stationId);
                    setHolds(res.holds || []);
                    setMsg("Legal hold cleared.");
                  })
                }
              >
                Clear hold
              </button>
            </div>
            {holds.length > 0 && (
              <pre className="log-pane" style={{ marginTop: "0.75rem", maxHeight: 180 }}>
                {JSON.stringify(holds, null, 2)}
              </pre>
            )}
          </div>
          <div className="card">
            <h3>IQ / OQ & evidence</h3>
            <div className="row">
              <button
                type="button"
                disabled={busy}
                onClick={() =>
                  void withBusy(async () => {
                    const res = await api.runIqChecks();
                    setIqoq(res.checks || []);
                    setMsg(`IQ: ${res.checks?.length || 0} check(s).`);
                  })
                }
              >
                Run IQ
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() =>
                  void withBusy(async () => {
                    const res = await api.runOqChecks();
                    setIqoq(res.checks || []);
                    setMsg(`OQ: ${res.checks?.length || 0} check(s).`);
                  })
                }
              >
                Run OQ
              </button>
              <button
                type="button"
                className="secondary"
                disabled={busy}
                onClick={() =>
                  void api
                    .downloadEvidenceZip()
                    .then(({ blob, filename }) => {
                      setError(null);
                      setMsg(triggerDownload(blob, filename));
                    })
                    .catch((e) => setError(e instanceof Error ? e.message : String(e)))
                }
              >
                Evidence ZIP
              </button>
            </div>
            {iqoq && (
              <pre className="log-pane" style={{ marginTop: "0.75rem", maxHeight: 220 }}>
                {JSON.stringify(iqoq, null, 2)}
              </pre>
            )}
          </div>
        </>
      )}

      {section === "usage" && f?.cloud_batch && (
        <div className="card">
          <h3>Usage & cloud queue</h3>
          <div className="row">
            <button
              type="button"
              disabled={busy}
              onClick={() =>
                void withBusy(async () => {
                  setUsage(await api.usageDashboard());
                })
              }
            >
              Load dashboard
            </button>
            <button
              type="button"
              className="secondary"
              disabled={busy}
              onClick={() =>
                void withBusy(async () => {
                  const res = await api.refreshCloudJobs();
                  setMsg(`Refreshed ${res.refreshed} cloud job(s).`);
                })
              }
            >
              Refresh all cloud jobs
            </button>
          </div>
          {usage && (
            <pre className="log-pane" style={{ marginTop: "0.75rem", maxHeight: 280 }}>
              {JSON.stringify(usage, null, 2)}
            </pre>
          )}
        </div>
      )}

      {section === "identity" && f?.identity_metering && (
        <div className="card">
          <h3>Identity & metering</h3>
          <p className="muted" style={{ marginTop: 0 }}>
            SCIM is <strong>Users only</strong> (no Groups). SAML is supported via an IdP{" "}
            <strong>SAML→OIDC bridge</strong> — there is no native SAML SP / ACS URL. See{" "}
            <code>docs/SCIM_SETUP.md</code> and <code>docs/SAML_BRIDGES.md</code>.
          </p>
          <div className="row">
            <button
              type="button"
              disabled={busy}
              onClick={() =>
                void withBusy(async () => {
                  setSaml(await api.samlReadiness());
                  setScim(await api.scimStatus());
                  setMetering(await api.meteringSummary());
                })
              }
            >
              Refresh identity status
            </button>
          </div>
          {(saml || scim || metering) && (
            <pre className="log-pane" style={{ marginTop: "0.75rem", maxHeight: 320 }}>
              {JSON.stringify({ saml, scim, metering }, null, 2)}
            </pre>
          )}
        </div>
      )}

      {section === "eln" && f?.eln_connectors && (
        <div className="card">
          <h3>
            ELN / LIMS connectors{" "}
            <Tip text="Status and connection tests; Benchling dry-run uses synthetic demo hits (not Results chemist push). Live push writes assay rows." />
          </h3>
          <div className="row">
            <button
              type="button"
              disabled={busy}
              onClick={() =>
                void withBusy(async () => {
                  const res = await api.elnConnectors();
                  setEln(res.connectors || []);
                })
              }
            >
              List connectors
            </button>
            <button
              type="button"
              className="secondary"
              disabled={busy}
              onClick={() =>
                void withBusy(async () => {
                  setElnPreview(await api.elnDryRunPreview(stationId));
                })
              }
            >
              Benchling dry-run preview
            </button>
          </div>
          {eln.length > 0 && (
            <ul style={{ marginTop: "0.75rem" }}>
              {eln.map((c) => {
                const key = String(c.key || c.name || "connector");
                return (
                  <li key={key}>
                    <strong>{key}</strong> · {String(c.status || c.enabled || "")}{" "}
                    <button
                      type="button"
                      className="secondary"
                      onClick={() =>
                        void withBusy(async () => {
                          const res = await api.testElnConnector(key);
                          setMsg(`${key}: ${JSON.stringify(res)}`);
                        })
                      }
                    >
                      Test
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
          {elnPreview && (
            <pre className="log-pane" style={{ marginTop: "0.75rem", maxHeight: 220 }}>
              {JSON.stringify(elnPreview, null, 2)}
            </pre>
          )}
          <div style={{ marginTop: "0.85rem" }}>
            <p className="muted" style={{ marginTop: 0 }}>
              Live dry-run push creates real Benchling assay-result rows labeled as demos (same as
              Streamlit Admin wizard).
            </p>
            <label className="row" style={{ gap: "0.5rem", alignItems: "center" }}>
              <input
                type="checkbox"
                checked={elnPushConfirm}
                onChange={(e) => setElnPushConfirm(e.target.checked)}
              />
              I understand this creates assay result rows in our Benchling tenant
            </label>
            <button
              type="button"
              style={{ marginTop: "0.5rem" }}
              disabled={busy || !elnPushConfirm}
              onClick={() =>
                void withBusy(async () => {
                  const res = await api.elnDryRunPush(stationId, true);
                  if (res.ok) {
                    setMsg(
                      res.external_id
                        ? `Live dry-run push succeeded. Benchling id: ${res.external_id}`
                        : "Live dry-run push succeeded.",
                    );
                  } else {
                    throw new Error(res.error || "Live dry-run push failed");
                  }
                })
              }
            >
              Push dry-run sample (live)
            </button>
          </div>
        </div>
      )}

      {section === "users" && f?.team_workspace && (
        <div className="card">
          <h3>
            User management / SSO{" "}
            <Tip text="Approve pending users, change roles, station grants, and mint per-user API keys." />
          </h3>
          {!p.manage_users ? (
            <p className="muted">
              {ssoEnabled || caps?.sso_enabled
                ? "User management requires the Admin role."
                : "Sign in with SSO on an Enterprise install to manage users."}
            </p>
          ) : null}
          <div className="row">
            <button
              type="button"
              disabled={busy}
              onClick={() =>
                void withBusy(async () => {
                  const [u, stations] = await Promise.all([
                    api.adminUsers(),
                    api.listStations(),
                  ]);
                  const all = u.users || [];
                  setUsers(all);
                  const pending = all.filter(
                    (row) => String(row.role || "").toLowerCase() === "pending",
                  );
                  setPendingUsers(pending);
                  setPendingRoleByEmail(
                    Object.fromEntries(
                      pending.map((row) => [String(row.email || ""), "chemist"]),
                    ),
                  );
                  setSsoEnabled(Boolean(u.sso_enabled));
                  setAllStations(stations.stations || []);
                  if (!selectedUser && all[0]) {
                    setSelectedUser(String(all[0].email || ""));
                    setUserRole(String(all[0].role || "chemist"));
                  }
                })
              }
            >
              Load users
            </button>
          </div>
          {users.length > 0 && (
            <>
              <div style={{ marginTop: "0.75rem" }}>
                <h4>Pending approval ({pendingUsers.length})</h4>
                {!pendingUsers.length ? (
                  <p className="muted">No pending sign-ins.</p>
                ) : (
                  <div style={{ overflowX: "auto" }}>
                    <table>
                      <thead>
                        <tr>
                          <th>Email</th>
                          <th>Assign role</th>
                          <th />
                        </tr>
                      </thead>
                      <tbody>
                        {pendingUsers.map((u) => {
                          const email = String(u.email || "");
                          return (
                            <tr key={email}>
                              <td>{email}</td>
                              <td>
                                <select
                                  value={pendingRoleByEmail[email] || "chemist"}
                                  onChange={(e) =>
                                    setPendingRoleByEmail((prev) => ({
                                      ...prev,
                                      [email]: e.target.value,
                                    }))
                                  }
                                >
                                  <option value="chemist">chemist</option>
                                  <option value="manager">manager</option>
                                  <option value="admin">admin</option>
                                </select>
                              </td>
                              <td>
                                <button
                                  type="button"
                                  disabled={busy || !p.manage_users}
                                  onClick={() =>
                                    void withBusy(async () => {
                                      const role = pendingRoleByEmail[email] || "chemist";
                                      await api.setUserRole(email, role);
                                      const refreshed = await api.adminUsers();
                                      const all = refreshed.users || [];
                                      setUsers(all);
                                      const pending = all.filter(
                                        (row) => String(row.role || "").toLowerCase() === "pending",
                                      );
                                      setPendingUsers(pending);
                                      setMsg(`${email} is now ${role}.`);
                                    })
                                  }
                                >
                                  Approve
                                </button>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              <h4 style={{ marginTop: "1rem" }}>All users ({users.length})</h4>
              <div style={{ overflowX: "auto", marginTop: "0.5rem" }}>
                <table>
                  <thead>
                    <tr>
                      <th>Email</th>
                      <th>Role</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {users.map((u) => {
                      const email = String(u.email || "");
                      return (
                        <tr key={email}>
                          <td>{email}</td>
                          <td>{String(u.role || "")}</td>
                          <td>
                            <button
                              type="button"
                              className="secondary"
                              onClick={() => {
                                setSelectedUser(email);
                                setUserRole(String(u.role || "chemist"));
                                void api.userStations(email).then((r) => setUserStations(r.station_ids));
                                void api.listUserApiKeys(email).then((r) => setApiKeys(r.keys || []));
                              }}
                            >
                              Select
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              {selectedUser && p.manage_users && (
                <div style={{ marginTop: "1rem" }}>
                  <h4>{selectedUser}</h4>
                  <div className="row" style={{ flexWrap: "wrap" }}>
                    <label>
                      Role
                      <select value={userRole} onChange={(e) => setUserRole(e.target.value)}>
                        <option value="admin">admin</option>
                        <option value="manager">manager</option>
                        <option value="chemist">chemist</option>
                      </select>
                    </label>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() =>
                        void withBusy(async () => {
                          await api.setUserRole(selectedUser, userRole);
                          const u = await api.adminUsers();
                          const all = u.users || [];
                          setUsers(all);
                          setPendingUsers(
                            all.filter((row) => String(row.role || "").toLowerCase() === "pending"),
                          );
                          setMsg(`Role updated for ${selectedUser}.`);
                        })
                      }
                    >
                      Save role
                    </button>
                    <button
                      type="button"
                      className="secondary"
                      disabled={busy}
                      onClick={() =>
                        void withBusy(async () => {
                          const res = await api.mintUserApiKey(selectedUser);
                          setMintedKey(res.api_key);
                          const keys = await api.listUserApiKeys(selectedUser);
                          setApiKeys(keys.keys || []);
                          setMsg("API key minted — copy it now; it will not be shown again.");
                        })
                      }
                    >
                      Mint API key
                    </button>
                  </div>
                  {mintedKey && (
                    <p>
                      <code>{mintedKey}</code>
                    </p>
                  )}
                  <label style={{ display: "block", marginTop: "0.75rem" }}>
                    Station grants
                    <select
                      multiple
                      value={userStations}
                      style={{ minHeight: 100, display: "block", width: "100%" }}
                      onChange={(e) =>
                        setUserStations(
                          Array.from(e.target.selectedOptions).map((o) => o.value),
                        )
                      }
                    >
                      {allStations.map((s) => (
                        <option key={s.id} value={s.id}>
                          {s.name} ({s.id})
                        </option>
                      ))}
                    </select>
                  </label>
                  <button
                    type="button"
                    style={{ marginTop: "0.5rem" }}
                    disabled={busy}
                    onClick={() =>
                      void withBusy(async () => {
                        const res = await api.setUserStations(selectedUser, userStations);
                        setUserStations(res.station_ids);
                        setMsg("Station grants saved.");
                      })
                    }
                  >
                    Save station grants
                  </button>
                  {apiKeys.length > 0 && (
                    <ul style={{ marginTop: "0.75rem" }}>
                      {apiKeys.map((k) => {
                        const hash = String(k.key_hash || "");
                        return (
                          <li key={hash}>
                            {String(k.label || "key")} · {String(k.created_at || "")}
                            {!k.revoked_at && (
                              <button
                                type="button"
                                className="secondary"
                                style={{ marginLeft: 8 }}
                                onClick={() =>
                                  void withBusy(async () => {
                                    await api.revokeApiKey(hash);
                                    const keys = await api.listUserApiKeys(selectedUser);
                                    setApiKeys(keys.keys || []);
                                    setMsg("API key revoked.");
                                  })
                                }
                              >
                                Revoke
                              </button>
                            )}
                          </li>
                        );
                      })}
                    </ul>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      )}

      {section === "history" && (
        <div className="card">
          <h3>Run history</h3>
          <button
            type="button"
            disabled={busy || !stationId}
            onClick={() =>
              void withBusy(async () => {
                const res = await api.adminRunHistory(stationId, 40);
                setHistory(res.history || []);
              })
            }
          >
            Load history
          </button>
          {history.length > 0 && (
            <div style={{ overflowX: "auto", marginTop: "0.75rem" }}>
              <table>
                <thead>
                  <tr>
                    <th>run_id</th>
                    <th>status</th>
                    <th>started</th>
                  </tr>
                </thead>
                <tbody>
                  {history.map((h) => (
                    <tr key={String(h.run_id)}>
                      <td>{String(h.run_id || "")}</td>
                      <td>{String(h.status || "")}</td>
                      <td>{String(h.started_at || h.created_at || "")}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </>
  );
}
