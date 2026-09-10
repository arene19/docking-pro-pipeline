"""Stable, searchable export filenames + station workspace copies."""

from __future__ import annotations

import re
from pathlib import Path

from docking_pro.export.timezone_utils import export_now
from docking_pro.paths import rel


def _safe_token(value: str | None, *, fallback: str = "na") -> str:
    text = re.sub(r"[^A-Za-z0-9._-]+", "_", (value or "").strip())
    text = text.strip("._-")
    return text[:80] or fallback


def build_export_basename(
    station_id: str,
    kind: str,
    *,
    view_scope: str = "all",
    run_id: str | None = None,
    timezone_name: str | None = None,
) -> str:
    """Return ``{station}__{kind}__{scopeOrRun}__{stamp}`` without extension."""
    stamp = export_now(timezone_name).strftime("%Y%m%d-%H%M%S")
    scope = (view_scope or "all").strip().lower()
    if run_id:
        scope_token = _safe_token(run_id, fallback="run")
    else:
        scope_token = _safe_token(scope, fallback="all")
    return "__".join(
        [
            _safe_token(station_id, fallback="station"),
            _safe_token(kind, fallback="export"),
            scope_token,
            stamp,
        ]
    )


def save_export_copy(payload: bytes, filename: str) -> Path:
    """Write ``payload`` under ``workspaces/<station>/results/exports/``."""
    out_dir = rel("results", "exports")
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / Path(filename).name
    path.write_bytes(payload)
    return path
