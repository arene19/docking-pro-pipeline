pub mod errors;
mod oauth_callback;
mod server_config;
mod session_store;
mod wsl_runtime;

use std::env;
use std::fs;
use std::io::ErrorKind;
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc::{self, Sender};
use std::sync::{Mutex, OnceLock};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

#[cfg(windows)]
use std::os::windows::process::CommandExt;

use tauri::{AppHandle, Manager, RunEvent, Webview, WindowEvent};
use tauri::webview::PageLoadEvent;
use tauri_plugin_dialog::{DialogExt, MessageDialogButtons, MessageDialogKind};
use tauri_plugin_opener::OpenerExt;
use url::Url;

use oauth_callback::{DesktopAuthResult, OAuthError};
use server_config::{resolve_desktop_mode, DesktopMode, HttpProbe, UiReadiness};

const APP_URL: &str = "http://127.0.0.1:8000/app";
const HEALTH_URL: &str = "http://127.0.0.1:8501/_stcore/health";
const API_HEALTH_URL: &str = "http://127.0.0.1:8000/health";
const HEALTH_TIMEOUT_SECS: u64 = 90;
const HEALTH_TIMEOUT_DEV_SECS: u64 = 180;
const API_HEALTH_TIMEOUT_SECS: u64 = 90;
/// Per-request HTTP timeout for health probes. Without this, ureq can hang for
/// ~30s+ on an unreachable port — which felt like "launcher takes forever" then
/// a thin-client SSO error when `DOCKING_PRO_DESKTOP_SERVER_URL` pointed at localhost.
const HEALTH_PROBE_TIMEOUT: Duration = Duration::from_secs(2);
/// Per-request timeout for the desktop session calls (sign-in hand-off,
/// silent restore, revoke). ureq 2 has no default timeout, so without this a
/// hung server would stall the caller forever (12#1).
const SESSION_HTTP_TIMEOUT: Duration = Duration::from_secs(10);
const STREAMLIT_PORT: u16 = 8501;
const API_PORT: u16 = 8000;
/// Timeout for the desktop OAuth round-trip (browser open → IdP → loopback callback).
/// Users can also click **Cancel sign-in** on the waiting screen to abort immediately.
const DESKTOP_OAUTH_TIMEOUT_SECS: u64 = 120;

/// Injected on each Streamlit page load to fix WSLg cursor scaling and trim motion.
const STREAMLIT_UX_FIXES_JS: &str = r#"
(function () {
  if (window.__areneDesktopUxFixes) return;
  window.__areneDesktopUxFixes = true;
  const style = document.createElement('style');
  style.id = 'arene-desktop-ux-fixes';
  style.textContent = `
    html { scroll-behavior: auto !important; }
    *, *::before, *::after { cursor: default !important; }
    a, button, [role="button"], input[type="submit"], input[type="button"],
    select, summary, label[for], .stButton button {
      cursor: pointer !important;
    }
    input, textarea, [contenteditable="true"] { cursor: text !important; }
    *, *::before, *::after {
      scroll-behavior: auto !important;
      animation-duration: 0.01ms !important;
      transition-duration: 0.01ms !important;
    }
    /* Hide Streamlit running overlay / status widget (tab-switch white flash). */
    div[data-testid="stStatusWidget"],
    section[data-testid="stStatusWidget"],
    div[data-testid="stAppStatus"],
    .stApp [data-testid="stDecoration"] {
      opacity: 0 !important;
      pointer-events: none !important;
      max-height: 0 !important;
      overflow: hidden !important;
    }
    .stApp [data-testid="stAppViewContainer"] {
      opacity: 1 !important;
    }
  `;
  (document.head || document.documentElement).appendChild(style);
})();
"#;

/// Linux/WSLg env tweaks — must run before WebKitGTK initialises (start of `run()`).
fn apply_linux_desktop_env() {
    #[cfg(target_os = "linux")]
    {
        // WSLg: DMA-BUF renderer often causes scroll jank and low effective FPS.
        env::set_var("WEBKIT_DISABLE_DMABUF_RENDERER", "1");
        if env::var("WEBKIT_DISABLE_COMPOSITING_MODE").is_err() {
            env::set_var("WEBKIT_DISABLE_COMPOSITING_MODE", "1");
        }
        // WSLg + Ubuntu 24.04: cursor theme renders oversized / distorted.
        if env::var("XCURSOR_SIZE").is_err() {
            env::set_var("XCURSOR_SIZE", "24");
        }
    }
}

fn is_streamlit_app_url(url: &Url) -> bool {
    matches!(url.host_str(), Some("127.0.0.1") | Some("localhost"))
        && url.port().map(|port| port == STREAMLIT_PORT).unwrap_or(false)
}

fn is_react_app_url(url: &Url) -> bool {
    let host_ok = matches!(url.host_str(), Some("127.0.0.1") | Some("localhost"));
    if !host_ok {
        return false;
    }
    match url.port() {
        Some(port) if server_config::is_local_react_api_port(port) => url.path().starts_with("/app"),
        Some(5173) => true,
        _ => false,
    }
}

fn is_desktop_splash_url(url: &Url) -> bool {
    matches!(url.scheme(), "tauri" | "asset")
        || matches!(
            url.host_str(),
            Some("tauri.localhost") | Some("asset.localhost") | Some("ipc.localhost")
        )
}

/// JS: keep WebView history to a single entry so edge-swipe / back-arrow
/// cannot jump between tabs or back to the splash page.
const HISTORY_GUARD_JS: &str = r#"
(function () {
  if (window.__areneHistoryGuard) return;
  window.__areneHistoryGuard = true;
  function trap() {
    try { history.replaceState({ areneGuard: 1 }, '', location.href); } catch (e) {}
  }
  trap();
  window.addEventListener('popstate', function () {
    var path = String(location.pathname || '');
    var port = String(location.port || '');
    if (!path.startsWith('/app') && port !== '8501') {
      try { location.replace(location.origin + '/app/'); } catch (e) {}
      return;
    }
    try { history.pushState({ areneGuard: 1 }, '', location.href); } catch (e) {}
  });
})();
"#;

fn inject_streamlit_webview_ux_fixes(webview: &Webview<tauri::Wry>) {
    let _ = webview.eval(STREAMLIT_UX_FIXES_JS);
    let _ = webview.eval(HISTORY_GUARD_JS);
}

fn inject_react_webview_ux_fixes(webview: &Webview<tauri::Wry>) {
    let _ = webview.eval(HISTORY_GUARD_JS);
}

fn revoke_saved_desktop_session(server_url: &str) -> Result<(), String> {
    DESKTOP_SESSION_ACTIVE.store(false, Ordering::SeqCst);
    if let Some(token) = session_store::load_session_token() {
        let api_base = server_config::api_url_from_server_url(server_url);
        let endpoint = format!("{api_base}/desktop/session/revoke");
        let _ = ureq::post(&endpoint)
            .timeout(SESSION_HTTP_TIMEOUT)
            .set("Content-Type", "application/json")
            .set("X-Arene-Desktop", "1")
            .send_json(serde_json::json!({ "desktop_session_token": token }));
    }
    // 12#6: logout must not report success while the token is still stored.
    session_store::clear_session_token()
}

/// If a saved session exists, exchange it for a fresh auth code and navigate.
fn maybe_restore_desktop_session(webview: &Webview<tauri::Wry>, url: &Url) {
    if DESKTOP_SESSION_ACTIVE.load(Ordering::SeqCst) {
        return;
    }
    if url.query_pairs().any(|(k, _)| {
        matches!(
            k.as_ref(),
            "desktop_auth_code"
                | "arene_desktop_sso"
                | "arene_desktop_logout"
                | "desktop_session_expired"
        )
    }) {
        return;
    }
    let server_url = EFFECTIVE_SERVER_URL
        .get()
        .cloned()
        .unwrap_or_else(|| APP_URL.to_string());
    // 12#1: the silent restore retries the server for several seconds; never
    // do that on the page-load callback, which runs on the UI thread.
    let webview = webview.clone();
    thread::spawn(move || {
        let Some(code) = try_silent_desktop_login(&server_url).code() else {
            return;
        };
        let base = server_url.trim_end_matches('/');
        let redirect = format!("{base}/?desktop_auth_code={code}");
        if let Ok(parsed) = Url::parse(&redirect) {
            DESKTOP_SESSION_ACTIVE.store(true, Ordering::SeqCst);
            let _ = webview.navigate(parsed);
        }
    });
}

fn apply_window_icon<R, F>(app: &AppHandle<R>, apply: F)
where
    R: tauri::Runtime,
    F: FnOnce(tauri::image::Image<'_>),
{
    if let Some(icon) = app.default_window_icon() {
        apply(icon.clone());
    }
}

struct AppState {
    install_root: PathBuf,
    compose_file: String,
    desktop_mode: DesktopMode,
}

struct LifecycleState {
    shutdown: AtomicBool,
    stop_services_on_exit: AtomicBool,
    services_stopped: AtomicBool,
    startup_thread: Mutex<Option<JoinHandle<()>>>,
}

static INSTALL_STATE: Mutex<Option<AppState>> = Mutex::new(None);
/// Pending response channel for the custom quit dialog (avoids noisy OS MessageBox).
/// `Some(true)` = stop Docker, `Some(false)` = leave running, `None` = cancel quit.
static QUIT_CHOICE_TX: Mutex<Option<Sender<Option<bool>>>> = Mutex::new(None);
static LIFECYCLE: LifecycleState = LifecycleState {
    shutdown: AtomicBool::new(false),
    stop_services_on_exit: AtomicBool::new(false),
    services_stopped: AtomicBool::new(false),
    startup_thread: Mutex::new(None),
};

/// The effective server URL used by the running app (set once during startup).
/// Either `http://127.0.0.1:8000/app` (local Docker / React) or the remote server URL.
static EFFECTIVE_SERVER_URL: OnceLock<String> = OnceLock::new();
static DESKTOP_SESSION_ACTIVE: AtomicBool = AtomicBool::new(false);
/// LocalWsl only: there is a runtime this app started (or found already
/// started) and closing the window should offer to stop.
static WSL_SERVICE_UP: AtomicBool = AtomicBool::new(false);
/// LocalWsl only: why start-up failed. The splash page asks for it rather than
/// being told, because an early failure can beat the page's own scripts.
static STARTUP_ERROR: Mutex<Option<errors::AreneError>> = Mutex::new(None);
/// Set once the WebView has navigated to the app UI so swipe-back cannot return to splash.
static APP_UI_READY: AtomicBool = AtomicBool::new(false);

/// Prevent flashing cmd.exe when a GUI app spawns docker on Windows.
#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x0800_0000;

fn docker_command() -> Command {
    #[cfg(windows)]
    {
        let mut cmd = Command::new("docker");
        cmd.creation_flags(CREATE_NO_WINDOW);
        cmd
    }
    #[cfg(not(windows))]
    {
        Command::new("docker")
    }
}

#[cfg(windows)]
fn read_dev_root_linux_file() -> Option<String> {
    let base = env::var("LOCALAPPDATA").ok()?;
    let path = PathBuf::from(base)
        .join("DockingProBuild")
        .join("dev-root-linux.txt");
    let text = fs::read_to_string(path).ok()?;
    let root = text.trim().to_string();
    if root.is_empty() || !root.starts_with('/') {
        return None;
    }
    Some(root)
}

#[cfg(windows)]
fn read_dev_root_distro_file() -> Option<String> {
    let base = env::var("LOCALAPPDATA").ok()?;
    let path = PathBuf::from(base)
        .join("DockingProBuild")
        .join("dev-root-distro.txt");
    let text = fs::read_to_string(path).ok()?;
    let distro = text.trim().to_string();
    if distro.is_empty() {
        None
    } else {
        Some(distro)
    }
}

#[cfg(windows)]
fn wsl_distro_from_install_root(install_root: &Path) -> String {
    if let Some(distro) = read_dev_root_distro_file() {
        return distro;
    }
    let path = install_root.to_string_lossy();
    if let Some(rest) = path.strip_prefix(r"\\wsl.localhost\") {
        if let Some(distro) = rest.split('\\').next() {
            if !distro.is_empty() {
                return distro.to_string();
            }
        }
    }
    if let Some(rest) = path.strip_prefix(r"\\wsl$\") {
        if let Some(distro) = rest.split('\\').next() {
            if !distro.is_empty() {
                return distro.to_string();
            }
        }
    }
    "Ubuntu".to_string()
}

#[cfg(windows)]
fn is_wsl_unc_install_root(install_root: &Path) -> bool {
    let path = install_root.to_string_lossy();
    path.starts_with(r"\\wsl.localhost\") || path.starts_with(r"\\wsl$\")
}

#[cfg(windows)]
fn docker_command_for(install_root: &Path) -> Command {
    // Prefer the Windows Docker Desktop CLI even when install_root is a
    // \\wsl.localhost\... UNC path. Bridging via `wsl.exe -e docker` +
    // CREATE_NO_WINDOW often returns exit code -1 with truncated/garbled
    // stderr (e.g. a single "A") and breaks customer/dev desktop startups.
    //
    // Optional escape hatch for odd bind-mount setups:
    //   DOCKING_PRO_DESKTOP_WSL_DOCKER=1
    let force_wsl = env::var("DOCKING_PRO_DESKTOP_WSL_DOCKER").ok().as_deref() == Some("1");
    if force_wsl && is_wsl_unc_install_root(install_root) {
        if let Some(linux_root) = read_dev_root_linux_file() {
            let distro = wsl_distro_from_install_root(install_root);
            let mut cmd = Command::new("wsl.exe");
            // Never CREATE_NO_WINDOW on wsl.exe — breaks stdout/stderr capture.
            cmd.arg("-d").arg(distro);
            cmd.arg("--cd").arg(linux_root);
            cmd.arg("-e").arg("docker");
            return cmd;
        }
    }
    let _ = install_root;
    docker_command()
}

#[cfg(not(windows))]
fn docker_command_for(_install_root: &Path) -> Command {
    docker_command()
}

fn apply_docker_workdir<'a>(cmd: &'a mut Command, install_root: &Path) -> &'a mut Command {
    #[cfg(windows)]
    {
        let force_wsl = env::var("DOCKING_PRO_DESKTOP_WSL_DOCKER").ok().as_deref() == Some("1");
        if force_wsl && is_wsl_unc_install_root(install_root) && read_dev_root_linux_file().is_some()
        {
            // wsl --cd already set the linux cwd; do not also set a Windows UNC cwd.
            return cmd;
        }
    }
    cmd.current_dir(install_root)
}

/// Run the full desktop OAuth round-trip (PKCE → system browser → loopback →
/// id_token → POST /desktop/auth → desktop_auth_code) and return the one-use
/// auth code on success.
///
/// Shared by the `desktop_sso_login` IPC command (JS-callable) and the
/// `on_navigation` interceptor (ADR-001 Model C step 2) so that both entry
/// points use exactly the same logic.
fn run_native_desktop_sso(app: &AppHandle, provider: &str, remember_login: bool) -> Result<String, String> {
    let install_root = {
        let state = INSTALL_STATE.lock().expect("install state lock");
        state.as_ref().map(|s| s.install_root.clone())
    };
    let Some(install_root) = install_root else {
        return Err("Install root not initialised".to_string());
    };

    let (client_id, client_secret, server_metadata_url) =
        server_config::read_sso_provider_config(&install_root, provider)
            .ok_or_else(|| format!("No SSO credentials configured for provider '{provider}'"))?;

    let server_url = EFFECTIVE_SERVER_URL
        .get()
        .cloned()
        .unwrap_or_else(|| APP_URL.to_string());

    let (tx, rx) = std::sync::mpsc::channel::<Result<DesktopAuthResult, OAuthError>>();
    let app_clone = app.clone();
    let provider_owned = provider.to_string();
    thread::spawn(move || {
        oauth_callback::run_desktop_oauth(
            &server_metadata_url,
            &client_id,
            &client_secret,
            &provider_owned,
            move |url| {
                app_clone
                    .opener()
                    .open_url(url, None::<&str>)
                    .map_err(|e| e.to_string())
            },
            Duration::from_secs(DESKTOP_OAUTH_TIMEOUT_SECS),
            tx,
        );
    });

    let result = rx.recv().map_err(|e| e.to_string())?;
    let auth = result.map_err(|e| e.to_string())?;

    // Errors already carry the server's own sentence (see handoff_status_message).
    post_id_token_to_server(&server_url, &auth, remember_login)
}

/// Tauri IPC command: trigger a desktop OAuth login for the named provider.
///
/// Called from JavaScript inside the WebView when the user clicks a "Log in
/// with <Provider>" button. Returns `Ok(desktop_auth_code)` which the caller
/// should append to the server URL as `?desktop_auth_code=<value>` to complete
/// the Streamlit session establishment.
///
/// In practice this entry point is a fallback; the primary path is the
/// `on_navigation` interceptor registered in `setup` (ADR-001 Model C step 2)
/// which catches the navigation that `st.login()` triggers automatically.
///
/// 12#1: `async` so Tauri runs it off the main thread; the blocking OAuth wait
/// (up to `DESKTOP_OAUTH_TIMEOUT_SECS`) runs on a blocking worker, so the window
/// keeps repainting and "Cancel sign-in" stays clickable.
/// 12#2: only the page of the chosen app server may call it.
#[tauri::command]
async fn desktop_sso_login(
    app: AppHandle,
    webview: tauri::Webview,
    provider: String,
    remember_login: Option<bool>,
) -> Result<String, String> {
    require_app_server_origin(&webview)?;
    tauri::async_runtime::spawn_blocking(move || {
        run_native_desktop_sso(&app, &provider, remember_login.unwrap_or(false))
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn clear_desktop_session(webview: tauri::Webview) -> Result<(), String> {
    require_app_server_origin(&webview)?;
    let server_url = current_server_url();
    tauri::async_runtime::spawn_blocking(move || revoke_saved_desktop_session(&server_url))
        .await
        .map_err(|e| e.to_string())?
}

/// The app server the main window was pointed at (or the default).
fn current_server_url() -> String {
    EFFECTIVE_SERVER_URL
        .get()
        .cloned()
        .unwrap_or_else(|| APP_URL.to_string())
}

/// 12#2: the session commands hand out login codes and saved-login control,
/// and `remote.urls` grants IPC to every loopback page. Refuse a caller whose
/// page is not on the origin of the server this app chose.
fn require_app_server_origin(webview: &tauri::Webview) -> Result<(), String> {
    let caller = webview.url().map_err(|e| e.to_string())?;
    if server_config::same_origin(caller.as_str(), &current_server_url()) {
        Ok(())
    } else {
        Err("This page is not the Arene Docking server this app connected to.".to_string())
    }
}

fn current_install_root() -> Option<PathBuf> {
    let state = INSTALL_STATE.lock().expect("install state lock");
    state.as_ref().map(|s| s.install_root.clone())
}

/// Tauri IPC command: read the currently configured thin-client server URL
/// (if any) so the Settings window can pre-fill its form. Returns `None`
/// when unset, i.e. the app is running in local-Docker mode.
#[tauri::command]
fn get_desktop_server_url() -> Option<String> {
    let install_root = current_install_root()?;
    server_config::read_env_file_value(&install_root, server_config::DESKTOP_SERVER_URL_ENV)
        .filter(|v| !v.is_empty())
}

/// Tauri IPC command: validate and persist a new thin-client server URL to
/// the install's `.env` file. An empty string clears the setting, reverting
/// to local-Docker mode. Takes effect on the next launch (`EFFECTIVE_SERVER_URL`
/// is resolved once at startup), so the Settings window must prompt the user
/// to restart the app after a successful save.
#[tauri::command]
fn set_desktop_server_url(url: String) -> Result<(), String> {
    // Empty when arene-wsl.json is damaged: there is no folder to save into.
    let install_root = current_install_root()
        .filter(|root| !root.as_os_str().is_empty())
        .ok_or_else(|| "Install root not initialised".to_string())?;
    let normalized = server_config::validate_desktop_server_url(&url)?;
    server_config::write_env_file_value(&install_root, server_config::DESKTOP_SERVER_URL_ENV, &normalized)
        .map_err(|e| format!("Could not write .env file: {e}"))
}

/// Tauri IPC command: list configured SSO provider names for the read-only
/// "Configured SSO providers" hint in the Settings window. The actual
/// provider-picker UI lives in the React login page; this is informational only.
#[tauri::command]
fn get_configured_sso_providers() -> Vec<String> {
    match current_install_root() {
        Some(root) => server_config::read_sso_providers(&root),
        None => Vec::new(),
    }
}

/// Tauri IPC command: quit the app. Used by the Settings window's "Quit now"
/// button after saving a new server URL, since the new value only takes
/// effect on the next launch.
#[tauri::command]
fn exit_app(app: AppHandle) {
    app.exit(0);
}

/// Tauri IPC command: the coded start-up failure, if there is one. Polled by
/// the splash page (`ui/index.html`).
#[tauri::command]
fn get_startup_error() -> Option<errors::AreneError> {
    STARTUP_ERROR.lock().expect("startup error lock").clone()
}

/// Tauri IPC command: **Try again** on the start-up error card.
#[tauri::command]
fn retry_startup(app: AppHandle) {
    // Taking the error is what makes a second click do nothing.
    if STARTUP_ERROR.lock().expect("startup error lock").take().is_some() {
        // The advice may have been to run the installer again, which rewrites
        // the install file this was read from.
        if let Some(install) = wsl_install() {
            if let Some(state) = INSTALL_STATE.lock().expect("install state lock").as_mut() {
                if let Ok(install) = &install {
                    state.install_root = install.data_dir.clone();
                }
                state.desktop_mode = server_config::resolve_wsl_desktop_mode(install);
            }
        }
        spawn_startup(app);
    }
}

/// Tauri IPC command: **Show log files** on the start-up error card.
#[tauri::command]
fn show_startup_logs(app: AppHandle) -> Result<(), String> {
    let root = current_install_root().unwrap_or_default();
    let logs = wsl_runtime::WindowsHost::new(&root).logs().to_string_lossy().into_owned();
    app.opener().open_path(logs, None::<&str>).map_err(|e| e.to_string())
}

/// Tauri IPC command: user choice from the custom quit dialog.
/// Pass `null` / omit to cancel (close dialog only — do not quit the app).
#[tauri::command]
fn quit_dialog_choice(app: AppHandle, stop_services: Option<bool>) {
    resolve_quit_choice(stop_services);
    if let Some(window) = app.get_webview_window("quit") {
        let _ = window.close();
    }
}

fn resolve_quit_choice(choice: Option<bool>) {
    if let Ok(mut slot) = QUIT_CHOICE_TX.lock() {
        if let Some(tx) = slot.take() {
            let _ = tx.send(choice);
        }
    }
}

/// Tell a shell page whether this install has Docker, so it does not offer a
/// Docker-free install "local Docker".
fn runtime_label_script() -> &'static str {
    if wsl_install().is_some() {
        "window.__areneRuntime = 'wsl';"
    } else {
        "window.__areneRuntime = 'docker';"
    }
}

fn open_quit_dialog(app: &AppHandle) {
    if let Some(existing) = app.get_webview_window("quit") {
        let _ = existing.close();
    }

    let result = tauri::WebviewWindowBuilder::new(
        app,
        "quit",
        tauri::WebviewUrl::App("quit.html".into()),
    )
    .initialization_script(runtime_label_script())
    .title("Quit Arene Docking")
    .inner_size(420.0, 280.0)
    .min_inner_size(380.0, 250.0)
    .resizable(false)
    .maximizable(false)
    .minimizable(false)
    .center()
    .always_on_top(true)
    .focused(true)
    .skip_taskbar(true)
    .build();

    match result {
        Ok(window) => {
            let _ = window.remove_menu();
            let _ = window.hide_menu();
            window.on_window_event(move |event| {
                if let WindowEvent::Destroyed = event {
                    // Title-bar X / Escape closed the dialog without a quit choice.
                    resolve_quit_choice(None);
                }
            });
        }
        Err(_) => resolve_quit_choice(None),
    }
}

/// Open the Settings window, or focus it if it's already open.
fn open_or_focus_settings_window(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("settings") {
        let _ = window.show();
        let _ = window.set_focus();
        return;
    }

    let result = tauri::WebviewWindowBuilder::new(
        app,
        "settings",
        tauri::WebviewUrl::App("settings.html".into()),
    )
    .initialization_script(runtime_label_script())
    .title("Arene Docking — Server Settings")
    .inner_size(480.0, 460.0)
    .min_inner_size(420.0, 380.0)
    .resizable(true)
    .center()
    .build();

    if let Err(err) = result {
        show_error(app, &format!("Could not open Settings window:\n{err}"));
    }
}

fn start_desktop_sso_flow(webview: &Webview, provider: &str, remember_login: bool) -> bool {
    oauth_callback::reset_oauth_cancel();
    let server_url = EFFECTIVE_SERVER_URL
        .get()
        .cloned()
        .unwrap_or_else(|| APP_URL.to_string());
    let cancel_url = format!("{server_url}/?arene_desktop_sso_cancel=1");
    let _ = webview.eval(&format!(
        "document.body.innerHTML = '<div style=\"\
         display:flex;align-items:center;justify-content:center;\
         height:100vh;font-family:sans-serif;color:#555\">\
         <div style=\"text-align:center;max-width:520px;padding:1rem\">\
         <p style=\"font-size:1.1rem\">Opening your browser for sign-in\u{2026}</p>\
         <p style=\"font-size:0.85rem;margin-bottom:1.25rem\">Complete sign-in in the browser window \
         that opened, then this window updates automatically.</p>\
         <a href=\"{cancel_url}\" style=\"color:#0066cc;font-size:0.95rem\">\
         Cancel sign-in</a></div></div>';",
    ));

    let app = webview.app_handle().clone();
    let webview_for_thread = webview.clone();
    let provider = provider.to_string();
    thread::spawn(move || {
        match run_native_desktop_sso(&app, &provider, remember_login) {
            Ok(code) => {
                let server_url = EFFECTIVE_SERVER_URL
                    .get()
                    .cloned()
                    .unwrap_or_else(|| APP_URL.to_string());
                let redirect = format!("{server_url}/?desktop_auth_code={code}");
                if let Ok(parsed) = Url::parse(&redirect) {
                    DESKTOP_SESSION_ACTIVE.store(true, Ordering::SeqCst);
                    let _ = webview_for_thread.navigate(parsed);
                }
            }
            Err(e) => {
                if e.contains("Sign-in was cancelled") {
                    return;
                }
                let server_url = EFFECTIVE_SERVER_URL
                    .get()
                    .cloned()
                    .unwrap_or_else(|| APP_URL.to_string());
                let safe_msg = e
                    .replace('&', "&amp;")
                    .replace('<', "&lt;")
                    .replace('>', "&gt;")
                    .replace('"', "&quot;")
                    .replace('\'', "&#39;");
                let _ = webview_for_thread.eval(&format!(
                    "document.body.innerHTML = '<div style=\"\
                     display:flex;align-items:center;justify-content:center;\
                     height:100vh;font-family:sans-serif\">\
                     <div style=\"text-align:center\">\
                     <h3 style=\"color:#c00\">Sign-in failed</h3>\
                     <p style=\"color:#555;max-width:480px\">{safe_msg}</p>\
                     <a href=\"{server_url}\" style=\"color:#0066cc\">\
                     Return to login</a></div></div>';",
                ));
            }
        }
    });

    false
}

/// Intercept desktop SSO trigger navigations and run system-browser PKCE
/// instead of embedded WebView OAuth (ADR-001 Model C step 2).
fn intercept_sso_auth_login(webview: &Webview, url: &Url) -> bool {
    if url.query_pairs().any(|(k, _)| k == "arene_desktop_sso_cancel") {
        oauth_callback::request_oauth_cancel();
        let server_url = EFFECTIVE_SERVER_URL
            .get()
            .cloned()
            .unwrap_or_else(|| APP_URL.to_string());
        if let Ok(parsed) = Url::parse(&server_url) {
            let _ = webview.navigate(parsed);
        }
        return false;
    }

    if url.query_pairs().any(|(k, _)| k == "arene_desktop_logout") {
        let server_url = EFFECTIVE_SERVER_URL
            .get()
            .cloned()
            .unwrap_or_else(|| APP_URL.to_string());
        // 12#1: the revoke POST must not run on the navigation (UI) thread.
        thread::spawn(move || {
            if let Err(err) = revoke_saved_desktop_session(&server_url) {
                eprintln!("[Arene Docking] Sign-out: {err}");
            }
        });
        return true;
    }

    if let Some(provider) = url
        .query_pairs()
        .find(|(k, _)| k == "arene_desktop_sso")
        .map(|(_, v)| v.into_owned())
    {
        let remember_login = url.query_pairs().any(|(k, v)| {
            k == "remember_login" && matches!(v.as_ref(), "1" | "true" | "yes" | "on")
        });
        return start_desktop_sso_flow(webview, &provider, remember_login);
    }

    if !url.path().ends_with("/auth/login") {
        return true;
    }
    let Some(provider_token) = url
        .query_pairs()
        .find(|(k, _)| k == "provider")
        .map(|(_, v)| v.into_owned())
    else {
        return true;
    };

    // Prefer Streamlit's signed provider query param when present. Fallback for
    // older auth/login links: decode the JWT *payload only* (no signature check)
    // to extract the provider *name* for env credential lookup — this is NOT
    // authentication; IdP verification still happens via POST /desktop/auth.
    if let Some(provider) = provider_name_from_streamlit_token(&provider_token) {
        return start_desktop_sso_flow(webview, &provider, false);
    }

    true
}

fn provider_name_from_streamlit_token(token: &str) -> Option<String> {
    let payload_b64 = token.split('.').nth(1)?;
    use base64::Engine;
    let bytes = base64::engine::general_purpose::URL_SAFE_NO_PAD
        .decode(payload_b64)
        .or_else(|_| base64::engine::general_purpose::URL_SAFE.decode(payload_b64))
        .ok()?;
    let payload: serde_json::Value = serde_json::from_slice(&bytes).ok()?;
    payload
        .get("provider")
        .and_then(|v| v.as_str())
        .map(|s| s.to_string())
}

fn sso_navigation_plugin() -> tauri::plugin::TauriPlugin<tauri::Wry> {
    tauri::plugin::Builder::new("docking-pro-sso")
        .on_navigation(|webview, url| {
            // Block swipe-back to the splash *only on the main window*.
            // Settings / quit dialogs also load from tauri.localhost — do not
            // treat those as splash navigations or they render blank.
            if webview.label() == "main"
                && APP_UI_READY.load(Ordering::SeqCst)
                && is_desktop_splash_url(url)
            {
                return false;
            }
            intercept_sso_auth_login(webview, url)
        })
        .on_page_load(|webview, payload| {
            if payload.event() != PageLoadEvent::Finished {
                return;
            }
            // Skip UX/history injection on utility windows (quit / settings).
            if webview.label() != "main" {
                return;
            }
            let url = payload.url();
            if is_streamlit_app_url(url) {
                APP_UI_READY.store(true, Ordering::SeqCst);
                inject_streamlit_webview_ux_fixes(webview);
                maybe_restore_desktop_session(webview, url);
            } else if is_react_app_url(url) {
                APP_UI_READY.store(true, Ordering::SeqCst);
                inject_react_webview_ux_fixes(webview);
            }
        })
        .on_window_ready(|window| {
            apply_window_icon(window.app_handle(), |icon| {
                let _ = window.set_icon(icon);
            });
            // Quit dialog must not show the app menu ("Arene Docking" / "Edit").
            if window.label() == "quit" {
                let _ = window.remove_menu();
            }
        })
        .build()
}

fn post_id_token_to_server(
    server_url: &str,
    auth: &DesktopAuthResult,
    remember_login: bool,
) -> Result<String, String> {
    let api_base = server_config::api_url_from_server_url(server_url);
    let endpoint = format!("{api_base}/desktop/auth");
    let body = serde_json::json!({
        "provider": auth.provider,
        "id_token": auth.id_token,
        "nonce": auth.nonce,
        "remember_me": if remember_login { "1" } else { "0" },
    });
    // ureq 2 reports every 4xx/5xx as Error::Status, with the body still readable.
    let response = match ureq::post(&endpoint)
        .timeout(SESSION_HTTP_TIMEOUT)
        .set("Content-Type", "application/json")
        .set("X-Arene-Desktop", "1")
        .send_json(body)
    {
        Ok(resp) => resp,
        Err(ureq::Error::Status(code, resp)) => {
            let text = resp.into_string().unwrap_or_default();
            return Err(handoff_status_message(code, &text));
        }
        Err(err) => return Err(format!("Could not reach the server at {endpoint}: {err}")),
    };

    let json: serde_json::Value = response.into_json().map_err(|e| e.to_string())?;
    if remember_login {
        if let Some(token) = json.get("desktop_session_token").and_then(|v| v.as_str()) {
            if let Err(err) = session_store::save_session_token(token) {
                eprintln!("[Arene Docking] Could not save login for next time: {err}");
            } else {
                eprintln!("[Arene Docking] Saved login for next time on this device.");
            }
        } else {
            eprintln!(
                "[Arene Docking] Save login requested but server did not return a session token."
            );
        }
    } else {
        let _ = session_store::clear_session_token();
    }
    json.get("desktop_auth_code")
        .and_then(|v| v.as_str())
        .map(|s| s.to_string())
        .ok_or_else(|| "No desktop_auth_code in server response".to_string())
}

/// Sentence for a non-2xx desktop sign-in answer: the FastAPI `detail` when
/// there is one, otherwise the HTTP status (plus a short plain-text body).
fn handoff_status_message(status: u16, body: &str) -> String {
    let detail = serde_json::from_str::<serde_json::Value>(body)
        .ok()
        .and_then(|v| match v.get("detail") {
            Some(serde_json::Value::String(s)) => Some(s.trim().to_string()),
            Some(serde_json::Value::Null) | None => None,
            Some(other) => Some(other.to_string()),
        })
        .filter(|s| !s.is_empty());
    if let Some(detail) = detail {
        return detail;
    }
    let text = body.trim();
    if !text.is_empty() && text.len() <= 300 && !text.starts_with('<') && !text.starts_with('{') {
        return format!("Server sign-in failed (HTTP {status}): {text}");
    }
    format!("Server sign-in failed (HTTP {status}).")
}

/// Result of trying the sign-in remembered on this device.
#[derive(Debug, PartialEq)]
enum SilentLogin {
    /// Fresh one-use code for `/app/?desktop_auth_code=…`.
    Code(String),
    /// A token was saved but the server refused it (revoked, expired, role
    /// changed). The token has been deleted; the UI must offer sign-in again.
    Rejected,
    /// No saved token, or the server could not be reached.
    Unavailable,
}

impl SilentLogin {
    fn code(self) -> Option<String> {
        match self {
            SilentLogin::Code(code) => Some(code),
            _ => None,
        }
    }
}

/// Launch URL after a silent login attempt. A rejected token tells the SPA to
/// drop any stale pending-approval state and show the sign-in card.
fn launch_url_after_silent_login(app_url: &str, outcome: &SilentLogin) -> String {
    let base = app_url.trim_end_matches('/');
    match outcome {
        SilentLogin::Code(code) => format!("{base}/?desktop_auth_code={code}"),
        SilentLogin::Rejected => format!("{base}/?desktop_session_expired=1"),
        SilentLogin::Unavailable => app_url.to_string(),
    }
}

fn try_silent_desktop_login(server_url: &str) -> SilentLogin {
    let Some(token) = session_store::load_session_token() else {
        return SilentLogin::Unavailable;
    };
    let api_base = server_config::api_url_from_server_url(server_url);
    let endpoint = format!("{api_base}/desktop/session");

    for attempt in 0..8 {
        if attempt > 0 {
            thread::sleep(Duration::from_millis(750));
        }
        let response = match ureq::post(&endpoint)
            .timeout(SESSION_HTTP_TIMEOUT)
            .set("Content-Type", "application/json")
            .set("X-Arene-Desktop", "1")
            .send_json(serde_json::json!({ "desktop_session_token": token }))
        {
            Ok(resp) => resp,
            Err(ureq::Error::Status(code, resp)) if code == 401 || code == 403 => {
                let text = resp.into_string().unwrap_or_default();
                eprintln!(
                    "[Arene Docking] Saved login was refused: {}",
                    handoff_status_message(code, &text)
                );
                let _ = session_store::clear_session_token();
                return SilentLogin::Rejected;
            }
            Err(_) => continue,
        };
        let Ok(json) = response.into_json::<serde_json::Value>() else {
            continue;
        };
        return match json.get("desktop_auth_code").and_then(|v| v.as_str()) {
            Some(code) => SilentLogin::Code(code.to_string()),
            None => SilentLogin::Unavailable,
        };
    }
    SilentLogin::Unavailable
}

/// 12#1: `async` + blocking worker: the restore retries the server for
/// several seconds. 12#2: only the chosen app server's page may call it.
#[tauri::command]
async fn restore_desktop_session(webview: tauri::Webview) -> Option<String> {
    require_app_server_origin(&webview).ok()?;
    let server_url = current_server_url();
    tauri::async_runtime::spawn_blocking(move || try_silent_desktop_login(&server_url).code())
        .await
        .ok()
        .flatten()
}

pub fn run() {
    apply_linux_desktop_env();

    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_opener::init())
        .plugin(tauri_plugin_single_instance::init(|app, _argv, _cwd| {
            focus_main_window(app);
        }))
        .plugin(sso_navigation_plugin())
        .invoke_handler(tauri::generate_handler![
            desktop_sso_login,
            clear_desktop_session,
            restore_desktop_session,
            get_desktop_server_url,
            set_desktop_server_url,
            get_configured_sso_providers,
            exit_app,
            quit_dialog_choice,
            get_startup_error,
            retry_startup,
            show_startup_logs
        ])
        .setup(|app| {
            LIFECYCLE.shutdown.store(false, Ordering::SeqCst);
            LIFECYCLE.stop_services_on_exit.store(false, Ordering::SeqCst);
            LIFECYCLE.services_stopped.store(false, Ordering::SeqCst);

            WSL_SERVICE_UP.store(false, Ordering::SeqCst);

            // The WSL install names its own data folder and has no compose file.
            let (install_root, desktop_mode, compose_file) = match wsl_install() {
                Some(install) => {
                    let root = install.as_ref().map(|i| i.data_dir.clone()).unwrap_or_default();
                    (root, server_config::resolve_wsl_desktop_mode(install), String::new())
                }
                None => {
                    let root = find_install_root();
                    let mode = resolve_desktop_mode(&root);
                    let compose_file = resolve_compose_file(&root);
                    (root, mode, compose_file)
                }
            };
            {
                let mut state = INSTALL_STATE.lock().expect("install state lock");
                *state = Some(AppState {
                    install_root: install_root.clone(),
                    compose_file: compose_file.clone(),
                    desktop_mode: desktop_mode.clone(),
                });
            }

            // Persistent "Server Settings…" entry point (Task 1): a small
            // native menu, always available, regardless of desktop mode or
            // tier — deliberately not an intrusive first-run modal. Opens a
            // dedicated Settings window (see open_or_focus_settings_window);
            // no changes to Streamlit or the local-Docker startup path.
            {
                use tauri::menu::{MenuBuilder, MenuItemBuilder, SubmenuBuilder};

                let settings_item = MenuItemBuilder::with_id("open-settings", "Server Settings…")
                    .accelerator("CmdOrCtrl+,")
                    .build(app)?;
                let settings_item_id = settings_item.id().clone();

                let app_submenu = SubmenuBuilder::new(app, "Arene Docking")
                    .item(&settings_item)
                    .separator()
                    .quit()
                    .build()?;
                let edit_submenu = SubmenuBuilder::new(app, "Edit")
                    .undo()
                    .redo()
                    .separator()
                    .cut()
                    .copy()
                    .paste()
                    .select_all()
                    .build()?;
                let menu = MenuBuilder::new(app)
                    .items(&[&app_submenu, &edit_submenu])
                    .build()?;
                app.set_menu(menu)?;

                app.on_menu_event(move |app_handle, event| {
                    if event.id() == &settings_item_id {
                        open_or_focus_settings_window(app_handle);
                    }
                });
            }

            let handle = app.handle().clone();
            if let Some(window) = app.get_webview_window("main") {
                apply_window_icon(app.handle(), |icon| {
                    let _ = window.set_icon(icon);
                });
                // The tier in the title comes from the server's resolved tier
                // (same /ui/client-config value the sidebar pill uses), set once
                // the API answers — .env alone can disagree (license/production).
                let _ = window.set_title("Arene Docking");

                let app_for_close = handle.clone();
                let offers_docker_stop =
                    offers_docker_stop(&desktop_mode, &install_root, &compose_file);
                window.on_window_event(move |event| {
                    if let WindowEvent::CloseRequested { api, .. } = event {
                        api.prevent_close();
                        let app = app_for_close.clone();
                        // WSL: decided now, not at launch — there is nothing to
                        // stop when start-up failed, or has not got that far.
                        let offers_stop =
                            offers_docker_stop || WSL_SERVICE_UP.load(Ordering::SeqCst);
                        thread::spawn(move || {
                            // Local Docker / local attach: ask whether to stop services (or cancel).
                            // Thin-client / remote: quit immediately without the Docker prompt.
                            let app_for_prompt = app.clone();
                            let app_for_show = app.clone();
                            let app_for_stop = app.clone();
                            run_close_sequence(
                                &LIFECYCLE,
                                offers_stop,
                                || prompt_stop_services(&app_for_prompt),
                                join_startup_thread,
                                || {
                                    if let Some(main) = app_for_show.get_webview_window("main") {
                                        let _ = main.show();
                                        let _ = main.set_focus();
                                    }
                                },
                                |stop| {
                                    if stop {
                                        if let Err(err) = stop_local_services() {
                                            show_error(&app_for_stop, &err);
                                            return false;
                                        }
                                    }
                                    true
                                },
                            );
                            if LIFECYCLE.shutdown.load(Ordering::SeqCst) {
                                app.exit(0);
                            }
                        });
                    }
                });

            }

            spawn_startup(handle);
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("error while building tauri application")
        .run(|_app_handle, event| {
            if matches!(event, RunEvent::Exit) {
                exit_cleanup();
            }
        });
}

/// The WSL install beside this exe, if there is one (`wsl_runtime::INSTALL_FILE`).
fn wsl_install() -> Option<Result<wsl_runtime::WslInstall, String>> {
    let exe = env::current_exe().ok()?;
    wsl_runtime::read_install(exe.parent()?)
}

/// Run start-up on its own thread; also what **Try again** does.
fn spawn_startup(handle: AppHandle) {
    let startup = thread::spawn(move || {
        if LIFECYCLE.shutdown.load(Ordering::SeqCst) {
            return;
        }
        let Some((install_root, compose_file, desktop_mode)) = ({
            let state = INSTALL_STATE.lock().expect("install state lock");
            state
                .as_ref()
                .map(|s| (s.install_root.clone(), s.compose_file.clone(), s.desktop_mode.clone()))
        }) else {
            return;
        };
        if matches!(desktop_mode, DesktopMode::LocalWsl { .. } | DesktopMode::BrokenWslInstall { .. }) {
            wsl_startup(&handle, &install_root, &desktop_mode);
            return;
        }
        if let Err(err) =
            startup_sequence(&handle, &install_root, &compose_file, &desktop_mode, &LIFECYCLE.shutdown)
        {
            if !LIFECYCLE.shutdown.load(Ordering::SeqCst) {
                show_fatal_error(
                    &handle,
                    &format!("Failed to start Arene Docking:\n{err}"),
                );
            }
        }
    });
    let mut slot = LIFECYCLE.startup_thread.lock().expect("startup thread lock");
    *slot = Some(startup);
}

/// Start-up without Docker. Every failure ends as a coded card in the window
/// and a line in `launch.log` under the same reference.
fn wsl_startup(app: &AppHandle, data_dir: &Path, mode: &DesktopMode) {
    let host = wsl_runtime::WindowsHost::new(data_dir).cancelled_by(&LIFECYCLE.shutdown);
    let failure = match wsl_start_and_open(app, &host, data_dir, mode) {
        Ok(()) => None,
        Err(wsl_runtime::StartFailure::Cancelled) => return,
        Err(wsl_runtime::StartFailure::Coded(err)) => Some(err),
    };
    if let Some(mut err) = failure {
        if LIFECYCLE.shutdown.load(Ordering::SeqCst) {
            return;
        }
        wsl_runtime::Host::log(&host, &err.log_message());
        // The detail is for the log: it can name a path or another program.
        err.detail = None;
        *STARTUP_ERROR.lock().expect("startup error lock") = Some(err);
    }
    // Last, and off this thread: on a PC whose WSL is broken this is slow, and
    // closing the window waits for the start-up thread.
    thread::spawn(move || host.write_wsl_status());
}

fn wsl_start_and_open(
    app: &AppHandle,
    host: &wsl_runtime::WindowsHost,
    data_dir: &Path,
    mode: &DesktopMode,
) -> Result<(), wsl_runtime::StartFailure> {
    let coded = |code: &str, detail: String| errors::AreneError::new(code, Some(detail));
    let (distro, url) = match mode {
        DesktopMode::LocalWsl { distro, url } => (distro, url),
        DesktopMode::BrokenWslInstall { error } => return Err(coded("E1022", error.clone()).into()),
        other => return Err(coded(errors::UNEXPECTED_CODE, format!("{other:?}")).into()),
    };
    if !data_dir.is_dir() {
        let detail = format!("{} does not exist", data_dir.display());
        return Err(coded("E1024", detail).into());
    }
    match wsl_runtime::ensure_api_key(data_dir) {
        Ok(true) => wsl_runtime::Host::log(host, "first launch: wrote a new API key to .env"),
        Ok(false) => {}
        Err(e) => return Err(coded("E1024", e).into()),
    }
    let install =
        wsl_runtime::WslInstall { distro: distro.clone(), data_dir: data_dir.to_path_buf() };
    wsl_runtime::start(
        host,
        &install,
        &|text| update_splash_status(app, text),
        &WSL_SERVICE_UP,
        &LIFECYCLE.shutdown,
    )?;
    ensure_react_ui_served(url).map_err(|e| coded("E1023", e))?;
    let _ = EFFECTIVE_SERVER_URL.set(url.clone());
    startup_sequence(app, data_dir, "", mode, &LIFECYCLE.shutdown).map_err(|e| {
        if LIFECYCLE.shutdown.load(Ordering::SeqCst) {
            wsl_runtime::StartFailure::Cancelled
        } else {
            coded(errors::UNEXPECTED_CODE, e).into()
        }
    })
}

/// **Stop services & quit**, for whichever way this install runs them.
fn stop_local_services() -> Result<(), String> {
    let wsl = {
        let state = INSTALL_STATE.lock().expect("install state lock");
        state.as_ref().and_then(|s| match &s.desktop_mode {
            DesktopMode::LocalWsl { distro, .. } => Some((distro.clone(), s.install_root.clone())),
            _ => None,
        })
    };
    match wsl {
        Some((distro, data_dir)) => {
            let host = wsl_runtime::WindowsHost::new(&data_dir);
            wsl_runtime::stop(&host, &distro)
                .map_err(|e| format!("Could not stop Arene Docking's services:\n{e}"))?;
            WSL_SERVICE_UP.store(false, Ordering::SeqCst);
            Ok(())
        }
        None => docker_compose_down().map_err(|e| format!("Could not stop Docker services:\n{e}")),
    }
}

/// Decide and carry out what closing the window means (12#3).
///
/// The order is the whole point. This used to set `shutdown` and join the
/// startup thread **before** asking the user anything. Clicking X while startup
/// was still waiting for Docker or the health checks therefore cancelled
/// startup; choosing Cancel in the quit dialog then cleared `shutdown` and
/// showed the window again, but nothing restarted startup, so the app sat on
/// the splash with no navigation and no error and only a relaunch got out of
/// it.
///
/// Asking first means Cancel costs nothing: startup was never interrupted and
/// carries on. The trade-off, taken deliberately, is that startup may finish
/// and navigate the window while the quit dialog is open — harmless beside an
/// app that cannot be recovered without a relaunch, and the alternative fix
/// (restarting `startup_sequence` on Cancel) risks starting Docker twice.
///
/// Effects are passed in so the ordering can be tested without a window:
/// `shutdown` is set only on the paths that really quit, and `join` is called
/// only after the user has confirmed.
fn run_close_sequence(
    lifecycle: &LifecycleState,
    offers_docker_stop: bool,
    prompt: impl FnOnce() -> Option<bool>,
    join: impl FnOnce(),
    show_main: impl FnOnce(),
    stop_services: impl FnOnce(bool) -> bool,
) {
    let choice = if offers_docker_stop { prompt() } else { Some(false) };
    match choice {
        None => {
            // The user dismissed the quit dialog: nothing was cancelled, so
            // there is nothing to undo and startup is still running.
            show_main();
        }
        Some(stop) => {
            lifecycle.shutdown.store(true, Ordering::SeqCst);
            join();
            if stop {
                lifecycle.stop_services_on_exit.store(true, Ordering::SeqCst);
                if stop_services(true) {
                    lifecycle.services_stopped.store(true, Ordering::SeqCst);
                }
            }
        }
    }
}

fn join_startup_thread() {
    let handle = LIFECYCLE
        .startup_thread
        .lock()
        .expect("startup thread lock")
        .take();
    if let Some(handle) = handle {
        let _ = handle.join();
    }
}

fn exit_cleanup() {
    if !LIFECYCLE.stop_services_on_exit.load(Ordering::SeqCst) {
        return;
    }
    if LIFECYCLE.services_stopped.load(Ordering::SeqCst) {
        return;
    }
    let _ = stop_local_services();
    LIFECYCLE.services_stopped.store(true, Ordering::SeqCst);
}

fn focus_main_window(app: &AppHandle) {
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.unminimize();
        let _ = window.show();
        let _ = window.set_focus();
    }
}

fn install_root_marker(path: &Path) -> bool {
    path.join("docker-compose.yml").is_file()
        || path.join("docker-compose.customer.yml").is_file()
}

fn find_install_root() -> PathBuf {
    if let Ok(root) = env::var("DOCKING_PRO_ROOT") {
        let path = PathBuf::from(root);
        if install_root_marker(&path) {
            return path;
        }
    }

    // Prefer the pack next to the .exe (customer install) BEFORE DockingProBuild's
    // leftover dev-root.txt — otherwise a developer PC poisons every customer pack
    // into the WSL UNC tree and compose fights over port 8000.
    if let Ok(exe) = env::current_exe() {
        if let Some(parent) = exe.parent() {
            if let Some(found) = find_compose_in_ancestors(parent) {
                return found;
            }
            if let Some(grand) = parent.parent() {
                if let Some(found) = find_compose_in_ancestors(grand) {
                    return found;
                }
            }
        }
    }

    if let Ok(cwd) = env::current_dir() {
        if let Some(found) = find_compose_in_ancestors(&cwd) {
            return found;
        }
    }

    // Dev-only fallback (explicit DOCKING_PRO_DEV or DockingProBuild launches).
    if is_dev_mode() {
        if let Some(path) = read_dev_root_file() {
            if path.is_dir() && install_root_marker(&path) {
                return path;
            }
        }
    }

    env::current_dir().unwrap_or_else(|_| PathBuf::from("."))
}

fn find_compose_in_ancestors(start: &Path) -> Option<PathBuf> {
    let mut current = Some(start);
    while let Some(dir) = current {
        if install_root_marker(dir) {
            return Some(dir.to_path_buf());
        }
        current = dir.parent();
    }
    None
}

fn read_dev_root_file() -> Option<PathBuf> {
    let base = env::var("LOCALAPPDATA").ok()?;
    let path = PathBuf::from(base)
        .join("DockingProBuild")
        .join("dev-root.txt");
    let text = fs::read_to_string(path).ok()?;
    let root = text.trim();
    if root.is_empty() {
        return None;
    }
    Some(PathBuf::from(root))
}

fn is_dev_mode() -> bool {
    match env::var("DOCKING_PRO_DEV") {
        Ok(v) if matches!(v.trim().to_ascii_lowercase().as_str(), "1" | "true" | "yes") => {
            return true;
        }
        Ok(v) if matches!(v.trim().to_ascii_lowercase().as_str(), "0" | "false" | "no") => {
            return false;
        }
        _ => {}
    }
    // Customer launchers set this; do not let DockingProBuild\dev-root.txt
    // poison a customer pack into docker-compose.yml.
    if let Ok(v) = env::var("DOCKING_PRO_USE_PREBUILT") {
        if matches!(v.trim().to_ascii_lowercase().as_str(), "true" | "1" | "yes") {
            return false;
        }
    }
    // Only auto-dev when DOCKING_PRO_ROOT is the configured DockingProBuild root.
    let Some(dev_root) = read_dev_root_file() else {
        return false;
    };
    if !dev_root.is_dir() {
        return false;
    }
    if let Ok(root) = env::var("DOCKING_PRO_ROOT") {
        let root = PathBuf::from(root.trim());
        if root.is_dir() {
            return paths_equal_or_under(&root, &dev_root);
        }
    }
    false
}

fn paths_equal_or_under(path: &Path, ancestor: &Path) -> bool {
    let Ok(path) = fs::canonicalize(path) else {
        return false;
    };
    let Ok(ancestor) = fs::canonicalize(ancestor) else {
        return false;
    };
    path == ancestor || path.starts_with(&ancestor)
}

/// Whether closing the window should ask "stop services or leave running".
///
/// Only when this install runs its services with Docker: local Docker, or an
/// attach session (open.bat) whose install has the compose file. The no-Docker
/// (WSL) install also attaches to a loopback server, but it has no compose
/// file, so offering "Stop services" there ran `docker compose stop` and
/// failed with "cannot find the file specified". It now just quits and leaves
/// the server running.
fn offers_docker_stop(mode: &DesktopMode, install_root: &Path, compose_file: &str) -> bool {
    if !matches!(mode, DesktopMode::LocalDocker | DesktopMode::LocalAttach { .. }) {
        return false;
    }
    let path = Path::new(compose_file);
    let path = if path.is_absolute() { path.to_path_buf() } else { install_root.join(path) };
    path.is_file()
}

fn resolve_compose_file(install_root: &Path) -> String {
    resolve_compose_file_via_script(install_root)
        .unwrap_or_else(|| resolve_compose_file_inline(install_root))
}

fn resolve_compose_file_via_script(install_root: &Path) -> Option<String> {
    let script = install_root.join("scripts").join("resolve-compose-file.py");
    if !script.is_file() {
        return None;
    }
    let candidates: &[&str] = if cfg!(windows) {
        &["python", "python3", "py"]
    } else {
        &["python3", "python"]
    };
    for py in candidates {
        let mut cmd = Command::new(py);
        #[cfg(windows)]
        cmd.creation_flags(CREATE_NO_WINDOW);
        if *py == "py" {
            cmd.arg("-3");
        }
        cmd.arg(&script)
            .arg("--root")
            .arg(install_root)
            .current_dir(install_root)
            .stdout(Stdio::piped())
            .stderr(Stdio::null());
        if let Ok(output) = cmd.output() {
            if output.status.success() {
                let name = String::from_utf8_lossy(&output.stdout).trim().to_string();
                if !name.is_empty() {
                    return Some(name);
                }
            }
        }
    }
    None
}

/// Inline fallback — keep rules aligned with scripts/resolve-compose-file.py
fn resolve_compose_file_inline(install_root: &Path) -> String {
    let gpu_requested = env::var("DOCKING_PRO_GPU").ok().as_deref() == Some("1");
    let customer = install_root.join("docker-compose.customer.yml");
    let default = install_root.join("docker-compose.yml");
    let prebuilt = read_env_value(install_root, "DOCKING_PRO_USE_PREBUILT")
        .map(|v| matches!(v.to_ascii_lowercase().as_str(), "true" | "1" | "yes"))
        .unwrap_or(false);
    let customer_only = customer.is_file() && !default.is_file();

    if gpu_requested {
        let customer_gpu = install_root.join("docker-compose.customer.gpu.yml");
        if customer_gpu.is_file() {
            return "docker-compose.customer.gpu.yml".to_string();
        }
        let gpu = install_root.join("docker-compose.gpu.yml");
        if gpu.is_file() {
            return "docker-compose.gpu.yml".to_string();
        }
        if is_dev_mode() && default.is_file() {
            return "docker-compose.yml".to_string();
        }
    }

    if prebuilt || customer_only {
        if customer.is_file() {
            return "docker-compose.customer.yml".to_string();
        }
    }

    if is_dev_mode() && default.is_file() {
        return "docker-compose.yml".to_string();
    }

    if customer.is_file() {
        return "docker-compose.customer.yml".to_string();
    }
    if default.is_file() {
        return "docker-compose.yml".to_string();
    }
    "docker-compose.customer.yml".to_string()
}

fn docker_compose_up(install_root: &Path, compose_file: &str) -> Result<(), String> {
    ensure_docker_available()?;
    export_docker_compose_env();
    let streamlit_profile = ui_wants_streamlit(install_root);
    let mut cmd = docker_command_for(install_root);
    cmd.arg("compose")
        .arg("-f")
        .arg(compose_file);
    if streamlit_profile {
        cmd.arg("--profile").arg("streamlit");
    }
    cmd.arg("up").arg("-d");
    if should_build_compose(install_root, compose_file) {
        cmd.arg("--build");
    }
    apply_docker_workdir(&mut cmd, install_root)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    match run_command(cmd, "docker compose up") {
        Ok(()) => docker_compose_restart_app_services(install_root, compose_file),
        Err(err) if is_port_bind_conflict(&err) => {
            // Another stack (or a dead publish) still holds :8000/:8501.
            let _ = free_published_desktop_ports(install_root);
            thread::sleep(Duration::from_secs(2));
            let mut retry = docker_command_for(install_root);
            retry
                .arg("compose")
                .arg("-f")
                .arg(compose_file);
            if streamlit_profile {
                retry.arg("--profile").arg("streamlit");
            }
            retry.arg("up").arg("-d");
            if should_build_compose(install_root, compose_file) {
                retry.arg("--build");
            }
            apply_docker_workdir(&mut retry, install_root)
                .stdout(Stdio::piped())
                .stderr(Stdio::piped());
            run_command(retry, "docker compose up (after freeing ports)")?;
            docker_compose_restart_app_services(install_root, compose_file)
        }
        Err(err) => Err(err),
    }
}

fn is_port_bind_conflict(message: &str) -> bool {
    let lower = message.to_lowercase();
    lower.contains("ports are not available")
        || lower.contains("address already in use")
        || lower.contains("bind: only one usage of each socket address")
        || lower.contains("listen tcp4 127.0.0.1:8000")
        || lower.contains("listen tcp 127.0.0.1:8000")
}

/// Stop/remove any container publishing the desktop API/UI ports so a new
/// compose project can bind them.
fn free_published_desktop_ports(install_root: &Path) -> Result<(), String> {
    for port in [API_PORT, STREAMLIT_PORT] {
        let mut cmd = docker_command_for(install_root);
        cmd.args([
            "ps",
            "-q",
            "--filter",
            &format!("publish={port}"),
        ]);
        apply_docker_workdir(&mut cmd, install_root)
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        let output = cmd.output().map_err(|e| format!("docker ps failed: {e}"))?;
        let ids = String::from_utf8_lossy(&output.stdout);
        for id in ids.split_whitespace() {
            let mut rm = docker_command_for(install_root);
            rm.args(["rm", "-f", id]);
            apply_docker_workdir(&mut rm, install_root)
                .stdout(Stdio::null())
                .stderr(Stdio::null());
            let _ = rm.status();
        }
    }
    Ok(())
}

fn docker_compose_restart_app_services(
    install_root: &Path,
    compose_file: &str,
) -> Result<(), String> {
    if !is_dev_mode() {
        return Ok(());
    }
    let streamlit_profile = ui_wants_streamlit(install_root);
    let mut cmd = docker_command_for(install_root);
    cmd.arg("compose")
        .arg("-f")
        .arg(compose_file);
    if streamlit_profile {
        cmd.arg("--profile").arg("streamlit");
    }
    cmd.arg("restart").arg("docking-pro-api");
    if streamlit_profile {
        cmd.arg("docking-pro");
    }
    apply_docker_workdir(&mut cmd, install_root)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    run_command(cmd, "docker compose restart")
}

fn docker_compose_down() -> Result<(), String> {
    let state = INSTALL_STATE.lock().expect("install state lock");
    let Some(app_state) = state.as_ref() else {
        return Ok(());
    };
    let streamlit_profile = ui_wants_streamlit(&app_state.install_root);
    let mut cmd = docker_command_for(&app_state.install_root);
    cmd.arg("compose")
        .arg("-f")
        .arg(&app_state.compose_file);
    if streamlit_profile {
        cmd.arg("--profile").arg("streamlit");
    }
    // `stop`, not `down`: "Stop services & quit" must not delete the
    // docking-pro-api container. `down` removed it, so a dev/attach session
    // (or a customer) found the API gone with no explanation; with `stop` the
    // container stays and the next `docker compose up -d` simply restarts it.
    cmd.arg("stop");
    apply_docker_workdir(&mut cmd, &app_state.install_root)
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    run_command(cmd, "docker compose stop")
}

fn docker_not_installed_message() -> String {
    "Docker is not installed or not on your PATH.\n\n\
     Install Docker Desktop from https://www.docker.com/products/docker-desktop/\n\
     then launch Arene Docking again."
        .to_string()
}

fn docker_not_running_message() -> String {
    "Docker is not running.\n\n\
     Open Docker Desktop and wait until it shows Running, then launch Arene Docking again."
        .to_string()
}

fn ensure_docker_available() -> Result<(), String> {
    let output = docker_command()
        .arg("info")
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .output()
        .map_err(|e| {
            if e.kind() == ErrorKind::NotFound {
                docker_not_installed_message()
            } else {
                format!("Could not run docker: {e}")
            }
        })?;
    if output.status.success() {
        return Ok(());
    }
    Err(docker_not_running_message())
}

fn decode_cli_bytes(raw: &[u8]) -> String {
    // Docker/WSL on Windows sometimes emits UTF-16LE; lossy UTF-8 then looks like "A".
    if raw.len() >= 2 && raw.len() % 2 == 0 {
        let looks_utf16 = raw
            .chunks_exact(2)
            .take(32)
            .filter(|c| c[1] == 0 && (c[0].is_ascii_graphic() || c[0].is_ascii_whitespace()))
            .count()
            >= 8;
        if looks_utf16 || (raw[0] == 0xFF && raw[1] == 0xFE) {
            let start = if raw[0] == 0xFF && raw[1] == 0xFE { 2 } else { 0 };
            let u16s: Vec<u16> = raw[start..]
                .chunks_exact(2)
                .map(|c| u16::from_le_bytes([c[0], c[1]]))
                .collect();
            return String::from_utf16_lossy(&u16s);
        }
    }
    String::from_utf8_lossy(raw).into_owned()
}

fn map_compose_failure(label: &str, stdout: &str, stderr: &str) -> String {
    let combined = format!("{stdout}\n{stderr}").to_lowercase();
    let details_body = {
        let mut parts = Vec::new();
        if !stdout.trim().is_empty() {
            parts.push(stdout.trim().to_string());
        }
        if !stderr.trim().is_empty() {
            parts.push(stderr.trim().to_string());
        }
        if parts.is_empty() {
            "(no docker stdout/stderr captured — often means the Windows GUI launcher \
             could not talk to Docker Compose cleanly. Open Docker Desktop → Running, \
             then from the pack folder run: docker compose -f docker-compose.customer.yml up -d \
             and retry, or use start-desktop.bat / browser ./start.sh)"
                .to_string()
        } else {
            parts.join("\n")
        }
    };
    let friendly = if combined.contains("no such image")
        || combined.contains("pull access denied")
        || combined.contains("repository does not exist")
    {
        "Docker could not find the Arene Docking image.\n\n\
         Load the vendor image first (see CUSTOMER_INSTALL.md / START_HERE.md — `docker load`), \
         confirm `DOCKING_PRO_IMAGE` in `.env`, then launch again."
            .to_string()
    } else if combined.contains("ports are not available")
        || combined.contains("address already in use")
        || combined.contains("bind: only one usage of each socket address")
    {
        format!(
            "{label} failed because port 8000 is already in use.\n\n\
             Another Arene Docking stack (or app) is holding http://127.0.0.1:8000.\n\
             Close other Arene Docking windows, run stop.bat in each pack folder, or:\n\
               docker ps -q --filter publish=8000 | xargs -r docker rm -f\n\
             Then launch again. If http://127.0.0.1:8000/health already works, open the app again to attach."
        )
    } else if combined.contains("permission denied")
        || combined.contains("got permission denied while trying to connect")
    {
        "Permission denied talking to Docker.\n\n\
         On Linux/WSL, add your user to the `docker` group or run via `./start.sh` \
         (see CUSTOMER_INSTALL.md Troubleshooting)."
            .to_string()
    } else if combined.contains("cannot connect to the docker daemon")
        || combined.contains("is the docker daemon running")
        || combined.contains("error during connect")
    {
        docker_not_running_message()
    } else if combined.contains("docker: command not found")
        || combined.contains("executable file not found")
    {
        docker_not_installed_message()
    } else {
        format!(
            "{label} failed.\n\n\
             See CUSTOMER_INSTALL.md / START_HERE.md Troubleshooting, then retry. \
             If it persists, download diagnostics from the UI and contact support."
        )
    };
    format!("{friendly}\n\nDetails:\n{label} exited with code unknown\n{details_body}")
}

fn run_command(mut cmd: Command, label: &str) -> Result<(), String> {
    // CREATE_NO_WINDOW is set on docker.exe in docker_command(). Do not apply it
    // again here — it breaks wsl.exe-bridged invokes (exit -1, truncated stderr).
    let output = cmd
        .output()
        .map_err(|e| {
            if e.kind() == ErrorKind::NotFound {
                docker_not_installed_message()
            } else {
                format!("{label} failed to start: {e}")
            }
        })?;
    if output.status.success() {
        return Ok(());
    }
    let stderr = decode_cli_bytes(&output.stderr);
    let stdout = decode_cli_bytes(&output.stdout);
    let mut msg = map_compose_failure(label, &stdout, &stderr);
    // Prefer the real exit code in the details footer when available.
    if let Some(code) = output.status.code() {
        msg = msg.replacen("exited with code unknown", &format!("exited with code {code}"), 1);
    }
    Err(msg)
}

fn port_in_use(port: u16) -> bool {
    TcpListener::bind(("127.0.0.1", port)).is_err()
}

fn preflight_ports(install_root: &Path, api_required: bool) -> Result<(), String> {
    let mut conflicts: Vec<String> = Vec::new();
    if ui_wants_streamlit(install_root) && !streamlit_health_ok() && port_in_use(STREAMLIT_PORT) {
        conflicts.push(format!(
            "Port {STREAMLIT_PORT} (Streamlit UI) is already in use"
        ));
    }
    if api_required && !api_health_ok() && port_in_use(API_PORT) {
        conflicts.push(format!("Port {API_PORT} (REST API) is already in use"));
    }
    if conflicts.is_empty() {
        return Ok(());
    }
    let dev_hint = if is_dev_mode() {
        "\n\nDev: run ./stop-desktop.sh or docker compose down in the install folder.\n\
         On Windows, re-run scripts\\link-desktop-to-wsl.ps1 to stop an old AppData stack."
    } else {
        "\n\nWindows: quit Arene Docking and choose \"Stop services\", or run\n\
         docker compose -f docker-compose.customer.yml stop in the install folder.\n\
         Linux/macOS: ./stop-desktop.sh in the install folder."
    };
    Err(format!(
        "{}\n\nAnother Arene Docking stack or another application may be using these ports.\
         Free the port(s) and launch again.{dev_hint}",
        conflicts.join("\n")
    ))
}

fn http_get_ok(url: &str) -> bool {
    ureq::get(url)
        .timeout(HEALTH_PROBE_TIMEOUT)
        .call()
        .map(|resp| {
            let status = resp.status();
            status >= 200 && status < 300
        })
        .unwrap_or(false)
}

fn streamlit_health_ok() -> bool {
    http_get_ok(HEALTH_URL)
}

fn local_ui_health_ok(install_root: &Path) -> bool {
    let app_url = server_config::resolve_local_app_url(install_root);
    if server_config::is_streamlit_url(&app_url) {
        return streamlit_health_ok();
    }
    if server_config::is_vite_dev_url(&app_url) {
        return api_health_ok() && server_config::vite_dev_ready(&app_url);
    }
    // React mode: /health must be ok AND /app/ must be served (web/dist built).
    server_config::react_ui_readiness(&app_url) == UiReadiness::Ready
}

fn remote_streamlit_health_ok(server_url: &str) -> bool {
    let base = server_url.trim_end_matches('/');
    // React thin-client URLs won't have Streamlit health — try API or document root.
    if base.contains("/app") || base.contains(":8000") || base.contains(":8001") {
        let api = server_config::api_url_from_server_url(server_url);
        return remote_api_health_ok(&api);
    }
    let health_url = format!("{base}/_stcore/health");
    http_get_ok(&health_url)
}

fn api_health_ok() -> bool {
    http_get_ok(API_HEALTH_URL)
}

fn remote_api_health_ok(api_base: &str) -> bool {
    let url = format!("{}/health", api_base.trim_end_matches('/'));
    http_get_ok(&url)
}

fn ui_wants_streamlit(install_root: &Path) -> bool {
    server_config::read_env_file_value(install_root, server_config::UI_MODE_ENV)
        .or_else(|| std::env::var(server_config::UI_MODE_ENV).ok())
        .map(|v| v.trim().eq_ignore_ascii_case("streamlit"))
        .unwrap_or(false)
}

fn tier_requires_api(install_root: &Path) -> bool {
    // API is the primary ship path for all tiers; always wait for :8000 locally.
    // Streamlit-only installs still start docking-pro-api (no compose profile).
    let _ = install_root;
    true
}

fn export_docker_compose_env() {
    if env::var("DOCKING_PRO_UID").is_err() {
        if let Ok(output) = Command::new("id").arg("-u").output() {
            if output.status.success() {
                let uid = String::from_utf8_lossy(&output.stdout).trim().to_string();
                if !uid.is_empty() {
                    env::set_var("DOCKING_PRO_UID", uid);
                }
            }
        }
    }
    if env::var("DOCKING_PRO_GID").is_err() {
        if let Ok(output) = Command::new("id").arg("-g").output() {
            if output.status.success() {
                let gid = String::from_utf8_lossy(&output.stdout).trim().to_string();
                if !gid.is_empty() {
                    env::set_var("DOCKING_PRO_GID", gid);
                }
            }
        }
    }
}

fn should_build_compose(install_root: &Path, compose_file: &str) -> bool {
    if compose_file != "docker-compose.yml" {
        return false;
    }
    if env::var("DOCKING_PRO_DESKTOP_BUILD").ok().as_deref() == Some("1") {
        return true;
    }
    if !is_dev_mode() {
        return false;
    }
    let image = read_env_value(install_root, "DOCKING_PRO_IMAGE")
        .unwrap_or_else(|| "docking-pro:dev".to_string());
    docker_command()
        .args(["image", "inspect", &image])
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .status()
        .map(|status| !status.success())
        .unwrap_or(true)
}

fn read_env_value(install_root: &Path, key: &str) -> Option<String> {
    let env_path = install_root.join(".env");
    let text = fs::read_to_string(env_path).ok()?;
    let prefix = format!("{key}=");
    for line in text.lines() {
        let line = line.trim();
        if let Some(value) = line.strip_prefix(&prefix) {
            let value = value.trim().trim_matches('"').to_string();
            if !value.is_empty() {
                return Some(value);
            }
        }
    }
    None
}

fn sleep_or_shutdown(shutdown: &AtomicBool, duration: Duration) -> bool {
    let step = Duration::from_millis(200);
    let mut remaining = duration;
    while remaining > Duration::ZERO {
        if shutdown.load(Ordering::SeqCst) {
            return true;
        }
        let chunk = remaining.min(step);
        thread::sleep(chunk);
        remaining = remaining.saturating_sub(chunk);
    }
    shutdown.load(Ordering::SeqCst)
}

fn update_splash_status(app: &AppHandle, message: &str) {
    let Ok(escaped) = serde_json::to_string(message) else {
        return;
    };
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.eval(&format!(
            "if (window.__areneSplashSetStatus) window.__areneSplashSetStatus({escaped});"
        ));
    }
}

fn wait_for_api_health(app: &AppHandle, shutdown: &AtomicBool) -> Result<(), String> {
    let deadline = Instant::now() + Duration::from_secs(API_HEALTH_TIMEOUT_SECS);
    let started = Instant::now();
    while Instant::now() < deadline {
        if shutdown.load(Ordering::SeqCst) {
            return Err("Startup cancelled".to_string());
        }
        let elapsed = started.elapsed().as_secs();
        update_splash_status(
            app,
            &format!("Waiting for REST API health… ({elapsed}s / {API_HEALTH_TIMEOUT_SECS}s)"),
        );
        match server_config::http_probe(API_HEALTH_URL, HEALTH_PROBE_TIMEOUT) {
            HttpProbe::Status { code, .. } if (200..300).contains(&code) => {
                update_splash_status(app, "REST API is ready.");
                return Ok(());
            }
            HttpProbe::Status { code: 503, body } => {
                // Misconfiguration (e.g. DOCKING_PRO_API_KEY missing) answers 503 on
                // every path and will not clear by waiting — show the server's reason.
                if let Some(detail) = server_config::json_detail(&body) {
                    return Err(api_unavailable_message(API_HEALTH_URL, &detail));
                }
            }
            _ => {}
        }
        if sleep_or_shutdown(shutdown, Duration::from_secs(2)) {
            return Err("Startup cancelled".to_string());
        }
    }
    Err(format!(
        "REST API did not become ready within {API_HEALTH_TIMEOUT_SECS}s.\n\
         Port {API_PORT} may be blocked or held by another process.\n\
         Check: docker compose logs docking-pro-api\n\
         All tiers (Academic, Pro, Enterprise) use the React UI via the API on port {API_PORT}."
    ))
}

fn api_unavailable_message(health_url: &str, detail: &str) -> String {
    format!(
        "The REST API is running but refuses requests (HTTP 503 at {health_url}):\n\n\
         {detail}\n\n\
         Set the missing value in the install folder's .env (for example \
         DOCKING_PRO_API_KEY=<a long random string>), then launch again."
    )
}

/// After the API is up, make sure the React page itself is served before navigating.
fn ensure_react_ui_served(app_url: &str) -> Result<(), String> {
    if server_config::is_streamlit_url(app_url) || server_config::is_vite_dev_url(app_url) {
        return Ok(());
    }
    match server_config::react_ui_readiness(app_url) {
        UiReadiness::Ready => Ok(()),
        UiReadiness::HealthNotOk { code: 503, detail: Some(detail) } => Err(
            api_unavailable_message(&format!("{}/health", server_config::api_url_from_server_url(app_url)), &detail),
        ),
        other => Err(other.describe(app_url)),
    }
}

/// Set the window title from the server's resolved tier (`/ui/client-config`),
/// the same value the SPA sidebar pill shows.
fn sync_window_title_with_server_tier(app: &AppHandle, app_url: &str) {
    let api = server_config::api_url_from_server_url(app_url);
    let url = format!("{}/ui/client-config", api.trim_end_matches('/'));
    let tier = match server_config::http_probe(&url, HEALTH_PROBE_TIMEOUT) {
        HttpProbe::Status { code, body } if (200..300).contains(&code) => {
            serde_json::from_str::<serde_json::Value>(&body)
                .ok()
                .and_then(|v| v.get("tier").and_then(|t| t.as_str()).map(str::to_string))
        }
        _ => None,
    };
    let Some(tier) = tier else { return };
    let title = desktop_title_for_tier(&tier);
    if let Some(window) = app.get_webview_window("main") {
        let _ = window.set_title(title);
    }
}

/// Mirrors `normalizeTier` + the sidebar `tierTitle` in web/src (state.tsx, Layout.tsx).
fn desktop_title_for_tier(raw: &str) -> &'static str {
    match raw.trim().to_ascii_lowercase().as_str() {
        "enterprise" | "biotech" | "premium" => "Arene Docking — Enterprise",
        "pro" => "Arene Docking — Pro",
        _ => "Arene Docking — Academic",
    }
}

fn wait_for_react_dev_health(
    app: &AppHandle,
    app_url: &str,
    shutdown: &AtomicBool,
) -> Result<(), String> {
    // Short timeout — Windows→WSL Vite is best-effort; we fall back to :8000/app.
    const TIMEOUT_SECS: u64 = 20;
    let deadline = Instant::now() + Duration::from_secs(TIMEOUT_SECS);
    let started = Instant::now();
    let probe = format!("{}/", app_url.trim_end_matches('/'));
    while Instant::now() < deadline {
        if shutdown.load(Ordering::SeqCst) {
            return Err("Startup cancelled".to_string());
        }
        let elapsed = started.elapsed().as_secs();
        update_splash_status(
            app,
            &format!("Waiting for React Vite HMR… ({elapsed}s / {TIMEOUT_SECS}s)"),
        );
        let ok = ureq::get(&probe)
            .timeout(HEALTH_PROBE_TIMEOUT)
            .call()
            .map(|resp| resp.status() >= 200 && resp.status() < 500)
            .unwrap_or(false);
        if ok {
            update_splash_status(app, "React Vite is ready.");
            return Ok(());
        }
        if sleep_or_shutdown(shutdown, Duration::from_secs(1)) {
            return Err("Startup cancelled".to_string());
        }
    }
    Err(format!(
        "React Vite did not become ready at {app_url} within {TIMEOUT_SECS}s"
    ))
}

fn wait_for_streamlit_health(app: &AppHandle, shutdown: &AtomicBool) -> Result<(), String> {
    let timeout = if is_dev_mode() {
        HEALTH_TIMEOUT_DEV_SECS
    } else {
        HEALTH_TIMEOUT_SECS
    };
    let deadline = Instant::now() + Duration::from_secs(timeout);
    let started = Instant::now();
    while Instant::now() < deadline {
        if shutdown.load(Ordering::SeqCst) {
            return Err("Startup cancelled".to_string());
        }
        let elapsed = started.elapsed().as_secs();
        update_splash_status(
            app,
            &format!("Waiting for Streamlit health… ({elapsed}s / {timeout}s)"),
        );
        if streamlit_health_ok() {
            update_splash_status(app, "Streamlit is ready.");
            return Ok(());
        }
        if sleep_or_shutdown(shutdown, Duration::from_secs(2)) {
            return Err("Startup cancelled".to_string());
        }
    }
    let port_hint = if port_in_use(STREAMLIT_PORT) {
        format!("\nPort {STREAMLIT_PORT} is in use but Streamlit health did not respond.")
    } else {
        String::new()
    };
    let dev_hint = if is_dev_mode() {
        "\n\nDev mode: ensure src/ exists in the install folder and run ./start.sh once from WSL if needed."
    } else {
        "\n\nPrebuilt mode: ensure DOCKING_PRO_USE_PREBUILT=true and the Docker image is loaded."
    };
    Err(format!(
        "Streamlit did not become ready within {timeout}s.{port_hint}\n\
         Check: docker compose logs docking-pro{dev_hint}"
    ))
}

fn startup_sequence(
    app: &AppHandle,
    install_root: &Path,
    compose_file: &str,
    desktop_mode: &DesktopMode,
    shutdown: &AtomicBool,
) -> Result<(), String> {
    if shutdown.load(Ordering::SeqCst) {
        return Err("Startup cancelled".to_string());
    }

    let app_url = match desktop_mode {
        DesktopMode::LocalAttach { url } => {
            // Customer open.bat already started Docker and waited for /health.
            // Never run compose here — that is what caused "ports are not available".
            // Re-pick so a leftover :8000 SPA cannot hide the current Ligands drawings.
            let url = server_config::newest_loopback_app_url(url, install_root);
            let _ = EFFECTIVE_SERVER_URL.set(url.clone());
            update_splash_status(app, "Connecting to local services…");
            let api_base = server_config::api_url_from_server_url(&url);
            let streamlit = server_config::is_streamlit_url(&url);
            let mut ok = false;
            for attempt in 1..=10 {
                if shutdown.load(Ordering::SeqCst) {
                    return Err("Startup cancelled".to_string());
                }
                if streamlit {
                    let st_health = format!("{}/_stcore/health", url.trim_end_matches('/'));
                    if http_get_ok(&st_health) && remote_api_health_ok(&api_base) {
                        ok = true;
                        break;
                    }
                } else {
                    match server_config::react_ui_readiness(&url) {
                        UiReadiness::Ready => {
                            ok = true;
                            break;
                        }
                        UiReadiness::Unreachable => {}
                        other => {
                            // API answered but refuses (503) or /app is missing:
                            // waiting will not fix it — say why.
                            if let UiReadiness::HealthNotOk { code: 503, detail: Some(detail) } = &other {
                                return Err(api_unavailable_message(
                                    &format!("{api_base}/health"),
                                    detail,
                                ));
                            }
                            if matches!(other, UiReadiness::AppNotServed { .. }) {
                                return Err(other.describe(&url));
                            }
                        }
                    }
                }
                update_splash_status(
                    app,
                    &format!("Waiting for local API… (try {attempt}/10)"),
                );
                if sleep_or_shutdown(shutdown, Duration::from_millis(500)) {
                    return Err("Startup cancelled".to_string());
                }
            }
            if !ok {
                return Err(format!(
                    "Cannot reach the local API at {api_base}/health.\n\n\
                     Double-click the Arene Docking shortcut (not the .exe alone) so Docker \
                     can start first. Or open Docker Desktop, wait until Running, and retry."
                ));
            }
            url.clone()
        }
        // Already started by `wsl_start_and_open`; only the opening is shared.
        DesktopMode::LocalWsl { url, .. } => {
            update_splash_status(app, "Loading workspace UI…");
            url.clone()
        }
        DesktopMode::BrokenWslInstall { error } => return Err(error.clone()),
        DesktopMode::InvalidServerUrl { url, error } => {
            // 12#5: never connect to (or send a login to) a URL the Settings
            // window itself would refuse.
            return Err(format!(
                "DOCKING_PRO_DESKTOP_SERVER_URL is set to {url}, which is not allowed: {error}\n\
                 Fix it in Settings (or the .env file) and restart Arene Docking."
            ));
        }
        DesktopMode::RemoteServer { url } => {
            // Thin-client mode: skip Docker, but verify the remote stack is reachable.
            let _ = EFFECTIVE_SERVER_URL.set(url.clone());
            update_splash_status(app, "Checking remote server…");
            // Brief retry with short per-request timeouts (fail fast, not 30s hangs).
            let mut reachable = false;
            for attempt in 1..=5 {
                if shutdown.load(Ordering::SeqCst) {
                    return Err("Startup cancelled".to_string());
                }
                if remote_streamlit_health_ok(&url) {
                    reachable = true;
                    break;
                }
                update_splash_status(
                    app,
                    &format!("Waiting for remote server… (try {attempt}/5)"),
                );
                if sleep_or_shutdown(shutdown, Duration::from_secs(1)) {
                    return Err("Startup cancelled".to_string());
                }
            }
            if !reachable {
                return Err(format!(
                    "Cannot reach the Arene Docking server at {url}.\n\n\
                     Check that the central server is running and that \
                     DOCKING_PRO_DESKTOP_SERVER_URL points to the React UI \
                     (…:8000/app). For Streamlit rollback use port 8501. \
                     Verify network/VPN access from this machine."
                ));
            }
            let api_base = server_config::api_url_from_server_url(&url);
            // For React :8000/app URLs the probe above already hit /health; for
            // Streamlit :8501 URLs we still need a dedicated API check.
            if !remote_api_health_ok(&api_base) {
                return Err(format!(
                    "Cannot reach the Arene Docking REST API at {api_base}/health.\n\n\
                     Desktop SSO sign-in requires the API service on port 8000. \
                     Ensure the central server's API container is running and that \
                     port 8000 is reachable from this desktop machine (firewall/VPN)."
                ));
            }
            url.clone()
        }
        DesktopMode::LocalDocker => {
            let mut local_url = server_config::resolve_local_app_url(install_root);
            // Existing local Docker startup path.
            let api_required = tier_requires_api(install_root);
            let already_healthy =
                local_ui_health_ok(install_root) && (!api_required || api_health_ok());
            if already_healthy {
                // Fast path: stack already up — do not fight for port 8000.
                update_splash_status(app, "Services already running…");
            } else {
                preflight_ports(install_root, api_required)?;
                if shutdown.load(Ordering::SeqCst) {
                    return Err("Startup cancelled".to_string());
                }
                update_splash_status(app, "Starting Docker Compose…");
                match docker_compose_up(install_root, compose_file) {
                    Ok(()) => {}
                    Err(err) if is_port_bind_conflict(&err) && api_health_ok() => {
                        update_splash_status(app, "Port busy — attaching to running API…");
                    }
                    Err(err) => return Err(err),
                }
                if shutdown.load(Ordering::SeqCst) {
                    return Err("Startup cancelled".to_string());
                }
                if local_url.contains(":8501") {
                    wait_for_streamlit_health(app, shutdown)?;
                } else if local_url.contains(":5173") {
                    if let Err(err) = wait_for_react_dev_health(app, &local_url, shutdown) {
                        update_splash_status(
                            app,
                            &format!("{err} — attaching to the newest healthy local UI…"),
                        );
                        local_url = server_config::newest_loopback_app_url(
                            "http://127.0.0.1:8000/app",
                            install_root,
                        );
                    }
                }
                if api_required || local_url.contains(":8000") {
                    wait_for_api_health(app, shutdown)?;
                }
            }
            local_url = server_config::newest_loopback_app_url(&local_url, install_root);
            ensure_react_ui_served(&local_url)?;
            let _ = EFFECTIVE_SERVER_URL.set(local_url.clone());
            update_splash_status(app, "Loading workspace UI…");
            local_url
        }
    };

    if shutdown.load(Ordering::SeqCst) {
        return Err("Startup cancelled".to_string());
    }
    sync_window_title_with_server_tier(app, &app_url);
    let silent = try_silent_desktop_login(&app_url);
    let navigate_url = launch_url_after_silent_login(&app_url, &silent);
    if matches!(silent, SilentLogin::Code(_)) {
        DESKTOP_SESSION_ACTIVE.store(true, Ordering::SeqCst);
    }
    let url = Url::parse(&navigate_url).map_err(|e| e.to_string())?;
    let window = app
        .get_webview_window("main")
        .ok_or_else(|| "Main window not found".to_string())?;
    APP_UI_READY.store(true, Ordering::SeqCst);
    window
        .navigate(url)
        .map_err(|e| format!("Could not load UI: {e}"))?;
    Ok(())
}

fn show_error(app: &AppHandle, message: &str) {
    app.dialog()
        .message(message)
        .title("Arene Docking")
        .kind(MessageDialogKind::Error)
        .blocking_show();
}

fn show_fatal_error(app: &AppHandle, message: &str) {
    app.dialog()
        .message(message)
        .title("Arene Docking")
        .kind(MessageDialogKind::Error)
        .buttons(MessageDialogButtons::OkCustom("Quit".to_string()))
        .blocking_show();
    app.exit(1);
}

fn prompt_stop_services(app: &AppHandle) -> Option<bool> {
    // Custom HTML dialog: no Windows MessageBox system sound, matches app chrome.
    // Returns None if the user cancels (closes the dialog without quitting).
    let (tx, rx) = mpsc::channel();
    {
        let mut slot = QUIT_CHOICE_TX.lock().expect("quit choice lock");
        *slot = Some(tx);
    }

    let app_main = app.clone();
    if app
        .run_on_main_thread(move || {
            open_quit_dialog(&app_main);
        })
        .is_err()
    {
        resolve_quit_choice(None);
        return None;
    }

    rx.recv().unwrap_or(None)
}

#[cfg(test)]
mod close_sequence_tests {
    use super::*;
    use std::cell::Cell;

    fn fresh_lifecycle() -> LifecycleState {
        LifecycleState {
            shutdown: AtomicBool::new(false),
            stop_services_on_exit: AtomicBool::new(false),
            services_stopped: AtomicBool::new(false),
            startup_thread: Mutex::new(None),
        }
    }

    /// 12#3: the bug. Clicking X during startup and then choosing Cancel used to
    /// leave the app on the splash forever, because startup had already been
    /// cancelled and joined before the user was asked, and nothing restarted it.
    #[test]
    fn cancel_does_not_touch_startup() {
        let lifecycle = fresh_lifecycle();
        let joined = Cell::new(false);
        let shown = Cell::new(false);

        run_close_sequence(
            &lifecycle,
            true,
            || None, // the user dismissed the quit dialog
            || joined.set(true),
            || shown.set(true),
            |_| panic!("services must not be stopped when the user cancels"),
        );

        assert!(!joined.get(), "startup must not be joined when the user cancels");
        assert!(
            !lifecycle.shutdown.load(Ordering::SeqCst),
            "shutdown must never be set on the cancel path: setting and clearing it \
             is what cancelled startup irrecoverably"
        );
        assert!(shown.get(), "the window must come back");
    }

    #[test]
    fn quitting_without_stopping_services_shuts_down_and_joins() {
        let lifecycle = fresh_lifecycle();
        let joined = Cell::new(false);

        run_close_sequence(
            &lifecycle,
            true,
            || Some(false),
            || joined.set(true),
            || panic!("the window must not be re-shown when quitting"),
            |_| panic!("services must not be stopped when the user said to leave them"),
        );

        assert!(lifecycle.shutdown.load(Ordering::SeqCst));
        assert!(joined.get(), "startup must be joined before quitting");
        assert!(!lifecycle.stop_services_on_exit.load(Ordering::SeqCst));
    }

    #[test]
    fn quitting_and_stopping_services_records_the_outcome() {
        let lifecycle = fresh_lifecycle();
        let order = Cell::new(Vec::new());

        run_close_sequence(
            &lifecycle,
            true,
            || Some(true),
            || {
                let mut seen = order.take();
                seen.push("join");
                order.set(seen);
            },
            || panic!("the window must not be re-shown when quitting"),
            |stop| {
                assert!(stop);
                let mut seen = order.take();
                seen.push("stop");
                order.set(seen);
                true
            },
        );

        assert_eq!(order.take(), vec!["join", "stop"], "join before stopping Docker");
        assert!(lifecycle.shutdown.load(Ordering::SeqCst));
        assert!(lifecycle.stop_services_on_exit.load(Ordering::SeqCst));
        assert!(lifecycle.services_stopped.load(Ordering::SeqCst));
    }

    /// A failure to stop Docker must not be recorded as services_stopped: the
    /// next launch decides what to start from that flag.
    #[test]
    fn a_failed_docker_stop_is_not_recorded_as_stopped() {
        let lifecycle = fresh_lifecycle();
        run_close_sequence(&lifecycle, true, || Some(true), || {}, || {}, |_| false);
        assert!(lifecycle.stop_services_on_exit.load(Ordering::SeqCst));
        assert!(!lifecycle.services_stopped.load(Ordering::SeqCst));
    }

    /// Thin-client and remote modes quit without the Docker prompt at all.
    #[test]
    fn remote_mode_quits_without_prompting() {
        let lifecycle = fresh_lifecycle();
        let joined = Cell::new(false);
        run_close_sequence(
            &lifecycle,
            false,
            || panic!("remote mode must not prompt about Docker"),
            || joined.set(true),
            || {},
            |_| panic!("remote mode has no services to stop"),
        );
        assert!(lifecycle.shutdown.load(Ordering::SeqCst));
        assert!(joined.get());
    }
}

#[cfg(test)]
mod quit_prompt_tests {
    use super::*;

    fn attach() -> DesktopMode {
        DesktopMode::LocalAttach { url: "http://127.0.0.1:8000".into() }
    }

    #[test]
    fn no_docker_install_has_no_stop_prompt() {
        let dir = std::env::temp_dir().join(format!("arene-quit-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        assert!(!offers_docker_stop(&attach(), &dir, "docker-compose.customer.yml"));
        std::fs::write(dir.join("docker-compose.customer.yml"), "services: {}\n").unwrap();
        assert!(offers_docker_stop(&attach(), &dir, "docker-compose.customer.yml"));
        assert!(offers_docker_stop(&DesktopMode::LocalDocker, &dir, "docker-compose.customer.yml"));
        let absolute = dir.join("docker-compose.customer.yml");
        assert!(offers_docker_stop(&attach(), Path::new("/nonexistent"), absolute.to_str().unwrap()));
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn remote_server_has_no_stop_prompt() {
        let mode = DesktopMode::RemoteServer { url: "https://example.org".into() };
        assert!(!offers_docker_stop(&mode, Path::new("."), "Cargo.toml"));
    }
}

#[cfg(test)]
mod auth_handoff_tests {
    use super::*;

    #[test]
    fn status_message_uses_server_detail() {
        let body = r#"{"detail":"Enterprise SSO is not enabled on this server"}"#;
        assert_eq!(
            handoff_status_message(403, body),
            "Enterprise SSO is not enabled on this server"
        );
        let body = r#"{"detail":"Email claim missing or not verified"}"#;
        assert_eq!(handoff_status_message(401, body), "Email claim missing or not verified");
    }

    #[test]
    fn status_message_without_detail_names_status() {
        assert_eq!(handoff_status_message(502, ""), "Server sign-in failed (HTTP 502).");
        assert_eq!(
            handoff_status_message(500, "Internal Server Error"),
            "Server sign-in failed (HTTP 500): Internal Server Error"
        );
        assert_eq!(handoff_status_message(500, "<html>x</html>"), "Server sign-in failed (HTTP 500).");
        assert_eq!(handoff_status_message(422, r#"{"error":"x"}"#), "Server sign-in failed (HTTP 422).");
        assert!(!handoff_status_message(401, r#"{"detail":"x"}"#).contains("status code"));
    }

    #[test]
    fn status_message_structured_detail_is_kept() {
        let body = r#"{"detail":[{"msg":"field required"}]}"#;
        assert!(handoff_status_message(422, body).contains("field required"));
    }

    #[test]
    fn launch_url_reflects_silent_login() {
        let app = "http://127.0.0.1:8000/app/";
        assert_eq!(
            launch_url_after_silent_login(app, &SilentLogin::Code("abc".into())),
            "http://127.0.0.1:8000/app/?desktop_auth_code=abc"
        );
        assert_eq!(
            launch_url_after_silent_login(app, &SilentLogin::Rejected),
            "http://127.0.0.1:8000/app/?desktop_session_expired=1"
        );
        assert_eq!(launch_url_after_silent_login(app, &SilentLogin::Unavailable), app);
    }
}
