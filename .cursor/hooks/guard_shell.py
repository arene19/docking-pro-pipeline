#!/usr/bin/env python3
"""Block destructive shell commands before Cursor executes them."""

from __future__ import annotations

import json
import re
import sys


def decision(permission: str, message: str = "") -> None:
    payload = {"permission": permission}
    if message:
        payload["user_message"] = message
        payload["agent_message"] = message
    print(json.dumps(payload))


try:
    command = str(json.load(sys.stdin).get("command", ""))
except (AttributeError, json.JSONDecodeError) as exc:
    print(json.dumps({"permission": "deny", "user_message": f"Safety hook could not parse command: {exc}"}))
    raise SystemExit(0)

blocked = (
    (r"\bgit\s+reset\s+--hard\b", "git reset --hard can discard uncommitted work"),
    (r"\bgit\s+clean\s+(?:-[a-zA-Z]*f|--force)\b", "git clean can permanently delete untracked files"),
    (r"\bgit\s+push\b[^\n]*(?:--force(?:-with-lease)?\b|\s-f(?:\s|$))", "force-pushing can overwrite shared history"),
    (r"\bgit\s+(?:checkout|restore)\s+(?:--\s+)?(?:\.|/|:\s*/)", "bulk restore can discard uncommitted work"),
    (
        r"\brm\s+(?:-[a-zA-Z]*r[a-zA-Z]*f|-+[a-zA-Z]*f[a-zA-Z]*r|--recursive\s+--force)"
        r"[^\n]*(?:\s/|\s~(?:/|\s|$)|\s\.git(?:/|\s|$)|\s(?:release|runs|results|workspaces)(?:/|\s|$))",
        "recursive deletion targets a protected project or data path",
    ),
)

for pattern, reason in blocked:
    if re.search(pattern, command):
        decision("deny", f"Blocked by Arene Docking safety hook: {reason}. Use a narrower, reversible command.")
        raise SystemExit(0)

decision("allow")
