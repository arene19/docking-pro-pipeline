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

**Corrected 2026-12-29, one PR after this file was merged: the four violations it
recorded as known were all false, and this check could not have seen otherwise.**
It compared each documented flag against the invoked script's own text, and both
scripts in that list are pass-through wrappers -- so every flag they forward read
as absent. ``docking-pro-run.sh`` is twelve lines -- nine non-blank, six of them
code -- ending ``exec docker compose ... python -m
docking_pro.pipeline.orchestrator "$@"``, and ``--config`` is declared in that
module's ``parse_arguments``; ``run-validation-benchmark.sh`` collects
unrecognised arguments into ``PASSTHROUGH`` and says so in its own header --
*"everything else is passed to scripts/run_validation_benchmark.py"* -- and both
benchmark runners declare ``--keep-ions`` and ``--set``. All four documented
commands work.

**Both figures in the paragraph above were wrong when first written, and the
second correction did not reach this docstring.** It said "nine lines", which is
the non-blank count offered as the line count -- 12 total, 9 non-blank, 6 code --
and it said the header sits "three lines above the ``case``", which is 21 against
45, twenty-four apart. #229 fixed the copy in ``CLAUDE.md`` and the comment block
below, and reported both places as done. **There were three, and the third was
missed by the search, not by the sweep**: ``grep -n 'three lines above'`` over
this file returns 1 where flattening returns 2, because in the sentence above the
phrase wrapped across two lines. The flattened tree sweep did fire -- and it
answers at FILE level, so its one ``MATCH`` was read as the one occurrence that
had already been fixed. A file-level sweep tells you a file contains the claim,
never how many times. Count occurrences, flattened:
``git show <ref>:<path> | tr '\n' ' ' | tr -s ' ' | grep -o '<phrase>' | wc -l``.
Found by MASTER 4, reading the merged copy against the message that described it.

The instrument was sound, its controls fired, and it was aimed one artefact short
of the interface -- the wrapper resembles the command. **The control was drawn
from the only flags that could not have exposed it:** ``--screening`` and
``--host`` are exactly the two that wrapper consumes itself, so they are in its
text whatever happens downstream, and ``release.sh`` -- the red control -- has no
``$@`` at all and has 31 distinct ``--x`` strings in its text (its parser handles 11 flags). A control taken from the
subset an instrument can see reports on the instrument, not on the claim.

The consequence, had nobody checked: this file states that fixing one of the four
means deleting its line, so it would have sent the next chat to remove a working
``--config`` from ``CLI_QUICKSTART.md``, the customer-facing CLI page.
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

#: Flags a document passes that nothing in the invocation chain accepts.
#:
#: **Empty, and the four entries that were here were all false.** They were
#: ``--config`` (twice, ``docking-pro-run.sh``) and ``--keep-ions`` / ``--set``
#: (``run-validation-benchmark.sh``), recorded as absent because the string does
#: not occur in the wrapper. Both wrappers forward their arguments:
#: ``docking-pro-run.sh`` ends ``exec docker compose ... python -m
#: docking_pro.pipeline.orchestrator "$@"``, whose ``parse_arguments`` declares
#: ``--config``; ``run-validation-benchmark.sh`` collects every argument it does
#: not itself consume into ``PASSTHROUGH`` and execs one of the two benchmark
#: runners, and its own header says so -- *"everything else is passed to
#: scripts/run_validation_benchmark.py"* -- while the ``case`` that does it is
#: further down. Both runners declare ``--keep-ions`` and ``--set``. So all four
#: documented commands work, and the check below now follows the chain.
#:
#: *That sentence read "three lines above the ``case``" when this correction was
#: first written, which was wrong: the header sentence and the ``case`` are
#: twenty-four lines apart. A distance is a line number wearing a disguise, and
#: this file's own rule is to quote the phrase.*
#:
#: Zero is **not** by itself the pass condition here: the controls above are what
#: make an empty set mean something. See
#: :func:`test_the_widened_haystack_can_still_report_a_missing_flag` and
#: :func:`test_the_downstream_resolver_actually_resolves`.
KNOWN: set[tuple[str, str, str]] = set()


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


#: How a wrapper names the program it hands its arguments to. A shell script
#: that ends ``exec ... "$@"`` accepts, as a user sees it, every flag the program
#: downstream accepts -- so testing the wrapper's own text answers a question
#: about the wrapper and not about the documented command.
PY_MODULE = re.compile(r"python\s+-m\s+([A-Za-z_][A-Za-z0-9_.]*)")
PY_SCRIPT = re.compile(r"(scripts/[A-Za-z0-9_./-]+\.py)")


def _downstream_texts(script_text: str) -> list[str]:
    """The sources of every program this script invokes, where they are in-tree.

    Deliberately indifferent to whether the arguments are *provably* forwarded:
    the failure this exists to prevent is a false violation sent after a
    documented command that works, so where a flag is declared by something the
    wrapper runs, that is not evidence the document is wrong. The cost is a
    possible false negative -- a flag declared downstream but not forwarded --
    which is quieter than deleting a working command from a customer-facing page.
    """
    texts: list[str] = []
    for module in PY_MODULE.findall(script_text):
        path = REPO / "src" / (module.replace(".", "/") + ".py")
        if path.is_file():
            texts.append(path.read_text(encoding="utf-8", errors="ignore"))
    for rel_path in PY_SCRIPT.findall(script_text):
        path = REPO / rel_path
        if path.is_file():
            texts.append(path.read_text(encoding="utf-8", errors="ignore"))
    return texts


def _flag_violations() -> set[tuple[str, str, str]]:
    found: set[tuple[str, str, str]] = set()
    for doc, script, args, _line in _live_commands():
        script_path = REPO / script
        if not script_path.is_file():
            continue  # covered by the missing-script test instead
        text = script_path.read_text(encoding="utf-8", errors="ignore")
        haystack = "\n".join([text, *_downstream_texts(text)])
        for flag in FLAG.findall(args):
            if flag not in haystack:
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


def test_the_downstream_resolver_actually_resolves():
    """The widened haystack must be widened by something real.

    Names which downstream file supplies each flag, so a green result below is
    attributable rather than merely empty. A resolver that returned nothing would
    fail loudly -- the four violations would come back -- but it would fail with
    a message about documents, not about this function.
    """
    runner = (REPO / "scripts" / "docking-pro-run.sh").read_text(encoding="utf-8")
    downstream = _downstream_texts(runner)
    assert downstream, "docking-pro-run.sh resolves to nothing; it execs a python module"
    assert any("--config" in text for text in downstream), (
        "--config is not declared in anything docking-pro-run.sh invokes"
    )
    assert "--config" not in runner, (
        "the wrapper now contains --config itself, so this control no longer "
        "proves the downstream lookup is doing the work"
    )

    bench = (REPO / "scripts" / "run-validation-benchmark.sh").read_text(encoding="utf-8")
    bench_downstream = _downstream_texts(bench)
    assert len(bench_downstream) >= 2, "both benchmark runners should resolve"
    for flag in ("--keep-ions", "--set"):
        assert any(flag in text for text in bench_downstream), (
            f"{flag} is not declared in either benchmark runner"
        )
        assert flag not in bench, (
            f"{flag} is in the wrapper itself, so this control is no longer "
            "testing the downstream lookup"
        )


def test_the_widened_haystack_can_still_report_a_missing_flag():
    """Red for a genuinely absent flag **on a pass-through wrapper**.

    The older control uses ``release.sh``, which forwards nothing, so it cannot
    tell a working downstream lookup from one that swallows everything.
    """
    runner = (REPO / "scripts" / "docking-pro-run.sh").read_text(encoding="utf-8")
    haystack = "\n".join([runner, *_downstream_texts(runner)])
    assert "--no-such-flag" not in haystack
    match = INVOKE.search("./scripts/docking-pro-run.sh --config x.yaml --no-such-flag")
    assert match is not None
    assert [f for f in FLAG.findall(match.group(2)) if f not in haystack] == [
        "--no-such-flag"
    ], "the widened haystack accepts a flag nothing in the chain declares"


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
