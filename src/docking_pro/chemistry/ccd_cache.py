"""PDB Chemical Component Dictionary (CCD) SMILES cache for native-ligand chemistry."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from docking_pro.logging_config import get_logger
from docking_pro.paths import get_project_root, rel_global

logger = get_logger(__name__)

_CCD_FETCH_TIMEOUT_S = 8
_CCD_MISSING_TTL_S = 24 * 3600
#: 08#10: a transient failure (5xx, proxy, DNS blackhole) must back off too,
#: but for far less time than a confirmed 404 — the residue may well resolve
#: once the network recovers.
_CCD_FETCH_FAILED_TTL_S = 15 * 60
_RCSB_CHEMCOMP = "https://data.rcsb.org/rest/v1/core/chemcomp/{resname}"


def _bundled_cache_dir() -> Path:
    """Package-local seed — survives customer ``./data`` bind-mounts over ``/app/data``."""
    return Path(__file__).resolve().parents[1] / "data" / "ccd_cache"


def ccd_cache_dirs() -> list[Path]:
    """Search package seed, repo ``data/ccd_cache``, then runtime cache."""
    dirs: list[Path] = [_bundled_cache_dir()]
    repo_data = Path(__file__).resolve().parents[3] / "data" / "ccd_cache"
    try:
        runtime = rel_global("data", "ccd_cache")
    except Exception:
        runtime = get_project_root() / "data" / "ccd_cache"
    for extra in (repo_data, runtime):
        resolved = extra.resolve()
        if all(resolved != existing.resolve() for existing in dirs):
            dirs.append(extra)
    return dirs


def _cache_filename(resname: str) -> str:
    token = str(resname or "").strip().upper()
    safe = "".join(ch for ch in token if ch.isalnum())
    return f"{safe}.smi"


def read_cached_ccd_smiles(resname: str) -> str | None:
    """Return a previously cached CCD SMILES for ``resname``, or None."""
    filename = _cache_filename(resname)
    if filename == ".smi":
        return None
    for directory in ccd_cache_dirs():
        path = directory / filename
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if not text:
            continue
        first = text.splitlines()[0].strip()
        if not first or first.startswith("#"):
            continue
        smiles = first.split()[0].strip()
        if smiles:
            return smiles
    return None


def write_cached_ccd_smiles(resname: str, smiles: str) -> Path | None:
    """Persist a CCD SMILES into the runtime cache directory."""
    filename = _cache_filename(resname)
    if filename == ".smi" or not smiles.strip():
        return None
    directory = rel_global("data", "ccd_cache")
    try:
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / filename
        path.write_text(smiles.strip() + "\n", encoding="utf-8")
        return path
    except OSError as exc:
        logger.debug("Could not write CCD cache for %s: %s", resname, exc)
        return None


def _smiles_from_rcsb_payload(payload: dict) -> str | None:
    descriptors = payload.get("rcsb_chem_comp_descriptor") or {}
    for key in ("smilesstereo", "smiles", "SmileStereo", "SMILES"):
        value = descriptors.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()

    rows = payload.get("pdbx_chem_comp_descriptor") or []
    if isinstance(rows, dict):
        rows = [rows]
    preferred_types = {"SMILES_CANONICAL", "SMILES"}
    fallback: str | None = None
    for row in rows:
        if not isinstance(row, dict):
            continue
        dtype = str(row.get("type") or row.get("Type") or "").upper()
        value = row.get("descriptor") or row.get("Descriptor")
        if not isinstance(value, str) or not value.strip():
            continue
        if dtype in preferred_types:
            if "CANONICAL" in dtype or "STEREO" in dtype:
                return value.strip()
            fallback = fallback or value.strip()
    return fallback


def _status_filename(resname: str) -> str:
    token = str(resname or "").strip().upper()
    safe = "".join(ch for ch in token if ch.isalnum())
    return f"{safe}.json"


def _runtime_cache_dir() -> Path:
    try:
        directory = rel_global("data", "ccd_cache")
    except Exception:
        directory = get_project_root() / "data" / "ccd_cache"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def read_cached_ccd_status(resname: str) -> dict | None:
    filename = _status_filename(resname)
    if filename == ".json":
        return None
    for directory in ccd_cache_dirs():
        path = directory / filename
        if not path.is_file():
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(payload, dict):
            return payload
    return None


def write_cached_ccd_status(resname: str, status: str, *, smiles: str | None = None) -> Path | None:
    filename = _status_filename(resname)
    if filename == ".json":
        return None
    directory = _runtime_cache_dir()
    payload = {
        "smiles": smiles,
        "status": status,
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        path = directory / filename
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path
    except OSError as exc:
        logger.debug("Could not write CCD status for %s: %s", resname, exc)
        return None


def _negative_cache_ttl_s(status_token: str) -> float | None:
    """Seconds a cached non-resolution stays authoritative, or None to ignore it.

    08#10: only ``"missing"`` used to be honoured. ``fetch_failed`` was written
    on every transient error and then never read, so an unresolvable residue
    re-hit the network on every single lookup — up to the 8 s fetch timeout per
    residue name, repeated for every pose and every validation pass.
    """
    if status_token == "missing":
        return float(_CCD_MISSING_TTL_S)
    if status_token == "fetch_failed":
        return float(_CCD_FETCH_FAILED_TTL_S)
    return None


def _missing_cache_is_fresh(status: dict) -> bool:
    ttl = _negative_cache_ttl_s(str(status.get("status") or ""))
    if ttl is None:
        return False
    raw = status.get("checked_at")
    if not raw:
        return False
    try:
        checked = datetime.fromisoformat(str(raw))
        if checked.tzinfo is None:
            checked = checked.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - checked).total_seconds()
    except ValueError:
        return False
    return age < ttl


def fetch_ccd_smiles(resname: str, *, timeout: float = _CCD_FETCH_TIMEOUT_S) -> str | None:
    """Fetch CCD SMILES from RCSB; never raises. Offline callers get None."""
    token = str(resname or "").strip().upper()
    if not token:
        return None
    url = _RCSB_CHEMCOMP.format(resname=token)
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
        payload = json.loads(raw)
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            write_cached_ccd_status(token, "missing")
        else:
            write_cached_ccd_status(token, "fetch_failed")
        logger.debug("CCD fetch HTTP %s for %s", exc.code, token)
        return None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError, ValueError) as exc:
        write_cached_ccd_status(token, "fetch_failed")
        logger.debug("CCD fetch failed for %s: %s", token, exc)
        return None
    if not isinstance(payload, dict):
        write_cached_ccd_status(token, "fetch_failed")
        return None
    smiles = _smiles_from_rcsb_payload(payload)
    if smiles:
        write_cached_ccd_smiles(token, smiles)
        write_cached_ccd_status(token, "ok", smiles=smiles)
    return smiles


def ccd_smiles_for_resname(resname: str, *, allow_network: bool = True) -> str | None:
    """Resolve CCD SMILES from disk cache, then optional RCSB fetch."""
    cached = read_cached_ccd_smiles(resname)
    if cached:
        return cached
    status = read_cached_ccd_status(resname)
    if status and _missing_cache_is_fresh(status):
        return None
    if not allow_network:
        return None
    return fetch_ccd_smiles(resname)
