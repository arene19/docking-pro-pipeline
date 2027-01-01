"""Tests for ``merge-check.sh --ci``: GitHub's suite run stands in for the local one.

The danger is a PASS nobody earned. What counts as green, and which paths are light, are
pinned without git in tests/test_ci_suite_status.py; here the gate is shown to ask both, to
refuse before the lock and before any step, and to say what it skipped.

The gate, the stamp and the judge are the shipped files, run from a scratch clone; only
``gh``, ``npm``, ``docker`` and the other python calls are scripted. Needs git and bash, so
like tests/test_tree_stamp.py it skips in the container and runs in the gate's ``rules`` step.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from test_tree_stamp import (  # noqa: F401 - scratch is a fixture
    SCRIPTS, STUB_LOGGER, Gate, Ran, Scratch, needs_git_and_bash, scratch, write_stub,
)

pytestmark = needs_git_and_bash
JOBS = ("test (academic)", "test (pro)", "test (enterprise)")
SMOKE = "#!/usr/bin/env bash\n# runs tests/test_in_the_image.py\nexit 0\n"

GH_STUB = "#!/usr/bin/env bash\n" + STUB_LOGGER + r"""[ "$1" = api ] || exit 9
case "$2" in
  */workflows/ci.yml/runs?head_sha=*) cat "$GH_RUNS" ;;
  */actions/runs/77/jobs?*) cat "$GH_JOBS" ;;
  *) echo "unscripted: gh $*" >&2; exit 9 ;;
esac
"""
# The judge runs for real; every other python call is a step, logged and green.
PYTHON_STUB = "#!/usr/bin/env bash\n" + r"""case "$*" in
  *ci_suite_status.py*) exec "$REAL_PYTHON" "$@" ;;
  *test_git_guard.py*) [ -z "${STUB_KILL_RULES:-}" ] || kill -9 "$PPID" ;;
esac
""" + STUB_LOGGER + '[ -z "${STUB_FAIL:-}" ] || exit 1\nexit 0\n'


class CiGate:
    """A branch with one commit, and a GitHub that says what the test tells it to."""

    def __init__(self, scratch: Scratch, base: Path) -> None:
        self.scratch, self.base = scratch, base
        self.gate = Gate(scratch, base)
        write_stub(self.gate.stubs, "gh", GH_STUB)
        write_stub(self.gate.stubs, "python", PYTHON_STUB)
        scratch._put(scratch.seed / "scripts" / "ci_suite_status.py",
                     (SCRIPTS / "ci_suite_status.py").read_bytes())
        scratch._put(scratch.seed / "scripts" / "smoke-test-image.sh", SMOKE.encode())
        scratch.advance()
        self.tree = scratch.clone("work")

    def change(self, *paths: str) -> None:
        for path in paths:
            self.scratch.commit(self.tree, path)

    @property
    def sha(self) -> str:
        return self.scratch.git(self.tree, "rev-parse", "HEAD")

    def run(self, **over: object) -> dict:
        return {"id": 77, "run_number": 5, "head_sha": self.sha, "event": "pull_request",
                "status": "completed", "conclusion": "success", **over}

    def job(self, name: str, **over: object) -> dict:
        return {"name": name, "run_id": 77, "head_sha": self.sha, "conclusion": "success",
                "runner_name": "GitHub Actions 1", **over}

    def __call__(self, *args: str, runs: list | None = None, jobs: list | None = None,
                 raw: str | None = None, **env: str) -> Ran:
        runs = [self.run()] if runs is None else runs
        jobs = [self.job(n) for n in JOBS] if jobs is None else jobs
        (self.base / "runs.json").write_text(
            raw if raw is not None else json.dumps({"workflow_runs": runs}), encoding="utf-8")
        (self.base / "jobs.json").write_text(json.dumps({"jobs": jobs}), encoding="utf-8")
        return self.gate(self.tree, "--ci", *args, REAL_PYTHON=Path(sys.executable).as_posix(),
                         GH_RUNS=(self.base / "runs.json").as_posix(),
                         GH_JOBS=(self.base / "jobs.json").as_posix(), **env)

    @property
    def steps_called(self) -> list[str]:
        return [c for c in self.gate.calls if not c.startswith("gh ")]


@pytest.fixture
def ci(scratch: Scratch, tmp_path: Path) -> CiGate:  # noqa: F811
    return CiGate(scratch, tmp_path)


def assert_no_ci(ci: CiGate, done: Ran, why: str) -> None:
    assert done.rc == 78, f"{done.rc}\n{done.out}\n{done.err}"
    assert why in done.err and "nothing was run" in done.err, done.err
    assert "PASS" not in done.out and "========" not in done.out, done.out
    assert ci.steps_called == [], ci.steps_called


def test_a_product_change_with_green_ci_runs_every_local_step_but_the_suite(ci: CiGate) -> None:
    ci.change("src/app.py")
    done = ci()
    assert done.rc == 0, done.out + done.err
    assert "PASS: every step ran and passed" in done.out
    assert f"PASS suite (GitHub CI run 77 on {ci.sha[:12]}" in done.out
    for step in ("rules", "web", "image", "first-hour"):
        assert f"PASS {step} (from" in done.out, done.out
    assert not [c for c in ci.steps_called if "-suite" in c], "the local suite ran too"
    assert "lock taken" in done.out and "lock released" in done.out


def test_a_tests_and_records_change_is_light_and_takes_no_lock(ci: CiGate) -> None:
    ci.change("tests/test_wording.py", "docs/reviews/note.md")
    ci.gate.hold()  # somebody else has the machine: a light run must not care
    done = ci()
    assert done.rc == 0, done.out + done.err
    assert "PASS (light)" in done.out and "SKIP web image first-hour" in done.out
    assert "every step ran" not in done.out, "it must not claim the skipped steps"
    assert not [c for c in ci.steps_called if c.startswith(("npm", "docker"))], ci.steps_called
    assert any("test_merge_check_ci.py" in c for c in ci.steps_called), "rules did not run"


def test_moving_a_product_file_into_the_records_is_not_light(ci: CiGate) -> None:
    """A rename shows only its new name unless it is split, and the old one left src/."""
    ci.scratch.commit(ci.scratch.seed, "src/gone.py", "a\nb\nc\n")
    ci.scratch.git(ci.scratch.seed, "push", "-q", "origin", "HEAD:main")
    ci.scratch.git(ci.tree, "pull", "-q", "--ff-only")
    (ci.tree / "docs/reviews").mkdir(parents=True)
    ci.scratch.git(ci.tree, "mv", "src/gone.py", "docs/reviews/gone.py")
    ci.scratch.git(ci.tree, "commit", "-q", "-m", "move")
    assert "SKIP" not in ci().out


def test_a_light_run_still_fails_when_rules_fails(ci: CiGate) -> None:
    ci.change("tests/test_wording.py")
    done = ci(STUB_FAIL="1")
    assert done.rc == 1 and "FAIL rules" in done.out and "Safe to merge" not in done.out


def test_rules_beside_the_other_steps_still_fails_the_gate_if_it_dies_without_a_word(
    ci: CiGate,
) -> None:
    """It runs in the background there, so no exit status reaches the gate unless it asks."""
    ci.change("src/app.py")
    done = ci(STUB_KILL_RULES="1")
    assert "PASS web (from" in done.out and "PASS first-hour (from" in done.out, done.out
    assert "FAIL rules" in done.out and "exit unknown" in done.out, done.out
    assert done.rc == 1 and "Safe to merge" not in done.out


def test_ci_that_does_not_vouch_for_the_commit_refuses_the_gate(ci: CiGate) -> None:
    """Both questions the gate asks, wired up; every way to say no is in test_ci_suite_status.py."""
    ci.change("tests/test_wording.py")
    assert_no_ci(ci, ci(runs=[ci.run(conclusion="failure")]), "ended failure")
    assert_no_ci(ci, ci(jobs=[ci.job(JOBS[0]), ci.job(JOBS[1])]), "found 0")
    assert_no_ci(ci, ci(raw="<html>502</html>"), "could not be read")


def test_a_change_to_ci_cannot_be_vouched_for_by_ci(ci: CiGate) -> None:
    ci.change(".github/workflows/ci.yml")
    assert_no_ci(ci, ci(), "edits CI itself")


def test_ci_cannot_be_combined_with_a_flag_that_weakens_it(ci: CiGate) -> None:
    for flag in (("--quick",), ("--only", "rules"), ("--allow-behind",), ("--allow-dirty",)):
        done = ci(*flag)
        assert done.rc == 64 and "--ci is a full gate" in done.err, flag
    assert ci.gate.calls == []


def test_a_stale_tree_is_refused_before_ci_is_even_asked(ci: CiGate) -> None:
    ci.change("tests/test_wording.py")
    ci.scratch.advance()
    done = ci()
    assert done.rc == 76 and ci.gate.calls == [], done.err


def test_without_ci_the_gate_never_asks_github_and_runs_the_suite_itself(ci: CiGate) -> None:
    ci.change("tests/test_wording.py")
    done = ci.gate(ci.tree, REAL_PYTHON=Path(sys.executable).as_posix())
    assert done.rc == 0, done.out + done.err
    assert not [c for c in ci.gate.calls if c.startswith("gh ")]
    assert [c for c in ci.gate.calls if c.startswith("docker run") and "-suite" in c]
