"""Tests for the merge check itself, because a gate nobody tested is a rumour.

``scripts/merge-check.sh`` is the one command in front of a merge, and
``scripts/first_hour_check.py`` is the step that walks the product. A check is
only evidence once it has been shown able to go BOTH ways: these tests prove
each can pass and can fail, and that neither reports a partial or skipped run
as a pass.

The heavy steps are not run here -- they need the shared machine. What is run
here is the gate's own control surface: the stub mode, the exit codes, the image
step and the lock's owner file against a scripted docker, and the driver's
assertions against a scripted API.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from _bash import resolve_posix_bash

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "scripts" / "merge-check.sh"
DRIVER = ROOT / "scripts" / "first_hour_check.py"
# `suite` is the academic leg; CI runs tests/ at all three tiers, so the gate does too.
TIER_LEGS = [("suite", "academic"), ("suite-pro", "pro"), ("suite-enterprise", "enterprise")]
STEPS = ["rules", *[step for step, _tier in TIER_LEGS], "web", "image", "first-hour"]

bash = resolve_posix_bash()
needs_bash = pytest.mark.skipif(bash is None, reason="no bash on PATH")


# A full gate run REFUSES a tree that is behind origin/main or has uncommitted changes (exit
# 76 / 77, before any step). The tests below are about the gate's control surface -- its stub
# mode, exit codes, lock and image step -- and run it in the developer's own tree, which is
# usually dirty and may be behind, and in containers that have no git at all. So this
# helper waives the refusal and skips the network (MERGE_CHECK_STAMP_NO_FETCH adds --no-fetch
# to the stamp: that can only make a run refuse or be marked ALLOWED, never look current).
# The refusal itself, with the production defaults, is tested in tests/test_tree_stamp.py.
def run_gate(*args: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [bash, str(GATE), "--allow-behind", "--allow-dirty", *args],
        cwd=ROOT, capture_output=True, text=True, timeout=120,
        env={**dict(__import__("os").environ), "MERGE_CHECK_STAMP_NO_FETCH": "1", **env},
    )


@needs_bash
def test_the_gate_lists_every_step_it_claims_to_run() -> None:
    out = run_gate("--list")
    assert out.returncode == 0, out.stderr
    listed = [line.split()[0] for line in out.stdout.splitlines() if line.strip()]
    assert listed == STEPS, f"--list says {listed}"


@needs_bash
def test_a_stub_run_with_every_step_passing_is_still_not_a_pass() -> None:
    """The stub mode exists to test this file. It must never look like a green run."""
    out = run_gate(MERGE_CHECK_FAKE="1")
    assert out.returncode == 3, out.stdout
    assert "FAKE RUN" in out.stdout
    assert "Safe to merge" not in out.stdout


@needs_bash
@pytest.mark.parametrize("step", STEPS)
def test_one_failing_step_fails_the_whole_run_and_is_named(step: str) -> None:
    """The control: the gate must be able to go red, for each step separately."""
    out = run_gate(MERGE_CHECK_FAKE="1", MERGE_CHECK_FAKE_FAIL=step)
    assert out.returncode != 0
    assert f"FAIL {step}" in out.stdout, out.stdout


@needs_bash
def test_the_fake_run_rolls_the_three_suite_tiers_up_in_one_line() -> None:
    """One line the owner can read: which tier went red, with the other two still reported."""
    green = run_gate(MERGE_CHECK_FAKE="1")
    assert "suite tiers: academic=PASS pro=PASS enterprise=PASS" in green.stdout, green.stdout
    red = run_gate(MERGE_CHECK_FAKE="1", MERGE_CHECK_FAKE_FAIL="suite-enterprise")
    assert "suite tiers: academic=PASS pro=PASS enterprise=FAIL" in red.stdout, red.stdout
    assert "suite tiers" not in run_gate("--only", "rules", MERGE_CHECK_FAKE="1").stdout


@needs_bash
def test_quick_stays_the_academic_suite_and_never_grows_the_tier_legs() -> None:
    """--quick is the fast mid-work loop; the extra tiers belong to the full gate alone."""
    out = run_gate("--quick", MERGE_CHECK_FAKE="1")
    assert [ln.split()[1] for ln in out.stdout.splitlines() if ln.startswith("PASS ")] == [
        "rules", "suite"], out.stdout


@needs_bash
def test_a_partial_run_is_never_reported_as_a_pass() -> None:
    """--quick and --only are useful mid-work and must not be mistaken for the gate."""
    for args in (("--quick",), ("--only", "rules")):
        out = run_gate(*args, MERGE_CHECK_FAKE="1")
        assert out.returncode != 0, args
        assert "Safe to merge" not in out.stdout, args


@needs_bash
def test_an_unknown_step_is_a_failure_rather_than_a_silent_skip() -> None:
    out = run_gate("--only", "no-such-step", MERGE_CHECK_FAKE="0", MERGE_CHECK_LOCK=str(
        ROOT / ".claude" / "worktrees" / "_merge_check_test_lock_never_created"))
    assert out.returncode != 0
    assert "no such step" in (out.stdout + out.stderr)


@needs_bash
@pytest.mark.parametrize("step", [step for step, _tier in TIER_LEGS])
def test_the_gate_refuses_to_run_heavy_steps_while_another_chat_holds_the_lock(
    tmp_path: Path, step: str,
) -> None:
    """One heavy run at a time. A held lock means NOT RUN, which is not a pass. Every tier's
    leg is a heavy run: a `needs_machine` list that forgot one would run it on a box that is not
    ours."""
    lock = tmp_path / "suite.lock"
    lock.mkdir()
    (lock / "owner").write_text("somebody else's leg\n", encoding="utf-8")
    out = run_gate("--only", step, MERGE_CHECK_LOCK=str(lock))
    assert out.returncode == 75, out.stdout + out.stderr
    assert "NOT RUN" in out.stderr
    assert (lock / "owner").read_text(encoding="utf-8") == "somebody else's leg\n"


@needs_bash
@pytest.mark.parametrize("args", [
    ("--only",), ("--only", ""), ("--only", " "), ("--only", "--session", "local_x"),
    ("--session",), ("--session", "--quick"),
    ("--minutes",), ("--minutes", "soon"), ("--minutes", "0"),
])
def test_an_option_without_its_value_is_refused_before_any_step_runs(
    args: tuple[str, ...],
) -> None:
    """A bare --only used to run all five steps and print PASS."""
    out = run_gate(*args, MERGE_CHECK_FAKE="1")
    assert out.returncode == 64, out.stdout + out.stderr
    assert f"{args[0]} needs a" in out.stderr
    assert "========" not in out.stdout, "a step ran"


# --------------------------------------------------------------------------
# The image step for real: the gate, the release gate and the lock helper are
# the shipped files, run from a scratch tree. Only npm, docker and ps are
# scripted, and the scripted docker is as strict as the real one about what it
# was given: it knows an image only if that tag was built, and answers the
# release gate's questions from HOW it was built. So a run_image that drops the
# customer build arg, tags the wrong image or skips a step goes red here.
# --------------------------------------------------------------------------

NPM_STUB = r"""#!/usr/bin/env bash
echo "npm $* (in $(basename "$PWD"))" >> "$STUB_LOG"
[ -f "$MERGE_CHECK_LOCK/owner" ] && cp "$MERGE_CHECK_LOCK/owner" "$STUB_STATE/owner-seen"
case ",$STUB_FAIL," in *",npm-$1,"*) exit 1 ;; esac
if [ "$1 ${2:-}" = "run build" ]; then mkdir -p dist && echo built > dist/index.html; fi
exit 0
"""

DOCKER_STUB = r"""#!/usr/bin/env bash
echo "docker $*" >> "$STUB_LOG"
verb="$1"; shift
known() { [ -f "$STUB_STATE/$(echo "$1" | tr ':/' '__')" ]; }
case "$verb" in
  build)
    case ",$STUB_FAIL," in
      *,build,*) exit 1 ;;
      *,TERM,*) kill -TERM "$PPID" ;;  # the gate's own shell is what called us
      *,INT,*) kill -INT "$PPID" ;;
    esac
    mode=dev; tag=""; context=""
    while [ $# -gt 0 ]; do
      case "$1" in
        --build-arg) mode="${2#DOCKING_PRO_BUILD_MODE=}"; shift ;;
        -t) tag="$2"; shift ;;
        *) context="$1" ;;
      esac
      shift
    done
    [ -s "$context/web/dist/index.html" ] || { echo "COPY web/dist: not found" >&2; exit 1; }
    echo "$mode" > "$STUB_STATE/$(echo "$tag" | tr ':/' '__')" ;;
  image) known "$2" ;;
  run)
    name=""; image=""; previous=""
    for a in "$@"; do
      [ "$previous" = --name ] && name="$a"
      known "$a" && image="$a"
      previous="$a"
    done
    [ -n "$image" ] || { echo "Unable to find image" >&2; exit 125; }
    case "$name" in
      *-suite-[0-9]|*-suite-pro-[0-9]|*-suite-enterprise-[0-9])
        if [ -f "$STUB_STATE/suite-reports" ]; then
          # A part that runs and reports, as the real plugin does, so the judge can pass a leg.
          # It fails only when the tier CI would have found it red at was really handed to the
          # container with -e (STUB_FAIL=tier-enterprise): a gate that named the tier in its own
          # output but never passed it on cannot go red here. Parts of ONE leg run together by
          # design; two LEGS must not overlap, because one heavy run at a time.
          cat > /dev/null
          tier=""; shard=""
          for a in "$@"; do case "$a" in
            DOCKING_PRO_TIER=*) tier="${a#DOCKING_PRO_TIER=}" ;;
            SUITE_SHARD=*) shard="${a#SUITE_SHARD=}" ;;
          esac; done
          leg="${name%-[0-9]}"; part="${shard%/*}"; parts="${shard#*/}"
          [ -f "$MERGE_CHECK_LOCK/owner" ] && cp "$MERGE_CHECK_LOCK/owner" "$STUB_STATE/owner-seen"
          [ -d "$MERGE_CHECK_LOCK" ] && : > "$STUB_STATE/lock-held.$name"
          echo "$tier" > "$STUB_STATE/tier.$name"
          for f in "$STUB_STATE"/running.*; do
            [ -e "$f" ] || continue
            case "$f" in */running.$leg.*) ;; *)
              echo "$name started while another leg was still running" > "$STUB_STATE/overlap"; exit 99 ;;
            esac
          done
          : > "$STUB_STATE/running.$leg.$part"; sleep 0.3; rm -f "$STUB_STATE/running.$leg.$part"
          bad=""
          case ",$STUB_FAIL," in *",tier-$tier,"*) [ "$part" = 1 ] && bad="tests/test_tier.py::test_only_red_as_$tier" ;; esac
          python - "$part" "$parts" $bad <<'PY'
import hashlib, json, sys
part, parts, bad = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3:]
ids = [f"tests/test_stub_{n}.py::test_it" for n in range(1, parts + 1)]
sha = hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()
print("SUITE-PART " + json.dumps({
    "part": part, "parts": parts, "collected": len(ids), "collected_sha": sha,
    "mine": [ids[part - 1]], "unfinished": [], "outcomes": {"failed" if bad else "passed": 1},
    "bad": bad, "slowest": [], "seconds": 0}))
PY
          [ -z "$bad" ] || { echo "FAILED $bad - stubbed"; exit 1; }
        else
          case "$name" in
            *-suite-1) [ ! -t 0 ] && tar -tf - > "$STUB_STATE/suite-tree"
              case ",$STUB_FAIL," in *,TERM,*) kill -TERM "$PPID"; sleep 2 ;; esac ;;
            *) cat > /dev/null ;;
          esac
        fi ;;
      *-mode) [ "$(cat "$STUB_STATE/$(echo "$image" | tr ':/' '__')")" = customer ] ;;
      *-pytest) case ",$STUB_FAIL," in *,smoke-pytest,*) exit 1 ;; esac ;;
      *-boot) echo cid123 ;;
      *) echo "an unnamed or unexpected container: $name" >&2; exit 1 ;;
    esac ;;
  inspect) echo true ;;
  exec|rm|logs) exit 0 ;;
  *) echo "the gate called something unscripted: docker $verb" >&2; exit 1 ;;
esac
"""

# Git Bash's ps layout, so the lock helper's pid lookup works on Linux too.
PS_STUB = r"""#!/usr/bin/env bash
echo "      PID    PPID    PGID     WINPID   TTY         UID    STIME COMMAND"
echo "     4242       1    4242      99887  ?         197121 00:00:00 /usr/bin/bash"
"""

SESSION = "local_abcd1234-0000-0000-0000-000000000000"


class ImageRun:
    def __init__(self, base: Path) -> None:
        self.tree = base / "tree"
        self.state = base / "state"
        self.lock = base / "suite.lock"
        self.log = self.state / "calls.log"
        stubs = base / "stubs"
        for folder in (self.tree / "scripts", self.tree / "web", self.tree / "tests",
                       self.state, stubs):
            folder.mkdir(parents=True)
        for name in ("merge-check.sh", "smoke-test-image.sh", "write-lock-owner.sh",
                     "suite_split.py"):
            shutil.copy(ROOT / "scripts" / name, self.tree / "scripts" / name)
        shutil.copy(ROOT / "VERSION", self.tree / "VERSION")
        for name, body in (("npm", NPM_STUB), ("docker", DOCKER_STUB), ("ps", PS_STUB)):
            (stubs / name).write_bytes(body.encode())
            (stubs / name).chmod(0o755)
        self.stubs = stubs

    def __call__(self, *args: str, fail: str = "") -> subprocess.CompletedProcess[str]:
        env = {k: v for k, v in os.environ.items() if not k.startswith("MERGE_CHECK_")}
        env.update(
            PATH=f"{self.stubs}{os.pathsep}{env['PATH']}",
            MERGE_CHECK_LOCK=self.lock.as_posix(),
            MERGE_CHECK_LOCK_HELPER=(self.tree / "scripts" / "write-lock-owner.sh").as_posix(),
            STUB_STATE=self.state.as_posix(), STUB_LOG=self.log.as_posix(), STUB_FAIL=fail,
        )
        return subprocess.run(
            [bash, (self.tree / "scripts" / "merge-check.sh").as_posix(),
             "--session", SESSION, *args],
            cwd=self.tree, capture_output=True, text=True, timeout=120, env=env,
        )

    def have_dev_image(self, reports: bool = False) -> None:
        """The dev image the suite legs run in exists on the scripted docker. With reports the
        scripted parts also emit the record the judge reads, so a leg can really pass."""
        (self.state / "docking-pro_1.0.4").write_text("dev\n", encoding="utf-8")
        if reports:
            (self.state / "suite-reports").write_text("on\n", encoding="utf-8")

    @property
    def suite_runs(self) -> list[str]:
        """The docker run calls of the suite parts, in the order the gate started them."""
        return [c for c in self.calls if c.startswith("docker run")
                and re.search(r"--name \S+-suite(-pro|-enterprise)?-\d ", c)]

    @property
    def legs(self) -> list[str]:
        """The tier each suite leg was handed, once per leg, in the order the gate ran them."""
        tiers = [m[1] for c in self.suite_runs if (m := re.search(r"-e DOCKING_PRO_TIER=(\w+)", c))]
        return [t for i, t in enumerate(tiers) if i == 0 or t != tiers[i - 1]]

    @property
    def calls(self) -> list[str]:
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []


@pytest.fixture
def image_run(tmp_path: Path) -> ImageRun:
    return ImageRun(tmp_path)


@needs_bash
def test_the_image_step_builds_the_customer_image_and_gates_that_image(image_run) -> None:
    out = image_run("--only", "image")
    assert "PASS image" in out.stdout, out.stdout + out.stderr
    assert out.returncode == 2, "one green step is a partial run, not a pass"
    calls = image_run.calls
    assert calls[:3] == [
        "npm ci --silent (in web)",
        "npm run build (in web)",
        "docker build --build-arg DOCKING_PRO_BUILD_MODE=customer -t docking-pro:merge-check .",
    ], calls
    names = [c.split("--name ")[1].split()[0] for c in calls if c.startswith("docker run")]
    assert [n.rsplit("-", 1)[1] for n in names] == ["mode", "pytest", "boot"], (
        f"the release gate did not run all three of its checks: {names}")
    assert all(n.startswith("mc-abcd1234-smoke-") for n in names), (
        f"containers the lock's owner file does not describe: {names}")


@needs_bash
@pytest.mark.parametrize("broken, never_reached", [
    ("npm-ci", "docker build"),
    ("npm-run", "docker build"),
    ("build", "docker run"),
    ("smoke-pytest", "-boot"),
])
def test_any_part_of_the_image_step_failing_fails_the_gate(
    image_run, broken: str, never_reached: str,
) -> None:
    """Each command separately: a lost `|| return 1` would hide exactly one of them."""
    out = image_run("--only", "image", fail=broken)
    assert "FAIL image" in out.stdout, out.stdout + out.stderr
    assert out.returncode == 1
    assert image_run.calls, "nothing ran, so this proves nothing"
    assert not [c for c in image_run.calls if never_reached in c], image_run.calls


@needs_bash
def test_a_failed_build_is_not_rescued_by_yesterdays_image(image_run) -> None:
    (image_run.state / "docking-pro_merge-check").write_text("customer\n", encoding="utf-8")
    out = image_run("--only", "image", fail="build")
    assert "FAIL image" in out.stdout, out.stdout + out.stderr
    assert not [c for c in image_run.calls if c.startswith("docker run")], image_run.calls


LEG_PREFIXES = {"academic": "mc-abcd1234-suite", "pro": "mc-abcd1234-suite-pro",
                "enterprise": "mc-abcd1234-suite-enterprise"}


@needs_bash
def test_the_suite_runs_once_per_tier_one_after_another_inside_one_lock_hold(image_run) -> None:
    """CI runs tests/ at academic, pro and enterprise; the gate must hand each its own tier,
    in four parts each, with the second leg starting only after the first has ended."""
    image_run.have_dev_image(reports=True)
    out = image_run("--only", " ".join(step for step, _tier in TIER_LEGS))
    assert out.returncode == 2, "three green steps are a partial run, not a pass: " + out.stdout
    assert "suite tiers: academic=PASS pro=PASS enterprise=PASS" in out.stdout, out.stdout
    assert image_run.legs == [tier for _step, tier in TIER_LEGS], image_run.calls
    runs = image_run.suite_runs
    assert len(runs) == 3 * 4, runs
    names = [c.split("--name ")[1].split()[0] for c in runs]
    assert [n.rsplit("-", 1)[0] for n in names[::4]] == list(LEG_PREFIXES.values()), names
    for leg_number, (tier, prefix) in enumerate(LEG_PREFIXES.items()):
        leg_runs = runs[leg_number * 4:(leg_number + 1) * 4]
        assert sorted(c.split("SUITE_SHARD=")[1].split()[0] for c in leg_runs) == [
            "1/4", "2/4", "3/4", "4/4"], leg_runs
        for call in leg_runs:
            assert f"-e DOCKING_PRO_TIER={tier} " in call and "-p suite_split" in call, call
        for part in range(1, 5):
            name = f"{prefix}-{part}"
            assert (image_run.state / f"tier.{name}").read_text().strip() == tier
            assert (image_run.state / f"lock-held.{name}").exists(), f"{name} ran outside the lock"
    assert not (image_run.state / "overlap").exists(), "two suite legs were live at once"
    assert out.stdout.count("lock taken") == 1 and out.stdout.count("lock released") == 1
    assert "[merge-check] suite tier=enterprise: PASS" in out.stdout
    assert not image_run.lock.exists()


@needs_bash
@pytest.mark.parametrize("step, tier", TIER_LEGS)
def test_a_red_tier_fails_the_gate_names_itself_and_does_not_hide_the_others(
    image_run, step: str, tier: str,
) -> None:
    """The control for the new legs: a failure that exists at one tier only is seen at that tier."""
    image_run.have_dev_image(reports=True)
    out = image_run("--only", " ".join(s for s, _t in TIER_LEGS), fail=f"tier-{tier}")
    assert out.returncode == 1, out.stdout + out.stderr
    assert f"FAIL {step} " in out.stdout, out.stdout
    assert f"[merge-check] suite tier={tier}: FAIL (exit 1)" in out.stdout
    assert f"SUITE PROBLEM: FAILED tests/test_tier.py::test_only_red_as_{tier}" in out.stdout
    want = " ".join(f"{t}={'FAIL' if t == tier else 'PASS'}" for _s, t in TIER_LEGS)
    assert f"suite tiers: {want}" in out.stdout, out.stdout
    assert image_run.legs == [t for _s, t in TIER_LEGS], "a red leg stopped the ones after it"
    assert "Safe to merge" not in out.stdout


@needs_bash
def test_a_leg_that_cannot_start_is_a_failure_and_not_a_skip(image_run) -> None:
    """No dev image on the box: every tier leg fails; none quietly passes."""
    out = image_run("--only", " ".join(s for s, _t in TIER_LEGS))
    assert out.returncode == 1, out.stdout + out.stderr
    assert "suite tiers: academic=FAIL pro=FAIL enterprise=FAIL" in out.stdout, out.stdout


@needs_bash
@pytest.mark.parametrize("signal_name, code", [("TERM", 143), ("INT", 130)])
def test_a_signal_stops_the_gate_instead_of_only_dropping_its_lock(
    image_run, signal_name: str, code: int,
) -> None:
    """2026-12-29: TERM freed the lock and the gate ran its remaining steps without it."""
    out = image_run("--only", "image web", fail=signal_name)
    assert out.returncode == code, out.stdout + out.stderr
    assert "lock released" in out.stdout and not image_run.lock.exists()
    assert image_run.calls[-1].startswith("docker build"), (
        f"it kept working after giving up the lock: {image_run.calls}")


@needs_bash
def test_suite_parts_that_exit_0_without_running_the_tests_are_not_a_pass(image_run) -> None:
    """The scripted containers all exit 0 and report nothing: only the judge can notice."""
    (image_run.state / "docking-pro_1.0.4").write_text("dev\n", encoding="utf-8")
    (image_run.tree / "web" / "node_modules").mkdir()
    (image_run.tree / "web" / "node_modules" / "big.js").write_text("x", encoding="utf-8")
    out = image_run("--only", "suite")
    assert "FAIL suite" in out.stdout and out.returncode == 1, out.stdout + out.stderr
    assert "expected one report from each of 4 parts" in out.stdout
    runs = [c for c in image_run.calls if c.startswith("docker run")]
    assert sorted(c.split("SUITE_SHARD=")[1].split()[0] for c in runs) == [
        "1/4", "2/4", "3/4", "4/4"]
    copied = (image_run.state / "suite-tree").read_text(encoding="utf-8")
    assert "./scripts/merge-check.sh" in copied and "node_modules" not in copied


@needs_bash
def test_a_signal_during_the_suite_stops_its_containers_before_the_lock_goes(image_run) -> None:
    (image_run.state / "docking-pro_1.0.4").write_text("dev\n", encoding="utf-8")
    out = image_run("--only", "suite", fail="TERM")
    assert out.returncode == 143, out.stdout + out.stderr
    assert "docker rm -fv " + " ".join(
        f"mc-abcd1234-suite-{i}" for i in range(1, 5)) in image_run.calls, image_run.calls
    assert "lock released" in out.stdout and not image_run.lock.exists()


# --------------------------------------------------------------------------
# The owner file: other chats judge a dead hold by its times, so they must be true.
# --------------------------------------------------------------------------

TAKEN_LINE = re.compile(
    r"^taken: \d\d:\d\d:\d\d [+-]\d{4} \(= (\d\d:\d\d:\d\d) UTC\)$", re.M)
EXPECT_LINE = re.compile(
    r"^expect ~(\d+) min, about (\d\d:\d\d:\d\d) UTC\. "
    r"An overrun looks exactly like a death; it is not\.$", re.M)


def seconds(clock: str) -> int:
    hours, minutes, secs = map(int, clock.split(":"))
    return hours * 3600 + minutes * 60 + secs


def claimed(owner: str) -> tuple[str, int, int]:
    """(taken UTC, minutes, minutes between the two times); both line shapes are pinned."""
    taken, expect = TAKEN_LINE.search(owner), EXPECT_LINE.search(owner)
    assert taken and expect, f"a line other chats parse changed shape:\n{owner}"
    span = (seconds(expect[2]) - seconds(taken[1])) % 86400
    return taken[1], int(expect[1]), span // 60


@needs_bash
def test_the_owner_file_estimates_the_steps_this_run_will_do(image_run) -> None:
    def estimate(*args: str) -> int:
        (image_run.state / "owner-seen").unlink(missing_ok=True)
        image_run(*args, fail="npm-ci")  # the claim is made before the first step
        _taken, minutes, span = claimed(
            (image_run.state / "owner-seen").read_text(encoding="utf-8"))
        assert span == minutes
        return minutes

    image_run.have_dev_image(reports=True)
    one_step = estimate("--only", "image")
    # Too low makes a live run look dead (2026-12-29: 59 minutes against a claim of 30). The full
    # gate now runs the suite three times, once per tier CI runs, so its claim must grow with the
    # legs: one leg is quoted once per tier, and the whole run is never less than the three legs.
    one_leg = estimate("--only", "suite")
    assert estimate("--only", " ".join(s for s, _t in TIER_LEGS)) == 3 * one_leg
    full = estimate("--only", " ".join(STEPS))
    assert 3 * one_leg + 9 <= full <= 60, (one_leg, full)
    assert one_step < 10
    assert estimate("--only", "image", "--minutes", "17") == 17
    assert not image_run.lock.exists(), "the lock outlived the run"


def write_owner(lock: Path, stubs: Path, minutes: str, **env: str):
    return subprocess.run(
        [bash, (ROOT / "scripts" / "write-lock-owner.sh").as_posix(),
         "a job", SESSION, minutes, "mc-abcd1234-", "4242"],
        capture_output=True, text=True, timeout=60,
        env={**os.environ, "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
             "LOCK_DIR": lock.as_posix(), **env},
    )


def utc_clock(minutes_ago: int) -> str:
    return time.strftime("%H:%M:%S", time.gmtime(time.time() - minutes_ago * 60))


@needs_bash
def test_a_first_owner_file_says_now(image_run) -> None:
    image_run.lock.mkdir()
    out = write_owner(image_run.lock, image_run.stubs, "20")
    assert out.returncode == 0, out.stderr
    taken, minutes, span = claimed((image_run.lock / "owner").read_text(encoding="utf-8"))
    assert (seconds(utc_clock(0)) - seconds(taken)) % 86400 < 60
    assert (minutes, span) == (20, 20)


@needs_bash
def test_replacing_an_owner_file_keeps_when_the_lock_was_taken(image_run) -> None:
    """FORCE=1 stamped the time of writing, so correcting a long hold made it look fresh."""
    image_run.lock.mkdir()
    owner = image_run.lock / "owner"
    before = utc_clock(35)
    line = f"taken: 14:18:09 +0300 (= {before} UTC)"
    owner.write_text(f"a job\n{line}\nexpect ~30 min\n", encoding="utf-8")

    refused = write_owner(image_run.lock, image_run.stubs, "60")
    assert refused.returncode == 3, "replacing an owner file must still take FORCE=1"

    out = write_owner(image_run.lock, image_run.stubs, "60", FORCE="1")
    assert out.returncode == 0, out.stderr
    text = owner.read_text(encoding="utf-8")
    assert line in text.splitlines()
    assert claimed(text) == (before, 60, 60), "the end must count from the acquisition"
    assert "overdue" not in out.stderr

    late = write_owner(image_run.lock, image_run.stubs, "20", FORCE="1")
    assert late.returncode == 0 and "overdue" in late.stderr


@needs_bash
def test_an_unreadable_acquisition_time_is_never_replaced_by_now(image_run) -> None:
    image_run.lock.mkdir()
    owner = image_run.lock / "owner"
    owner.write_text("somebody, since about two\n", encoding="utf-8")
    then = time.time() - 50 * 60
    os.utime(owner, (then, then))
    out = write_owner(image_run.lock, image_run.stubs, "90", FORCE="1")
    assert out.returncode == 0, out.stderr
    assert "no readable taken: line" in out.stderr
    taken, _minutes, _span = claimed(owner.read_text(encoding="utf-8"))
    assert taken == time.strftime("%H:%M:%S", time.gmtime(then))


# --------------------------------------------------------------------------
# The first-hour driver, against a scripted API. No container, no machine.
# --------------------------------------------------------------------------

def load_driver():
    spec = importlib.util.spec_from_file_location("first_hour_check", DRIVER)
    module = importlib.util.module_from_spec(spec)
    sys.modules["first_hour_check"] = module
    spec.loader.exec_module(module)
    return module


GOOD_MASTER = {
    "receptors": {"VKORC1_Human": {"active": True, "pdb_id": "6WV3",
                                   "native_ligand_resname": "SWF"}},
    "ligands": {"aspirin": {"smiles": "CC(=O)Oc1ccccc1C(=O)O", "active": True}},
    "docking_params": {},
    "workflow": {},
}


# The two CSV downloads the product really has. The RAW one is what
# workspace_routes.station_export_csv writes: the pipeline's rows as stored, which carry
# the encoded Pose_Validity_Checks and no Pose_Valid (that column is derived by the
# export layer). A fake that served Pose_Valid from here would be kinder than the
# product, and could not tell a step that reads the wrong file from one that reads
# the right one.
RAW_SCREENING_CSV = (
    "ligand_name,target_name,best_affinity,Pose_Validity_Checks,target\n"
    "aspirin,VKORC1_Human,-6.6,e30=,VKORC1_Human\n"
)
# The MERGED one (exports/report.csv) opens with comment lines -- limitations, column
# captions, run caveats -- before its header row. Two of them name the columns in
# prose, as the real captions do, so a check that searched the whole body would pass.
REPORT_CSV_COMMENTS = (
    "# app_version: 1.0.4\n"
    "# Pose_Valid is False when the top-ranked pose failed a check, True when every check "
    "that ran passed, and BLANK when it was not checked.\n"
    "# Pose_Validity_Checks is the encoded map those verdicts are read from.\n"
    "# Run caveats: none recorded for this run.\n"
)


def fake_api(*, has_site: bool = True, pose_valid: str = "True", job: str = "completed",
             rows: list | None = None, export_columns: tuple = ("ligand_name", "Pose_Valid"),
             csv_header: str = "ligand_name,Pose_Valid,Pose_Validity_Checks",
             export_rows: list | None = None, detect: str = "ok",
             csv_body: str | None = None):
    """A scripted product. Each knob is one thing a real user could hit."""
    def call(method: str, path: str, body: object = None, timeout: int = 120,
             raw: bool = False):
        if method == "POST" and path == "/stations":
            return {"id": "st1"}
        if path.endswith("/onboarding/resolve"):
            return {"ok": True, "station_id": "st1", "master": GOOD_MASTER}
        if path.endswith("/first-run/status"):
            return {"has_targets": True, "has_binding_site": has_site,
                    "binding_site_targets": ["VKORC1_Human"] if has_site else []}
        if "/pockets/detect" in path:
            if detect == "refused":
                raise AssertionError("the walk must tolerate a refused detector")
            return {"pockets": [{"id": 1}], "method": "fpocket"}
        if path in ("/jobs/dry-run", "/jobs") and isinstance(body, dict):
            # The real API answers 422 unless every ligand value is a SMILES
            # string; the first scripted version of this fake accepted the
            # config's own {"active":..., "smiles":...} shape and so could not
            # catch that. A fake that is more permissive than the product tests
            # nothing about the product.
            for name, value in (body.get("ligands") or {}).items():
                if not isinstance(value, str):
                    raise AssertionError(
                        f"ligands[{name!r}] is {type(value).__name__}, not a SMILES string"
                    )
        if path == "/jobs/dry-run":
            return {"ok": True}
        if path == "/jobs":
            return {"job_id": "j1", "status": "queued"}
        if path.startswith("/jobs/"):
            return {"status": job}
        if "/results/screening" in path:
            # The RAW table: ligand_name, and no Pose_Valid -- that column is
            # derived by the export layer, not stored here.
            return {"rows": rows if rows is not None else
                    [{"ligand_name": "aspirin", "Pose_Validity_Checks": "e30="}]}
        if "/results/export" in path:
            default = [{"ligand_name": "aspirin", "Pose_Valid": pose_valid,
                        "Pose_Validity_Failures": ""}]
            return {"columns": list(export_columns),
                    "rows": default if export_rows is None else export_rows}
        if "/exports/screening.csv" in path:
            assert raw, "a CSV download must be read as text, not parsed as JSON"
            return RAW_SCREENING_CSV
        if "/exports/report.csv" in path:
            assert raw, "a CSV download must be read as text, not parsed as JSON"
            if csv_body is not None:  # the whole download, e.g. b"" from _empty_export
                return csv_body
            return REPORT_CSV_COMMENTS + csv_header + "\naspirin,True,e30=\n"
        raise AssertionError(f"the driver called something unscripted: {method} {path}")
    return call


def drive(monkeypatch, **kwargs) -> int:
    module = load_driver()
    monkeypatch.setattr(module, "call", fake_api(**kwargs))
    monkeypatch.setattr(module.time, "sleep", lambda _s: None)
    return module.main()


def drive_expecting_failure(monkeypatch, **kwargs) -> str:
    module = load_driver()
    monkeypatch.setattr(module, "call", fake_api(**kwargs))
    monkeypatch.setattr(module.time, "sleep", lambda _s: None)
    with pytest.raises(module.Fail) as excinfo:
        module.main()
    return str(excinfo.value)


def test_the_walk_passes_when_the_product_behaves(monkeypatch) -> None:
    """Without this, every failure below could be the driver being broken."""
    assert drive(monkeypatch) == 0


def test_it_fails_when_the_wizard_cannot_leave_step_two(monkeypatch) -> None:
    """F10, 2026-12-29: the shipped demo reported no binding site."""
    assert "F10" in drive_expecting_failure(monkeypatch, has_site=False)


def test_it_fails_when_poses_are_called_implausible_on_the_defaults(monkeypatch) -> None:
    """F11, 2026-12-29: flexible side-chains were read as part of the ligand."""
    assert "F11" in drive_expecting_failure(monkeypatch, pose_valid="False")


def test_a_blank_verdict_is_not_a_pass(monkeypatch) -> None:
    """Unchecked is not valid: a blank column means nobody measured."""
    message = drive_expecting_failure(
        monkeypatch,
        export_rows=[{"ligand_name": "aspirin", "Pose_Valid": "", "Pose_Validity_Failures": ""}],
    )
    assert "Blank is not pass" in message


@pytest.mark.parametrize("blank", [None, "None", "nan", float("nan"), "null"])
def test_a_null_verdict_is_not_a_pass(monkeypatch, capsys, blank) -> None:
    """The real export serves a pose nobody checked as JSON null, not as "".

    ``str(None)`` is the truthy text "None", which read as a verdict: the step
    PASSED a run in which validity never ran. Every token ``cell_text`` treats
    as blank is pinned here, and the line the step prints must say so too.
    """
    message = drive_expecting_failure(
        monkeypatch,
        export_rows=[{"ligand_name": "aspirin", "Pose_Valid": blank,
                      "Pose_Validity_Failures": blank}],
    )
    assert "Blank is not pass" in message
    lines = [line.strip() for line in capsys.readouterr().out.splitlines()
             if line.strip().startswith("aspirin: Pose_Valid=")]
    assert lines == ["aspirin: Pose_Valid=(blank)"], lines


def test_a_real_json_true_is_still_a_pass(monkeypatch) -> None:
    """Guard on the fix's other side: a verdict of True must keep passing."""
    export_rows = [{"ligand_name": "aspirin", "Pose_Valid": True, "Pose_Validity_Failures": ""}]
    assert drive(monkeypatch, export_rows=export_rows) == 0


def test_a_real_json_false_is_f11_not_blank(monkeypatch) -> None:
    """The API serves real booleans. A falsy-check fix (``str(x or "")``) would
    blank False and report "Blank is not pass" instead of the implausible-pose
    failure; this and the True test pass on the unfixed driver too, and exist
    to fail that lazy fix."""
    message = drive_expecting_failure(
        monkeypatch,
        export_rows=[{"ligand_name": "aspirin", "Pose_Valid": False,
                      "Pose_Validity_Failures": "failed: ligand geometry"}],
    )
    assert "F11" in message
    assert "Blank is not pass" not in message


def test_it_fails_when_the_job_does(monkeypatch) -> None:
    assert "failed" in drive_expecting_failure(monkeypatch, job="failed")


def test_it_fails_when_the_results_table_is_empty(monkeypatch) -> None:
    assert "empty" in drive_expecting_failure(monkeypatch, rows=[])


def test_it_fails_when_the_export_loses_the_validity_column(monkeypatch) -> None:
    """A lab that cannot see Pose_Valid cannot tell a good pose from a bad one."""
    message = drive_expecting_failure(monkeypatch, export_columns=("ligand_name", "Score"))
    assert "no Pose_Valid column" in message


def test_it_fails_when_the_downloaded_csv_drops_the_columns(monkeypatch) -> None:
    """The table and the download are two artefacts; this one is what a lab keeps."""
    message = drive_expecting_failure(monkeypatch, csv_header="ligand_name,Score")
    assert "downloaded CSV" in message


@pytest.mark.parametrize("header", [
    "ligand_name,Pose_Validity_Checks",
    "ligand_name,Pose_Validity_Failures,Pose_Validity_Checks",
    "ligand_name,Pose_Valid_old,Pose_Validity_Checks",
    "ligand_name,pose_valid,Pose_Validity_Checks",
    "",
])
def test_a_csv_header_with_pose_valid_only_inside_another_name_fails(
    monkeypatch, header
) -> None:
    """Column NAMES are compared, not substrings.

    ``Pose_Valid`` is a prefix of ``Pose_Validity_Checks``, so the old
    ``column not in header`` test over the header's text passed a download that
    had no ``Pose_Valid`` column at all. The trailing colon in the assertion
    stops it matching the longer name's own failure message. Case matters: a
    lower-case ``pose_valid`` is not the column. An empty header must fail
    cleanly, not crash the driver.
    """
    message = drive_expecting_failure(monkeypatch, csv_header=header)
    assert "downloaded CSV's header has no Pose_Valid:" in message


def test_a_csv_header_with_checks_only_inside_a_longer_name_fails(monkeypatch) -> None:
    """The second required column gets the same exactness as the first."""
    message = drive_expecting_failure(
        monkeypatch, csv_header="ligand_name,Pose_Valid,Pose_Validity_Checks_v2"
    )
    assert "downloaded CSV's header has no Pose_Validity_Checks:" in message


@pytest.mark.parametrize("header", [
    "ligand_name,Pose_Valid,Pose_Validity_Checks",
    "Pose_Validity_Checks,Pose_Valid",
    "ligand_name, Pose_Valid , Pose_Validity_Checks",
    "\ufeffPose_Valid,Pose_Validity_Checks",
    '"Pose_Valid","Pose_Validity_Checks"',
])
def test_a_csv_header_with_the_exact_columns_still_passes(monkeypatch, header) -> None:
    """Guard on the fix's other side: exact names pass in any order, with the
    whitespace around them, a leading BOM, or CSV quoting."""
    assert drive(monkeypatch, csv_header=header) == 0


def test_the_walk_downloads_the_merged_csv_and_not_the_raw_one(monkeypatch) -> None:
    """Step 8 must ask for the file a lab keeps.

    The product has two CSV downloads. ``exports/report.csv`` is the "Download
    merged CSV" button's (and the Results and first-run screens'), built with the
    derived columns; ``exports/screening.csv`` is the button labelled "Raw
    screening CSV", where Pose_Valid cannot exist. The step once asked for the
    raw one and so could only pass by the substring accident of Pose_Valid
    being a prefix of Pose_Validity_Checks. Pinning the request is the only
    test that goes red against that older, substring-matching driver, because
    the raw header still contains the text "Pose_Valid".
    """
    module = load_driver()
    scripted = fake_api()
    asked: list[str] = []

    def recording(method, path, *args, **kwargs):
        asked.append(path)
        return scripted(method, path, *args, **kwargs)

    monkeypatch.setattr(module, "call", recording)
    monkeypatch.setattr(module.time, "sleep", lambda _s: None)
    assert module.main() == 0
    downloads = [path for path in asked if "/exports/" in path]
    assert downloads == ["/stations/st1/exports/report.csv"], downloads


@pytest.mark.parametrize("body", [
    "",
    REPORT_CSV_COMMENTS,
    "# a comment with no line break after it",
])
def test_a_download_with_no_header_line_fails_cleanly(monkeypatch, body) -> None:
    """An empty export (the real route answers 200 with no bytes and an
    X-Arene-Export-Empty header) and a file of nothing but comments have no
    header. Both must be a Fail naming the download, not an IndexError out of
    the header lookup and not a pass; the comments name the columns in prose, so
    a search of the whole body would pass the second one."""
    message = drive_expecting_failure(monkeypatch, csv_body=body)
    assert "downloaded CSV's header has no Pose_Valid:" in message


def test_it_fails_when_poses_docked_but_the_export_is_empty(monkeypatch) -> None:
    """Rows docked and nothing exportable is a user-visible dead end."""
    message = drive_expecting_failure(monkeypatch, export_rows=[])
    assert "export is empty" in message


def test_a_dead_api_is_cannot_run_and_never_a_pass(monkeypatch) -> None:
    module = load_driver()

    def refuse(*_args, **_kwargs):
        raise module.CannotRun("connection refused")

    monkeypatch.setattr(module, "call", refuse)
    with pytest.raises(module.CannotRun):
        module.main()


def test_the_speed_deviations_do_not_touch_correctness_settings() -> None:
    """The one way this check could lie: quietly turning the failing setting off."""
    module = load_driver()
    assert set(module.FAST) <= {"exhaustiveness", "num_modes", "num_conformers", "dock_timeout_s"}
    source = DRIVER.read_text(encoding="utf-8")
    assert '"run_enable_flexible": True' in source
    assert '"enable_flexible": True' in source


def test_the_driver_sends_the_defaults_it_claims_to(monkeypatch) -> None:
    """Read the payload the product would receive, not the sentence above it."""
    module = load_driver()
    seen: list[dict] = []
    inner = fake_api()

    def recording(method: str, path: str, body: object = None, timeout: int = 120,
                  raw: bool = False):
        if path in ("/jobs", "/jobs/dry-run") and isinstance(body, dict):
            seen.append(body)
        return inner(method, path, body, timeout, raw)

    monkeypatch.setattr(module, "call", recording)
    monkeypatch.setattr(module.time, "sleep", lambda _s: None)
    assert module.main() == 0
    assert seen, "no job payload was sent"
    for payload in seen:
        assert payload["enable_flexible"] is True, json.dumps(payload)[:300]
        assert payload["workflow"]["run_enable_flexible"] is True


def test_every_host_mount_is_built_from_a_path_the_platform_understands() -> None:
    """A POSIX host path makes Docker DROP the bind in silence on Windows.

    2026-12-29: `-v "$(pwd)/tests:/app/tests:ro"` from Git Bash produced no
    mount, no host directory and no error -- docker run exited 0 and pytest
    reported `file or directory not found: tests/test_license_manager.py`,
    which reads exactly like an image shipped without its tests. This pins the
    conversion; it says nothing about whether the mount works, which only a
    container run can answer.
    """
    smoke = (ROOT / "scripts" / "smoke-test-image.sh").read_text(encoding="utf-8")
    assert '-v "$(pwd)/tests:/app/tests:ro"' not in smoke
    assert 'cygpath -w "$(pwd)/tests"' in smoke
    gate = GATE.read_text(encoding="utf-8")
    # The suite used to mount the tree and needed the same conversion. It now copies the tree in
    # through stdin, so the gate has no host path to convert, and must not grow one unnoticed.
    assert not re.search(r"""\s-v ["$]|--volume|type=bind""", gate)
    assert '<"$work/tree.tar"' in gate


def test_the_walk_downloads_the_structure_before_asking_about_the_site(monkeypatch) -> None:
    """A fresh demo station is config only: no structure, so no site, correctly.

    Verified in the shipped image on 2026-12-29 -- proteins/raw empty,
    _receptor_structure_path None. Asking the site question first made the walk
    report F10 against a product that was behaving properly.
    """
    module = load_driver()
    seen: list[tuple[str, object]] = []
    inner = fake_api()

    def recording(method: str, path: str, body: object = None, timeout: int = 120,
                  raw: bool = False):
        seen.append((path, body))
        return inner(method, path, body, timeout, raw)

    monkeypatch.setattr(module, "call", recording)
    monkeypatch.setattr(module.time, "sleep", lambda _s: None)
    assert module.main() == 0
    detect = [(p, b) for p, b in seen if "/pockets/detect" in p]
    assert detect, "the walk never asked for the structure"
    assert detect[0][1] == {"download_if_missing": True, "top_n": 5}
    status_at = next(i for i, (p, _b) in enumerate(seen) if "/first-run/status" in p)
    detect_at = next(i for i, (p, _b) in enumerate(seen) if "/pockets/detect" in p)
    assert detect_at < status_at, "the site question was asked before the structure arrived"


def test_a_detector_that_finds_nothing_does_not_fail_the_walk(monkeypatch) -> None:
    """The co-crystal ligand is a site in its own right -- that is the F10 fix.

    A pocket detector refusing is this product's normal behaviour on a solved
    complex, and failing the walk on it would make the gate demand the very
    thing F10 was about.
    """
    module = load_driver()
    inner = fake_api()

    def refusing_detector(method: str, path: str, body: object = None, timeout: int = 120,
                          raw: bool = False):
        if "/pockets/detect" in path:
            raise module.Fail("No pockets found")
        return inner(method, path, body, timeout, raw)

    monkeypatch.setattr(module, "call", refusing_detector)
    monkeypatch.setattr(module.time, "sleep", lambda _s: None)
    assert module.main() == 0


def test_a_verdict_row_that_cannot_be_named_says_so(monkeypatch) -> None:
    """Run 5 printed "?: Pose_Valid=True" twice: a pass nobody could attribute.

    The export's rows did not carry the raw table's `ligand_name`. A report
    that cannot name its subject should say which keys it does have, so the
    next person debugs instead of guessing.
    """
    module = load_driver()
    monkeypatch.setattr(module, "call", fake_api(
        export_columns=("Score", "Pose_Valid"),
        export_rows=[{"Score": -7.1, "Pose_Valid": "True"}],
    ))
    monkeypatch.setattr(module.time, "sleep", lambda _s: None)
    assert module.main() == 0
    assert module.row_name({"Score": -7.1}, ["Score"]).startswith("(unnamed row")
    assert module.row_name({"ligand_name": "aspirin"}, []) == "aspirin"
    assert module.row_name({"Compound_ID": "aspirin"}, ["Compound_ID"]) == "aspirin"
    assert module.row_name({"ligand_name": "nan"}, ["ligand_name"]).startswith("(unnamed row")
