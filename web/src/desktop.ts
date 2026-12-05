/** Thin helpers for Tauri desktop IPC (no-ops in a normal browser). */

type TauriCore = {
  invoke: <T = unknown>(cmd: string, args?: Record<string, unknown>) => Promise<T>;
};

function tauriCore(): TauriCore | null {
  const w = window as Window & { __TAURI__?: { core?: TauriCore } };
  return w.__TAURI__?.core ?? null;
}

export function isDesktopShell(): boolean {
  return tauriCore() != null;
}

export async function desktopSsoLogin(
  provider: string,
  rememberLogin = true,
): Promise<string> {
  const core = tauriCore();
  if (!core) {
    throw new Error("Desktop SSO requires the Arene Docking desktop app");
  }
  return core.invoke<string>("desktop_sso_login", {
    provider,
    rememberLogin,
  });
}

export async function clearDesktopSession(): Promise<void> {
  const core = tauriCore();
  if (!core) return;
  await core.invoke("clear_desktop_session");
}
