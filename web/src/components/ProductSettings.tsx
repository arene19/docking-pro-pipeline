/** Settings: help & support, check for updates, opt-in crash reporting, legal. */

import { useEffect, useState } from "react";
import { api, type ProductInfo, type UpdateCheckResult } from "../api";
import {
  lastCrashReport,
  onCrashCaptured,
  sampleReport,
  setCrashReportingEnabled,
} from "../crashReporter";
import { LegalViewer } from "./LegalDocuments";

export function supportHref(info: ProductInfo | null): string | null {
  if (!info) return null;
  if (info.help_url) return info.help_url;
  if (info.support_url) return info.support_url;
  if (info.support_email) return `mailto:${info.support_email}?subject=${encodeURIComponent("Arene Docking support")}`;
  return null;
}

export function ProductSettings() {
  const [info, setInfo] = useState<ProductInfo | null>(null);
  const [infoError, setInfoError] = useState<string | null>(null);
  const [update, setUpdate] = useState<UpdateCheckResult | null>(null);
  const [updateBusy, setUpdateBusy] = useState(false);
  const [updateError, setUpdateError] = useState<string | null>(null);
  const [crashBusy, setCrashBusy] = useState(false);
  const [crashError, setCrashError] = useState<string | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [previewIsSample, setPreviewIsSample] = useState(true);
  const [, setTick] = useState(0);

  useEffect(() => {
    api
      .productInfo()
      .then((res) => {
        setInfo(res);
        setCrashReportingEnabled(res.crash_reports_enabled);
      })
      .catch((e) => setInfoError(e instanceof Error ? e.message : String(e)));
    return onCrashCaptured(() => setTick((n) => n + 1));
  }, []);

  async function checkUpdates() {
    setUpdateBusy(true);
    setUpdateError(null);
    setUpdate(null);
    try {
      setUpdate(await api.checkForUpdates());
    } catch (e) {
      setUpdateError(e instanceof Error ? e.message : String(e));
    } finally {
      setUpdateBusy(false);
    }
  }

  async function toggleCrash(on: boolean) {
    setCrashBusy(true);
    setCrashError(null);
    try {
      const res = await api.setCrashReports(on);
      setCrashReportingEnabled(res.crash_reports_enabled);
      setInfo((prev) => (prev ? { ...prev, crash_reports_enabled: res.crash_reports_enabled } : prev));
    } catch (e) {
      setCrashError(e instanceof Error ? e.message : String(e));
    } finally {
      setCrashBusy(false);
    }
  }

  async function showPreview() {
    const real = lastCrashReport();
    setPreviewIsSample(!real);
    setCrashError(null);
    try {
      const res = await api.previewCrashReport(real || sampleReport());
      setPreview(JSON.stringify(res.payload, null, 2));
    } catch (e) {
      setCrashError(e instanceof Error ? e.message : String(e));
    }
  }

  const help = supportHref(info);

  return (
    <>
      <div className="card">
        <h3>Help & support</h3>
        {infoError ? (
          <div className="error">Product settings could not load: {infoError}</div>
        ) : (
          <>
            <p style={{ marginTop: 0 }}>
              Arene Docking {info?.version ? `version ${info.version}` : ""}
            </p>
            <div className="row" style={{ flexWrap: "wrap" }}>
              {info?.help_url && (
                <a href={info.help_url} target="_blank" rel="noreferrer">
                  Help and documentation
                </a>
              )}
              {info?.support_url && (
                <a href={info.support_url} target="_blank" rel="noreferrer">
                  Support portal
                </a>
              )}
              {info?.support_email && <a href={`mailto:${info.support_email}`}>Email {info.support_email}</a>}
            </div>
            {info && !help && (
              <p className="muted" style={{ marginBottom: 0 }}>
                No help or support address is configured for this install yet (config/product.yaml:
                help_url, support_url, support_email). Use “Download diagnostics” in the sidebar when you
                contact your vendor.
              </p>
            )}
          </>
        )}
      </div>

      <div className="card">
        <h3>Updates</h3>
        <p className="muted" style={{ marginTop: 0 }}>
          Checks run only when you click. The app reads one version file from the address your administrator
          set and never downloads or installs anything by itself.
        </p>
        <button type="button" className="secondary" disabled={updateBusy || !info} onClick={() => void checkUpdates()}>
          {updateBusy ? "Checking…" : "Check for updates"}
        </button>
        {updateError && <div className="error">Update check failed: {updateError}</div>}
        {update && update.status === "not_configured" && (
          <p className="muted" style={{ marginBottom: 0 }}>
            {update.message} An administrator can set update_manifest_url in config/product.yaml.
          </p>
        )}
        {update && update.status === "error" && <div className="error">{update.message}</div>}
        {update && update.status === "disabled" && (
          <p className="muted" style={{ marginBottom: 0 }}>
            {update.message}
          </p>
        )}
        {update && update.status === "moved" && (
          <p className="muted" style={{ marginBottom: 0 }}>
            {update.message} Click again to check for a new version.
          </p>
        )}
        {update && update.status === "ok" && (
          <div className={update.update_available ? "warn-banner" : "success"} style={{ marginTop: "0.6rem" }}>
            {update.update_available ? (
              <>
                Version {update.latest_version} is available (you have {update.current_version}).
                {update.released ? ` Released ${update.released}.` : ""} {update.message || ""}{" "}
                {update.notes_url && (
                  <a href={update.notes_url} target="_blank" rel="noreferrer">
                    Release notes
                  </a>
                )}{" "}
                {/* Not offered when the licence does not cover this release. That is
                    a signal, not enforcement: a Docker-pack update does not check. */}
                {update.download_url && update.entitled !== false && (
                  <a href={update.download_url} target="_blank" rel="noreferrer">
                    Download page
                  </a>
                )}
                {update.entitled === false && update.maintenance && (
                  <div style={{ marginTop: "0.4rem" }}>
                    <strong>
                      Not covered by your licence{update.maintenance.code ? ` (${update.maintenance.code})` : ""}:
                    </strong>{" "}
                    {update.maintenance.reason}.
                  </div>
                )}
              </>
            ) : (
              <>You have the latest version ({update.current_version}).</>
            )}
          </div>
        )}
        {update && update.status === "ok" && update.manifest_url_moved_to && (
          <p className="muted" style={{ marginBottom: 0 }}>
            Future update checks will use {update.manifest_url_moved_to}, which this release of the app was
            told to use by a signed update file.
          </p>
        )}
        {info?.update_manifest_url_in_use &&
          info.update_manifest_url_in_use !== info.update_manifest_url && (
            <p className="muted" style={{ marginBottom: 0 }}>
              Checks go to {info.update_manifest_url_in_use} (the address your administrator set,{" "}
              {info.update_manifest_url}, was replaced by a signed update file).
            </p>
          )}
      </div>

      <div className="card">
        <h3>Crash reporting</h3>
        <p className="muted" style={{ marginTop: 0 }}>
          Off unless turned on here. When on, an error in the app sends a short technical report to the
          vendor so it can be fixed. Your structures, ligands and results are never included. Use “Show what
          would be sent” to see the exact report.
        </p>
        <label className="check-row">
          <input
            type="checkbox"
            checked={Boolean(info?.crash_reports_enabled)}
            disabled={crashBusy || !info}
            onChange={(e) => void toggleCrash(e.target.checked)}
          />
          Send crash reports {info?.crash_reports_enabled ? "(on)" : "(off)"}
        </label>
        {info && (
          <p className="muted" style={{ margin: "0.25rem 0" }}>
            {info.crash_report_url
              ? `Reports go to ${info.crash_report_url}.`
              : "No crash-report address is configured, so nothing can be sent even when this is on."}
          </p>
        )}
        {crashError && <div className="error">{crashError}</div>}
        <button type="button" className="secondary" onClick={() => void showPreview()} disabled={!info}>
          Show what would be sent
        </button>
        {preview && (
          <>
            <p className="muted" style={{ marginBottom: "0.25rem" }}>
              {previewIsSample
                ? "No error has happened in this session, so this is an example report in the exact format."
                : "This is the last error captured in this session, exactly as it would be sent."}{" "}
              {info?.crash_reports_enabled ? "" : "Crash reporting is off: nothing is sent."}
            </p>
            <pre className="crash-preview">{preview}</pre>
          </>
        )}
      </div>

      <div className="card">
        <h3>License agreement & privacy</h3>
        <LegalViewer />
      </div>
    </>
  );
}
