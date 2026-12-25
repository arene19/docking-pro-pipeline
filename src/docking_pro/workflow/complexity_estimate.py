"""Pre-run computational complexity estimation for docking campaigns."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.pipeline.config_utils import active_ligand_names, active_receptor_names
from docking_pro.workflow.ensemble_io import list_configured_ensemble_members


@dataclass(frozen=True)
class ComplexityEstimate:
    active_ligands: int
    active_targets: int
    tautomer_multiplier: int
    protonation_multiplier: int
    receptor_conformations: int
    total_tasks: int
    per_target_frames: dict[str, int]
    # How many scoring functions each ligand is docked with (consensus scoring).
    scoring_engine_multiplier: int = 1
    scoring_engines: tuple[str, ...] = ()
    # Rough wall-clock band (seconds) when dock_timeout / cpu count are known.
    eta_seconds_low: int | None = None
    eta_seconds_high: int | None = None
    eta_caption: str | None = None


def estimate_wallclock_band(
    total_tasks: int,
    *,
    dock_timeout_s: int | None = None,
    n_cpu: int | None = None,
) -> tuple[int | None, int | None, str | None]:
    """Upper-bound ETA from task count × timeout / parallel workers (BETA-PERF-005)."""
    if total_tasks <= 0:
        return None, None, None
    timeout = max(60, int(dock_timeout_s or 900))
    cpus = max(1, int(n_cpu or 1))
    # Optimistic: tasks fully parallel across cpus with short docks; pessimistic: timeout.
    high = int((total_tasks * timeout + cpus - 1) // cpus)
    low = max(timeout, int(high * 0.15))
    caption = (
        f"Rough wall-clock band ~{low // 60}–{high // 60} min "
        f"(tasks×timeout/cpus; ignores PLIP/GNINA overhead)."
    )
    return low, high, caption


def _resolve_target_frame_count(target_name: str, target_info: dict[str, Any]) -> int:
    if not target_info.get("ensemble_enabled"):
        return 1
    members = target_info.get("ensemble_members") or []
    if not members:
        return 1
    try:
        return max(1, len(list_configured_ensemble_members(target_info)))
    except (FileNotFoundError, ValueError):
        return max(1, len(members))


def _scoring_engine_cost(docking: dict[str, Any]) -> tuple[tuple[str, ...], int]:
    """Engines this run will dock with, and the task multiplier they cost.

    Consensus scoring is Pro+, so an Academic config asking for it costs 1x:
    the run is refused rather than silently run with two engines.
    """
    from docking_pro.pipeline.consensus import resolve_consensus_settings

    try:
        settings = resolve_consensus_settings(docking)
    except ValueError:
        return (), 1
    if settings.enabled and not get_tier_manager().is_feature_enabled(Feature.CONSENSUS_SCORING):
        return (settings.primary_engine,), 1
    return settings.run_engines, settings.cost_multiplier()


def _tautomer_multiplier(workflow: dict[str, Any], *, tautomer_enum: bool | None) -> int:
    enabled = bool(tautomer_enum if tautomer_enum is not None else workflow.get("tautomer_enum", False))
    if not enabled:
        return 1
    if not get_tier_manager().is_feature_enabled(Feature.TAUTOMER_ENUM):
        return 1
    return max(1, int(workflow.get("max_tautomers", 3)))


def _protonation_multiplier(workflow: dict[str, Any]) -> int:
    """Upper-bound states per ligand when physiological protonation is enabled.

    Matches orchestrator defaults: dominant_only → 1 state; otherwise up to
    ``max_protonation_states`` (default 2). This is a task-count proxy, not an
    exact enumeration of Dimorphite output.
    """
    if not bool(workflow.get("physiological_protonation", True)):
        return 1
    if bool(workflow.get("protonation_dominant_only", False)):
        return 1
    return max(1, int(workflow.get("max_protonation_states", 2)))


def estimate_run_complexity(
    config: dict[str, Any],
    *,
    tautomer_enum: bool | None = None,
) -> ComplexityEstimate:
    """Estimate total docking tasks from an active run configuration.

    Formula (task-count proxy, not wall-clock)::

        ligands × protonation_multiplier × tautomer_multiplier × receptor_frames
              × scoring_engine_multiplier

    ``scoring_engine_multiplier`` is the consensus cost: each extra scoring
    function re-docks every ligand from scratch, so two engines is roughly twice
    the dock time. It is shown before the run starts because consensus is opt-in
    and the user should see what they are buying.

    Still omits conformer generation, exhaustiveness, PLIP, and GNINA CNN work.
    """
    workflow = dict(config.get("workflow") or {})
    active_ligands = len(active_ligand_names(config.get("ligands") or {}))
    active_targets = active_receptor_names(config.get("receptors") or {})

    per_target_frames: dict[str, int] = {}
    for target_name in active_targets:
        target_info = (config.get("receptors") or {}).get(target_name, {})
        per_target_frames[target_name] = _resolve_target_frame_count(target_name, target_info)

    tautomer_multiplier = _tautomer_multiplier(workflow, tautomer_enum=tautomer_enum)
    protonation_multiplier = _protonation_multiplier(workflow)
    receptor_conformations = sum(per_target_frames.values()) or 1

    docking = dict(config.get("docking") or config.get("docking_params") or {})
    scoring_engines, engine_multiplier = _scoring_engine_cost(docking)

    total_tasks = (
        active_ligands
        * protonation_multiplier
        * tautomer_multiplier
        * receptor_conformations
        * engine_multiplier
    )
    eta_low, eta_high, eta_caption = estimate_wallclock_band(
        total_tasks,
        dock_timeout_s=docking.get("dock_timeout_s"),
        n_cpu=docking.get("n_cpu"),
    )

    return ComplexityEstimate(
        active_ligands=active_ligands,
        active_targets=len(active_targets),
        tautomer_multiplier=tautomer_multiplier,
        protonation_multiplier=protonation_multiplier,
        receptor_conformations=receptor_conformations,
        total_tasks=total_tasks,
        per_target_frames=per_target_frames,
        scoring_engine_multiplier=engine_multiplier,
        scoring_engines=scoring_engines,
        eta_seconds_low=eta_low,
        eta_seconds_high=eta_high,
        eta_caption=eta_caption,
    )
