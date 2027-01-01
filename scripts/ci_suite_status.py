"""Did GitHub CI pass on exactly this commit? Judges JSON that ``merge-check.sh --ci`` fetched.

    gh api .../actions/workflows/ci.yml/runs?head_sha=<sha>  |  python -I ci_suite_status.py run <sha>
    gh api .../actions/runs/<id>/jobs?per_page=100           |  python -I ci_suite_status.py jobs <sha>

``run`` prints the id of the newest CI run on <sha>; ``jobs`` prints one line of evidence.
Exit 0 is a yes. Anything else is a no, with the reason on stderr: no run, still running, red,
a job missing, or a job no runner picked up (what a billing block looks like).

A pull_request run tests the PR merged into main as it was THEN. That is this commit's own tree
only because merge-check has already refused a tree that is behind origin/main: a head that
contains main merges into any earlier main as itself.
"""

from __future__ import annotations

import json
import sys

REQUIRED_JOBS = ("test (academic)", "test (pro)", "test (enterprise)")
EVENTS = ("pull_request", "push")


class NotGreen(Exception):
    """CI does not vouch for this commit; the message says why."""


def pick_run(sha: str, payload: dict) -> int:
    runs = [r for r in payload.get("workflow_runs", [])
            if r.get("head_sha") == sha and r.get("event") in EVENTS]
    if not runs:
        raise NotGreen(f"no CI run for {sha[:12]}: push the commit and open its PR")
    # The newest run decides: an older green one does not outvote a newer red one.
    run = max(runs, key=lambda r: r["run_number"])
    if run.get("status") != "completed":
        raise NotGreen(f"CI run {run['id']} is {run.get('status')}: wait for it to finish")
    if run.get("conclusion") != "success":
        raise NotGreen(f"CI run {run['id']} ended {run.get('conclusion')}")
    return run["id"]


def check_jobs(sha: str, payload: dict) -> str:
    jobs = payload.get("jobs", [])
    for name in REQUIRED_JOBS:
        found = [j for j in jobs if j.get("name") == name]
        if len(found) != 1:
            raise NotGreen(f"expected one job called {name!r}, found {len(found)}")
        job = found[0]
        if job.get("head_sha") != sha:
            raise NotGreen(f"{name} ran on {job.get('head_sha')}, not {sha}")
        if job.get("conclusion") != "success":
            raise NotGreen(f"{name} ended {job.get('conclusion')}")
        if not job.get("runner_name"):
            raise NotGreen(f"{name} has no runner, so it did not run")
    return f"run {jobs[0].get('run_id')} on {sha[:12]}: " + ", ".join(REQUIRED_JOBS)


def main(argv: list[str]) -> int:
    if len(argv) != 2 or argv[0] not in ("run", "jobs"):
        print("usage: ci_suite_status.py run|jobs <full sha>  (JSON on stdin)", file=sys.stderr)
        return 64
    try:
        payload = json.load(sys.stdin)
        print(pick_run(argv[1], payload) if argv[0] == "run" else check_jobs(argv[1], payload))
    except NotGreen as why:
        print(why, file=sys.stderr)
        return 1
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        print(f"GitHub's answer could not be read: {exc!r}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
