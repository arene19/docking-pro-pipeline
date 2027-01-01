import { clearDesktopSession, desktopSsoLogin, isDesktopShell } from "../desktop";
import { hasStoredApiKey } from "../api";
import { SSO_REMEMBER_KEY, useAppState } from "../state";
import { useState } from "react";
import { takeSignOutNotice } from "../signOutNotice";

function providerLabel(provider: string): string {
  const p = provider.toLowerCase();
  if (p === "google") return "Google";
  if (p === "okta") return "Okta";
  if (p === "azuread" || p === "azure") return "Microsoft";
  return provider;
}

export function LoginPage({ optional = false }: { optional?: boolean }) {
  const {
    ssoEnabled,
    ssoProviders,
    apiKeyRequired,
    exchangeDesktopAuthCode,
    identityEmail,
    signOut,
    cancelLogin,
    authError,
    clearAuthError,
    switchApiKey,
    licenseStatus,
  } = useAppState();
  const desktop = isDesktopShell();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Set by Layout when sign-out could not remove the saved login (#15).
  const [signOutNotice] = useState<string | null>(() => takeSignOutNotice());
  // 13#10: in a browser, keep the key for this session unless the user opts in.
  const [remember, setRemember] = useState(desktop);
  const [apiKeyInput, setApiKeyInput] = useState("");
  // Providers alone are not enough — SSO only works on Enterprise + SSO enabled.
  const showSso = ssoEnabled && ssoProviders.length > 0;
  const shownError = error ?? authError;
  const signedIn = Boolean(identityEmail && hasStoredApiKey());

  const onSsoLogin = async (provider: string) => {
    setError(null);
    clearAuthError();
    setBusy(true);
    try {
      if (desktop) {
        const code = await desktopSsoLogin(provider, remember);
        await exchangeDesktopAuthCode(code, "desktop", remember);
        return;
      }
      // Browser SSO: FastAPI starts OIDC and returns to /app/?desktop_auth_code=…
      // (or /app/?sso_error=… with the server's sentence on failure).
      sessionStorage.setItem(SSO_REMEMBER_KEY, remember ? "1" : "0");
      const q = new URLSearchParams({ provider });
      window.location.assign(`/oauth/login?${q.toString()}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(false);
    }
  };

  const onApiKeyLogin = async () => {
    setError(null);
    clearAuthError();
    const key = apiKeyInput.trim();
    if (!key) {
      setError("Paste your API key (DOCKING_PRO_API_KEY or a per-user key).");
      return;
    }
    setBusy(true);
    try {
      // 13#6: probe before storing, so a mistyped key never replaces (or logs
      // out) a working session, and a new key drops the old user's state.
      await switchApiKey(key, { remember });
      cancelLogin(true);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      // Only the bare 401 gets the generic hint; the shared-key 403 and the
      // missing-key 503 already say exactly what to do.
      setError(
        /^(invalid api key|api key required|unauthorized)$/i.test(msg.trim())
          ? "Invalid API key — check DOCKING_PRO_API_KEY or your per-user key."
          : msg,
      );
    } finally {
      setBusy(false);
    }
  };

  const onLogout = async () => {
    setBusy(true);
    try {
      if (desktop) {
        try {
          await clearDesktopSession();
        } catch {
          /* still clear local */
        }
      }
      await signOut();
    } finally {
      setBusy(false);
    }
  };

  if (signedIn && !optional) {
    return (
      <div className="login-shell">
        <div className="login-card">
          <h1>Arene Docking</h1>
          <p className="muted">Signed in as {identityEmail}</p>
          {shownError && <p className="error-text">{shownError}</p>}
          <button type="button" className="secondary" disabled={busy} onClick={() => void onLogout()}>
            Log out
          </button>
        </div>
      </div>
    );
  }

  return (
    <div className="login-shell">
      <div className="login-card">
        <h1>Arene Docking</h1>
        <p>
          {showSso
            ? "Sign in with your organization account, or use an API key."
            : apiKeyRequired
              ? "Enter your license API key to continue."
              : "Optional sign-in: API key or SSO (when configured)."}
        </p>
        {shownError && <p className="error-text">{shownError}</p>}
        {signOutNotice && <p className="error-text" data-testid="login-signout-notice">{signOutNotice}</p>}
        {/* A refused licence key (missing, mistyped, truncated) used to be a dead page; the
            install now starts as Academic, and the first screen a lab owner sees is this
            one, so the reason is shown here and not only inside the app (tier test 6.05, 6.06). */}
        {licenseStatus && licenseStatus.severity === "error" && licenseStatus.message && (
          <div
            className="license-banner license-error"
            role="alert"
            data-testid="login-license-notice"
          >
            <strong>License problem: </strong>
            {licenseStatus.message}
          </div>
        )}

        {showSso && (
          <div className="login-sso">
            <div className="login-actions">
              {(ssoProviders.length ? ssoProviders : ["google"]).map((provider) => (
                <button
                  key={provider}
                  type="button"
                  disabled={busy}
                  onClick={() => void onSsoLogin(provider)}
                >
                  {busy
                    ? desktop
                      ? "Opening browser…"
                      : "Redirecting…"
                    : `Log in with ${providerLabel(provider)}`}
                </button>
              ))}
            </div>
            {desktop && (
              <label className="remember-row">
                <input
                  type="checkbox"
                  checked={remember}
                  onChange={(e) => setRemember(e.target.checked)}
                  disabled={busy}
                />
                <span>Remember this device</span>
              </label>
            )}
          </div>
        )}

        <div className={`login-api${showSso ? " login-api-divider" : ""}`}>
          <label className="login-field">
            <span>API key</span>
            <input
              type="password"
              autoComplete="off"
              placeholder="X-API-Key / DOCKING_PRO_API_KEY"
              value={apiKeyInput}
              onChange={(e) => setApiKeyInput(e.target.value)}
              disabled={busy}
            />
          </label>
          <label className="remember-row">
            <input
              type="checkbox"
              checked={remember}
              onChange={(e) => setRemember(e.target.checked)}
              disabled={busy}
            />
            <span>Remember this device</span>
          </label>
          <button type="button" disabled={busy} onClick={() => void onApiKeyLogin()}>
            Log in with API key
          </button>
        </div>

        {optional && (
          <button
            type="button"
            className="secondary"
            style={{ marginTop: "1rem", width: "100%" }}
            disabled={busy}
            onClick={() => cancelLogin(signedIn)}
          >
            {signedIn ? `Continue as ${identityEmail}` : "Continue without signing in"}
          </button>
        )}
      </div>
    </div>
  );
}
