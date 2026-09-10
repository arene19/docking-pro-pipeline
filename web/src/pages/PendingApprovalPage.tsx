import { clearDesktopSession, desktopSsoLogin, isDesktopShell } from "../desktop";
import { useAppState } from "../state";
import { useState } from "react";

export function PendingApprovalPage() {
  const { pendingEmail, identityEmail, signOut, clearPendingApproval, exchangeDesktopAuthCode, ssoProviders } =
    useAppState();
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const email = pendingEmail || identityEmail || "your account";
  const desktop = isDesktopShell();
  const providers = ssoProviders.length ? ssoProviders : ["google"];

  const onCheck = async () => {
    setBusy(true);
    setMsg(null);
    try {
      if (!desktop) {
        setMsg(
          "Open the desktop app and sign in again to check approval status, or ask an administrator to approve your account.",
        );
        return;
      }
      const provider = providers[0];
      const code = await desktopSsoLogin(provider, true);
      await exchangeDesktopAuthCode(code);
      // If still pending, exchange sets pending again; if approved, pending clears.
      if (localStorage.getItem("arene_pending_approval") === "1") {
        setMsg("Still pending admin approval. Ask your administrator to assign a role.");
      }
    } catch (e) {
      setMsg(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const onLogout = async () => {
    setBusy(true);
    try {
      if (desktop) await clearDesktopSession();
      clearPendingApproval();
      await signOut();
      window.location.href = "/app/";
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="login-shell">
      <div className="login-card">
        <h1>Access pending admin approval</h1>
        <p>
          You&apos;re signed in as <strong>{email}</strong>, but your account hasn&apos;t been approved
          yet. An Arene Docking administrator needs to assign you a role before you can use the app.
        </p>
        <p className="muted">
          This screen can&apos;t be bypassed from the browser — approval happens in User Management
          (Admin-only), not here.
        </p>
        {msg && <p className="error-text">{msg}</p>}
        <div className="login-actions">
          <button type="button" disabled={busy} onClick={() => void onCheck()}>
            {busy ? "Checking…" : "Check approval status"}
          </button>
          <button type="button" className="secondary" disabled={busy} onClick={() => void onLogout()}>
            Log out
          </button>
        </div>
      </div>
    </div>
  );
}
