/// When `DOCKING_PRO_DESKTOP_SERVER_URL` is set in the `.env` file next to the
/// desktop install, the desktop operates in **thin-client mode**: it skips
/// Docker startup entirely and navigates the WebView directly to the configured
/// remote server URL.
///
/// **Loopback URLs** (`http://127.0.0.1:8000/app`, `localhost`, …) are treated as
/// **local attach**: the customer `open.bat` launcher already started Docker and
/// waited for `/health`, so the .exe must **not** run `docker compose up` again
/// (that races for port 8000 and fails with "ports are not available").
///
/// When unset or empty, the desktop falls back to local-Docker mode (starts
/// `docker compose up`, waits for health, navigates to `http://127.0.0.1:8000/app`).

use std::fs;
use std::path::Path;

pub(crate) const DESKTOP_SERVER_URL_ENV: &str = "DOCKING_PRO_DESKTOP_SERVER_URL";
pub(crate) const UI_MODE_ENV: &str = "DOCKING_PRO_UI";
pub(crate) const REACT_URL_ENV: &str = "DOCKING_PRO_REACT_URL";

const DEFAULT_STREAMLIT_URL: &str = "http://127.0.0.1:8501";
const DEFAULT_REACT_URL: &str = "http://127.0.0.1:8000/app";

/// Resolve the local WebView URL from ``DOCKING_PRO_UI`` (streamlit|react).
pub fn resolve_local_app_url(install_root: &Path) -> String {
    let mode = read_env_file_value(install_root, UI_MODE_ENV)
        .or_else(|| std::env::var(UI_MODE_ENV).ok())
        .unwrap_or_else(|| "react".to_string())
        .trim()
        .to_ascii_lowercase();
    if mode == "streamlit" {
        return DEFAULT_STREAMLIT_URL.to_string();
    }
    std::env::var(REACT_URL_ENV)
        .ok()
        .filter(|v| !v.trim().is_empty())
        .or_else(|| read_env_file_value(install_root, REACT_URL_ENV))
        .unwrap_or_else(|| DEFAULT_REACT_URL.to_string())
        .trim_end_matches('/')
        .to_string()
}

const VITE_DEV_PORT: u16 = 5173;
const STREAMLIT_PORT: u16 = 8501;
const PROBE_TIMEOUT: std::time::Duration = std::time::Duration::from_secs(2);

fn url_port(url: &str) -> Option<u16> {
    url::Url::parse(url.trim()).ok().and_then(|u| u.port_or_known_default())
}

/// Streamlit UI URL (`:8501`): opened as-is, never with an `/app` suffix.
pub fn is_streamlit_url(url: &str) -> bool {
    url_port(url) == Some(STREAMLIT_PORT)
}

/// Vite dev server URL (`:5173`). Its `/health` is a proxy to `:8000`, so a
/// healthy `/health` there says nothing about Vite itself.
pub fn is_vite_dev_url(url: &str) -> bool {
    url_port(url) == Some(VITE_DEV_PORT)
}

/// Result of one HTTP GET probe: unreachable, or the status and body.
#[derive(Debug, Clone)]
pub enum HttpProbe {
    Unreachable,
    Status { code: u16, body: String },
}

impl HttpProbe {
    pub fn is_success(&self) -> bool {
        matches!(self, HttpProbe::Status { code, .. } if (200..300).contains(code))
    }
}

/// GET `url`, returning the status for 2xx–5xx alike (ureq reports 4xx/5xx as errors).
pub fn http_probe(url: &str, timeout: std::time::Duration) -> HttpProbe {
    match ureq::get(url).timeout(timeout).call() {
        Ok(resp) => {
            let code = resp.status();
            HttpProbe::Status { code, body: resp.into_string().unwrap_or_default() }
        }
        Err(ureq::Error::Status(code, resp)) => {
            HttpProbe::Status { code, body: resp.into_string().unwrap_or_default() }
        }
        Err(_) => HttpProbe::Unreachable,
    }
}

/// FastAPI error bodies are `{"detail": "..."}`; return that sentence.
pub fn json_detail(body: &str) -> Option<String> {
    let value: serde_json::Value = serde_json::from_str(body).ok()?;
    value
        .get("detail")
        .and_then(|d| d.as_str())
        .map(|d| d.trim().to_string())
        .filter(|d| !d.is_empty())
}

/// Whether the React UI at `app_url` (`…/app`) is really usable.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum UiReadiness {
    Ready,
    /// Nothing answered on the API port.
    Unreachable,
    /// `/health` answered but not with 2xx `{"status":"ok"}`.
    HealthNotOk { code: u16, detail: Option<String> },
    /// `/health` is ok but `/app/` is not served (e.g. web/dist/index.html missing).
    AppNotServed { code: u16, detail: Option<String> },
}

impl UiReadiness {
    /// User-facing explanation for a non-ready state.
    pub fn describe(&self, app_url: &str) -> String {
        let api = api_url_from_server_url(app_url);
        match self {
            UiReadiness::Ready => format!("{app_url} is ready."),
            UiReadiness::Unreachable => format!("Nothing is answering at {api}/health."),
            UiReadiness::HealthNotOk { code, detail: Some(detail) } => {
                format!("The API at {api} returned HTTP {code}: {detail}")
            }
            UiReadiness::HealthNotOk { code, detail: None } => format!(
                "{api}/health returned HTTP {code} without an Arene Docking health response."
            ),
            UiReadiness::AppNotServed { code, detail } => {
                let extra = detail
                    .as_ref()
                    .map(|d| format!(" ({d})"))
                    .unwrap_or_default();
                format!(
                    "The API at {api} is healthy, but {app_url}/ returned HTTP {code}{extra}.\n\
                     The React UI build (web/dist/index.html) is missing from this install. \
                     Rebuild it with `npm run build` in web/, or reinstall the release pack."
                )
            }
        }
    }
}

fn health_body_is_ok(body: &str) -> bool {
    serde_json::from_str::<serde_json::Value>(body)
        .ok()
        .and_then(|v| v.get("status").and_then(|s| s.as_str()).map(|s| s == "ok"))
        .unwrap_or(false)
}

/// Probe `/health` (2xx + `{"status":"ok"}`) and then `/app/` (2xx) for a React URL.
pub fn react_ui_readiness(app_url: &str) -> UiReadiness {
    let api = api_url_from_server_url(app_url);
    let health = format!("{}/health", api.trim_end_matches('/'));
    match http_probe(&health, PROBE_TIMEOUT) {
        HttpProbe::Unreachable => return UiReadiness::Unreachable,
        HttpProbe::Status { code, body } => {
            if !(200..300).contains(&code) || !health_body_is_ok(&body) {
                return UiReadiness::HealthNotOk { code, detail: json_detail(&body) };
            }
        }
    }
    let app_index = format!("{}/", app_url.trim_end_matches('/'));
    match http_probe(&app_index, PROBE_TIMEOUT) {
        HttpProbe::Status { code, .. } if (200..300).contains(&code) => UiReadiness::Ready,
        HttpProbe::Status { code, body } => UiReadiness::AppNotServed { code, detail: json_detail(&body) },
        HttpProbe::Unreachable => UiReadiness::Unreachable,
    }
}

/// Vite dev server is up when its own page (not the proxied `/health`) answers 2xx.
pub fn vite_dev_ready(app_url: &str) -> bool {
    http_probe(&format!("{}/", app_url.trim_end_matches('/')), PROBE_TIMEOUT).is_success()
}

fn ensure_app_suffix(url: &str) -> String {
    let url = url.trim_end_matches('/');
    match url::Url::parse(url) {
        Ok(parsed) if parsed.path().trim_end_matches('/').ends_with("/app") => url.to_string(),
        _ => format!("{url}/app"),
    }
}

/// Pick the local React UI to open: the first loopback API whose `/health` is
/// 2xx and whose `/app/` is served. The overflow port `:8001` is tried first so
/// a live overflow API beats a leftover `:8000` SPA, but only when it is itself
/// healthy — a 404 or another process there never wins over a healthy `:8000`.
///
/// Streamlit URLs are returned unchanged (no `/app`). Vite (`:5173`) is kept only
/// when it was requested and its own page answers; it is never chosen by probing.
///
/// 12#2: the overflow port and the `active-ui.txt` stamp are *alternates*: any
/// local process could answer there. One is chosen only when its `/health`
/// reports `app: "arene-docking"` and this install's id (`config/install-id`),
/// the same rule as `desktop_launch.url_is_healthy`. The requested URL and the
/// default `:8000` (which this app starts itself) keep the readiness check alone.
pub fn newest_loopback_app_url(requested: &str, install_root: &Path) -> String {
    if !is_loopback_server_url(requested) {
        return requested.to_string();
    }
    let requested = requested.trim().trim_end_matches('/').to_string();
    if is_streamlit_url(&requested) {
        return requested;
    }
    if is_vite_dev_url(&requested) && vite_dev_ready(&requested) {
        return requested;
    }
    let stamped = std::env::var("LOCALAPPDATA")
        .ok()
        .and_then(|base| {
            std::fs::read_to_string(
                std::path::PathBuf::from(base)
                    .join("DockingProBuild")
                    .join("active-ui.txt"),
            )
            .ok()
        })
        .and_then(|text| {
            text.lines()
                .next()
                .map(|line| line.trim().to_string())
                .filter(|line| line.starts_with("http://") || line.starts_with("https://"))
        });
    let mut urls: Vec<String> = vec!["http://127.0.0.1:8001/app".to_string()];
    if let Some(url) = stamped {
        urls.push(url);
    }
    urls.push(requested.clone());
    urls.push(DEFAULT_REACT_URL.to_string());
    let expected = read_install_id(install_root);
    pick_ready_app_url(&requested, urls, expected.as_deref())
}

/// This install's id from `<install_root>/config/install-id` (written by the
/// API, see `install_identity.py`). `None` when missing or malformed.
pub fn read_install_id(install_root: &Path) -> Option<String> {
    let raw = fs::read_to_string(install_root.join("config").join("install-id")).ok()?;
    let id = raw.trim();
    let valid = (8..=64).contains(&id.len())
        && id.chars().all(|c| c.is_ascii_alphanumeric() || c == '-');
    valid.then(|| id.to_string())
}

/// True when `/health` for `app_url` says it is Arene Docking with install id `expected`.
pub fn health_reports_install(app_url: &str, expected: &str) -> bool {
    let api = api_url_from_server_url(app_url);
    match http_probe(&format!("{}/health", api.trim_end_matches('/')), PROBE_TIMEOUT) {
        HttpProbe::Status { code, body } if (200..300).contains(&code) => {
            serde_json::from_str::<serde_json::Value>(&body)
                .ok()
                .map_or(false, |v| {
                    v.get("app").and_then(|a| a.as_str()) == Some("arene-docking")
                        && v.get("install_id").and_then(|a| a.as_str()) == Some(expected)
                })
        }
        _ => false,
    }
}

/// True when `a` and `b` have the same scheme, host and port (12#2).
pub fn same_origin(a: &str, b: &str) -> bool {
    match (url::Url::parse(a.trim()), url::Url::parse(b.trim())) {
        (Ok(a), Ok(b)) => {
            a.scheme() == b.scheme()
                && a.host_str().map(|h| h.to_ascii_lowercase())
                    == b.host_str().map(|h| h.to_ascii_lowercase())
                && a.port_or_known_default() == b.port_or_known_default()
        }
        _ => false,
    }
}

/// First candidate (in order) whose React UI is ready; see [`newest_loopback_app_url`].
fn pick_ready_app_url(requested: &str, urls: Vec<String>, expected_install_id: Option<&str>) -> String {
    let own = [ensure_app_suffix(requested), DEFAULT_REACT_URL.to_string()];
    let mut seen = std::collections::HashSet::new();
    for url in urls {
        if !is_loopback_server_url(&url) || is_streamlit_url(&url) || is_vite_dev_url(&url) {
            continue;
        }
        let candidate = ensure_app_suffix(&url);
        if !seen.insert(candidate.clone()) {
            continue;
        }
        if !own.contains(&candidate) {
            // 12#2: an alternate gets the saved login token and IPC, so it
            // must prove it is this install. No id on disk → never trust one.
            match expected_install_id {
                Some(id) if health_reports_install(&candidate, id) => {}
                _ => continue,
            }
        }
        if react_ui_readiness(&candidate) == UiReadiness::Ready {
            return candidate;
        }
    }
    if is_vite_dev_url(requested) {
        // Requested Vite is down and no API UI is ready: fall back to the default.
        return DEFAULT_REACT_URL.to_string();
    }
    ensure_app_suffix(requested)
}

/// Local FastAPI overflow ports (`8000` plus leftovers when that port is stuck).
pub fn is_local_react_api_port(port: u16) -> bool {
    (8000..=8010).contains(&port)
}

/// Derive the REST API base URL from a Streamlit/React server URL.
/// `/app` is served by the same API process — keep that host:port.
/// Streamlit `:8501` and Vite `:5173` map to `:8000`.
pub fn api_url_from_server_url(server_url: &str) -> String {
    if let Ok(mut parsed) = url::Url::parse(server_url) {
        let host = parsed.host_str().unwrap_or("127.0.0.1");
        let scheme = parsed.scheme();
        let port = parsed.port_or_known_default();
        if parsed.path().contains("/app") {
            return match port {
                Some(p) => format!("{scheme}://{host}:{p}"),
                None => format!("{scheme}://{host}"),
            };
        }
        if let Some(p) = port {
            if is_local_react_api_port(p) {
                return format!("{scheme}://{host}:{p}");
            }
        }
        let _ = parsed.set_port(Some(8000));
        return parsed.to_string().trim_end_matches('/').to_string();
    }
    // Fallback best-effort.
    server_url
        .replace(":8501", ":8000")
        .replace("/app", "")
        .trim_end_matches('/')
        .to_string()
}

/// Resolved desktop startup configuration.
#[derive(Debug, Clone)]
pub enum DesktopMode {
    /// Local Docker: start docker-compose and connect to React/API (`:8000/app`).
    LocalDocker,
    /// Local attach: Docker already started (typically by `open.bat`); skip compose.
    LocalAttach { url: String },
    /// Thin client: skip Docker, connect directly to a remote lab URL.
    RemoteServer { url: String },
    /// This app starts the API itself in its own WSL distro (`wsl_runtime.rs`).
    LocalWsl { distro: String, url: String },
    /// The WSL install file is there and unusable. Never treated as Docker.
    BrokenWslInstall { error: String },
    /// `DOCKING_PRO_DESKTOP_SERVER_URL` is set but not allowed (for example
    /// plain http to a remote host). Startup shows `error` and connects nowhere.
    InvalidServerUrl { url: String, error: String },
}

/// True when `url` targets loopback (localhost / 127.0.0.1 / ::1).
pub fn is_loopback_server_url(url: &str) -> bool {
    let trimmed = url.trim();
    if let Ok(parsed) = url::Url::parse(trimmed) {
        if let Some(host) = parsed.host_str() {
            let host = host.to_ascii_lowercase();
            if matches!(host.as_str(), "localhost" | "127.0.0.1" | "::1") {
                return true;
            }
        }
        if let Some(url::Host::Ipv6(addr)) = parsed.host() {
            if addr.is_loopback() {
                return true;
            }
        }
        if let Some(url::Host::Ipv4(addr)) = parsed.host() {
            if addr.is_loopback() {
                return true;
            }
        }
    }
    // 12#5: decided from the parsed host only. The old substring fallback
    // called `http://localhost.attacker.com/app` loopback.
    false
}

/// Resolve the mode for an install that has a WSL runtime (`wsl_runtime.rs`).
///
/// A central server set in Settings still wins. A loopback URL that names our
/// own API means the runtime this app starts: attaching instead would wait for
/// an `open.bat` that this install does not have.
pub fn resolve_wsl_desktop_mode(
    install: Result<crate::wsl_runtime::WslInstall, String>,
) -> DesktopMode {
    let install = match install {
        Ok(install) => install,
        Err(error) => return DesktopMode::BrokenWslInstall { error },
    };
    let own = crate::wsl_runtime::APP_URL;
    match resolve_desktop_mode(&install.data_dir) {
        DesktopMode::LocalAttach { url } if !is_loopback_api(&url, own) => {
            DesktopMode::LocalAttach { url }
        }
        DesktopMode::LocalDocker | DesktopMode::LocalAttach { .. } => {
            DesktopMode::LocalWsl { distro: install.distro, url: own.to_string() }
        }
        other => other,
    }
}

/// Loopback, on the same port as `own` (`localhost` and `127.0.0.1` alike).
fn is_loopback_api(url: &str, own: &str) -> bool {
    is_loopback_server_url(url) && url_port(url) == url_port(own)
}

/// Read `DOCKING_PRO_DESKTOP_SERVER_URL` from the environment or from the `.env`
/// file in `install_root`. Returns the resolved mode.
pub fn resolve_desktop_mode(install_root: &Path) -> DesktopMode {
    // Env var takes precedence over the .env file.
    let configured = std::env::var(DESKTOP_SERVER_URL_ENV)
        .ok()
        .map(|v| v.trim().to_string())
        .filter(|v| !v.is_empty())
        .or_else(|| {
            read_env_file_value(install_root, DESKTOP_SERVER_URL_ENV)
                .map(|v| v.trim().to_string())
                .filter(|v| !v.is_empty())
        });
    if let Some(raw) = configured {
        // 12#5: the same rule as the Settings window (https unless loopback).
        // Fail closed: a plain-http remote URL would carry the IdP id_token
        // and session cookies in cleartext.
        return match validate_desktop_server_url(&raw) {
            Ok(url) if is_loopback_server_url(&url) => DesktopMode::LocalAttach { url },
            Ok(url) => DesktopMode::RemoteServer { url },
            Err(error) => DesktopMode::InvalidServerUrl { url: raw, error },
        };
    }

    // open.bat sets this after it has already brought :8000 up.
    if matches!(
        std::env::var("DOCKING_PRO_DESKTOP_ATTACH_ONLY")
            .unwrap_or_default()
            .to_ascii_lowercase()
            .as_str(),
        "1" | "true" | "yes"
    ) {
        return DesktopMode::LocalAttach {
            url: resolve_local_app_url(install_root),
        };
    }

    DesktopMode::LocalDocker
}

/// Read a single value from the `.env` file in `install_root`.
pub fn read_env_file_value(install_root: &Path, key: &str) -> Option<String> {
    let env_path = install_root.join(".env");
    let text = fs::read_to_string(env_path).ok()?;
    let prefix = format!("{key}=");
    for line in text.lines() {
        let line = line.trim();
        if line.starts_with('#') {
            continue;
        }
        if let Some(value) = line.strip_prefix(&prefix) {
            let v = value.trim().trim_matches('"').trim_matches('\'').to_string();
            return Some(v);
        }
    }
    None
}

/// Write a single `KEY=value` line into the `.env` file in `install_root`,
/// creating the file if it doesn't exist yet. If `key` already has a
/// non-comment line, it is replaced in place (preserving all other lines and
/// comments); otherwise a new line is appended.
pub fn write_env_file_value(install_root: &Path, key: &str, value: &str) -> std::io::Result<()> {
    let env_path = install_root.join(".env");
    // Only a missing file counts as empty. One that cannot be read (in use, or
    // not UTF-8) must not be replaced by this single line: it holds the licence.
    let existing = match fs::read_to_string(&env_path) {
        Ok(text) => text,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => String::new(),
        Err(e) => return Err(e),
    };
    let prefix = format!("{key}=");

    let mut found = false;
    let mut lines: Vec<String> = existing
        .lines()
        .map(|line| {
            if !found && line.trim_start().starts_with(&prefix) {
                found = true;
                format!("{key}={value}")
            } else {
                line.to_string()
            }
        })
        .collect();

    if !found {
        lines.push(format!("{key}={value}"));
    }

    let mut content = lines.join("\n");
    content.push('\n');
    fs::write(env_path, content)
}

/// Validate a user-supplied desktop server URL before persisting it.
///
/// An empty (after trimming) input is accepted and normalized to `""`,
/// which — per `resolve_desktop_mode` — clears thin-client mode and falls
/// back to local Docker. A non-empty input must parse as a URL with an
/// `http` or `https` scheme. Remote thin-client hosts **must** use `https`;
/// plain `http` is allowed only for loopback (`localhost`, `127.0.0.1`, `::1`)
/// so local Docker stacks still work during development.
pub fn validate_desktop_server_url(raw: &str) -> Result<String, String> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Ok(String::new());
    }

    let parsed = url::Url::parse(trimmed)
        .map_err(|e| format!("'{trimmed}' is not a valid URL: {e}"))?;

    match parsed.scheme() {
        "https" => Ok(trimmed.trim_end_matches('/').to_string()),
        "http" => {
            if is_loopback_server_url(trimmed) {
                Ok(trimmed.trim_end_matches('/').to_string())
            } else {
                Err(
                    "Remote thin-client server URLs must use https:// (http:// is only allowed for localhost)"
                        .to_string(),
                )
            }
        }
        other => Err(format!(
            "URL must start with http:// or https:// (got '{other}://')"
        )),
    }
}

/// Reads the SSO provider configuration from `.env` for the given provider
/// name (e.g. "google", "okta", "azuread"). Returns
/// `(client_id, client_secret, server_metadata_url)`.
pub fn read_sso_provider_config(
    install_root: &Path,
    provider: &str,
) -> Option<(String, String, String)> {
    let prefix = format!("DOCKING_PRO_SSO_{}_", provider.to_uppercase());
    let client_id = read_env_file_value(install_root, &format!("{prefix}CLIENT_ID"))?;
    let client_secret =
        read_env_file_value(install_root, &format!("{prefix}CLIENT_SECRET")).unwrap_or_default();
    let server_metadata_url =
        read_env_file_value(install_root, &format!("{prefix}SERVER_METADATA_URL"))?;
    Some((client_id, client_secret, server_metadata_url))
}

/// Return the list of configured SSO provider names (in order), or an empty
/// vec if SSO is not configured / not enabled.
///
/// Note: the actual provider-picker UI lives in the React SPA
/// (`LoginPage.tsx`), which reads the same env vars via `/ui/config` and
/// renders one button per provider — this Rust copy is used to show a
/// read-only "configured providers" hint in the desktop Settings window
/// (`get_configured_sso_providers` in `lib.rs`). Streamlit rollback keeps
/// its own picker in `src/docking_pro/ui/auth.py`.
pub fn read_sso_providers(install_root: &Path) -> Vec<String> {
    // Check SSO enabled.
    let enabled = read_env_file_value(install_root, "DOCKING_PRO_SSO_ENABLED")
        .map(|v| matches!(v.to_lowercase().as_str(), "1" | "true" | "yes" | "on"))
        .unwrap_or(false);
    if !enabled {
        return vec![];
    }

    // DOCKING_PRO_SSO_PROVIDERS (plural, comma-separated) takes precedence.
    if let Some(plural) = read_env_file_value(install_root, "DOCKING_PRO_SSO_PROVIDERS") {
        let names: Vec<String> = plural
            .split(',')
            .map(|s| s.trim().to_lowercase())
            .filter(|s| !s.is_empty())
            .collect();
        if !names.is_empty() {
            return names;
        }
    }

    // Fall back to singular DOCKING_PRO_SSO_PROVIDER.
    if let Some(singular) = read_env_file_value(install_root, "DOCKING_PRO_SSO_PROVIDER") {
        let name = singular.trim().to_lowercase();
        if !name.is_empty() {
            return vec![name];
        }
    }

    vec![]
}

// ── Unit tests ────────────────────────────────────────────────────────────────

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use tempfile::TempDir;

    /// Tests that read or change process environment variables hold this, so
    /// parallel test threads cannot see each other's values.
    static ENV_LOCK: std::sync::Mutex<()> = std::sync::Mutex::new(());

    fn env_guard() -> std::sync::MutexGuard<'static, ()> {
        ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner())
    }

    fn tmp_env(content: &str) -> TempDir {
        let dir = tempfile::tempdir().expect("tempdir");
        fs::write(dir.path().join(".env"), content).expect("write .env");
        dir
    }

    // ── api_url_from_server_url ───────────────────────────────────────────────

    #[test]
    fn api_url_local_docker_replaces_8501_to_8000() {
        assert_eq!(api_url_from_server_url("http://127.0.0.1:8501"), "http://127.0.0.1:8000");
    }

    #[test]
    fn api_url_localhost_replaces_port() {
        assert_eq!(api_url_from_server_url("http://localhost:8501"), "http://localhost:8000");
    }

    #[test]
    fn api_url_https_remote_server() {
        assert_eq!(
            api_url_from_server_url("https://arene.lab.example.com:8501"),
            "https://arene.lab.example.com:8000"
        );
    }

    #[test]
    fn api_url_strips_trailing_slash() {
        assert_eq!(
            api_url_from_server_url("https://arene.lab.example.com:8501/"),
            "https://arene.lab.example.com:8000"
        );
    }

    #[test]
    fn api_url_custom_ip_replaces_port() {
        assert_eq!(
            api_url_from_server_url("http://192.168.1.100:8501"),
            "http://192.168.1.100:8000"
        );
    }

    #[test]
    fn api_url_from_react_app_path() {
        assert_eq!(
            api_url_from_server_url("http://127.0.0.1:8000/app"),
            "http://127.0.0.1:8000"
        );
    }

    #[test]
    fn api_url_from_react_app_keeps_overflow_port() {
        assert_eq!(
            api_url_from_server_url("http://127.0.0.1:8001/app"),
            "http://127.0.0.1:8001"
        );
    }

    #[test]
    fn resolve_local_app_url_react() {
        let _env = env_guard();
        let dir = tempfile::tempdir().unwrap();
        std::fs::write(dir.path().join(".env"), "DOCKING_PRO_UI=react\n").unwrap();
        assert_eq!(
            resolve_local_app_url(dir.path()),
            "http://127.0.0.1:8000/app"
        );
    }

    #[test]
    fn resolve_local_app_url_react_default() {
        let _env = env_guard();
        let dir = tempfile::tempdir().unwrap();
        std::fs::write(dir.path().join(".env"), "DOCKING_PRO_TIER=pro\n").unwrap();
        assert_eq!(
            resolve_local_app_url(dir.path()),
            "http://127.0.0.1:8000/app"
        );
    }

    #[test]
    fn resolve_local_app_url_streamlit_explicit() {
        let _env = env_guard();
        let dir = tempfile::tempdir().unwrap();
        std::fs::write(dir.path().join(".env"), "DOCKING_PRO_UI=streamlit\n").unwrap();
        assert_eq!(resolve_local_app_url(dir.path()), "http://127.0.0.1:8501");
    }

    /// Tiny HTTP server on an ephemeral loopback port: `routes` maps a path to
    /// (status, body); anything else is 404.
    fn mock_server(routes: Vec<(&'static str, u16, &'static str)>) -> u16 {
        use std::io::{Read, Write};
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        std::thread::spawn(move || {
            for stream in listener.incoming() {
                let Ok(mut stream) = stream else { continue };
                let mut buf = [0u8; 4096];
                let n = stream.read(&mut buf).unwrap_or(0);
                let req = String::from_utf8_lossy(&buf[..n]);
                let path = req.split_whitespace().nth(1).unwrap_or("/").to_string();
                let (code, body) = routes
                    .iter()
                    .find(|(p, _, _)| *p == path)
                    .map(|(_, c, b)| (*c, *b))
                    .unwrap_or((404, r#"{"detail":"Not Found"}"#));
                let resp = format!(
                    "HTTP/1.1 {code} X\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
                    body.len()
                );
                let _ = stream.write_all(resp.as_bytes());
            }
        });
        port
    }

    fn healthy_app() -> u16 {
        mock_server(vec![
            ("/health", 200, r#"{"status":"ok"}"#),
            ("/app/", 200, "<!doctype html><title>Arene</title>"),
        ])
    }

    const TEST_INSTALL_ID: &str = "test-install-0001";

    fn healthy_app_of_this_install() -> u16 {
        mock_server(vec![
            ("/health", 200, r#"{"status":"ok","app":"arene-docking","install_id":"test-install-0001"}"#),
            ("/app/", 200, "<!doctype html><title>Arene</title>"),
        ])
    }

    #[test]
    fn readiness_ready_when_health_and_app_served() {
        let port = healthy_app();
        assert_eq!(
            react_ui_readiness(&format!("http://127.0.0.1:{port}/app")),
            UiReadiness::Ready
        );
    }

    #[test]
    fn readiness_missing_dist_is_not_ready() {
        let port = mock_server(vec![("/health", 200, r#"{"status":"ok"}"#)]);
        let url = format!("http://127.0.0.1:{port}/app");
        let r = react_ui_readiness(&url);
        assert!(matches!(r, UiReadiness::AppNotServed { code: 404, .. }), "{r:?}");
        assert!(r.describe(&url).contains("web/dist/index.html"));
    }

    #[test]
    fn readiness_503_keeps_server_detail() {
        let port = mock_server(vec![(
            "/health",
            503,
            r#"{"detail":"API key required but DOCKING_PRO_API_KEY is not configured"}"#,
        )]);
        let r = react_ui_readiness(&format!("http://127.0.0.1:{port}/app"));
        assert_eq!(
            r,
            UiReadiness::HealthNotOk {
                code: 503,
                detail: Some("API key required but DOCKING_PRO_API_KEY is not configured".into())
            }
        );
    }

    #[test]
    fn readiness_rejects_404_and_foreign_200_health() {
        let p404 = mock_server(vec![]);
        assert!(matches!(
            react_ui_readiness(&format!("http://127.0.0.1:{p404}/app")),
            UiReadiness::HealthNotOk { code: 404, .. }
        ));
        let foreign = mock_server(vec![("/health", 200, "OK"), ("/app/", 200, "other app")]);
        assert!(matches!(
            react_ui_readiness(&format!("http://127.0.0.1:{foreign}/app")),
            UiReadiness::HealthNotOk { code: 200, .. }
        ));
    }

    #[test]
    fn pick_skips_404_overflow_and_opens_healthy_primary() {
        // Overflow slot (tried first) answers 404 everywhere; primary is healthy.
        let overflow = mock_server(vec![]);
        let primary = healthy_app();
        let requested = format!("http://127.0.0.1:{primary}/app");
        let picked = pick_ready_app_url(
            &requested,
            vec![format!("http://127.0.0.1:{overflow}/app"), requested.clone()],
            Some(TEST_INSTALL_ID),
        );
        assert_eq!(picked, requested);
    }

    #[test]
    fn pick_skips_overflow_whose_app_is_404() {
        let overflow = mock_server(vec![("/health", 200, r#"{"status":"ok"}"#)]);
        let primary = healthy_app();
        let requested = format!("http://127.0.0.1:{primary}/app");
        let picked = pick_ready_app_url(
            &requested,
            vec![format!("http://127.0.0.1:{overflow}/app"), requested.clone()],
            Some(TEST_INSTALL_ID),
        );
        assert_eq!(picked, requested);
    }

    #[test]
    fn pick_prefers_healthy_overflow_of_this_install() {
        let overflow = healthy_app_of_this_install();
        let primary = healthy_app();
        let picked = pick_ready_app_url(
            &format!("http://127.0.0.1:{primary}/app"),
            vec![
                format!("http://127.0.0.1:{overflow}/app"),
                format!("http://127.0.0.1:{primary}/app"),
            ],
            Some(TEST_INSTALL_ID),
        );
        assert_eq!(picked, format!("http://127.0.0.1:{overflow}/app"));
    }

    // 12#2: a healthy overflow server that is not this install never wins.
    #[test]
    fn pick_skips_overflow_without_this_install_id() {
        let anonymous = healthy_app();
        let foreign = mock_server(vec![
            ("/health", 200, r#"{"status":"ok","app":"arene-docking","install_id":"someone-elses-id"}"#),
            ("/app/", 200, "<!doctype html><title>Arene</title>"),
        ]);
        let primary = healthy_app();
        let requested = format!("http://127.0.0.1:{primary}/app");
        for overflow in [anonymous, foreign] {
            let picked = pick_ready_app_url(
                &requested,
                vec![format!("http://127.0.0.1:{overflow}/app"), requested.clone()],
                Some(TEST_INSTALL_ID),
            );
            assert_eq!(picked, requested, "overflow :{overflow} must not be chosen");
        }
        // With no install id on disk, no alternate is trusted at all.
        let ours = healthy_app_of_this_install();
        let picked = pick_ready_app_url(
            &requested,
            vec![format!("http://127.0.0.1:{ours}/app"), requested.clone()],
            None,
        );
        assert_eq!(picked, requested);
    }

    #[test]
    fn read_install_id_accepts_only_well_formed_ids() {
        let dir = tempfile::tempdir().unwrap();
        assert_eq!(read_install_id(dir.path()), None);
        fs::create_dir_all(dir.path().join("config")).unwrap();
        fs::write(dir.path().join("config").join("install-id"), "abc-12345678\n").unwrap();
        assert_eq!(read_install_id(dir.path()).as_deref(), Some("abc-12345678"));
        fs::write(dir.path().join("config").join("install-id"), "../../etc\n").unwrap();
        assert_eq!(read_install_id(dir.path()), None);
    }

    #[test]
    fn same_origin_compares_scheme_host_and_port() {
        assert!(same_origin("http://127.0.0.1:8000/app/x?y=1", "http://127.0.0.1:8000/app"));
        assert!(!same_origin("http://127.0.0.1:8001/app", "http://127.0.0.1:8000/app"));
        assert!(!same_origin("https://127.0.0.1:8000/app", "http://127.0.0.1:8000/app"));
        assert!(!same_origin("http://localhost:8000/app", "http://127.0.0.1:8000/app"));
        assert!(!same_origin("not a url", "http://127.0.0.1:8000/app"));
    }

    #[test]
    fn newest_loopback_keeps_streamlit_without_app_suffix() {
        assert_eq!(
            newest_loopback_app_url("http://127.0.0.1:8501/", Path::new("/nonexistent")),
            "http://127.0.0.1:8501"
        );
    }

    #[test]
    fn pick_never_selects_vite_by_probe() {
        let primary = healthy_app();
        let requested = format!("http://127.0.0.1:{primary}/app");
        let picked = pick_ready_app_url(
            &requested,
            vec!["http://127.0.0.1:5173/app/".to_string(), requested.clone()],
            Some(TEST_INSTALL_ID),
        );
        assert_eq!(picked, requested);
    }

    #[test]
    fn newest_loopback_leaves_remote_urls() {
        assert_eq!(
            newest_loopback_app_url("https://arene.lab.example.com:8000/app", Path::new("/nonexistent")),
            "https://arene.lab.example.com:8000/app"
        );
    }

    // ── read_env_file_value ───────────────────────────────────────────────────

    #[test]
    fn read_env_file_value_basic() {
        let dir = tmp_env("FOO=bar\nBAZ=qux\n");
        assert_eq!(read_env_file_value(dir.path(), "FOO"), Some("bar".into()));
        assert_eq!(read_env_file_value(dir.path(), "BAZ"), Some("qux".into()));
    }

    #[test]
    fn read_env_file_value_absent_key_returns_none() {
        let dir = tmp_env("FOO=bar\n");
        assert_eq!(read_env_file_value(dir.path(), "MISSING"), None);
    }

    #[test]
    fn read_env_file_value_skips_comments() {
        let dir = tmp_env("# FOO=commented\nFOO=real\n");
        assert_eq!(read_env_file_value(dir.path(), "FOO"), Some("real".into()));
    }

    #[test]
    fn read_env_file_value_strips_quotes() {
        let dir = tmp_env("KEY=\"quoted value\"\nKEY2='single'\n");
        assert_eq!(read_env_file_value(dir.path(), "KEY"), Some("quoted value".into()));
        assert_eq!(read_env_file_value(dir.path(), "KEY2"), Some("single".into()));
    }

    #[test]
    fn read_env_file_value_empty_value() {
        let dir = tmp_env("EMPTY=\n");
        assert_eq!(read_env_file_value(dir.path(), "EMPTY"), Some("".into()));
    }

    #[test]
    fn read_env_file_value_missing_file_returns_none() {
        let dir = tempfile::tempdir().unwrap();
        // No .env file written.
        assert_eq!(read_env_file_value(dir.path(), "ANY"), None);
    }

    #[test]
    fn read_env_file_value_first_match_wins() {
        let dir = tmp_env("KEY=first\nKEY=second\n");
        assert_eq!(read_env_file_value(dir.path(), "KEY"), Some("first".into()));
    }

    // ── write_env_file_value ──────────────────────────────────────────────────

    #[test]
    fn write_env_file_value_round_trip() {
        let dir = tempfile::tempdir().unwrap();
        write_env_file_value(dir.path(), "DOCKING_PRO_DESKTOP_SERVER_URL", "https://arene.lab.example.com:8501")
            .expect("write should succeed");
        assert_eq!(
            read_env_file_value(dir.path(), "DOCKING_PRO_DESKTOP_SERVER_URL"),
            Some("https://arene.lab.example.com:8501".into())
        );
    }

    #[test]
    fn write_env_file_value_overwrites_existing_key_in_place() {
        let dir = tmp_env("FOO=bar\nDOCKING_PRO_DESKTOP_SERVER_URL=https://old.example.com\nBAZ=qux\n");
        write_env_file_value(dir.path(), "DOCKING_PRO_DESKTOP_SERVER_URL", "https://new.example.com")
            .expect("write should succeed");

        let content = fs::read_to_string(dir.path().join(".env")).unwrap();
        let matches = content
            .lines()
            .filter(|l| l.starts_with("DOCKING_PRO_DESKTOP_SERVER_URL="))
            .count();
        assert_eq!(matches, 1, "key should be updated in place, not duplicated");
        assert_eq!(
            read_env_file_value(dir.path(), "DOCKING_PRO_DESKTOP_SERVER_URL"),
            Some("https://new.example.com".into())
        );
        // Other lines are preserved.
        assert_eq!(read_env_file_value(dir.path(), "FOO"), Some("bar".into()));
        assert_eq!(read_env_file_value(dir.path(), "BAZ"), Some("qux".into()));
    }

    #[test]
    fn write_env_file_value_never_replaces_a_file_it_cannot_read() {
        let dir = tempfile::tempdir().unwrap();
        let before = b"# Universit\xe9\nDOCKING_PRO_LICENSE_KEY=abc\n";
        std::fs::write(dir.path().join(".env"), before).unwrap();
        assert!(write_env_file_value(dir.path(), "DOCKING_PRO_DESKTOP_SERVER_URL", "").is_err());
        assert_eq!(std::fs::read(dir.path().join(".env")).unwrap(), before);
    }

    #[test]
    fn write_env_file_value_creates_missing_file() {
        let dir = tempfile::tempdir().unwrap();
        assert!(!dir.path().join(".env").exists());
        write_env_file_value(dir.path(), "DOCKING_PRO_DESKTOP_SERVER_URL", "https://arene.lab.example.com")
            .expect("write should succeed even without an existing .env");
        assert_eq!(
            read_env_file_value(dir.path(), "DOCKING_PRO_DESKTOP_SERVER_URL"),
            Some("https://arene.lab.example.com".into())
        );
    }

    #[test]
    fn write_env_file_value_does_not_match_commented_line() {
        // A commented-out key should not be treated as "found" — a new,
        // active line should be appended rather than uncommenting the old one.
        let dir = tmp_env("# DOCKING_PRO_DESKTOP_SERVER_URL=https://old.example.com\n");
        write_env_file_value(dir.path(), "DOCKING_PRO_DESKTOP_SERVER_URL", "https://new.example.com")
            .expect("write should succeed");
        assert_eq!(
            read_env_file_value(dir.path(), "DOCKING_PRO_DESKTOP_SERVER_URL"),
            Some("https://new.example.com".into())
        );
        let content = fs::read_to_string(dir.path().join(".env")).unwrap();
        assert!(content.contains("# DOCKING_PRO_DESKTOP_SERVER_URL=https://old.example.com"));
    }

    // ── validate_desktop_server_url ───────────────────────────────────────────

    #[test]
    fn validate_desktop_server_url_accepts_https() {
        assert_eq!(
            validate_desktop_server_url("https://arene.lab.example.com:8501"),
            Ok("https://arene.lab.example.com:8501".to_string())
        );
    }

    #[test]
    fn validate_desktop_server_url_accepts_http_loopback() {
        assert_eq!(
            validate_desktop_server_url("http://127.0.0.1:8501"),
            Ok("http://127.0.0.1:8501".to_string())
        );
        assert_eq!(
            validate_desktop_server_url("http://localhost:8000/app"),
            Ok("http://localhost:8000/app".to_string())
        );
    }

    #[test]
    fn validate_desktop_server_url_rejects_http_remote() {
        assert!(validate_desktop_server_url("http://arene.lab.example.com:8000/app").is_err());
    }

    #[test]
    fn validate_desktop_server_url_trims_whitespace_and_trailing_slash() {
        assert_eq!(
            validate_desktop_server_url("  https://arene.lab.example.com:8501/  "),
            Ok("https://arene.lab.example.com:8501".to_string())
        );
    }

    #[test]
    fn validate_desktop_server_url_empty_input_clears_setting() {
        assert_eq!(validate_desktop_server_url(""), Ok(String::new()));
        assert_eq!(validate_desktop_server_url("   "), Ok(String::new()));
    }

    #[test]
    fn validate_desktop_server_url_rejects_unparseable_url() {
        assert!(validate_desktop_server_url("not a url").is_err());
    }

    #[test]
    fn validate_desktop_server_url_rejects_non_http_scheme() {
        assert!(validate_desktop_server_url("ftp://arene.lab.example.com").is_err());
    }

    // ── resolve_desktop_mode ──────────────────────────────────────────────────

    #[test]
    fn resolve_desktop_mode_local_docker_when_no_url_set() {
        let _env = env_guard();
        let dir = tmp_env("DOCKING_PRO_TIER=enterprise\n");
        // Ensure env var is not set.
        std::env::remove_var(DESKTOP_SERVER_URL_ENV);
        let mode = resolve_desktop_mode(dir.path());
        assert!(matches!(mode, DesktopMode::LocalDocker));
    }

    #[test]
    fn resolve_desktop_mode_remote_server_from_env_file() {
        let _env = env_guard();
        let dir = tmp_env("DOCKING_PRO_DESKTOP_SERVER_URL=https://arene.lab.example.com:8501\n");
        std::env::remove_var(DESKTOP_SERVER_URL_ENV);
        let mode = resolve_desktop_mode(dir.path());
        match mode {
            DesktopMode::RemoteServer { url } => {
                assert_eq!(url, "https://arene.lab.example.com:8501");
            }
            _ => panic!("Expected RemoteServer mode"),
        }
    }

    #[test]
    fn resolve_desktop_mode_env_var_overrides_env_file() {
        let _env = env_guard();
        let dir = tmp_env(
            "DOCKING_PRO_DESKTOP_SERVER_URL=https://from-file.example.com:8501\n",
        );
        std::env::set_var(
            DESKTOP_SERVER_URL_ENV,
            "https://from-env-var.example.com:8501",
        );
        let mode = resolve_desktop_mode(dir.path());
        std::env::remove_var(DESKTOP_SERVER_URL_ENV);
        match mode {
            DesktopMode::RemoteServer { url } => {
                assert_eq!(url, "https://from-env-var.example.com:8501");
            }
            _ => panic!("Expected RemoteServer mode"),
        }
    }

    #[test]
    fn resolve_desktop_mode_empty_env_var_falls_back_to_local() {
        let _env = env_guard();
        std::env::set_var(DESKTOP_SERVER_URL_ENV, "");
        let dir = tmp_env("");
        let mode = resolve_desktop_mode(dir.path());
        std::env::remove_var(DESKTOP_SERVER_URL_ENV);
        assert!(matches!(mode, DesktopMode::LocalDocker));
    }

    #[test]
    fn resolve_desktop_mode_loopback_url_is_local_attach() {
        let _env = env_guard();
        std::env::remove_var(DESKTOP_SERVER_URL_ENV);
        std::env::remove_var("DOCKING_PRO_DESKTOP_ATTACH_ONLY");
        let dir = tmp_env("DOCKING_PRO_DESKTOP_SERVER_URL=http://127.0.0.1:8000/app\n");
        let mode = resolve_desktop_mode(dir.path());
        match mode {
            DesktopMode::LocalAttach { url } => {
                assert_eq!(url, "http://127.0.0.1:8000/app");
            }
            other => panic!("Expected LocalAttach, got {other:?}"),
        }

        std::env::set_var(DESKTOP_SERVER_URL_ENV, "http://localhost:8000/app");
        let mode = resolve_desktop_mode(dir.path());
        std::env::remove_var(DESKTOP_SERVER_URL_ENV);
        assert!(matches!(mode, DesktopMode::LocalAttach { .. }));
    }

    #[test]
    fn resolve_desktop_mode_attach_only_env_selects_local_attach() {
        let _env = env_guard();
        std::env::remove_var(DESKTOP_SERVER_URL_ENV);
        std::env::set_var("DOCKING_PRO_DESKTOP_ATTACH_ONLY", "1");
        let dir = tmp_env("DOCKING_PRO_UI=react\n");
        let mode = resolve_desktop_mode(dir.path());
        std::env::remove_var("DOCKING_PRO_DESKTOP_ATTACH_ONLY");
        assert!(matches!(mode, DesktopMode::LocalAttach { .. }));
    }

    #[test]
    fn is_loopback_server_url_detects_localhost_variants() {
        assert!(is_loopback_server_url("http://127.0.0.1:8000/app"));
        assert!(is_loopback_server_url("http://localhost:8501"));
        assert!(is_loopback_server_url("http://[::1]:8000/app"));
        assert!(!is_loopback_server_url("https://arene.lab.example.com:8000/app"));
    }

    // 12#5: an http:// remote URL from .env must not become a thin-client target.
    #[test]
    fn resolve_desktop_mode_rejects_plain_http_remote_url() {
        let _env = env_guard();
        std::env::remove_var(DESKTOP_SERVER_URL_ENV);
        std::env::remove_var("DOCKING_PRO_DESKTOP_ATTACH_ONLY");
        for raw in ["http://lab-server:8000/app", "http://localhost.attacker.com/app"] {
            let dir = tmp_env(&format!("DOCKING_PRO_DESKTOP_SERVER_URL={raw}\n"));
            match resolve_desktop_mode(dir.path()) {
                DesktopMode::InvalidServerUrl { url, error } => {
                    assert_eq!(url, raw);
                    assert!(error.contains("https"), "{error}");
                }
                other => panic!("{raw}: expected InvalidServerUrl, got {other:?}"),
            }
        }
    }

    // 12#5: loopback is decided from the parsed host, never by substring.
    #[test]
    fn is_loopback_server_url_rejects_lookalike_hosts() {
        assert!(!is_loopback_server_url("http://localhost.attacker.com/app"));
        assert!(!is_loopback_server_url("http://127.0.0.1.attacker.com:8000/app"));
        assert!(!is_loopback_server_url("http://evil.example/?next=http://127.0.0.1"));
        assert!(is_loopback_server_url("http://127.0.0.2:8000/app"));
        assert!(validate_desktop_server_url("http://localhost.attacker.com/app").is_err());
        assert!(validate_desktop_server_url("http://[::1]:8000/app").is_ok());
    }

    // ── read_sso_provider_config ──────────────────────────────────────────────

    #[test]
    fn read_sso_provider_config_google() {
        let dir = tmp_env(
            "DOCKING_PRO_SSO_GOOGLE_CLIENT_ID=my-client-id\n\
             DOCKING_PRO_SSO_GOOGLE_CLIENT_SECRET=my-secret\n\
             DOCKING_PRO_SSO_GOOGLE_SERVER_METADATA_URL=https://accounts.google.com/.well-known/openid-configuration\n",
        );
        let (id, secret, url) = read_sso_provider_config(dir.path(), "google").unwrap();
        assert_eq!(id, "my-client-id");
        assert_eq!(secret, "my-secret");
        assert_eq!(url, "https://accounts.google.com/.well-known/openid-configuration");
    }

    #[test]
    fn read_sso_provider_config_missing_client_id_returns_none() {
        let dir = tmp_env("DOCKING_PRO_SSO_GOOGLE_CLIENT_SECRET=secret\n");
        assert!(read_sso_provider_config(dir.path(), "google").is_none());
    }

    #[test]
    fn read_sso_provider_config_missing_metadata_url_returns_none() {
        let dir = tmp_env("DOCKING_PRO_SSO_GOOGLE_CLIENT_ID=id\n");
        assert!(read_sso_provider_config(dir.path(), "google").is_none());
    }

    #[test]
    fn read_sso_provider_config_empty_secret_is_allowed() {
        let dir = tmp_env(
            "DOCKING_PRO_SSO_OKTA_CLIENT_ID=okta-id\n\
             DOCKING_PRO_SSO_OKTA_SERVER_METADATA_URL=https://dev.okta.com/.well-known/openid-configuration\n",
        );
        let (id, secret, url) = read_sso_provider_config(dir.path(), "okta").unwrap();
        assert_eq!(id, "okta-id");
        assert_eq!(secret, "");
        assert!(!url.is_empty());
    }

    // ── read_sso_providers ────────────────────────────────────────────────────

    #[test]
    fn read_sso_providers_returns_empty_when_not_enabled() {
        let dir = tmp_env("DOCKING_PRO_SSO_PROVIDER=google\n");
        assert_eq!(read_sso_providers(dir.path()), Vec::<String>::new());
    }

    #[test]
    fn read_sso_providers_singular_provider() {
        let dir = tmp_env("DOCKING_PRO_SSO_ENABLED=1\nDOCKING_PRO_SSO_PROVIDER=google\n");
        assert_eq!(read_sso_providers(dir.path()), vec!["google"]);
    }

    #[test]
    fn read_sso_providers_plural_overrides_singular() {
        let dir = tmp_env(
            "DOCKING_PRO_SSO_ENABLED=1\n\
             DOCKING_PRO_SSO_PROVIDER=google\n\
             DOCKING_PRO_SSO_PROVIDERS=okta,azuread\n",
        );
        assert_eq!(read_sso_providers(dir.path()), vec!["okta", "azuread"]);
    }

    #[test]
    fn read_sso_providers_trims_whitespace() {
        let dir = tmp_env("DOCKING_PRO_SSO_ENABLED=true\nDOCKING_PRO_SSO_PROVIDERS= okta , google \n");
        let providers = read_sso_providers(dir.path());
        assert_eq!(providers, vec!["okta", "google"]);
    }

    // ── Navigation interceptor path logic (mirrors on_navigation in lib.rs) ───

    #[test]
    fn auth_login_path_is_intercepted_logout_is_not() {
        // This test mirrors the `!url.path().ends_with("/auth/login")` guard
        // in lib.rs on_navigation.  The same guard that lets logout through.
        let should_intercept = |path: &str| path.ends_with("/auth/login");

        assert!(should_intercept("/_stcore/auth/login"));
        assert!(!should_intercept("/_stcore/auth/logout"));
        assert!(!should_intercept("/"));
        assert!(!should_intercept("/_stcore/health"));
        assert!(!should_intercept("/_stcore/stream"));
        assert!(!should_intercept("/?desktop_auth_code=abc"));
    }

    // ── WSL install ─────────────────────────────────────────────────────────

    fn wsl_mode(env: &str) -> DesktopMode {
        let dir = tmp_env(env);
        resolve_wsl_desktop_mode(Ok(crate::wsl_runtime::WslInstall {
            distro: "AreneDocking-1.0.4".into(),
            data_dir: dir.path().to_path_buf(),
        }))
    }

    #[test]
    fn wsl_install_runs_its_own_runtime() {
        let _env = env_guard();
        for env in ["", "DOCKING_PRO_DESKTOP_SERVER_URL=http://localhost:8000/app\n"] {
            match wsl_mode(env) {
                DesktopMode::LocalWsl { distro, url } => {
                    assert_eq!(distro, "AreneDocking-1.0.4");
                    assert_eq!(url, "http://127.0.0.1:8000/app");
                }
                other => panic!("{env:?} gave {other:?}"),
            }
        }
    }

    #[test]
    fn wsl_install_still_honours_a_central_server() {
        let _env = env_guard();
        let remote = wsl_mode("DOCKING_PRO_DESKTOP_SERVER_URL=https://lab.example.org/app\n");
        assert!(matches!(remote, DesktopMode::RemoteServer { .. }), "{remote:?}");
        let tunnel = wsl_mode("DOCKING_PRO_DESKTOP_SERVER_URL=http://localhost:9000/app\n");
        assert!(matches!(tunnel, DesktopMode::LocalAttach { .. }), "{tunnel:?}");
    }

    #[test]
    fn a_broken_wsl_install_is_never_docker() {
        let mode = resolve_wsl_desktop_mode(Err("arene-wsl.json: not valid".into()));
        assert!(matches!(mode, DesktopMode::BrokenWslInstall { .. }), "{mode:?}");
    }
}
