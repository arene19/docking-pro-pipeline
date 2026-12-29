"""Onboarding wizard persistence helpers (Streamlit-free).

Markers are stored in station.yaml so a refresh mid-onboarding re-shows the
wizard. Streamlit checklist/render helpers remain in
``docking_pro.ui.components.onboarding``.

Also tracks Pro “first paid hour” guided-run completion / skip so the soft
prompt does not nag every launch.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from docking_pro.workspace.manager import load_station_meta, save_station_meta

FIRST_PAID_HOUR_COMPLETED_AT = "first_paid_hour_completed_at"
FIRST_PAID_HOUR_SKIPPED_AT = "first_paid_hour_skipped_at"


def mark_onboarding_wizard_pending(station_id: str) -> None:
    """Persist that a station has an unresolved demo/empty onboarding choice."""
    if not station_id:
        return
    meta = load_station_meta(station_id)
    meta["onboarding_wizard_pending"] = True
    save_station_meta(station_id, meta)


def mark_onboarding_wizard_resolved(station_id: str) -> None:
    """Persist that the demo/empty onboarding choice has been made."""
    if not station_id:
        return
    meta = load_station_meta(station_id)
    if meta.get("onboarding_wizard_pending"):
        meta["onboarding_wizard_pending"] = False
        save_station_meta(station_id, meta)


def is_onboarding_wizard_pending(station_id: str | None) -> bool:
    """Return True if the station still has an unresolved onboarding choice."""
    if not station_id:
        return False
    return bool(load_station_meta(station_id).get("onboarding_wizard_pending"))


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def mark_first_paid_hour_completed(station_id: str) -> None:
    """Persist that the Pro guided first-run finished (or was marked done)."""
    if not station_id:
        return
    meta = load_station_meta(station_id)
    meta[FIRST_PAID_HOUR_COMPLETED_AT] = _utc_now_iso()
    meta.pop(FIRST_PAID_HOUR_SKIPPED_AT, None)
    save_station_meta(station_id, meta)


def mark_first_paid_hour_skipped(station_id: str) -> None:
    """Persist that the chemist skipped the guided first-run for this station."""
    if not station_id:
        return
    meta = load_station_meta(station_id)
    meta[FIRST_PAID_HOUR_SKIPPED_AT] = _utc_now_iso()
    save_station_meta(station_id, meta)


def reset_first_paid_hour(station_id: str) -> None:
    """Clear completion/skip so Replay can show the soft prompt again."""
    if not station_id:
        return
    meta = load_station_meta(station_id)
    meta.pop(FIRST_PAID_HOUR_COMPLETED_AT, None)
    meta.pop(FIRST_PAID_HOUR_SKIPPED_AT, None)
    save_station_meta(station_id, meta)


def _active_receptors(master: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for name, info in (master.get("receptors") or {}).items():
        if not isinstance(info, dict):
            continue
        if info.get("active") is False:
            continue
        out[str(name)] = info
    return out


def _active_ligand_count(master: dict[str, Any]) -> int:
    count = 0
    for info in (master.get("ligands") or {}).values():
        if isinstance(info, str):
            if info.strip():
                count += 1
            continue
        if not isinstance(info, dict):
            continue
        if info.get("active") is False:
            continue
        if str(info.get("smiles") or "").strip():
            count += 1
    return count


def _receptor_structure_path(
    station_id: str, target_name: str, receptor: dict[str, Any]
) -> Path | None:
    """Return the structure a run would read for this target, or ``None``.

    Resolved the way the pocket-detection route resolves it: an uploaded
    custom PDB first, then ``proteins/raw/{pdb_id}.pdb`` in the station. No
    download is attempted — this answers a status question, not a run.
    """
    from docking_pro.paths import active_station_context, rel
    from docking_pro.pipeline.receptor_paths import resolve_custom_receptor_pdb

    with active_station_context(station_id):
        try:
            custom = resolve_custom_receptor_pdb(target_name, receptor)
        except Exception:  # noqa: BLE001 - a status flag must never raise
            custom = None
        if custom is not None and Path(custom).is_file():
            return Path(custom)
        pdb_id = str(receptor.get("pdb_id") or "").strip().upper()
        if not pdb_id:
            return None
        try:
            candidate = rel("proteins", "raw", f"{pdb_id}.pdb")
        except Exception:  # noqa: BLE001 - an unsafe pdb_id is simply "no structure"
            return None
    return candidate if candidate.is_file() else None


def _structure_present(
    station_id: str, target_name: str, receptor: dict[str, Any]
) -> bool:
    """Whether this target's structure file is already on this machine.

    A configured target is not a downloaded one. ``has_targets`` is
    ``bool(active receptors)`` read out of ``config_master.yaml``, and a fresh
    demo station is configuration only: ``load_demo_project`` writes the config
    and copies a sample *report* pack into ``results/``, and no clean install
    ships a 6WV3 file. The guided wizard told the user "structure and sample
    compounds are ready" off ``has_targets`` alone. Only the server can see the
    station's ``proteins/raw/``, so the screen cannot tell the two states apart
    without this.

    Deliberately not ``has_binding_site``: that answers a different question and
    is false for a staged structure whose file merely lacks the configured
    co-crystal ligand.
    """
    return _receptor_structure_path(station_id, target_name, receptor) is not None


def _cocrystal_site_present(
    station_id: str, target_name: str, receptor: dict[str, Any]
) -> bool:
    """True when this target's configured co-crystal ligand is in its structure.

    ``resolve_docking_box`` places the box on the co-crystal ligand whenever one
    is configured and present, ahead of any detected pocket: of the three
    ``BINDING_SITE_SOURCES`` it is the only one that is an observation rather
    than a prediction. The configured resname alone does not settle it — the
    residue has to be in the file — so this asks the same parser the resolver
    asks, instead of trusting the entry.
    """
    resname = str(receptor.get("native_ligand_resname") or "").strip()
    if not resname:
        return False
    path = _receptor_structure_path(station_id, target_name, receptor)
    if path is None:
        return False
    from docking_pro.pipeline.grid_box import list_native_ligand_matches

    try:
        matches = list_native_ligand_matches(str(path), resname)
    except Exception:  # noqa: BLE001 - an unreadable PDB is "no site", not a 500
        return False
    chain = str(receptor.get("native_ligand_chain") or "").strip()
    if chain:
        return any(str(chain_id) == chain for _model, chain_id in matches)
    return bool(matches)


def _has_binding_site(
    receptor: dict[str, Any], *, station_id: str = "", target_name: str = ""
) -> bool:
    """Whether a run could place a docking box on this target.

    The three branches are the three :data:`BINDING_SITE_SOURCES` that
    ``resolve_docking_box`` tries, in its order. Omitting the co-crystal branch
    told a user with a solved complex — the shipped VKORC1/SWF demo among them
    — that their target had no binding site, and sent the guided wizard to
    pocket detection for a site the structure already shows.
    """
    center = receptor.get("force_center")
    size = receptor.get("force_size")
    if center and size:
        return True
    if receptor.get("selected_pocket") is not None:
        return True
    return _cocrystal_site_present(station_id, target_name, receptor)


def _can_redock(receptors: dict[str, dict[str, Any]]) -> bool:
    for info in receptors.values():
        if str(info.get("native_ligand_resname") or "").strip():
            return True
    return False


def build_first_run_status(
    station_id: str,
    *,
    master: dict[str, Any] | None = None,
    has_results: bool | None = None,
) -> dict[str, Any]:
    """Return completion flags + a suggested wizard step from station state."""
    meta = load_station_meta(station_id)
    completed_at = meta.get(FIRST_PAID_HOUR_COMPLETED_AT)
    skipped_at = meta.get(FIRST_PAID_HOUR_SKIPPED_AT)
    completed = bool(completed_at)
    skipped = bool(skipped_at) and not completed

    if master is None:
        master = {}
    receptors = _active_receptors(master)
    has_targets = bool(receptors)
    site_targets = [
        name
        for name, info in receptors.items()
        if _has_binding_site(info, station_id=station_id, target_name=name)
    ]
    has_site = bool(site_targets)
    structure_targets = [
        name for name, info in receptors.items() if _structure_present(station_id, name, info)
    ]
    ligand_count = _active_ligand_count(master)
    has_ligands = ligand_count > 0
    if has_results is None:
        has_results = False
    can_redock = _can_redock(receptors)
    primary_target = next(iter(receptors), None)

    if not has_targets:
        suggested_step = 1
    elif not has_site:
        suggested_step = 2
    elif not has_ligands and not has_results:
        suggested_step = 3
    elif has_results:
        suggested_step = 4
    else:
        suggested_step = 3

    return {
        "station_id": station_id,
        "completed": completed,
        "skipped": skipped,
        "completed_at": completed_at if isinstance(completed_at, str) else None,
        "skipped_at": skipped_at if isinstance(skipped_at, str) else None,
        "prompt_eligible": not completed and not skipped,
        "suggested_step": suggested_step,
        "has_targets": has_targets,
        "has_binding_site": has_site,
        # Per-target, because the wizard's Continue button asks about the one
        # target it is focused on, and only the server can tell whether a
        # configured co-crystal ligand is actually in the structure.
        "binding_site_targets": site_targets,
        # Active targets whose structure file is on this machine. The wizard's
        # first screen says whether the example still has to be downloaded, and
        # `has_targets` cannot tell it: that reads the config.
        "structure_targets": structure_targets,
        "has_ligands": has_ligands,
        "ligand_count": ligand_count,
        "has_results": bool(has_results),
        "can_redock": can_redock,
        "primary_target": primary_target,
        "wizard_pending": bool(meta.get("onboarding_wizard_pending")),
    }
