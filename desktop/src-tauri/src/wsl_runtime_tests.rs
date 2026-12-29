//! Every start-up path of the WSL runtime, against a scripted PC.

use super::*;
use std::cell::{Cell, RefCell};
use std::collections::HashMap;

const OURS: &str = "AreneDocking-1.0.4";

/// A PC that never sleeps: `sleep` moves a clock, so a 90 s timeout takes no time.
struct FakePc {
    installed: Vec<&'static str>,
    running: RefCell<Vec<String>>,
    version: &'static str,
    serving: Cell<bool>,
    /// Overrides for whole commands, keyed by a word that appears in them.
    broken: HashMap<&'static str, CmdOutput>,
    launch_error: Option<LaunchError>,
    /// What answers on 8000 before serve is started / once it has been.
    port_before: PortState,
    port_after: PortState,
    /// Stopping this distro frees the port.
    port_held_by: Option<&'static str>,
    serve_dies: Option<&'static str>,
    healthy_inside: bool,
    spawned: Cell<bool>,
    /// The user closes the window while this command (or "port") is running.
    closes: Option<(&'static str, std::rc::Rc<AtomicBool>)>,
    clock: Cell<Duration>,
    calls: RefCell<Vec<String>>,
    log: RefCell<Vec<String>>,
}

impl FakePc {
    fn healthy() -> Self {
        FakePc {
            installed: vec!["docker-desktop", OURS],
            running: RefCell::new(vec![]),
            version: "1.0.4\n",
            serving: Cell::new(false),
            broken: HashMap::new(),
            launch_error: None,
            port_before: PortState::Free,
            port_after: PortState::Arene,
            port_held_by: None,
            serve_dies: None,
            healthy_inside: false,
            spawned: Cell::new(false),
            closes: None,
            clock: Cell::new(Duration::ZERO),
            calls: RefCell::new(vec![]),
            log: RefCell::new(vec![]),
        }
    }

    fn called(&self, needle: &str) -> bool {
        self.calls.borrow().iter().any(|c| c.contains(needle))
    }

    fn maybe_close(&self, now: &str) {
        if let Some((during, shutdown)) = &self.closes {
            if now.contains(during) {
                shutdown.store(true, Ordering::SeqCst);
            }
        }
    }

    fn is_running(&self, name: &str) -> bool {
        self.running.borrow().iter().any(|n| n == name)
    }
}

fn said(code: i32, text: &str) -> CmdOutput {
    CmdOutput { code: Some(code), stdout: text.to_string(), stderr: String::new() }
}

struct FakeChild(Option<&'static str>);
impl ServeChild for FakeChild {
    fn exited(&mut self) -> Option<String> {
        self.0.map(|_| "exit code: 1".to_string())
    }
}

impl Host for FakePc {
    fn wsl(&self, args: &[&str], timeout: Duration) -> Result<CmdOutput, LaunchError> {
        let line = args.join(" ");
        self.calls.borrow_mut().push(line.clone());
        self.maybe_close(&line);
        assert!(timeout <= Duration::from_secs(60), "{line} may wait {timeout:?}");
        if let Some(e) = &self.launch_error {
            return Err(e.clone());
        }
        if let Some((_, out)) = self.broken.iter().find(|(word, _)| line.contains(**word)) {
            return Ok(out.clone());
        }
        Ok(match line.as_str() {
            "--list --quiet" => said(0, &self.installed.join("\r\n")),
            "--list --quiet --running" => said(0, &self.running.borrow().join("\r\n")),
            _ if line.starts_with("--terminate ") => {
                let name = line.trim_start_matches("--terminate ");
                self.running.borrow_mut().retain(|n| n != name);
                said(0, "")
            }
            _ if line.ends_with("/app/VERSION") => {
                self.running.borrow_mut().push(OURS.to_string());
                said(0, self.version)
            }
            _ if line.ends_with("--status") => said(if self.serving.get() { 0 } else { 3 }, ""),
            _ if line.ends_with("--stop") => said(0, ""),
            _ if line.contains("urllib") => said(if self.healthy_inside { 0 } else { 1 }, ""),
            _ => panic!("unexpected wsl call: {line}"),
        })
    }

    fn spawn_serve(&self, distro: &str) -> Result<Box<dyn ServeChild>, LaunchError> {
        assert_eq!(distro, OURS);
        self.spawned.set(true);
        Ok(Box::new(FakeChild(self.serve_dies)))
    }

    fn serve_output(&self) -> String {
        self.serve_dies.unwrap_or("INFO: loading").to_string()
    }

    fn port(&self) -> PortState {
        self.maybe_close("port");
        if self.port_held_by.is_some_and(|d| !self.is_running(d)) && !self.spawned.get() {
            return PortState::Free;
        }
        if self.spawned.get() || self.serving.get() {
            self.port_after.clone()
        } else {
            self.port_before.clone()
        }
    }

    fn port_owner(&self) -> Option<String> {
        Some("python.exe (process 4242)".to_string())
    }

    fn log(&self, line: &str) {
        self.log.borrow_mut().push(line.to_string());
    }

    fn sleep(&self, d: Duration) {
        self.clock.set(self.clock.get() + d);
    }

    fn now(&self) -> Duration {
        self.clock.get()
    }
}

fn install() -> WslInstall {
    WslInstall { distro: OURS.to_string(), data_dir: PathBuf::from(r"C:\data") }
}

struct Outcome {
    result: Result<(), StartFailure>,
    owns: bool,
}

fn run(pc: &FakePc) -> Outcome {
    let owns = AtomicBool::new(false);
    let result = start(pc, &install(), &|_| {}, &owns, &AtomicBool::new(false));
    Outcome { result, owns: owns.load(Ordering::SeqCst) }
}

fn coded(outcome: &Outcome) -> &AreneError {
    match &outcome.result {
        Err(StartFailure::Coded(e)) => e,
        other => panic!("expected a coded error, got {other:?}"),
    }
}

fn assert_code(pc: &FakePc, code: &str, detail: &str) {
    assert!(!code_and_owns(pc, code, detail), "a failed start must not claim a running service");
}

/// The code and detail are right; returns whether the app still claims a service.
fn code_and_owns(pc: &FakePc, code: &str, detail: &str) -> bool {
    let outcome = run(pc);
    let e = coded(&outcome);
    assert_eq!(e.code, code, "{:?}", e.detail);
    let got = e.detail.as_deref().unwrap_or("");
    assert!(got.contains(detail), "{got:?} does not mention {detail:?}");
    outcome.owns
}

#[test]
fn a_healthy_pc_starts() {
    let pc = FakePc::healthy();
    let outcome = run(&pc);
    assert!(outcome.result.is_ok(), "{:?}", outcome.result);
    assert!(pc.spawned.get() && outcome.owns);
    assert!(!pc.called("--terminate"));
}

#[test]
fn a_runtime_left_running_is_reused_not_started_twice() {
    let pc = FakePc { serving: Cell::new(true), ..FakePc::healthy() };
    pc.running.borrow_mut().push(OURS.to_string());
    let outcome = run(&pc);
    assert!(outcome.result.is_ok());
    assert!(!pc.spawned.get(), "a second serve on the same data folder");
    assert!(outcome.owns, "closing the window must still offer to stop it");
}

// ------------------------------------------------------------------ WSL off --

#[test]
fn no_wsl_exe_is_e1020() {
    let missing = LaunchError {
        kind: ErrorKind::NotFound,
        os_code: Some(2),
        text: "The system cannot find the file specified.".into(),
    };
    assert_code(&FakePc { launch_error: Some(missing), ..FakePc::healthy() }, "E1020", "did not start");
}

/// The wsl.exe inside Windows waits for a key when WSL is not installed. It is
/// killed at the deadline, and what it had printed says why.
#[test]
fn the_press_any_key_prompt_is_e1020_not_a_hang() {
    let mut pc = FakePc::healthy();
    pc.broken.insert(
        "--list",
        CmdOutput {
            code: None,
            stdout: "Das Windows-Subsystem für Linux ist nicht installiert. \
                     Führen Sie \"wsl.exe --install\" aus. Drücken Sie eine beliebige Taste"
                .into(),
            stderr: String::new(),
        },
    );
    assert_code(&pc, "E1020", "no answer before the deadline");
}

#[test]
fn a_missing_windows_component_is_e1020() {
    for name in ["WSL_E_WSL_OPTIONAL_COMPONENT_REQUIRED", "CreateVm/HCS/HCS_E_HYPERV_NOT_INSTALLED"] {
        let mut pc = FakePc::healthy();
        pc.broken.insert("/app/VERSION", said(-1, &format!("Error code: Wsl/Service/{name}")));
        assert_code(&pc, "E1020", name);
    }
}

#[test]
fn policy_is_e1021() {
    for os_code in [5, 1260, 4551] {
        let blocked = LaunchError {
            kind: ErrorKind::Other,
            os_code: Some(os_code),
            text: "blocked by group policy".into(),
        };
        assert_code(&FakePc { launch_error: Some(blocked), ..FakePc::healthy() }, "E1021", "policy");
    }
    let mut pc = FakePc::healthy();
    pc.broken.insert("/app/VERSION", said(-1, "Error code: Wsl/ERROR_ACCESS_DISABLED_BY_POLICY"));
    assert_code(&pc, "E1021", "ERROR_ACCESS_DISABLED_BY_POLICY");

    // A locked disk file is not policy.
    let mut pc = FakePc::healthy();
    let locked = "Error code: Wsl/Service/CreateInstance/MountVhd/HCS/E_ACCESSDENIED";
    pc.broken.insert("/app/VERSION", said(-1, locked));
    assert_code(&pc, "E1023", "MountVhd");
}

#[test]
fn a_failed_list_is_not_read_as_nothing_running() {
    let mut pc = FakePc::healthy();
    pc.broken.insert("--running", said(-1, "There are no running distributions."));
    assert!(run(&pc).result.is_ok());
    assert!(stop(&pc, OURS).is_ok());

    pc.broken.insert("--running", said(-1, "Error code: Wsl/Service/E_UNEXPECTED"));
    assert!(stop(&pc, OURS).is_err(), "said it had stopped what it could not see");
}

// ------------------------------------------------- missing and stale distro --

#[test]
fn a_missing_distro_is_e1022_and_names_the_ones_there_are() {
    let pc = FakePc { installed: vec!["Ubuntu", "AreneDocking-1.0.3"], ..FakePc::healthy() };
    assert_code(&pc, "E1022", "AreneDocking-1.0.3");
    assert!(!pc.spawned.get());
    let outcome = run(&pc);
    assert!(!coded(&outcome).detail.as_ref().unwrap().contains("Ubuntu"), "not ours to report");
}

#[test]
fn wsl_with_no_distros_at_all_is_e1022() {
    let mut pc = FakePc::healthy();
    pc.broken.insert("--list", said(-1, "Error code: Wsl/WSL_E_DEFAULT_DISTRO_NOT_FOUND"));
    assert_code(&pc, "E1022", "found: none");
}

#[test]
fn a_runtime_older_than_the_app_is_e1026() {
    for old in ["1.0.3\n", "0.9.9", "", "not a version"] {
        let pc = FakePc { version: old, ..FakePc::healthy() };
        assert_code(&pc, "E1026", "this app needs");
        assert!(!pc.spawned.get(), "{old:?} must not be started");
    }
}

#[test]
fn a_newer_runtime_is_fine_because_code_updates_only_raise_it() {
    for new in ["1.0.4", "1.0.5", "1.1", "1.0.10-dev"] {
        assert!(run(&FakePc { version: new, ..FakePc::healthy() }).result.is_ok(), "{new}");
    }
}

#[test]
fn an_older_version_left_running_is_stopped_and_its_port_reused() {
    let pc = FakePc {
        installed: vec![OURS, "AreneDocking-1.0.3"],
        port_before: PortState::Arene,
        port_held_by: Some("AreneDocking-1.0.3"),
        ..FakePc::healthy()
    };
    pc.running.borrow_mut().push("AreneDocking-1.0.3".into());
    let outcome = run(&pc);
    assert!(outcome.result.is_ok(), "{:?}", outcome.result);
    assert!(pc.called("--terminate AreneDocking-1.0.3"));
    assert!(!pc.called(&format!("--terminate {OURS}")));
}

#[test]
fn an_older_version_that_will_not_stop_is_e1023() {
    let mut pc = FakePc::healthy();
    pc.running.borrow_mut().push("AreneDocking-1.0.3".into());
    pc.broken.insert("--terminate", said(-1, "Error code: Wsl/Service/E_FAIL"));
    assert_code(&pc, "E1023", "still running");
}

#[test]
fn nobody_elses_distro_is_ever_stopped() {
    let theirs = ["Ubuntu", "docker-desktop", "AreneDocking", "AreneDocking-spike", "AreneDocking-test 1"];
    let pc = FakePc::healthy();
    pc.running.borrow_mut().extend(theirs.map(String::from));
    assert!(run(&pc).result.is_ok());
    assert!(!pc.called("--terminate"), "{:?}", pc.calls.borrow());
    for name in theirs {
        assert!(!is_owned_distro(name), "{name}");
        assert!(stop(&pc, name).is_err());
        assert!(pc.is_running(name));
    }
}

// ----------------------------------------------------------------- the port --

#[test]
fn a_port_held_by_another_program_is_e1009_and_named() {
    let pc = FakePc { port_before: PortState::Other("HTTP 404".into()), ..FakePc::healthy() };
    assert_code(&pc, "E1009", "python.exe (process 4242)");
    assert!(!pc.spawned.get(), "serve must not be started on a taken port");
}

/// The Docker route's API answers `/health` exactly as ours does, and may have
/// the same data folder open. Attaching to it would hide that.
#[test]
fn a_docker_install_on_the_port_is_e1009_not_ours_to_attach_to() {
    let pc = FakePc { port_before: PortState::Arene, ..FakePc::healthy() };
    assert_code(&pc, "E1009", "a Docker install?");
    assert!(!pc.spawned.get());
}

// ------------------------------------------------------- serve and /health ---

#[test]
fn serve_s_own_code_is_the_one_shown() {
    let pc = FakePc {
        serve_dies: Some(
            "[arene-serve] memory capped at 4G\n\
             [arene-serve] E1024: The data folder is not writable | /var/lib/arene/runs is missing",
        ),
        port_after: PortState::Free,
        ..FakePc::healthy()
    };
    assert_code(&pc, "E1024", "/var/lib/arene/runs is missing");
    assert!(pc.clock.get() < Duration::from_secs(5), "waited for an API that had already gone");
}

#[test]
fn a_crash_with_no_code_is_e1023_with_the_end_of_the_log() {
    let pc = FakePc {
        serve_dies: Some("Traceback (most recent call last):\nImportError: no module named rdkit"),
        port_after: PortState::Free,
        ..FakePc::healthy()
    };
    assert_code(&pc, "E1023", "no module named rdkit");
}

#[test]
fn a_slow_start_is_e1011_after_90_seconds_and_try_again_attaches_to_it() {
    let mut pc = FakePc { port_after: PortState::Free, ..FakePc::healthy() };
    assert!(code_and_owns(&pc, "E1011", "no /health after 90s"), "closing must offer to stop it");
    assert_eq!(pc.clock.get(), HEALTH_TIMEOUT);
    assert!(!pc.called("--terminate"), "a PC slower than 90 s would never get past this");

    pc.serving.set(true);
    pc.spawned.set(false);
    pc.port_after = PortState::Arene;
    assert!(run(&pc).result.is_ok());
    assert!(!pc.spawned.get());
}

/// It may be hours into a job the user chose to leave running.
#[test]
fn a_failed_attach_never_stops_what_was_already_running() {
    let unreachable = PortState::Free;
    let refusing = PortState::Refusing("DOCKING_PRO_API_KEY is not configured".into());
    let other = PortState::Other("HTTP 404".into());
    for (port_after, healthy_inside, code) in [
        (unreachable.clone(), true, "E1025"),
        (unreachable, false, "E1011"),
        (refusing, true, "E1011"),
        (other, true, "E1009"),
    ] {
        let pc = FakePc { serving: Cell::new(true), port_after, healthy_inside, ..FakePc::healthy() };
        assert!(code_and_owns(&pc, code, ""), "{code}: closing must still offer to stop it");
        assert!(!pc.called("--stop") && !pc.called("--terminate"), "{code} killed a running job");
    }
}

#[test]
fn healthy_inside_but_unreachable_from_windows_is_e1025() {
    let pc = FakePc { port_after: PortState::Free, healthy_inside: true, ..FakePc::healthy() };
    assert!(code_and_owns(&pc, "E1025", "unreachable from Windows"));
    assert!(!pc.called("--terminate"), "stopping a healthy API fixes nothing");
}

#[test]
fn an_api_that_refuses_is_reported_at_once_with_its_reason() {
    let pc = FakePc {
        port_after: PortState::Refusing("DOCKING_PRO_API_KEY is not configured".into()),
        ..FakePc::healthy()
    };
    assert_code(&pc, "E1011", "DOCKING_PRO_API_KEY is not configured");
    assert_eq!(pc.clock.get(), Duration::ZERO);
    assert!(pc.called(&format!("--terminate {OURS}")), "a corrected .env needs a fresh start");
}

/// Closing before there is anything to stop shows no quit dialog, so nothing may
/// be started after it: the user was never asked.
#[test]
fn closing_the_window_before_serve_starts_starts_nothing() {
    for closed_during in ["--list --quiet", "/app/VERSION", "--status", "port"] {
        let shutdown = std::rc::Rc::new(AtomicBool::new(false));
        let pc = FakePc { closes: Some((closed_during, shutdown.clone())), ..FakePc::healthy() };
        let owns = AtomicBool::new(false);
        let result = start(&pc, &install(), &|_| {}, &owns, &shutdown);
        assert!(shutdown.load(Ordering::SeqCst), "{closed_during} never came up");
        assert!(matches!(result, Err(StartFailure::Cancelled)), "{closed_during}: {result:?}");
        assert!(!pc.spawned.get() && !owns.load(Ordering::SeqCst), "{closed_during}");
    }
}

#[test]
fn closing_the_window_during_start_up_leaves_the_choice_to_the_quit_dialog() {
    let pc = FakePc { port_after: PortState::Free, serving: Cell::new(true), ..FakePc::healthy() };
    let owns = AtomicBool::new(false);
    let shutdown = AtomicBool::new(false);
    let status = |text: &str| {
        if text.contains("Waiting") {
            shutdown.store(true, Ordering::SeqCst);
        }
    };
    let result = start(&pc, &install(), &status, &owns, &shutdown);
    assert!(matches!(result, Err(StartFailure::Cancelled)), "{result:?}");
    assert!(owns.load(Ordering::SeqCst), "the quit dialog must know there is a service to stop");
    assert!(!pc.called("--terminate"));
}

#[test]
fn stop_asks_serve_first_and_does_nothing_when_it_is_not_running() {
    let pc = FakePc::healthy();
    stop(&pc, OURS).unwrap();
    assert!(!pc.called("--stop") && !pc.called("--terminate"), "booted a distro to stop it");

    pc.running.borrow_mut().push(OURS.into());
    stop(&pc, OURS).unwrap();
    let calls = pc.calls.borrow();
    let at = |what: &str| calls.iter().position(|c| c.contains(what)).unwrap();
    assert!(at("--stop") < at("--terminate"));
}

// ---------------------------------------------------------------- the files --

#[test]
fn the_install_file_is_read_and_a_broken_one_is_an_error() {
    let dir = tempfile::tempdir().unwrap();
    assert!(read_install(dir.path()).is_none(), "no file means not a WSL install");
    let data = if cfg!(windows) { r"C:\\lab\\data" } else { "/lab/data" };
    let write = |text: String| {
        std::fs::write(dir.path().join(INSTALL_FILE), text).unwrap();
        read_install(dir.path()).expect("the file is there")
    };
    let good = write(format!("\u{feff}{{\"distro\":\"{OURS}\",\"data_dir\":\"{data}\"}}")).unwrap();
    assert_eq!(good.distro, OURS);
    assert!(good.data_dir.is_absolute());
    for bad in [
        String::new(),
        "{}".into(),
        format!("{{\"distro\":\"{OURS}\",\"data_dir\":\"data\"}}"),
        format!("{{\"distro\":\"Ubuntu\",\"data_dir\":\"{data}\"}}"),
        format!("{{\"distro\":\"AreneDocking-1 --exec rm\",\"data_dir\":\"{data}\"}}"),
    ] {
        assert!(write(bad.clone()).is_err(), "accepted {bad:?}");
    }
}

#[test]
fn the_api_key_is_written_once_and_never_over_anything() {
    let dir = tempfile::tempdir().unwrap();
    let env = dir.path().join(".env");
    let read = || std::fs::read_to_string(&env).unwrap();

    assert!(ensure_api_key(dir.path()).unwrap());
    let first = read();
    assert_eq!(first.trim().len(), "DOCKING_PRO_API_KEY=".len() + 64);
    assert!(!ensure_api_key(dir.path()).unwrap());
    assert_eq!(read(), first);

    for kept in ["\u{feff}DOCKING_PRO_API_KEY=abc\r\n", "export DOCKING_PRO_API_KEY=\"abc\""] {
        std::fs::write(&env, kept).unwrap();
        assert!(!ensure_api_key(dir.path()).unwrap(), "{kept:?}");
        assert_eq!(read(), kept);
    }

    let licence = "# mine\r\nDOCKING_PRO_LICENSE_KEY=AREN-1\r\nDOCKING_PRO_API_KEY=";
    std::fs::write(&env, licence).unwrap();
    assert!(ensure_api_key(dir.path()).unwrap());
    assert!(read().starts_with(&format!("{licence}\nDOCKING_PRO_API_KEY=")));

    // One accent saved as ANSI is no reason not to start.
    let ansi = b"# Universit\xe9\nDOCKING_PRO_API_KEY=abc\n";
    std::fs::write(&env, ansi).unwrap();
    assert!(!ensure_api_key(dir.path()).unwrap());
    assert_eq!(std::fs::read(&env).unwrap(), ansi);

    // UTF-16 from an old Notepad: unreadable, so untouched.
    let utf16 = [0xFFu8, 0xFE, b'A', 0, b'=', 0xD8];
    std::fs::write(&env, utf16).unwrap();
    assert!(ensure_api_key(dir.path()).is_err());
    assert_eq!(std::fs::read(&env).unwrap(), utf16);
}

#[test]
fn the_minimum_runtime_is_not_newer_than_the_app() {
    let mine = parse_version(env!("CARGO_PKG_VERSION")).unwrap();
    assert!(parse_version(MIN_RUNTIME_VERSION).unwrap() <= mine);
}

#[test]
fn serve_codes_are_found_and_look_alikes_are_not() {
    assert_eq!(code_from_serve_output("x\n[arene-serve] E1022: gone | y\n").unwrap().0, "E1022");
    for no in ["", "[arene-serve] starting the API", "[arene-serve] Error: x", "E1022: not ours", "[arene-serve] é"] {
        assert!(code_from_serve_output(no).is_none(), "{no}");
    }
}

#[test]
fn the_listener_is_found_in_a_translated_netstat() {
    let table = "  Proto  Lokale Adresse  Remoteadresse  Status  PID\r\n\
                 \x20 TCP  127.0.0.1:51000  127.0.0.1:8000  HERGESTELLT  1\r\n\
                 \x20 TCP  0.0.0.0:18000  0.0.0.0:0  ABHÖREN  2\r\n\
                 \x20 TCP  0.0.0.0:8000  0.0.0.0:0  ABHÖREN  4242\r\n";
    assert_eq!(listening_pid(table, 8000), Some(4242));
    assert_eq!(listening_pid(table, 8001), None);
}

#[test]
fn other_peoples_distro_names_stay_on_their_pc() {
    let list = "  NAME                STATE    VERSION\n\
                * secret-target-x     Running  2\n\
                \x20 AreneDocking-1.0.4  Running  2";
    let masked = mask_other_distros(list);
    assert!(!masked.contains("secret-target-x"));
    assert!(masked.contains("(another distribution)  Running  2"));
    assert!(masked.contains("AreneDocking-1.0.4  Running"));
    let status = mask_default_distro("Default Distribution: secret-target-x\nDefault Version: 2");
    assert!(!status.contains("secret") && status.contains("Default Version: 2"));
}

#[test]
fn log_times_are_real_dates() {
    assert_eq!(utc_stamp(0), "1970-01-01T00:00:00Z");
    assert_eq!(utc_stamp(1_709_164_799), "2024-02-28T23:59:59Z");
    assert_eq!(utc_stamp(1_709_164_800), "2024-02-29T00:00:00Z");
    assert_eq!(utc_stamp(1_798_572_612), "2026-12-29T19:30:12Z");
}

/// The deadline is what stands between a prompt and a splash that never ends.
#[test]
fn a_command_that_waits_forever_is_killed_at_its_deadline() {
    let mut cmd = if cfg!(windows) { quiet("ping") } else { quiet("sleep") };
    if cfg!(windows) {
        cmd.args(["-n", "60", "127.0.0.1"]);
    } else {
        cmd.arg("60");
    }
    let began = Instant::now();
    let out = run_with_deadline(cmd, Duration::from_millis(500), None).unwrap();
    assert_eq!(out.code, None);
    assert!(began.elapsed() < Duration::from_secs(10), "{:?}", began.elapsed());
}
