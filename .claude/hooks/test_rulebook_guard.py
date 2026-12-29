"""Tests for rulebook_guard.py. Run: python -I .claude/hooks/test_rulebook_guard.py

Three layers, because each can be green while the next is broken:

  1. classify() over the facts, asserting the EXACT verdict -- membership
     ("did it flag something") answers whether the instrument can see anything,
     not whether it sees only what is there.
  2. survey()/report() over throwaway git repos built into each real shape,
     including the one that bit us: a worktree whose MAIN CHECKOUT holds an
     untracked CLAUDE.md on a HEAD that predates the rulebook.
  3. The hook entry point, fed real SessionStart JSON. Layer 1 and 2 cannot see
     the event gate in run() -- which is exactly how the PowerShell tool went
     unguarded: the parser was right and nothing tested what invoked it.

Every fixture is a fresh temp repo; nothing here touches this machine's trees.
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile

HOOKS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HOOKS)
from rulebook_guard import classify, norm, report, survey  # noqa: E402

GUARD = os.path.join(HOOKS, "rulebook_guard.py")
REAL = "# docking-pro-pipeline\n\nCI IS OFF UNTIL 2027-01-01. Do not try it.\n"
STALE = "# docking-pro-pipeline\n\nCI works. Read it.\n"
NEWER = REAL + "\nAnd one more rule main added later.\n"

fails = []
run_count = [0]


def check(label, got, want):
    run_count[0] += 1
    ok = got == want
    if not ok:
        fails.append(label)
    print(("PASS " if ok else "FAIL ") + label.ljust(46)
          + repr(got) + (" " if ok else "  want=" + repr(want)))


def write(path, text, newline="\n"):
    """Write through a temp file and os.replace. `open(path, "w")` truncates
    BEFORE it validates its own arguments, so a bad newline= leaves 0 bytes."""
    d = os.path.dirname(os.path.abspath(path)) or "."
    fd, tmp = tempfile.mkstemp(dir=d)
    with io.open(fd, "w", encoding="utf-8", newline=newline) as fh:
        fh.write(text)
    os.replace(tmp, path)


def g(root, *args):
    p = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", root] + list(args),
        capture_output=True, text=True)
    if p.returncode and "--is-ancestor" not in args:
        raise SystemExit("fixture git failed: %s\n%s%s" % (args, p.stdout, p.stderr))
    return p.stdout.strip()


# ---------------------------------------------------------------------------
# 1. classify(): the facts in, the verdict out.
print("--- classify ---")
CASES = [
    # disk,  main,  head,  base,  main_is_ancestor        want
    ((REAL,  REAL,  REAL,  REAL,  True),  "MATCHES_MAIN",   "identical to main"),
    ((REAL,  REAL,  None,  None,  False), "MATCHES_MAIN",   "untracked but correct"),
    ((STALE, REAL,  None,  None,  False), "UNTRACKED_DRIFT", "THE REAL ONE: stale+untracked"),
    ((STALE, REAL,  None,  None,  True),  "UNTRACKED_DRIFT", "stale, deleted from HEAD"),
    ((STALE, REAL,  STALE, REAL,  True),  "EDITED_ON_BRANCH", "committed edit, branch has main"),
    ((STALE, REAL,  REAL,  REAL,  True),  "EDITED_ON_BRANCH", "uncommitted edit on main"),
    ((STALE, REAL,  STALE, REAL,  False), "EDITED_ON_BRANCH", "branch changed it, main moved"),
    ((STALE, REAL,  REAL,  STALE, False), "EDITED_ON_BRANCH", "uncommitted, main moved"),
    ((REAL,  NEWER, REAL,  REAL,  False), "BEHIND_MAIN",     "main moved, branch did not"),
    ((None,  REAL,  REAL,  REAL,  True),  "MISSING_ON_DISK", "no rulebook on disk"),
    ((REAL,  None,  REAL,  REAL,  True),  "NOT_IN_MAIN",     "path main does not carry"),
    ((STALE, REAL,  STALE, None,  False), "UNTRACKED_DRIFT", "no shared history for the file"),
    ((STALE, REAL,  None,  REAL,  False), "UNTRACKED_DRIFT", "gone from HEAD, was at the fork"),
]
for args, want, label in CASES:
    check(label, classify(*args), want)

print()
print("--- norm (CRLF: a byte comparison would fire on every machine always) ---")
check("CRLF disk vs LF blob is MATCHES_MAIN",
      classify(norm(REAL.replace("\n", "\r\n")), norm(REAL), norm(REAL), norm(REAL), True),
      "MATCHES_MAIN")
check("control: unnormalised CRLF would NOT match",
      REAL.replace("\n", "\r\n") == REAL, False)
check("control: normalisation does not hide real drift",
      classify(norm(STALE.replace("\n", "\r\n")), norm(REAL), None, None, False),
      "UNTRACKED_DRIFT")
check("trailing-newline-only difference is a match",
      classify(norm(REAL + "\n\n"), norm(REAL), norm(REAL), norm(REAL), True),
      "MATCHES_MAIN")

print()
print("--- where CR bytes actually die ---")
_crlf = os.path.join(tempfile.mkdtemp(prefix="crlf_"), "f.md")
write(_crlf, REAL, newline="\r\n")
check("the file on disk really has CRLF",
      io.open(_crlf, "rb").read().count(b"\r\n"), REAL.count("\n"))
import rulebook_guard as _rg  # noqa: E402
check("read_disk already strips CR (universal newlines)",
      "\r" in (_rg.read_disk(os.path.dirname(_crlf), "f.md") or ""), False)
check("so does git output (text=True)",
      "\r" in (_rg.git(os.path.dirname(_crlf), "--version")[1] or ""), False)
check("norm() is therefore belt-and-braces for CR, and load-bearing for "
      "trailing newlines", (norm("a\n\n\n"), norm("a")), ("a", "a"))

# ---------------------------------------------------------------------------
# 2. Real git trees.
print()
print("--- git fixtures ---")
TMP = tempfile.mkdtemp(prefix="rulebook_guard_test_")


def base_repo(name):
    """A repo whose origin/main carries REAL, with one pre-rulebook commit."""
    root = os.path.join(TMP, name)
    os.makedirs(root)
    g(root, "init", "-q", "-b", "main")
    write(os.path.join(root, "README.md"), "before the rulebook\n")
    g(root, "add", "README.md")
    g(root, "commit", "-qm", "pre-rulebook")
    pre = g(root, "rev-parse", "HEAD")
    write(os.path.join(root, "CLAUDE.md"), REAL)
    g(root, "add", "CLAUDE.md")
    g(root, "commit", "-qm", "add rulebook")
    g(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    return root, pre


def verdicts(root):
    found, reason = survey(root)
    return reason if found is None else found


# able to pass
root, pre = base_repo("clean")
check("clean tree: exact verdict set", verdicts(root), {"CLAUDE.md": "MATCHES_MAIN"})

# able to pass with CRLF on disk, which is how this machine checks files out
root, pre = base_repo("crlf")
write(os.path.join(root, "CLAUDE.md"), REAL, newline="\r\n")
disk = io.open(os.path.join(root, "CLAUDE.md"), "rb").read()
check("fixture really has CR bytes", disk.count(b"\r"), REAL.count("\n"))
check("CRLF working copy: still MATCHES_MAIN", verdicts(root), {"CLAUDE.md": "MATCHES_MAIN"})

# able to fail: THE REAL SHAPE -- HEAD predates the rulebook, file untracked
root, pre = base_repo("stale_untracked")
g(root, "reset", "-q", "--hard", pre)
write(os.path.join(root, "CLAUDE.md"), STALE)
check("planted stale is untracked", g(root, "status", "--porcelain", "--", "CLAUDE.md"),
      "?? CLAUDE.md")
check("stale+untracked: exact verdict set", verdicts(root),
      {"CLAUDE.md": "UNTRACKED_DRIFT"})

# the same tree with the CORRECT text, still untracked: must NOT fire
write(os.path.join(root, "CLAUDE.md"), REAL)
check("untracked but current: not flagged", verdicts(root), {"CLAUDE.md": "MATCHES_MAIN"})

# a chat deliberately editing the rulebook on a branch: must NOT fire loudly
root, pre = base_repo("editing")
g(root, "checkout", "-qb", "claude/rulebook-edit")
write(os.path.join(root, "CLAUDE.md"), REAL + "\nA rule this branch is adding.\n")
check("mid-edit, uncommitted: EDITED_ON_BRANCH", verdicts(root),
      {"CLAUDE.md": "EDITED_ON_BRANCH"})
g(root, "add", "CLAUDE.md")
g(root, "commit", "-qm", "edit the rulebook")
check("mid-edit, committed: EDITED_ON_BRANCH", verdicts(root),
      {"CLAUDE.md": "EDITED_ON_BRANCH"})

# branch forked before main changed the rulebook, and did not touch it itself
root, pre = base_repo("behind")
g(root, "checkout", "-qb", "claude/other-work")
write(os.path.join(root, "notes.md"), "unrelated\n")
g(root, "add", "notes.md")
g(root, "commit", "-qm", "unrelated work")
g(root, "checkout", "-q", "main")
write(os.path.join(root, "CLAUDE.md"), NEWER)
g(root, "add", "CLAUDE.md")
g(root, "commit", "-qm", "main moves the rulebook on")
g(root, "update-ref", "refs/remotes/origin/main", "HEAD")
g(root, "checkout", "-q", "claude/other-work")
check("behind main, untouched here: BEHIND_MAIN", verdicts(root),
      {"CLAUDE.md": "BEHIND_MAIN"})

# gone from disk
root, pre = base_repo("missing")
os.remove(os.path.join(root, "CLAUDE.md"))
check("removed from disk: MISSING_ON_DISK", verdicts(root),
      {"CLAUDE.md": "MISSING_ON_DISK"})

# cannot tell: no local origin/main. Must be VISIBLE, never a silent pass.
root, pre = base_repo("no_origin")
g(root, "update-ref", "-d", "refs/remotes/origin/main")
res = verdicts(root)
check("no origin/main ref: survey cannot tell", isinstance(res, str), True)
lines, loud = report(root)
check("cannot-tell is loud, not a silent pass", loud, True)
check("cannot-tell says why", any("origin/main" in l and "CANNOT TELL" in l for l in lines), True)

# not a git tree at all
nongit = os.path.join(TMP, "nongit")
os.makedirs(nongit)
lines, loud = report(nongit)
check("non-git cwd: loud", loud, True)
check("non-git cwd says it is not a git tree",
      any("not a git tree" in l for l in lines), True)

# A cwd this process cannot open at all -- an MSYS /c/... path reaching
# native git.exe is the live case. It must not be reported as "not a git tree".
lines, loud = report("/c/definitely/not/here")
check("unopenable cwd: loud", loud, True)
check("unopenable cwd is not called 'not a git tree'",
      any("not a git tree" in l for l in lines), False)
check("unopenable cwd says what it could not do",
      any("is not one this process can open" in l for l in lines), True)

# THE REAL SHAPE, END TO END: a clean worktree whose MAIN CHECKOUT is stale.
# A worktree cannot see this by reading its own files; `git worktree add`
# copies no untracked file.
root, pre = base_repo("with_worktree")
wt = os.path.join(TMP, "wt")
g(root, "worktree", "add", "-q", "-b", "claude/work", wt)
check("worktree's own rulebook is current", verdicts(wt), {"CLAUDE.md": "MATCHES_MAIN"})
lines, loud = report(wt)
check("worktree alone: nothing loud", loud, False)
g(root, "reset", "-q", "--hard", pre)
write(os.path.join(root, "CLAUDE.md"), STALE)
check("worktree still sees its own as current", verdicts(wt), {"CLAUDE.md": "MATCHES_MAIN"})
lines, loud = report(wt)
blob = "\n".join(lines)
check("from the worktree: main checkout flagged", loud, True)
check("names the main checkout", "MAIN CHECKOUT" in blob, True)
check("names the verdict", "UNTRACKED_DRIFT" in blob, True)
check("quotes the fix command", "git show origin/main:CLAUDE.md" in blob, True)
check("shows what disagrees", "CI works. Read it." in blob, True)

# ---------------------------------------------------------------------------
# 3. The hook entry point and the settings.json matcher it must agree with.
print()
print("--- dispatch ---")


def hook(payload, cwd):
    p = subprocess.run([sys.executable, "-I", GUARD], input=json.dumps(payload),
                       capture_output=True, text=True, cwd=cwd)
    return p.returncode, p.stdout, p.stderr


rc, out, err = hook({"hook_event_name": "SessionStart", "source": "startup", "cwd": wt}, wt)
check("SessionStart exits 0 (it warns, never blocks)", rc, 0)
check("SessionStart writes the banner to stderr", "STALE RULEBOOK" in err, True)
ctx = json.loads(out)["hookSpecificOutput"]
check("warning reaches the chat's context", "STALE RULEBOOK" in ctx["additionalContext"], True)
check("declares the event it answers", ctx["hookEventName"], "SessionStart")

rc, out, err = hook({"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": wt}, wt)
check("another event is a no-op", (rc, out.strip(), err.strip()), (0, "", ""))
rc, out, err = hook({"cwd": wt}, wt)
check("payload with no event name is a no-op", (rc, out.strip(), err.strip()), (0, "", ""))

# A session in a clean tree whose main checkout is also clean must say nothing,
# or the banner becomes wallpaper.
root2, _ = base_repo("quiet")
wt2 = os.path.join(TMP, "wt2")
g(root2, "worktree", "add", "-q", "-b", "claude/quiet", wt2)
rc, out, err = hook({"hook_event_name": "SessionStart", "source": "startup", "cwd": wt2}, wt2)
check("clean tree + clean main: silent", (rc, out.strip(), err.strip()), (0, "", ""))

# --check is the by-hand command, and its exit code is the signal.
p = subprocess.run([sys.executable, "-I", GUARD, "--check"], capture_output=True,
                   text=True, cwd=wt)
check("--check exits 1 on drift", p.returncode, 1)
check("--check prints the finding", "STALE RULEBOOK" in p.stdout, True)
p = subprocess.run([sys.executable, "-I", GUARD, "--check"], capture_output=True,
                   text=True, cwd=wt2)
check("--check exits 0 when clean", p.returncode, 0)
check("--check says so when clean", "matches origin/main" in p.stdout, True)

# The matcher in .claude/settings.json and the gate in run() must agree.
settings = json.loads(io.open(os.path.join(HOOKS, os.pardir, "settings.json"),
                              encoding="utf-8").read())
entries = settings.get("hooks", {}).get("SessionStart", [])
check("settings.json registers a SessionStart hook", bool(entries), True)
check("it invokes this script",
      any("rulebook_guard.py" in h.get("command", "")
          for e in entries for h in e.get("hooks", [])), True)
check("no matcher, so every source reaches it (the gate accepts every source)",
      [e.get("matcher") for e in entries], [None])

shutil.rmtree(TMP, ignore_errors=True)
print()
print("FAILURES: %d of %d checks" % (len(fails), run_count[0]))
for f in fails:
    print("  - " + f)
sys.exit(1 if fails else 0)
