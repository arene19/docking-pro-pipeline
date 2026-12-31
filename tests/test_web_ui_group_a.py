"""Group A of the review's web findings: 13#9, 14#7, 14#8.

The web app has no JavaScript test runner (`web/package.json` has only dev,
build and preview, and the repo ships no vitest or jest config), so the house
convention for web fixes in this audit has been to assert against the source
text. That is weak: it pins the shape of a fix rather than its behaviour.

Where the behaviour could be made testable it has been. 14#7's decision is a
pure function in `web/src/filterReconcile.ts`, and the tests below run it
through node. The container image has no node, so they run on the host and skip
in the container. 13#9 and 14#8 are React state-lifetime bugs that cannot
be reached without a renderer, so those remain source assertions and say so.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web" / "src"


# --------------------------------------------------------------------------
# 14#7 — the filter reconciler, exercised for real
# --------------------------------------------------------------------------


def _reconcile(previous, options, selected):
    """Run reconcileFilterSelection in node and return its result."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("no node on PATH (the container image has none; the host leg runs this)")
    source = (WEB / "filterReconcile.ts").read_text(encoding="utf-8")
    # The function is plain ES5-compatible JS once the type annotations go; strip
    # them rather than pulling a TypeScript toolchain into the Python suite.
    stripped = (
        source.replace("export function", "function")
        .replace("  previous: readonly string[] | null,\n", "  previous,\n")
        .replace("  options: readonly string[],\n", "  options,\n")
        .replace("  selected: readonly string[],\n", "  selected,\n")
        .replace("): string[] {", ") {")
    )
    assert ": readonly" not in stripped and ": string[]" not in stripped, (
        "the signature changed; update the annotation stripping in this helper"
    )
    script = (
        stripped
        + "\nconst args = JSON.parse(process.argv[1]);\n"
        + "process.stdout.write(JSON.stringify("
        + "reconcileFilterSelection(args.previous, args.options, args.selected)));\n"
    )
    payload = json.dumps({"previous": previous, "options": options, "selected": selected})
    out = subprocess.run(
        [node, "--input-type=module", "-e", script, payload],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_a_new_target_is_shown_not_silently_hidden() -> None:
    """14#7's headline case: filter to run A's target, switch to a run whose
    target is different, and every row used to vanish behind "No rows match the
    current filters"."""
    assert _reconcile(["EGFR"], ["ABL1"], ["EGFR"]) == ["ABL1"]


def test_a_new_target_appears_alongside_a_kept_one() -> None:
    """The quieter case: with several targets only the new rows disappeared."""
    assert _reconcile(["EGFR"], ["ABL1", "EGFR"], ["EGFR"]) == ["ABL1", "EGFR"]


def test_a_deselected_option_stays_deselected() -> None:
    """Reconciling must not undo the user's own filtering."""
    assert _reconcile(["ABL1", "EGFR"], ["ABL1", "EGFR"], ["EGFR"]) == ["EGFR"]


def test_an_option_that_disappeared_is_dropped() -> None:
    assert _reconcile(["ABL1", "EGFR"], ["EGFR"], ["ABL1", "EGFR"]) == ["EGFR"]


def test_everything_gone_falls_back_to_all_options() -> None:
    """A selection emptied by a data switch would filter every row out. An empty
    filter already means "everything" to the table, so fall back to that."""
    assert _reconcile(["ABL1"], ["EGFR", "KRAS"], ["ABL1"]) == ["EGFR", "KRAS"]


def test_first_run_fills_an_empty_filter_and_respects_a_set_one() -> None:
    assert _reconcile(None, ["ABL1", "EGFR"], []) == ["ABL1", "EGFR"]
    assert _reconcile(None, ["ABL1", "EGFR"], ["EGFR"]) == ["EGFR"]


def test_no_options_leaves_the_selection_alone() -> None:
    """Rows not loaded yet must not clear what the user had."""
    assert _reconcile(["EGFR"], [], ["EGFR"]) == ["EGFR"]


def test_results_page_uses_the_reconciler_for_all_three_filters() -> None:
    source = (WEB / "pages" / "ResultsPage.tsx").read_text(encoding="utf-8")
    for options, current, setter in (
        ("targetOptions", "targetFilter", "setTargetFilter"),
        ("bandOptions", "bandFilter", "setBandFilter"),
        ("statusOptions", "statusFilter", "setStatusFilter"),
    ):
        assert f"useFilterReconciler({options}, {current}, {setter});" in source, (
            f"{setter} is no longer reconciled against {options}"
        )
        assert f"!{current}.length) {setter}(" not in source, (
            f"the seed-only effect is back for {setter}; it is what hid new rows"
        )
    assert 'from "../filterReconcile"' in source


# --------------------------------------------------------------------------
# 13#9 and 14#8 — React state lifetimes, source assertions
# --------------------------------------------------------------------------


def test_wizard_handles_a_completed_job_once() -> None:
    """13#9: jobRun.status stays "completed" in app state, so remounting the
    index route re-fired the effect, forced step 5 over whatever the user was
    doing and re-POSTed publication figures."""
    source = (WEB / "pages" / "FirstRunPage.tsx").read_text(encoding="utf-8")
    assert "handledCompletionRef" in source, "nothing remembers the handled job"
    assert "const completionKey = `${jobRun.stationId}:${jobRun.jobId}:${jobRun.status}`;" in source
    assert "if (handledCompletionRef.current === completionKey) return;" in source
    # A failure must not mark the job handled, or a retry becomes impossible.
    assert "handledCompletionRef.current = null;" in source
    # The marker must outlive the page: a `useRef` is per mounted page and Layout
    # unmounts the page on every navigation, so each return re-ran the effect.
    # Controls: on the source before the fix the declaration is indented inside
    # the component and reads `handledCompletionRef = useRef`, so both fail there.
    assert re.search(r"^const handledCompletionRef\b", source, re.M), (
        "the handled-job marker is not at module scope; a per-instance ref forgets on every visit"
    )
    assert "handledCompletionRef = useRef" not in source


def test_failed_csv_parse_disarms_the_previous_ligands() -> None:
    """14#8: a failed parse left the previous CSV's ligands and counts in place,
    so "Run local batch" stayed enabled and screened the old file."""
    source = (WEB / "components" / "BatchPanel.tsx").read_text(encoding="utf-8")
    head, _, tail = source.partition("async function onCsv(")
    body = tail.partition("async function start(")[0]
    assert body.count("setLigands({})") >= 2, "onCsv must clear before parsing and on failure"
    assert body.count("setParseMeta(null)") >= 2
    before_try = body.partition("try {")[0]
    assert "setLigands({})" in before_try and "setParseMeta(null)" in before_try, (
        "clearing only in the catch leaves the stale set armed while the parse runs"
    )
    assert head  # the function is still where this test thinks it is
