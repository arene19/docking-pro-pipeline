"""Main docking pipeline orchestrator."""

from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from collections.abc import Sequence
from typing import Any, Callable

import pandas as pd
import yaml

from docking_pro.licensing.tier_manager import (
    Feature,
    freeze_tier_manager,
    get_limits,
    get_tier_manager,
    sanitize_tier_artifacts,
)
from docking_pro.logging_config import configure_logging, get_logger, set_run_context
from docking_pro.paths import get_active_station, is_safe_path_component, rel, setup_runtime_directories
from docking_pro.chemistry.protonation import (
    base_ligand_id_from_protonation,
    collapse_protonation_screening_results,
    expand_ligands_with_protonation_detailed,
)
from docking_pro.chemistry.enantiomer_tools import (
    collapse_stereoisomer_screening_results,
    count_undefined_chiral_centers,
    expand_ligands_with_stereoisomers,
)
from docking_pro.chemistry.tautomer_tools import collapse_tautomer_screening_results, expand_ligands_with_tautomers
from docking_pro.chemistry.ensemble_tools import (
    collapse_ensemble_screening_results,
    ensemble_aggregation_caption,
    normalize_ensemble_aggregation,
)
from docking_pro.compliance.audit_events import (
    record_audit_event_best_effort,
    refuse_if_audit_unsigned_under_strict,
)
from docking_pro.integrations.eln.dispatch import maybe_push_eln_hits
from docking_pro.integrations.webhooks import maybe_notify_run_webhook
from docking_pro.compliance.audit_trail import audit_signing_key_missing, write_audit_trail
from docking_pro.db.workspace_db import upsert_run_record
from docking_pro.identity import authenticated_user_from_env, resolve_run_user
from docking_pro.pipeline.analysis import (
    admet_cache_keys,
    calculate_docking_rmsd,
    compute_admet_profile,
    generate_interaction_heatmap,
    generate_summary_report,
    mixed_descriptor_basis_warning,
    plot_binding_affinities,
    run_plip_analysis,
)
from docking_pro.pipeline.config_utils import (
    active_ligand_names,
    ligands_to_smiles_dict,
    load_config,
    receptor_prep_flags,
)
from docking_pro.pipeline.cancel import clear_cancel, PipelineCancelledError
from docking_pro.pipeline.covalent_prep import (
    prepare_covalent_ligand_for_target,
    resolve_covalent_residue_token,
    stored_ligand_warhead,
)
from docking_pro.pipeline.ligand_prep import desalt_ligand_smiles_dict
from docking_pro.pipeline.dry_run import validate_pipeline_config
from docking_pro.pipeline.docking_engine import (
    add_run_warning,
    clear_run_warnings,
    consume_run_warnings,
    virtual_screening,
)
from docking_pro.pipeline.grid_box import resolve_docking_box
from docking_pro.pipeline.pose_validity import annotate_screening_frame
from docking_pro.pipeline.rmsd_verdict import (
    pose_glue_atom_types,
    pose_read_back,
    pre_dock_skip_summary_line,
    pre_dock_skip_warning,
    rmsd_unavailable_reason,
    rmsd_unavailable_warning,
)
from docking_pro.pipeline.ligand_prep import (
    batch_convert_ligands,
    generate_3d_conformers,
    preferred_ligand_prep_tool,
    prepare_ligand_library,
)
from docking_pro.pipeline.receptor_paths import resolve_custom_receptor_pdb
from docking_pro.pipeline.run_lock import (
    PipelineLockError,
    LOCK_OWNER_ENV,
    acquire_lock,
    is_lock_active,
    read_lock,
    release_lock,
    update_lock_run_id,
)
from docking_pro.export.ligand_provenance import resolve_parent_ligand_id, rewrite_admet_names_for_winners
from docking_pro.workflow.pharmacophore_filter import (
    filter_screening_by_required_hbonds,
    parse_required_residues,
)
from docking_pro.workflow.duplicate_ligands import dedupe_ligands_by_canonical_smiles
from docking_pro.workflow.ensemble_io import (
    list_configured_ensemble_members,
    member_frame_label,
)
from docking_pro.workflow.pre_dock_filter import filter_ligands_pre_dock
from docking_pro.workflow.results_policy import (
    apply_results_policy_before_run,
    get_results_policy,
    merge_mode_for_policy,
)
from docking_pro.workflow.cache_fingerprint import docking_param_fingerprint, file_content_fingerprint
from docking_pro.workflow.run_manager import (
    archive_run_outputs,
    begin_run_tracking,
    create_run_folder,
    finalize_run_manifest,
    sweep_stale_in_progress_runs,
    _keep_run_id_from_active_lock,
    update_receptor_prep_sidecar,
    write_run_manifest,
)
from docking_pro.pipeline.prep_policy import (
    STEREOISOMER_ENUM_TIER_MESSAGE,
    TAUTOMER_ENUM_TIER_MESSAGE,
    LigandPrepPolicy,
    LigandPrepRecord,
    ReceptorPrepPolicy,
    ReceptorPrepRecord,
)
from docking_pro.pipeline.protein_prep import (
    ReceptorPrepResult,
    add_hydrogens_pdbfixer,
    chain_suffix,
    clean_protein,
    download_pdb,
    lowest_fidelity_receptor_prep,
    minimize_sterics,
    normalize_chain_selection,
    preferred_receptor_prep_tool,
    protein_to_pdbqt,
    receptor_basename,
    receptor_prep_tool_is_at_least,
    strip_disulfide_bonds,
)

logger = get_logger(__name__)


def _summarize_receptor_prep(results: list[ReceptorPrepResult]) -> dict[str, Any]:
    """Collapse per-conformer prep results for one target into a manifest entry.

    Reports the worst (lowest-fidelity) tool used across ensemble members —
    since that is the fidelity a user should trust for the target overall —
    and the union of all heterogens stripped across members.

    The fidelity order lives in one place, :mod:`docking_pro.pipeline.protein_prep`,
    and is applied here through :func:`lowest_fidelity_receptor_prep` rather than
    by ranking tool names locally. This module used to carry its own table over
    the same names with the polarity *inverted* against the one it imported for
    the prep-cache gate below — two visually identical ``.get(name, N)``
    reads, seven lines apart, in which the integer ``3`` meant the best tool in
    one scale and the worst tool in the other.
    """
    worst = lowest_fidelity_receptor_prep(results)
    heterogens: set[str] = set()
    for result in results:
        heterogens.update(result.heterogens_stripped)
    summary: dict[str, Any] = {"tool": worst.tool, "heterogens_stripped": sorted(heterogens)}
    # Ensemble members share one receptor-prep policy, so the first recorded
    # preparation describes them all; report it rather than duplicating it per
    # member.
    preparation = next((r.preparation for r in results if r.preparation), None)
    if preparation:
        summary["preparation"] = preparation
    return summary


def _build_ligand_prep_summary(
    *,
    policy: LigandPrepPolicy,
    docked_ligands: dict[str, str],
    parent_smiles: dict[str, str],
    stereo_base_map: dict[str, str],
    tautomer_base_map: dict[str, str],
    embed_records: dict[str, dict[str, Any]],
    pdbqt_dir: Path,
    protonation_requested: bool,
    protonation_skipped: Sequence[str],
    protonation_n_inputs: int,
) -> dict[str, Any]:
    """Assemble the manifest's ``ligand_prep`` block.

    One entry per *docked* structure, resolved back to the library compound it
    came from through the stereoisomer and tautomer maps plus the protonation
    suffix convention, so a reviewer can see which protomer / tautomer /
    stereoisomer actually produced a score.
    """
    entries: list[dict[str, Any]] = []
    for name, smiles in docked_ligands.items():
        record = LigandPrepRecord(name=str(name), smiles=str(smiles))
        variant_of: list[str] = []

        parent = tautomer_base_map.get(name, name)
        if parent != name:
            variant_of.append("tautomer")
        protomer_parent = base_ligand_id_from_protonation(parent)
        if protomer_parent != parent:
            variant_of.append("protomer")
        stereo_parent = stereo_base_map.get(protomer_parent, protomer_parent)
        if stereo_parent != protomer_parent:
            variant_of.append("stereoisomer")

        record.parent = stereo_parent
        record.variant_of = variant_of
        record.input_smiles = parent_smiles.get(stereo_parent, str(smiles))
        record.desalted = record.input_smiles != str(smiles) and not variant_of
        try:
            record.undefined_stereocenters = count_undefined_chiral_centers(str(smiles))
        except Exception:  # noqa: BLE001 - never fail a run over a manifest field
            record.undefined_stereocenters = 0

        embed = embed_records.get(str(name)) or {}
        record.embedding = str(embed.get("embedding", "ETKDGv3"))
        record.forcefield = str(embed.get("forcefield", "MMFF94s"))
        record.conformers_requested = int(embed.get("conformers_requested", policy.num_conformers))
        record.conformers_embedded = int(embed.get("conformers_embedded", 0))
        record.mmff_optimized = bool(embed.get("mmff_optimized", False))
        record.selected_conformer_energy_kcal_mol = embed.get("selected_conformer_energy_kcal_mol")
        record.notes = list(embed.get("notes") or [])

        tool_sidecar = pdbqt_dir / f"{name}.prep_tool"
        if tool_sidecar.is_file():
            try:
                record.pdbqt_tool = tool_sidecar.read_text(encoding="utf-8").strip() or "unknown"
            except OSError:
                record.pdbqt_tool = "unknown"
        entries.append(record.as_dict())

    # What protonation actually did, as opposed to ``policy.protonation``, which
    # is what the config asked for. ``engine`` is None whenever nothing was
    # protonated, so the manifest never names dimorphite-dl for a run it did not
    # touch. ``skipped`` carries the names so a reviewer can see which
    # structures were docked as their input species.
    #
    # Both sides of this record are STRUCTURES, as handed to the protonation
    # step, and ``protonation_n_inputs`` is passed in because only the caller
    # knows that count. ``parent_smiles`` is ``smiles_before_expansion``, taken
    # before stereoisomer expansion, so it counts library COMPOUNDS, while
    # ``protonation_skipped`` names the keys the protonation step was handed --
    # post-expansion structures. Counting one against the other printed
    # "except for 3 of 2 compound(s)" and, worse, flipped ``applied`` to False
    # whenever skipped structures reached the parent count while structures
    # were still being protonated, which made the methods paragraph say every
    # compound was docked as supplied over a run that protonated some of them.
    # A compound is not wholly skipped or wholly done -- one stereoisomer can be
    # skipped while another is protonated -- so the skip list cannot be
    # converted to compounds and the denominator joins it instead.
    # ``n_library_compounds`` below still records the compound count.
    skipped_names = sorted({str(name) for name in protonation_skipped})
    n_inputs = int(protonation_n_inputs)
    applied = protonation_requested and len(skipped_names) < n_inputs
    protonation_record = {
        "requested": bool(protonation_requested),
        "applied": bool(applied),
        "engine": "dimorphite-dl" if applied else None,
        "n_inputs": n_inputs,
        "n_skipped": len(skipped_names),
        "skipped": skipped_names,
    }

    return {
        "policy": policy.as_dict(),
        "protonation": protonation_record,
        "n_library_compounds": len(parent_smiles),
        "n_docked_structures": len(entries),
        "ligands": entries,
    }


def _manifest_status(
    screening_results: dict[str, pd.DataFrame],
    pipeline_error: str | None,
    flat_ligands: dict[str, str],
) -> str:
    if pipeline_error and not screening_results:
        return "failed"
    if pipeline_error and screening_results:
        return "completed_with_errors"

    any_rows = any(
        df is not None and not df.empty for df in screening_results.values()
    )
    if not any_rows and flat_ligands:
        return "failed"
    if pipeline_error:
        return "completed_with_errors"
    return "completed"


def _warn_on_removed_cofactors(target_name: str, record: ReceptorPrepRecord) -> None:
    """Raise a loud run warning when the prep policy dropped ions or cofactors.

    The policy makes these choices explicit, but an explicit choice that was
    inherited from a default still deserves a warning — a stripped catalytic
    metal changes pocket geometry, and the user may not have looked at the
    prep settings at all.
    """
    removed = record.heterogens_stripped
    if not removed:
        return
    warning = (
        f"{target_name}: receptor preparation removed heterogen(s) "
        f"({', '.join(removed)}) under the current preparation policy "
        f"(ions={record.policy.ions}, cofactors={record.policy.cofactors}). "
        "If any of these is a catalytic metal or a cofactor required for ligand binding, "
        "set that category to 'keep' on the Setup tab and re-run — scores from this "
        "receptor otherwise reflect a structure the crystal does not support."
    )
    logger.warning(warning)
    add_run_warning(warning)


def _write_prep_result_cache(path: Path, prep_result: ReceptorPrepResult) -> None:
    """Persist prep-tool metadata alongside the cached PDBQT (see ``.prep.meta``)."""
    payload = {
        "tool": prep_result.tool,
        "heterogens_stripped": prep_result.heterogens_stripped,
        "preparation": prep_result.preparation,
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def _read_prep_result_cache(path: Path, pdbqt_path: str) -> ReceptorPrepResult:
    """Reconstruct prep-tool metadata for a cache hit.

    Falls back to ``tool="unknown"`` when the sidecar is missing (e.g. a
    receptor PDBQT cached by a version of the pipeline that predates this
    feature) so cache hits never crash on old workspaces.
    """
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return ReceptorPrepResult(
                pdbqt_path=pdbqt_path,
                tool=str(data.get("tool", "unknown")),
                heterogens_stripped=list(data.get("heterogens_stripped") or []),
                preparation=dict(data.get("preparation") or {}),
            )
        except (json.JSONDecodeError, OSError):
            pass
    return ReceptorPrepResult(pdbqt_path=pdbqt_path, tool="unknown", heterogens_stripped=[])


def _prepare_receptor_conformer(
    source_pdb: Path,
    target_name: str,
    chain_mode: str,
    chains: list[str],
    *,
    member_suffix: str = "",
    strip_disulfides: bool = False,
    relax_sterics: bool = False,
    cache_identity: str = "",
    retain_heterogens: bool = False,
    prep_policy: ReceptorPrepPolicy | None = None,
) -> tuple[str, Path, Path, ReceptorPrepResult]:
    """Prepare receptor PDBQT artifacts for one conformer source PDB.

    ``prep_policy`` carries the explicit waters/ions/cofactors, pH and
    missing-atom choices (see
    :class:`docking_pro.pipeline.prep_policy.ReceptorPrepPolicy`). It is part
    of the prep cache key, so changing a prep choice re-prepares the receptor
    instead of silently reusing a PDBQT built under the old policy. When it is
    ``None`` the legacy ``retain_heterogens`` behaviour applies unchanged.
    """
    receptor_base = receptor_basename(
        target_name,
        chain_mode,
        chains,
        member_suffix=member_suffix,
        reduced=strip_disulfides,
    )
    expected_pdbqt = rel("pdbqt_receptors", f"{receptor_base}.pdbqt")
    protonated_pdb = rel("proteins", "protonated", f"{receptor_base}.pdb")
    raw_pdb = source_pdb
    meta_path = expected_pdbqt.with_suffix(".prep.meta")
    prep_info_path = expected_pdbqt.with_suffix(".prep_tool.json")
    source_fp = file_content_fingerprint(source_pdb)
    preferred_tool = preferred_receptor_prep_tool()
    policy_meta = (
        json.dumps(prep_policy.as_dict(), sort_keys=True) if prep_policy is not None else "legacy"
    )
    input_meta = (
        f"sd={strip_disulfides}|rs={relax_sterics}|rh={retain_heterogens}|"
        f"policy={policy_meta}|src={source_fp}|cache={cache_identity}"
    )

    if expected_pdbqt.exists() and meta_path.is_file():
        stored = meta_path.read_text(encoding="utf-8").strip()
        cached_tool = "unknown"
        if "|tool=" in stored:
            cached_tool = stored.rsplit("|tool=", 1)[-1].strip() or "unknown"
            stored_inputs = stored.rsplit("|tool=", 1)[0]
        else:
            stored_inputs = stored
        if stored_inputs == input_meta and receptor_prep_tool_is_at_least(
            cached_tool, preferred_tool
        ):
            cached_result = _read_prep_result_cache(prep_info_path, str(expected_pdbqt))
            return str(expected_pdbqt), protonated_pdb, raw_pdb, cached_result

    chain_ids = None if chain_mode == "all" else chains
    clean_suffix = chain_suffix(chain_mode, chains)
    if member_suffix:
        clean_suffix = f"{clean_suffix}_{member_suffix}"
    prep_record = ReceptorPrepRecord(policy=prep_policy) if prep_policy is not None else None
    clean_pdb = clean_protein(
        raw_pdb,
        chain_ids=chain_ids,
        output_suffix=clean_suffix,
        policy=prep_policy,
        record=prep_record,
    )
    if strip_disulfides:
        strip_disulfide_bonds(clean_pdb)
    if relax_sterics:
        minimize_sterics(clean_pdb)
    _, heterogens_stripped = add_hydrogens_pdbfixer(
        clean_pdb,
        protonated_pdb,
        retain_heterogens=retain_heterogens,
        policy=prep_policy,
        record=prep_record,
    )
    prep_result = protein_to_pdbqt(protonated_pdb)
    if prep_record is not None:
        _warn_on_removed_cofactors(target_name, prep_record)
        prep_result.preparation = prep_record.as_dict()
        heterogens_stripped = sorted(
            set(heterogens_stripped) | set(prep_record.heterogens_stripped)
        )
    prep_result.heterogens_stripped = heterogens_stripped
    meta_value = f"{input_meta}|tool={prep_result.tool}"
    meta_path.write_text(meta_value, encoding="utf-8")
    _write_prep_result_cache(prep_info_path, prep_result)
    return prep_result.pdbqt_path, protonated_pdb, raw_pdb, prep_result


def auto_configure_openbabel_paths() -> None:
    """Set OpenBabel plugin paths when running on Linux/WSL."""
    possible_libdirs = [
        "/usr/lib/x86_64-linux-gnu/openbabel/3.1.1",
        "/usr/lib/x86_64-linux-gnu/openbabel/3.1.0",
        "/usr/lib/openbabel/3.1.1",
        "/usr/lib/openbabel/3.1.0",
        "/usr/local/lib/openbabel/3.1.1",
        "/usr/local/lib/openbabel/3.1.0",
    ]
    for libdir in possible_libdirs:
        if os.path.exists(libdir):
            os.environ["BABEL_LIBDIR"] = libdir
            datadir = libdir.replace("lib/x86_64-linux-gnu", "share").replace("lib", "share")
            if os.path.exists(datadir):
                os.environ["BABEL_DATADIR"] = datadir
            else:
                parent = os.path.dirname(datadir)
                if os.path.exists(parent):
                    os.environ["BABEL_DATADIR"] = parent
            break


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Arene Docking Pipeline")
    parser.add_argument("--config", type=str, default=str(rel("config", "default.yaml")))
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--plip", action="store_true")
    parser.add_argument("--force-reprotonation", action="store_true")
    parser.add_argument("--flexible", action="store_true", default=True)
    parser.add_argument("--no-flexible", dest="flexible", action="store_false")
    parser.add_argument("--report-all", action="store_true")
    return parser.parse_args()


def _write_pipeline_outcome(
    outcome: dict[str, Any] | None,
    *,
    run_id: str | None,
    status: str,
    error: str | None = None,
) -> None:
    if outcome is None:
        return
    outcome.update({"run_id": run_id, "status": status, "error": error})


def _append_manifest_warning(manifest_path: str, warning: str) -> None:
    path = Path(manifest_path)
    if not path.is_file():
        return
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Could not read manifest %s for warning append: %s", manifest_path, exc)
        return
    warnings = list(manifest.get("warnings") or [])
    if warning not in warnings:
        warnings.append(warning)
        manifest["warnings"] = warnings
        try:
            write_run_manifest(path.parent, manifest)
        except OSError as exc:
            logger.warning("Could not write manifest warning to %s: %s", manifest_path, exc)


_NO_AUDIT_RECORD_WARNING = (
    "No audit record was written for this run: DOCKING_PRO_AUDIT_HMAC_KEY "
    "is not set. Add it to the install folder's .env and restart."
)


def _write_run_audit_or_note_why_not(
    run_dir: Path,
    config: dict[str, Any],
    *,
    receptor_paths: list[Any],
    manifest_path: str | Path,
) -> bool:
    """Write the per-run audit record, or say on the run why there is none.

    Without the audit signing key on a customer deploy nothing is signed with a
    built-in key: the run says its audit record was not written and why. This is
    only reachable without ``DOCKING_PRO_AUDIT_STRICT`` (strict refused at the
    start of the run). Returns whether a record was written.
    """
    if audit_signing_key_missing():
        logger.warning(_NO_AUDIT_RECORD_WARNING)
        _append_manifest_warning(str(manifest_path), _NO_AUDIT_RECORD_WARNING)
        return False
    write_audit_trail(
        run_dir,
        config,
        receptor_paths=receptor_paths,
        authenticated_user=authenticated_user_from_env(),
    )
    return True


def _upsert_run_status(
    *,
    run_id: str,
    project_name: str,
    status: str,
    manifest_path: str,
) -> None:
    station_id = get_active_station()
    upsert_error: Exception | None = None
    for attempt in range(2):
        try:
            upsert_run_record(
                run_id=run_id,
                station_id=station_id,
                user_id=resolve_run_user(),
                project_name=project_name,
                status=status,
                manifest_path=manifest_path,
            )
            upsert_error = None
            break
        except Exception as exc:
            upsert_error = exc
            if attempt == 0:
                logger.warning(
                    "Retrying run record upsert for %s (%s) after failure: %s",
                    run_id,
                    status,
                    exc,
                )
    if upsert_error is not None:
        warning = f"Could not persist team run record ({status}): {upsert_error}"
        logger.warning("Could not upsert run record for %s (%s): %s", run_id, status, upsert_error)
        _append_manifest_warning(manifest_path, warning)

    # Single choke point for run start/completion/failure across local, API,
    # batch (per-ligand), and cloud (Slurm/AWS) paths — all of them funnel
    # through run_pipeline() -> _run_pipeline_locked() -> here. Enterprise-only,
    # matching the existing per-run write_audit_trail() gate below.
    if get_tier_manager().is_feature_enabled(Feature.AUDIT_TRAIL):
        event_type = "run_started" if status == "in_progress" else f"run_{status}"
        # may_raise only for a run that is NOT already failing. This function is
        # called from `except BaseException as exc:` for status="failed" and
        # "cancelled", and raising from there would replace the run's own failure
        # with the audit error and skip _write_pipeline_outcome() -- measured,
        # both branches: with the audit write succeeding the caller gets
        # ValueError("vina segfaulted...") and outcome {'status': 'failed',
        # 'error': ...}; with it raising under strict the caller gets the audit
        # error, the original survives only as __context__, and the outcome dict
        # is EMPTY, so the run reports no status at all. Strict mode exists so a
        # lost audit record cannot pass as a recorded one; it must not cost the
        # failure record it was protecting. A run start or completion still
        # propagates, which is where strict has something to protect.
        record_audit_event_best_effort(
            event_type,
            resolve_run_user(),
            {
                "run_id": run_id,
                "station_id": station_id,
                "project_name": project_name,
                "status": status,
            },
            context=f"for run {run_id} ({status})",
            logger=logger,
            may_raise=status not in ("failed", "cancelled"),
        )

    if status != "in_progress":
        try:
            maybe_notify_run_webhook(
                run_id=run_id,
                station_id=station_id,
                project_name=project_name,
                status=status,
                manifest_path=manifest_path,
            )
        except Exception as exc:
            logger.warning("Could not notify webhook for run %s (%s): %s", run_id, status, exc)
        try:
            maybe_push_eln_hits(
                run_id=run_id,
                station_id=station_id,
                project_name=project_name,
                status=status,
                manifest_path=manifest_path,
            )
        except Exception as exc:
            logger.warning("Could not push ELN hits for run %s (%s): %s", run_id, status, exc)


def _sweep_startup_stale_runs(*, stale_after_seconds: int = 900) -> list[str]:
    """Mark stale in-progress manifests as failed before starting a new run."""
    lock = read_lock()
    dead_pid: int | None = None
    dead_run_id: str | None = None
    if lock and not is_lock_active():
        pid_value = lock.get("pid")
        try:
            dead_pid = int(pid_value)
        except (TypeError, ValueError):
            dead_pid = None
        run_id_value = str(lock.get("run_id") or "").strip()
        dead_run_id = run_id_value or None
    # A live lock means another run is executing right now; its manifest must
    # not be failed just for being older than the staleness window (06#2). The
    # second caller is refused by acquire_lock a moment later anyway.
    return sweep_stale_in_progress_runs(
        stale_after_seconds=stale_after_seconds,
        dead_lock_pid=dead_pid,
        dead_lock_run_id=dead_run_id,
        keep_run_id=_keep_run_id_from_active_lock(),
    )


def run_pipeline(
    config_path: str | Path | None = None,
    enable_plip: bool = False,
    plip_requested: bool | None = None,
    dry_run: bool = False,
    report_all: bool = False,
    force_reprotonation: bool = False,
    enable_flexible: bool = True,
    progress_callback: Callable[[int, int, str, str], None] | None = None,
    outcome: dict[str, Any] | None = None,
    skip_pre_dock_filter: bool = False,
    lock_user: str | None = None,
    reset_cancel: bool = True,
    lock_owner: str | None = None,
) -> dict[str, pd.DataFrame]:
    """Execute the full docking workflow and return screening result DataFrames.

    Acquires the exclusive pipeline run lock at entry (P3-001) and releases it
    on every exit path (success, error, or lock refusal). This is the single
    shared guard used by the CLI/UI subprocess, the REST API worker, and the
    batch queue runner — none of them may bypass it. Raises
    :class:`docking_pro.pipeline.run_lock.PipelineLockError` immediately (no
    blocking/retry) if another run is already active for the current station.

    The lock is held by a fresh owner token for this call, so a second run in
    the same process (API worker + batch thread, two batch queues) is refused
    rather than sharing it, and this run's release never deletes another run's
    lock (06#7, 15#2). ``lock_owner`` adopts a lock acquired for this process
    by the UI parent (``DOCKING_PRO_RUN_LOCK_OWNER``, read by :func:`main`).
    """
    configure_logging()
    sanitize_tier_artifacts()
    auto_configure_openbabel_paths()
    setup_runtime_directories()
    clear_run_warnings()
    _sweep_startup_stale_runs()

    # Seat/job metering: refuse before lock + work (never mid-run). Dry-run
    # validation does not consume a monthly job quota.
    if not dry_run:
        from docking_pro.identity_gov.metering import assert_can_start_job

        assert_can_start_job()

    station_id = get_active_station()
    owner = acquire_lock(os.getpid(), station_id, user=lock_user, owner=lock_owner)
    try:
        # Reset any leftover cancel flag from a prior Cancel / shutdown so this
        # run is not aborted immediately (BETA-S-010). Batch chunks pass
        # reset_cancel=False: the queue clears its own flag once at start, and
        # a later chunk must not drop a batch cancel or a docking-job cancel.
        if reset_cancel:
            clear_cancel()
        # N-016: snapshot tier at job start so mid-run env/license changes
        # cannot flip feature gates partway through a multi-ligand job.
        with freeze_tier_manager():
            return _run_pipeline_locked(
                config_path=config_path,
                enable_plip=enable_plip,
                plip_requested=plip_requested,
                dry_run=dry_run,
                report_all=report_all,
                force_reprotonation=force_reprotonation,
                enable_flexible=enable_flexible,
                progress_callback=progress_callback,
                outcome=outcome,
                skip_pre_dock_filter=skip_pre_dock_filter,
                lock_owner=owner,
            )
    finally:
        release_lock(owner=owner)


def _resolve_native_template(
    raw_pdb: Path,
    native_res: str,
    target_info: dict,
    library_ligands: dict | None,
) -> str | None:
    """Resolve the native ligand's SMILES for use as an RMSD bond-order template.

    ``calculate_docking_rmsd`` takes ``ref_smiles`` to assign bond orders onto
    both the crystal residue and the docked pose. Without it the function has to
    perceive bond orders from coordinates alone, which fails outright on some
    crystal ligands: 1GPK reported no RMSD at all from this path while the
    validation path, which does pass a template, measured 0.314 A.

    Returns None whenever the chemistry cannot be resolved, which leaves the
    caller exactly where it was rather than making the RMSD worse. Resolution is
    CCD (disk cache, then a bounded RCSB fetch that never raises) -> matching
    library SMILES -> None.
    """
    chain = target_info.get("native_ligand_chain")
    resnum = target_info.get("native_ligand_resnum")
    if chain in (None, "") or resnum in (None, ""):
        return None
    try:
        # Local import: receptor_validation imports this module inside a
        # function, so a module-level import here would close the cycle.
        from docking_pro.validation.receptor_validation import (
            resolve_native_ligand_chemistry,
        )

        smiles, source = resolve_native_ligand_chemistry(
            raw_pdb,
            native_res,
            str(chain),
            int(resnum),
            library_ligands=library_ligands,
        )
    except Exception as exc:
        logger.warning(
            "native-ligand chemistry lookup failed for %s: %s", native_res, exc
        )
        return None
    if not smiles:
        logger.warning(
            "no bond-order template for native ligand %s (chemistry source: %s); "
            "RMSD falls back to perceived bond orders and may be unavailable",
            native_res,
            source,
        )
    return smiles


def _is_reference_ligand(ligand_name: str, ligand_dict: Any) -> bool:
    """Whether this ligand is somebody's sanity check.

    One definition, because two sites now ask: the pre-dock filter, which can
    remove a reference ligand before anything is docked, and the RMSD block,
    which reports on the ones that survive. A ``_ref`` suffix counts as well as
    the explicit flag -- that is the convention the held-out set and the demo
    both use, and the gate in the RMSD block has always honoured it.
    """
    ligand_info = ligand_dict.get(ligand_name, {}) if hasattr(ligand_dict, "get") else {}
    if isinstance(ligand_info, str):
        ligand_info = {"smiles": ligand_info}
    return bool(
        ligand_name.endswith("_ref")
        or (isinstance(ligand_info, dict) and ligand_info.get("is_reference"))
    )


def _recorded_pose_parsed(row: Any) -> bool | None:
    """What the pose-validity check recorded for this row's pose, if anything.

    Read off the frame rather than re-derived: ``annotate_screening_frame`` has
    already run over this frame (it is called inside the per-target loop,
    before the frame is collapsed), and its verdict is the one every other
    surface shows.  ``None`` whenever nothing was recorded — an unchecked pose
    is not an unreadable one, and reporting it as one would be the same class
    of mistake as the blank this replaces.
    """
    from docking_pro.pipeline.pose_validity import (
        POSE_VALIDITY_CHECKS_COLUMN,
        decode_checks,
    )

    try:
        encoded = row.get(POSE_VALIDITY_CHECKS_COLUMN)
    except Exception:  # pragma: no cover - a frame without the column
        return None
    if encoded is None or (isinstance(encoded, float) and pd.isna(encoded)):
        return None
    return decode_checks(encoded).get("pose_parsed")


def _reread_pose(
    docked_file: Any, row: Any, smiles_by_ligand: dict[str, str] | None
) -> tuple[bool | None, str | None]:
    """A fresh read of this pose, and the reader's own sentence about it.

    ``annotate_screening_frame`` keeps the check map and the strain on the
    frame but not the notes, so the note has to come from
    :func:`docking_pro.pipeline.rmsd_verdict.pose_read_back` — the same reader,
    asked the same question with the same inputs, not a second opinion written
    here.

    The verdict is returned alongside it rather than discarded: the stored one
    and this one can disagree (the file may have changed since), and a reason
    built from the stored verdict with this one's note would assert a pose is
    unreadable in a run whose only live read succeeded.  The caller passes both
    and the wording says so when they differ.
    """
    ligand_name = str(row.get("ligand_name", ""))
    smiles = (smiles_by_ligand or {}).get(ligand_name) or row.get("SMILES")
    return pose_read_back(docked_file, str(smiles) if smiles else None)


def _run_pipeline_locked(
    config_path: str | Path | None,
    enable_plip: bool,
    plip_requested: bool | None,
    dry_run: bool,
    report_all: bool,
    force_reprotonation: bool,
    enable_flexible: bool,
    progress_callback: Callable[[int, int, str, str], None] | None,
    outcome: dict[str, Any] | None,
    skip_pre_dock_filter: bool,
    lock_owner: str | None = None,
) -> dict[str, pd.DataFrame]:
    """Body of :func:`run_pipeline`, executed while the exclusive lock is held."""
    from docking_pro.licensing.license_manager import enforce_production_deploy

    enforce_production_deploy()
    if not dry_run and get_tier_manager().is_feature_enabled(Feature.AUDIT_TRAIL):
        # Strict + no audit key: refuse now, naming the variable, rather than
        # after the compute when the per-run record cannot be signed. Without
        # strict the run goes ahead and the audit trail is off (see below).
        # A dry run validates the configuration and writes no audit record,
        # so it is not refused.
        refuse_if_audit_unsigned_under_strict()

    config_file = Path(config_path) if config_path else rel("config", "default.yaml")
    if not config_file.exists():
        raise FileNotFoundError(f"Configuration file not found: {config_file}")

    with open(config_file, encoding="utf-8") as handle:
        config = yaml.safe_load(handle)

    project_name = config.get("project_name", "Arene Docking Run")
    logger.info("Starting pipeline: %s", project_name)

    ligand_dict = config.get("ligands", {})
    active_names = set(active_ligand_names(ligand_dict))
    flat_ligands = ligands_to_smiles_dict(ligand_dict, active_only=True)
    workflow_cfg = config.get("workflow") or {}
    tautomer_base_map: dict[str, str] = {}
    required_hbond_residues = parse_required_residues(workflow_cfg.get("required_hbond_residues"))
    post_dock_enforce_hbond = bool(workflow_cfg.get("post_dock_enforce_hbond", False))
    post_dock_hbond_skips: list[str] = []
    # What PLIP actually did, accumulated across every target. ``enable_plip``
    # is only the gate's answer: it cannot see that ``run_plip_analysis``
    # returns None on an install without the PLIP package, which is every
    # install that is not the Docker image.
    plip_attempted = 0
    plip_produced = 0

    allow_flexible_rigid_fallback = bool(workflow_cfg.get("allow_flexible_rigid_fallback", False))

    # Every PLIP decision goes through the tier gate, including a caller that
    # passed ``enable_plip=True`` itself. This used to be entered only when
    # post-dock H-bond enforcement wanted PLIP implicitly, so an explicit
    # ``run_pipeline(enable_plip=True)`` -- reachable by hand-editing the
    # config on a self-hosted install -- ran PLIP on a tier that does not
    # license Feature.PLIP, with no gate and nothing said.
    from docking_pro.pipeline.run_defaults import (
        effective_enable_plip,
        plip_hbond_tier_downgrade_warning,
        plip_tier_downgrade_warning,
        plip_unavailable_warning,
    )

    # ``plip_requested`` is what the caller asked for, before any gate of its
    # own. The shipped API and batch-queue callers resolve
    # ``effective_enable_plip`` themselves (``api.server._run_options_from_payload``
    # / ``_run_options_from_request_dict``, ``pipeline_options_from_workflow``),
    # so ``enable_plip`` alone cannot tell a request the tier refused from no
    # request at all -- which is why the disclosure below, added for
    # ``run_pipeline(enable_plip=True)``, never fired on a real job. A caller
    # that has not pre-resolved the gate (the CLI) passes nothing, and
    # ``enable_plip`` is the request.
    plip_requested = bool(enable_plip if plip_requested is None else plip_requested)
    enable_plip = effective_enable_plip(
        plip_requested,
        post_dock_enforce_hbond,
        required_hbond_residues,
    )
    if post_dock_enforce_hbond and required_hbond_residues:
        if enable_plip and not plip_requested:
            logger.warning(
                "Post-dock H-bond pharmacophore enforcement requires PLIP — enabling PLIP for this run"
            )
        elif not enable_plip:
            # D7: the tier policy is correct, but dropping a filter the user
            # specified has to reach the artefact, not just stderr. add_run_warning
            # puts it in manifest.json's ``warnings``, which build_run_caveats
            # reads back into the Run Caveats of the PDF, CSV and methods text.
            # This is the only record that survives the process.
            downgrade = plip_hbond_tier_downgrade_warning(required_hbond_residues)
            logger.warning(downgrade)
            add_run_warning(downgrade)
            post_dock_enforce_hbond = False
    elif plip_requested and not enable_plip:
        # Same disclosure for a direct request: the profile the caller asked
        # for does not exist, and only the manifest can say so afterwards.
        downgrade = plip_tier_downgrade_warning()
        logger.warning(downgrade)
        add_run_warning(downgrade)

    allow_desalt = bool(workflow_cfg.get("allow_desalt", True))
    if allow_desalt:
        flat_ligands = desalt_ligand_smiles_dict(flat_ligands)

    # Pre-dock PAINS/SA on parent SMILES before protonation/tautomer expansion so
    # each scaffold is scored once (P3-012). Variants inherit the parent decision.
    pre_dock_skips: list[str] = []
    if not skip_pre_dock_filter:
        before_filter = set(flat_ligands)
        flat_ligands, pre_dock_skips = filter_ligands_pre_dock(
            flat_ligands,
            skip_pains=bool(workflow_cfg.get("pre_dock_filter_pains", True)),
            max_sa_score=float(workflow_cfg.get("pre_dock_max_sa", 6.0)),
            skip_sa=not bool(workflow_cfg.get("pre_dock_filter_sa", True)),
            # Owner decision, 2026-12-31: a reference ligand is not judged on
            # PAINS or synthetic accessibility. It is a solved crystal pose of
            # a known binder, so both gates ask a question that does not arise,
            # and #341 showed what the old behaviour cost -- the professor's
            # one trustworthy yardstick removed before anything was docked.
            # The gate still refuses an unreadable SMILES, exempt or not, and
            # #341's warning still reports that.
            exempt={
                name
                for name in flat_ligands
                if _is_reference_ligand(name, ligand_dict)
            },
        )
        for message in pre_dock_skips:
            logger.warning("Pre-dock filter skipped ligand: %s", message)
        # A skipped REFERENCE ligand is a sanity check that silently did not
        # happen. It never reaches the RMSD block -- no pose, no row in the
        # screening frame, no key in ``rmsd_unavailable`` -- so nothing
        # downstream can report it, and ``logger.warning`` above goes to
        # stderr, which no screen reads. The held-out set of 2026-12-30 has one
        # (3SU3_ref, SA 6.34 against 6.0).
        #
        # Ordinary skips deliberately stay out of the warnings: the filter
        # working as designed on a 500-ligand library would bury every other
        # caveat, and the summary report's own [SKIP] block already lists them.
        skipped_names = before_filter - set(flat_ligands)
        annotated_skips: list[str] = []
        for message in pre_dock_skips:
            # The names are the authoritative set; splitting the message on
            # ": " would break on a reason that contains one.
            owner = next(
                (name for name in skipped_names if message.startswith(f"{name}:")),
                None,
            )
            if owner is not None and _is_reference_ligand(owner, ligand_dict):
                add_run_warning(
                    pre_dock_skip_warning(ligand_name=owner, message=message)
                )
                annotated_skips.append(pre_dock_skip_summary_line(message))
            else:
                annotated_skips.append(message)
        pre_dock_skips = annotated_skips

    # Stereoisomer expansion runs first so protonation and tautomer variants
    # are generated per stereoisomer; the collapse order at scoring time is the
    # reverse (tautomer -> protomer -> stereoisomer).
    stereo_base_map: dict[str, str] = {}
    ligand_policy = LigandPrepPolicy.from_config(workflow_cfg, config.get("docking_params") or {})
    # A stereo request the tier refuses is dropped here, and until now nothing
    # on a real run said so: ``stereo_note`` is raised as an error by
    # ``validate_pipeline_config``, which only the dry-run branch and the
    # callers' own preflight call, and ``manifest.ligand_prep.policy`` records
    # the note but no export surface reads it. Same disclosure as D7 and #111:
    # a run warning, which build_run_caveats carries into the Run Caveats of
    # the PDF, CSV and methods text. ``add_run_warning`` de-duplicates, so a
    # second route to the same line cannot double it up.
    if ligand_policy.stereoisomers_requested and not ligand_policy.stereoisomers:
        stereo_downgrade = ligand_policy.stereo_note or STEREOISOMER_ENUM_TIER_MESSAGE
        logger.warning(stereo_downgrade)
        add_run_warning(stereo_downgrade)
    smiles_before_expansion = dict(flat_ligands)
    # ``ligand_policy.stereoisomers`` is the recorded OUTCOME -- requested AND
    # licensed -- not the config switch. Gating on the switch ran a Pro feature
    # (``Feature.STEREOISOMER_ENUM``) on every tier; gating on the record keeps
    # this branch and ``dry_run``'s validator from ever disagreeing again.
    if ligand_policy.stereoisomers:
        flat_ligands, stereo_base_map = expand_ligands_with_stereoisomers(
            flat_ligands,
            max_isomers=ligand_policy.max_stereoisomers,
            only_undefined=ligand_policy.stereo_only_undefined,
        )

    # ``protonation_skipped`` is the OUTCOME, and it is kept because nothing else
    # in the run can reconstruct it: a skipped ligand comes back unchanged, which
    # is identical to a successful single-state result. ``ligand_policy.protonation``
    # is the request, and on an install without dimorphite-dl the two disagree for
    # every ligand while the manifest and the methods paragraph reported the
    # request as a thing that happened.
    protonation_requested = bool(workflow_cfg.get("physiological_protonation", True))
    protonation_skipped: list[str] = []
    # The denominator for ``protonation_skipped``, counted HERE: after the
    # stereoisomer expansion above and before the call below, so it is the
    # number of structures the protonation step was offered and is in the same
    # unit as the names that step reports back. Unconditional, so a run that
    # never asked still records a coherent pair. Not derived from
    # ``stereo_base_map``, which is ``{}`` when the tier refuses stereoisomers
    # and would tie this record to an unrelated feature gate; not
    # ``len(smiles_before_expansion)``, which counts compounds.
    protonation_n_inputs = len(flat_ligands)
    if protonation_requested:
        flat_ligands, protonation_skipped = expand_ligands_with_protonation_detailed(
            flat_ligands,
            pH=float(workflow_cfg.get("physiological_ph", 7.4)),
            max_states=int(workflow_cfg.get("max_protonation_states", 2)),
            dominant_only=bool(workflow_cfg.get("protonation_dominant_only", False)),
        )

    # A tautomer request the tier refuses is dropped by the gate below, and until
    # now nothing on a real run said so. ``manifest.ligand_prep.policy`` records
    # ``tautomers_requested`` / ``tautomer_note`` and the methods paragraph reads
    # them, but Run Caveats -- the one surface whose whole job is telling a lab
    # what did NOT run -- never heard about it. Same disclosure as the
    # stereoisomer downgrade above, and ``add_run_warning`` de-duplicates, so a
    # second route to the same line cannot double it up.
    #
    # Gated on the policy record, not on the config switch: ``from_config``
    # resolves ``tautomers = tautomers_requested and tautomers_licensed``, which
    # is the same pair the branch below re-derives, so this cannot disagree with
    # the gate or with ``dry_run``'s validator.
    if ligand_policy.tautomers_requested and not ligand_policy.tautomers:
        tautomer_downgrade = ligand_policy.tautomer_note or TAUTOMER_ENUM_TIER_MESSAGE
        logger.warning(tautomer_downgrade)
        add_run_warning(tautomer_downgrade)

    tier_manager = get_tier_manager()
    if tier_manager.is_feature_enabled(Feature.TAUTOMER_ENUM) and workflow_cfg.get("tautomer_enum", False):
        flat_ligands, tautomer_base_map = expand_ligands_with_tautomers(
            flat_ligands,
            max_tautomers=int(workflow_cfg.get("max_tautomers", 3)),
        )

    flat_ligands, duplicate_skips = dedupe_ligands_by_canonical_smiles(flat_ligands)
    for message in duplicate_skips:
        logger.warning("Duplicate SMILES deduped: %s", message)

    receptors_dict = {
        name: info
        for name, info in config.get("receptors", {}).items()
        if info.get("active", True)
    }

    if dry_run:
        logger.info("Dry-run mode: validating configuration only")
        result = validate_pipeline_config(config, enable_flexible=enable_flexible)
        for msg in result.messages:
            logger.info("  [OK] %s", msg)
        for err in result.errors:
            logger.error("  [ERROR] %s", err)
        if not result.ok:
            raise ValueError(f"Dry-run failed with {len(result.errors)} error(s)")
        logger.info("Dry-run completed successfully")
        _write_pipeline_outcome(outcome, run_id=None, status="completed")
        return {}

    if not flat_ligands:
        raise ValueError("No active ligands found in configuration (all filtered or inactive)")
    if not receptors_dict:
        raise ValueError("No active receptors found in configuration")
    # Ligand and target names become file names below (``<name>.sdf``/``.pdbqt``/
    # ``.meta``, ``docked_poses/<target>/``) and some of those joins do not go
    # through rel(). Refuse a name that could leave its directory before any
    # file is unlinked or written.
    unsafe_names = [
        f"ligand {name!r}" for name in flat_ligands if not is_safe_path_component(name)
    ] + [f"target {name!r}" for name in receptors_dict if not is_safe_path_component(name)]
    if unsafe_names:
        raise ValueError(
            "Unsafe name(s) cannot be used as file names: "
            + ", ".join(unsafe_names)
            + ". Rename them in the library (no '/', '\\', drive prefix, control characters, "
            "'.' or '..')."
        )

    run_dir = create_run_folder(project_name, config)
    run_id = run_dir.name
    update_lock_run_id(os.getpid(), run_id, owner=lock_owner)
    latest_marker = rel("runs", "_latest_run_id")
    latest_marker.parent.mkdir(parents=True, exist_ok=True)
    latest_marker.write_text(run_id, encoding="utf-8")
    set_run_context(run_id=run_id)
    run_timestamp = datetime.now(timezone.utc).isoformat()
    pipeline_error: str | None = None
    screening_results: dict[str, pd.DataFrame] = {}
    receptor_prep_summary: dict[str, dict[str, Any]] = {}
    binding_site_summary: dict[str, dict[str, Any]] = {}
    # Populated once ligand prep finishes; failure paths still report the
    # policy so a failed run records the settings it ran under.
    ligand_prep_summary: dict[str, Any] = {"policy": ligand_policy.as_dict()}
    run_started_at = begin_run_tracking(run_dir, config)
    manifest_path = str(run_dir / "manifest.json")
    _upsert_run_status(
        run_id=run_id,
        project_name=project_name,
        status="in_progress",
        manifest_path=manifest_path,
    )
    try:
        from docking_pro.identity_gov.metering import record_job_start

        record_job_start(run_id, resolve_run_user())
    except Exception:  # noqa: BLE001 — never break a started run
        pass
    manifest_finalized = False
    try:
        results_policy = get_results_policy(config)
        merge_mode = merge_mode_for_policy(results_policy)
        plip_weights = (config.get("workflow") or {}).get("plip_weights")
        plip_max_poses = get_limits().plip_max_poses

        if force_reprotonation:
            for folder in (rel("pdbqt_receptors"), rel("proteins", "protonated")):
                if folder.exists():
                    shutil.rmtree(folder)
                folder.mkdir(parents=True, exist_ok=True)
            flex_cache = rel("results", "pdbqt_receptors")
            if flex_cache.exists():
                for pattern in ("*_rigid.pdbqt", "*_flex.pdbqt"):
                    for path in flex_cache.glob(pattern):
                        try:
                            path.unlink()
                        except OSError:
                            pass
            vina_maps = rel("results", "vina_maps")
            if vina_maps.exists():
                shutil.rmtree(vina_maps)
                vina_maps.mkdir(parents=True, exist_ok=True)

        logger.info("Phase 1: ligand preparation")
        prep_dict = dict(ligand_dict)
        for name, smiles in flat_ligands.items():
            prep_dict[name] = {"smiles": smiles, "active": True}
        df_ligands = prepare_ligand_library(prep_dict)
        df_ligands = df_ligands[df_ligands["Name"].isin(flat_ligands.keys())].reset_index(drop=True)
        if df_ligands.empty:
            raise ValueError("No valid ligands after preparation — check SMILES in the Ligands tab")
        needed_ligands = list(flat_ligands.keys())
        apply_results_policy_before_run(results_policy, needed_ligands, list(receptors_dict.keys()))
        num_confs = int(config.get("docking_params", {}).get("num_conformers", 20))
        dock_cfg = config.get("docking_params", {})
        random_seed = int(dock_cfg.get("random_seed", 42))
        scoring_engine = str(dock_cfg.get("scoring_engine", "vina")).strip().lower()
        tier_name = tier_manager.tier.value

        from docking_pro.pipeline.consensus import (
            CONSENSUS_ENGINES_COLUMN,
            consensus_from_screening_frames,
            describe_consensus,
            renumber_consensus_rank,
            resolve_consensus_settings,
        )
        from docking_pro.pipeline.covalent_engine import (
            VINARDO_COVALENT_MESSAGE,
            covalent_unavailable_reason,
        )

        consensus_settings = resolve_consensus_settings(dock_cfg, scoring_engine=scoring_engine)
        run_engines = consensus_settings.run_engines
        multi_engine = len(run_engines) > 1
        ensemble_aggregation = normalize_ensemble_aggregation(dock_cfg.get("ensemble_scoring"))
        # Vinardo and the cross-engine consensus are the same Pro feature: a
        # second physics-based scoring function is only useful next to the first.
        if consensus_settings.enabled:
            tier_manager.require_pro("Consensus scoring")
        if "vinardo" in run_engines:
            tier_manager.require_pro("Vinardo scoring")
        for engine in run_engines:
            # GNINA keeps its existing behaviour: Academic configs asking for it
            # are downgraded further down rather than refused here, because the
            # Run form already rewrites them to Vina.
            if engine == "gnina":
                continue
            if engine not in tier_manager.limits.scoring_engines:
                raise PermissionError(
                    f"Scoring engine {engine!r} is not available on the "
                    f"{tier_manager.display_name()} tier"
                )

        ligand_sdf_dir = rel("results", "ligands")
        ligand_pdbqt_dir = rel("pdbqt_ligands")
        ligand_cache_dir = rel("results", "ligands", ".cache")
        ligand_cache_dir.mkdir(parents=True, exist_ok=True)

        admet_csv = rel("results", "admet_profile.csv")
        cached_smiles: dict[str, str] = {}
        admet_old = None
        admet_df = pd.DataFrame()
        admet_enabled = tier_manager.is_feature_enabled(Feature.ADMET_DASHBOARD)
        if admet_enabled:
            if admet_csv.exists():
                try:
                    admet_old = pd.read_csv(admet_csv)
                    # Keyed on the DOCKED species, not on ``SMILES``: that column
                    # now holds the parent the descriptors were computed on, which
                    # never equals the protonated form being docked, so keying on
                    # it would recompute every ligand on every run. A row with no
                    # ``Docked_SMILES`` predates the parent basis and is left out
                    # on purpose, so re-docking that ligand refreshes it.
                    cached_smiles = admet_cache_keys(admet_old)
                except Exception:
                    admet_old = None
        elif admet_csv.is_file():
            # Withheld, not deleted. This run writes no ADMET rows and nothing
            # reads the file while the feature is off (export, REST and UI all
            # gate on ADMET_DASHBOARD), so the lab keeps the profile it paid to
            # produce and gets it back when the licence is renewed. Deleting it
            # here destroyed a licensed customer's own results on the first run
            # after a lapse.
            logger.info(
                "ADMET profile %s stays on disk but is withheld — requires Pro tier "
                "(ADMET dashboard); this run adds no ADMET rows",
                admet_csv,
            )

        ligand_cache_keys: dict[str, str] = {}
        ligand_embed_records: dict[str, dict[str, Any]] = {}
        preferred_lig_tool = preferred_ligand_prep_tool()
        for name, smi in flat_ligands.items():
            ligand_identity = docking_param_fingerprint(
                num_conformers=num_confs,
                seed=random_seed,
                box_params=None,
                exhaustiveness=int(dock_cfg.get("exhaustiveness", 16)),
                engine=scoring_engine,
                tier=tier_name,
                extra={
                    "ligand_name": name,
                    "smiles": smi,
                    "target_scope": "global",
                    "prep_tool": preferred_lig_tool,
                },
            )
            ligand_cache_keys[name] = ligand_identity
            cache_meta = ligand_cache_dir / f"{name}.meta"
            if cache_meta.is_file() and cache_meta.read_text(encoding="utf-8").strip() == ligand_identity:
                continue
            for path in (ligand_sdf_dir / f"{name}.sdf", ligand_pdbqt_dir / f"{name}.pdbqt"):
                if path.exists():
                    path.unlink()
                    logger.info("Invalidated stale ligand cache for %s (identity changed)", name)
            tool_sidecar = ligand_pdbqt_dir / f"{name}.prep_tool"
            if tool_sidecar.exists():
                tool_sidecar.unlink(missing_ok=True)

        for _, row in df_ligands.iterrows():
            name = row["Name"]
            sdf_path = ligand_sdf_dir / f"{name}.sdf"
            pdbqt_path = ligand_pdbqt_dir / f"{name}.pdbqt"
            if pdbqt_path.exists():
                logger.info("Using cached PDBQT for %s", name)
                continue
            if sdf_path.exists():
                continue
            try:
                embed_record: dict[str, Any] = {}
                generate_3d_conformers(
                    row["Mol"],
                    name,
                    output_dir=ligand_sdf_dir,
                    num_confs=num_confs,
                    random_seed=random_seed,
                    record=embed_record,
                )
                ligand_embed_records[str(name)] = embed_record
                # Free RDKit Mol after SDF write to bound memory on large libraries.
                df_ligands.at[row.name, "Mol"] = None
            except Exception as exc:
                logger.error("Conformer generation failed for %s: %s", name, exc)

        if "Mol" in df_ligands.columns:
            df_ligands = df_ligands.drop(columns=["Mol"])

        batch_convert_ligands(sdf_dir=ligand_sdf_dir, pdbqt_dir=ligand_pdbqt_dir)
        ligand_prep_summary = _build_ligand_prep_summary(
            policy=ligand_policy,
            docked_ligands=flat_ligands,
            parent_smiles=smiles_before_expansion,
            stereo_base_map=stereo_base_map,
            tautomer_base_map=tautomer_base_map,
            embed_records=ligand_embed_records,
            pdbqt_dir=ligand_pdbqt_dir,
            protonation_requested=protonation_requested,
            protonation_skipped=protonation_skipped,
            protonation_n_inputs=protonation_n_inputs,
        )
        for name, cache_key in ligand_cache_keys.items():
            pdbqt_path = ligand_pdbqt_dir / f"{name}.pdbqt"
            if not pdbqt_path.exists():
                continue
            tool_sidecar = pdbqt_path.with_suffix(".prep_tool")
            actual_tool = preferred_lig_tool
            if tool_sidecar.is_file():
                actual_tool = tool_sidecar.read_text(encoding="utf-8").strip() or preferred_lig_tool
            # Persist the actual prep tool so a lower-fidelity fallback does not
            # masquerade as the preferred toolchain on the next run.
            if actual_tool != preferred_lig_tool:
                smi = flat_ligands.get(name, "")
                cache_key = docking_param_fingerprint(
                    num_conformers=num_confs,
                    seed=random_seed,
                    box_params=None,
                    exhaustiveness=int(dock_cfg.get("exhaustiveness", 16)),
                    engine=scoring_engine,
                    tier=tier_name,
                    extra={
                        "ligand_name": name,
                        "smiles": smi,
                        "target_scope": "global",
                        "prep_tool": actual_tool,
                    },
                )
            (ligand_cache_dir / f"{name}.meta").write_text(cache_key, encoding="utf-8")

        missing_pdbqt = [
            name for name in needed_ligands if not (ligand_pdbqt_dir / f"{name}.pdbqt").exists()
        ]
        if missing_pdbqt:
            add_run_warning(
                "Missing PDBQT for ligand(s): "
                + ", ".join(sorted(missing_pdbqt))
                + " — these compounds were skipped during docking."
            )

        to_compute = {}
        if admet_enabled:
            to_compute = {name: smi for name, smi in flat_ligands.items() if cached_smiles.get(name) != smi}
        if admet_enabled:
            admet_new = (
                compute_admet_profile(
                    to_compute,
                    max_sa_score=float(workflow_cfg.get("pre_dock_max_sa", 6.0)),
                    # Every descriptor and rule-based filter here is published on
                    # the drawn molecule, so compute them on what the user
                    # supplied rather than on the pH-7.4 species ``to_compute``
                    # holds. Same source as ``_build_ligand_prep_summary`` above.
                    parent_smiles=smiles_before_expansion,
                )
                if to_compute
                else pd.DataFrame()
            )
            if admet_old is not None and not admet_old.empty:
                if not admet_new.empty:
                    admet_old = admet_old[~admet_old["Name"].isin(admet_new["Name"])]
                    admet_df = pd.concat([admet_old, admet_new], ignore_index=True)
                else:
                    admet_df = admet_old
            else:
                admet_df = admet_new
            admet_df.to_csv(admet_csv, index=False)
            # The file is cumulative, so it can now hold rows from both bases at
            # once -- and it looks internally consistent while it does. Rows are
            # labelled individually; this is the file-level caveat, which
            # ``build_run_caveats`` carries into the PDF, CSV, Excel and the
            # methods text. ``add_run_warning`` de-duplicates.
            mixed_basis = mixed_descriptor_basis_warning(admet_df)
            if mixed_basis:
                logger.warning(mixed_basis)
                add_run_warning(mixed_basis)
        elif to_compute:
            logger.info(
                "Skipping ADMET profile for %s ligand(s) — requires Pro tier (ADMET dashboard)",
                len(to_compute),
            )

        docking_mode = str(dock_cfg.get("docking_mode", "standard")).lower().strip()
        if docking_mode == "covalent":
            # Refused on every tier in this build, and ahead of any tier gate on
            # purpose: telling an Academic lab to buy Pro for covalent docking
            # would be selling something that refuses the moment they had it.
            # The gate this replaces was `tier_manager.require_pro("Covalent
            # docking")`; restore it beside the search when a protocol lands.
            raise ValueError(covalent_unavailable_reason(docking_mode))
        # The two engine refusals below cannot be reached while the refusal above
        # stands, and are kept because they are the right refusals for when it
        # lifts. The dry run still reports both, since it collects every error
        # rather than raising on the first.
        if docking_mode == "covalent" and dock_cfg.get("scoring_engine", "vina") == "gnina":
            raise ValueError("GNINA rescoring is not supported for covalent docking")
        # Vinardo's weights were fitted on non-covalent complexes, and the
        # covalent path scores a receptor-ligand conjugate whose score is
        # already a different quantity. Refuse rather than report a number
        # nobody has validated (mirrors the GNINA rejection above).
        if docking_mode == "covalent" and "vinardo" in run_engines:
            raise ValueError(VINARDO_COVALENT_MESSAGE)

        for target_name, target_info in receptors_dict.items():
            logger.info("Phase 2/3: receptor prep and docking for %s", target_name)
            try:
                chain_mode, chains = normalize_chain_selection(target_info)
                # An uploaded receptor has no pdb_id (the upload route clears it
                # and sets custom_pdb_path). This used to raise KeyError here,
                # outside the try, failing the whole run including every other
                # target (06#4).
                pdb_code = str(target_info.get("pdb_id") or "").strip()
                custom_pdb = resolve_custom_receptor_pdb(target_name, target_info)
                if not pdb_code and custom_pdb is None:
                    raise ValueError(
                        f"Target {target_name}: needs a pdb_id or an uploaded PDB"
                    )
                ensemble_enabled = bool(target_info.get("ensemble_enabled"))
                target_output = rel("results", "docked_poses", target_name)
                target_output.mkdir(parents=True, exist_ok=True)
                flex_res_list = target_info.get("flexible_residues", []) if enable_flexible else []
                energy_range = float(dock_cfg.get("energy_range", 3.0))
                covalent_residue = str(target_info.get("covalent_residue", "")).strip()
                # The token as the lab wrote it addresses the structure they picked it on.
                # The prepared receptor may number its residues differently, so the covalent
                # branch below resolves the token against the file it actually prepares and
                # everything downstream of the prep uses that one (see
                # covalent_prep.resolve_covalent_residue_token).
                prepared_covalent_residue = covalent_residue

                if ensemble_enabled:
                    tier_manager.require_pro("Ensemble docking")
                if ensemble_enabled and docking_mode == "covalent":
                    raise ValueError(
                        f"Target {target_name}: ensemble and covalent docking cannot be combined in v1"
                    )

                member_sources: list[tuple[str, Path]] = []
                if ensemble_enabled:
                    for member_path in list_configured_ensemble_members(target_info):
                        member_sources.append((member_frame_label(member_path), member_path))
                    if len(member_sources) < 2:
                        raise ValueError(
                            f"Target {target_name}: ensemble_enabled requires at least 2 ensemble_members"
                        )
                    max_frames = int(tier_manager.limits.max_ensemble_frames)
                    if max_frames > 0 and len(member_sources) > max_frames:
                        raise ValueError(
                            f"Target {target_name}: ensemble has {len(member_sources)} frames but tier limit is "
                            f"{max_frames}"
                        )
                else:
                    raw_pdb = rel("proteins", "raw", f"{pdb_code}.pdb")
                    if custom_pdb:
                        member_sources.append(("primary", custom_pdb))
                    else:
                        if not raw_pdb.exists():
                            download_pdb(pdb_code, rel("proteins", "raw"))
                        member_sources.append(("primary", raw_pdb))

                engine_member_frames: dict[str, list[pd.DataFrame]] = {}
                target_prep_results: list[ReceptorPrepResult] = []
                strip_disulfides, relax_sterics = receptor_prep_flags(
                    target_name,
                    target_info,
                    warn_callback=add_run_warning,
                )
                for frame_label, source_pdb in member_sources:
                    member_suffix = "" if frame_label == "primary" else frame_label
                    site_record: dict[str, Any] = {}
                    box_params = resolve_docking_box(
                        str(source_pdb),
                        target_info,
                        record=site_record,
                        target_name=target_name,
                    )
                    if frame_label == "primary":
                        binding_site_summary[target_name] = site_record
                        # Kept for the pose-validity box-containment check,
                        # which must use this target's primary box rather than
                        # whichever ensemble frame happened to be resolved last.
                        primary_box_params = dict(box_params)
                    box_params["exhaustiveness"] = dock_cfg.get("exhaustiveness", 16)
                    box_params["num_modes"] = dock_cfg.get("num_modes", 9)
                    cache_identity = docking_param_fingerprint(
                        num_conformers=num_confs,
                        seed=random_seed,
                        box_params=box_params,
                        exhaustiveness=int(box_params["exhaustiveness"]),
                        engine=scoring_engine,
                        tier=tier_name,
                        extra={
                            "target_name": target_name,
                            "frame_label": frame_label,
                            "source_fp": file_content_fingerprint(source_pdb),
                        },
                    )
                    receptor_pdbqt, protonated_pdb, raw_pdb, prep_result = _prepare_receptor_conformer(
                        source_pdb,
                        target_name,
                        chain_mode,
                        chains,
                        member_suffix=member_suffix,
                        strip_disulfides=strip_disulfides,
                        relax_sterics=relax_sterics,
                        cache_identity=cache_identity,
                        retain_heterogens=bool(target_info.get("retain_heterogens")),
                        prep_policy=ReceptorPrepPolicy.from_config(target_info, workflow_cfg),
                    )
                    target_prep_results.append(prep_result)

                    conjugate_paths: dict[str, Path] | None = None
                    ligand_meta: dict[str, dict] | None = None
                    if docking_mode == "covalent":
                        if not covalent_residue:
                            raise ValueError(
                                f"Covalent docking requires covalent_residue for target {target_name}"
                            )
                        receptor_pdb_path = protonated_pdb if protonated_pdb.exists() else raw_pdb
                        # Resolved once per target, but INSIDE the per-ligand try below: a site
                        # that cannot be identified must drop its ligands with the reason in
                        # the run warnings, not abort the target (06#5).
                        covalent_site: dict[tuple[str, str], tuple[str, str]] = {}
                        conjugate_paths = {}
                        ligand_meta = {}
                        for ligand_name, smiles in flat_ligands.items():
                            # Expanded tautomer/protomer names are not keys in
                            # ligand_dict — recursively peel to parent (BETA-SCI-012).
                            parent = resolve_parent_ligand_id(ligand_name)
                            ligand_info = ligand_dict.get(ligand_name) or ligand_dict.get(parent) or {}
                            if isinstance(ligand_info, str):
                                ligand_info = {"smiles": ligand_info}
                            try:
                                site_key = (str(receptor_pdb_path), covalent_residue)
                                if site_key not in covalent_site:
                                    covalent_site[site_key] = resolve_covalent_residue_token(
                                        covalent_residue,
                                        receptor_pdb=receptor_pdb_path,
                                        author_pdb=raw_pdb,
                                        expected_type=target_info.get("covalent_residue_type"),
                                    )
                                prepared_covalent_residue, prepared_residue_type = covalent_site[
                                    site_key
                                ]
                                conjugate_paths[ligand_name] = prepare_covalent_ligand_for_target(
                                    ligand_name,
                                    smiles,
                                    ligand_info if isinstance(ligand_info, dict) else {},
                                    receptor_pdb=receptor_pdb_path,
                                    covalent_residue=prepared_covalent_residue,
                                    covalent_residue_type=prepared_residue_type,
                                    random_seed=random_seed,
                                )
                            except PipelineCancelledError:
                                raise
                            except Exception as exc:
                                # One ligand's conjugate failing (RDKit parse, 3D
                                # embedding, Meeko) used to leave the ligand loop
                                # and abort the whole target, so no ligand was
                                # docked against it (06#5). Drop just this one.
                                logger.error(
                                    "Covalent prep failed for %s on %s: %s",
                                    ligand_name,
                                    target_name,
                                    exc,
                                )
                                add_run_warning(
                                    f"{target_name}: covalent prep failed for ligand "
                                    f"{ligand_name}, skipped: {exc}"
                                )
                                continue
                            ligand_meta[ligand_name] = {
                                "warhead": stored_ligand_warhead(
                                    ligand_info if isinstance(ligand_info, dict) else {}
                                ),
                            }

                    member_output = (
                        target_output / "members" / frame_label if ensemble_enabled else target_output
                    )
                    for engine in run_engines:
                        # Each engine docks every ligand itself: a Vinardo rank
                        # is not a rescore of Vina poses, it is its own search.
                        engine_output = (
                            member_output / "engines" / engine if multi_engine else member_output
                        )
                        engine_fingerprint = (
                            cache_identity
                            if engine == scoring_engine
                            else docking_param_fingerprint(
                                num_conformers=num_confs,
                                seed=random_seed,
                                box_params=box_params,
                                exhaustiveness=int(box_params["exhaustiveness"]),
                                engine=engine,
                                tier=tier_name,
                                extra={
                                    "target_name": target_name,
                                    "frame_label": frame_label,
                                    "source_fp": file_content_fingerprint(source_pdb),
                                },
                            )
                        )
                        df_member = virtual_screening(
                            ligand_pdbqt_dir=ligand_pdbqt_dir,
                            receptor_pdbqt=receptor_pdbqt,
                            target_name=target_name,
                            box_params=box_params,
                            output_dir=engine_output,
                            exhaustiveness=box_params["exhaustiveness"],
                            receptor_pdb=str(protonated_pdb if protonated_pdb.exists() else raw_pdb),
                            flex_res_list=flex_res_list if docking_mode != "covalent" else [],
                            allow_flexible_rigid_fallback=allow_flexible_rigid_fallback,
                            needed_ligands=list(flat_ligands.keys()),
                            num_modes=box_params["num_modes"],
                            min_rmsd=dock_cfg.get("min_rmsd", 1.0),
                            energy_range=energy_range,
                            n_cpu=dock_cfg.get("n_cpu"),
                            dock_timeout=dock_cfg.get("dock_timeout_s", 900),
                            seed=random_seed,
                            merge_mode="replace" if ensemble_enabled else merge_mode,
                            run_id=run_id,
                            run_timestamp=run_timestamp,
                            progress_callback=progress_callback,
                            scoring_engine=engine,
                            cnn_scoring=dock_cfg.get("cnn_scoring", "rescore"),
                            cnn_model=dock_cfg.get("cnn_model"),
                            docking_mode=docking_mode,
                            conjugate_paths=conjugate_paths,
                            ligand_meta=ligand_meta,
                            # The prepared-receptor token: verify_covalent_tether compares it
                            # with the BEGIN_RES marker Meeko wrote, which is in that frame.
                            covalent_residue=prepared_covalent_residue,
                            param_fingerprint=engine_fingerprint,
                        )
                        if df_member is not None and not df_member.empty:
                            df_member = df_member.copy()
                            if ensemble_enabled:
                                df_member["ensemble_member"] = frame_label
                                df_member["receptor_pdb"] = str(
                                    protonated_pdb if protonated_pdb.exists() else raw_pdb
                                )
                        engine_member_frames.setdefault(engine, []).append(df_member)

                if target_prep_results:
                    receptor_prep_summary[target_name] = _summarize_receptor_prep(target_prep_results)

                engine_targets: dict[str, pd.DataFrame] = {}
                for engine in run_engines:
                    frames_for_engine = [
                        frame
                        for frame in engine_member_frames.get(engine, [])
                        if frame is not None
                    ]
                    if ensemble_enabled:
                        engine_combined = (
                            pd.concat(frames_for_engine, ignore_index=True)
                            if frames_for_engine
                            else pd.DataFrame()
                        )
                        engine_targets[engine] = collapse_ensemble_screening_results(
                            engine_combined,
                            scoring=ensemble_aggregation,
                            scoring_engine=engine,
                        )
                    else:
                        engine_targets[engine] = (
                            frames_for_engine[0] if frames_for_engine else pd.DataFrame()
                        )

                df_target = engine_targets.get(scoring_engine, pd.DataFrame())
                if (
                    ensemble_enabled
                    and ensemble_aggregation == "best"
                    and df_target is not None
                    and not df_target.empty
                ):
                    # Only the optimistic mode is a caveat worth a run warning;
                    # mean and worst carry their caption in the row's own
                    # ensemble_aggregation column.
                    add_run_warning(
                        f"{target_name}: {ensemble_aggregation_caption(ensemble_aggregation)}"
                    )
                if consensus_settings.enabled:
                    consensus_df = consensus_from_screening_frames(
                        engine_targets,
                        method=consensus_settings.method,
                        missing=consensus_settings.missing,
                    )
                    if df_target is not None and not df_target.empty and not consensus_df.empty:
                        df_target = df_target.merge(consensus_df, on="ligand_name", how="left")
                        contributing = sorted(
                            {
                                engine
                                for engines in consensus_df[CONSENSUS_ENGINES_COLUMN]
                                .dropna()
                                .astype(str)
                                for engine in engines.split(",")
                                if engine
                            }
                        )
                        if len(contributing) < len(run_engines):
                            # Fewer engines produced scores than were asked for:
                            # never let a degraded result pass as a consensus.
                            add_run_warning(
                                f"{target_name}: {describe_consensus(contributing, consensus_settings.method)}"
                            )
                    # The per-engine scores themselves, one row per engine, so a
                    # score is never shown without the function that produced it.
                    per_engine_rows = [
                        frame
                        for frame in engine_targets.values()
                        if frame is not None and not frame.empty
                    ]
                    if per_engine_rows:
                        long_path = target_output / f"{target_name}_consensus_screening.csv"
                        long_path.parent.mkdir(parents=True, exist_ok=True)
                        pd.concat(per_engine_rows, ignore_index=True).to_csv(long_path, index=False)
                if (ensemble_enabled or multi_engine) and df_target is not None and not df_target.empty:
                    csv_path = target_output / f"{target_name}_screening_results.csv"
                    csv_path.parent.mkdir(parents=True, exist_ok=True)
                    df_target.to_csv(csv_path, index=False)

                if enable_plip:
                    run_rows = df_target[df_target["ligand_name"].isin(flat_ligands.keys())]
                    for _, row in run_rows.iterrows():
                        docked_file = row.get("docked_pdbqt", "")
                        if docked_file and Path(docked_file).exists():
                            receptor_pdb_path = str(row.get("receptor_pdb", ""))
                            if not receptor_pdb_path:
                                receptor_pdb_path = str(
                                    protonated_pdb if protonated_pdb.exists() else raw_pdb
                                )
                            plip_attempted += 1
                            # The return value used to be discarded, which is
                            # how "PLIP was allowed" came to be recorded as
                            # "PLIP ran". None means it produced nothing.
                            #
                            # #156: None is not the only way it produces
                            # nothing. ``run_plip_analysis`` returns None only
                            # when the PLIP package is absent; with PLIP
                            # installed it returns the worker's JSON verbatim,
                            # and the worker's own ``except`` hands back a
                            # FAILURE dict ("PLIP_Status": "failed") and exits
                            # 0. Counting that as a profile made
                            # ``plip_profiled`` True for a run whose every pose
                            # errored, suppressed the "unavailable" disclosure
                            # and put "Interaction profiling used PLIP." in a
                            # methods paragraph over zero contacts. Only "ok"
                            # counts, with no default: both impl branches set
                            # the key, so an absent one is a shape nobody has
                            # enumerated, and the safe reading of an
                            # unenumerated shape in a published sentence is
                            # "not profiled". Same test as
                            # ``plip_backfill.py``.
                            plip_result = run_plip_analysis(
                                receptor_pdb_path,
                                docked_file,
                                run_id=run_id,
                                run_timestamp=run_timestamp,
                                merge_mode=merge_mode,
                                target_display_name=target_name,
                                ligand_display_name=str(row["ligand_name"]),
                                max_poses=plip_max_poses,
                                plip_weights=plip_weights,
                            )
                            # ``isinstance`` rather than ``is not None``: the
                            # subprocess path returns ``json.loads`` of the
                            # child's last stdout line, and PLIP and OpenBabel
                            # both write to that stream from C/C++, so a
                            # trailing line that is valid JSON but not an object
                            # (``0``, ``true``) would reach ``.get`` and raise
                            # AttributeError. Neither I nor the overseer could
                            # show that line is reachable, but the cost of being
                            # wrong is asymmetric: this loop runs inside the
                            # per-target ``try`` whose ``except Exception``
                            # logs "Target ... failed", sets ``pipeline_error``
                            # and continues, and PLIP runs before
                            # ``annotate_screening_frame`` and the frame write,
                            # so the raise would discard that target's finished
                            # DOCKING, not merely its profile. Before this
                            # commit a non-dict only inflated a count.
                            if isinstance(plip_result, dict) and (
                                str(plip_result.get("PLIP_Status")) == "ok"
                            ):
                                plip_produced += 1
                # Pose validity: every tier, every row, before the frame is
                # collapsed or written. It runs after PLIP because both read
                # the same pose files, and before the collapse so an enumerant
                # that wins on score still carries its own verdict.
                try:
                    annotate_screening_frame(
                        df_target,
                        smiles_by_ligand=flat_ligands,
                        box_center=primary_box_params.get("center"),
                        box_size=primary_box_params.get("size"),
                        receptor_path=str(
                            protonated_pdb if protonated_pdb.exists() else raw_pdb
                        ),
                        metal_aware=True,
                    )
                except Exception as exc:  # pragma: no cover - defensive
                    logger.warning(
                        "Pose-validity annotation failed for %s: %s", target_name, exc
                    )
                    add_run_warning(
                        f"Pose-validity checks could not run for {target_name}: {exc}. "
                        "Pose_Valid is blank for this target, which means unchecked, "
                        "not valid."
                    )

                if post_dock_enforce_hbond and required_hbond_residues:
                    plip_csv = rel("results", "interaction_profile.csv")
                    plip_df = pd.read_csv(plip_csv) if plip_csv.exists() else pd.DataFrame()
                    hbond_reasons: dict[str, str] = {}
                    df_target, skipped = filter_screening_by_required_hbonds(
                        df_target,
                        target_name=target_name,
                        required_residues=required_hbond_residues,
                        plip_df=plip_df,
                        # 11#9: interaction_profile.csv is cumulative, so the
                        # filter must only read this run's rows.
                        run_id=run_id,
                        reasons=hbond_reasons,
                    )
                    for ligand_name in skipped:
                        reason = hbond_reasons.get(
                            ligand_name,
                            f"missing required H-bond to {', '.join(required_hbond_residues)}",
                        )
                        message = f"{ligand_name} on {target_name}: {reason}"
                        post_dock_hbond_skips.append(message)
                        logger.warning("Post-dock pharmacophore skipped ligand: %s", message)
                        add_run_warning(f"Post-dock pharmacophore filter skipped ligand: {message}")
                    # Drop rejected enumerant PLIP so parent joins cannot pick them (BETA-SCI-011).
                    if skipped and plip_csv.exists():
                        try:
                            plip_alive = pd.read_csv(plip_csv)
                            if not plip_alive.empty and "Ligand" in plip_alive.columns:
                                skip_set = {str(name) for name in skipped}
                                drop_mask = plip_alive["Ligand"].astype(str).isin(skip_set)
                                if "Receptor" in plip_alive.columns:
                                    drop_mask &= plip_alive["Receptor"].astype(str) == str(target_name)
                                plip_alive = plip_alive[~drop_mask]
                                if plip_alive.empty:
                                    plip_csv.unlink(missing_ok=True)
                                else:
                                    plip_alive.to_csv(plip_csv, index=False)
                        except Exception as exc:
                            logger.warning("Could not prune rejected PLIP rows: %s", exc)
                if tautomer_base_map:
                    enumerant_path = run_dir / f"{target_name}_pre_collapse_screening.csv"
                    df_target.to_csv(enumerant_path, index=False)
                    df_target = collapse_tautomer_screening_results(
                        df_target, tautomer_base_map, scoring_engine=scoring_engine
                    )
                else:
                    enumerant_path = run_dir / f"{target_name}_pre_collapse_screening.csv"
                    if not df_target.empty:
                        df_target.to_csv(enumerant_path, index=False)
                df_target = collapse_protonation_screening_results(
                    df_target, scoring_engine=scoring_engine
                )
                if stereo_base_map:
                    df_target = collapse_stereoisomer_screening_results(
                        df_target, stereo_base_map, scoring_engine=scoring_engine
                    )
                if consensus_settings.enabled:
                    # The collapses above dropped enumerant rows, leaving gaps in
                    # a rank that was computed over every variant. Renumber the
                    # survivors without reordering them.
                    df_target = renumber_consensus_rank(df_target)
                # Rewrite campaign CSV after H-bond filter + tautomer/protonation
                # collapse so on-disk matches in-memory winners (BETA-S-001).
                if df_target is not None:
                    csv_path = target_output / f"{target_name}_screening_results.csv"
                    df_target.to_csv(csv_path, index=False)
                # Align ADMET Name with collapsed parents so UI/CSV agree (BETA-SCI-010).
                if (
                    admet_enabled
                    and admet_df is not None
                    and not admet_df.empty
                    and df_target is not None
                    and not df_target.empty
                ):
                    admet_df = rewrite_admet_names_for_winners(
                        admet_df, df_target, target_name=target_name
                    )
                    admet_df.to_csv(admet_csv, index=False)
                screening_results[target_name] = df_target

            except PipelineCancelledError:
                # A cancel is not a per-target failure: swallowing it here let
                # the run continue to RMSD, report and archive, and finalize as
                # failed instead of cancelled (06#1).
                raise
            except Exception as exc:
                logger.error("Target %s failed: %s", target_name, exc)
                pipeline_error = str(exc)
                add_run_warning(f"Target {target_name} failed and was skipped: {exc}")
                continue

        rmsd_results: dict[str, float] = {}
        # Why a reference ligand has no number, keyed as ``rmsd_results`` is.
        # A reference ligand is somebody checking the tool against a pose they
        # already know, so a blank is the one answer they cannot tell from a
        # broken install. ``calculate_docking_rmsd``'s documented ``return
        # None`` paths are not exceptions, so they slipped past the handler
        # below and recorded nothing at all: no warning, no manifest entry, no
        # key.
        #
        # That the paths fire is measured, but NOT on this block: the 58-complex
        # held-out arm of 2026-12-30 drives ``validate_target_redocking``, not
        # the orchestrator, and four of its five complexes with no RMSD record
        # that path's own sentence (the fifth, 1IGJ, returned at the
        # CCD-mismatch gate and never reached the comparison). The defect is
        # shared because the function is; the arm is not evidence about this
        # loop. The wordings live in ``rmsd_verdict`` so the manifest warning,
        # the summary report and the receptor checklist cannot drift apart.
        rmsd_unavailable: dict[str, str] = {}

        def _no_rmsd(target_name: str, ligand_name: str, reason: str) -> None:
            rmsd_unavailable[f"{target_name}_{ligand_name}"] = reason
            add_run_warning(
                rmsd_unavailable_warning(
                    target_name=target_name, ligand_name=ligand_name, reason=reason
                )
            )

        def _is_reference_row(ligand_name: str) -> bool:
            return _is_reference_ligand(ligand_name, ligand_dict)

        for target_name, target_info in receptors_dict.items():
            native_res = target_info.get("native_ligand_resname")
            # .get: an uploaded receptor has no pdb_id, and this runs after all
            # docking, so a KeyError here discarded a finished run (06#4).
            pdb_code = str(target_info.get("pdb_id") or "").strip()
            raw_pdb = rel("proteins", "raw", f"{pdb_code}.pdb") if pdb_code else None
            if raw_pdb is None or not raw_pdb.exists():
                # An uploaded receptor has no proteins/raw file; resolve it the
                # same way docking did, or this target silently gets no RMSD.
                raw_pdb = resolve_custom_receptor_pdb(target_name, target_info)
            df_target = screening_results.get(target_name)
            if df_target is None or df_target.empty:
                continue
            # The reference ligands are found BEFORE the crystal-ligand gate.
            # The gate used to continue out of the target first, so a receptor
            # with no native resname and no structure never discovered that a
            # sanity check had been asked for, and said nothing about it.
            #
            # The names are scanned off the column before any row is built: a
            # screening frame runs to thousands of rows and a target with no
            # reference ligand must not pay an ``iterrows`` to find that out,
            # nor any CCD lookup.
            ligand_names = (
                df_target["ligand_name"].astype(str).tolist()
                if "ligand_name" in df_target.columns
                else []
            )
            if not any(_is_reference_row(name) for name in ligand_names):
                continue
            reference_rows = [
                row
                for _, row in df_target.iterrows()
                if _is_reference_row(str(row.get("ligand_name", "")))
            ]
            if not reference_rows:
                continue
            crystal_ligand_named = bool(native_res)
            crystal_structure_present = raw_pdb is not None and raw_pdb.exists()
            if not crystal_ligand_named or not crystal_structure_present:
                # Both are read off the config and the disk, so the sentence
                # here asserts nothing that was not checked.
                for row in reference_rows:
                    _no_rmsd(
                        target_name,
                        str(row.get("ligand_name", "")),
                        rmsd_unavailable_reason(
                            pose_parsed=None,
                            resname=str(native_res or "") or None,
                            crystal_ligand_named=crystal_ligand_named,
                            crystal_structure_present=crystal_structure_present,
                        ),
                    )
                continue
            # Resolved at most once per target, and only if a reference ligand
            # is actually reached, so a target with none costs no CCD lookup.
            native_template: str | None = None
            native_template_resolved = False
            for row in reference_rows:
                ligand_name = str(row.get("ligand_name", ""))
                docked_file = row.get("docked_pdbqt", "")
                if not docked_file or not Path(docked_file).exists():
                    _no_rmsd(
                        target_name,
                        ligand_name,
                        rmsd_unavailable_reason(
                            pose_parsed=None,
                            resname=str(native_res),
                            pose_present=False,
                        ),
                    )
                else:
                    try:
                        if not native_template_resolved:
                            native_template_resolved = True
                            native_template = _resolve_native_template(
                                raw_pdb, native_res, target_info, ligand_dict
                            )
                        rmsd = calculate_docking_rmsd(str(docked_file), str(raw_pdb), native_res, ref_smiles=native_template, native_chain=target_info.get("native_ligand_chain"), native_resnum=target_info.get("native_ligand_resnum"))
                        if rmsd is not None:
                            rmsd_results[f"{target_name}_{ligand_name}"] = rmsd
                        else:
                            # Not an exception, so it never reached the handler
                            # below. Classified here rather than inside
                            # calculate_docking_rmsd, whose source hash is
                            # recorded in every published accuracy figure
                            # (pose_levers.rmsd_metric_identity) and is
                            # therefore not edited.
                            #
                            # An unresolved template is NOT reported as "no
                            # reference pose": _resolve_native_template also
                            # returns None when the receptor omits the chain or
                            # resnum, without looking anything up, and the
                            # comparison still ran with ref_smiles=None. So the
                            # template is reported as the lookup fact it is.
                            pose_parsed = _recorded_pose_parsed(row)
                            reread_parsed, reread_note = _reread_pose(
                                docked_file, row, flat_ligands
                            )
                            if pose_parsed is None:
                                # Nothing stored (the annotation was skipped or
                                # blew up); the fresh read is then the only
                                # verdict there is.
                                pose_parsed = reread_parsed
                            pose_smiles = (flat_ligands or {}).get(
                                ligand_name
                            ) or row.get("SMILES")
                            if native_template is not None:
                                template_state = "resolved"
                            elif (
                                target_info.get("native_ligand_chain") in (None, "")
                                or target_info.get("native_ligand_resnum") in (None, "")
                            ):
                                template_state = "not_looked_up"
                            else:
                                template_state = "unresolved"
                            _no_rmsd(
                                target_name,
                                ligand_name,
                                rmsd_unavailable_reason(
                                    pose_parsed=pose_parsed,
                                    resname=str(native_res),
                                    pose_check_possible=bool(pose_smiles),
                                    pose_reread_parsed=reread_parsed,
                                    pose_glue_atoms=pose_glue_atom_types(docked_file),
                                    recorded_note=reread_note,
                                    template=template_state,
                                ),
                            )
                    except PipelineCancelledError:
                        raise
                    except Exception as exc:
                        # Not narrowed to re-raise: this loop runs after all
                        # docking and after the per-target CSVs are written, so
                        # raising here would discard a finished run. Surface it
                        # in the manifest warnings instead of the log alone, so
                        # a missing RMSD is visible to whoever reads the run
                        # (06#3).
                        logger.warning(
                            "RMSD failed for %s on %s: %s",
                            ligand_name,
                            target_name,
                            exc,
                            exc_info=True,
                        )
                        # Through _no_rmsd like every other outcome, so the
                        # summary report carries a reason here too and the one
                        # prefix really does find them all. The text still
                        # names the target, the ligand and the exception, as
                        # the 06#3 wording did.
                        _no_rmsd(
                            target_name,
                            ligand_name,
                            f"the RMSD comparison raised {type(exc).__name__}: {exc}",
                        )

        include_ligands = None if report_all else needed_ligands
        run_summary_path = run_dir / "docking_summary_report.txt"
        generate_summary_report(
            screening_results,
            admet_df,
            rmsd_results=rmsd_results,
            rmsd_unavailable=rmsd_unavailable,
            output_path=run_summary_path,
            include_ligands=include_ligands,
            project_name=project_name,
            pre_dock_skips=pre_dock_skips,
            scoring_engine=str(dock_cfg.get("scoring_engine", "vina")),
        )
        shutil.copy2(run_summary_path, rel("results", "docking_summary_report.txt"))

        figures_dir = rel("figures")
        figures_dir.mkdir(parents=True, exist_ok=True)
        for target_name, df in screening_results.items():
            if df is not None and not df.empty:
                try:
                    plot_binding_affinities(
                        df,
                        target_name,
                        output_path=figures_dir / f"{target_name}_affinities.png",
                        scoring_engine=str(dock_cfg.get("scoring_engine", "vina")),
                    )
                except Exception as exc:
                    logger.warning("Affinity plot failed for %s: %s", target_name, exc)

        if enable_plip:
            plip_csv = rel("results", "interaction_profile.csv")
            if plip_csv.exists():
                generate_interaction_heatmap(plip_csv, include_ligands=include_ligands)

        # PLIP passed the tier gate but produced nothing: disclose it on the
        # artefact, not only in a log line that dies with the process. This is
        # the third PLIP disclosure, beside the two tier-refusal ones; it is the
        # one that fires on an ordinary Pro install with no PLIP package, where
        # the methods paragraph previously asserted that profiling had used it.
        # fpocket and P2Rank raise when missing and PoseBusters carries a reason
        # string; PLIP alone degraded silently, and it is the one the paragraph
        # makes a claim about.
        if enable_plip and not plip_produced:
            import importlib.util

            plip_installed = importlib.util.find_spec("plip") is not None
            unavailable = plip_unavailable_warning(
                installed=plip_installed, attempted=plip_attempted
            )
            logger.warning(unavailable)
            add_run_warning(unavailable)

        archived = archive_run_outputs(run_dir)
        run_warnings = consume_run_warnings()
        manifest_status = _manifest_status(screening_results, pipeline_error, flat_ligands)
        update_receptor_prep_sidecar(receptor_prep_summary)
        finalize_run_manifest(
            run_dir,
            config,
            screening_results,
            status=manifest_status,
            started_at=run_started_at,
            ligand_prep=ligand_prep_summary,
            binding_site=binding_site_summary or None,
            error=pipeline_error,
            warnings=run_warnings or None,
            workflow_meta={
                "results_policy": results_policy,
                "merge_mode": merge_mode,
                "report_all": report_all,
                "post_dock_hbond_skips": post_dock_hbond_skips,
                # D7: what the pharmacophore filter actually did, not what the
                # config asked for. The skips list cannot carry this — empty
                # means both "ran and excluded nothing" and "never ran" — and
                # the config snapshot still says the filter was requested, so
                # the methods paragraph had nothing truthful to key off. A run
                # that predates this key, or one that crashed before the
                # manifest, reports the filter as unrecorded rather than done.
                "post_dock_hbond_enforced": bool(
                    post_dock_enforce_hbond and required_hbond_residues
                ),
                # Whether PLIP actually ran, AFTER the tier gate. The methods
                # paragraph's PLIP clause was the last one keyed to the config
                # snapshot -- the request -- so an Academic run whose own
                # manifest warns that no interaction profile was generated still
                # read "Interaction profiling used PLIP." Same reason as the key
                # above: ``effective_enable_plip`` records the refusal nowhere
                # the snapshot can see, and a run that predates this key is
                # reported as unrecorded rather than as either outcome.
                # Whether PLIP PRODUCED a profile, which is what this field has
                # always been documented to mean (``_plip_clause``: "whether PLIP
                # ran") and what the clause emits its claim on. It used to hold
                # ``bool(enable_plip)`` -- the gate's answer -- so on any install
                # without the PLIP package, which is every install that is not
                # the Docker image, the paragraph read "Interaction profiling
                # used PLIP." over a run that profiled nothing. The gate's answer
                # is still recorded, as ``plip_requested`` below.
                "plip_profiled": bool(plip_produced) if enable_plip else False,
                # The request, before the gate, recorded for the same reason
                # ``ligand_prep.policy.tautomers_requested`` is: a caller that
                # asked through ``run_pipeline(enable_plip=True)`` or the API
                # leaves nothing in ``config_snapshot.yaml``, so without this the
                # clause could not tell "the tier refused it" from "nobody asked"
                # and went silent on exactly the run that needed telling.
                "plip_requested": bool(plip_requested),
                "flex_rigid_fallback_warnings": [
                    w for w in (run_warnings or []) if "rigid receptor" in w.lower()
                ],
            },
            archived_files=archived,
            receptor_prep=receptor_prep_summary or None,
            active_ligands=list(flat_ligands.keys()),
        )
        manifest_finalized = True

        receptor_paths = []
        for target_name, target_info in receptors_dict.items():
            custom = resolve_custom_receptor_pdb(target_name, target_info)
            if custom:
                receptor_paths.append(custom)
            raw = rel("proteins", "raw", f"{target_info.get('pdb_id', '')}.pdb")
            if raw.is_file():
                receptor_paths.append(raw)
        if tier_manager.is_feature_enabled(Feature.AUDIT_TRAIL):
            _write_run_audit_or_note_why_not(
                run_dir,
                config,
                receptor_paths=receptor_paths,
                manifest_path=manifest_path,
            )
        _upsert_run_status(
            run_id=run_id,
            project_name=project_name,
            status=manifest_status,
            manifest_path=manifest_path,
        )

        logger.info("Pipeline completed — run archived to %s", run_dir)
        _write_pipeline_outcome(outcome, run_id=run_id, status=manifest_status, error=pipeline_error)
        return screening_results
    except PipelineCancelledError as exc:
        if not manifest_finalized:
            update_receptor_prep_sidecar(receptor_prep_summary)
            finalize_run_manifest(
                run_dir,
                config,
                screening_results,
                status="cancelled",
                started_at=run_started_at,
                ligand_prep=ligand_prep_summary,
                binding_site=binding_site_summary or None,
                error=str(exc),
                warnings=consume_run_warnings() or None,
                receptor_prep=receptor_prep_summary or None,
            )
            manifest_finalized = True
        _upsert_run_status(
            run_id=run_id,
            project_name=project_name,
            status="cancelled",
            manifest_path=manifest_path,
        )
        _write_pipeline_outcome(outcome, run_id=run_id, status="cancelled", error=str(exc))
        try:
            from docking_pro.workflow.run_manager import cleanup_temp_vina_maps

            cleanup_temp_vina_maps()
        except Exception:
            pass
        raise
    except BaseException as exc:
        if not manifest_finalized:
            update_receptor_prep_sidecar(receptor_prep_summary)
            finalize_run_manifest(
                run_dir,
                config,
                screening_results,
                status="failed",
                started_at=run_started_at,
                ligand_prep=ligand_prep_summary,
                binding_site=binding_site_summary or None,
                error=str(exc),
                warnings=consume_run_warnings() or None,
                receptor_prep=receptor_prep_summary or None,
            )
            manifest_finalized = True
        _upsert_run_status(
            run_id=run_id,
            project_name=project_name,
            status="failed",
            manifest_path=manifest_path,
        )
        _write_pipeline_outcome(outcome, run_id=run_id, status="failed", error=str(exc))
        try:
            from docking_pro.workflow.run_manager import cleanup_temp_vina_maps

            cleanup_temp_vina_maps()
        except Exception:
            pass
        raise
    finally:
        if not manifest_finalized:
            manifest_path = run_dir / "manifest.json"
            if manifest_path.is_file():
                try:
                    current = json.loads(manifest_path.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    current = {}
                if current.get("status") == "in_progress":
                    update_receptor_prep_sidecar(receptor_prep_summary)
                    finalize_run_manifest(
                        run_dir,
                        config,
                        screening_results,
                        status="failed",
                        started_at=run_started_at,
                        ligand_prep=ligand_prep_summary,
                        binding_site=binding_site_summary or None,
                        error=pipeline_error or "Run interrupted before completion",
                        warnings=consume_run_warnings() or None,
                        receptor_prep=receptor_prep_summary or None,
                    )
                    _write_pipeline_outcome(
                        outcome,
                        run_id=run_id,
                        status="failed",
                        error=pipeline_error or "Run interrupted before completion",
                    )
                    _upsert_run_status(
                        run_id=run_id,
                        project_name=project_name,
                        status="failed",
                        manifest_path=manifest_path,
                    )


def main() -> None:
    args = parse_arguments()
    start = time.time()
    try:
        if not args.dry_run:
            # CLI full runs previously skipped validate_pipeline_config (OPEN-P4-012).
            # Mirrors the UI, which validates at ui/app.py:1400 and refuses to
            # start when it fails. The REST API does NOT guarantee this: POST
            # /jobs validates only when the request's ``run_validation`` is true
            # (server.py:1461). It defaults to true and both web clients send it
            # explicitly, but a caller may send ``run_validation``/``validate``
            # false and queue a run against a configuration validation rejects
            # (traced 2026-12-23, 06#4). _run_pipeline_locked itself validates
            # only on the dry_run branch, so for that caller nothing validates.
            from docking_pro.pipeline.dry_run import validate_pipeline_config_file

            preflight = validate_pipeline_config_file(args.config, enable_flexible=args.flexible)
            for msg in preflight.messages:
                logger.info("  [OK] %s", msg)
            for err in preflight.errors:
                logger.error("  [ERROR] %s", err)
            if not preflight.ok:
                raise SystemExit(f"Preflight validation failed with {len(preflight.errors)} error(s)")
        # The raw flag, not a pre-resolved one: _run_pipeline_locked applies
        # effective_enable_plip to it with this config's H-bond settings (which
        # a gate here cannot see) and discloses a refusal in the manifest.
        run_pipeline(
            config_path=args.config,
            enable_plip=bool(args.plip),
            dry_run=args.dry_run,
            force_reprotonation=args.force_reprotonation,
            enable_flexible=args.flexible,
            report_all=args.report_all,
            # Set only by the UI parent, which already acquired the lock for
            # this subprocess's pid with this token.
            lock_owner=os.environ.get(LOCK_OWNER_ENV) or None,
        )
    except PipelineLockError as exc:
        logger.error(str(exc))
        raise SystemExit(1) from exc
    logger.info("Total runtime: %.1f minutes", (time.time() - start) / 60)


if __name__ == "__main__":
    main()
