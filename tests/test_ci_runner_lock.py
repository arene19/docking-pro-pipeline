"""The self-hosted CI runner shares one Docker daemon and one suite lock with every chat.

Two things keep it from hurting them, and both are checked here so a later edit cannot quietly
undo them:

* scripts/ci-runner/ci-lock.sh takes and releases the SAME lock merge-check uses, honours the
  same queue, and never clears a lock it did not take. Each case below is built so it goes red
  if the behaviour it names is removed (no queue check -> the ticket case fails; a release that
  ignores the token -> the foreign-lock case fails).
* .github/workflows/ci.yml routes ONLY the four jobs that are safe on a shared daemon to the
  runner, and every other job is skipped while the runner is in use instead of queueing on a
  hosted runner that has no minutes.

The script is exercised through scratch directories on every call: its defaults ARE the real lock.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml
from _bash import resolve_posix_bash

ROOT = Path(__file__).resolve().parents[1]
RUNNER_DIR = ROOT / "scripts" / "ci-runner"
LOCK_SH = RUNNER_DIR / "ci-lock.sh"
CI_YML = ROOT / ".github" / "workflows" / "ci.yml"

BASH = resolve_posix_bash()  # an absolute path: a bare name is the WSL launcher on Windows

posix_only = pytest.mark.skipif(
    sys.platform == "win32" or BASH is None,
    reason="the hooks run in WSL/Linux; pids and kill -0 are Linux semantics",
)

RUNNER_EXPR = "${{ vars.CI_RUNS_ON || 'ubuntu-latest' }}"
RUNNER_JOBS = {"test", "e2e", "sdk-tests", "web-build"}


# ------------------------------------------------------------------ the lock script


def _env(tmp_path: Path, holder_pid: int, **extra: str) -> dict[str, str]:
    env = dict(os.environ)
    env.update(
        DOCKING_CI_LOCK_DIR=str(tmp_path / "suite.lock"),
        DOCKING_CI_QUEUE_DIR=str(tmp_path / "suite.queue"),
        DOCKING_CI_STATE_DIR=str(tmp_path / "state"),
        DOCKING_CI_HOLDER_PID=str(holder_pid),
        DOCKING_CI_POLL_SECS="1",
        DOCKING_CI_MAX_WAIT_SECS="2",
        GITHUB_JOB="test",
        GITHUB_RUN_ID="7",
        GITHUB_EVENT_NAME="push",
        GITHUB_SHA="0123456789abcdef0123",
    )
    env.update(extra)
    # A test that forgot an override would hit the real lock: refuse rather than risk it.
    for k in ("DOCKING_CI_LOCK_DIR", "DOCKING_CI_QUEUE_DIR", "DOCKING_CI_STATE_DIR"):
        assert str(tmp_path) in env[k], k
    return env


def _run(cmd: str, env: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        [BASH, str(LOCK_SH), cmd], env=env, capture_output=True, text=True, timeout=60
    )


@pytest.fixture
def live_pid():
    proc = subprocess.Popen(["sleep", "300"])
    yield proc.pid
    proc.kill()
    proc.wait()


@pytest.fixture
def dead_pid() -> int:
    proc = subprocess.Popen(["true"])
    proc.wait()
    return proc.pid


def _ticket(tmp_path: Path, age_s: int, body: str, suffix: str = "other") -> Path:
    q = tmp_path / "suite.queue"
    q.mkdir(exist_ok=True)
    f = q / f"{int(time.time()) - age_s}-{suffix}"
    f.write_text(body, encoding="utf-8")
    return f


@posix_only
def test_default_lock_is_the_one_merge_check_uses() -> None:
    """Both scripts must name the same directory, or this runner would lock a different box."""
    tail = "AppData/Local/DockingProBuild/suite.lock"
    assert tail in LOCK_SH.read_text(encoding="utf-8")
    assert tail in (ROOT / "scripts" / "merge-check.sh").read_text(encoding="utf-8")
    assert "AppData/Local/DockingProBuild/suite.queue" in LOCK_SH.read_text(encoding="utf-8")


@posix_only
def test_acquire_takes_the_lock_and_writes_a_truthful_owner_file(tmp_path, live_pid) -> None:
    r = _run("acquire", _env(tmp_path, live_pid))
    assert r.returncode == 0, r.stdout + r.stderr
    owner = (tmp_path / "suite.lock" / "owner").read_text(encoding="utf-8")
    assert "session: docking-ci-runner" in owner
    assert "holder-token: " in owner
    assert f"pid: WSL Ubuntu {live_pid} " in owner
    assert "NO WINDOWS PID EXISTS" in owner
    assert f"wsl.exe -d Ubuntu -- ps -p {live_pid}" in owner
    assert "containers: dpci-*" in owner
    assert re.search(r"^taken: \d\d:\d\d:\d\d [+-]\d{4} \(= \d\d:\d\d:\d\d UTC\)$", owner, re.M)
    # it must not pretend to be a Git Bash holder: no "MSYS <n> / WINDOWS <n>" pid line
    assert "MSYS" not in [l for l in owner.splitlines() if l.startswith("pid:")][0]
    assert list((tmp_path / "suite.queue").iterdir()) == [], "the ticket must be removed once the lock is held"


@posix_only
def test_acquire_never_touches_a_foreign_lock(tmp_path, live_pid) -> None:
    lock = tmp_path / "suite.lock"
    lock.mkdir()
    text = "merge-check 509bf921\nsession: local_509bf921\npid: MSYS 1 / WINDOWS 2\n"
    (lock / "owner").write_text(text, encoding="utf-8")
    r = _run("acquire", _env(tmp_path, live_pid))
    assert r.returncode == 1, r.stdout + r.stderr
    assert (lock / "owner").read_text(encoding="utf-8") == text
    assert list((tmp_path / "suite.queue").iterdir()) == [], "a waiter that gives up must remove its ticket"


@posix_only
def test_acquire_waits_behind_an_older_ready_ticket(tmp_path, live_pid) -> None:
    _ticket(tmp_path, 60, "READY: YES\njob: another chat's gate\n")
    r = _run("acquire", _env(tmp_path, live_pid))
    assert r.returncode == 1, "took the lock ahead of an older READY ticket: " + r.stdout
    assert not (tmp_path / "suite.lock").exists()
    assert "older ticket" in r.stdout


@posix_only
@pytest.mark.parametrize(
    "age_s, body, suffix, why",
    [
        (60, "READY: NOT YET\n", "other", "a ticket that says it is not ready holds no place"),
        (60, "ready:   not yet\n", "other", "the NOT YET test ignores case and spacing"),
        (4 * 3600, "READY: YES\n", "other", "a ticket over 3 hours old no longer blocks"),
        (-60, "READY: YES\n", "ci-99-test-1", "a NEWER ci ticket is behind us, not ahead"),
    ],
)
def test_acquire_is_not_blocked_by(tmp_path, live_pid, age_s, body, suffix, why) -> None:
    _ticket(tmp_path, age_s, body, suffix)
    r = _run("acquire", _env(tmp_path, live_pid))
    assert r.returncode == 0, why + "\n" + r.stdout + r.stderr
    assert (tmp_path / "suite.lock" / "owner").is_file()


@posix_only
def test_two_racing_acquires_exactly_one_wins(tmp_path, live_pid) -> None:
    env = _env(tmp_path, live_pid)
    procs = [subprocess.Popen([BASH, str(LOCK_SH), "acquire"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) for _ in range(2)]
    codes = sorted(p.wait(timeout=60) for p in procs)
    assert codes == [0, 1], codes


@posix_only
def test_release_removes_only_a_lock_that_carries_our_token(tmp_path, live_pid) -> None:
    env = _env(tmp_path, live_pid)
    assert _run("acquire", env).returncode == 0
    assert _run("release", env).returncode == 0
    assert not (tmp_path / "suite.lock").exists()
    # now the same runner state pointing at somebody else's lock: it must be left alone
    assert _run("acquire", env).returncode == 0
    lock = tmp_path / "suite.lock"
    (lock / "owner").write_text("someone else\nsession: local_abc\n", encoding="utf-8")
    r = _run("release", env)
    assert r.returncode == 0, "a failing cleanup must not fail the job"
    assert (lock / "owner").read_text(encoding="utf-8").startswith("someone else")
    assert "does not carry this runner's token" in r.stdout


@posix_only
def test_release_stale_own_clears_only_our_own_dead_hold(tmp_path, live_pid, dead_pid) -> None:
    lock = tmp_path / "suite.lock"
    # ours, holder alive -> kept
    assert _run("acquire", _env(tmp_path, live_pid)).returncode == 0
    assert _run("release-stale-own", _env(tmp_path, live_pid)).returncode == 0
    assert lock.is_dir(), "removed a hold whose holder is alive"
    # ours, holder dead -> removed
    shutil.rmtree(lock)
    holder = subprocess.Popen(["sleep", "300"])
    assert _run("acquire", _env(tmp_path, holder.pid)).returncode == 0
    holder.kill(); holder.wait()              # the Runner.Worker dies with the lock still held
    assert _run("release-stale-own", _env(tmp_path, holder.pid)).returncode == 0
    assert not lock.exists(), "left our own dead hold to strand the box"
    # not ours (owner file of another holder), holder pid dead -> kept
    lock.mkdir()
    foreign = f"merge-check x\nsession: local_abc\npid: WSL Ubuntu {dead_pid} (looks ours but is not)\n"
    (lock / "owner").write_text(foreign, encoding="utf-8")
    assert _run("release-stale-own", _env(tmp_path, dead_pid)).returncode == 0
    assert (lock / "owner").read_text(encoding="utf-8") == foreign
    # no owner file at all -> kept: we cannot show it is ours
    (lock / "owner").unlink()
    assert _run("release-stale-own", _env(tmp_path, dead_pid)).returncode == 0
    assert lock.is_dir()


# ----------------------------------------------------- what keeps jobs off the live stack


def test_the_image_tag_the_runner_overrides_is_actually_overridable() -> None:
    """DOCKING_PRO_IMAGE only helps if docker-compose.yml reads it at every image line."""
    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    images = re.findall(r"^\s+image: (.+)$", compose, re.M)
    assert images and all(i.startswith("${DOCKING_PRO_IMAGE:-") for i in images), images


def test_runner_env_and_job_started_guard_name_the_same_values() -> None:
    installer = (RUNNER_DIR / "install-runner.sh").read_text(encoding="utf-8")
    started = (RUNNER_DIR / "job-started.sh").read_text(encoding="utf-8")
    completed = (RUNNER_DIR / "job-completed.sh").read_text(encoding="utf-8")
    assert "COMPOSE_PROJECT_NAME=dpci" in installer and "DOCKING_PRO_IMAGE=docking-pro:ci-runner" in installer
    assert '!= "dpci"' in started and '!= "docking-pro:ci-runner"' in started
    # cleanup must key on the literal project, never on a variable that could be "repo"
    assert "label=com.docker.compose.project=dpci" in completed
    code = "\n".join(l for l in completed.splitlines() if not l.lstrip().startswith("#"))
    assert "COMPOSE_PROJECT_NAME" not in code


# -------------------------------------------------------------------- ci.yml routing


def _jobs() -> dict:
    return yaml.safe_load(CI_YML.read_text(encoding="utf-8"))["jobs"]


def test_exactly_four_jobs_run_on_the_runner() -> None:
    routed = {n for n, j in _jobs().items() if j.get("runs-on") == RUNNER_EXPR}
    assert routed == RUNNER_JOBS, routed


def test_every_other_job_is_skipped_while_the_runner_is_in_use() -> None:
    """Otherwise it queues on a hosted runner with no minutes and goes red in seconds."""
    for name, job in _jobs().items():
        if name in RUNNER_JOBS:
            continue
        assert "vars.CI_RUNS_ON == ''" in str(job.get("if", "")), f"{name} has no skip guard"
        assert job["runs-on"] == "ubuntu-latest", name


def test_jobs_on_the_runner_cannot_touch_the_shared_daemon_destructively() -> None:
    """gpu-image-smoke prunes every image on the daemon and desktop-cargo-check needs sudo;
    neither may be routed here. The four that are must stay free of the same commands."""
    forbidden = re.compile(r"\bsudo\b|image prune|system prune|volume prune|compose (up|down|rm)\b|docker (rm|stop|kill|rmi)\b")
    sources = [(n, s.get("run", "")) for n in RUNNER_JOBS for s in _jobs()[n]["steps"]]
    sources.append(("build-image action", (ROOT / ".github" / "actions" / "build-image" / "action.yml").read_text(encoding="utf-8")))
    for name, text in sources:
        assert not forbidden.search(text), f"{name}: {forbidden.search(text).group(0)!r}"


def test_runner_jobs_allow_for_the_lock_wait_but_still_bound_the_hold() -> None:
    """The hook's wait for the suite lock runs inside the job and can take hours behind merge-checks.
    A job timeout of 10-90 minutes would cancel the job while it queues, so on the runner the four jobs
    get a long one; the step timeouts are what still stop a hung step from holding the lock."""
    for name in RUNNER_JOBS:
        job = _jobs()[name]
        t = str(job["timeout-minutes"])
        assert "vars.CI_RUNS_ON" in t and "720" in t, f"{name}: {t}"
        timed = [s for s in job["steps"] if "timeout-minutes" in s]
        assert timed, f"{name}: no step has its own timeout, so a hung step would hold the lock for 12 hours"


@posix_only
def test_a_ci_ticket_yields_to_a_local_ticket_even_a_newer_one(tmp_path, live_pid) -> None:
    """CI is generated work: by epoch alone it would outrank a merge-check a person is waiting on,
    because local waiters yield to any older ticket. So it waits behind every local READY ticket."""
    _ticket(tmp_path, -60, "READY: YES\njob: a fix waiting for its gate\n", "5d11044b")
    r = _run("acquire", _env(tmp_path, live_pid))
    assert r.returncode == 1, "a CI job took the lock ahead of a waiting local gate: " + r.stdout
    assert not (tmp_path / "suite.lock").exists()
    assert "older ticket" in r.stdout and "5d11044b" in r.stdout


@posix_only
def test_a_ci_ticket_waits_behind_an_older_ci_ticket(tmp_path, live_pid) -> None:
    _ticket(tmp_path, 60, "READY: YES\n", "ci-1-test-1")
    assert _run("acquire", _env(tmp_path, live_pid)).returncode == 1


@posix_only
def test_a_waiter_leaves_the_queue_when_its_job_is_gone(tmp_path) -> None:
    """A cancelled job kills the Runner.Worker; a waiter that kept waiting would later take the lock
    for a job that no longer exists, and nothing would release it."""
    (tmp_path / "suite.lock").mkdir()
    (tmp_path / "suite.lock" / "owner").write_text("merge-check x\nsession: local_abc\n", encoding="utf-8")
    holder = subprocess.Popen(["sleep", "300"])
    env = _env(tmp_path, holder.pid, DOCKING_CI_MAX_WAIT_SECS="120")
    waiter = subprocess.Popen([BASH, str(LOCK_SH), "acquire"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    time.sleep(2)
    holder.kill(); holder.wait()
    out, _ = waiter.communicate(timeout=15)   # red = it keeps waiting for the full 120 s
    assert waiter.returncode == 1, out
    assert "is gone" in out
    assert list((tmp_path / "suite.queue").iterdir()) == []


@posix_only
def test_a_terminated_waiter_removes_its_ticket_at_once(tmp_path, live_pid) -> None:
    (tmp_path / "suite.lock").mkdir()
    (tmp_path / "suite.lock" / "owner").write_text("merge-check x\nsession: local_abc\n", encoding="utf-8")
    env = _env(tmp_path, live_pid, DOCKING_CI_POLL_SECS="30", DOCKING_CI_MAX_WAIT_SECS="120")
    waiter = subprocess.Popen([BASH, str(LOCK_SH), "acquire"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    time.sleep(2)
    assert len(list((tmp_path / "suite.queue").iterdir())) == 1
    waiter.terminate()
    waiter.communicate(timeout=8)             # red = the TERM trap waits out the 30 s poll sleep
    assert list((tmp_path / "suite.queue").iterdir()) == []
    assert (tmp_path / "suite.lock" / "owner").read_text(encoding="utf-8").startswith("merge-check x")


@posix_only
def test_cancelling_the_hook_reaches_the_waiter(tmp_path, live_pid) -> None:
    """The runner cancels a job by signalling job-started.sh, not its child. If the signal is not
    forwarded, the waiter survives with its ticket (what happened to the first smoke run)."""
    (tmp_path / "suite.lock").mkdir()
    (tmp_path / "suite.lock" / "owner").write_text("merge-check x\nsession: local_abc\n", encoding="utf-8")
    fakebin = tmp_path / "bin"
    fakebin.mkdir()
    (fakebin / "docker").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (fakebin / "docker").chmod(0o755)
    env = _env(
        tmp_path, live_pid, DOCKING_CI_POLL_SECS="30", DOCKING_CI_MAX_WAIT_SECS="120",
        COMPOSE_PROJECT_NAME="dpci", DOCKING_PRO_IMAGE="docking-pro:ci-runner",
        PATH=f"{fakebin}{os.pathsep}{os.environ['PATH']}",
    )
    hook = subprocess.Popen([BASH, str(RUNNER_DIR / "job-started.sh")], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    time.sleep(2)
    assert len(list((tmp_path / "suite.queue").iterdir())) == 1
    hook.terminate()
    hook.communicate(timeout=8)
    time.sleep(1)
    assert list((tmp_path / "suite.queue").iterdir()) == [], "an orphaned waiter kept its ticket"

