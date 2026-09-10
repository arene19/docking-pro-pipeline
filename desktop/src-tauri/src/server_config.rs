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
const DEFAULT_REACT_URL: &str = "http://127.0.0.1:8001/app";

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

/// Prefer the live overflow API (`:8001`) over a leftover `:8000` SPA.
pub fn newest_loopback_app_url(requested: &str) -> String {
    if !is_loopback_server_url(requested) {
        return requested.to_string();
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
    let mut urls: Vec<String> = Vec::new();
    urls.push("http://127.0.0.1:8001/app".to_string());
    if let Some(url) = stamped {
        urls.push(url.trim_end_matches('/').to_string());
    }
    let requested = requested.trim_end_matches('/').to_string();
    if !requested.is_empty() {
        urls.push(requested.clone());
    }
    urls.push("http://127.0.0.1:5173/app/".to_string());
    urls.push(DEFAULT_REACT_URL.to_string());

    let mut seen = std::collections::HashSet::new();
    for url in urls {
        let normalized = url.trim_end_matches('/').to_string();
        if !seen.insert(normalized.clone()) {
            continue;
        }
        if loopback_url_is_ready(&normalized) {
            return if normalized.ends_with("/app") || normalized.contains("/app") {
                normalized
            } else {
                format!("{normalized}/app")
            };
        }
    }
    requested
}

fn loopback_url_is_ready(app_url: &str) -> bool {
    let api = api_url_from_server_url(app_url);
    let health = format!("{}/health", api.trim_end_matches('/'));
    let healthy = ureq::get(&health)
        .timeout(std::time::Duration::from_secs(2))
        .call()
        .map(|resp| {
            let status = resp.status();
            status >= 200 && status < 500
        })
        .unwrap_or(false);
    if !healthy {
        return false;
    }
    // A leftover Docker/WSL proxy on :8000 can answer /health with an older
    // Ligands page (no drawings). Never treat that as the current app.
    if let Some(current) = current_spa_bundle_id() {
        return spa_bundle_for_url(app_url).as_deref() == Some(current.as_str());
    }
    true
}

fn spa_bundle_from_html(html: &str) -> Option<String> {
    let start = html.find("index-")?;
    let rest = &html[start..];
    let end = rest.find(".js")?;
    let token = &rest[..end + 3];
    if token.starts_with("index-") && token.ends_with(".js") {
        Some(token.to_string())
    } else {
        None
    }
}

fn spa_bundle_for_url(app_url: &str) -> Option<String> {
    let mut url = app_url.trim_end_matches('/').to_string();
    if !url.contains("/app") {
        url.push_str("/app");
    }
    url.push('/');
    let body = ureq::get(&url)
        .timeout(std::time::Duration::from_secs(2))
        .call()
        .ok()?
        .into_string()
        .ok()?;
    spa_bundle_from_html(&body)
}

fn current_spa_bundle_id() -> Option<String> {
    let mut html_paths = Vec::new();
    if let Ok(base) = std::env::var("LOCALAPPDATA") {
        let root = std::path::PathBuf::from(base).join("DockingProBuild");
        if let Ok(meta) = fs::read_to_string(root.join("active-ui.json")) {
            if let Ok(value) = serde_json::from_str::<serde_json::Value>(&meta) {
                if let Some(bundle) = value.get("spa_bundle").and_then(|v| v.as_str()) {
                    if bundle.starts_with("index-") && bundle.ends_with(".js") {
                        return Some(bundle.to_string());
                    }
                }
            }
        }
        html_paths.push(root.join("repo").join("web").join("dist").join("index.html"));
    }
    if let Ok(exe) = std::env::current_exe() {
        if let Some(parent) = exe.parent() {
            html_paths.push(parent.join("../web/dist/index.html"));
            html_paths.push(parent.join("../../web/dist/index.html"));
        }
    }
    for path in html_paths {
        if let Ok(html) = fs::read_to_string(&path) {
            if let Some(bundle) = spa_bundle_from_html(&html) {
                return Some(bundle);
            }
        }
    }
    None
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
    let lower = trimmed.to_ascii_lowercase();
    lower.contains("://127.0.0.1")
        || lower.contains("://localhost")
        || lower.contains("://[::1]")
        || lower.contains("://::1")
}

/// Read `DOCKING_PRO_DESKTOP_SERVER_URL` from the environment or from the `.env`
/// file in `install_root`. Returns the resolved mode.
pub fn resolve_desktop_mode(install_root: &Path) -> DesktopMode {
    // Env var takes precedence over the .env file.
    if let Ok(val) = std::env::var(DESKTOP_SERVER_URL_ENV) {
        let url = val.trim().to_string();
        if !url.is_empty() {
            if is_loopback_server_url(&url) {
                return DesktopMode::LocalAttach { url };
            }
            return DesktopMode::RemoteServer { url };
        }
    }

    // Fall back to reading the .env file.
    if let Some(url) = read_env_file_value(install_root, DESKTOP_SERVER_URL_ENV) {
        if !url.is_empty() {
            if is_loopback_server_url(&url) {
                return DesktopMode::LocalAttach { url };
            }
            return DesktopMode::RemoteServer { url };
        }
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
    let existing = fs::read_to_string(&env_path).unwrap_or_default();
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
            let host = parsed.host_str().unwrap_or("").to_ascii_lowercase();
            let is_loopback = matches!(host.as_str(), "localhost" | "127.0.0.1" | "::1");
            if is_loopback {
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
        let dir = tempfile::tempdir().unwrap();
        std::fs::write(dir.path().join(".env"), "DOCKING_PRO_UI=react\n").unwrap();
        assert_eq!(
            resolve_local_app_url(dir.path()),
            "http://127.0.0.1:8000/app"
        );
    }

    #[test]
    fn resolve_local_app_url_react_default() {
        let dir = tempfile::tempdir().unwrap();
        std::fs::write(dir.path().join(".env"), "DOCKING_PRO_TIER=pro\n").unwrap();
        assert_eq!(
            resolve_local_app_url(dir.path()),
            "http://127.0.0.1:8000/app"
        );
    }

    #[test]
    fn resolve_local_app_url_streamlit_explicit() {
        let dir = tempfile::tempdir().unwrap();
        std::fs::write(dir.path().join(".env"), "DOCKING_PRO_UI=streamlit\n").unwrap();
        assert_eq!(resolve_local_app_url(dir.path()), "http://127.0.0.1:8501");
    }

    #[test]
    fn newest_loopback_leaves_remote_urls() {
        assert_eq!(
            newest_loopback_app_url("https://arene.lab.example.com:8000/app"),
            "https://arene.lab.example.com:8000/app"
        );
    }

    #[test]
    fn spa_bundle_from_html_reads_fingerprinted_js() {
        assert_eq!(
            spa_bundle_from_html(
                r#"<script src="/app/assets/index-CUzYdH6N.js"></script>"#
            ),
            Some("index-CUzYdH6N.js".to_string())
        );
        assert_eq!(spa_bundle_from_html("<html></html>"), None);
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
        let dir = tmp_env("DOCKING_PRO_TIER=enterprise\n");
        // Ensure env var is not set.
        std::env::remove_var(DESKTOP_SERVER_URL_ENV);
        let mode = resolve_desktop_mode(dir.path());
        assert!(matches!(mode, DesktopMode::LocalDocker));
    }

    #[test]
    fn resolve_desktop_mode_remote_server_from_env_file() {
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
        std::env::set_var(DESKTOP_SERVER_URL_ENV, "");
        let dir = tmp_env("");
        let mode = resolve_desktop_mode(dir.path());
        std::env::remove_var(DESKTOP_SERVER_URL_ENV);
        assert!(matches!(mode, DesktopMode::LocalDocker));
    }

    #[test]
    fn resolve_desktop_mode_loopback_url_is_local_attach() {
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
}
