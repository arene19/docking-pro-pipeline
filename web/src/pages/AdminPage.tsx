import { useCallback, useEffect, useRef, useState } from "react";
import { api, type AdminCapabilities } from "../api";
import { useAppState } from "../state";
import { Tip } from "../Tip";
import { triggerDownload } from "../download";
import { missingLogWarning } from "../adminMissingLogs";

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
  /** Exactly what the visible preview was computed for; Confirm purge applies this. */
  const [retentionPreviewed, setRetentionPreviewed] = useState<{
    days: number;
    stationId: string | null;
  } | null>(null);

  const [holds, setHolds] = useState<Record<string, unknown>[]>([]);
  const [holdRunId, setHoldRunId] = useState("");
  const [holdReason, setHoldReason] = useState("legal hold");
  const [iqoq, setIqoq] = useState<Record<string, unknown>[] | null>(null);

  const [usage, setUsage] = useState<Record<string, unknown> | null>(null);
  const [saml, setSaml] = useState<Awaited<ReturnType<typeof api.samlReadiness>> | null>(null);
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
  // Saved role (not the unsaved dropdown): admins ignore station grants.
  const selectedUserIsAdmin =
    String(
      users.find((u) => String(u.email || "") === selectedUser)?.role || "",
    ).toLowerCase() === "admin";
  const [userRole, setUserRole] = useState("chemist");
  const [userStations, setUserStations] = useState<string[]>([]);
  const [stationsReadyEmail, setStationsReadyEmail] = useState<string | null>(null);
  const [allStations, setAllStations] = useState<Array<{ id: string; name: string }>>([]);
  /** 13#5: a minted key is shown only under the user it was minted for. */
  const [mintedKey, setMintedKey] = useState<{ email: string; key: string } | null>(null);
  const selectedUserRef = useRef("");
  const userDetailGen = useRef(0);
  const [apiKeys, setApiKeys] = useState<Record<string, unknown>[]>([]);
  const [history, setHistory] = useState<Record<string, unknown>[]>([]);
  const [historyNote, setHistoryNote] = useState<string | null>(null);
  const [missingLogNote, setMissingLogNote] = useState<string | null>(null);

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

  // Default the retention threshold from server config once; never mid-preview.
  const canRetention = Boolean(caps?.features?.audit_trail && caps?.permissions?.delete_stations);
  useEffect(() => {
    if (!canRetention) return;
    let cancelled = false;
    void api
      .retentionConfig()
      .then((cfg) => {
        if (!cancelled && cfg.retention_days) setRetentionDays(cfg.retention_days);
      })
      .catch(() => {
        /* keep the local default */
      });
    return () => {
      cancelled = true;
    };
  }, [canRetention]);

  // A preview belongs to one station; switching stations invalidates it.
  useEffect(() => {
    setRetentionCandidates([]);
    setRetentionPreviewed(null);
  }, [stationId]);

  function clearRetentionPreview() {
    setRetentionCandidates([]);
    setRetentionPreviewed(null);
    setRetentionBytes(0);
  }

  /** Threshold or scope edited: the visible preview (and its "eligible" line) no longer applies. */
  function invalidateRetentionPreview() {
    if (retentionPreviewed) setMsg(null);
    clearRetentionPreview();
  }

  /** Download a certificate; a missing one shows the reason, never the saved-file sentence. */
  function downloadCertificate(fmt: "pdf" | "txt", runId: string, runStationId?: string | null) {
    const sid = runStationId || stationId || null;
    const call =
      fmt === "pdf" ? api.downloadAuditCertificatePdf : api.downloadAuditCertificateTxt;
    void call(runId, sid)
      .then(({ blob, filename }) => {
        if (!blob.size) {
          setMsg(null);
          setError(
            `Audit certificate unavailable for ${runId}: the server returned an empty file. No file was saved.`,
          );
          return;
        }
        setError(null);
        setMsg(triggerDownload(blob, filename));
      })
      .catch((e) => {
        setMsg(null);
        setError(e instanceof Error ? e.message : String(e));
      });
  }

  /** The current station id only when the server lists it for this caller; never a stale id. */
  async function openableStationId(): Promise<string | null> {
    if (!stationId) return null;
    try {
      const listed = await api.listStations();
      return (listed.stations || []).some((st) => st.id === stationId) ? stationId : null;
    } catch {
      return null;
    }
  }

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

  function openManagedUser(email: string, role: string) {
    const gen = ++userDetailGen.current;
    const switchingUser = email !== selectedUserRef.current;
    selectedUserRef.current = email;
    setSelectedUser(email);
    setUserRole(role || "chemist");
    if (switchingUser) {
      setMintedKey(null);
      setApiKeys([]);
      setUserStations([]);
    }
    setStationsReadyEmail(null);
    void api
      .userStations(email)
      .then((r) => {
        if (userDetailGen.current !== gen) return;
        setUserStations(r.station_ids || []);
        setStationsReadyEmail(email);
      })
      .catch((e) => {
        if (userDetailGen.current !== gen) return;
        setError(e instanceof Error ? e.message : String(e));
      });
    void api
      .listUserApiKeys(email)
      .then((r) => {
        if (userDetailGen.current !== gen) return;
        setApiKeys(r.keys || []);
      })
      .catch((e) => {
        if (userDetailGen.current !== gen) return;
        setError(e instanceof Error ? e.message : String(e));
      });
  }

  if (!isEnt) {
    return (
      <>
        <div className="hero">
          <h2>6. Admin</h2>
          <p>
            Server tier is <strong>{tierHint}</strong>. Enterprise Admin (SSO users, ELN, audit,
            retention) requires an Enterprise license.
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

  // Each section is shown only when the signed-in role can call its routes:
  // audit / compliance / usage / identity / ELN need view_audit_trail, retention
  // needs delete_stations, user management needs manage_users.
  const canAudit = Boolean(p.view_audit_trail);
  const nav: Array<{ id: Section; label: string; show: boolean }> = [
    { id: "overview", label: "Overview", show: true },
    { id: "audit", label: "Audit", show: Boolean(f?.audit_trail) && canAudit },
    { id: "retention", label: "Retention", show: Boolean(f?.audit_trail) && Boolean(p.delete_stations) },
    { id: "compliance", label: "Compliance pack", show: Boolean(f?.compliance_pack) && canAudit },
    { id: "usage", label: "Usage / cloud", show: Boolean(f?.cloud_batch) && canAudit },
    { id: "identity", label: "Identity", show: Boolean(f?.identity_metering) && canAudit },
    { id: "eln", label: "ELN", show: Boolean(f?.eln_connectors) && canAudit },
    { id: "users", label: "Users / SSO", show: Boolean(f?.team_workspace) && Boolean(p.manage_users) },
    { id: "history", label: "Run history", show: true },
  ];
  const shown = (id: Section) => nav.some((n) => n.id === id && n.show);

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

      {section === "audit" && shown("audit") && (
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
                    const rows = res.runs || [];
                    setTeamRuns(rows);
                    // The table renders every loaded row, so the count matches the screen.
                    setMsg(`Loaded ${rows.length} team run(s).`);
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
                    {teamRuns.map((r) => {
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
                                downloadCertificate("pdf", id, String(r.station_id || "") || null)
                              }
                            >
                              PDF
                            </button>{" "}
                            <button
                              type="button"
                              className="secondary"
                              onClick={() =>
                                downloadCertificate("txt", id, String(r.station_id || "") || null)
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
                disabled={!auditRunId.trim()}
                onClick={() => downloadCertificate("pdf", auditRunId.trim())}
              >
                Download certificate PDF
              </button>
            </div>
          </div>

          {f?.compliance_pack && (
            <div className="card">
              <h3>
                E-sign audit certificate{" "}
                <Tip text="Electronic signature on an audit certificate (Compliance pack). Supports 21 CFR Part 11 workflows; validation is the customer's responsibility." />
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
                      <option value="released_for_archive">released for archive</option>
                    </select>
                  </label>
                  <label>
                    Re-auth token / password
                    <input
                      type="password"
                      value={esignToken}
                      onChange={(e) => setEsignToken(e.target.value)}
                      placeholder={
                        caps?.esign_reauth === "pin"
                          ? "required — e-sign PIN"
                          : caps?.esign_reauth === "sso"
                            ? "not required — SSO identity is used"
                            : caps?.esign_reauth === "unconfigured"
                              ? "signing disabled — e-sign PIN not configured"
                              : "required if an e-sign PIN is configured"
                      }
                    />
                  </label>
                  <button
                    type="button"
                    disabled={
                      busy ||
                      !(esignRunId || auditRunId) ||
                      (caps?.esign_reauth === "pin" && !esignToken.trim())
                    }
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

      {section === "retention" && shown("retention") && (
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
                    onChange={(e) => {
                      setRetentionDays(Number(e.target.value) || 90);
                      invalidateRetentionPreview();
                    }}
                  />
                </label>
                <label>
                  Scope
                  <select
                    value={retentionScope}
                    onChange={(e) => {
                      setRetentionScope(e.target.value as "all" | "station");
                      invalidateRetentionPreview();
                    }}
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
                      setMsg(null);
                      const scopeStation = retentionScope === "station" ? stationId : null;
                      const preview = await api.retentionPreview({
                        retention_days: retentionDays,
                        station_id: scopeStation,
                      });
                      setRetentionCandidates(preview.candidates || []);
                      setRetentionBytes(preview.total_purgeable_bytes || 0);
                      setRetentionPreviewed({
                        days: preview.retention_days || retentionDays,
                        stationId: scopeStation,
                      });
                      setMsg(
                        `${preview.candidates?.length || 0} run(s) older than ${preview.retention_days || retentionDays} day(s) eligible (${fmtBytes(preview.total_purgeable_bytes || 0)}).`,
                      );
                    })
                  }
                >
                  Preview
                </button>
                <button
                  type="button"
                  disabled={busy || !retentionCandidates.length || !retentionPreviewed}
                  onClick={() =>
                    void withBusy(async () => {
                      if (!retentionPreviewed) return;
                      setMsg(null);
                      // Apply exactly the threshold and scope the visible preview used.
                      const result = await api.retentionApply({
                        retention_days: retentionPreviewed.days,
                        station_id: retentionPreviewed.stationId,
                        run_ids: retentionCandidates.map((c) => c.run_id),
                      });
                      const held = result.skipped_legal_hold || [];
                      const skipped = Array.from(
                        new Set([...(result.skipped_run_ids || []), ...held]),
                      );
                      clearRetentionPreview();
                      let line = `Purged ${result.purged.length} run(s) (${fmtBytes(result.total_bytes_freed)}) older than ${result.retention_days} day(s).`;
                      if (skipped.length) {
                        const heldSet = new Set(held);
                        line += ` Skipped ${skipped.length} run(s): ${skipped
                          .map((id) => (heldSet.has(id) ? `${id} (legal hold)` : id))
                          .join(", ")}.`;
                      }
                      setMsg(line);
                    })
                  }
                >
                  Confirm purge
                </button>
              </div>
              {retentionCandidates.length > 0 && (
                <div style={{ overflowX: "auto", marginTop: "0.75rem" }}>
                  <p className="muted">
                    {fmtBytes(retentionBytes)} reclaimable · preview for runs older than{" "}
                    {retentionPreviewed?.days ?? retentionDays} day(s)
                  </p>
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

      {section === "compliance" && shown("compliance") && (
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
                    setMsg(null);
                    await api.setLegalHold({
                      station_id: stationId!,
                      run_id: holdRunId.trim() || null,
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
                    setMsg(null);
                    const runId = holdRunId.trim() || null;
                    const res = await api.clearLegalHold(stationId!, runId);
                    const listed = await api.listLegalHolds(stationId);
                    const rows = listed.holds || [];
                    setHolds(rows);
                    const perRun = rows
                      .filter((h) => String(h.station_id || "") === stationId && h.run_id)
                      .map((h) => String(h.run_id));
                    if (!res.cleared) {
                      setError(
                        runId
                          ? `No legal hold on run ${runId} in station ${stationId}; nothing was cleared.`
                          : `No station-wide legal hold on ${stationId}; nothing was cleared.${
                              perRun.length
                                ? ` Per-run holds are set separately — enter a run ID to clear one (${perRun.join(", ")}).`
                                : ""
                            }`,
                      );
                      return;
                    }
                    if (runId) {
                      setMsg(`Legal hold cleared. Run ${runId} in station ${stationId} is no longer held.`);
                    } else if (perRun.length) {
                      setMsg(
                        `Station-wide legal hold on ${stationId} cleared. ${perRun.length} per-run hold(s) are still in place: ${perRun.join(", ")}.`,
                      );
                    } else {
                      setMsg(`Legal hold cleared. Station ${stationId} has no remaining holds.`);
                    }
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

      {section === "usage" && shown("usage") && (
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

      {section === "identity" && shown("identity") && (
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
          {saml && <SamlReadinessSummary saml={saml} />}
          {(scim || metering) && (
            <pre className="log-pane" style={{ marginTop: "0.75rem", maxHeight: 320 }}>
              {JSON.stringify({ scim, metering }, null, 2)}
            </pre>
          )}
        </div>
      )}

      {section === "eln" && shown("eln") && (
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
                  setElnPreview(await api.elnDryRunPreview(await openableStationId()));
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
                const name = String(c.display_name || c.key || c.name || "Connector");
                const configured = Boolean(c.configured);
                const enabled = Boolean(c.enabled);
                return (
                  <li key={key}>
                    <strong>{name}</strong> ·{" "}
                    <span className={configured ? "tl-good" : "tl-bad"}>
                      {configured ? "configured" : "not configured"}
                    </span>
                    {enabled ? "" : " · not enabled"}{" "}
                    <button
                      type="button"
                      className="secondary"
                      onClick={() =>
                        void withBusy(async () => {
                          setMsg(null);
                          const res = await api.testElnConnector(key);
                          const message = String(res.message || "").trim();
                          if (!res.ok) {
                            throw new Error(`${name} test failed${message ? `: ${message}` : "."}`);
                          }
                          setMsg(`${name} test passed${message ? `: ${message}` : "."}`);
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
          {elnPreview && <ElnDryRunSummary preview={elnPreview} />}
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
                  const res = await api.elnDryRunPush(await openableStationId(), true);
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

      {section === "users" && shown("users") && (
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
              disabled={busy || !p.manage_users}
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
                    const email = String(all[0].email || "");
                    if (email) openManagedUser(email, String(all[0].role || "chemist"));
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
                              disabled={busy}
                              onClick={() => openManagedUser(email, String(u.role || "chemist"))}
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
                          setMsg(`${selectedUser} is now ${userRole}.`);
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
                          // 13#5: the key belongs to the user it was minted for,
                          // even if the selection changes while it is in flight.
                          const email = selectedUser;
                          const gen = userDetailGen.current;
                          const res = await api.mintUserApiKey(email);
                          setMintedKey({ email, key: res.api_key });
                          setMsg(`API key minted for ${email} — copy it now; it will not be shown again.`);
                          const keys = await api.listUserApiKeys(email);
                          if (userDetailGen.current === gen) setApiKeys(keys.keys || []);
                        })
                      }
                    >
                      Mint API key
                    </button>
                  </div>
                  {mintedKey && mintedKey.email === selectedUser && (
                    <p>
                      <code>{mintedKey.key}</code>
                    </p>
                  )}
                  {selectedUserIsAdmin && (
                    <p className="muted" style={{ marginTop: "0.75rem", marginBottom: 0 }}>
                      {selectedUser} is an admin. Admins open every station, so station grants do
                      not change what this user can see. Change the role first to scope access.
                    </p>
                  )}
                  <label style={{ display: "block", marginTop: "0.75rem" }}>
                    Station grants
                    <select
                      multiple
                      value={userStations}
                      disabled={stationsReadyEmail !== selectedUser || selectedUserIsAdmin}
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
                    disabled={busy || stationsReadyEmail !== selectedUser || selectedUserIsAdmin}
                    onClick={() => {
                      if (stationsReadyEmail !== selectedUser || selectedUserIsAdmin) return;
                      void withBusy(async () => {
                        const res = await api.setUserStations(selectedUser, userStations);
                        setUserStations(res.station_ids);
                        setStationsReadyEmail(selectedUser);
                        setMsg(
                          `Station grants saved — ${selectedUser} is granted ${
                            res.station_ids.length
                              ? res.station_ids.join(", ")
                              : "no stations"
                          }.`,
                        );
                      });
                    }}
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
                                disabled={busy}
                                onClick={() =>
                                  void withBusy(async () => {
                                    const email = selectedUser;
                                    const gen = userDetailGen.current;
                                    await api.revokeApiKey(hash);
                                    setMsg(`API key revoked for ${email}.`);
                                    const keys = await api.listUserApiKeys(email);
                                    if (userDetailGen.current === gen) setApiKeys(keys.keys || []);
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
                setHistoryNote(null);
                const res = await api.adminRunHistory(stationId, 40);
                setMissingLogNote(missingLogWarning(res.runs_missing_audit_log));
                const rows = res.history || [];
                setHistory(rows);
                if (!rows.length) {
                  setHistoryNote(
                    res.runs_dir_found === false
                      ? `No run history was found: station ${stationId} has no runs folder yet.`
                      : `No run history was found for station ${stationId}.`,
                  );
                }
              })
            }
          >
            Load history
          </button>
          {missingLogNote && (
            <p className="error" style={{ marginTop: "0.75rem" }} data-testid="missing-audit-log-note">
              {missingLogNote}
            </p>
          )}
          {historyNote && !history.length && (
            <p className="muted" style={{ marginTop: "0.75rem" }}>
              {historyNote}
            </p>
          )}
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

/** Readable Benchling dry-run preview (synthetic demo hits) instead of raw JSON. */
function ElnDryRunSummary({ preview }: { preview: Record<string, unknown> }) {
  const ligands = Array.isArray(preview.ligands)
    ? (preview.ligands as Array<Record<string, unknown>>)
    : [];
  const text = (v: unknown) => (v == null || v === "" ? "—" : String(v));
  return (
    <div style={{ marginTop: "0.75rem" }}>
      <p className="muted" style={{ marginTop: 0 }}>
        Dry-run preview (synthetic demo hits) · run <code>{text(preview.run_id)}</code> · station{" "}
        <code>{text(preview.station_id)}</code> · project {text(preview.project_name)} ·{" "}
        {ligands.length} ligand(s)
      </p>
      {ligands.length > 0 && (
        <div className="table-wrap">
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
              {ligands.slice(0, 10).map((lig, i) => (
                <tr key={`${text(lig.ligand_name)}-${i}`}>
                  <td>{text(lig.ligand_name)}</td>
                  <td>{text(lig.best_affinity)}</td>
                  <td>{text(lig.target)}</td>
                  <td className="muted">{text(lig.interactions_summary)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

/** SAML→OIDC bridge readiness in words (ready / not ready plus each check). */
function SamlReadinessSummary({
  saml,
}: {
  saml: {
    ready?: boolean;
    provider?: string | null;
    oidc_configured?: boolean;
    redirect_uri_ok?: boolean;
    cookie_secret_ok?: boolean;
    bootstrap_admins_ok?: boolean;
    notes?: string[];
  };
}) {
  const ready = Boolean(saml.ready);
  const checks: Array<[string, boolean | undefined]> = [
    ["OIDC client credentials", saml.oidc_configured],
    ["Redirect URI", saml.redirect_uri_ok],
    ["Cookie secret", saml.cookie_secret_ok],
    ["Bootstrap admins", saml.bootstrap_admins_ok],
  ];
  return (
    <div style={{ marginTop: "0.75rem" }}>
      <p style={{ marginTop: 0 }}>
        SAML→OIDC bridge:{" "}
        <strong className={ready ? "tl-good" : "tl-bad"}>{ready ? "ready" : "not ready"}</strong>
        {saml.provider ? ` · provider ${saml.provider}` : " · no SSO provider configured"}
      </p>
      <ul>
        {checks.map(([label, ok]) => (
          <li key={label}>
            {label}: <span className={ok ? "tl-good" : "tl-bad"}>{ok ? "OK" : "missing"}</span>
          </li>
        ))}
      </ul>
      {saml.notes && saml.notes.length > 0 && (
        <ul className="muted">
          {saml.notes.map((n, i) => (
            <li key={i}>{n}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
