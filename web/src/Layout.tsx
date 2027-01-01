import { useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { api, apiErrorStatus, type RunPreflight } from "./api";
import { MissingSavedStationNotice } from "./components/NoStationNotice";
import { OnboardingChecklist } from "./components/OnboardingChecklist";
import { supportHref } from "./components/ProductSettings";
import { clearDesktopSession, isDesktopShell } from "./desktop";
import { triggerDownload } from "./download";
import { setSignOutNotice } from "./signOutNotice";
import { liveJobWord, useAppState } from "./state";
import { TIER_ROWS_FALLBACK } from "./tierRows";

export function Layout() {
  const location = useLocation();
  const {
    stationId,
    tierHint,
    productVersion,
    identityEmail,
    signOut,
    requestLogin,
    isSignedIn,
    jobRun,
    ssoEnabled,
    connectionLost,
    clearConnectionLost,
    licenseStatus,
    deployNotices,
  } = useAppState();
  const showLicenseNotice =
    !!licenseStatus?.message && licenseStatus.severity !== "ok";
  const tierTitle =
    tierHint === "enterprise" ? "Enterprise" : tierHint === "pro" ? "Pro" : "Academic";
  const [showPlans, setShowPlans] = useState(false);
  const [tierRows, setTierRows] = useState(TIER_ROWS_FALLBACK);
  const [upgradeUrl, setUpgradeUrl] = useState(
    "mailto:arene.docking.support@gmail.com?subject=Arene%20Docking%20Pro%20upgrade",
  );
  const [diagMsg, setDiagMsg] = useState<string | null>(null);
  const [helpHref, setHelpHref] = useState<string | null>(null);
  useEffect(() => {
    void api
      .productInfo()
      .then((info) => setHelpHref(supportHref(info)))
      .catch(() => setHelpHref(null));
  }, []);
  const [authBusy, setAuthBusy] = useState(false);
  const [onboarding, setOnboarding] = useState<RunPreflight["onboarding"] | null>(null);
  /** null: not loaded / not this role's to see. "denied"/"error": the count is unknown, not zero. */
  const [pendingUsers, setPendingUsers] = useState<
    number | { unavailable: "denied" | "error"; detail: string } | null
  >(null);
  const onNewDocking = location.pathname === "/" || location.pathname === "/first-run";

  useEffect(() => {
    if (tierHint !== "academic") return;
    void api
      .tierComparison()
      .then((res) => {
        if (res.rows?.length) setTierRows(res.rows);
        if (res.upgrade_url) setUpgradeUrl(res.upgrade_url);
      })
      .catch(() => undefined);
  }, [tierHint]);

  useEffect(() => {
    if (!stationId) {
      setOnboarding(null);
      return;
    }
    let cancelled = false;
    const load = () => {
      void api
        .runPreflight(stationId)
        .then((pf) => {
          if (!cancelled) setOnboarding(pf.onboarding || null);
        })
        .catch(() => {
          if (!cancelled) setOnboarding(null);
        });
    };
    load();
    const timer = window.setInterval(load, 30_000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [stationId, jobRun?.status, jobRun?.busy]);

  useEffect(() => {
    if (!isSignedIn || !ssoEnabled || tierHint !== "enterprise") {
      setPendingUsers(null);
      return;
    }
    let cancelled = false;
    let canManage: boolean | null = null;
    const load = async () => {
      try {
        if (canManage === null) {
          const caps = await api.adminCapabilities();
          canManage = Boolean(caps.permissions?.manage_users && caps.features?.team_workspace);
        }
        if (!canManage) {
          // This role cannot list users: no badge, and no request that would be denied.
          if (!cancelled) setPendingUsers(null);
          return;
        }
        const res = await api.adminUsers("pending");
        if (!cancelled) setPendingUsers(res.users?.length || 0);
      } catch (e) {
        if (cancelled) return;
        const status = apiErrorStatus(e);
        setPendingUsers({
          unavailable: status === 403 ? "denied" : "error",
          detail: e instanceof Error ? e.message : String(e),
        });
      }
    };
    void load();
    load();
    const timer = window.setInterval(load, 30_000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [isSignedIn, ssoEnabled, tierHint, identityEmail]);

  const onSignOut = async () => {
    setAuthBusy(true);
    setDiagMsg(null);
    try {
      let savedLoginError: string | null = null;
      if (isDesktopShell()) {
        try {
          await clearDesktopSession();
        } catch (e) {
          // Still sign out here, but say the saved login is still on this device.
          savedLoginError = e instanceof Error ? e.message : String(e);
        }
      }
      await signOut();
      if (savedLoginError) {
        const notice = `Signed out, but the saved login could not be removed: ${savedLoginError}`;
        setDiagMsg(notice);
        // Layout is replaced by the login page the moment sign-out lands; leave
        // the notice where that page will find it (#15).
        setSignOutNotice(notice);
      }
      // Stay in SPA — do not hard-reload (that re-injects local_api_key).
    } catch (e) {
      setDiagMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setAuthBusy(false);
    }
  };

  const downloadDiagnostics = async () => {
    setDiagMsg(null);
    try {
      const { blob, filename } = await api.downloadDiagnostics();
      setDiagMsg(triggerDownload(blob, filename));
    } catch (e) {
      setDiagMsg(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div>
          <h1>Arene Docking</h1>
          <p className="sidebar-meta">
            {tierTitle}
            {productVersion ? ` · v${productVersion}` : ""}
            <br />
            {/* stationId stays set while the saved station is being checked; it is
                cleared only once the check finds it missing or denied. */}
            Project: {stationId || "none"}
          </p>
        </div>
        {jobRun?.busy && (
          <div className="run-badge">
            {liveJobWord(jobRun.status)}
            <small>
              {jobRun.progressLabel || jobRun.status}
              {jobRun.etaSeconds != null
                ? ` · ~${Math.max(1, Math.round(jobRun.etaSeconds / 60))} min left`
                : jobRun.pipelineStatus
                  ? ` · ${jobRun.pipelineStatus}`
                  : ""}
            </small>
          </div>
        )}
        <nav>
          <NavLink to="/" end className={onNewDocking ? "active" : undefined}>
            New docking
          </NavLink>
          <NavLink to="/stations">Projects</NavLink>
          <div className="sidebar-divider" role="separator" />
          <NavLink to="/setup">Setup</NavLink>
          <NavLink to="/ligands">Ligands</NavLink>
          <NavLink to="/run">Run</NavLink>
          <NavLink to="/results">Results</NavLink>
          <NavLink to="/compounds">Compounds</NavLink>
          <NavLink to="/export">Export</NavLink>
          {tierHint === "enterprise" && <NavLink to="/admin">Admin</NavLink>}
          <div className="sidebar-divider" role="separator" />
          <NavLink to="/settings">Settings</NavLink>
          {helpHref ? (
            <a href={helpHref} target="_blank" rel="noreferrer">
              Help &amp; support
            </a>
          ) : (
            <NavLink to="/settings" end={false}>Help &amp; support</NavLink>
          )}
        </nav>

        {typeof pendingUsers === "number" && pendingUsers > 0 && tierHint === "enterprise" && (
          <div className="sidebar-pending" role="status">
            {pendingUsers} user{pendingUsers === 1 ? "" : "s"} pending approval —{" "}
            <Link to="/admin">see Admin</Link>
          </div>
        )}
        {pendingUsers !== null && typeof pendingUsers === "object" && tierHint === "enterprise" && (
          <div className="sidebar-pending" role="status" title={pendingUsers.detail}>
            Pending approvals unknown —{" "}
            {pendingUsers.unavailable === "denied"
              ? "your role cannot list users."
              : "could not load the pending count."}
          </div>
        )}

        {/* The setup checklist belongs to the guided path, so it shows there only. */}
        {onNewDocking && (
          <OnboardingChecklist flags={onboarding} hasStation={Boolean(stationId)} />
        )}

        {tierHint === "academic" && (
          <div className="sidebar-upgrade">
            <button type="button" className="secondary" onClick={() => setShowPlans((v) => !v)}>
              {showPlans ? "Hide plans" : "Compare plans"}
            </button>
            {showPlans && (
              <div className="tier-mini">
                <table>
                  <thead>
                    <tr>
                      <th>Feature</th>
                      <th>A</th>
                      <th>P</th>
                      <th>E</th>
                    </tr>
                  </thead>
                  <tbody>
                    {tierRows.slice(0, 12).map((r) => (
                      <tr key={r.feature}>
                        <td>{r.feature}</td>
                        <td>{r.academic}</td>
                        <td>{r.pro}</td>
                        <td>{r.enterprise}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
                <a href={upgradeUrl}>Upgrade — contact sales</a>
              </div>
            )}
          </div>
        )}

        <div className="sidebar-auth">
          <button type="button" className="secondary" onClick={() => void downloadDiagnostics()}>
            Download diagnostics
          </button>
          {diagMsg && <div className="auth-email">{diagMsg}</div>}
          {isSignedIn && identityEmail && <div className="auth-email">{identityEmail}</div>}
          {isSignedIn ? (
            <button
              type="button"
              className="secondary"
              disabled={authBusy}
              onClick={() => void onSignOut()}
            >
              {authBusy ? "Logging out…" : "Log out"}
            </button>
          ) : (
            <button type="button" className="secondary" onClick={() => requestLogin()}>
              Log in
            </button>
          )}
        </div>
      </aside>
      <main className="main">
        {showLicenseNotice && licenseStatus && (
          <div
            className={`license-banner license-${licenseStatus.severity}`}
            role={licenseStatus.severity === "error" ? "alert" : "status"}
            data-testid="license-notice"
          >
            <strong>
              {licenseStatus.severity === "error"
                ? "License problem: "
                : licenseStatus.severity === "warning"
                  ? "License notice: "
                  : "License: "}
            </strong>
            {licenseStatus.message}
          </div>
        )}
        {deployNotices.map((notice) => (
          <div
            key={notice.code}
            className={`license-banner license-${notice.severity}`}
            role={notice.severity === "error" ? "alert" : "status"}
            data-testid="deploy-notice"
            data-code={notice.code}
          >
            <strong>Deployment problem: </strong>
            {notice.message}
          </div>
        ))}
        <MissingSavedStationNotice />
        {connectionLost && (
          <div className="warn-banner" role="alert" style={{ marginBottom: "0.75rem" }}>
            Connection to the docking API was lost while polling a job. Check that Docker / the API
            is running, then retry.{" "}
            <button type="button" className="secondary" onClick={() => clearConnectionLost()}>
              Dismiss
            </button>
          </div>
        )}
        <Outlet />
      </main>
    </div>
  );
}
