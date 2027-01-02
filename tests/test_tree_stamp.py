"""Tests for ``scripts/tree-stamp.sh`` and for merge-check's refusal of a stale or dirty tree.

Owner request, 2026-12-31: "agents are always looking at stale builds or wrong version".
Nothing recorded which commit a gate or a probe looked at, and the gate never refused a
tree that was behind ``origin/main``. ``tree-stamp.sh`` prints one line a reader can quote;
``merge-check.sh`` stamps the tree before the lock and refuses a full run on one that is
stale (exit 76) or dirty (exit 77).

Everything here is built from a real ``git`` in a tmp dir: a bare ``origin``, a seed clone
that moves it, and clones that are the trees under test. No network, no docker (``docker``
and a ``git fetch`` that loses a ref lock are shims first on ``PATH``), no real repository.
The refusal tests run the SHIPPED ``merge-check.sh`` and ``tree-stamp.sh`` committed into
that scratch repo, with ``python``/``npm``/``docker``/``ps`` stubbed, and a lock dir that is
already HELD: a refusal that came after the lock would exit 75, not 76/77.

**These tests need git, and the customer image has none.** They skip there (and only
there: ``needs_git_and_bash`` is the sole reason to skip), which is why merge-check's
``rules`` step runs this file on the host, where it can go red. A missing script is never a
skip: ``Scratch`` asserts the scripts exist, so an absent ``tree-stamp.sh`` is a failure.

**The rulebook tests read CLAUDE.md, and one of them fails if the stamp rule is not in
it.** ``rulebook_problems`` judges a snippet and stays quiet about a snippet that does not
mention the script, which is right for a fragment; ``rulebook_verdict`` judges a whole
rulebook, where saying nothing about the stamp means the rule has been deleted. Before
that split the guard was pinned against the bullet being corrupted and not against its
being removed: deleting it left this file green.
``test_the_rulebook_check_*`` feed the same checker a doctored text, so the checker is
shown able to go red and able to pass.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import pytest
from _bash import resolve_posix_bash

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
STAMP = SCRIPTS / "tree-stamp.sh"
GATE = SCRIPTS / "merge-check.sh"
LOCK_HELPER = SCRIPTS / "write-lock-owner.sh"

bash = resolve_posix_bash()
git_exe = shutil.which("git")

needs_git_and_bash = pytest.mark.skipif(
    bash is None or git_exe is None,
    reason="needs bash and git on PATH (the customer image ships no git, so these skip there; "
           "merge-check's `rules` step runs them on the host)",
)
pytestmark = needs_git_and_bash

UTC = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ"
TREE_KEYS = ["path", "head", "branch", "origin_main", "behind", "ahead", "dirty", "fetched"]
IMAGE_KEYS = ["tag", "id", "created", "revision", "older_than_head"]
SESSION = "local_abcd1234-0000-0000-0000-000000000000"


# ------------------------------------------------------------------ scaffolding ---
# What CLAUDE.md has a Git Bash shell export before `docker exec`. Set, they stop MSYS turning
# `/c/Users/x` into `C:/Users/x` for a native program, so a native git.exe is handed a path it
# cannot open. On Linux they do nothing, which is why a test sets them rather than skips.
MSYS_OFF = {"MSYS_NO_PATHCONV": "1", "MSYS2_ARG_CONV_EXCL": "*"}


def git_env(base: Path, **extra: str) -> dict[str, str]:
    """A clean environment for every git and bash command a test starts.

    Every ``GIT_*`` and ``MERGE_CHECK_*`` variable the run inherited is dropped (a stray
    ``GIT_DIR`` from a git hook would aim every command at another repository), then a
    private empty global config, a fixed identity and no prompts are set. The two MSYS
    path-conversion switches are dropped as well, so a test's result does not depend on the
    shell it was started from; ``MSYS_OFF`` sets them back, on purpose, where a test needs them.
    """
    config = base / "empty.gitconfig"
    if not config.exists():
        config.write_text("", encoding="utf-8")
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("GIT_", "MERGE_CHECK_")) and k not in MSYS_OFF}
    env.update(
        GIT_CONFIG_GLOBAL=config.as_posix(), GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
        GIT_AUTHOR_NAME="tester", GIT_AUTHOR_EMAIL="tester@example.invalid",
        GIT_COMMITTER_NAME="tester", GIT_COMMITTER_EMAIL="tester@example.invalid",
        TREE_STAMP_BACKOFF="0",  # the retry's pause, not what it prints
    )
    env.update(extra)
    return env


def tokens(line: str) -> dict[str, str]:
    """``key=value`` tokens of one stamp line (the first word, the line's name, is dropped)."""
    out: dict[str, str] = {}
    for token in line.split()[1:]:
        key, sep, value = token.partition("=")
        assert sep, f"a stamp token that is not key=value: {token!r} in {line!r}"
        assert key not in out, f"key {key} twice in {line!r}"
        out[key] = value
    return out


@dataclass
class Ran:
    proc: subprocess.CompletedProcess[str]

    @property
    def rc(self) -> int:
        return self.proc.returncode

    @property
    def out(self) -> str:
        return self.proc.stdout

    @property
    def err(self) -> str:
        return self.proc.stderr

    @property
    def tree(self) -> dict[str, str]:
        found = [ln for ln in self.out.splitlines() if ln.startswith("TREE-STAMP ")]
        assert len(found) == 1, f"expected one TREE-STAMP line:\n{self.out}\n{self.err}"
        assert list(tokens(found[0])) == TREE_KEYS, f"the line's keys changed: {found[0]}"
        return tokens(found[0])

    @property
    def images(self) -> list[dict[str, str]]:
        found = [tokens(ln) for ln in self.out.splitlines() if ln.startswith("IMAGE-STAMP ")]
        assert all(list(f) == IMAGE_KEYS for f in found), f"the image keys changed: {found}"
        return found


def write_stub(directory: Path, name: str, body: str) -> Path:
    """An executable stand-in for a command, written byte-exact (LF only)."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_bytes(body.encode())
    path.chmod(0o755)
    return path


DOCKER_SHIM = r"""#!/usr/bin/env bash
[ "$1 $2" = "image inspect" ] || { echo "unscripted: docker $*" >&2; exit 2; }
case "${SHIM:-}" in
  missing) echo "Error response from daemon: No such image: $5" >&2; exit 1 ;;
  down) echo "Cannot connect to the Docker daemon. Is the docker daemon running?" >&2; exit 1 ;;
  garbage) echo "something unreadable" ;;
  row)
    [ -z "${STDERR_NOISE:-}" ] || echo "$STDERR_NOISE" >&2
    [ -z "${STDOUT_NOISE:-}" ] || echo "$STDOUT_NOISE"
    echo "$ROW" ;;
  *) echo "the shim was not told what to do" >&2; exit 2 ;;
esac
"""

# git itself, except that the first SHIM_FETCH_FAILS `fetch` calls fail the way a held ref
# lock does. Every fetch is counted in SHIM_LOG.
GIT_SHIM = r"""#!/usr/bin/env bash
for a in "$@"; do
  if [ "$a" = fetch ]; then
    echo fetch >> "$SHIM_LOG"
    if [ "$(wc -l < "$SHIM_LOG")" -le "${SHIM_FETCH_FAILS:-0}" ]; then
      echo "error: cannot lock ref 'refs/remotes/origin/main': Unable to create 'main.lock': File exists." >&2
      exit 1
    fi
  fi
done
exec "$REAL_GIT" "$@"
"""

# Stand-ins for the tools merge-check's steps call. Every call is logged, so "nothing was
# run" is a fact about an empty log, not about an exit code. The python stub moves HEAD
# when asked to (STUB_COMMIT), the way an agent committing in a tree the gate is testing would,
# and fails when asked to (STUB_FAIL), so a step goes red.
STUB_LOGGER = 'echo "$(basename "$0") $*" >> "$STUB_LOG"\n'
PYTHON_STUB = "#!/usr/bin/env bash\n" + STUB_LOGGER + r"""[ -z "${STUB_FAIL:-}" ] || exit 1
if [ -n "${STUB_COMMIT:-}" ]; then
  git -c commit.gpgsign=false -c core.autocrlf=false -C "$STUB_REPO" commit -q --allow-empty -m "moved during the run"
fi
exit 0
"""
NPM_STUB = "#!/usr/bin/env bash\n" + STUB_LOGGER + r"""if [ "$1 ${2:-}" = "run build" ]; then mkdir -p dist && echo built > dist/index.html; fi
exit 0
"""
DOCKER_STUB = "#!/usr/bin/env bash\n" + STUB_LOGGER + "exit 0\n"
# Git Bash's ps layout, so the lock helper's pid lookup works on Linux too.
PS_STUB = r"""#!/usr/bin/env bash
echo "      PID    PPID    PGID     WINPID   TTY         UID    STIME COMMAND"
echo "     4242       1    4242      99887  ?         197121 00:00:00 /usr/bin/bash"
"""
EXIT_ZERO = "#!/usr/bin/env bash\nexit 0\n"


class Scratch:
    """A bare origin whose ``main`` holds the shipped gate scripts, a seed clone that moves it,
    and the clones that are the trees under test."""

    def __init__(self, base: Path) -> None:
        assert STAMP.is_file(), "scripts/tree-stamp.sh is missing: this is a failure, not a skip"
        assert GATE.is_file() and LOCK_HELPER.is_file()
        self.base = base
        self.env = git_env(base)
        self.origin = base / "origin.git"
        self.seed = base / "seed"
        self._n = 0
        self.git(base, "init", "-q", "-b", "main", "--bare", self.origin.as_posix())
        self.git(base, "init", "-q", "-b", "main", self.seed.as_posix())
        self.git(self.seed, "remote", "add", "origin", self.origin.as_posix())
        for name in ("merge-check.sh", "tree-stamp.sh", "write-lock-owner.sh"):
            self._put(self.seed / "scripts" / name, (SCRIPTS / name).read_bytes())
        for name in ("smoke-test-image.sh", "first-hour-check.sh"):
            self._put(self.seed / "scripts" / name, EXIT_ZERO.encode())
        self._put(self.seed / "web" / ".gitkeep", b"")
        self._put(self.seed / ".gitignore", b"web/dist/\n")
        self.advance("first.txt")

    @staticmethod
    def _put(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    # -- plain git ---------------------------------------------------------------------
    def git(self, cwd: Path, *args: str, env: dict[str, str] | None = None) -> str:
        done = subprocess.run(
            [git_exe, "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args],
            cwd=cwd, env=env or self.env, capture_output=True, text=True, timeout=120,
        )
        assert done.returncode == 0, f"git {' '.join(args)} failed: {done.stderr}"
        return done.stdout.strip()

    def head12(self, repo: Path) -> str:
        return self.git(repo, "rev-parse", "HEAD")[:12]

    def commit(self, repo: Path, name: str, text: str = "x\n", epoch: int | None = None) -> str:
        """Write ``name``, commit it (at ``epoch`` if given) and return the 12-char sha."""
        self._put(repo / name, text.encode())
        self.git(repo, "add", "-A")
        env = dict(self.env)
        if epoch is not None:
            env["GIT_COMMITTER_DATE"] = f"{epoch} +0000"
            env["GIT_AUTHOR_DATE"] = f"{epoch} +0000"
        self.git(repo, "commit", "-q", "-m", f"add {name}", env=env)
        return self.head12(repo)

    # -- origin and clones -------------------------------------------------------------
    def advance(self, name: str | None = None) -> str:
        """Add one commit to origin's main (through the seed clone); return its 12-char sha."""
        self._n += 1
        sha = self.commit(self.seed, name or f"moved-{self._n}.txt", f"{self._n}\n")
        self.git(self.seed, "push", "-q", "origin", "HEAD:main")
        return sha

    def clone(self, name: str, *flags: str, url: str | None = None) -> Path:
        """A clone of origin at ``base/name`` (``name`` may contain sub-directories)."""
        target = self.base / name
        target.parent.mkdir(parents=True, exist_ok=True)
        self.git(self.base, "clone", "-q", *flags, url or self.origin.as_posix(), target.as_posix())
        return target

    def remove_origin(self) -> None:
        self.origin.rename(self.base / "origin.gone")

    # -- the scripts under test --------------------------------------------------------
    def stamp(self, cwd: Path, *args: str, path_prefix: list[Path] | None = None,
              **extra_env: str) -> Ran:
        assert STAMP.is_file(), "scripts/tree-stamp.sh is missing: this is a failure, not a skip"
        env = dict(self.env)
        if path_prefix:
            env["PATH"] = os.pathsep.join([*(str(p) for p in path_prefix), env["PATH"]])
        env.update(extra_env)
        return Ran(subprocess.run(
            [bash, STAMP.as_posix(), *args], cwd=cwd, env=env, capture_output=True,
            text=True, timeout=180,
        ))


@pytest.fixture
def scratch(tmp_path: Path) -> Scratch:
    return Scratch(tmp_path)


def iso(epoch: int, fraction: str = "") -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(epoch)) + fraction + "Z"


# ------------------------------------------------------------------ the stamp ---
def test_a_current_clean_tree_stamps_zero_behind_zero_ahead(scratch: Scratch) -> None:
    tree = scratch.clone("t")
    done = scratch.stamp(tree, "--require-current", "--require-clean")
    assert done.rc == 0, done.out + done.err
    line = done.tree
    head = scratch.head12(tree)
    assert (line["head"], line["origin_main"], line["branch"]) == (head, head, "main")
    assert (line["behind"], line["ahead"], line["dirty"]) == ("0", "0", "0")
    assert re.fullmatch(UTC, line["fetched"]), line
    assert Path(line["path"].replace("%20", " ")).samefile(tree)
    assert done.err == ""


def test_a_tree_behind_origin_main_reports_how_far(scratch: Scratch) -> None:
    tree = scratch.clone("t")
    scratch.advance()
    newest = scratch.advance()  # origin moved AFTER the clone, and nobody fetched
    done = scratch.stamp(tree, "--require-current")
    assert done.rc == 3, done.out + done.err
    line = done.tree
    assert (line["behind"], line["ahead"], line["origin_main"]) == ("2", "0", newest)
    assert line["head"] == scratch.head12(tree)
    assert done.err.startswith("STALE:") and "2 commit(s) behind" in done.err
    # The same tree without the flag still prints the stamp and exits 0: the flag is the gate.
    assert scratch.stamp(tree).rc == 0


def test_a_tree_ahead_of_origin_main_is_not_stale(scratch: Scratch) -> None:
    """A PR branch is ahead of main by definition. Only behind (or not knowing) is stale."""
    tree = scratch.clone("t")
    scratch.commit(tree, "mine.txt")
    done = scratch.stamp(tree, "--require-current", "--require-clean")
    assert done.rc == 0, done.out + done.err
    assert (done.tree["behind"], done.tree["ahead"]) == ("0", "1")


def test_a_modified_and_an_untracked_file_both_count_as_dirty(scratch: Scratch) -> None:
    tree = scratch.clone("t")
    assert scratch.stamp(tree, "--require-clean").tree["dirty"] == "0"  # the control
    (tree / "first.txt").write_text("changed\n", encoding="utf-8")
    (tree / "new.txt").write_text("new\n", encoding="utf-8")
    done = scratch.stamp(tree, "--require-clean")
    assert done.rc == 4, done.out + done.err
    assert done.tree["dirty"] == "2"
    assert done.err.startswith("DIRTY:")
    assert scratch.stamp(tree).rc == 0, "without the flag a dirty tree still just prints"


def test_a_gitignored_file_is_not_counted_as_dirty(scratch: Scratch) -> None:
    tree = scratch.clone("t")
    (tree / "web" / "dist").mkdir()
    (tree / "web" / "dist" / "index.html").write_text("built\n", encoding="utf-8")
    assert scratch.stamp(tree, "--require-clean").tree["dirty"] == "0"


def test_a_detached_head_is_named_and_still_counted(scratch: Scratch) -> None:
    tree = scratch.clone("t")
    old = scratch.head12(tree)
    scratch.advance()
    scratch.git(tree, "fetch", "-q", "origin")
    scratch.git(tree, "merge", "-q", "--ff-only", "origin/main")
    assert scratch.stamp(tree, "--require-current").rc == 0  # the control: current on a branch
    scratch.git(tree, "checkout", "-q", "--detach", old)
    done = scratch.stamp(tree, "--require-current")
    assert done.rc == 3, done.out + done.err
    assert (done.tree["branch"], done.tree["head"], done.tree["behind"]) == ("DETACHED", old, "1")


def test_a_failed_fetch_prints_failed_and_no_count(scratch: Scratch) -> None:
    """A local origin/main from the clone exists and must NOT be used as if it were fresh."""
    tree = scratch.clone("t")
    scratch.remove_origin()
    done = scratch.stamp(tree, "--require-current")
    assert done.rc == 3, done.out + done.err
    line = done.tree
    assert (line["fetched"], line["behind"], line["ahead"], line["origin_main"]) == (
        "FAILED", "?", "?", "UNKNOWN")
    assert done.err.startswith("STALE: could not fetch")


def test_a_fetch_that_loses_a_ref_lock_is_retried(scratch: Scratch, tmp_path: Path) -> None:
    """One stamp of a real worktree printed FAILED while a sibling was fetching, then passed."""
    tree = scratch.clone("t")
    scratch.advance()
    shims, log = tmp_path / "shims", tmp_path / "fetch.log"
    write_stub(shims, "git", GIT_SHIM)
    env = dict(SHIM_LOG=log.as_posix(), REAL_GIT=Path(git_exe).as_posix())
    done = scratch.stamp(tree, "--require-current", path_prefix=[shims], SHIM_FETCH_FAILS="2", **env)
    assert done.tree["behind"] == "1", done.out + done.err  # behind=1 means the 3rd try fetched
    assert re.fullmatch(UTC, done.tree["fetched"])
    assert log.read_text(encoding="utf-8").count("fetch") == 3
    # Control: when every try fails it says FAILED after exactly three tries, not a fourth.
    log.unlink()
    failed = scratch.stamp(tree, "--require-current", path_prefix=[shims], SHIM_FETCH_FAILS="99", **env)
    assert failed.rc == 3 and failed.tree["fetched"] == "FAILED" and failed.tree["behind"] == "?"
    assert log.read_text(encoding="utf-8").count("fetch") == 3


def test_no_fetch_is_skipped_and_cannot_satisfy_require_current(scratch: Scratch) -> None:
    tree = scratch.clone("t")
    scratch.advance()
    ref_before = scratch.git(tree, "rev-parse", "refs/remotes/origin/main")
    done = scratch.stamp(tree, "--no-fetch", "--require-current")
    assert done.rc == 3, done.out + done.err
    line = done.tree
    assert (line["fetched"], line["behind"], line["ahead"], line["origin_main"]) == (
        "SKIPPED", "?", "?", "UNKNOWN")
    assert "--no-fetch" in done.err
    assert scratch.git(tree, "rev-parse", "refs/remotes/origin/main") == ref_before, "it fetched"
    assert scratch.stamp(tree, "--no-fetch").rc == 0, "printing without the flag is allowed"


def test_a_merge_of_an_older_origin_main_is_still_behind(scratch: Scratch) -> None:
    """The owner's complaint: a worktree whose HEAD merged main some commits ago."""
    tree = scratch.clone("t")
    scratch.commit(tree, "feature.txt")
    scratch.advance()
    scratch.git(tree, "fetch", "-q", "origin")
    scratch.git(tree, "merge", "-q", "--no-ff", "-m", "merge main", "origin/main")
    assert scratch.stamp(tree, "--require-current").rc == 0  # the control: current right now
    scratch.advance()  # main moves on
    done = scratch.stamp(tree, "--require-current")
    assert done.rc == 3, done.out + done.err
    assert (done.tree["behind"], done.tree["ahead"]) == ("1", "2")


def test_a_rebased_branch_is_judged_by_what_it_contains(scratch: Scratch) -> None:
    """The metric is reachability of origin/main from HEAD, not the merge-base."""
    tree = scratch.clone("t")
    scratch.commit(tree, "feature.txt")
    scratch.advance()
    assert scratch.stamp(tree, "--require-current").tree["behind"] == "1"  # before: stale
    scratch.git(tree, "rebase", "-q", "origin/main")
    done = scratch.stamp(tree, "--require-current")
    assert done.rc == 0, done.out + done.err
    assert (done.tree["behind"], done.tree["ahead"]) == ("0", "1")


def test_a_remote_without_main_is_unknown_and_stale(scratch: Scratch) -> None:
    dev = scratch.base / "dev.git"
    scratch.git(scratch.base, "init", "-q", "-b", "dev", "--bare", dev.as_posix())
    scratch.git(scratch.seed, "push", "-q", dev.as_posix(), "HEAD:refs/heads/dev")
    tree = scratch.clone("nomain", url=dev.as_posix())
    done = scratch.stamp(tree, "--require-current")
    assert done.rc == 3, done.out + done.err
    assert (done.tree["origin_main"], done.tree["fetched"], done.tree["behind"]) == (
        "UNKNOWN", "FAILED", "?")
    assert "STALE:" in done.err


def test_a_tree_with_no_origin_at_all_is_unknown_and_stale(scratch: Scratch) -> None:
    lone = scratch.base / "lone"
    scratch.git(scratch.base, "init", "-q", "-b", "main", lone.as_posix())
    scratch.commit(lone, "a.txt")
    done = scratch.stamp(lone, "--require-current")
    assert done.rc == 3, done.out + done.err
    assert (done.tree["origin_main"], done.tree["behind"]) == ("UNKNOWN", "?")


def test_a_directory_that_is_not_a_git_tree_is_unknown_never_zero(scratch: Scratch) -> None:
    plain = scratch.base / "plain"
    plain.mkdir()
    probe = subprocess.run([git_exe, "rev-parse", "--show-toplevel"], cwd=plain, env=scratch.env,
                           capture_output=True, text=True)
    assert probe.returncode != 0, "the temp dir is inside a git work tree: nothing to test here"
    done = scratch.stamp(plain, "--require-current", "--require-clean")
    assert done.rc == 3, "stale wins over dirty"
    line = done.tree
    assert (line["head"], line["behind"], line["dirty"], line["fetched"]) == (
        "UNKNOWN", "?", "?", "FAILED")
    assert "STALE:" in done.err and "DIRTY:" in done.err, "both reasons are printed"
    assert scratch.stamp(plain, "--require-clean").rc == 4


def test_an_unborn_head_is_unknown_not_a_sha(scratch: Scratch) -> None:
    fresh = scratch.base / "fresh"
    scratch.git(scratch.base, "init", "-q", "-b", "main", fresh.as_posix())
    done = scratch.stamp(fresh, "--require-current")
    assert done.rc == 3 and done.tree["head"] == "UNKNOWN" and done.tree["behind"] == "?"


def test_a_shallow_clone_counts_behind_exactly(scratch: Scratch) -> None:
    scratch.advance()
    # `file://` + the posix path, not `Path.as_uri()`: under Git for Windows with MSYS path
    # conversion off, `file:///C:/x` reaches git as `/C:/x` and the clone dies, while
    # `file://C:/x` (and, on Linux, `file:///tmp/x`) works with the conversion on or off.
    tree = scratch.clone("shallow", "--depth", "1", url="file://" + scratch.origin.as_posix())
    assert scratch.git(tree, "rev-parse", "--is-shallow-repository") == "true", "not shallow"
    assert scratch.stamp(tree, "--require-current").tree["behind"] == "0"
    scratch.advance()
    scratch.advance()
    done = scratch.stamp(tree, "--require-current")
    assert done.rc == 3 and done.tree["behind"] == "2", done.out + done.err


def test_stale_and_dirty_together_exit_3_and_print_both_reasons(scratch: Scratch) -> None:
    tree = scratch.clone("t")
    scratch.advance()
    (tree / "new.txt").write_text("new\n", encoding="utf-8")
    done = scratch.stamp(tree, "--require-current", "--require-clean")
    assert done.rc == 3, done.out + done.err
    assert "STALE:" in done.err and "DIRTY:" in done.err
    assert (done.tree["behind"], done.tree["dirty"]) == ("1", "1")


def test_a_path_with_a_space_or_a_behind_equals_directory_keeps_the_line_parseable(
    scratch: Scratch,
) -> None:
    tree = scratch.clone("x/behind=9/my tree")
    done = scratch.stamp(tree, "--require-current")
    assert done.rc == 0, done.out + done.err
    line = done.tree  # one token per key, in order: a space became %20
    assert line["path"].endswith("behind=9/my%20tree"), line["path"]
    assert line["behind"] == "0"


def test_a_stray_git_dir_in_the_environment_does_not_redirect_the_stamp(scratch: Scratch) -> None:
    tree = scratch.clone("t")
    other = scratch.clone("other")
    scratch.commit(other, "other-only.txt")
    done = scratch.stamp(tree, GIT_DIR=(other / ".git").as_posix())
    assert done.tree["head"] == scratch.head12(tree) != scratch.head12(other)


def test_an_unknown_argument_is_64_and_prints_no_stamp(scratch: Scratch) -> None:
    tree = scratch.clone("t")
    for args in (("--bogus",), ("--image",), ("--image", "--no-fetch"), ("--tree",), ("--tree", "--no-fetch")):
        done = scratch.stamp(tree, *args)
        assert done.rc == 64, (args, done.out, done.err)
        assert done.out == "" and "tree-stamp:" in done.err


def test_an_untracked_file_counts_even_when_the_repo_config_hides_untracked_files(
    scratch: Scratch,
) -> None:
    """status.showUntrackedFiles=no made `git status` blind to a new file, so dirty read 0."""
    tree = scratch.clone("t")
    scratch.git(tree, "config", "status.showUntrackedFiles", "no")
    (tree / "new.txt").write_text("new\n", encoding="utf-8")
    assert scratch.git(tree, "status", "--porcelain") == "", "control: the config does hide it"
    done = scratch.stamp(tree, "--require-clean")
    assert done.rc == 4, done.out + done.err
    assert done.tree["dirty"] == "1"


def nested_copy(scratch: Scratch, tree: Path) -> Path:
    """A directory INSIDE `tree` that is not a git root and that git ignores, so the parent
    stays clean and current: the shape of an exported copy unpacked under a checkout."""
    (tree / ".git" / "info").mkdir(exist_ok=True)
    with open(tree / ".git" / "info" / "exclude", "a", encoding="utf-8", newline="\n") as out:
        out.write("nested/\n")
    nested = tree / "nested"
    for name in ("merge-check.sh", "tree-stamp.sh", "write-lock-owner.sh"):
        Scratch._put(nested / "scripts" / name, (SCRIPTS / name).read_bytes())
    return nested


def test_a_directory_nested_in_another_repo_is_unknown_with_tree_never_the_parents_stamp(
    scratch: Scratch,
) -> None:
    tree = scratch.clone("t")
    nested = nested_copy(scratch, tree)
    parent = scratch.stamp(tree, "--require-current", "--require-clean")
    assert parent.rc == 0, "control: the parent is current and clean"
    # git's own rule without --tree: a subdirectory stamps the repository it is in.
    assert scratch.stamp(nested).tree["head"] == scratch.head12(tree)
    done = scratch.stamp(nested, "--tree", nested.as_posix(), "--require-current", "--require-clean")
    assert done.rc == 3, done.out + done.err
    line = done.tree
    assert (line["head"], line["behind"], line["dirty"], line["fetched"]) == (
        "UNKNOWN", "?", "?", "FAILED")
    assert line["path"].endswith("/nested"), f"path= must be the tree asked for: {line['path']}"
    assert "not its root" in done.err and "STALE:" in done.err
    # --tree at the real root works from any directory below it, and says the same as the parent.
    below = scratch.stamp(tree / "web", "--tree", tree.as_posix(), "--require-current")
    assert below.rc == 0 and below.tree["head"] == scratch.head12(tree), below.out + below.err
    assert scratch.stamp(tree, "--tree", (tree / "nodir").as_posix(), "--require-current").rc == 3


def test_the_script_is_executable_in_the_git_index() -> None:
    inside = subprocess.run([git_exe, "rev-parse", "--is-inside-work-tree"], cwd=ROOT,
                            capture_output=True, text=True)
    if inside.returncode != 0:
        pytest.skip("not a git work tree: the index mode cannot be read")
    listed = subprocess.run([git_exe, "ls-files", "-s", "scripts/tree-stamp.sh"], cwd=ROOT,
                            capture_output=True, text=True)
    assert listed.stdout.startswith("100755 "), (
        f"scripts/tree-stamp.sh is not tracked executable: {listed.stdout!r}")


# ------------------------------------------------------------------ the image part ---
def row(image_id: str = "0123456789abcdef" * 4, created: str = "2020-01-01T00:00:00Z",
        revision: str = "") -> str:
    return f"sha256:{image_id}|{created}|{revision}"


def image_stamp(scratch: Scratch, tree: Path, tmp_path: Path, shim: str,
                *tags: str, **env: str) -> Ran:
    shims = tmp_path / "docker-shim"
    write_stub(shims, "docker", DOCKER_SHIM)
    args: list[str] = ["--no-fetch"]
    for tag in tags:
        args += ["--image", tag]
    return scratch.stamp(tree, *args, path_prefix=[shims], SHIM=shim, **env)


def test_an_image_with_a_revision_label_reports_it(scratch: Scratch, tmp_path: Path) -> None:
    tree = scratch.clone("t")
    done = image_stamp(scratch, tree, tmp_path, "row", "docking-pro:1.0.4",
                       ROW=row(revision="abc123def456"))
    assert done.rc == 0, done.out + done.err
    assert done.images == [{
        "tag": "docking-pro:1.0.4", "id": "0123456789ab", "created": "2020-01-01T00:00:00Z",
        "revision": "abc123def456", "older_than_head": "yes"}]


def test_an_image_without_a_label_says_none_and_a_newer_one_proves_nothing(
    scratch: Scratch, tmp_path: Path,
) -> None:
    tree = scratch.clone("t")
    for label in ("", "<no value>"):
        done = image_stamp(scratch, tree, tmp_path, "row", "a:b",
                           ROW=row(created="2099-01-01T00:00:00Z", revision=label))
        assert done.images[0]["revision"] == "NONE", label
        assert done.images[0]["older_than_head"] == "no"


def test_a_missing_image_is_missing_and_the_tree_line_still_prints(
    scratch: Scratch, tmp_path: Path,
) -> None:
    tree = scratch.clone("t")
    done = image_stamp(scratch, tree, tmp_path, "missing", "nope:1")
    assert done.rc == 0 and done.tree["head"] == scratch.head12(tree)
    assert done.images == [{"tag": "nope:1", "id": "MISSING", "created": "?", "revision": "?",
                            "older_than_head": "?"}]


def test_a_dead_daemon_is_unavailable_not_missing(scratch: Scratch, tmp_path: Path) -> None:
    tree = scratch.clone("t")
    for shim in ("down", "garbage"):
        done = image_stamp(scratch, tree, tmp_path, shim, "a:b")
        assert done.images[0]["id"] == "UNAVAILABLE", (shim, done.out)


def test_a_warning_on_either_stream_is_not_read_as_an_image_field(
    scratch: Scratch, tmp_path: Path,
) -> None:
    tree = scratch.clone("t")
    done = image_stamp(scratch, tree, tmp_path, "row", "a:b", ROW=row(),
                       STDERR_NOISE="WARNING: something about the daemon",
                       STDOUT_NOISE="Update available: docker 99")
    assert done.images[0]["id"] == "0123456789ab" and done.images[0]["tag"] == "a:b"


@pytest.mark.parametrize("delta, fraction, expected", [
    (-3600, "", "yes"),             # created an hour before the commit: cannot contain it
    (-1, ".123456789", "yes"),      # docker prints fractional seconds
    (0, "", "no"),                  # the same second proves nothing
    (3600, "", "no"),               # newer proves nothing either
])
def test_older_than_head_is_yes_only_when_the_image_cannot_contain_head(
    scratch: Scratch, tmp_path: Path, delta: int, fraction: str, expected: str,
) -> None:
    tree = scratch.clone("t")
    epoch = 1_700_000_000
    scratch.commit(tree, "dated.txt", epoch=epoch)
    done = image_stamp(scratch, tree, tmp_path, "row", "a:b",
                       ROW=row(created=iso(epoch + delta, fraction)))
    assert done.images[0]["older_than_head"] == expected, done.out


def test_a_created_time_that_is_not_utc_is_a_question_mark(scratch: Scratch, tmp_path: Path) -> None:
    tree = scratch.clone("t")
    done = image_stamp(scratch, tree, tmp_path, "row", "a:b",
                       ROW=row(created="2020-01-01T00:00:00+02:00"))
    assert done.images[0]["older_than_head"] == "?"


def test_several_images_print_in_order_after_the_tree_line(scratch: Scratch, tmp_path: Path) -> None:
    tree = scratch.clone("t")
    done = image_stamp(scratch, tree, tmp_path, "row", "one:1", "two:2", ROW=row())
    order = [ln.split()[0] for ln in done.out.splitlines()]
    assert order == ["TREE-STAMP", "IMAGE-STAMP", "IMAGE-STAMP"]
    assert [i["tag"] for i in done.images] == ["one:1", "two:2"]


# --------------------------------------------------------------- the rulebook bullet ---
QUOTED = re.compile(r"`(bash scripts/tree-stamp\.sh[^`]*)`")
FLAG = re.compile(r"--[a-z][a-z-]*")


def rulebook_bullets(text: str) -> list[str]:
    """Top-level bullets of a Markdown file: a ``- `` line and the lines under it."""
    found: list[list[str]] = []
    for line in text.splitlines():
        if line.startswith("- "):
            found.append([line])
        elif not line.strip() or line.startswith("#"):
            found.append([])
        elif found:
            found[-1].append(line)
    return ["\n".join(b) for b in found if b]


def quoted_commands(bullet: str) -> list[str]:
    """Each backticked ``bash scripts/tree-stamp.sh ...``, with `[optional]` parts dropped and
    `<placeholders>` filled in, on one line."""
    out = []
    for match in QUOTED.finditer(bullet):
        cmd = re.sub(r"\[[^\]]*\]", "", match.group(1))
        out.append(" ".join(re.sub(r"<[^>]*>", "x", cmd).split()))
    return out


def rulebook_problems(text: str, run) -> tuple[int, list[str]]:
    """(number of stamp commands quoted, what is wrong with the rulebook's account of them).

    ``run(argv)`` runs one quoted command and returns ``(exit code, stderr)``; the caller
    decides where, so a test can aim the same checker at a stale tree and at a current one.
    """
    problems: list[str] = []
    count = 0
    scripts_text = STAMP.read_text(encoding="utf-8") + GATE.read_text(encoding="utf-8")
    for bullet in rulebook_bullets(text):
        if "scripts/tree-stamp.sh" not in bullet:
            continue
        commands = quoted_commands(bullet)
        count += len(commands)
        if not commands:
            problems.append("a bullet names scripts/tree-stamp.sh but quotes no runnable command")
        for flag in sorted(set(FLAG.findall(bullet))):
            if flag not in scripts_text:
                problems.append(f"the bullet names {flag}, which neither script has")
        for cmd in commands:
            argv = shlex.split(cmd)
            want = 3 if "--require-current" in argv else 0
            rc, err = run(argv)
            if rc != want or (want == 3 and "STALE:" not in err):
                problems.append(f"`{cmd}` exited {rc} (stderr {err.strip()[:80]!r}); the rulebook "
                                f"promises {want}{' and a STALE: line' if want == 3 else ''}")
    return count, problems


def rulebook_verdict(text: str, run) -> list[str]:
    """What is wrong with a WHOLE rulebook's account of the stamp, silence included.

    ``rulebook_problems`` returns ``(0, [])`` for a text that never names the script, because
    a fragment that is not about the stamp has nothing wrong with it. A whole ``CLAUDE.md``
    that never names it has lost the rule, which is the one change most worth catching and
    the one a count nobody asserts cannot catch.
    """
    count, problems = rulebook_problems(text, run)
    if count < 1:
        return ["the rulebook quotes no `bash scripts/tree-stamp.sh` command at all: "
                "the stamp rule has been deleted", *problems]
    return problems


# What main adds to CLAUDE.md once the shortening has landed: the test's own sample of the
# bullet, and the text the controls doctor. It must stay in step with the real bullet only
# in the three things the checker reads: the quoted command, the flags, the exit code.
SAMPLE_BULLET = (
    "- **BEFORE ANY CLAIM ABOUT A TREE, AN IMAGE OR A BUILD, RUN "
    "`bash scripts/tree-stamp.sh --require-current` AND QUOTE ITS `TREE-STAMP` LINE.** "
    "Add `--image <tag>` for an image. It exits 3 when the tree is behind (4 with "
    "`--require-clean` when dirty). `scripts/merge-check.sh` refuses a full run on a stale "
    "or dirty tree; `--allow-behind` and `--allow-dirty` run anyway.\n"
)


@pytest.fixture
def stale_and_current(scratch: Scratch):
    stale = scratch.clone("stale")
    current = scratch.clone("current")
    scratch.advance()
    scratch.git(current, "fetch", "-q", "origin")
    scratch.git(current, "merge", "-q", "--ff-only", "origin/main")

    def runner(tree: Path):
        def run(argv: list[str]) -> tuple[int, str]:
            assert argv[0] == "bash" and argv[1] == "scripts/tree-stamp.sh", argv
            done = subprocess.run([bash, *argv[1:]], cwd=tree, env=scratch.env,
                                  capture_output=True, text=True, timeout=180)
            return done.returncode, done.stderr
        return run
    return runner(stale), runner(current)


def test_the_rulebook_check_passes_the_bullet_and_counts_its_command(stale_and_current) -> None:
    stale, _current = stale_and_current
    count, problems = rulebook_problems(SAMPLE_BULLET, stale)
    assert (count, problems) == (1, [])


def test_the_rulebook_check_goes_red_on_a_wrong_exit_an_invented_flag_and_no_command(
    stale_and_current,
) -> None:
    stale, current = stale_and_current
    _, wrong_tree = rulebook_problems(SAMPLE_BULLET, current)  # the promise 3 against a current tree
    assert any("exited 0" in p for p in wrong_tree), wrong_tree
    invented = SAMPLE_BULLET.replace("`--require-clean`", "`--require-everything`")
    assert any("--require-everything" in p for p in rulebook_problems(invented, stale)[1])
    prose = "- Run scripts/tree-stamp.sh before any claim about a tree.\n"
    assert any("no runnable command" in p for p in rulebook_problems(prose, stale)[1])
    unrelated = "- Run `bash scripts/other.sh --nonsense` first.\n"
    assert rulebook_problems(unrelated, stale) == (0, []), "only the stamp bullet is judged"


def test_the_rulebook_agrees_with_the_script(stale_and_current) -> None:
    """Reads the real CLAUDE.md. It must quote at least one stamp command; the command is run
    in a stale temp repo and must exit 3 with a STALE: line, and every flag the bullet names
    must exist in tree-stamp.sh or merge-check.sh."""
    stale, _current = stale_and_current
    text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8", errors="replace")
    count, problems = rulebook_problems(text, stale)
    assert rulebook_verdict(text, stale) == [], rulebook_verdict(text, stale)
    assert problems == [], problems
    assert count >= 1, "CLAUDE.md quotes no tree-stamp command"
    print(f"rulebook stamp commands checked: {count}")


def test_a_rulebook_that_no_longer_names_the_stamp_is_caught(stale_and_current) -> None:
    """The deletion case, run as the mutation that used to leave this file green.

    Takes the real CLAUDE.md and stops it naming the script, which is what removing the rule
    does. ``rulebook_problems`` is silent about that by design, so the first assertion pins
    the mutation as the right one rather than as a broken instrument; the control is the
    unmutated file, which must still come back clean.
    """
    stale, _current = stale_and_current
    text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8", errors="replace")
    deleted = text.replace("scripts/tree-stamp.sh", "scripts/no-such-stamp.sh")
    assert "scripts/tree-stamp.sh" not in deleted, "the mutation did not apply"

    assert rulebook_problems(deleted, stale) == (0, []), (
        "rulebook_problems is expected to stay quiet here; if it has something to say, this "
        "test is no longer measuring the deletion case")
    assert rulebook_verdict(text, stale) == [], "CONTROL: the real rulebook passes"
    assert any("has been deleted" in p for p in rulebook_verdict(deleted, stale)), (
        "a rulebook that quotes no stamp command must be a problem, not a count of zero")


# ------------------------------------------------------------- merge-check's refusal ---
class Gate:
    """The shipped merge-check.sh, run from a clone of the scratch origin with its tools stubbed.

    ``__call__`` is STRICT: no allow flags and no ``MERGE_CHECK_STAMP_NO_FETCH``, so the
    production defaults decide. Every stub call is logged, ``hold()`` makes a lock that
    somebody else owns, and ``assert_refused`` states what "nothing was run" means.
    """

    def __init__(self, scratch: Scratch, base: Path) -> None:
        self.scratch = scratch
        self.stubs = base / "stubs"
        self.log = base / "stubs.log"
        self.lock = base / "suite.lock"
        for name, body in (("python", PYTHON_STUB), ("npm", NPM_STUB), ("docker", DOCKER_STUB),
                           ("ps", PS_STUB)):
            write_stub(self.stubs, name, body)

    OWNER = "somebody else's leg\n"

    def hold(self) -> None:
        self.lock.mkdir()
        (self.lock / "owner").write_text(self.OWNER, encoding="utf-8")

    def __call__(self, tree: Path, *args: str, **env: str) -> Ran:
        full_env = dict(self.scratch.env)
        full_env.update(
            PATH=f"{self.stubs}{os.pathsep}{full_env['PATH']}",
            MERGE_CHECK_LOCK=self.lock.as_posix(),
            MERGE_CHECK_LOCK_HELPER=(tree / "scripts" / "write-lock-owner.sh").as_posix(),
            STUB_LOG=self.log.as_posix(), STUB_REPO=tree.as_posix(),
        )
        full_env.update(env)
        return Ran(subprocess.run(
            [bash, (tree / "scripts" / "merge-check.sh").as_posix(), "--session", SESSION, *args],
            cwd=tree, env=full_env, capture_output=True, text=True, timeout=240,
        ))

    @property
    def calls(self) -> list[str]:
        return self.log.read_text(encoding="utf-8").splitlines() if self.log.exists() else []

    def assert_refused(self, done: Ran, code: int, *named: str) -> None:
        """Refused BEFORE the lock and every step: held lock untouched (75 would mean the
        lock block was reached), no tool called, no step banner, and the way out is named."""
        assert done.rc == code, f"expected {code}, got {done.rc}\n{done.out}\n{done.err}"
        assert "nothing was run" in done.err
        assert "TREE-STAMP " in done.out, "the stamp line is printed even on a refusal"
        assert "========" not in done.out, f"a step ran:\n{done.out}"
        assert self.calls == [], f"a tool was called: {self.calls}"
        assert (self.lock / "owner").read_text(encoding="utf-8") == self.OWNER, "the owner file moved"
        assert sorted(p.name for p in self.lock.iterdir()) == ["owner"]
        for text in named:
            assert text in done.err, f"{text!r} not named in:\n{done.err}"


@pytest.fixture
def gate(scratch: Scratch, tmp_path: Path) -> Gate:
    return Gate(scratch, tmp_path)


def suffix(scratch: Scratch, tree: Path, behind: str = "0", dirty: str = "0") -> str:
    return (f"tested tree at start: head={scratch.head12(tree)} behind={behind} "
            f"dirty={dirty} fetched=")


def test_a_stale_tree_is_refused_before_the_lock_and_before_any_step(
    scratch: Scratch, gate: Gate,
) -> None:
    tree = scratch.clone("t")
    scratch.advance()
    gate.hold()
    done = gate(tree)
    gate.assert_refused(done, 76, "STALE:", "--allow-behind")
    assert done.tree["behind"] == "1"
    # The control that gives 76 its meaning: the same tree, allowed, reaches the lock (75).
    allowed = gate(tree, "--allow-behind")
    assert allowed.rc == 75 and "NOT RUN" in allowed.err, allowed.out + allowed.err
    # --no-lock removes the lock, not the refusal.
    assert gate(tree, "--no-lock").rc == 76
    assert gate.calls == []


def test_a_dirty_tree_is_refused_and_allow_behind_does_not_waive_it(
    scratch: Scratch, gate: Gate,
) -> None:
    tree = scratch.clone("t")
    (tree / "first.txt").write_text("changed\n", encoding="utf-8")
    gate.hold()
    gate.assert_refused(gate(tree), 77, "DIRTY:", "--allow-dirty")
    gate.assert_refused(gate(tree, "--allow-behind"), 77, "--allow-dirty")
    allowed = gate(tree, "--allow-dirty")
    assert allowed.rc == 75, allowed.out + allowed.err  # reached the lock


def test_a_tree_that_cannot_reach_origin_is_refused_not_assumed_current(
    scratch: Scratch, gate: Gate,
) -> None:
    tree = scratch.clone("t")
    scratch.remove_origin()
    gate.hold()
    done = gate(tree)
    gate.assert_refused(done, 76, "could not fetch", "--allow-behind")
    assert done.tree["fetched"] == "FAILED" and done.tree["behind"] == "?"


def test_a_stale_and_dirty_tree_is_refused_as_stale_first(scratch: Scratch, gate: Gate) -> None:
    tree = scratch.clone("t")
    scratch.advance()
    (tree / "new.txt").write_text("new\n", encoding="utf-8")
    gate.hold()
    done = gate(tree)
    gate.assert_refused(done, 76, "STALE:", "DIRTY:", "--allow-behind", "--allow-dirty")
    gate.assert_refused(gate(tree, "--allow-behind"), 77, "--allow-dirty")
    assert gate(tree, "--allow-behind", "--allow-dirty").rc == 75  # both waived: reaches the lock


@pytest.mark.parametrize("stub, why", [
    ("#!/usr/bin/env bash\nexit 0\n", "prints nothing and exits 0"),
    ("#!/usr/bin/env bash\necho 'TREE-STAMP path=/x head=UNKNOWN branch=main "
     "origin_main=0123456789ab behind=0 ahead=0 dirty=0 fetched=2026-01-01T00:00:00Z'\nexit 0\n",
     "a perfect line that cannot name the commit"),
    ("#!/usr/bin/env bash\necho 'TREE-STAMP junk behind=0'\nexit 0\n", "garbled line"),
    ("#!/usr/bin/env bash\necho 'TREE-STAMP path=/x head=0123456789ab branch=main "
     "origin_main=0123456789ab behind=0 ahead=0 dirty=0 fetched=SKIPPED'\nexit 0\n",
     "a perfect line whose fetch was skipped"),
    ("#!/usr/bin/env bash\necho 'TREE-STAMP path=/x head=0123456789ab branch=main "
     "origin_main=0123456789ab behind=0 behind=0 ahead=0 dirty=0 fetched=2026-01-01T00:00:00Z'\n"
     "exit 0\n", "a key twice"),
    ("#!/usr/bin/env bash\necho 'TREE-STAMP path=/x head=0123456789ab branch=main "
     "origin_main=0123456789ab behind=0 ahead=0 dirty=0 fetched=2026-01-01T00:00:00Z'\n"
     "exit 3\n", "a current line but the stamp's own exit says stale"),
])
def test_the_decision_is_made_from_the_stamp_line_not_from_its_exit_code(
    scratch: Scratch, gate: Gate, stub: str, why: str,
) -> None:
    """The tree is committed with a stamp script that lies, so it is clean and current: the
    only thing wrong is what the stamp says."""
    tree = scratch.clone("t")
    write_stub(tree / "scripts", "tree-stamp.sh", stub)
    scratch.git(tree, "add", "-A")
    scratch.git(tree, "commit", "-q", "-m", "a lying stamp")
    gate.hold()
    done = gate(tree)
    assert done.rc == 76, f"{why}: {done.out}{done.err}"
    gate.assert_refused(done, 76, "STALE:", "--allow-behind")


def test_the_dirty_decision_is_made_from_the_stamp_line_too(scratch: Scratch, gate: Gate) -> None:
    """A stamp that says dirty=3 and exits 0 is dirty: --allow-behind does not waive it."""
    tree = scratch.clone("t")
    write_stub(tree / "scripts", "tree-stamp.sh", (
        "#!/usr/bin/env bash\necho 'TREE-STAMP path=/x head=0123456789ab branch=main "
        "origin_main=0123456789ab behind=0 ahead=0 dirty=3 fetched=2026-01-01T00:00:00Z'\nexit 0\n"))
    scratch.git(tree, "add", "-A")
    scratch.git(tree, "commit", "-q", "-m", "a stamp that reports three dirty paths")
    gate.hold()
    gate.assert_refused(gate(tree), 77, "DIRTY:", "--allow-dirty")
    gate.assert_refused(gate(tree, "--allow-behind"), 77, "--allow-dirty")
    waived = gate(tree, "--allow-dirty")
    assert waived.rc == 75, waived.out + waived.err  # reached the lock: that is what waiving means


def test_a_worktree_path_containing_behind_equals_is_not_mistaken_for_the_field(
    scratch: Scratch, gate: Gate,
) -> None:
    tree = scratch.clone("x/behind=9/t")
    done = gate(tree, MERGE_CHECK_FAKE="1")
    assert done.rc == 3 and "FAKE RUN" in done.out, done.out + done.err  # not refused as behind=9
    assert suffix(scratch, tree) in done.out
    scratch.advance()
    gate.hold()
    refused = gate(tree)
    gate.assert_refused(refused, 76, "1 commit(s) behind")  # the real number, not the path's 9


def test_a_copy_of_the_gate_nested_in_another_repo_is_refused_not_stamped_as_the_parent(
    scratch: Scratch, gate: Gate,
) -> None:
    tree = scratch.clone("t")
    nested = nested_copy(scratch, tree)
    gate.hold()
    done = gate(nested)
    gate.assert_refused(done, 76, "STALE:", "not its root", "--allow-behind")
    assert done.out.split("TREE-STAMP ", 1)[1].split()[0].endswith("/nested")
    assert "head=UNKNOWN" in done.out
    # The control that gives 76 its meaning: the parent itself, current and clean, is not refused.
    assert gate(tree).rc == 75


def test_a_tree_without_the_stamp_script_or_not_a_git_tree_is_refused(
    scratch: Scratch, gate: Gate, tmp_path: Path,
) -> None:
    tree = scratch.clone("t")
    (tree / "scripts" / "tree-stamp.sh").unlink()
    scratch.git(tree, "add", "-A")
    scratch.git(tree, "commit", "-q", "-m", "no stamp")
    gate.hold()
    gate.assert_refused(gate(tree), 76, "STALE:")
    partial = gate(tree, "--only", "rules")
    assert partial.rc == 2 and "TREE-STAMP UNAVAILABLE" in partial.out, partial.out + partial.err
    # A directory that is not a git tree at all (a container without git, an exported copy).
    bare = tmp_path / "exported"
    for name in ("merge-check.sh", "tree-stamp.sh", "write-lock-owner.sh"):
        (bare / "scripts").mkdir(parents=True, exist_ok=True)
        shutil.copy(SCRIPTS / name, bare / "scripts" / name)
    gate.log.unlink()  # the partial run above called the python stub; the refusal below must not
    gate.assert_refused(gate(bare), 76, "STALE:")


def test_a_current_clean_tree_is_not_refused_and_the_verdict_names_the_commit(
    scratch: Scratch, gate: Gate,
) -> None:
    tree = scratch.clone("t")
    done = gate(tree, MERGE_CHECK_FAKE="1")
    assert done.rc == 3 and "FAKE RUN" in done.out, done.out + done.err
    assert [ln.split()[1] for ln in done.out.splitlines() if ln.startswith("PASS ")] == [
        "rules", "suite", "suite-pro", "suite-enterprise", "web", "image", "first-hour",
    ], "the steps did not all run"
    assert suffix(scratch, tree) in done.out
    assert "ALLOWED" not in done.out and "NOTE:" not in done.out


def test_a_tree_ahead_of_origin_main_runs(scratch: Scratch, gate: Gate) -> None:
    tree = scratch.clone("t")
    scratch.commit(tree, "mine.txt")
    done = gate(tree, MERGE_CHECK_FAKE="1")
    assert done.rc == 3 and "FAKE RUN" in done.out, done.out + done.err
    assert done.tree["ahead"] == "1" and suffix(scratch, tree) in done.out  # the NEW head


def test_each_override_runs_and_is_named_in_the_verdict_only_when_it_waived_something(
    scratch: Scratch, gate: Gate,
) -> None:
    tree = scratch.clone("t")
    clean = gate(tree, "--allow-behind", "--allow-dirty", MERGE_CHECK_FAKE="1")
    assert "ALLOWED" not in clean.out, "nothing was waived, so nothing may be marked"
    scratch.advance()
    behind = gate(tree, "--allow-behind", MERGE_CHECK_FAKE="1")
    assert behind.rc == 3 and "behind=1 (ALLOWED)" in behind.out, behind.out + behind.err
    assert "NOTE: this tree is 1 commit(s) behind origin/main" in behind.out
    assert "dirty=0 fetched=" in behind.out
    (tree / "new.txt").write_text("new\n", encoding="utf-8")
    dirty = gate(tree, "--allow-behind", "--allow-dirty", MERGE_CHECK_FAKE="1")
    assert "behind=1 (ALLOWED) dirty=1 (ALLOWED) fetched=" in dirty.out, dirty.out


def test_a_full_pass_carries_the_commit_it_tested_and_takes_and_frees_the_lock(
    scratch: Scratch, gate: Gate,
) -> None:
    tree = scratch.clone("t")
    scratch.commit(tree, "mine.txt")
    done = gate(tree)
    assert done.rc == 0, done.out + done.err
    assert "lock taken" in done.out and "lock released" in done.out and not gate.lock.exists()
    verdict = [ln for ln in done.out.splitlines() if ln.startswith("PASS: ")]
    assert len(verdict) == 1 and "Safe to merge." in verdict[0]
    assert suffix(scratch, tree) in verdict[0], verdict
    # Every step really ran: the stubs saw the test runner, the image build and the container.
    assert any(c.startswith("python -m pytest") for c in gate.calls), gate.calls
    # The rules step really runs this file: dropping it from run_rules must turn this red.
    assert any(c.startswith("python -m pytest") and "tests/test_tree_stamp.py" in c
               for c in gate.calls), gate.calls
    assert any(c.startswith("docker build") for c in gate.calls), gate.calls


def test_a_head_that_moves_while_the_gate_runs_is_a_fail_never_a_pass(
    scratch: Scratch, gate: Gate,
) -> None:
    tree = scratch.clone("t")
    start = scratch.head12(tree)
    done = gate(tree, STUB_COMMIT="1")
    assert done.rc == 1, done.out + done.err
    assert "Safe to merge" not in done.out and "PASS:" not in done.out
    moved = [ln for ln in done.out.splitlines() if ln.startswith("FAIL: HEAD moved")]
    assert len(moved) == 1 and f"started at {start}" in moved[0], done.out
    assert f"tested tree at start: head={start} behind=0 dirty=0 fetched=" in moved[0], moved
    assert f"now {scratch.head12(tree)}" in moved[0] and scratch.head12(tree) != start
    assert not gate.lock.exists(), "the lock must still be released"
    # The same moving HEAD cannot turn a partial run's green into an exit 2 either.
    again = gate(tree, "--only", "rules", STUB_COMMIT="1")
    assert again.rc == 1 and "PARTIAL RUN" not in again.out


def test_the_gate_reads_its_end_head_with_msys_path_conversion_off(
    scratch: Scratch, gate: Gate,
) -> None:
    """Found by the first host run: with ``MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*'`` exported,
    ``git -C "$REPO"`` got ``/c/...`` and returned nothing, so EVERY real PASS ended
    ``FAIL: HEAD moved ... now UNREADABLE``. The end-of-run read must work with them set."""
    tree = scratch.clone("t")
    done = gate(tree, **MSYS_OFF)
    assert done.rc == 0 and "UNREADABLE" not in done.out, done.out + done.err
    assert any(ln.startswith("PASS: ") and "Safe to merge." in ln for ln in done.out.splitlines())
    start = scratch.head12(tree)
    moved = gate(tree, STUB_COMMIT="1", **MSYS_OFF)
    assert moved.rc == 1 and "UNREADABLE" not in moved.out, moved.out + moved.err
    # It READ the new head: a read that failed would print UNREADABLE, not a sha.
    assert f"now {scratch.head12(tree)}" in moved.out and scratch.head12(tree) != start
    partial = gate(tree, "--only", "rules", **MSYS_OFF)
    assert partial.rc == 2 and "PARTIAL RUN" in partial.out, partial.out + partial.err


def test_a_failing_step_fails_the_gate_and_the_verdict_still_names_the_commit(
    scratch: Scratch, gate: Gate,
) -> None:
    tree = scratch.clone("t")
    done = gate(tree, STUB_FAIL="1")
    assert done.rc == 1, done.out + done.err
    assert "FAIL rules" in done.out and "Safe to merge" not in done.out
    verdict = [ln for ln in done.out.splitlines() if ln.startswith("FAIL: do not merge")]
    assert len(verdict) == 1, done.out
    assert suffix(scratch, tree) in verdict[0], verdict
    assert not gate.lock.exists(), "the lock must still be released"


@pytest.mark.parametrize("make_stale, make_dirty", [
    (False, False), (True, False), (False, True), (True, True)])
def test_partial_runs_on_a_stale_or_dirty_tree_are_not_refused_and_say_so(
    scratch: Scratch, gate: Gate, make_stale: bool, make_dirty: bool,
) -> None:
    tree = scratch.clone("t")
    if make_stale:
        scratch.advance()
    if make_dirty:
        (tree / "new.txt").write_text("new\n", encoding="utf-8")
    done = gate(tree, "--only", "rules")
    assert done.rc == 2 and "PARTIAL RUN" in done.out, done.out + done.err
    assert "this is not a merge-check pass" in done.out
    verdict = [ln for ln in done.out.splitlines() if ln.startswith("PARTIAL RUN")]
    assert len(verdict) == 1, done.out
    assert suffix(scratch, tree, behind="1" if make_stale else "0",
                  dirty="1" if make_dirty else "0") in verdict[0], verdict
    assert ("NOTE:" in done.out) == (make_stale or make_dirty), done.out
    if make_stale:
        assert "NOTE: this tree is 1 commit(s) behind origin/main" in done.out
    if make_dirty:
        assert "NOTE: dirty=1" in done.out
    quick = gate(tree, "--quick", MERGE_CHECK_FAKE="1")
    assert quick.rc == 3 and "FAKE RUN" in quick.out, quick.out + quick.err
