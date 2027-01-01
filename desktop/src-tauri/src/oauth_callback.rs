/// Desktop OAuth helper: PKCE generation, loopback callback server, system browser launch.
///
/// Flow (Model C from ADR-001):
///   1. Caller generates a PKCE pair + state via `new_pkce_params()`.
///   2. Caller opens the system browser to the IdP authorization URL (including
///      `code_challenge`, `state`, and `redirect_uri=http://127.0.0.1:<port>/callback`).
///   3. `run_loopback_server()` blocks (in a background thread) until the IdP redirects
///      back to the loopback port or `timeout` elapses.
///   4. Caller receives `CallbackParams` (code + state) and performs the token exchange
///      via `exchange_code_for_id_token()`.
///   5. Caller sends the `id_token` to the Streamlit server's `/api/desktop/auth`.

use base64::{engine::general_purpose::URL_SAFE_NO_PAD, Engine as _};
use rand::RngCore;
use sha2::{Digest, Sha256};
use std::io::{BufRead, BufReader, Write};
use std::net::{TcpListener, TcpStream};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc;
use std::time::Duration;

/// Fixed loopback port for desktop OAuth callbacks.
///
/// Google **Web application** OAuth clients require an exact redirect URI match
/// in Cloud Console (including port and path). Ephemeral ports such as
/// `http://127.0.0.1:33929/callback` cannot be registered. Register this URI:
/// `http://127.0.0.1:57892/callback`
pub const DESKTOP_OAUTH_LOOPBACK_PORT: u16 = 57892;

/// Set by the desktop shell when the user clicks "Cancel sign-in" so the
/// loopback waiter can release the port immediately instead of blocking until
/// timeout.
static OAUTH_CANCEL_REQUESTED: AtomicBool = AtomicBool::new(false);

pub fn reset_oauth_cancel() {
    OAUTH_CANCEL_REQUESTED.store(false, Ordering::SeqCst);
}

pub fn request_oauth_cancel() {
    OAUTH_CANCEL_REQUESTED.store(true, Ordering::SeqCst);
}

pub fn oauth_cancel_requested() -> bool {
    OAUTH_CANCEL_REQUESTED.load(Ordering::SeqCst)
}

// ── PKCE ─────────────────────────────────────────────────────────────────────

pub struct PkceParams {
    pub code_verifier: String,
    pub code_challenge: String,
    pub state: String,
    pub nonce: String,
}

/// Generate a fresh set of PKCE / OIDC parameters for one authorization request.
pub fn new_pkce_params() -> PkceParams {
    let code_verifier = random_url_safe(64);
    let digest = Sha256::digest(code_verifier.as_bytes());
    let code_challenge = URL_SAFE_NO_PAD.encode(digest);
    let state = random_url_safe(32);
    let nonce = random_url_safe(32);
    PkceParams { code_verifier, code_challenge, state, nonce }
}

fn random_url_safe(byte_len: usize) -> String {
    let mut bytes = vec![0u8; byte_len];
    rand::thread_rng().fill_bytes(&mut bytes);
    URL_SAFE_NO_PAD.encode(&bytes)
}

// ── Loopback callback server ──────────────────────────────────────────────────

/// Parameters extracted from the IdP's redirect to the loopback callback.
#[derive(Debug, Clone)]
pub struct CallbackParams {
    pub code: String,
    /// `state` is validated inside `handle_callback_stream` and exposed here
    /// so callers can log or audit it; it is not used after the round-trip.
    #[allow(dead_code)]
    pub state: String,
}

/// Error type for the OAuth callback flow.
#[derive(Debug)]
pub enum OAuthError {
    NoPortAvailable,
    Timeout,
    Cancelled,
    StateMismatch { expected: String, got: String },
    IdpError(String),
    Http(String),
    Json(String),
}

impl std::fmt::Display for OAuthError {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            OAuthError::NoPortAvailable => write!(f, "No loopback port available for OAuth callback"),
            OAuthError::Timeout => write!(f, "OAuth callback timed out — login was not completed"),
            OAuthError::Cancelled => write!(f, "Sign-in was cancelled"),
            OAuthError::StateMismatch { expected, got } => {
                write!(f, "OAuth state mismatch (CSRF check failed): expected {expected}, got {got}")
            }
            OAuthError::IdpError(msg) => write!(f, "Identity provider returned an error: {msg}"),
            OAuthError::Http(msg) => write!(f, "HTTP error during token exchange: {msg}"),
            OAuthError::Json(msg) => write!(f, "Unexpected response from token endpoint: {msg}"),
        }
    }
}

/// Bind the desktop OAuth loopback listener on a fixed port so Google Cloud
/// Console can register an exact redirect URI for Web application clients.
pub fn bind_loopback() -> Result<(TcpListener, u16), OAuthError> {
    match TcpListener::bind(("127.0.0.1", DESKTOP_OAUTH_LOOPBACK_PORT)) {
        Ok(listener) => Ok((listener, DESKTOP_OAUTH_LOOPBACK_PORT)),
        Err(e) => Err(OAuthError::Http(format!(
            "Could not bind desktop OAuth loopback on 127.0.0.1:{DESKTOP_OAUTH_LOOPBACK_PORT}: {e}. \
             Close any other app using that port and retry."
        ))),
    }
}

/// The redirect URI registered in Google Cloud Console for desktop SSO.
pub fn desktop_loopback_redirect_uri() -> String {
    loopback_redirect_uri(DESKTOP_OAUTH_LOOPBACK_PORT)
}

/// Build the full loopback callback URI for this port.
pub fn loopback_redirect_uri(port: u16) -> String {
    format!("http://127.0.0.1:{port}/callback")
}

/// Wait (blocking, on current thread) for the IdP to redirect to our loopback
/// callback server. Returns the extracted `code` and `state` query parameters.
///
/// This should be called from a dedicated background thread; it blocks until
/// either the callback arrives or `timeout` elapses.
pub fn wait_for_callback(
    listener: TcpListener,
    expected_state: &str,
    timeout: Duration,
) -> Result<CallbackParams, OAuthError> {
    // set_read_timeout controls how long accept() blocks on a non-connecting socket.
    listener
        .set_nonblocking(false)
        .map_err(|e| OAuthError::Http(e.to_string()))?;

    // Poll in a loop so we can respect the timeout ourselves.
    let deadline = std::time::Instant::now() + timeout;
    listener
        .set_nonblocking(true)
        .map_err(|e| OAuthError::Http(e.to_string()))?;

    loop {
        if oauth_cancel_requested() {
            return Err(OAuthError::Cancelled);
        }
        if std::time::Instant::now() >= deadline {
            return Err(OAuthError::Timeout);
        }
        match listener.accept() {
            // 12#4: this used to return on the *first* connection, whatever it
            // was. Any page in the user's browser doing
            // fetch('http://127.0.0.1:<port>/x') ended sign-in with "no code",
            // and the listener was then dropped, so the real redirect got
            // connection refused. Only a plausible callback finishes the wait;
            // anything else is answered and ignored, and the loop keeps its
            // deadline and its cancel check.
            Ok((stream, _)) => match handle_connection(stream, expected_state) {
                ConnectionOutcome::Finished(result) => return result,
                ConnectionOutcome::Ignored => {}
            },
            Err(ref e) if e.kind() == std::io::ErrorKind::WouldBlock => {
                std::thread::sleep(Duration::from_millis(200));
            }
            Err(e) => return Err(OAuthError::Http(e.to_string())),
        }
    }
}

/// How long to wait for a connection to send its request line before giving up
/// on it. An accepted socket that sends nothing — a browser preconnect, say —
/// used to block `read_line` forever, and with it the IPC call waiting on the
/// sign-in result, because the listener's deadline was never checked again.
const REQUEST_READ_TIMEOUT: Duration = Duration::from_secs(5);

/// Bound on the token exchange and OIDC discovery calls: without one, an IdP that
/// accepts the connection and then says nothing hangs the sign-in forever (#15).
const IDP_HTTP_TIMEOUT: Duration = Duration::from_secs(30);

/// What a single accepted connection means for the wait (12#4).
enum ConnectionOutcome {
    /// A real callback, an IdP error, or a hard failure: stop waiting.
    Finished(Result<CallbackParams, OAuthError>),
    /// Not ours. Answered and closed; keep waiting for the real redirect.
    Ignored,
}

fn handle_connection(stream: TcpStream, expected_state: &str) -> ConnectionOutcome {
    // The listener is non-blocking and on Windows the accepted socket inherits
    // that, which would make reading the request fail with WouldBlock whenever
    // the bytes arrive a moment late. Make the stream blocking and bound it with
    // a read timeout instead, so neither platform can hang or race here.
    if stream.set_nonblocking(false).is_err() {
        return ConnectionOutcome::Ignored;
    }
    let _ = stream.set_read_timeout(Some(REQUEST_READ_TIMEOUT));

    let request_line = match read_request_line(&stream) {
        Ok(line) => line,
        // Sent nothing in time, or sent something unreadable: not the redirect.
        Err(_) => return ConnectionOutcome::Ignored,
    };

    if !is_callback_request(&request_line) {
        respond_not_found(stream);
        return ConnectionOutcome::Ignored;
    }

    match respond_and_parse(stream, &request_line, expected_state) {
        // A wrong state is by definition not our IdP's redirect, so it must not
        // end sign-in: a page that guesses the port could otherwise stop every
        // login. The parse layer still reports it, and the real redirect is
        // still accepted when it arrives.
        Err(OAuthError::StateMismatch { .. }) => ConnectionOutcome::Ignored,
        // Likewise a /callback with neither code nor error: a genuine redirect
        // always carries one.
        Err(OAuthError::Http(ref message)) if message.starts_with("No code") => {
            ConnectionOutcome::Ignored
        }
        // And a /callback carrying a code but no state (a stray
        // `GET /callback?code=x`): the real redirect always echoes our state,
        // so this is not it and must not end sign-in (#32).
        Err(OAuthError::Http(ref message)) if message.starts_with("No state") => {
            ConnectionOutcome::Ignored
        }
        other => ConnectionOutcome::Finished(other),
    }
}

/// True for `GET /callback...`, the only request that can be the IdP redirect.
fn is_callback_request(request_line: &str) -> bool {
    let mut parts = request_line.split_whitespace();
    let method = parts.next().unwrap_or("");
    let path = parts.next().unwrap_or("");
    let route = path.split('?').next().unwrap_or("");
    method.eq_ignore_ascii_case("GET") && (route == "/callback" || route == "/callback/")
}

fn read_request_line(stream: &TcpStream) -> std::io::Result<String> {
    let mut reader = BufReader::new(stream.try_clone()?);
    let mut request_line = String::new();
    reader.read_line(&mut request_line)?;
    Ok(request_line)
}

fn respond_not_found(mut stream: TcpStream) {
    let body = "<html><body><h2>Not found.</h2></body></html>";
    let response = format!(
        "HTTP/1.1 404 Not Found\r\nContent-Type: text/html\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
        body.len()
    );
    let _ = stream.write_all(response.as_bytes());
}

/// Read a connection's request line and handle it as a callback.
///
/// Kept with its original signature and semantics so the tests written against
/// it still apply; the production path reaches `respond_and_parse` through
/// `handle_connection`, which decides whether a connection is a callback at all,
/// so this is now only a test entry point.
#[cfg(test)]
fn handle_callback_stream(
    stream: TcpStream,
    expected_state: &str,
) -> Result<CallbackParams, OAuthError> {
    let request_line = read_request_line(&stream).map_err(|e| OAuthError::Http(e.to_string()))?;
    respond_and_parse(stream, &request_line, expected_state)
}

fn respond_and_parse(
    mut stream: TcpStream,
    request_line: &str,
    expected_state: &str,
) -> Result<CallbackParams, OAuthError> {

    // Parse: "GET /callback?code=...&state=... HTTP/1.1"
    let path = request_line
        .split_whitespace()
        .nth(1)
        .unwrap_or("")
        .to_string();

    let query = path.split_once('?').map(|(_, q)| q).unwrap_or("");
    let params = parse_query(query);

    // Send a minimal HTML response before returning so the browser shows something.
    let (status_line, body) = if params.get("error").is_some() {
        (
            "HTTP/1.1 400 Bad Request",
            "<html><body><h2>Login failed.</h2><p>You may close this window.</p></body></html>",
        )
    } else {
        (
            "HTTP/1.1 200 OK",
            "<html><body><h2>Login successful.</h2><p>You may close this window and return to Arene Docking.</p></body></html>",
        )
    };
    let response = format!(
        "{status_line}\r\nContent-Type: text/html\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",
        body.len()
    );
    let _ = stream.write_all(response.as_bytes());
    drop(stream);

    if let Some(err) = params.get("error") {
        let desc = params.get("error_description").cloned().unwrap_or_default();
        return Err(OAuthError::IdpError(format!("{err}: {desc}")));
    }

    let code = params
        .get("code")
        .cloned()
        .ok_or_else(|| OAuthError::Http("No code in callback".into()))?;
    let got_state = params
        .get("state")
        .cloned()
        .ok_or_else(|| OAuthError::Http("No state in callback".into()))?;

    if got_state != expected_state {
        return Err(OAuthError::StateMismatch {
            expected: expected_state.to_string(),
            got: got_state,
        });
    }

    Ok(CallbackParams { code, state: got_state })
}

pub(crate) fn parse_query(query: &str) -> std::collections::HashMap<String, String> {
    query
        .split('&')
        .filter_map(|pair| {
            let mut parts = pair.splitn(2, '=');
            let key = parts.next()?.to_string();
            let val = parts.next().unwrap_or("").to_string();
            Some((percent_decode(&key), percent_decode(&val)))
        })
        .collect()
}

pub(crate) fn percent_decode(s: &str) -> String {
    let mut result = String::with_capacity(s.len());
    let mut chars = s.chars().peekable();
    while let Some(c) = chars.next() {
        if c == '%' {
            let h1 = chars.next().unwrap_or('0');
            let h2 = chars.next().unwrap_or('0');
            if let Ok(b) = u8::from_str_radix(&format!("{h1}{h2}"), 16) {
                result.push(b as char);
            }
        } else if c == '+' {
            result.push(' ');
        } else {
            result.push(c);
        }
    }
    result
}

// ── Token exchange ────────────────────────────────────────────────────────────

/// Parameters needed to exchange an authorization code for tokens.
pub struct TokenExchangeParams<'a> {
    pub token_endpoint: &'a str,
    pub client_id: &'a str,
    /// May be empty for PKCE public clients.
    pub client_secret: &'a str,
    pub redirect_uri: &'a str,
    pub code: &'a str,
    pub code_verifier: &'a str,
}

/// Exchange an authorization code for an OIDC `id_token` (and optionally
/// `access_token`). Returns the raw `id_token` JWT string.
pub fn exchange_code_for_id_token(params: &TokenExchangeParams<'_>) -> Result<String, OAuthError> {
    let mut body = format!(
        "grant_type=authorization_code&code={}&redirect_uri={}&client_id={}&code_verifier={}",
        url_encode(params.code),
        url_encode(params.redirect_uri),
        url_encode(params.client_id),
        url_encode(params.code_verifier),
    );
    if !params.client_secret.is_empty() {
        body.push_str(&format!("&client_secret={}", url_encode(params.client_secret)));
    }

    let response = ureq::post(params.token_endpoint)
        .timeout(IDP_HTTP_TIMEOUT)
        .set("Content-Type", "application/x-www-form-urlencoded")
        .set("Accept", "application/json")
        .send_string(&body)
        .map_err(|e| OAuthError::Http(e.to_string()))?;

    let json: serde_json::Value = response
        .into_json()
        .map_err(|e| OAuthError::Json(e.to_string()))?;

    if let Some(err) = json.get("error").and_then(|v| v.as_str()) {
        let desc = json
            .get("error_description")
            .and_then(|v| v.as_str())
            .unwrap_or("");
        return Err(OAuthError::IdpError(format!("{err}: {desc}")));
    }

    json.get("id_token")
        .and_then(|v| v.as_str())
        .map(|s| s.to_string())
        .ok_or_else(|| OAuthError::Json("No id_token in token response".into()))
}

pub(crate) fn url_encode(s: &str) -> String {
    s.chars()
        .flat_map(|c| {
            if c.is_ascii_alphanumeric() || matches!(c, '-' | '_' | '.' | '~') {
                vec![c]
            } else {
                format!("%{:02X}", c as u32).chars().collect::<Vec<_>>()
            }
        })
        .collect()
}

// ── Authorization URL builder ─────────────────────────────────────────────────

/// Build the IdP authorization URL from discovered metadata + our PKCE params.
pub struct AuthUrlParams<'a> {
    pub authorization_endpoint: &'a str,
    pub client_id: &'a str,
    pub redirect_uri: &'a str,
    pub scope: &'a str,
    pub pkce: &'a PkceParams,
}

pub fn build_auth_url(p: &AuthUrlParams<'_>) -> String {
    format!(
        "{}?response_type=code&client_id={}&redirect_uri={}&scope={}&state={}&nonce={}&code_challenge={}&code_challenge_method=S256",
        p.authorization_endpoint,
        url_encode(p.client_id),
        url_encode(p.redirect_uri),
        url_encode(p.scope),
        url_encode(&p.pkce.state),
        url_encode(&p.pkce.nonce),
        url_encode(&p.pkce.code_challenge),
    )
}

// ── OIDC discovery ────────────────────────────────────────────────────────────

/// Minimal fields from an OIDC discovery document that the desktop needs.
#[derive(Debug, Clone)]
pub struct OidcEndpoints {
    pub authorization_endpoint: String,
    pub token_endpoint: String,
}

/// Fetch the OIDC discovery document at `<issuer>/.well-known/openid-configuration`
/// and extract the authorization + token endpoints.
pub fn discover_oidc_endpoints(server_metadata_url: &str) -> Result<OidcEndpoints, OAuthError> {
    let resp = ureq::get(server_metadata_url)
        .timeout(IDP_HTTP_TIMEOUT)
        .set("Accept", "application/json")
        .call()
        .map_err(|e| OAuthError::Http(e.to_string()))?;

    let json: serde_json::Value = resp
        .into_json()
        .map_err(|e| OAuthError::Json(e.to_string()))?;

    let authorization_endpoint = json
        .get("authorization_endpoint")
        .and_then(|v| v.as_str())
        .ok_or_else(|| OAuthError::Json("No authorization_endpoint in discovery document".into()))?
        .to_string();

    let token_endpoint = json
        .get("token_endpoint")
        .and_then(|v| v.as_str())
        .ok_or_else(|| OAuthError::Json("No token_endpoint in discovery document".into()))?
        .to_string();

    Ok(OidcEndpoints { authorization_endpoint, token_endpoint })
}

// ── Async-friendly entry point ────────────────────────────────────────────────

/// Everything the caller needs after a successful desktop OAuth round-trip.
pub struct DesktopAuthResult {
    pub id_token: String,
    pub nonce: String,
    pub provider: String,
}

/// Run a complete desktop OAuth flow for one provider, returning the `id_token`
/// and `nonce` on success.
///
/// * `server_metadata_url` — the IdP's `/.well-known/openid-configuration` URL.
/// * `client_id` / `client_secret` — OAuth app credentials (secret may be empty
///   for public clients using PKCE only).
/// * `provider` — provider name string for logging / API handoff.
///
/// This function blocks the calling thread. Call it from a background thread.
pub fn run_desktop_oauth(
    server_metadata_url: &str,
    client_id: &str,
    client_secret: &str,
    provider: &str,
    open_browser: impl Fn(&str) -> Result<(), String>,
    timeout: Duration,
    tx: mpsc::Sender<Result<DesktopAuthResult, OAuthError>>,
) {
    reset_oauth_cancel();
    let endpoints = match discover_oidc_endpoints(server_metadata_url) {
        Ok(e) => e,
        Err(e) => {
            let _ = tx.send(Err(e));
            return;
        }
    };

    let pkce = new_pkce_params();
    let (listener, port) = match bind_loopback() {
        Ok(pair) => pair,
        Err(e) => {
            let _ = tx.send(Err(e));
            return;
        }
    };
    let redirect_uri = loopback_redirect_uri(port);

    let auth_url = build_auth_url(&AuthUrlParams {
        authorization_endpoint: &endpoints.authorization_endpoint,
        client_id,
        redirect_uri: &redirect_uri,
        scope: "openid email profile",
        pkce: &pkce,
    });

    if let Err(e) = open_browser(&auth_url) {
        let _ = tx.send(Err(OAuthError::Http(format!("Could not open browser: {e}"))));
        return;
    }

    let callback = match wait_for_callback(listener, &pkce.state, timeout) {
        Ok(c) => c,
        Err(e) => {
            let _ = tx.send(Err(e));
            return;
        }
    };

    let id_token = match exchange_code_for_id_token(&TokenExchangeParams {
        token_endpoint: &endpoints.token_endpoint,
        client_id,
        client_secret,
        redirect_uri: &redirect_uri,
        code: &callback.code,
        code_verifier: &pkce.code_verifier,
    }) {
        Ok(t) => t,
        Err(e) => {
            let _ = tx.send(Err(e));
            return;
        }
    };

    let _ = tx.send(Ok(DesktopAuthResult {
        id_token,
        nonce: pkce.nonce,
        provider: provider.to_string(),
    }));
}

// ── Unit tests ────────────────────────────────────────────────────────────────

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;

    // ── PKCE generation ───────────────────────────────────────────────────────

    #[test]
    fn pkce_code_verifier_is_url_safe_base64() {
        let params = new_pkce_params();
        assert!(
            params.code_verifier.chars().all(|c| c.is_ascii_alphanumeric()
                || matches!(c, '-' | '_' | '.')),
            "code_verifier must contain only URL-safe base64 characters"
        );
    }

    #[test]
    fn pkce_code_challenge_is_sha256_of_verifier() {
        let params = new_pkce_params();
        let digest = Sha256::digest(params.code_verifier.as_bytes());
        let expected = URL_SAFE_NO_PAD.encode(digest);
        assert_eq!(params.code_challenge, expected);
    }

    #[test]
    fn pkce_state_and_nonce_are_distinct_and_non_empty() {
        let params = new_pkce_params();
        assert!(!params.state.is_empty());
        assert!(!params.nonce.is_empty());
        assert_ne!(params.state, params.nonce, "state and nonce must be independent random values");
    }

    #[test]
    fn pkce_params_are_unique_per_call() {
        let a = new_pkce_params();
        let b = new_pkce_params();
        assert_ne!(a.code_verifier, b.code_verifier);
        assert_ne!(a.state, b.state);
        assert_ne!(a.nonce, b.nonce);
    }

    #[test]
    fn pkce_verifier_length_is_86_chars() {
        // 64 random bytes base64url-encoded (no padding) = 86 chars.
        let params = new_pkce_params();
        assert_eq!(
            params.code_verifier.len(),
            86,
            "Expected 64 bytes → 86 base64url chars (RFC 7636)"
        );
    }

    // ── loopback_redirect_uri ─────────────────────────────────────────────────

    #[test]
    fn loopback_redirect_uri_includes_port_and_callback_path() {
        let uri = loopback_redirect_uri(DESKTOP_OAUTH_LOOPBACK_PORT);
        assert_eq!(uri, "http://127.0.0.1:57892/callback");
    }

    #[test]
    fn desktop_loopback_redirect_uri_is_fixed_for_google_console() {
        assert_eq!(
            desktop_loopback_redirect_uri(),
            "http://127.0.0.1:57892/callback"
        );
    }

    #[test]
    fn loopback_redirect_uri_port_zero_roundtrip() {
        // Any port produces a valid URI.
        let uri = loopback_redirect_uri(0);
        assert!(uri.starts_with("http://127.0.0.1:"));
        assert!(uri.ends_with("/callback"));
    }

    // ── bind_loopback ─────────────────────────────────────────────────────────

    #[test]
    fn bind_loopback_returns_valid_listener_and_port() {
        let (listener, port) = bind_loopback().expect("bind_loopback should succeed");
        assert_eq!(port, DESKTOP_OAUTH_LOOPBACK_PORT);
        let addr = listener.local_addr().unwrap();
        assert_eq!(addr.port(), DESKTOP_OAUTH_LOOPBACK_PORT);
        assert_eq!(addr.ip().to_string(), "127.0.0.1");
    }

    // ── parse_query ───────────────────────────────────────────────────────────

    #[test]
    fn parse_query_extracts_code_and_state() {
        let map = parse_query("code=abc123&state=xyz456");
        assert_eq!(map.get("code").map(|s| s.as_str()), Some("abc123"));
        assert_eq!(map.get("state").map(|s| s.as_str()), Some("xyz456"));
    }

    #[test]
    fn parse_query_handles_empty_string() {
        // split('&') on "" yields one empty element, so the map has one empty-key entry.
        // No meaningful query params are extracted from an empty string.
        let map = parse_query("");
        // Either empty or containing only the empty-key artifact is acceptable;
        // what matters is that no real key like "code" or "state" is produced.
        assert!(!map.contains_key("code"));
        assert!(!map.contains_key("state"));
    }

    #[test]
    fn parse_query_handles_single_pair() {
        let map = parse_query("key=value");
        assert_eq!(map.get("key").map(|s| s.as_str()), Some("value"));
    }

    #[test]
    fn parse_query_handles_idp_error_param() {
        let map = parse_query("error=access_denied&error_description=User+denied+access");
        assert_eq!(map.get("error").map(|s| s.as_str()), Some("access_denied"));
        assert_eq!(
            map.get("error_description").map(|s| s.as_str()),
            Some("User denied access")
        );
    }

    #[test]
    fn parse_query_percent_decodes_values() {
        // e.g. state can contain encoded chars.
        let map = parse_query("state=hello%20world&code=abc%2Bdef");
        assert_eq!(map.get("state").map(|s| s.as_str()), Some("hello world"));
        assert_eq!(map.get("code").map(|s| s.as_str()), Some("abc+def"));
    }

    // ── percent_decode ────────────────────────────────────────────────────────

    #[test]
    fn percent_decode_plain_ascii_unchanged() {
        assert_eq!(percent_decode("hello"), "hello");
    }

    #[test]
    fn percent_decode_space_encoded_as_percent() {
        assert_eq!(percent_decode("hello%20world"), "hello world");
    }

    #[test]
    fn percent_decode_plus_becomes_space() {
        assert_eq!(percent_decode("hello+world"), "hello world");
    }

    #[test]
    fn percent_decode_empty_string() {
        assert_eq!(percent_decode(""), "");
    }

    // ── url_encode ────────────────────────────────────────────────────────────

    #[test]
    fn url_encode_leaves_unreserved_chars_unchanged() {
        let input = "abcABC123-_.~";
        assert_eq!(url_encode(input), input);
    }

    #[test]
    fn url_encode_encodes_space() {
        assert_eq!(url_encode(" "), "%20");
    }

    #[test]
    fn url_encode_encodes_slash() {
        assert_eq!(url_encode("/"), "%2F");
    }

    #[test]
    fn url_encode_encodes_at_sign() {
        assert_eq!(url_encode("@"), "%40");
    }

    #[test]
    fn url_encode_roundtrip_with_percent_decode() {
        let original = "hello world / path?key=value&other=1";
        let encoded = url_encode(original);
        let decoded = percent_decode(&encoded);
        assert_eq!(decoded, original);
    }

    // ── build_auth_url ────────────────────────────────────────────────────────

    #[test]
    fn build_auth_url_contains_required_params() {
        let pkce = new_pkce_params();
        let url = build_auth_url(&AuthUrlParams {
            authorization_endpoint: "https://accounts.google.com/o/oauth2/v2/auth",
            client_id: "my-client-id",
            redirect_uri: "http://127.0.0.1:9876/callback",
            scope: "openid email profile",
            pkce: &pkce,
        });

        assert!(url.contains("response_type=code"), "Missing response_type=code");
        assert!(url.contains("code_challenge_method=S256"), "Missing S256");
        assert!(url.contains(&url_encode(&pkce.code_challenge)), "Missing code_challenge");
        assert!(url.contains(&url_encode(&pkce.state)), "Missing state");
        assert!(url.contains(&url_encode(&pkce.nonce)), "Missing nonce");
        assert!(url.starts_with("https://accounts.google.com"), "Wrong base URL");
    }

    #[test]
    fn build_auth_url_encodes_client_id() {
        let pkce = new_pkce_params();
        let url = build_auth_url(&AuthUrlParams {
            authorization_endpoint: "https://idp.example.com/auth",
            client_id: "client id with spaces",
            redirect_uri: "http://127.0.0.1:1234/callback",
            scope: "openid",
            pkce: &pkce,
        });
        assert!(url.contains("client_id=client%20id%20with%20spaces"));
    }

    // ── handle_callback_stream: state mismatch ────────────────────────────────

    #[test]
    fn handle_callback_stream_state_mismatch_returns_error() {
        // Create a mock TCP stream by binding and connecting.
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let sender = std::thread::spawn(move || {
            let mut stream =
                std::net::TcpStream::connect(format!("127.0.0.1:{port}")).unwrap();
            stream
                .write_all(b"GET /callback?code=abc&state=WRONG HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
                .unwrap();
        });
        let (stream, _) = listener.accept().unwrap();
        let _ = sender.join();

        let result = handle_callback_stream(stream, "EXPECTED");
        assert!(
            matches!(result, Err(OAuthError::StateMismatch { .. })),
            "Expected StateMismatch, got: {result:?}"
        );
    }

    #[test]
    fn a_stray_callback_with_a_code_but_no_state_does_not_end_sign_in() {
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let sender = std::thread::spawn(move || {
            let mut stream =
                std::net::TcpStream::connect(format!("127.0.0.1:{port}")).unwrap();
            stream
                .write_all(b"GET /callback?code=x HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
                .unwrap();
        });
        let (stream, _) = listener.accept().unwrap();
        let _ = sender.join();

        assert!(matches!(
            handle_connection(stream, "EXPECTED"),
            ConnectionOutcome::Ignored
        ));
    }

    #[test]
    fn handle_callback_stream_idp_error_is_returned() {
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let sender = std::thread::spawn(move || {
            let mut stream =
                std::net::TcpStream::connect(format!("127.0.0.1:{port}")).unwrap();
            stream
                .write_all(b"GET /callback?error=access_denied&error_description=Denied HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
                .unwrap();
        });
        let (stream, _) = listener.accept().unwrap();
        let _ = sender.join();

        let result = handle_callback_stream(stream, "any-state");
        assert!(
            matches!(result, Err(OAuthError::IdpError(_))),
            "Expected IdpError, got: {result:?}"
        );
    }

    #[test]
    fn handle_callback_stream_valid_code_and_state() {
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let expected_state = "my-state-abc";
        let sender = std::thread::spawn(move || {
            let mut stream =
                std::net::TcpStream::connect(format!("127.0.0.1:{port}")).unwrap();
            stream
                .write_all(
                    format!(
                        "GET /callback?code=AUTH_CODE_123&state={expected_state} HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n"
                    )
                    .as_bytes(),
                )
                .unwrap();
        });
        let (stream, _) = listener.accept().unwrap();
        let _ = sender.join();

        let result = handle_callback_stream(stream, expected_state).unwrap();
        assert_eq!(result.code, "AUTH_CODE_123");
        assert_eq!(result.state, expected_state);
    }

    #[test]
    fn wait_for_callback_returns_cancelled_when_cancel_flag_set() {
        reset_oauth_cancel();
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        listener.set_nonblocking(true).unwrap();
        request_oauth_cancel();
        let result = wait_for_callback(listener, "state", Duration::from_secs(5));
        assert!(matches!(result, Err(OAuthError::Cancelled)));
        reset_oauth_cancel();
    }

    // ── OAuthError Display ────────────────────────────────────────────────────

    #[test]
    fn oauth_error_display_messages_are_human_readable() {
        let cases: Vec<(&str, OAuthError)> = vec![
            ("No loopback port", OAuthError::NoPortAvailable),
            ("timed out", OAuthError::Timeout),
            ("cancelled", OAuthError::Cancelled),
            (
                "CSRF",
                OAuthError::StateMismatch {
                    expected: "a".into(),
                    got: "b".into(),
                },
            ),
            ("Identity provider", OAuthError::IdpError("access_denied".into())),
            ("HTTP error", OAuthError::Http("connection refused".into())),
            ("Unexpected response", OAuthError::Json("missing field".into())),
        ];
        for (expected_substr, err) in cases {
            let msg = format!("{err}");
            assert!(
                msg.contains(expected_substr)
                    || msg.to_lowercase().contains(&expected_substr.to_lowercase()),
                "Error message {msg:?} should contain {expected_substr:?}"
            );
        }
    }

    // ── 12#4: only a plausible callback ends the wait ─────────────────────────

    fn send_request(port: u16, raw: &[u8]) -> std::thread::JoinHandle<()> {
        let raw = raw.to_vec();
        std::thread::spawn(move || {
            if let Ok(mut stream) = std::net::TcpStream::connect(format!("127.0.0.1:{port}")) {
                let _ = stream.write_all(&raw);
                let mut sink = Vec::new();
                let _ = std::io::Read::read_to_end(&mut stream, &mut sink);
            }
        })
    }

    #[test]
    fn is_callback_request_accepts_only_get_callback() {
        assert!(is_callback_request("GET /callback?code=a&state=b HTTP/1.1"));
        assert!(is_callback_request("GET /callback HTTP/1.1"));
        assert!(is_callback_request("get /callback/?code=a HTTP/1.1"));
        assert!(!is_callback_request("GET /x HTTP/1.1"));
        assert!(!is_callback_request("GET / HTTP/1.1"));
        assert!(!is_callback_request("POST /callback?code=a HTTP/1.1"));
        assert!(!is_callback_request("GET /callback-other?code=a HTTP/1.1"));
        assert!(!is_callback_request(""));
    }

    /// The finding's first case: a page doing fetch('http://127.0.0.1:<port>/x')
    /// used to end sign-in with "no code", after which the listener was dropped
    /// and the real redirect got connection refused.
    #[test]
    fn a_stray_request_does_not_end_sign_in() {
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();

        let stray = send_request(port, b"GET /x HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n");
        let real = {
            let handle = std::thread::spawn(move || {
                std::thread::sleep(Duration::from_millis(400));
                let mut stream =
                    std::net::TcpStream::connect(format!("127.0.0.1:{port}")).unwrap();
                stream
                    .write_all(
                        b"GET /callback?code=THE_CODE&state=EXPECTED HTTP/1.1\r\nHost: x\r\n\r\n",
                    )
                    .unwrap();
            });
            handle
        };

        let result = wait_for_callback(listener, "EXPECTED", Duration::from_secs(20));
        let _ = stray.join();
        let _ = real.join();

        let params = result.expect("the real redirect must still be accepted");
        assert_eq!(params.code, "THE_CODE");
    }

    /// A page that guesses the port and the path must not be able to stop a
    /// login either: a mismatched state is not our redirect.
    #[test]
    fn a_wrong_state_callback_does_not_end_sign_in() {
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();

        let bogus = send_request(
            port,
            b"GET /callback?code=X&state=WRONG HTTP/1.1\r\nHost: x\r\n\r\n",
        );
        let real = std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(400));
            let mut stream = std::net::TcpStream::connect(format!("127.0.0.1:{port}")).unwrap();
            stream
                .write_all(b"GET /callback?code=GOOD&state=EXPECTED HTTP/1.1\r\nHost: x\r\n\r\n")
                .unwrap();
        });

        let result = wait_for_callback(listener, "EXPECTED", Duration::from_secs(20));
        let _ = bogus.join();
        let _ = real.join();

        assert_eq!(result.expect("sign-in must survive a bogus state").code, "GOOD");
    }

    /// A genuine IdP error still ends the wait: it is a real answer.
    #[test]
    fn an_idp_error_still_ends_the_wait() {
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let sender = send_request(
            port,
            b"GET /callback?error=access_denied&error_description=no HTTP/1.1\r\nHost: x\r\n\r\n",
        );
        let result = wait_for_callback(listener, "EXPECTED", Duration::from_secs(20));
        let _ = sender.join();
        assert!(
            matches!(result, Err(OAuthError::IdpError(_))),
            "expected IdpError, got {result:?}"
        );
    }

    /// The finding's second case: an accepted socket that sends nothing used to
    /// block `read_line` forever, hanging the IPC call waiting on sign-in. The
    /// read timeout bounds it, so the wait ends on its own deadline instead.
    /// Takes about as long as REQUEST_READ_TIMEOUT by design.
    #[test]
    fn a_silent_connection_cannot_hang_the_wait() {
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let idle = std::thread::spawn(move || {
            let stream = std::net::TcpStream::connect(format!("127.0.0.1:{port}")).unwrap();
            std::thread::sleep(REQUEST_READ_TIMEOUT + Duration::from_secs(3));
            drop(stream);
        });

        let started = std::time::Instant::now();
        let result = wait_for_callback(listener, "EXPECTED", Duration::from_secs(8));
        let elapsed = started.elapsed();
        let _ = idle.join();

        assert!(
            matches!(result, Err(OAuthError::Timeout)),
            "expected the wait's own Timeout, got {result:?}"
        );
        assert!(
            elapsed < Duration::from_secs(30),
            "the wait must end on its deadline, not hang: took {elapsed:?}"
        );
    }
}
