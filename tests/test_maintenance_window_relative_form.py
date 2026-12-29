"""The relative maintenance-window form resolves, and resolves nothing else.

The house standard is twelve months of updates from issue, so `+12m` is the
value nearly every vendor command wants. These tests pin two things that pull in
opposite directions:

  * `+12m` really does become a date, and the right one;
  * the helper does NOT validate, default, or bless anything.

The second half matters more. PR #189 made the window an explicit argument
because a silent default of 2099-12-31 had been shipping 75-year windows, and a
convenience form is exactly the shape of change that re-introduces one by
accident. So there is a test here asserting that a date in the past comes back
untouched with a zero exit: the callers' own calendar and not-in-the-past checks
stay the authority, and this helper must never pre-empt them.

Written against the shell rather than re-implemented in Python on purpose. A
Python reimplementation of the month arithmetic would agree with itself and
prove nothing about what the release scripts run.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest

HELPER = Path(__file__).resolve().parents[1] / "scripts" / "lib" / "maintenance_window.sh"


def _working_bash() -> str | None:
    """The first bash on this host that can actually execute something.

    `shutil.which("bash")` is not enough on a Windows vendor box: it finds WSL's
    bash.exe shim first, which answers the lookup and then fails to exec at all
    ("execvpe(/bin/bash) failed"). A probe that only asks whether the name
    resolves reports a bash that cannot run one line -- so this asks it to run
    one line. Git Bash is preferred because it is the shell the release scripts
    are invoked from on this machine.
    """
    candidates = [
        os.environ.get("BASH"),
        "C:/Program Files/Git/bin/bash.exe",
        "/bin/bash",
        shutil.which("bash"),
    ]
    for candidate in candidates:
        if not candidate:
            continue
        try:
            probe = subprocess.run(
                [candidate, "-c", "echo ok"],
                capture_output=True,
                text=True,
                timeout=30,
            )
        except OSError:
            continue
        if probe.returncode == 0 and probe.stdout.strip() == "ok":
            return candidate
    return None


BASH = _working_bash()

pytestmark = pytest.mark.skipif(
    BASH is None, reason="no bash on this host can execute a command"
)


def _run(argument: str) -> subprocess.CompletedProcess:
    """Source the helper and call it once, exactly as the scripts do."""
    script = textwrap.dedent(
        f"""
        set -u
        source {HELPER.as_posix()!r}
        resolve_maintenance_end {argument!r}
        """
    )
    return subprocess.run(
        [BASH, "-c", script], capture_output=True, text=True, timeout=30
    )


def _bash_date(expr: str) -> str:
    """Today plus `expr`, computed by the same date(1) the release box uses."""
    out = subprocess.run(
        [BASH, "-c", f'date -u -d "{expr}" +%Y-%m-%d'],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert out.returncode == 0, f"GNU date is required: {out.stderr}"
    return out.stdout.strip()


def test_the_house_standard_resolves_to_twelve_months_out():
    result = _run("+12m")
    assert result.returncode == 0, result.stderr
    assert result.stdout == _bash_date("+12 months")
    # The resolution is announced, so an operator sees the date that was signed
    # rather than discovering it in a customer's key a year later.
    assert "+12m resolves to" in result.stderr


@pytest.mark.parametrize(
    "argument, expression",
    [("+2y", "+2 years"), ("+90d", "+90 days"), ("+1mo", "+1 months")],
)
def test_the_other_units_resolve(argument: str, expression: str):
    result = _run(argument)
    assert result.returncode == 0, result.stderr
    assert result.stdout == _bash_date(expression)


def test_a_literal_date_passes_through_untouched():
    result = _run("2028-01-31")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "2028-01-31"


def test_an_empty_window_stays_empty_so_the_caller_still_refuses_it():
    """`required` is the caller's check. If this helper ever filled the blank,
    #189's whole point would be undone from underneath it."""
    result = _run("")
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""


def test_a_past_literal_date_is_not_corrected_or_rejected_here():
    """The helper must not pre-empt the callers' not-in-the-past check.

    This is the one that keeps the change honest: a helper that 'helpfully'
    fixed or refused a past date would be deciding policy in the place nobody
    reads, and the scripts' own error messages would stop being reachable.
    """
    result = _run("2008-01-31")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "2008-01-31"


@pytest.mark.parametrize("argument", ["+12x", "+3fortnights", "+0m", "+0y"])
def test_a_window_it_cannot_resolve_fails_loudly(argument: str):
    result = _run(argument)
    assert result.returncode == 2, (
        f"{argument!r} must exit 2, not {result.returncode} with "
        f"stdout={result.stdout!r} -- a silent pass-through would reach the "
        f"shape test and be reported as a malformed date instead of a bad window"
    )
    assert "[maintenance-window] ERROR" in result.stderr


def test_the_zero_window_and_the_unknown_unit_say_different_things():
    """Two different mistakes, two different messages: an operator who typed
    +0m has a different problem from one who typed +12x."""
    zero = _run("+0m").stderr
    unknown = _run("+12x").stderr
    assert "zero-length" in zero
    assert "not a window I understand" in unknown
    assert zero != unknown


def test_every_script_that_validates_a_window_resolves_one_first():
    """The wiring, asserted as an exact set rather than a spot check.

    A script that validates the shape but never calls the resolver would reject
    `+12m` as a malformed date -- which is precisely the behaviour on main, so
    this is the test that would have caught a half-applied change.
    """
    scripts = HELPER.resolve().parents[1]
    shape_test = "=~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$"
    validators = {
        path.name
        for path in sorted(scripts.glob("*.sh"))
        if shape_test in path.read_text(encoding="utf-8", errors="replace")
    }
    assert validators == {
        "generate-customer-license.sh",
        "release.sh",
        "update-customer.sh",
    }, f"a script started or stopped validating windows: {sorted(validators)}"

    for name in sorted(validators):
        body = (scripts / name).read_text(encoding="utf-8", errors="replace")
        assert "resolve_maintenance_end" in body, f"{name} validates but never resolves"
        assert body.index("resolve_maintenance_end") < body.index(shape_test), (
            f"{name} resolves after it validates, so a relative form is rejected "
            f"before it is ever resolved"
        )
