"""Structural quality metadata (resolution / R-free / experimental method) parsed
from legacy-format RCSB PDB headers.

``download_pdb()`` in :mod:`docking_pro.pipeline.protein_prep` already fetches the
full legacy ``.pdb`` text, which carries this information in ``REMARK 2``,
``REMARK 3``, and ``EXPDTA`` header lines — no extra RCSB API call is needed. This
module is purely informational: low resolution or a missing R-free value is a
well-known source of unreliable docking geometry, but it never blocks a run (see
``docs/SCIENTIFIC_LIMITATIONS.md``).
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from docking_pro.logging_config import get_logger
from docking_pro.paths import rel

logger = get_logger(__name__)

# Coarser than this is flagged as a UI warning. 2.5 Å is a commonly cited
# rule-of-thumb cutoff in structure-based drug design below which side-chain
# and water placement in a crystal structure becomes noticeably less reliable
# (loop/side-chain density starts to blur past ~2.5-3.0 Å); it is informational
# only, not a hard gate — see docs/SCIENTIFIC_LIMITATIONS.md.
RESOLUTION_WARNING_THRESHOLD_ANGSTROM = 2.5

_RESOLUTION_RE = re.compile(
    r"^REMARK\s+2\s+RESOLUTION\.\s+([0-9]+\.?[0-9]*)\s+ANGSTROMS\.", re.MULTILINE
)
# Matches only the standalone "FREE R VALUE" summary line (fixed-width, padded
# with spaces up to the colon) — deliberately does NOT match sibling lines like
# "FREE R VALUE TEST SET SIZE" or "FREE R VALUE TEST SET COUNT", which share the
# same prefix but have additional words before the colon.
_R_FREE_RE = re.compile(r"^REMARK\s+3\s+FREE R VALUE\s+:\s*(\S+)", re.MULTILINE)
_EXPDTA_RE = re.compile(r"^EXPDTA\s+(.+)$", re.MULTILINE)

# Experimental methods whose structures are conformational ensembles rather
# than a single static structure (NMR models, multi-state deposits) — the UI
# uses this to show a neutral note instead of a resolution-based warning.
ENSEMBLE_METHODS = {"SOLUTION NMR", "SOLID-STATE NMR"}


@dataclass
class PdbQualityMetadata:
    """Structural quality signal for one PDB entry.

    ``resolution_angstrom`` and ``r_free`` are ``None`` when absent from the
    header (NMR structures have no resolution; many legacy/obsolete entries
    lack R-free) — callers must handle ``None`` gracefully rather than assume
    an X-ray structure.
    """

    resolution_angstrom: float | None = None
    r_free: float | None = None
    experimental_method: str | None = None

    @property
    def is_ensemble_method(self) -> bool:
        return (self.experimental_method or "").strip().upper() in ENSEMBLE_METHODS

    @property
    def resolution_is_coarse(self) -> bool:
        return (
            self.resolution_angstrom is not None
            and self.resolution_angstrom > RESOLUTION_WARNING_THRESHOLD_ANGSTROM
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _source_mtime(pdb_path: str | Path) -> float | None:
    try:
        return Path(pdb_path).stat().st_mtime
    except OSError:
        return None


def parse_pdb_quality_metadata(pdb_text: str) -> dict[str, Any]:
    """Extract resolution / R-free / experimental method from legacy PDB header text.

    Returns a plain dict (not the dataclass) so it round-trips cleanly through
    JSON sidecar storage. Never raises — malformed or missing header lines
    simply leave the corresponding field as ``None``.
    """
    resolution: float | None = None
    match = _RESOLUTION_RE.search(pdb_text)
    if match:
        try:
            resolution = float(match.group(1))
        except ValueError:
            resolution = None

    r_free: float | None = None
    match = _R_FREE_RE.search(pdb_text)
    if match and match.group(1).upper() not in {"NULL", "NONE", "N/A"}:
        try:
            r_free = float(match.group(1))
        except ValueError:
            r_free = None

    method: str | None = None
    match = _EXPDTA_RE.search(pdb_text)
    if match:
        cleaned = re.sub(r"\s{2,}", " ", match.group(1).rstrip()).strip()
        method = cleaned or None

    return {
        "resolution_angstrom": resolution,
        "r_free": r_free,
        "experimental_method": method,
    }


def _sidecar_path() -> Path:
    return rel("results", "pdb_quality.json")


def load_pdb_quality_sidecar() -> dict[str, Any]:
    """Return the cumulative ``results/pdb_quality.json`` sidecar, or ``{}``."""
    path = _sidecar_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_pdb_quality(pdb_id: str, metadata: PdbQualityMetadata, *, source_mtime: float | None) -> None:
    path = _sidecar_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = load_pdb_quality_sidecar()
    entry = metadata.to_dict()
    entry["_source_mtime"] = source_mtime
    existing[pdb_id.upper()] = entry
    tmp_path = path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(existing, indent=2), encoding="utf-8")
    tmp_path.replace(path)


def get_cached_pdb_quality(pdb_id: str) -> PdbQualityMetadata | None:
    """Return previously-parsed quality metadata for ``pdb_id``, if cached."""
    entry = load_pdb_quality_sidecar().get(pdb_id.upper())
    if not isinstance(entry, dict):
        return None
    return PdbQualityMetadata(
        resolution_angstrom=entry.get("resolution_angstrom"),
        r_free=entry.get("r_free"),
        experimental_method=entry.get("experimental_method"),
    )


def _cached_source_mtime(pdb_id: str) -> float | None:
    entry = load_pdb_quality_sidecar().get(pdb_id.upper())
    if not isinstance(entry, dict):
        return None
    value = entry.get("_source_mtime")
    return float(value) if isinstance(value, (int, float)) else None


def ensure_pdb_quality_cached(pdb_id: str, pdb_path: str | Path) -> PdbQualityMetadata:
    """Parse and persist quality metadata for ``pdb_id`` unless already cached.

    Called from :func:`docking_pro.pipeline.protein_prep.download_pdb` on both
    the fresh-download and already-on-disk paths, so the sidecar is normally
    populated once per PDB id regardless of how many targets/runs reference
    it. Re-parses if the on-disk file's mtime is newer than the mtime recorded
    at cache time (e.g. a custom re-upload replacing the same PDB id), so a
    stale structure never keeps stale quality metadata indefinitely.
    """
    current_mtime = _source_mtime(pdb_path)
    cached = get_cached_pdb_quality(pdb_id)
    if cached is not None:
        cached_mtime = _cached_source_mtime(pdb_id)
        stale = (
            current_mtime is not None
            and cached_mtime is not None
            and current_mtime > cached_mtime
        )
        if not stale:
            return cached

    path = Path(pdb_path)
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        logger.warning("Could not read %s to parse structural quality metadata", path)
        return PdbQualityMetadata()

    metadata = PdbQualityMetadata(**parse_pdb_quality_metadata(text))
    try:
        _save_pdb_quality(pdb_id, metadata, source_mtime=current_mtime)
    except OSError:
        logger.warning("Could not persist structural quality metadata for %s", pdb_id)
    return metadata
