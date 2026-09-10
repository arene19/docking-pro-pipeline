import { clearDesktopSession, desktopSsoLogin, isDesktopShell } from "../desktop";
import { api, clearApiKey, setApiKey } from "../api";
import { useAppState } from "../state";
import { useState } from "react";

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
  } = useAppState();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [remember, setRemember] = useState(true);
  const [apiKeyInput, setApiKeyInput] = useState("");
  const desktop = isDesktopShell();
  // Providers alone are not enough — SSO only works on Enterprise + SSO enabled.
  const showSso = ssoEnabled && ssoProviders.length > 0;

  const finishLocalLogin = (key: string, emailHint?: string) => {
    setApiKey(key, remember);
    if (emailHint) {
      localStorage.setItem("arene_identity_email", emailHint);
    } else if (!localStorage.getItem("arene_identity_email")) {
      localStorage.setItem("arene_identity_email", "API key session");
    }
    cancelLogin(true);
  };

  const onSsoLogin = async (provider: string) => {
    setError(null);
    setBusy(true);
    try {
      if (desktop) {
        const code = await desktopSsoLogin(provider, remember);
        await exchangeDesktopAuthCode(code, "desktop");
        return;
      }
      // Browser SSO: FastAPI starts OIDC and returns to /app/?desktop_auth_code=…
      const q = new URLSearchParams({ provider });
      window.location.assign(`/oauth/login?${q.toString()}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setBusy(false);
    }
  };

  const onApiKeyLogin = async () => {
    setError(null);
    const key = apiKeyInput.trim();
    if (!key) {
      setError("Paste your API key (DOCKING_PRO_API_KEY or a per-user key).");
      return;
    }
    setBusy(true);
    try {
      setApiKey(key, remember);
      // Lightweight authenticated probe — reject bad keys before entering the app.
      await api.listStations();
      finishLocalLogin(key);
    } catch (err) {
      clearApiKey();
      const msg = err instanceof Error ? err.message : String(err);
      setError(
        /401|unauthorized|invalid|api.?key/i.test(msg)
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

  if (identityEmail && localStorage.getItem("arene_api_key") && !optional) {
    return (
      <div className="login-shell">
        <div className="login-card">
          <h1>Arene Docking</h1>
          <p className="muted">Signed in as {identityEmail}</p>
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
        {error && <p className="error-text">{error}</p>}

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
            onClick={() => cancelLogin(false)}
          >
            Continue without signing in
          </button>
        )}
      </div>
    </div>
  );
}
