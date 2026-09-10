"""Onboarding wizard persistence helpers (Streamlit-free).

Markers are stored in station.yaml so a refresh mid-onboarding re-shows the
wizard. Streamlit checklist/render helpers remain in
``docking_pro.ui.components.onboarding``.

Also tracks Pro “first paid hour” guided-run completion / skip so the soft
prompt does not nag every launch.
"""

from __future__ import annotations

from datetime import datetime, timezone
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


def _has_binding_site(receptor: dict[str, Any]) -> bool:
    center = receptor.get("force_center")
    size = receptor.get("force_size")
    if center and size:
        return True
    if receptor.get("selected_pocket") is not None:
        return True
    return False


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
    has_site = any(_has_binding_site(info) for info in receptors.values())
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
        "has_ligands": has_ligands,
        "ligand_count": ligand_count,
        "has_results": bool(has_results),
        "can_redock": can_redock,
        "primary_target": primary_target,
        "wizard_pending": bool(meta.get("onboarding_wizard_pending")),
    }
