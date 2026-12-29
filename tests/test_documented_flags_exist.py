"""A command a document presents as working must name flags that exist.

``docs/SHIPPING_RUNBOOK.md`` step 1 read, until 2026-12-29:

    ./scripts/generate-customer-license.sh --customer "Acme" --tier pro --expires 2028-01-31   # [now]

That script takes two positional arguments and parses no flags at all, so
``--customer`` landed in ``$1``, missed the ``pro|enterprise`` case and exited 1
with the usage line. Run and confirmed, not reasoned: the one command the runbook
gave for onboarding a customer could not onboard anybody.

**The ``# [now]`` marker is the whole point, and reading the commands without it
produces a false finding.** That runbook opens by saying most of its commands do
not exist yet, and marks each one ``[now]`` (works today) or ``[step N]`` (waits
on that row of ``INSTALL_ROUTE_B_PLAN.md``); it is written in its finished shape
on purpose, as the plan's acceptance test. A scan that ignores the legend reports
``make-license-file.sh`` as a missing script and ``--stop-offering`` as an
invented flag, when both are marked ``[step 11]`` and ``[step 12]`` and are
specifications of work not yet done. The first version of this file made exactly
that mistake and "fixed" a planned command into a working one, which would have
deleted step 12's acceptance criterion. So: a line carrying ``[step N]`` is
deferred by the document itself and is not checked.

What that near-miss did turn up, and section 4 now carries: ``release.sh --pull``
exists today and takes **the version to fall back to**, not the bad one. A wrong
flag name fails loudly; the plausible repair ``release.sh 1.0.6 --pull`` is
accepted and re-offers the release being pulled.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

INVOKE = re.compile(r"\./(scripts/[A-Za-z0-9_-]+\.sh)((?:\s+[^\s`\n#]+)*)")
FLAG = re.compile(r"(--[A-Za-z][A-Za-z0-9-]*)")
DEFERRED = re.compile(r"\[step\s+\d+\]")

# Quotation, not instruction: the backlog and the review notes cite commands as
# they were found, including broken ones, and "fixing" those would falsify them.
SKIP_PREFIXES = ("docs/reviews/", ".claude/", "release/", "work/", "node_modules/")
SKIP_FILES = {
    "AUDIT_BACKLOG.md",
    # Untracked on purpose and never to be committed (CLAUDE.md, Git). It is on
    # disk for whoever is mid-upgrade, so a scan that walks the filesystem would
    # otherwise answer differently depending on who runs it.
    "docs/UPGRADE_IMAGE_PIN_PROMPT.md",
}

# Known, real, and not fixed here: all four are the review line's files, and each
# needs somebody who knows the intended interface rather than a guess at a name.
# `docking-pro-run.sh` contains the string "config" zero times, so --config is
# absent rather than renamed; `run-validation-benchmark.sh` parses --screening
# and --host, which is the control proving that script's flags can be found at
# all. Asserted as an EXACT set, so a new violation fails and so does fixing one
# of these without deleting its line.
KNOWN = {
    ("docs/CLI_QUICKSTART.md", "scripts/docking-pro-run.sh", "--config"),
    ("docs/DUAL_TRACK.md", "scripts/docking-pro-run.sh", "--config"),
    ("docs/VALIDATION.md", "scripts/run-validation-benchmark.sh", "--keep-ions"),
    ("docs/VALIDATION.md", "scripts/run-validation-benchmark.sh", "--set"),
}


def _live_commands() -> list[tuple[str, str, str, str]]:
    """(doc, script, args, line) for every command not deferred by a [step N]."""
    out = []
    for path in sorted(REPO.rglob("*.md")):
        rel = path.relative_to(REPO).as_posix()
        if rel in SKIP_FILES or rel.startswith(SKIP_PREFIXES):
            continue
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
            if DEFERRED.search(line):
                continue
            for match in INVOKE.finditer(line):
                out.append((rel, match.group(1), match.group(2), line.strip()))
    return out


def _flag_violations() -> set[tuple[str, str, str]]:
    found: set[tuple[str, str, str]] = set()
    for doc, script, args, _line in _live_commands():
        script_path = REPO / script
        if not script_path.is_file():
            continue  # covered by the missing-script test instead
        text = script_path.read_text(encoding="utf-8", errors="ignore")
        for flag in FLAG.findall(args):
            if flag not in text:
                found.add((doc, script, flag))
    return found


# ------------------------------------------------------------------- controls


def test_the_scan_finds_commands_at_all():
    """An empty scan would make every check below pass by vacuum."""
    commands = _live_commands()
    assert commands, "no ./scripts/*.sh commands found in any document"
    assert any(FLAG.findall(args) for _d, _s, args, _l in commands), (
        "no flags parsed out of any command -- the argument regex is broken"
    )


def test_the_scan_can_still_report_a_missing_flag():
    """It must be able to go red. Uses a flag absent by construction, so this
    stays a real control after the four KNOWN ones are fixed."""
    script = (REPO / "scripts" / "release.sh").read_text(encoding="utf-8")
    assert "--no-such-flag" not in script
    match = INVOKE.search("./scripts/release.sh 1.0.6 --no-such-flag")
    assert match is not None
    assert [f for f in FLAG.findall(match.group(2)) if f not in script] == [
        "--no-such-flag"
    ]


def test_a_step_marked_command_is_not_checked():
    """The legend is load-bearing: without it the planned commands read as bugs."""
    assert DEFERRED.search("./scripts/make-license-file.sh X.arenelicense   # [step 11]")
    assert not DEFERRED.search("./scripts/generate-customer-license.sh pro +12m   # [now]")
    # And the case this actually protects: the runbook's step-11 script does not
    # exist, which is correct because it is deferred. The scan must not see it.
    assert not (REPO / "scripts" / "make-license-file.sh").exists()
    assert "scripts/make-license-file.sh" not in {
        script for _doc, script, _args, _line in _live_commands()
    }, "a [step N] command leaked into the live set; the legend is not being honoured"


# --------------------------------------------------------------------- checks


def test_documented_flags_exist_in_the_scripts_they_are_passed_to():
    violations = _flag_violations()
    assert violations == KNOWN, (
        "documented flags that the script does not accept have changed.\n"
        "  new: " + str(sorted(violations - KNOWN)) + "\n"
        "  fixed (delete it from KNOWN): " + str(sorted(KNOWN - violations))
    )


def test_every_script_a_document_tells_you_to_run_today_exists():
    missing = sorted(
        {
            (doc, script)
            for doc, script, _args, _line in _live_commands()
            if not (REPO / script).is_file()
        }
    )
    assert not missing, (
        "documents name these scripts without a [step N] marker, so they read as "
        "runnable today, and they do not exist: " + str(missing)
    )


def test_the_runbook_mints_a_key_the_way_the_script_takes_one():
    """The specific command that was broken, pinned by shape."""
    runbook = (REPO / "docs" / "SHIPPING_RUNBOOK.md").read_text(encoding="utf-8")
    mint = [
        ln.strip()
        for ln in runbook.splitlines()
        if "generate-customer-license.sh" in ln and ln.strip().startswith("./")
    ]
    assert mint, "the runbook no longer shows how to mint a key"
    for line in mint:
        assert "--" not in line, (
            f"generate-customer-license.sh parses no flags; runbook says: {line}"
        )


def test_the_runbook_says_which_version_pull_takes():
    """``--pull VERSION`` is the version to go back TO. Pin the warning itself."""
    runbook = (REPO / "docs" / "SHIPPING_RUNBOOK.md").read_text(encoding="utf-8")
    assert "--pull" in runbook, "the works-today pull command is no longer documented"
    assert "fall back to" in runbook.lower(), (
        "the pull note must say which version its argument means; passing the bad "
        "release there re-offers it"
    )
