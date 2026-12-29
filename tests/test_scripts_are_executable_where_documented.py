"""A script the project tells you to run as ``./path.sh`` must be executable.

Two separate things ship a shell script non-executable, and neither one says so:

1. **The tracked mode.** 29 of the 31 ``.sh`` files that this repo's own docs and
   scripts invoke as ``./something.sh`` were committed ``100644``. On Windows
   nothing notices -- NTFS has no execute bit and ``core.filemode`` is false --
   but the release box is Linux/WSL, where ``./start.sh`` from a fresh clone is
   ``Permission denied``, exit **126**.

2. **The pack's chmod.** ``scripts/update-customer.sh`` chmods an enumerated list
   of paths inside the assembled release dir. One of them,
   ``scripts/verify-release-offline.sh``, was named in the chmod one line *before*
   the ``cp`` that creates it, so the chmod ran against a path that did not exist,
   failed into ``2>/dev/null``, and the file landed at 644 from its 644 source.

Both were verified on ext4 (a filesystem that actually stores the bit -- under
WSL on ``/mnt/c`` ``chmod`` is a no-op and every mode reads 0777, so a check run
there cannot fail): a 644 script invoked as ``./x.sh`` exits 126 while the same
file at 755 runs, and chmod-before-cp yields 644 where cp-before-chmod yields 755.

What made (2) invisible rather than loud: ``scripts/verify-release.sh`` runs
``./scripts/verify-release-offline.sh`` under ``set -euo pipefail`` with no
``|| fail``, so exit 126 aborts the whole release verification with nothing but
bash's own "Permission denied" -- no ``[verify-release] FAIL`` line to grep for.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]

# Directories and files whose ``./foo.sh`` mentions are history or quotation,
# not instructions: the backlog quotes old findings, the review notes quote the
# scripts they reviewed, and this directory quotes both.
SKIP_DIRS = {
    ".git",
    "node_modules",
    "release",
    "tests",
    "work",
    "__pycache__",
}
SKIP_PATHS = {
    "AUDIT_BACKLOG.md",
    "docs/reviews",
    ".claude/worktrees",
}

INVOCATION = re.compile(r"\./[A-Za-z0-9_./-]+\.sh")


def _is_skipped(rel: str) -> bool:
    parts = Path(rel).parts
    if any(p in SKIP_DIRS for p in parts):
        return True
    return any(rel == s or rel.startswith(s + "/") for s in SKIP_PATHS)


def _scripts_invoked_by_path() -> set[str]:
    """Every ``./x.sh`` in the project's own text that resolves to a real file."""
    found: set[str] = set()
    for path in REPO.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(REPO).as_posix()
        if _is_skipped(rel):
            continue
        if path.suffix.lower() in {".png", ".jpg", ".ico", ".tar", ".gz", ".exe", ".pyc"}:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for hit in INVOCATION.findall(text):
            candidate = hit[2:]
            if (REPO / candidate).is_file():
                found.add(candidate)
    return found


def _git_works() -> bool:
    """The customer image ships no git; there these fall back to a skip."""
    try:
        return (
            subprocess.run(
                ["git", "--version"], capture_output=True, timeout=30
            ).returncode
            == 0
        )
    except (OSError, subprocess.SubprocessError):
        return False


needs_git = pytest.mark.skipif(not _git_works(), reason="no git on this machine")


# --------------------------------------------------------------- the derivation
# Asserted before it is used for anything: a derivation that silently found
# nothing would make every check below pass by vacuum.


def test_the_derivation_finds_the_scripts_the_docs_tell_you_to_run():
    invoked = _scripts_invoked_by_path()
    assert invoked, "found no ./x.sh invocations at all -- the scan is broken"
    # Anchors across the three places that matter: the customer's launcher, the
    # vendor's minting step, and the one the pack shipped unexecutable.
    for anchor in (
        "start.sh",
        "scripts/generate-customer-license.sh",
        "scripts/verify-release-offline.sh",
    ):
        assert anchor in invoked, f"{anchor} is invoked as ./{anchor} but was not found"


def test_a_script_nobody_invokes_by_path_is_not_swept_in():
    # The rule is about ``./x.sh`` specifically, not about every .sh in the tree:
    # a library meant to be sourced has no business carrying the bit.
    assert "scripts/lib/maintenance_window.sh" not in _scripts_invoked_by_path()


# --------------------------------------------------------------- tracked modes


@needs_git
def test_every_script_invoked_by_path_is_executable_in_git():
    invoked = sorted(_scripts_invoked_by_path())
    out = subprocess.run(
        ["git", "ls-files", "-s", "--", *invoked],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert out.returncode == 0, f"git ls-files failed: {out.stderr}"

    modes = {}
    for line in out.stdout.splitlines():
        mode, _rest = line.split(" ", 1)
        modes[line.split("\t", 1)[1]] = mode
    assert modes, "git reported no index entries -- instrument, not result"

    not_executable = sorted(p for p, m in modes.items() if m != "100755")
    assert not not_executable, (
        "these are invoked as ./path but are not executable in git, so they are "
        "Permission denied (126) on Linux/WSL: " + ", ".join(not_executable)
    )


@needs_git
def test_the_mode_check_reads_the_index_not_the_filesystem():
    """Control: the check must be able to see a 100644, or it cannot fail.

    On Windows ``os.access(.., X_OK)`` is true for every readable file, so a
    filesystem-based version of the test above would pass no matter what is
    committed. This proves the instrument can still report a non-executable mode.
    """
    out = subprocess.run(
        ["git", "ls-files", "-s", "--", "README.md"],
        cwd=REPO,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert out.stdout.startswith("100644 "), (
        "expected README.md to read 100644 from the index; got: " + out.stdout.strip()
    )


# ------------------------------------------------- the pack's cp/chmod ordering
# No git needed: this one runs everywhere, including the customer image.

CHMOD_START = re.compile(r"chmod \+x")
RELEASE_PATH = re.compile(r'"\$\{release_dir\}/([A-Za-z0-9_./-]+)"')
CP_LINE = re.compile(r"^\s*cp\b.*\$\{release_dir\}")


def _chmod_before_cp(script_text: str) -> list[str]:
    """Paths chmod'd in the release dir before anything copies them there.

    Line-continuations are joined first: the offending chmod spanned four lines,
    so a line-at-a-time reading would not have seen the path at all.
    """
    joined = script_text.replace("\\\n", " ")
    lines = joined.splitlines()

    first_cp: dict[str, int] = {}
    for i, line in enumerate(lines):
        if CP_LINE.match(line):
            for token in line.split():
                name = Path(token.strip('"')).name
                if name:
                    first_cp.setdefault(name, i)

    offenders = []
    for i, line in enumerate(lines):
        start = CHMOD_START.search(line)
        if not start:
            continue
        # Every release-dir path in the statement, not just the first. One regex
        # anchored on "chmod +x" returns only the first target per line, which is
        # how the first version of this check cleared the very defect it was
        # written for -- the broken path was the LAST of four.
        for target in RELEASE_PATH.findall(line[start.end() :]):
            name = Path(target).name
            cp_at = first_cp.get(name)
            if cp_at is None or cp_at > i:
                offenders.append(target)
    return offenders


def test_update_customer_copies_every_file_before_it_chmods_it():
    text = (REPO / "scripts" / "update-customer.sh").read_text(encoding="utf-8")
    offenders = _chmod_before_cp(text)
    assert not offenders, (
        "chmod +x runs before the cp that creates these, so the mode change is "
        "lost and they ship 644: " + ", ".join(offenders)
    )


def test_the_ordering_check_catches_an_inverted_pair():
    """Control: the exact shape that shipped, including the continuations."""
    broken = (
        '  chmod +x "${release_dir}/scripts/resolve-compose-file.py" \\\n'
        '    "${release_dir}/scripts/verify-release-offline.sh" 2>/dev/null || true\n'
        '  cp scripts/resolve-compose-file.py "${release_dir}/scripts/"\n'
        '  cp scripts/verify-release-offline.sh "${release_dir}/scripts/"\n'
    )
    offenders = _chmod_before_cp(broken)
    assert sorted(offenders) == [
        "scripts/resolve-compose-file.py",
        "scripts/verify-release-offline.sh",
    ], f"the ordering check missed the inverted pair; saw {offenders}"


def test_the_ordering_check_passes_the_corrected_shape():
    fixed = (
        '  cp scripts/resolve-compose-file.py "${release_dir}/scripts/"\n'
        '  cp scripts/verify-release-offline.sh "${release_dir}/scripts/"\n'
        '  chmod +x "${release_dir}/scripts/resolve-compose-file.py" \\\n'
        '    "${release_dir}/scripts/verify-release-offline.sh"\n'
    )
    assert _chmod_before_cp(fixed) == []
