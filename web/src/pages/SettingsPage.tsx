import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, clearApiKey, setApiKey } from "../api";
import { triggerDownload } from "../download";
import { useAppState } from "../state";

const TZ_KEY = "arene_client_timezone";

export function SettingsPage() {
  const navigate = useNavigate();
  const { stationId, tierHint } = useAppState();
  const [timezone, setTimezone] = useState(
    () => localStorage.getItem(TZ_KEY) || Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
  );
  const [diagMsg, setDiagMsg] = useState<string | null>(null);
  const [showPlans, setShowPlans] = useState(tierHint === "academic");
  const [tierRows, setTierRows] = useState<
    Array<{ feature: string; academic: string; pro: string; enterprise: string }>
  >([]);
  const [upgradeUrl, setUpgradeUrl] = useState(
    "mailto:sales@arenedocking.com?subject=Arene%20Docking%20Pro%20upgrade",
  );

  useEffect(() => {
    localStorage.setItem(TZ_KEY, timezone);
  }, [timezone]);

  useEffect(() => {
    void api
      .tierComparison()
      .then((res) => {
        setTierRows(res.rows || []);
        if (res.upgrade_url) setUpgradeUrl(res.upgrade_url);
      })
      .catch(() => undefined);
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
          <button
            type="button"
            onClick={() => {
              const el = document.getElementById("settings-api-key") as HTMLInputElement | null;
              if (el?.value) setApiKey(el.value);
            }}
          >
            Save
          </button>
          <button type="button" className="secondary" onClick={() => clearApiKey()}>
            Clear
          </button>
        </div>
      </div>

      <div className="card">
        <h3>Client timezone</h3>
        <p className="muted" style={{ marginTop: 0 }}>
          Used for local display of export timestamps (stored in this browser).
        </p>
        <input value={timezone} onChange={(e) => setTimezone(e.target.value)} style={{ minWidth: "16rem" }} />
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
          <button
            type="button"
            disabled={!stationId}
            onClick={() => {
              if (!stationId) return;
              void api
                .firstRunAction(stationId, "reset")
                .then(() => navigate("/first-run"))
                .catch((e) => setDiagMsg(e instanceof Error ? e.message : String(e)));
            }}
          >
            Replay first-run guide
          </button>
        )}
        {!stationId && tierHint !== "academic" && (
          <p className="muted">Select a station first.</p>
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
          Tier, version, and environment summary for support (Manager+/Admin when RBAC is on).
        </p>
        <button type="button" onClick={() => void downloadDiagnostics()}>
          Download diagnostics
        </button>
        {diagMsg && <p className="muted">{diagMsg}</p>}
      </div>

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
          <p style={{ marginTop: "0.75rem" }}>
            <a href={upgradeUrl}>Upgrade to Pro — contact sales</a>
          </p>
        </div>
      )}
      {tierHint !== "academic" && !showPlans && (
        <div className="card">
          <button type="button" className="secondary" onClick={() => setShowPlans(true)}>
            Show tier comparison
          </button>
        </div>
      )}
    </>
  );
}
