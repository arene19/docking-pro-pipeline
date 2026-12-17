"""Resolve custom receptor PDB paths for a target."""

from __future__ import annotations

import glob
import logging
from pathlib import Path

from docking_pro.paths import get_active_station, get_workspace_root, is_within, rel

logger = logging.getLogger(__name__)


def _custom_path_allowed(path: Path) -> Path | None:
    """Return ``path`` if a run in the active station may read it, else ``None``.

    With a station active (the API server, station-scoped jobs), the receptor
    must lie inside that station's workspace. ``custom_pdb_path`` comes from
    client-written config (``PUT /stations/{id}/config``, a job's ``receptors``
    map), so an absolute path could otherwise dock against, and expose, another
    station's structure or any file the server can read. Uploads are always
    saved under ``proteins/custom`` of the station, so real entries pass. A
    relative path is taken from the station root.

    Without an active station (CLI, single-user desktop, the IQ/OQ dry run with
    its temp-dir fixture), the path is used as given, as before.
    """
    if not get_active_station():
        return path
    workspace = get_workspace_root()
    if workspace is None:
        return path
    candidate = path if path.is_absolute() or path.anchor else workspace / path
    try:
        resolved = candidate.resolve()
        workspace_resolved = workspace.resolve()
    except OSError:
        return None
    if is_within(candidate, workspace) and is_within(resolved, workspace_resolved):
        return candidate
    return None


def resolve_custom_receptor_pdb(target_name: str, target_info: dict) -> Path | None:
    """Return the uploaded receptor PDB when this target is a custom structure.

    An RCSB fetch (``source: rcsb``) names ``proteins/raw/{pdb_id}.pdb``. A leftover
    file at ``proteins/custom/{target}.pdb`` must not replace that structure, or
    pocket detection would use a different file than the fetch line just named.
    """
    info = target_info or {}
    source = str(info.get("source") or "").strip().lower()
    if source == "rcsb":
        return None

    custom_path = info.get("custom_pdb_path")
    if custom_path:
        path = _custom_path_allowed(Path(str(custom_path)))
        if path is None:
            logger.warning(
                "Receptor '%s': custom_pdb_path is outside the active station; ignored.",
                target_name,
            )
        elif path.is_file():
            return path

    canonical = rel("proteins", "custom", f"{target_name}.pdb")
    if canonical.is_file():
        return canonical

    return None


def resolve_protonated_receptor(
    target_name: str,
    target_info: dict | None = None,
) -> Path | None:
    """Return the single protonated receptor PDB to use for docking, PLIP, and viz.

    This is the one and only receptor-resolution helper for "which protonated
    structure represents this target" — docking (via ``orchestrator._prepare_receptor_conformer``,
    which writes to the same deterministic path this function computes), PLIP
    retry, and the 3D structure viewer must all resolve to the same file for a
    given target/config, or interaction analysis and visualization can silently
    disagree with what was actually docked.

    Documented tie-break order (first match wins):

    1. **Deterministic config path.** If ``target_info`` is supplied (or can be
       loaded from the station's master config), compute the exact filename
       receptor prep writes (:func:`docking_pro.pipeline.protein_prep.receptor_basename`
       from the configured ``chain_mode``/``chains``) and use it if present. This
       is authoritative because it is the same path the docking run itself
       prepares and consumes.
    2. **Custom uploaded receptor.** If no protonated file exists yet but a
       custom PDB was uploaded/configured for this target, use that (mirrors
       what a dry-run/first docking pass would fall back to).
    3. **Most recently modified glob match.** Config-less fallback (e.g. a UI
       component that only has a target name) — glob
       ``proteins/protonated/{target_name}_*_protonated.pdb`` and pick the most
       recently modified file. Recency (not lexicographic order) is used so a
       freshly re-prepared receptor (e.g. after a chain-selection change) is
       preferred over a stale variant left over from an older run/config.
    4. **Legacy filename.** ``{target_name}_chainA_protonated.pdb`` from the
       pre-multi-chain naming scheme.
    """
    from docking_pro.pipeline.config_utils import load_master_config
    from docking_pro.pipeline.protein_prep import normalize_chain_selection, receptor_basename

    info = target_info
    if info is None:
        master = load_master_config()
        info = (master.get("receptors") or {}).get(target_name, {})
    if info:
        chain_mode, chains = normalize_chain_selection(info)
        base = receptor_basename(target_name, chain_mode, chains)
        protonated = rel("proteins", "protonated", f"{base}.pdb")
        if protonated.is_file():
            return protonated
        custom = resolve_custom_receptor_pdb(target_name, info)
        if custom is not None:
            return custom

    protonated_dir = rel("proteins", "protonated")
    if protonated_dir.is_dir():
        matches = sorted(
            protonated_dir.glob(f"{glob.escape(target_name)}_*_protonated.pdb"),
            key=lambda path: path.stat().st_mtime,
        )
        if matches:
            return matches[-1]

    legacy = rel("proteins", "protonated", f"{target_name}_chainA_protonated.pdb")
    if legacy.is_file():
        return legacy
    return None
