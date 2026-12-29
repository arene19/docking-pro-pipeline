//! Local WSL runtime: start, watch and stop the API in Arene's own WSL distro.
//!
//! Plan step 4 of `docs/INSTALL_ROUTE_B_PLAN.md`. The installer (step 5) imports
//! a distro named `AreneDocking-<version>`, points it at a Windows data folder
//! and writes [`INSTALL_FILE`] beside the exe. When that file is there, this app
//! owns the API: no Docker, no compose, no `open.bat`.
//!
//! Three rules shape everything below.
//!
//! * **Nothing may hang.** Every `wsl.exe` call has a deadline. The `wsl.exe`
//!   that ships inside Windows stops at a "press any key to install" prompt when
//!   WSL is missing, so even `--list` can block on a PC that has never had WSL.
//! * **Every failure is a catalogue code** ([`crate::errors`]), with what
//!   actually happened in `launch.log` under the reference the window shows.
//! * **Only our own distros are ever stopped**, and only by exact name out of
//!   `wsl --list`. See [`is_owned_distro`].
//!
//! The decisions are in [`start`] and take a [`Host`], so each path (WSL off,
//! port taken, stale distro, API that dies) is tested without a WSL to break.

use std::fs::{self, File, OpenOptions};
use std::io::{ErrorKind, Read, Write};
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::mpsc;
use std::thread;
use std::time::{Duration, Instant};

#[cfg(windows)]
use std::os::windows::process::CommandExt;

use crate::errors::AreneError;
use crate::server_config;

/// Written by the installer beside the exe: `{"distro": "...", "data_dir": "..."}`.
///
/// Beside the exe rather than in a shared per-user place on purpose: a PC can
/// have a Docker pack and this install side by side, and a shared file would
/// silently switch the Docker pack's exe to WSL.
pub const INSTALL_FILE: &str = "arene-wsl.json";
pub const DISTRO_PREFIX: &str = "AreneDocking-";
/// The oldest `/app/VERSION` this app can drive. Not "equal to mine": code-only
/// updates (plan step 9) raise the runtime's version without touching the exe.
pub const MIN_RUNTIME_VERSION: &str = "1.0.4";
/// `serve` always listens here (compose publishes the same port).
pub const APP_URL: &str = "http://127.0.0.1:8000/app";
const API_PORT: u16 = 8000;
const SERVE: &str = "/opt/arene/bin/serve";

/// Same as open.bat: how long the API gets to answer `/health`.
const HEALTH_TIMEOUT: Duration = Duration::from_secs(90);
/// `wsl --list` answers in ~0.1 s; anything near this is a prompt or a hang.
const LIST_TIMEOUT: Duration = Duration::from_secs(20);
/// The first command in a distro may have to boot the WSL virtual machine.
const BOOT_TIMEOUT: Duration = Duration::from_secs(60);
const STOP_TIMEOUT: Duration = Duration::from_secs(25);
/// How long port 8000 gets to clear after one of our own distros is stopped.
const PORT_RELEASE: Duration = Duration::from_secs(10);
const PROBE_TIMEOUT: Duration = Duration::from_secs(2);
const LOG_ROTATE_BYTES: u64 = 512 * 1024;

// ------------------------------------------------------------ the install ----

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct WslInstall {
    pub distro: String,
    pub data_dir: PathBuf,
}

/// Is this name one of ours to stop? `AreneDocking-` followed by a version.
///
/// Requiring the digit is what keeps a hand-made `AreneDocking-test`, or a
/// lab's own distro that happens to share the prefix, out of reach.
pub fn is_owned_distro(name: &str) -> bool {
    name.strip_prefix(DISTRO_PREFIX).is_some_and(|rest| {
        rest.starts_with(|c: char| c.is_ascii_digit())
            && rest
                .chars()
                .all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '-' | '_'))
    })
}

/// Read [`INSTALL_FILE`] from `dir`. `None` when there is no such file, which is
/// every Docker, thin-client and Linux install. A file that is there and wrong
/// is an error, never a quiet fall back to Docker.
pub fn read_install(dir: &Path) -> Option<Result<WslInstall, String>> {
    let path = dir.join(INSTALL_FILE);
    match fs::read_to_string(&path) {
        Ok(text) => Some(parse_install(&text).map_err(|e| format!("{INSTALL_FILE}: {e}"))),
        Err(e) if e.kind() == ErrorKind::NotFound => None,
        Err(e) => Some(Err(format!("{INSTALL_FILE} could not be read: {e}"))),
    }
}

fn parse_install(text: &str) -> Result<WslInstall, String> {
    #[derive(serde::Deserialize)]
    struct Raw {
        distro: String,
        data_dir: String,
    }
    let raw: Raw = serde_json::from_str(text.trim_start_matches('\u{feff}'))
        .map_err(|e| format!("not valid: {e}"))?;
    let distro = raw.distro.trim().to_string();
    if !is_owned_distro(&distro) {
        return Err(format!("'{distro}' is not an {DISTRO_PREFIX}<version> distribution"));
    }
    let data_dir = PathBuf::from(raw.data_dir.trim());
    if !data_dir.is_absolute() {
        return Err(format!("data_dir '{}' is not a full path", data_dir.display()));
    }
    Ok(WslInstall { distro, data_dir })
}

/// `1.0.4` -> `[1, 0, 4]`; anything after the numbers (`-dev`) is ignored.
fn parse_version(text: &str) -> Option<Vec<u32>> {
    let numbers = text.trim().split(['-', '+']).next()?;
    numbers.split('.').map(|part| part.parse().ok()).collect()
}

fn runtime_is_stale(found: &str) -> bool {
    match (parse_version(found), parse_version(MIN_RUNTIME_VERSION)) {
        (Some(found), Some(min)) => found < min,
        // A runtime that cannot say what it is was not built by us.
        _ => true,
    }
}

// --------------------------------------------------------------- the host ----

/// What one `wsl.exe` call did.
#[derive(Debug, Clone, Default)]
pub struct CmdOutput {
    /// `None` when it was killed at its deadline.
    pub code: Option<i32>,
    pub stdout: String,
    pub stderr: String,
}

impl CmdOutput {
    fn ok(&self) -> bool {
        self.code == Some(0)
    }

    fn all(&self) -> String {
        let text = format!("{}\n{}", self.stdout.trim(), self.stderr.trim());
        text.trim().to_string()
    }

    fn describe(&self) -> String {
        let how = match self.code {
            Some(code) => format!("exit {code}"),
            None => "no answer before the deadline".to_string(),
        };
        format!("{how}: {}", self.all().replace(['\r', '\n'], " "))
    }
}

/// `wsl.exe` itself would not start.
#[derive(Debug, Clone)]
pub struct LaunchError {
    pub kind: ErrorKind,
    pub os_code: Option<i32>,
    pub text: String,
}

impl From<std::io::Error> for LaunchError {
    fn from(e: std::io::Error) -> Self {
        LaunchError { kind: e.kind(), os_code: e.raw_os_error(), text: e.to_string() }
    }
}

/// What is answering on port 8000.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum PortState {
    Free,
    /// `/health` is 2xx and says it is Arene Docking.
    Arene,
    /// 503: an Arene API that is up and refuses to serve (a missing setting).
    Refusing(String),
    /// Something else, or something that does not speak HTTP.
    Other(String),
}

/// A running `serve`.
pub trait ServeChild: Send {
    /// `Some(description)` once the launcher has exited.
    fn exited(&mut self) -> Option<String>;
}

/// Everything [`start`] needs from the outside world.
pub trait Host {
    fn wsl(&self, args: &[&str], timeout: Duration) -> Result<CmdOutput, LaunchError>;
    fn spawn_serve(&self, distro: &str) -> Result<Box<dyn ServeChild>, LaunchError>;
    /// What the current `serve` has written so far.
    fn serve_output(&self) -> String;
    fn port(&self) -> PortState;
    /// Best effort: the program listening on port 8000, for the log.
    fn port_owner(&self) -> Option<String>;
    fn log(&self, line: &str);
    fn sleep(&self, d: Duration);
    /// Monotonic time since some fixed point.
    fn now(&self) -> Duration;
}

// ------------------------------------------------------ classifying errors ----

/// Which catalogue code a failed `wsl.exe` call means.
///
/// Matched on WSL's own symbolic names (`Wsl/Service/WSL_E_...`), which are not
/// translated; the sentences around them are.
fn code_for_wsl_failure(out: &CmdOutput) -> &'static str {
    const NOT_ON: &[&str] = &[
        "WSL_E_WSL_OPTIONAL_COMPONENT_REQUIRED",
        "WSL_E_VIRTUAL_MACHINE_PLATFORM_REQUIRED",
        "HCS_E_HYPERV_NOT_INSTALLED",
        "HCS_E_SERVICE_NOT_AVAILABLE",
        "REGDB_E_CLASSNOTREG",
        "ERROR_SERVICE_DOES_NOT_EXIST",
        // The wsl.exe inside Windows, with no WSL behind it, prints only this
        // command (in every language) and then waits for a key.
        "--install",
    ];
    const BLOCKED: &[&str] = &["ERROR_ACCESS_DISABLED_BY_POLICY"];
    const MISSING: &[&str] =
        &["WSL_E_DISTRO_NOT_FOUND", "ERROR_FILE_NOT_FOUND", "ERROR_PATH_NOT_FOUND"];
    let text = out.all();
    let has = |names: &[&str]| names.iter().any(|name| text.contains(name));
    // Denied while attaching a disk (`.../MountVhd/HCS/E_ACCESSDENIED`) is a
    // locked or misowned disk file, which is not IT's doing.
    let denied = text.contains("E_ACCESSDENIED") && !text.contains("/Mount");
    if has(BLOCKED) || denied {
        "E1021"
    } else if has(MISSING) {
        "E1022"
    } else if has(NOT_ON) {
        "E1020"
    } else {
        "E1023"
    }
}

fn launch_failure(e: &LaunchError) -> AreneError {
    // 1260 AppLocker / software restriction, 4551 WDAC, 5 plain access denied.
    let blocked = matches!(e.os_code, Some(1260) | Some(4551) | Some(5))
        || e.kind == ErrorKind::PermissionDenied;
    let code = if e.kind == ErrorKind::NotFound {
        "E1020"
    } else if blocked {
        "E1021"
    } else {
        "E1023"
    };
    AreneError::new(code, Some(format!("wsl.exe did not start: {}", e.text)))
}

fn wsl_failure(what: &str, out: &CmdOutput) -> AreneError {
    AreneError::new(code_for_wsl_failure(out), Some(format!("{what}: {}", out.describe())))
}

/// The last `E####` that `serve` itself reported, with its line.
fn code_from_serve_output(text: &str) -> Option<(String, String)> {
    text.lines().rev().find_map(|line| {
        let rest = line.trim().strip_prefix("[arene-serve] ")?;
        let code = rest.get(..5)?;
        let shaped = code.starts_with('E') && code[1..].chars().all(|c| c.is_ascii_digit());
        (shaped && rest[5..].starts_with(':')).then(|| (code.to_string(), rest.to_string()))
    })
}

fn tail(text: &str, lines: usize) -> String {
    let all: Vec<&str> = text.lines().filter(|l| !l.trim().is_empty()).collect();
    all[all.len().saturating_sub(lines)..].join(" / ")
}

// ------------------------------------------------------------------ start ----

/// Why [`start`] did not end with a running API.
#[derive(Debug)]
pub enum StartFailure {
    Coded(AreneError),
    /// The user closed the window; nothing to show.
    Cancelled,
}

impl From<AreneError> for StartFailure {
    fn from(e: AreneError) -> Self {
        StartFailure::Coded(e)
    }
}

fn list_distros(host: &dyn Host, running_only: bool) -> Result<Vec<String>, AreneError> {
    let mut args = vec!["--list", "--quiet"];
    if running_only {
        args.push("--running");
    }
    let out = host.wsl(&args, LIST_TIMEOUT).map_err(|e| launch_failure(&e))?;
    if out.ok() {
        return Ok(names(&out.stdout));
    }
    // "You have no distributions" and "none are running" are answers, not
    // failures. A real failure names itself ("Error code: Wsl/..."), in every
    // language; "none are running" does not.
    let none_running = running_only && out.code.is_some() && !out.all().contains("Wsl/");
    if out.all().contains("WSL_E_DEFAULT_DISTRO_NOT_FOUND") || none_running {
        return Ok(Vec::new());
    }
    Err(wsl_failure("wsl --list", &out))
}

fn names(stdout: &str) -> Vec<String> {
    stdout.lines().map(|l| l.trim().to_string()).filter(|l| !l.is_empty()).collect()
}

/// WSL distro names are compared without case, as WSL does.
fn contains(list: &[String], name: &str) -> bool {
    list.iter().any(|n| n.eq_ignore_ascii_case(name))
}

fn in_distro<'a>(distro: &'a str, command: &[&'a str]) -> Vec<&'a str> {
    let mut args = vec!["--distribution", distro, "--user", "root", "--exec"];
    args.extend_from_slice(command);
    args
}

/// Make sure the API is running in `install.distro` and answering on port 8000.
///
/// `owns_service` is set as soon as there is a `serve` this app is responsible
/// for, so closing the window during start-up still offers to stop it; it is
/// cleared again when a failed start cleans up after itself.
pub fn start(
    host: &dyn Host,
    install: &WslInstall,
    status: &dyn Fn(&str),
    owns_service: &AtomicBool,
    shutdown: &AtomicBool,
) -> Result<(), StartFailure> {
    let distro = install.distro.as_str();
    let cancelled = || shutdown.load(Ordering::SeqCst);

    status("Checking Windows Subsystem for Linux…");
    let installed = list_distros(host, false)?;
    if !contains(&installed, distro) {
        let others: Vec<&str> =
            installed.iter().map(String::as_str).filter(|n| is_owned_distro(n)).collect();
        let found = if others.is_empty() { "none".to_string() } else { others.join(", ") };
        let detail = format!("{distro} is not registered; Arene runtimes found: {found}");
        return Err(AreneError::new("E1022", Some(detail)).into());
    }

    // An older version left running by "Leave running" holds the port and has
    // the same data folder open. It is ours, so stopping it is safe.
    for stale in list_distros(host, true)? {
        if is_owned_distro(&stale) && !stale.eq_ignore_ascii_case(distro) {
            status("Stopping the previous version…");
            host.log(&format!("stopping {stale}, left running by another version"));
            if let Err(e) = stop(host, &stale) {
                return Err(AreneError::new("E1023", Some(format!("{stale}: {e}"))).into());
            }
        }
    }
    if cancelled() {
        return Err(StartFailure::Cancelled);
    }

    status("Starting the science runtime…");
    let version = host
        .wsl(&in_distro(distro, &["/bin/cat", "/app/VERSION"]), BOOT_TIMEOUT)
        .map_err(|e| launch_failure(&e))?;
    if !version.ok() {
        return Err(wsl_failure(&format!("reading the version of {distro}"), &version).into());
    }
    let version = version.stdout.trim().to_string();
    if runtime_is_stale(&version) {
        let detail =
            format!("{distro} holds runtime '{version}'; this app needs {MIN_RUNTIME_VERSION} or later");
        return Err(AreneError::new("E1026", Some(detail)).into());
    }
    if cancelled() {
        return Err(StartFailure::Cancelled);
    }

    let already_serving = host
        .wsl(&in_distro(distro, &[SERVE, "--status"]), BOOT_TIMEOUT)
        .map_err(|e| launch_failure(&e))?
        .ok();
    // The checks above can take seconds. Until serve is started nothing is
    // marked as ours, so a window closed by now quit without being asked.
    if cancelled() {
        return Err(StartFailure::Cancelled);
    }
    let mut child = None;
    if already_serving {
        host.log(&format!("{distro} is already serving; attaching to it"));
        owns_service.store(true, Ordering::SeqCst);
    } else {
        // Whatever answers on the port now is not our serve, even if it is an
        // Arene Docking: the Docker route's API may have the same data folder
        // open, and two APIs over one database is not a state to attach to.
        wait_for_free_port(host, shutdown)?;
        status("Starting Arene Docking…");
        child = Some(host.spawn_serve(distro).map_err(|e| launch_failure(&e))?);
        owns_service.store(true, Ordering::SeqCst);
        host.log(&format!("started serve in {distro} (runtime {version})"));
    }

    let mut may_be_working = false;
    let result = wait_for_health(host, distro, child, status, shutdown, &mut may_be_working);
    // Clean up only what this call started and what is certainly no use. One
    // that was already there can be hours into a job; one that is slow, or
    // healthy but unreachable, is what "Try again" should find and attach to.
    // Both stay marked as ours, so closing the window offers to stop them.
    // A cancelled start is left alone: the quit dialog has already asked.
    if matches!(result, Err(StartFailure::Coded(_))) && !already_serving && !may_be_working {
        match stop(host, distro) {
            Ok(()) => owns_service.store(false, Ordering::SeqCst),
            Err(e) => host.log(&format!("could not stop {distro} after the failure: {e}")),
        }
    }
    result
}

fn wait_for_free_port(host: &dyn Host, shutdown: &AtomicBool) -> Result<(), StartFailure> {
    let deadline = host.now() + PORT_RELEASE;
    loop {
        // Before the verdict, not after: looking takes about two seconds.
        let state = host.port();
        if shutdown.load(Ordering::SeqCst) {
            return Err(StartFailure::Cancelled);
        }
        if state == PortState::Free {
            return Ok(());
        }
        if host.now() >= deadline {
            return Err(port_taken(host, &state).into());
        }
        host.sleep(Duration::from_millis(500));
    }
}

fn port_taken(host: &dyn Host, state: &PortState) -> AreneError {
    let what = match state {
        PortState::Arene | PortState::Refusing(_) => {
            "another Arene Docking, not started by this app (a Docker install?)".to_string()
        }
        PortState::Other(what) => what.clone(),
        PortState::Free => "nothing by the time it was looked at".to_string(),
    };
    let owner = host.port_owner().unwrap_or_else(|| "an unknown program".to_string());
    AreneError::new("E1009", Some(format!("port {API_PORT} is held by {owner}; answering: {what}")))
}

/// `may_be_working` is set when the failure does not mean the API is broken.
fn wait_for_health(
    host: &dyn Host,
    distro: &str,
    mut child: Option<Box<dyn ServeChild>>,
    status: &dyn Fn(&str),
    shutdown: &AtomicBool,
    may_be_working: &mut bool,
) -> Result<(), StartFailure> {
    let started = host.now();
    let limit = HEALTH_TIMEOUT.as_secs();
    let mut last;
    loop {
        if shutdown.load(Ordering::SeqCst) {
            return Err(StartFailure::Cancelled);
        }
        // Look at the launcher before the port: once serve has gone, whatever
        // answers on 8000 is somebody else.
        if let Some(how) = child.as_mut().and_then(|c| c.exited()) {
            let output = host.serve_output();
            if let Some((code, line)) = code_from_serve_output(&output) {
                return Err(AreneError::new(&code, Some(line)).into());
            }
            // wsl.exe writes its own failures into the same stream.
            let as_output = CmdOutput { code: Some(1), stdout: output.clone(), stderr: String::new() };
            let detail = format!("serve ended ({how}): {}", tail(&output, 6));
            return Err(AreneError::new(code_for_wsl_failure(&as_output), Some(detail)).into());
        }
        last = host.port();
        match &last {
            PortState::Arene => return Ok(()),
            // Will not clear by waiting: a setting is missing.
            PortState::Refusing(why) => {
                let detail = format!("the API is up but refuses requests: {why}");
                return Err(AreneError::new("E1011", Some(detail)).into());
            }
            PortState::Free | PortState::Other(_) => {}
        }
        let waited = host.now().saturating_sub(started);
        if waited >= HEALTH_TIMEOUT {
            break;
        }
        status(&format!("Waiting for Arene Docking to be ready… ({}s / {limit}s)", waited.as_secs()));
        host.sleep(Duration::from_secs(1));
    }

    *may_be_working = true;
    // Is it the API that is not up, or Windows that cannot reach it? Only
    // asking from inside tells them apart, and the two need different people.
    const INSIDE: &str = "import sys,urllib.request as u;\
        sys.exit(0 if u.urlopen('http://127.0.0.1:8000/health',timeout=5).status==200 else 1)";
    let inside = host.wsl(&in_distro(distro, &["/opt/venv/bin/python", "-c", INSIDE]), LIST_TIMEOUT);
    if matches!(&inside, Ok(out) if out.ok()) {
        if let PortState::Other(_) = last {
            return Err(port_taken(host, &last).into());
        }
        let detail = format!("healthy inside {distro}, unreachable from Windows ({last:?})");
        return Err(AreneError::new("E1025", Some(detail)).into());
    }
    let detail = format!("no /health after {limit}s ({last:?}): {}", tail(&host.serve_output(), 6));
    Err(AreneError::new("E1011", Some(detail)).into())
}

// ------------------------------------------------------------------- stop ----

/// Stop the API and then the distro. Does nothing when it is not running.
///
/// `serve --stop` first, because it gives the API the same warning
/// `docker compose stop` does; `--terminate` alone would cut a write off.
pub fn stop(host: &dyn Host, distro: &str) -> Result<(), String> {
    if !is_owned_distro(distro) {
        return Err(format!("{distro} is not one of ours"));
    }
    let running = |host: &dyn Host| list_distros(host, true).map_err(|e| e.log_message());
    if !contains(&running(host)?, distro) {
        return Ok(());
    }
    match host.wsl(&in_distro(distro, &[SERVE, "--stop"]), STOP_TIMEOUT) {
        Ok(out) if out.ok() => {}
        // Terminating is the backstop, so this is worth a line and no more.
        Ok(out) => host.log(&format!("serve --stop in {distro}: {}", out.describe())),
        Err(e) => host.log(&format!("serve --stop in {distro}: {}", e.text)),
    }
    match host.wsl(&["--terminate", distro], STOP_TIMEOUT) {
        Ok(out) if out.ok() => {}
        Ok(out) => host.log(&format!("wsl --terminate {distro}: {}", out.describe())),
        Err(e) => host.log(&format!("wsl --terminate {distro}: {}", e.text)),
    }
    // Ask rather than trust either exit code.
    if contains(&running(host)?, distro) {
        return Err("still running after wsl --terminate".to_string());
    }
    host.log(&format!("stopped {distro}"));
    Ok(())
}

// ---------------------------------------------------------- first launch -----

/// Give a new install its API key. The Docker pack arrives with one in `.env`;
/// one installer for every customer cannot, and without it the API answers 503.
///
/// Never touches a key that is there, and never writes a `.env` it cannot read:
/// that file also holds the licence.
pub fn ensure_api_key(data_dir: &Path) -> Result<bool, String> {
    const KEY: &str = "DOCKING_PRO_API_KEY";
    let path = data_dir.join(".env");
    let bytes = match fs::read(&path) {
        Ok(bytes) => bytes,
        Err(e) if e.kind() == ErrorKind::NotFound => Vec::new(),
        Err(e) => return Err(format!(".env could not be read: {e}")),
    };
    // Old Notepad's "Unicode". Appending plain text to it would garble it.
    if bytes.starts_with(&[0xFF, 0xFE]) || bytes.starts_with(&[0xFE, 0xFF]) {
        return Err(".env is saved as UTF-16; save it again as UTF-8".to_string());
    }
    // Only looked at, never written back, so an accent saved as ANSI is fine.
    let text = String::from_utf8_lossy(&bytes);
    let present = text.trim_start_matches('\u{feff}').lines().any(|line| {
        let line = line.trim();
        line.strip_prefix("export ")
            .unwrap_or(line)
            .trim_start()
            .strip_prefix(KEY)
            .and_then(|rest| rest.strip_prefix('='))
            .is_some_and(|value| !value.trim().trim_matches(['"', '\'']).is_empty())
    });
    if present {
        return Ok(false);
    }
    use rand::RngCore;
    let mut bytes = [0u8; 32];
    rand::rngs::OsRng.fill_bytes(&mut bytes);
    let key: String = bytes.iter().map(|b| format!("{b:02x}")).collect();
    // Appended, not rewritten: every other line stays byte for byte, and serve
    // takes the last assignment, so an empty one above does not win.
    let gap = if text.is_empty() || text.ends_with('\n') { "" } else { "\n" };
    let mut file = OpenOptions::new()
        .create(true)
        .append(true)
        .open(&path)
        .map_err(|e| format!(".env could not be written: {e}"))?;
    file.write_all(format!("{gap}{KEY}={key}\n").as_bytes())
        .map_err(|e| format!(".env could not be written: {e}"))?;
    Ok(true)
}

// ------------------------------------------------------- the real Windows ----

/// Log files live in the data folder, where the API's own **Download
/// diagnostics** can read them (`shared/diagnostics.py`).
pub fn log_dir(data_dir: &Path) -> PathBuf {
    data_dir.join("logs")
}

pub struct WindowsHost {
    logs: PathBuf,
    epoch: Instant,
    cancel: Option<&'static AtomicBool>,
}

impl WindowsHost {
    pub fn new(data_dir: &Path) -> Self {
        let mut logs = log_dir(data_dir);
        // A data folder that has gone away or turned read-only is exactly when
        // the log matters; serve then reports the folder itself, as E1024.
        let writable = |name: &str| {
            OpenOptions::new().create(true).append(true).open(logs.join(name)).is_ok()
        };
        if !data_dir.is_dir()
            || fs::create_dir_all(&logs).is_err()
            || !writable("launch.log")
            || !writable("serve.log")
        {
            logs = std::env::temp_dir().join("AreneDocking-logs");
            let _ = fs::create_dir_all(&logs);
        }
        WindowsHost { logs, epoch: Instant::now(), cancel: None }
    }

    /// Give up on a `wsl.exe` call once `cancel` is set, so closing the window
    /// during start-up does not wait out a slow distro boot.
    pub fn cancelled_by(mut self, cancel: &'static AtomicBool) -> Self {
        self.cancel = Some(cancel);
        self
    }

    pub fn logs(&self) -> &Path {
        &self.logs
    }

    fn serve_log(&self) -> PathBuf {
        self.logs.join("serve.log")
    }

    /// Record the WSL facts support needs, for Download diagnostics.
    pub fn write_wsl_status(&self) {
        let mut text = String::new();
        for args in [&["--version"][..], &["--status"][..], &["--list", "--verbose"][..]] {
            text.push_str(&format!("$ wsl {}\n", args.join(" ")));
            let shown = match self.wsl(args, LIST_TIMEOUT) {
                Ok(out) if args[0] == "--list" => mask_other_distros(&out.all()),
                Ok(out) if args[0] == "--status" => mask_default_distro(&out.all()),
                Ok(out) => out.all(),
                Err(e) => e.text,
            };
            text.push_str(&shown);
            text.push_str("\n\n");
        }
        let _ = fs::write(self.logs.join("wsl-status.txt"), text);
    }
}

/// `wsl -l -v` with the names of distros that are not ours replaced: that they
/// exist and run matters to support, what a lab calls them does not.
fn mask_other_distros(text: &str) -> String {
    text.lines()
        .enumerate()
        .map(|(i, line)| {
            let body = line.trim_start_matches(['*', ' ']);
            let name = body.split_whitespace().next().unwrap_or("");
            if i == 0 || name.is_empty() || is_owned_distro(name) || name.starts_with("docker-desktop") {
                line.to_string()
            } else {
                let rest: Vec<&str> = body.split_whitespace().collect();
                let from = rest.len().saturating_sub(2).max(1);
                format!("  (another distribution)  {}", rest[from..].join("  "))
            }
        })
        .collect::<Vec<_>>()
        .join("\n")
}

/// `wsl --status` names the default distro on its first line.
fn mask_default_distro(text: &str) -> String {
    text.lines()
        .map(|line| match line.rsplit_once(':') {
            Some((label, value))
                if !value.trim().chars().all(|c| c.is_ascii_digit())
                    && !is_owned_distro(value.trim())
                    && !value.trim().starts_with("docker-desktop") =>
            {
                format!("{label}: (another distribution)")
            }
            _ => line.to_string(),
        })
        .collect::<Vec<_>>()
        .join("\n")
}

/// Windows' own `wsl.exe` by full path, so nothing earlier on PATH stands in.
fn wsl_exe() -> PathBuf {
    // Debug builds only: lets the failure screens be driven on a PC whose WSL
    // must not be switched off to do it. Compiled out of anything we ship.
    #[cfg(debug_assertions)]
    if let Some(path) = std::env::var_os("ARENE_DEBUG_WSL_EXE") {
        return PathBuf::from(path);
    }
    match std::env::var_os("SystemRoot") {
        Some(root) => PathBuf::from(root).join("System32").join("wsl.exe"),
        None => PathBuf::from("wsl.exe"),
    }
}

fn quiet(program: impl AsRef<std::ffi::OsStr>) -> Command {
    let mut cmd = Command::new(program);
    cmd.stdin(Stdio::null());
    #[cfg(windows)]
    cmd.creation_flags(crate::CREATE_NO_WINDOW);
    cmd
}

/// Run to completion or to `timeout`, whichever is first, never longer.
fn run_with_deadline(
    mut cmd: Command,
    timeout: Duration,
    cancel: Option<&AtomicBool>,
) -> Result<CmdOutput, LaunchError> {
    let mut child = cmd.stdout(Stdio::piped()).stderr(Stdio::piped()).spawn()?;
    let out = drain(child.stdout.take());
    let err = drain(child.stderr.take());
    let deadline = Instant::now() + timeout;
    let code = loop {
        if let Some(status) = child.try_wait()? {
            break Some(status.code().unwrap_or(-1));
        }
        if Instant::now() >= deadline || cancel.is_some_and(|c| c.load(Ordering::SeqCst)) {
            let _ = child.kill();
            let _ = child.wait();
            break None;
        }
        thread::sleep(Duration::from_millis(20));
    };
    // The launcher can leave a grandchild holding the pipe, so collecting the
    // output has a deadline as well.
    Ok(CmdOutput { code, stdout: collect(&out), stderr: collect(&err) })
}

fn drain(pipe: Option<impl Read + Send + 'static>) -> mpsc::Receiver<Vec<u8>> {
    let (tx, rx) = mpsc::channel();
    if let Some(mut pipe) = pipe {
        thread::spawn(move || {
            let mut chunk = [0u8; 4096];
            while let Ok(n) = pipe.read(&mut chunk) {
                if n == 0 || tx.send(chunk[..n].to_vec()).is_err() {
                    break;
                }
            }
        });
    }
    rx
}

fn collect(rx: &mpsc::Receiver<Vec<u8>>) -> String {
    let mut bytes = Vec::new();
    while let Ok(chunk) = rx.recv_timeout(Duration::from_secs(1)) {
        bytes.extend(chunk);
    }
    crate::decode_cli_bytes(&bytes)
}

struct WslChild(Child);

impl ServeChild for WslChild {
    fn exited(&mut self) -> Option<String> {
        match self.0.try_wait() {
            Ok(None) => None,
            Ok(Some(status)) => Some(status.to_string()),
            Err(e) => Some(e.to_string()),
        }
    }
}

impl Host for WindowsHost {
    fn wsl(&self, args: &[&str], timeout: Duration) -> Result<CmdOutput, LaunchError> {
        let mut cmd = quiet(wsl_exe());
        // Without this wsl.exe writes its own messages as UTF-16.
        cmd.env("WSL_UTF8", "1").args(args);
        run_with_deadline(cmd, timeout, self.cancel)
    }

    /// The launcher stays our child for as long as the app runs, and simply
    /// outlives it on "Leave running". Holding a `wsl.exe` open is also what
    /// stops WSL idling the distro out when ours is the only one on the PC.
    fn spawn_serve(&self, distro: &str) -> Result<Box<dyn ServeChild>, LaunchError> {
        let path = self.serve_log();
        let _ = fs::rename(&path, self.logs.join("serve.previous.log"));
        let log = File::create(&path)?;
        let mut cmd = quiet(wsl_exe());
        cmd.env("WSL_UTF8", "1")
            .args(in_distro(distro, &[SERVE]))
            .stdout(log.try_clone()?)
            .stderr(log);
        Ok(Box::new(WslChild(cmd.spawn()?)))
    }

    fn serve_output(&self) -> String {
        fs::read(self.serve_log()).map(|b| crate::decode_cli_bytes(&b)).unwrap_or_default()
    }

    fn port(&self) -> PortState {
        let health = format!("http://127.0.0.1:{API_PORT}/health");
        match server_config::http_probe(&health, PROBE_TIMEOUT) {
            server_config::HttpProbe::Status { code, body } => {
                let arene = serde_json::from_str::<serde_json::Value>(&body)
                    .ok()
                    .and_then(|v| v.get("app").and_then(|a| a.as_str()).map(|a| a == "arene-docking"))
                    .unwrap_or(false);
                if (200..300).contains(&code) && arene {
                    PortState::Arene
                } else if let (503, Some(detail)) = (code, server_config::json_detail(&body)) {
                    PortState::Refusing(detail)
                } else {
                    PortState::Other(format!("HTTP {code}"))
                }
            }
            // Binding is not proof on Windows: 127.0.0.1 can be bound while
            // another program listens on 0.0.0.0. So knock as well.
            server_config::HttpProbe::Unreachable => {
                let address = SocketAddr::from(([127, 0, 0, 1], API_PORT));
                let answers = TcpStream::connect_timeout(&address, Duration::from_millis(500)).is_ok();
                if answers || TcpListener::bind(address).is_err() {
                    PortState::Other("no HTTP reply".to_string())
                } else {
                    PortState::Free
                }
            }
        }
    }

    fn port_owner(&self) -> Option<String> {
        let mut netstat = quiet("netstat");
        netstat.args(["-ano", "-p", "TCP"]);
        let table = run_with_deadline(netstat, Duration::from_secs(10), None).ok()?.stdout;
        let pid = listening_pid(&table, API_PORT)?;
        let mut tasklist = quiet("tasklist");
        tasklist.args(["/FI", &format!("PID eq {pid}"), "/FO", "CSV", "/NH"]);
        let row = run_with_deadline(tasklist, Duration::from_secs(10), None).ok()?.stdout;
        let name = row.trim().strip_prefix('"').and_then(|r| r.split('"').next()).unwrap_or("?");
        Some(format!("{name} (process {pid})"))
    }

    fn log(&self, line: &str) {
        let path = self.logs.join("launch.log");
        if fs::metadata(&path).is_ok_and(|m| m.len() > LOG_ROTATE_BYTES) {
            let _ = fs::rename(&path, self.logs.join("launch.previous.log"));
        }
        let at = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .map(|d| utc_stamp(d.as_secs()))
            .unwrap_or_default();
        if let Ok(mut file) = OpenOptions::new().create(true).append(true).open(path) {
            let _ = writeln!(file, "{at} {line}");
        }
    }

    fn sleep(&self, d: Duration) {
        thread::sleep(d);
    }

    fn now(&self) -> Duration {
        self.epoch.elapsed()
    }
}

/// The process listening on `port`, out of `netstat -ano`. The state column is
/// translated, so a listener is recognised by its empty foreign address.
fn listening_pid(table: &str, port: u16) -> Option<u32> {
    let suffix = format!(":{port}");
    table.lines().find_map(|line| {
        let cols: Vec<&str> = line.split_whitespace().collect();
        let listener = cols.len() >= 4
            && cols[0] == "TCP"
            && cols[1].ends_with(&suffix)
            && cols[2].ends_with(":0");
        if listener { cols.last()?.parse().ok() } else { None }
    })
}

/// `2026-12-29T19:30:12Z`, without a date crate for one log line.
fn utc_stamp(secs: u64) -> String {
    let (days, rest) = ((secs / 86_400) as i64, secs % 86_400);
    // Civil-from-days (Howard Hinnant).
    let z = days + 719_468;
    let era = z.div_euclid(146_097);
    let doe = z.rem_euclid(146_097);
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let day = doy - (153 * mp + 2) / 5 + 1;
    let month = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = yoe + era * 400 + i64::from(month <= 2);
    format!(
        "{year:04}-{month:02}-{day:02}T{:02}:{:02}:{:02}Z",
        rest / 3600,
        rest / 60 % 60,
        rest % 60
    )
}

#[cfg(test)]
#[path = "wsl_runtime_tests.rs"]
mod tests;
