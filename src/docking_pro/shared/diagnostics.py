"""Shared diagnostics redaction helpers (React API + Streamlit sidebar)."""

from __future__ import annotations

import os
import platform
import re
import sys
from pathlib import Path
from typing import Any

_SENSITIVE_LINE_RE = re.compile(r"API_KEY|SECRET|TOKEN|PRIVATE_KEY|PASSWORD", re.IGNORECASE)
_ABSOLUTE_PATH_RE = re.compile(
    r"(?:/[A-Za-z0-9_./\-]+)|(?:[A-Za-z]:\\(?:[^\\\s]+\\)*[^\\\s]*)"
)
_SMILES_KEY_RE = re.compile(
    r'(?i)("smiles"\s*:\s*")([^"]+)(")'
)
_SMILES_LABEL_RE = re.compile(r"(?i)(SMILES\s*[=:]\s*)(\S+)")


# Written by the desktop app on the Docker-free Windows install, in the data
# folder it shares with this API (desktop/src-tauri/src/wsl_runtime.rs). The
# path exists on no other install. Order is reading order for support.
WSL_LOG_DIR = Path("/var/lib/arene/logs")
# The general path rule stops at a space, and Windows user names have them.
_WINDOWS_USER_RE = re.compile(r"(?i)(?:[a-z]:|/mnt/[a-z])[\\/]+Users[\\/]+[^\\/:*?\"<>|\r\n]+")
_WSL_LOGS = ("wsl-status.txt", "launch.log", "serve.log")


def redact_diagnostics_text(text: str) -> str:
    """Redact absolute filesystem paths and SMILES from diagnostics output."""
    redacted = _ABSOLUTE_PATH_RE.sub("[REDACTED]", text)
    redacted = _SMILES_KEY_RE.sub(r"\1[redacted]\3", redacted)
    redacted = _SMILES_LABEL_RE.sub(r"\1[redacted]", redacted)
    return redacted


def sanitize_diagnostics_log_lines(lines: list[str]) -> list[str]:
    """Drop log lines that may contain credentials or secrets."""
    return [line for line in lines if not _SENSITIVE_LINE_RE.search(line)]


def redact_log_text(text: str) -> str:
    """Redact a live-log blob: drop sensitive lines, then path/SMILES redact."""
    if not text:
        return ""
    kept = sanitize_diagnostics_log_lines(text.splitlines())
    return "\n".join(redact_diagnostics_text(line) for line in kept)


def build_diagnostics_bundle(
    *,
    tier_display: str,
    user_label: str,
    version: str,
    ui_mode: str | None = None,
    include_aws: bool = False,
    aws_lines: list[str] | None = None,
    last_run: dict[str, Any] | None = None,
    log_path: Path | None = None,
    minimal: bool = False,
    wsl_log_dir: Path = WSL_LOG_DIR,
) -> str:
    """Assemble the support diagnostics text used by React and Streamlit."""
    lines = [
        f"Tier: {tier_display}",
        f"User: {user_label}",
        f"Version: {version}",
        f"Image: {os.environ.get('DOCKING_PRO_IMAGE', 'not set')}",
        f"Python: {sys.version.split()[0]}",
        f"Platform: {platform.system() or sys.platform}",
    ]
    if ui_mode:
        lines.append(f"UI: {ui_mode}")
    if minimal:
        return "\n".join(lines) + "\n"
    if include_aws and aws_lines:
        lines.extend(aws_lines)
    if last_run:
        lines.append(
            f"Last run: {last_run.get('run_id')} status={last_run.get('status')}"
        )
        manifest_path = last_run.get("manifest_path")
        if manifest_path:
            path = Path(str(manifest_path))
            if path.is_file():
                try:
                    snippet = redact_diagnostics_text(path.read_text(encoding="utf-8")[:2000])
                    lines.append(snippet)
                except OSError:
                    pass
    if log_path is not None and log_path.is_file():
        try:
            tail = sanitize_diagnostics_log_lines(
                log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-50:]
            )
            lines.append("--- log tail ---")
            lines.extend(redact_diagnostics_text(line) for line in tail)
        except OSError:
            pass
    for name in _WSL_LOGS:
        try:
            text = (wsl_log_dir / name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lines.append(f"--- {name} ---")
        recent = _WINDOWS_USER_RE.sub("[REDACTED]", "\n".join(text.splitlines()[-50:]))
        lines.extend(redact_log_text(recent).splitlines())
    return "\n".join(lines) + "\n"
