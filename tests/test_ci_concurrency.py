"""ci.yml cancels a superseded pull-request run and never a main or tag run.

GitHub Actions minutes ran out on 2027-01-01 after pushes a minute or two apart each
started a full ~88 min run. The ``concurrency`` block in ci.yml stops paying for a run
the next push makes pointless, but only for ``pull_request``: a run for main or a tag
is that merge's or release's verdict. A group that is not cancelling still keeps one
pending run and cancels the OLDER pending one when a third arrives, so outside
``pull_request`` the group must be unique per run as well, not merely non-cancelling.

These read the workflow as text: the expressions are evaluated by GitHub, so the checks
pin the shape that was reasoned through (see the PR body), not GitHub's behaviour.
"""

from __future__ import annotations

from pathlib import Path

import yaml

CI = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml"


def _concurrency() -> dict:
    block = yaml.safe_load(CI.read_text(encoding="utf-8")).get("concurrency")
    assert isinstance(block, dict), "ci.yml has no workflow-level concurrency block"
    return block


def test_cancel_in_progress_is_an_expression_on_pull_request_only() -> None:
    cancel = _concurrency()["cancel-in-progress"]
    # A literal `true` would cancel main and tag runs too.
    assert isinstance(cancel, str), f"cancel-in-progress must be an expression, got {cancel!r}"
    assert "github.event_name == 'pull_request'" in cancel
    assert "!=" not in cancel and "||" not in cancel


def test_group_is_per_pull_request_but_unique_per_run_otherwise() -> None:
    group = _concurrency()["group"]
    assert "github.workflow" in group
    # Same PR -> same group (so the older run is cancelled); anything else -> run id.
    assert "github.event_name == 'pull_request' && github.ref || github.run_id" in group
    # `github.ref` alone would put every push to main in one group, where a third
    # queued run cancels the second.
    assert group.count("github.ref") == 1
