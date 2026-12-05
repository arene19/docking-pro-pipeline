"""Helpers for stable cache keys and parameter fingerprints."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


def file_content_fingerprint(path: str | Path) -> str:
    """Return a stable fingerprint for a file's content + high-resolution metadata."""
    file_path = Path(path)
    if not file_path.is_file():
        return "missing"
    digest = hashlib.sha256()
    digest.update(file_path.read_bytes())
    stat = file_path.stat()
    digest.update(f"|size={stat.st_size}|mtime_ns={stat.st_mtime_ns}".encode("utf-8"))
    return digest.hexdigest()


def docking_param_fingerprint(
    *,
    num_conformers: int,
    seed: int,
    box_params: dict[str, Any] | None,
    exhaustiveness: int,
    engine: str,
    tier: str,
    extra: dict[str, Any] | None = None,
) -> str:
    """Build a deterministic fingerprint for cache and additive result identity."""
    payload: dict[str, Any] = {
        "num_conformers": int(num_conformers),
        "seed": int(seed),
        "box": box_params or {},
        "exhaustiveness": int(exhaustiveness),
        "engine": str(engine or "vina").strip().lower(),
        "tier": str(tier or "academic").strip().lower(),
    }
    if extra:
        payload.update(extra)
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:16]
