"""PreToolUse guard for docking-pro-pipeline. Blocks the git operations CLAUDE.md
forbids. Exit 2 = block and show stderr to Claude. Any other outcome = allow.

Only text that is actually in command position counts: separators inside quotes
are ignored, and heredoc bodies are skipped, so quoting or documenting a
forbidden command does not trip the guard.
"""
import json
import os
import re
import sys

SEPS = (";", "\n", "|", "&")


def main_checkout(cwd):
    """True when cwd sits in the primary checkout (its .git is a directory)."""
    d = os.path.abspath(cwd) if cwd else ""
    while d and os.path.isdir(d):
        g = os.path.join(d, ".git")
        if os.path.exists(g):
            return os.path.isdir(g)
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    return False


def strip_heredocs(cmd):
    """Drop heredoc bodies, which are data rather than commands."""
    out = []
    lines = cmd.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        for m in re.finditer(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1", line):
            term = m.group(2)
            i += 1
            while i < len(lines) and lines[i].strip() != term:
                i += 1
            break
        i += 1
    return "\n".join(out)


def segments(cmd):
    """Split into pieces that each begin a command, respecting quotes."""
    parts, buf = [], []
    quote = None
    for ch in cmd:
        if quote:
            if ch == quote:
                quote = None
            buf.append(ch)
        elif ch in ("'", '"'):
            quote = ch
            buf.append(ch)
        elif ch in SEPS:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))
    for raw in parts:
        s = raw.strip()
        # drop leading env assignments and a leading subshell/brace paren
        s = re.sub(r"^[({]\s*", "", s)
        s = re.sub(r"^(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)+", "", s)
        yield s


def violations(cmd, cwd):
    out = []
    for s in segments(strip_heredocs(cmd)):
        if not re.match(r"^(?:git|gh)\b", s):
            continue
        # Global options between `git` and the subcommand (`git -C x stash`,
        # `git -c k=v push`) must not hide it from the patterns below.
        s = re.sub(
            r"^git(?:\s+(?:-C\s+\S+|-c\s+\S+|--git-dir(?:=|\s+)\S+|--work-tree(?:=|\s+)\S+"
            r"|--no-pager|--no-optional-locks|-P))+\s+",
            "git ",
            s,
        )
        if re.match(r"^git\s+stash\b", s) and not re.match(r"^git\s+stash\s+list\b", s):
            out.append("`git stash` - the stash stack is shared across every worktree.")
        if re.match(r"^git\s+push\b", s):
            if re.search(r"(?:^|\s)(?:--force|--force-with-lease|-f)(?:=\S*)?(?:\s|$)", s):
                out.append("force-push.")
            elif re.search(r"(?:^|\s|:)\+\S", s):
                out.append("force-push (a +refspec).")
            if re.search(r"(?:^|\s)--delete(?:\s|$)", s):
                out.append("remote branch deletion.")
        if re.match(r"^git\s+branch\b", s) and re.search(r"(?:^|\s)-[Dd](?:\s|$)", s):
            out.append("branch deletion.")
        if re.match(r"^gh\s+pr\s+merge\b", s):
            if "--delete-branch" in s or re.search(r"(?:^|\s)-[A-Za-z]*d[A-Za-z]*(?:\s|$)", s):
                out.append("`--delete-branch` on `gh pr merge`.")
            if "--squash" in s or "--rebase" in s or re.search(r"(?:^|\s)-[A-Za-z]*[sr][A-Za-z]*(?:\s|$)", s):
                out.append("squash/rebase merge - this repo is merge commits only (`--merge`).")
        if re.match(r"^git\s+(?:commit|add)\b", s) and "UPGRADE_IMAGE_PIN_PROMPT" in s:
            out.append("staging docs/UPGRADE_IMAGE_PIN_PROMPT.md, which must stay untracked.")
        if re.match(r"^git\s+commit\b", s) and main_checkout(cwd):
            out.append("committing from the MAIN CHECKOUT - use a worktree under .claude/worktrees/.")
    return list(dict.fromkeys(out))


def run():
    try:
        data = json.load(sys.stdin)
    except Exception:
        return 0
    # Both shells reach git. The matcher in .claude/settings.json must list
    # every tool named here, or the hook is never invoked for it at all.
    if data.get("tool_name") not in ("Bash", "PowerShell"):
        return 0
    cmd = (data.get("tool_input") or {}).get("command") or ""
    bad = violations(cmd, data.get("cwd") or os.getcwd())
    if not bad:
        return 0
    sys.stderr.write("Blocked by the project git guard (.claude/hooks/git_guard.py):\n")
    for v in bad:
        sys.stderr.write("  - " + v + "\n")
    sys.stderr.write("See CLAUDE.md > Git. These are the owner's standing rules.\n")
    return 2


if __name__ == "__main__":
    sys.exit(run())
