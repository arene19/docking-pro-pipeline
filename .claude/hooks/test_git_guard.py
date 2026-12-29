import json, os, subprocess, sys
# Resolve beside THIS file. The hardcoded main-checkout path this replaced meant
# every worktree run imported the main checkout's hook, not the edited one.
HOOKS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HOOKS)
from git_guard import violations

MAIN = r"C:\Users\Admin\AppData\Local\DockingProBuild\repo"
WT = MAIN + r"\.claude\worktrees\pose-validity-79a34b"
S = "git " + "stash"
HD = "cat > f <<'EOF'\n" + S + "\nEOF\necho done"

CASES = [
    (S, MAIN, True, "bare stash"),
    (S + " list", MAIN, False, "stash list is read-only"),
    ("git push --force origin main", MAIN, True, "force push"),
    ("git push -f", MAIN, True, "short force"),
    ("git push --force-with-lease", MAIN, True, "lease force"),
    ("git push origin --delete claude/x", MAIN, True, "remote delete"),
    ("git branch -D claude/x", MAIN, True, "branch delete"),
    ("gh pr merge 103 --squash", MAIN, True, "squash"),
    ("gh pr merge 103 --merge --delete-branch", MAIN, True, "delete-branch"),
    ("gh pr merge 103 --merge", MAIN, False, "allowed merge"),
    ("git commit -m x", MAIN, True, "commit in main checkout"),
    ("git commit -m x", WT, False, "commit in worktree"),
    ("git add docs/UPGRADE_IMAGE_PIN_PROMPT.md", MAIN, True, "forbidden path"),
    ("git log --oneline -5", MAIN, False, "log"),
    ("git status", MAIN, False, "status"),
    ("git push origin HEAD", WT, False, "normal push"),
    ("grep -rn '" + S + "' docs/", MAIN, False, "quoted mention"),
    ('echo "' + S + '"', MAIN, False, "double-quoted mention"),
    (HD, MAIN, False, "heredoc body"),
    ("cd /tmp && " + S, MAIN, True, "after &&"),
    ("false || " + S, MAIN, True, "after ||"),
    ("(cd /tmp; " + S + ")", MAIN, True, "in subshell"),
    ("GIT_DIR=x " + S, MAIN, True, "after env assignment"),
]

fails = 0
for cmd, cwd, want, label in CASES:
    got = bool(violations(cmd, cwd))
    ok = got == want
    fails += not ok
    print(("PASS " if ok else "FAIL ") + label.ljust(26)
          + "blocked=" + str(got) + " want=" + str(want))
print()
print("FAILURES:", fails, "of", len(CASES))
# ---------------------------------------------------------------------------
# Dispatch tests. Everything above imports violations() directly and so cannot
# see the tool_name gate in run() -- which is exactly how the PowerShell tool
# went unguarded: the parser was right and nothing tested what invoked it.
# These feed real hook JSON to the real entry point and read its exit code.
GUARD = os.path.join(HOOKS, "git_guard.py")

def exit_code(tool, command):
    payload = json.dumps({"tool_name": tool, "tool_input": {"command": command},
                          "cwd": MAIN})
    r = subprocess.run([sys.executable, "-I", GUARD], input=payload,
                       capture_output=True, text=True)
    return r.returncode

DISPATCH = [
    ("Bash",       S,          2, "Bash stash still blocked"),
    ("PowerShell", S,          2, "PowerShell stash blocked"),
    ("PowerShell", S + " list", 0, "PowerShell stash list allowed"),
    ("PowerShell", "git status", 0, "PowerShell benign git allowed"),
    ("Read",       S,          0, "non-shell tool untouched"),
]

dfails = 0
print()
for tool, cmd, want, label in DISPATCH:
    got = exit_code(tool, cmd)
    ok = got == want
    dfails += not ok
    print(("PASS " if ok else "FAIL ") + label.ljust(30)
          + "exit=" + str(got) + " want=" + str(want))
print()
print("DISPATCH FAILURES:", dfails, "of", len(DISPATCH))
sys.exit(1 if (fails or dfails) else 0)
