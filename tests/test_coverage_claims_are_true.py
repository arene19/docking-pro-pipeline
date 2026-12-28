"""A test that names a set of callers must not count one it could not import.

Why this file exists
--------------------
``tests/test_tier_downgrade_disclosure_real_callers.py`` has a test called
``test_academic_plip_request_is_disclosed_through_every_shipped_caller``. The
name asserts completeness. It parametrises over a ``CALLERS`` table of three
entries, and two of them -- ``api_payload`` and ``api_request_dict`` -- import
``docking_pro.api.server``, which imports ``api/job_store.py``, which does
``import fcntl`` at module scope (``job_store.py:5``). ``fcntl`` is POSIX-only,
so on Windows those two cannot be imported at all and the claim covers one
caller out of three.

That is not a bug in the product: the API only ever runs on Linux, and the
Docker-free Windows route bundles a WSL distribution for exactly this reason.
The problem is what the suite *says*. Nine other test files in this repo
declare their ``fcntl`` dependence with a ``skipif`` or an ``importorskip`` and
a reason; this one declares nothing, so its six parametrisations fail on
Windows and land in the pile of known host failures that everybody has learned
to excuse. **An excused baseline failure is where a real regression hides**,
because the next failure in that pile looks exactly like the last one.

A pass count cannot catch this. "N passed" is a fact about the parametrisations
that ran, and a skipped, errored or deselected parameter leaves no trace in it.
So the completeness a test's name claims has to be asserted by a test of its
own, which is what this file is. The rule it mechanises:

    A test may cover fewer callers than it names, but the suite must say so
    out loud and the shortfall must be written down with a reason. Silence,
    and a count that cannot distinguish "covered" from "never ran", is what
    turns a platform gap into a coverage claim nobody checked.

An import that resolves is not a test that ran, so the claiming test is also run
here, in a child session, and every caller this host can import has to come back
as something other than skipped.

What it does not see: only the tests registered in ``CLAIMS`` are held to this. A
new test that names a complete set is not covered until somebody registers it.

It is deliberately additive: it reads the claiming module and changes nothing
in it, so it cannot collide with work in flight.
"""

from __future__ import annotations

import ast
import importlib
import inspect
import json
import os
import subprocess
import sys
import textwrap
import warnings
from pathlib import Path
from typing import Callable

import pytest

#: Each entry is a claim some test makes about covering a complete set:
#: module to import, the attribute holding the set, the claim in words, and the
#: test that makes it, parametrised by the set's keys.
CLAIMS: dict[str, tuple[str, str, str]] = {
    "tests.test_tier_downgrade_disclosure_real_callers": (
        "CALLERS",
        "a tier downgrade is disclosed through every shipped caller",
        "test_academic_plip_request_is_disclosed_through_every_shipped_caller",
    ),
}

_WINDOWS = sys.platform == "win32"

#: Entries that genuinely cannot be exercised in some environments, with the
#: reason. Keyed ``"<module attribute>::<entry>"``. A declaration here is not a
#: way to make the guard quiet: the gap is still announced in the run output by
#: ``test_the_shortfall_is_announced_in_the_run_output``. It is a way to make
#: the shortfall deliberate and attributable instead of inferred from a pile of
#: red. ``test_a_declared_gap_has_not_quietly_been_fixed`` deletes it for you
#: when the gap closes.
#:
#: Each value is ``(does this host have the gap, reason)``. A gap that belongs to
#: a platform has to say which: declared unconditionally, these two failed the
#: staleness test in the Linux container, where fcntl exists and both callers
#: import.
_PLATFORM_GAPS: dict[str, tuple[bool, str]] = {
    "CALLERS::api_payload": (
        _WINDOWS,
        "docking_pro.api.server imports api/job_store.py, which does "
        "`import fcntl` at module scope (job_store.py:5). fcntl is POSIX-only, "
        "so this caller cannot be imported on Windows. The API always runs on "
        "Linux -- the Docker-free Windows route bundles a WSL distribution -- "
        "so the gap is in this host's coverage, not in the product."
    ),
    "CALLERS::api_request_dict": (
        _WINDOWS,
        "Same fcntl dependence as api_payload: docking_pro.api.server is "
        "unimportable on Windows, so job recovery/resume cannot be exercised "
        "here either."
    ),
}

#: The gaps this host actually has. Empty on Linux, where both callers
#: import: the refusal test then requires exactly that, and the staleness
#: test has nothing to hold stale.
UNEXERCISABLE: dict[str, str] = {
    key: reason for key, (gap_is_here, reason) in _PLATFORM_GAPS.items() if gap_is_here
}


def _imports_of(builder: Callable) -> list[str]:
    """The modules a caller's builder imports, read from its source.

    Read rather than executed: a builder may have side effects, and the
    question here is only whether its imports resolve.
    """
    # dedent, not cleandoc: a nested builder's source is indented, and
    # cleandoc does not make a `def` block parseable.
    tree = ast.parse(textwrap.dedent(inspect.getsource(builder)))
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            modules.append(node.module)
        elif isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
    return modules


def _why_not_exercisable(builder: Callable) -> str | None:
    """``None`` when every module the builder imports resolves here.

    ``importlib.util.find_spec`` is not enough: for ``docking_pro.api.server``
    it imports the parent package only, finds a spec, and reports the module as
    importable when importing it raises. The import has to be attempted.
    """
    for module in _imports_of(builder):
        try:
            importlib.import_module(module)
        except ImportError as exc:  # ModuleNotFoundError included
            return f"{module}: {type(exc).__name__}: {exc}"
    return None


def _survey() -> dict[str, dict[str, str | None]]:
    """``{attribute: {entry: reason-it-cannot-run or None}}`` for every claim."""
    results: dict[str, dict[str, str | None]] = {}
    for module_name, (attribute, _claim, _test) in CLAIMS.items():
        try:
            module = importlib.import_module(module_name)
        except pytest.skip.Exception as exc:
            # Left alone, the skip would become this file's own: green, silent.
            pytest.fail(f"{module_name} skips itself on import, so it proves nothing here: {exc}")
        collection = getattr(module, attribute, None)
        assert isinstance(collection, dict) and collection, (
            f"{module_name} has no non-empty `{attribute}` to check. If it was "
            "renamed, update CLAIMS -- a guard that finds nothing passes for "
            "the wrong reason."
        )
        results[attribute] = {
            entry: _why_not_exercisable(builder) for entry, builder in collection.items()
        }
    return results


ROOT = Path(__file__).resolve().parents[1]

#: Runs one test in a session of its own and prints ``{parameter: outcome}``.
_CHILD = """
import json, sys
import pytest

class Recorder:
    outcomes = {}
    def pytest_runtest_logreport(self, report):
        name = report.nodeid.partition("[")[2].rstrip("]")
        if report.outcome != "passed" or name not in self.outcomes:
            self.outcomes[name] = report.outcome

pytest.main([sys.argv[1], "-q", "-p", "no:cacheprovider"], plugins=[Recorder()])
print("\\nOUTCOMES " + json.dumps(Recorder.outcomes))
"""


def _outcomes_of(test_id: str) -> dict[str, str]:
    """``{parameter: "passed" | "failed" | "skipped"}`` for one parametrised test.

    A child session, so the answer does not depend on what the outer run
    selected or on this file sorting before the one it audits. A module that
    skips itself collects nothing and comes back empty.
    """
    env = {key: value for key, value in os.environ.items() if key != "PYTEST_ADDOPTS"}
    child = subprocess.run(
        [sys.executable, "-c", _CHILD, test_id],
        cwd=ROOT,
        env=env,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=600,
    )
    reported = [line for line in child.stdout.splitlines() if line.startswith("OUTCOMES ")]
    assert reported, f"the child session for {test_id} reported nothing:\n{child.stdout}{child.stderr}"
    return json.loads(reported[-1].removeprefix("OUTCOMES "))


# --------------------------------------------------------------- the controls


def test_the_guard_finds_the_collection_and_something_that_works() -> None:
    """Positive control: the probe can find entries, and can call one clean.

    An empty result is evidence of absence only once the probe has been shown
    able to find something. If every entry came back unexercisable, the likely
    fault is in this file, not in the suite it is auditing.
    """
    survey = _survey()
    assert survey, "no claims surveyed at all"
    for attribute, entries in survey.items():
        assert entries, f"{attribute} surveyed as empty"
        assert any(reason is None for reason in entries.values()), (
            f"every entry of {attribute} came back unexercisable: "
            f"{entries!r}. Suspect this guard before believing that."
        )


def test_the_guard_can_fail() -> None:
    """Negative control: an import that cannot resolve is reported as such."""

    def _pretend_caller(enable: bool) -> dict:
        from docking_pro.api.a_module_that_does_not_exist import thing  # noqa: F401

        return {}

    reason = _why_not_exercisable(_pretend_caller)
    assert reason is not None and "a_module_that_does_not_exist" in reason, reason


def test_the_child_session_tells_a_skip_from_a_run(tmp_path: Path) -> None:
    """Both controls for ``_outcomes_of``: every kind of outcome, exactly."""
    sample = tmp_path / "test_sample.py"
    sample.write_text(
        textwrap.dedent(
            """
            import pytest

            @pytest.mark.parametrize(
                "case",
                ["runs", "breaks", "skips_inside", pytest.param("marked", marks=pytest.mark.skip)],
            )
            def test_sample(case):
                if case == "skips_inside":
                    pytest.skip("control")
                assert case == "runs"
            """
        ),
        encoding="utf-8",
    )
    assert _outcomes_of(f"{sample}::test_sample") == {
        "runs": "passed",
        "breaks": "failed",
        "skips_inside": "skipped",
        "marked": "skipped",
    }


# ------------------------------------------------------------------ the rule


def test_no_claim_counts_a_caller_it_could_not_import() -> None:
    """The refusal. An undeclared shortfall fails here, by name."""
    undeclared: list[str] = []
    for attribute, entries in _survey().items():
        for entry, reason in entries.items():
            if reason is None:
                continue
            if f"{attribute}::{entry}" not in UNEXERCISABLE:
                undeclared.append(f"  {attribute}::{entry} -- {reason}")

    assert not undeclared, (
        "these entries cannot be imported in this environment, so the tests "
        "parametrised over them cover nothing for those entries, and nothing "
        "says so:\n" + "\n".join(undeclared) + "\n\n"
        "Either make them importable, or add each to UNEXERCISABLE with the "
        "reason. Do not leave it to a reader to notice that 'N passed' did not "
        "include them."
    )


def test_every_caller_that_can_run_here_did_run() -> None:
    """An importable caller whose test is skipped is not covered either.

    A failure is left alone: the claiming test already reports that itself.
    """
    survey = _survey()
    unproved: list[str] = []
    for module_name, (attribute, claim, test) in CLAIMS.items():
        outcomes = _outcomes_of(f"{module_name.replace('.', '/')}.py::{test}")
        for entry, reason in survey[attribute].items():
            outcome = outcomes.get(entry, "not collected")
            if reason is None and outcome not in ("passed", "failed"):
                unproved.append(f"  {attribute}::{entry} -- {outcome} in {test}")
        assert not unproved, (
            f"the claim '{claim}' is not proved for callers this host can "
            "import, because their test did not run:\n" + "\n".join(unproved)
        )


def test_a_declared_gap_has_not_quietly_been_fixed() -> None:
    """Staleness: a declaration that outlives its gap understates coverage."""
    survey = _survey()
    stale = [
        key
        for key in UNEXERCISABLE
        for attribute, entry in [key.split("::", 1)]
        if attribute in survey and entry in survey[attribute] and survey[attribute][entry] is None
    ]
    assert not stale, (
        f"{stale} can be exercised here now. Remove the entries from "
        "UNEXERCISABLE so the claim counts them again."
    )


def test_the_shortfall_is_announced_in_the_run_output() -> None:
    """A declared gap is stated by the run, not left to be inferred.

    This is the difference between this guard and a comment. The warning
    reaches pytest's warnings summary on every run, so a reader of the output
    learns which callers the green did not include, in the output itself.
    """
    announced: list[str] = []
    for attribute, entries in _survey().items():
        missing = sorted(entry for entry, reason in entries.items() if reason is not None)
        if not missing:
            continue
        claim = next(c for a, c, _test in CLAIMS.values() if a == attribute)
        message = (
            f"COVERAGE SHORTFALL: {len(entries) - len(missing)} of {len(entries)} "
            f"{attribute} exercised in this environment. Not covered: "
            f"{', '.join(missing)}. The claim '{claim}' is therefore proved "
            f"here only for {', '.join(sorted(set(entries) - set(missing)))}."
        )
        warnings.warn(message, UserWarning, stacklevel=1)
        announced.append(message)

    if not announced:
        pytest.skip("every claimed caller is exercisable here; nothing to announce")
    assert all("COVERAGE SHORTFALL" in message for message in announced)
