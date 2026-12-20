"""Stable, searchable export filenames + station workspace copies."""

from __future__ import annotations

import os
import re
import uuid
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


# 0 (the default) keeps every saved copy. Pruning is opt-in for the same reason
# as backup retention: these copies are the audit record of what was
# downloaded, and PR #7's retention model (time-based, legal holds, compliance
# gate) decides their lifetime — not this resource-limits change.
_DEFAULT_EXPORT_COPIES_KEPT = 0
_COPIES_ENV = "DOCKING_PRO_EXPORT_COPIES_KEPT"


def _copies_kept() -> int:
    """How many saved copies to keep per export kind. 0 keeps every copy."""
    raw = os.environ.get(_COPIES_ENV, str(_DEFAULT_EXPORT_COPIES_KEPT)).strip()
    try:
        value = int(raw)
    except ValueError:
        return _DEFAULT_EXPORT_COPIES_KEPT
    return max(0, value)


def _kind_token(filename: str) -> str:
    """The ``kind`` field of ``{station}__{kind}__{scope}__{stamp}.ext``."""
    parts = Path(filename).stem.split("__")
    return parts[1] if len(parts) > 2 else ""


def _unique_path(out_dir: Path, filename: str) -> Path:
    """A path that does not exist yet.

    03#10: two identical exports in the same second produced the same name and
    the second overwrote the first, so the first download's copy was gone.

    Not an audit record, despite what an earlier version of this comment said:
    nothing in the tree reads this directory back, no audit event is recorded
    for it, and it is in neither the station zip nor the install backup. It is a
    convenience copy of what the user downloaded.

    ``X-Arene-Export-Path`` does have a consumer, which an earlier version of
    this comment denied: ``web/src/api.ts`` reads it and ``web/src/download.ts``
    puts it in the post-export sentence ("Project copy: <path>"). It carries a
    path for display, not a reader of the folder — so if this copy ever stops
    being written, that clause disappears and ``triggerDownload`` falls back to
    its Downloads-folder sentence, which it already has for a server that sends
    no header.
    """
    candidate = out_dir / Path(filename).name
    if not candidate.exists():
        return candidate
    stem = candidate.stem
    suffix = candidate.suffix
    for index in range(2, 1000):
        attempt = out_dir / f"{stem}-{index}{suffix}"
        if not attempt.exists():
            return attempt
    return out_dir / f"{stem}-{uuid.uuid4().hex[:8]}{suffix}"


def _prune_export_copies(out_dir: Path, kind: str, keep: Path) -> None:
    """Keep the newest ``_copies_kept()`` copies of this export kind.

    03#10: every download wrote a permanent copy here and nothing ever deleted
    one, so repeated exports of a large table filled the station's disk — which
    then breaks runs and job-store writes.
    """
    kept = _copies_kept()
    if kept < 1 or not kind:
        return
    # One unreadable entry must not abort the sweep: on Windows a file can be
    # briefly locked (an indexer, a virus scanner, the user's own open copy),
    # and letting a single stat error cancel the whole prune made this silently
    # do nothing. Entries that cannot be stat'ed are skipped instead.
    dated: list[tuple[float, Path]] = []
    try:
        entries = list(out_dir.iterdir())
    except OSError:
        return
    for path in entries:
        if _kind_token(path.name) != kind:
            continue
        try:
            if not path.is_file():
                continue
            dated.append((path.stat().st_mtime, path))
        except OSError:
            continue
    # ``keep`` is excluded before the slice rather than skipped inside it.
    # Windows timestamps are coarse enough that copies written in the same
    # instant tie, and when the just-written file sorted into the delete slice
    # the skip meant nothing was pruned at all — the sweep did nothing roughly
    # one run in four. Holding its slot back makes the result independent of
    # how ties happen to sort.
    same_kind = [
        path
        for _, path in sorted(dated, key=lambda item: item[0], reverse=True)
        if path != keep
    ]
    for path in same_kind[max(kept - 1, 0):]:
        try:
            path.unlink()
        except OSError:
            pass


def save_export_copy(payload: bytes, filename: str) -> Path:
    """Write ``payload`` under ``workspaces/<station>/results/exports/``.

    The copy never overwrites an earlier one, and old copies of the same export
    kind are pruned to ``DOCKING_PRO_EXPORT_COPIES_KEPT`` when it is set; the
    default of 0 keeps every copy (03#10).
    """
    out_dir = rel("results", "exports")
    out_dir.mkdir(parents=True, exist_ok=True)
    path = _unique_path(out_dir, filename)
    path.write_bytes(payload)
    _prune_export_copies(out_dir, _kind_token(path.name), keep=path)
    return path
