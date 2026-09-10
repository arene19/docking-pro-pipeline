#!/usr/bin/env python3
"""Run fast syntax checks after Cursor edits a supported source file."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys


def fail(message: str) -> None:
    print(f"[cursor-check] {message}", file=sys.stderr)
    raise SystemExit(1)


try:
    edited = Path(str(json.load(sys.stdin).get("file_path", ""))).resolve()
except (AttributeError, json.JSONDecodeError, OSError) as exc:
    fail(f"could not parse edited file: {exc}")

root = Path(__file__).resolve().parents[2]
try:
    edited.relative_to(root)
except ValueError:
    raise SystemExit(0)

if not edited.is_file():
    raise SystemExit(0)

try:
    if edited.suffix == ".py":
        compile(edited.read_bytes(), str(edited), "exec")
    elif edited.suffix == ".sh":
        result = subprocess.run(["bash", "-n", str(edited)], capture_output=True, text=True, timeout=8)
        if result.returncode:
            fail(result.stderr.strip() or f"bash syntax check failed: {edited}")
    elif edited.suffix == ".json":
        with edited.open(encoding="utf-8") as handle:
            json.load(handle)
except (OSError, SyntaxError, UnicodeError, json.JSONDecodeError, subprocess.TimeoutExpired) as exc:
    fail(f"{edited.relative_to(root)}: {exc}")

raise SystemExit(0)
