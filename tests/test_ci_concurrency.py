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

import re
from pathlib import Path

import pytest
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


# ---- behaviour: evaluate the two expressions for the events that matter ----------
#
# The string checks above pin a shape. These EVALUATE the workflow's own expressions,
# with GitHub's `&&` / `||` / `==` semantics, for pushes to main and tags and for pull
# requests, so "a main or tag push is never cancelled and never shares a group" is
# checked as behaviour. The evaluator knows only the operators this block uses and
# raises on anything else, so an edit that outgrows it fails loudly, not vacuously.

def _operand(token: str, ctx: dict[str, str]):
    token = token.strip()
    if len(token) >= 2 and token[0] == token[-1] == "'":
        return token[1:-1]
    if token in ctx:
        return ctx[token]
    raise AssertionError(f"evaluator does not know {token!r}; extend it deliberately")


def _evaluate(expression: str, ctx: dict[str, str]):
    """`a || b`, `a && b`, `a == 'x'` with GitHub semantics (&& binds tighter than ||)."""
    result = None
    for alternative in expression.split("||"):
        value = None
        for conjunct in alternative.split("&&"):
            if "==" in conjunct:
                left, right = conjunct.split("==")
                value = _operand(left, ctx) == _operand(right, ctx)
            elif "!=" in conjunct or any(op in conjunct for op in "<>!()"):
                raise AssertionError(f"evaluator does not know {conjunct!r}")
            else:
                value = _operand(conjunct, ctx)
            if not value:
                break
        result = value
        if value:
            return value
    return result


def _render(template: str, ctx: dict[str, str]) -> str:
    """Fill every ${{ ... }} in a group/cancel template."""
    return re.sub(
        r"\$\{\{(.*?)\}\}", lambda m: str(_evaluate(m.group(1), ctx)), str(template)
    )


def _ctx(event: str, ref: str, run_id: int) -> dict[str, str]:
    return {
        "github.workflow": "CI",
        "github.event_name": event,
        "github.ref": ref,
        "github.run_id": str(run_id),
    }


def _group(event: str, ref: str, run_id: int) -> str:
    return _render(_concurrency()["group"], _ctx(event, ref, run_id))


def _cancels(event: str, ref: str, run_id: int) -> bool:
    return _render(_concurrency()["cancel-in-progress"], _ctx(event, ref, run_id)) == "True"


@pytest.mark.parametrize(
    "event, ref",
    [("push", "refs/heads/main"), ("push", "refs/heads/master"), ("push", "refs/tags/v1.2.3")],
)
def test_a_main_or_tag_push_is_never_cancelled_and_never_shares_a_group(event, ref) -> None:
    assert _cancels(event, ref, 101) is False
    # Two runs for the same ref must not land in one group: a non-cancelling group still
    # replaces the older PENDING run when a third arrives.
    assert len({_group(event, ref, rid) for rid in (101, 102, 103)}) == 3


def test_a_superseded_pull_request_run_is_cancelled_and_another_pr_is_not_touched() -> None:
    pr7 = "refs/pull/7/merge"
    assert _cancels("pull_request", pr7, 201) is True
    assert _group("pull_request", pr7, 201) == _group("pull_request", pr7, 202)
    assert _group("pull_request", pr7, 201) != _group("pull_request", "refs/pull/8/merge", 203)
    # A PR group can never equal a main or tag group.
    assert _group("pull_request", pr7, 201) not in {
        _group("push", "refs/heads/main", 204),
        _group("push", "refs/tags/v1.2.3", 205),
    }
