import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { clearDesktopSession, isDesktopShell } from "../desktop";
import { triggerDownload } from "../download";
import { useAppState } from "../state";
import { TIER_ROWS_FALLBACK } from "../tierRows";
import { NoStationText } from "../components/NoStationNotice";
import ReportProblem from "../components/ReportProblem";
import { ProductSettings } from "../components/ProductSettings";

const TZ_KEY = "arene_client_timezone";

/**
 * True when the export route will drop this name and stamp the machine zone.
 * Mirrors ZoneInfo: canonical IANA ids are accepted, a fully lowercased
 * region/city such as "europe/berlin" is not, and Intl links such as EST are.
 * An empty box is not sent — the export client substitutes the browser zone.
 */
function serverIgnoresExportTimezone(name: string): boolean {
  if (!name) return false;
  const trimmed = name.trim();
  if (!trimmed) return true;
  let resolved: string;
  try {
    resolved = new Intl.DateTimeFormat("en-US", { timeZone: trimmed }).resolvedOptions().timeZone;
  } catch {
    return true;
  }
  if (resolved === trimmed || Intl.supportedValuesOf("timeZone").includes(trimmed)) return false;
  return trimmed.includes("/") && trimmed === trimmed.toLowerCase();
}

/** Parenthetical zone in export generated_at when ZoneInfo rejects the name. */
function machineExportZoneLabel(now = new Date()): string {
  const offsetMinutes = -now.getTimezoneOffset();
  const sign = offsetMinutes >= 0 ? "+" : "-";
  const abs = Math.abs(offsetMinutes);
  const hours = Math.floor(abs / 60);
  const minutes = abs % 60;
  if (minutes) {
    return `UTC${sign}${String(hours).padStart(2, "0")}:${String(minutes).padStart(2, "0")}`;
  }
  return `UTC${sign}${hours}`;
}

export function SettingsPage() {
  const navigate = useNavigate();
  const { stationId, tierHint, switchApiKey, signOut } = useAppState();
  const [showReport, setShowReport] = useState(false);
  const [keyMsg, setKeyMsg] = useState<string | null>(null);
  const [keyError, setKeyError] = useState<string | null>(null);
  const [keyBusy, setKeyBusy] = useState(false);

  async function saveApiKey() {
    const el = document.getElementById("settings-api-key") as HTMLInputElement | null;
    if (!el?.value.trim()) return;
    setKeyBusy(true);
    setKeyMsg(null);
    setKeyError(null);
    try {
      // 13#6: probed first; a different key also drops the previous user's state.
      await switchApiKey(el.value);
      el.value = "";
      setKeyMsg("API key saved for this browser session.");
    } catch (e) {
      setKeyError(e instanceof Error ? e.message : String(e));
    } finally {
      setKeyBusy(false);
    }
  }

  async function clearKeyAndSignOut() {
    // 13#7: clearing the key is a sign-out, so it is not silently re-injected.
    setKeyBusy(true);
    try {
      if (isDesktopShell()) {
        try {
          await clearDesktopSession();
        } catch {
          /* still clear the local session */
        }
      }
      await signOut();
    } finally {
      setKeyBusy(false);
    }
  }
  const [timezone, setTimezone] = useState(
    () => localStorage.getItem(TZ_KEY) || Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
  );
  const [diagMsg, setDiagMsg] = useState<string | null>(null);
  const [replayMsg, setReplayMsg] = useState<string | null>(null);
  const [showPlans, setShowPlans] = useState(tierHint === "academic");
  const [tierRows, setTierRows] = useState(TIER_ROWS_FALLBACK);
  const [tierCompareError, setTierCompareError] = useState<string | null>(null);
  const [upgradeUrl, setUpgradeUrl] = useState(
    "mailto:arene.docking.support@gmail.com?subject=Arene%20Docking%20Pro%20upgrade",
  );
  const timezoneIgnored = serverIgnoresExportTimezone(timezone);
  const machineZoneLabel = machineExportZoneLabel();

  useEffect(() => {
    localStorage.setItem(TZ_KEY, timezone);
  }, [timezone]);

  useEffect(() => {
    void api
      .tierComparison()
      .then((res) => {
        if (res.rows?.length) setTierRows(res.rows);
        if (res.upgrade_url) setUpgradeUrl(res.upgrade_url);
        setTierCompareError(null);
      })
      .catch(() => {
        setTierCompareError("The plan comparison failed.");
      });
  }, []);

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
    <>
      <div className="hero">
        <h2>Settings</h2>
        <p>
          React UI at <code>/app</code> via the REST API. Active station: {stationId || "none"}.
        </p>
      </div>
      <div className="card">
        <h3>API key</h3>
        <div className="row">
          <input
            type="password"
            placeholder="Paste DOCKING_PRO_API_KEY"
            id="settings-api-key"
          />
          <button type="button" disabled={keyBusy} onClick={() => void saveApiKey()}>
            Save
          </button>
          <button type="button" className="secondary" disabled={keyBusy} onClick={() => void clearKeyAndSignOut()}>
            Clear and sign out
          </button>
        </div>
        {keyMsg && <p className="muted">{keyMsg}</p>}
        {keyError && <p className="error-text">{keyError}</p>}
      </div>

      <div className="card">
        <h3>Client timezone</h3>
        <p className="muted" style={{ marginTop: 0 }}>
          Stored in this browser and sent with exports. The server uses this name for the export
          timestamp when it accepts it.
        </p>
        <input
          id="settings-client-timezone"
          value={timezone}
          aria-invalid={timezoneIgnored}
          aria-describedby={timezoneIgnored ? "settings-timezone-fallback" : undefined}
          className={timezoneIgnored ? "field-invalid" : undefined}
          onChange={(e) => setTimezone(e.target.value)}
          style={{ minWidth: "16rem" }}
          spellCheck={false}
        />
        {timezoneIgnored && (
          <p id="settings-timezone-fallback" className="warn-text" role="alert">
            This name is ignored. Export timestamps use the machine zone ({machineZoneLabel}).
          </p>
        )}
      </div>

      <div className="card">
        <h3>Guided first docking</h3>
        <p className="muted" style={{ marginTop: 0 }}>
          Pro: replay the structure → site → small dock → figures guide for this station.
        </p>
        {tierHint === "academic" ? (
          <p className="muted">
            Academic includes a guided quick start at Stations → Academic quick start
            (CSV export path). Upgrade to Pro for the full guided docking wizard,
            library presets, and medchem/benchmark packs.
          </p>
        ) : (
          <>
            <button
              type="button"
              disabled={!stationId}
              onClick={() => {
                if (!stationId) return;
                setReplayMsg(null);
                void api
                  .firstRunAction(stationId, "reset")
                  .then(() => navigate("/first-run"))
                  .catch((e) => setReplayMsg(e instanceof Error ? e.message : String(e)));
              }}
            >
              Replay first-run guide
            </button>
            {replayMsg && (
              <p className="warn-text" role="alert">
                {replayMsg}
              </p>
            )}
          </>
        )}
        {!stationId && tierHint !== "academic" && (
          <p className="muted">
            <NoStationText />
          </p>
        )}
      </div>

      <div className="card">
        <h3>Scientific limitations</h3>
        <p className="muted" style={{ marginTop: 0 }}>
          Score interpretation, ADMET heuristics, and salt SMILES caveats are documented in the install
          folder.
        </p>
        <ul>
          <li>
            <code>docs/SCIENTIFIC_LIMITATIONS.md</code> — score interpretation, ADMET heuristics, salt
            SMILES
          </li>
          <li>
            <code>docs/VALIDATION_CHECKLIST.md</code> — when to trust receptor prep / scores
          </li>
          <li>
            <code>docs/TIER_COMPARISON.md</code> — Academic vs Pro vs Enterprise
          </li>
        </ul>
        <p className="muted">
          Results for this station are saved under <code>workspaces/{stationId || "<station>"}/results/</code>.
        </p>
      </div>

      <div className="card">
        <h3>Diagnostics</h3>
        <p className="muted" style={{ marginTop: 0 }}>
          Tier, version, and environment summary for support (Chemist, Manager, or Admin when RBAC is
          on).
        </p>
        <button type="button" onClick={() => void downloadDiagnostics()}>
          Download diagnostics
        </button>
        {diagMsg && <p className="muted">{diagMsg}</p>}
      </div>

      {showReport ? (
        <ReportProblem onClose={() => setShowReport(false)} />
      ) : (
        <div className="card">
          <h3>Report a problem</h3>
          <p className="muted" style={{ marginTop: 0 }}>
            Sends us the error code, the log around it and facts about this PC — never your
            structures, SMILES or results unless you choose to attach them. You can see the whole
            report before it goes, or save it to a file if this PC has no outbound access.
          </p>
          <button type="button" onClick={() => setShowReport(true)}>
            Report a problem
          </button>
        </div>
      )}

      {(tierHint === "academic" || showPlans) && (
        <div className="card">
          <div className="row" style={{ justifyContent: "space-between" }}>
            <h3 style={{ margin: 0 }}>Compare plans</h3>
            {tierHint !== "academic" && (
              <button type="button" className="secondary" onClick={() => setShowPlans(false)}>
                Hide
              </button>
            )}
          </div>
          {tierHint === "academic" && (
            <p className="muted">
              Academic tier: Vina scoring only, fpocket pocket detection. Upgrade to Pro for GNINA, PLIP,
              batch CSV screening, ensemble docking, and deeper analysis.
            </p>
          )}
          {tierCompareError && (
            <p className="warn-text" role="alert">
              {tierCompareError}
            </p>
          )}
          {tierRows.length > 0 && (
            <table>
              <thead>
                <tr>
                  <th>Feature</th>
                  <th>Academic</th>
                  <th>Pro</th>
                  <th>Enterprise</th>
                </tr>
              </thead>
              <tbody>
                {tierRows.map((r) => (
                  <tr key={r.feature}>
                    <td>{r.feature}</td>
                    <td>{r.academic}</td>
                    <td>{r.pro}</td>
                    <td>{r.enterprise}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {tierHint !== "enterprise" && (
            <p style={{ marginTop: "0.75rem" }}>
              <a href={upgradeUrl}>
                {tierHint === "pro" ? "Upgrade to Enterprise — contact sales" : "Upgrade to Pro — contact sales"}
              </a>
            </p>
          )}
        </div>
      )}
      {tierHint !== "academic" && !showPlans && (
        <div className="card">
          <button type="button" className="secondary" onClick={() => setShowPlans(true)}>
            Show tier comparison
          </button>
        </div>
      )}
      <ProductSettings />
    </>
  );
}
