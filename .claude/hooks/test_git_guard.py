import sys
sys.path.insert(0, r"C:\Users\Admin\AppData\Local\DockingProBuild\repo\.claude\hooks")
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
sys.exit(1 if fails else 0)
