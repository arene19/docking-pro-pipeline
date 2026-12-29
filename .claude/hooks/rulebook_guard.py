"""SessionStart guard: does the CLAUDE.md this chat was handed match origin/main?

The harness loads `CLAUDE.md` from whatever tree a chat sits in, and nothing
told the chat which tree that was. On 2026-12-29 the main checkout held an
UNTRACKED `CLAUDE.md` on a HEAD that predates the rulebook being committed; its
CI section said "CI works. Read it." where origin/main says CI is off until
2027-01-01 and reading a CI log is itself against the notice. Every chat started
there was handed that file as its standing instructions. No existing check could
see it: `git worktree add` copies no untracked file, so a worktree cannot look
at it, and `git check-ignore` refuses paths outside the worktree.

This runs at SessionStart and compares, for the session's own tree AND for the
main checkout (reachable from any worktree via `git rev-parse --git-common-dir`),
every path in GUARDED against `git show origin/main:<path>`.

Run it by hand from any tree:

    python -I .claude/hooks/rulebook_guard.py --check

Exit 1 on drift or on not being able to tell; 0 only when every guarded path
agrees with origin/main, or differs because this branch is deliberately editing
it. Tests: `python -I .claude/hooks/test_rulebook_guard.py`.

Comparisons are newline-normalised. `core.autocrlf` is true on the Windows box,
so a working copy carries CR bytes the committed blob does not; a byte
comparison would fire on every machine always.
"""
import json
import os
import subprocess
import sys

# CLAUDE.md is the prose half of the rulebook. `.claude/settings.json` and the
# hooks it names are the mechanical half -- a tree running a stale hook is the
# same defect wearing different clothes, and the main checkout is doing exactly
# that right now. Derived from origin/main rather than hardcoded, so a hook
# added later is covered without editing this list.
EXTRA_ROOTS = (".claude",)
SKIP_PREFIXES = (".claude/worktrees/",)

LOUD = ("MISSING_ON_DISK", "UNTRACKED_DRIFT", "BEHIND_MAIN")
QUIET = ("EDITED_ON_BRANCH",)
BAR = "=" * 68


def norm(text):
    """Newline-normalise. Never compare bytes: see the module docstring."""
    if text is None:
        return None
    return text.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")


def git(root, *args):
    """(rc, stdout) for a git command in `root`. Never raises, never fetches."""
    try:
        p = subprocess.run(
            ["git", "-C", root] + list(args),
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
    except (OSError, ValueError) as exc:  # git not on PATH
        return 127, str(exc)
    return p.returncode, p.stdout


def show(root, ref, path):
    """Text of `ref:path`, or None when that commit has no such path.

    `git rev-parse <ref>:<path>` prints its ARGUMENT and exits 128 for a path
    not in the commit, so an absent file reads as a blob hash. `cat-file -e`
    and `show` answer by exit code instead.
    """
    rc, out = git(root, "show", "%s:%s" % (ref, path))
    return out if rc == 0 else None


def classify(disk, main_text, head_text, base_text, main_is_ancestor):
    """Pure verdict from already-normalised texts. None means absent.

    `disk` absent, or differing from origin/main while this branch has not
    itself touched the file, is the failure. A branch that IS editing the
    rulebook is normal and must not be cried wolf at.
    """
    if disk is None:
        return "MISSING_ON_DISK"
    if main_text is None:
        return "NOT_IN_MAIN"
    if disk == main_text:
        return "MATCHES_MAIN"
    if head_text is None:
        # On disk, absent from HEAD: invisible to every git-based check that
        # assumes the file is tracked. This is the one that bit us.
        return "UNTRACKED_DRIFT"
    if main_is_ancestor:
        # The branch contains origin/main, so any difference is this branch's
        # own work -- committed, or uncommitted on top of it.
        return "EDITED_ON_BRANCH"
    if base_text is None:
        return "UNTRACKED_DRIFT"
    if head_text != base_text or disk != head_text:
        return "EDITED_ON_BRANCH"
    # The branch left the file at the fork point and origin/main moved it on.
    return "BEHIND_MAIN"


def guarded_paths(root):
    """CLAUDE.md plus every file origin/main tracks under .claude/.

    The pathspec is part of the instrument: this covers those paths and nothing
    else -- not docs/, not src/, not a tree's untracked extras.
    """
    paths = ["CLAUDE.md"]
    rc, out = git(root, "ls-tree", "-r", "--name-only", "origin/main", "--", *EXTRA_ROOTS)
    if rc == 0:
        for line in out.splitlines():
            p = line.strip()
            if p and not p.startswith(SKIP_PREFIXES) and p not in paths:
                paths.append(p)
    return paths


def read_disk(root, path):
    full = os.path.join(root, *path.split("/"))
    try:
        with open(full, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return None


def survey(root):
    """Verdicts for one tree. ('CANNOT_TELL', reason) when git cannot answer."""
    rc, _ = git(root, "rev-parse", "--verify", "origin/main")
    if rc == 127:
        return None, "git is not on PATH"
    if rc != 0:
        return None, ("no local `origin/main` ref in %s -- nothing to compare "
                      "against, and this guard never fetches" % root)
    head_rc, _ = git(root, "rev-parse", "--verify", "HEAD")
    # --is-ancestor only after both refs verify, or `|| echo` prints a
    # confident false answer.
    anc = False
    if head_rc == 0:
        anc = git(root, "merge-base", "--is-ancestor", "origin/main", "HEAD")[0] == 0
    base_rc, base = git(root, "merge-base", "origin/main", "HEAD")
    base_ref = base.strip() if base_rc == 0 and base.strip() else None

    out = {}
    for path in guarded_paths(root):
        head_text = norm(show(root, "HEAD", path)) if head_rc == 0 else None
        base_text = norm(show(root, base_ref, path)) if base_ref else None
        out[path] = classify(
            norm(read_disk(root, path)), norm(show(root, "origin/main", path)),
            head_text, base_text, anc,
        )
    return out, None


def diff_excerpt(root, path, limit=14):
    """Bounded unified diff. `limit` is lines of diff, not lines of file."""
    import difflib
    a = (norm(show(root, "origin/main", path)) or "").split("\n")
    b = (norm(read_disk(root, path)) or "").split("\n")
    lines = list(difflib.unified_diff(a, b, "origin/main:" + path,
                                      "on disk in " + root, n=0, lineterm=""))
    if len(lines) > limit:
        lines = lines[:limit] + [
            "... (%d more diff lines; the whole file is `git show origin/main:%s`)"
            % (len(lines) - limit, path)]
    return lines


def roots(cwd):
    """(session tree root, main checkout root). Equal when cwd IS the main one."""
    rc, top = git(cwd, "rev-parse", "--show-toplevel")
    if rc != 0:
        return None, None
    top = os.path.abspath(top.strip())
    rc, common = git(cwd, "rev-parse", "--git-common-dir")
    if rc != 0:
        return top, None
    common = common.strip()
    if not os.path.isabs(common):
        common = os.path.join(top, common)
    return top, os.path.abspath(os.path.join(common, os.pardir))


def report(cwd, verbose=False):
    """(lines, loud) -- `loud` is True when something must not be trusted."""
    lines, loud = [], False
    if not os.path.isdir(cwd):
        # An MSYS-style /c/Users/... reaches native git.exe as nonsense. Say
        # that, rather than "not a git tree", which is a different finding and
        # would be false about a path that IS one, spelled for another shell.
        # No falling back to os.getcwd(): answering about a tree other than the
        # one asked about is the whole mistake this guard exists to stop.
        return (["[rulebook guard] CANNOT TELL: the directory this hook was "
                 "handed, %r, is not one this process can open, so the loaded "
                 "CLAUDE.md was NOT compared with origin/main." % cwd], True)
    session, main = roots(cwd)
    if session is None:
        return (["[rulebook guard] CANNOT TELL: %s is not a git tree, so the "
                 "loaded CLAUDE.md cannot be compared with origin/main." % cwd], True)

    seen = []
    for label, root in (("this session's tree", session), ("the MAIN CHECKOUT", main)):
        if root is None or os.path.normcase(root) in seen:
            continue
        seen.append(os.path.normcase(root))
        found, reason = survey(root)
        if found is None:
            lines.append("[rulebook guard] CANNOT TELL for %s (%s): %s"
                         % (label, root, reason))
            loud = True
            continue
        bad = {p: v for p, v in found.items() if v in LOUD}
        note = {p: v for p, v in found.items() if v in QUIET}
        if bad:
            loud = True
            lines.append("")
            lines.append(BAR)
            lines.append("!! STALE RULEBOOK in %s" % label)
            lines.append("!! %s" % root)
            lines.append("!! These paths do NOT match origin/main. Do not trust them.")
            for p, v in sorted(bad.items()):
                lines.append("!!   %-34s %s" % (p, v))
            lines.append(BAR)
            if "CLAUDE.md" in bad:
                lines.append("The standing rules this chat was handed are not the "
                             "committed ones. Read them with:")
                lines.append("    git show origin/main:CLAUDE.md")
                lines.extend("  " + ln for ln in
                             diff_excerpt(root, "CLAUDE.md", 60 if verbose else 14))
            if bad.get("CLAUDE.md") == "UNTRACKED_DRIFT" or any(
                    v == "UNTRACKED_DRIFT" for v in bad.values()):
                lines.append("UNTRACKED_DRIFT = on disk, absent from that tree's HEAD. "
                             "No worktree can see it; `git worktree add` copies no "
                             "untracked file. Removing it in the main checkout is the "
                             "owner's call -- report it, do not delete it.")
        for p, v in sorted(note.items()):
            lines.append("[rulebook guard] %s differs from origin/main in %s "
                         "(%s) -- taken as a deliberate edit, not drift."
                         % (p, label, v))
        if verbose and not bad and not note:
            lines.append("[rulebook guard] %s: every guarded path matches "
                         "origin/main (%d checked)." % (label, len(found)))
    return lines, loud


def run():
    """SessionStart hook. The matcher in .claude/settings.json and this gate
    must agree; that exact pair left the PowerShell tool unguarded for weeks."""
    try:
        data = json.load(sys.stdin)
    except Exception:
        return 0
    if data.get("hook_event_name") != "SessionStart":
        return 0
    cwd = data.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    lines, loud = report(cwd)
    if not lines:
        return 0
    text = "\n".join(lines).strip("\n")
    if loud:
        # The chat is the thing being misled, so the warning has to reach its
        # context; the user sees stderr.
        sys.stderr.write(text + "\n")
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "SessionStart", "additionalContext": text}}))
    return 0


def main(argv):
    if "--check" in argv:
        lines, loud = report(os.getcwd(), verbose=True)
        for ln in lines:
            print(ln)
        return 1 if loud else 0
    return run()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
