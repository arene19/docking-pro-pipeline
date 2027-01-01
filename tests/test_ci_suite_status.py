"""What ``merge-check.sh --ci`` accepts as a green suite, and which changes it calls light.

Every refusal is a way a PASS could otherwise be printed for a commit CI never passed. No git
and no network, so these run everywhere, CI included; the gate itself is driven end to end in
tests/test_merge_check_ci.py.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess
from pathlib import Path

import pytest
from _bash import resolve_posix_bash

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "ci_suite_status", ROOT / "scripts" / "ci_suite_status.py")
judge = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(judge)

SHA = "a" * 40
JOBS = judge.REQUIRED_JOBS


def run(**over: object) -> dict:
    return {"id": 77, "run_number": 5, "head_sha": SHA, "event": "pull_request",
            "status": "completed", "conclusion": "success", **over}


def job(name: str, **over: object) -> dict:
    return {"name": name, "run_id": 77, "head_sha": SHA, "conclusion": "success",
            "runner_name": "GitHub Actions 1", **over}


def test_a_green_run_with_every_tier_is_accepted() -> None:
    assert judge.pick_run(SHA, {"workflow_runs": [run()]}) == 77
    line = judge.check_jobs(SHA, {"jobs": [job(n) for n in JOBS] + [job("e2e")]})
    assert line.startswith(f"run 77 on {SHA[:12]}") and all(n in line for n in JOBS)


@pytest.mark.parametrize("runs, why", [
    ([], "no CI run"),
    ([run(head_sha="0" * 40)], "no CI run"),
    ([run(event="schedule")], "no CI run"),
    ([run(status="in_progress", conclusion=None)], "is in_progress"),
    ([run(conclusion="failure")], "ended failure"),
    ([run(conclusion="cancelled")], "ended cancelled"),
    ([run(), run(id=78, run_number=6, conclusion="failure")], "run 78 ended failure"),
    ([run(id=78, run_number=6, status="queued", conclusion=None), run()], "run 78 is queued"),
])
def test_a_run_that_does_not_vouch_for_this_commit_is_refused(runs: list, why: str) -> None:
    with pytest.raises(judge.NotGreen, match=why):
        judge.pick_run(SHA, {"workflow_runs": runs})


@pytest.mark.parametrize("name", JOBS)
@pytest.mark.parametrize("over, why", [
    (None, "found 0"),
    ({"conclusion": "skipped"}, "ended skipped"),
    ({"runner_name": ""}, "has no runner"),
    ({"head_sha": "0" * 40}, "ran on 0000"),
])
def test_each_tier_must_have_really_run(name: str, over: dict | None, why: str) -> None:
    """A green run can hide a job that was skipped, renamed away or never given a runner."""
    jobs = [job(n) for n in JOBS if n != name] + ([] if over is None else [job(name, **over)])
    with pytest.raises(judge.NotGreen, match=why):
        judge.check_jobs(SHA, {"jobs": jobs})


def test_the_required_jobs_are_the_tiers_ci_runs() -> None:
    """A tier added to or renamed in the workflow must be added here too."""
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    tiers = re.search(r"^  test:\n.*?tier: \[([^\]]+)\]", ci, re.S | re.M)[1].split(",")
    assert sorted(JOBS) == sorted(f"test ({t.strip()})" for t in tiers)


LIGHT = ["tests/test_wording.py", "docs/reviews/a.md", "docs/validation/2027/x.json",
         "docs/decisions/a.md"]
HEAVY = [
    "src/app.py", "web/src/a.tsx", "scripts/x.sh", "Dockerfile", "requirements.txt", "CLAUDE.md",
    "docs/START_HERE_ACADEMIC.md",      # ships in the customer pack
    "docs/reviews-not/x.md", "tests/conftest.py", "tests/_bash.py", "tests/data/test_x.py",
    "tests/test_license_manager.py", "tests/test_customer_deploy_boot.py",  # the image step runs them
    '"docs/reviews/\\303\\251.md"',     # git quotes an unusual name: unknown means heavy
]


@pytest.mark.skipif(resolve_posix_bash() is None, reason="no bash on PATH")
def test_exactly_the_files_that_cannot_reach_the_product_are_light() -> None:
    gate = (ROOT / "scripts" / "merge-check.sh").read_text(encoding="utf-8")
    function = re.search(r"^reaches_product\(\) \{\n.*?^\}\n", gate, re.S | re.M)[0]
    script = function + 'for f in "$@"; do reaches_product "$f" || printf "%s\\n" "$f"; done\n'
    out = subprocess.run([resolve_posix_bash(), "-c", script, "_", *LIGHT, *HEAVY], cwd=ROOT,
                         capture_output=True, text=True, timeout=60)
    assert out.stdout.splitlines() == LIGHT, out.stdout + out.stderr
