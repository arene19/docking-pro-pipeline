"""Results / Export action routes for the React UI (Prompt 3).

Mounted onto the workspace router. Wraps existing export, PLIP, ADMET,
structure, run-compare, and station-zip helpers without Streamlit.
"""

from __future__ import annotations

import csv
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import APIRouter, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from starlette.background import BackgroundTask
from pydantic import BaseModel

from docking_pro.api.auth import (
    ApiCaller,
    api_rbac_active,
    assert_station_access,
    assert_station_id_required,
)
from docking_pro.api.upload_limits import batch_csv_max_bytes, read_upload_capped
from docking_pro.compliance.audit_trail import sanitize_run_id
from docking_pro.errors import AreneError
from docking_pro.licensing.rbac import Permission, has_permission
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.logging_config import get_logger
from docking_pro.paths import active_station_context, clear_paths_cache, rel
from docking_pro.workspace.manager import station_exists, validate_station_id
from docking_pro.workflow.station_io import station_zip_max_bytes

# 03#9: the SDF route had no cap, so one request could turn a whole screening
# library into RDKit molecules and one joined string in the API process.
_DEFAULT_SDF_POSE_CAP = 5000


def _sdf_pose_cap() -> int:
    raw = os.environ.get("DOCKING_PRO_SDF_MAX_POSES", str(_DEFAULT_SDF_POSE_CAP)).strip()
    try:
        value = int(raw)
    except ValueError:
        return _DEFAULT_SDF_POSE_CAP
    return max(1, value)

logger = get_logger(__name__)

MAX_POSE_LIST = 200
# (pose file, mtime, model, receptor, mtime) -> interactions payload
_INTERACTION_CACHE: dict[tuple[Any, ...], dict[str, Any]] = {}
LARGE_EXPORT_ROW_THRESHOLD = 2000


def _load_master(station_id: str) -> dict[str, Any]:
    from docking_pro.pipeline.config_utils import load_master_config

    return dict(load_master_config(station_id))


def _safe_run_id(run_id: str) -> str:
    try:
        return sanitize_run_id(run_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _optional_safe_run_id(run_id: str | None) -> str | None:
    """Validate an optional run-id query value; blank means "none given".

    Any value that reaches ``rel("runs", run_id, ...)`` must pass through here
    (or ``_safe_run_id``) so ``../<other station>/runs/<id>`` cannot escape.
    """
    if run_id is None or not str(run_id).strip():
        return None
    return _safe_run_id(str(run_id))


def _require_feature(feature: Feature, label: str) -> None:
    if not get_tier_manager().is_feature_enabled(feature):
        # Same gate, same code as the Setup routes: one tier refusal for the
        # whole API, not one per module. The feature stays in the detail.
        raise AreneError("E5003", detail=f"{label} requires Pro tier or higher")


def _station_guard(station_id: str, caller: ApiCaller | None) -> str:
    try:
        station_id = validate_station_id(station_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    assert_station_id_required(caller, station_id)
    assert_station_access(caller, station_id)
    if not station_exists(station_id):
        raise HTTPException(status_code=404, detail="Station not found")
    return station_id


def _require_export_permission(caller: ApiCaller | None) -> None:
    from docking_pro.api.auth import assert_api_caller_can_export

    assert_api_caller_can_export(caller)


def _df_to_records(df: Any, *, limit: int | None = None) -> list[dict[str, Any]]:
    if df is None or getattr(df, "empty", True):
        return []
    import math

    frame = df if limit is None else df.head(limit)
    # Replace NaN / ±inf with None so FastAPI JSON encoding cannot crash.
    clean = frame.where(frame.notna(), None)
    records: list[dict[str, Any]] = []
    for row in clean.to_dict(orient="records"):
        fixed: dict[str, Any] = {}
        for key, value in row.items():
            if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
                fixed[key] = None
            else:
                fixed[key] = value
        records.append(fixed)
    return records


def _read_csv_rows(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        return []
    try:
        with path.open(newline="", encoding="utf-8") as fh:
            return [dict(row) for row in csv.DictReader(fh)]
    except OSError:
        return []


def _normalize_results_scope(view_scope: str, selected_run_id: str | None) -> tuple[str, str | None]:
    scope = (view_scope or "comparable").strip().lower()
    if scope not in {"comparable", "all", "latest", "selected"}:
        raise HTTPException(
            status_code=400,
            detail="view_scope must be comparable|all|latest|selected",
        )
    selected = _optional_safe_run_id(selected_run_id)
    if scope == "selected" and not selected:
        raise HTTPException(status_code=400, detail="selected_run_id required when view_scope=selected")
    return scope, selected


def _frame_records(df: Any) -> list[dict[str, str]]:
    records = _df_to_records(df)
    rows: list[dict[str, str]] = []
    for record in records:
        rows.append({str(key): "" if value is None else str(value) for key, value in record.items()})
    return rows


def _read_profile_frame(filename: str, run_id: str | None) -> tuple[Any, bool]:
    """Return (dataframe or None, from_run_archive).

    A selected or latest run prefers ``runs/<id>/<filename>`` so an older run
    is not replaced by the station-wide profile written by a later job.
    """
    import pandas as pd

    if run_id:
        try:
            safe = _safe_run_id(run_id)
        except HTTPException:
            safe = ""
        archived = rel("runs", safe, filename) if safe else None
        if archived is not None and archived.is_file():
            try:
                return pd.read_csv(archived), True
            except Exception:
                logger.warning("Skipping unreadable archived profile %s", archived)
    station = rel("results", filename)
    if station.is_file():
        try:
            return pd.read_csv(station), False
        except Exception:
            logger.warning("Skipping unreadable profile %s", station)
    return None, False


def _scoped_profile_rows(
    filename: str,
    *,
    scope: str,
    selected_run_id: str | None,
    limit: int,
    offset: int,
) -> tuple[list[dict[str, str]], int]:
    """Profile rows for the same run the hit table is showing."""
    import pandas as pd

    from docking_pro.export.report_export import build_export_dataframe
    from docking_pro.workflow.results_view import (
        latest_run_id,
        load_comparable_ranking_gates,
        unique_frame_run_id,
    )

    export = build_export_dataframe(
        view_scope=scope,
        selected_run_id=selected_run_id,
        collapse_by_parent=False,
        include_all_enumerants=False,
    )
    if scope == "comparable" and export.empty and load_comparable_ranking_gates():
        probe = build_export_dataframe(
            view_scope="all",
            collapse_by_parent=False,
            include_all_enumerants=False,
        )
        if not getattr(probe, "empty", True):
            return [], 0

    run_id: str | None = None
    if scope != "all":
        run_id = unique_frame_run_id(export)
        if run_id is None and scope == "selected":
            run_id = selected_run_id
        elif run_id is None and scope == "latest":
            run_id = latest_run_id()

    frame, from_archive = _read_profile_frame(filename, run_id if scope != "all" else None)
    if frame is None or getattr(frame, "empty", True):
        return [], 0

    if scope == "all":
        scoped = frame
    elif run_id and "run_id" in frame.columns:
        matched = frame[frame["run_id"].astype(str) == str(run_id)]
        scoped = matched if not matched.empty or not from_archive else frame
    elif from_archive:
        scoped = frame
    else:
        scoped = frame.iloc[0:0]

    if scope != "all" and not getattr(export, "empty", True):
        ligands = set()
        if "Ligand_ID" in export.columns:
            ligands = {str(value) for value in export["Ligand_ID"].dropna().astype(str) if str(value).strip()}
        name_col = "Ligand" if "Ligand" in scoped.columns else "Name" if "Name" in scoped.columns else None
        if ligands and name_col is not None and not scoped.empty:
            hit = scoped[scoped[name_col].astype(str).isin(ligands)]
            if not hit.empty:
                scoped = hit

    if not isinstance(scoped, pd.DataFrame):
        return [], 0
    rows = _frame_records(scoped)
    total = len(rows)
    start = max(0, offset)
    end = start + max(1, min(limit, 2000))
    return rows[start:end], total


def _ligand_from_pose_stem(stem: str, target: str) -> str:
    suffix = f"_{target}_docked"
    if stem.endswith(suffix):
        return stem[: -len(suffix)]
    return stem.replace("_docked", "")


def _resolve_pose_file(target: str, ligand: str, run_id: str | None) -> Path | None:
    filename = f"{ligand}_{target}_docked.pdbqt"
    candidates: list[Path] = []
    if run_id:
        try:
            safe = _safe_run_id(run_id)
        except HTTPException:
            safe = ""
        if safe:
            candidates.append(rel("runs", safe, "docked_poses", target, filename))
    candidates.append(rel("results", "docked_poses", target, filename))
    for path in candidates:
        if path.is_file():
            return path
    return None


def _scoped_pose_files(scope: str, selected_run_id: str | None) -> list[tuple[str, Path, str | None]]:
    """(target, pdbqt, run_id) limited to the hit-table scope."""
    if scope == "all":
        root = rel("results", "docked_poses")
        found: list[tuple[str, Path, str | None]] = []
        if root.is_dir():
            for folder in sorted(path for path in root.iterdir() if path.is_dir()):
                for pose in sorted(folder.glob("*_docked.pdbqt")):
                    found.append((folder.name, pose, None))
        return found

    from docking_pro.export.report_export import build_export_dataframe
    from docking_pro.workflow.results_view import load_comparable_ranking_gates

    export = build_export_dataframe(
        view_scope=scope,
        selected_run_id=selected_run_id,
        collapse_by_parent=False,
        include_all_enumerants=False,
    )
    if getattr(export, "empty", True) or "Ligand_ID" not in export.columns:
        if scope == "comparable" and load_comparable_ranking_gates():
            return []
        return []

    found = []
    seen: set[tuple[str, str, str]] = set()
    for record in _df_to_records(export):
        ligand = str(record.get("Ligand_ID") or "").strip()
        target = str(record.get("Target") or "").strip()
        run_id = str(record.get("run_id") or "").strip() or None
        if not ligand or not target:
            continue
        key = (target, ligand, run_id or "")
        if key in seen:
            continue
        seen.add(key)
        path = _resolve_pose_file(target, ligand, run_id)
        if path is None:
            continue
        found.append((target, path, run_id))
    return found


def _pose_pdbqt_path(target: str, stem: str, run_id: str | None) -> Path | None:
    """Exact-name pose lookup: never a prefix glob (``foo`` must not get ``foo_bar``).

    ``stem`` is either a pose file stem (``lig_T_docked``) or a ligand id, whose
    engine output is ``{ligand}_{target}_docked.pdbqt`` (docking_engine/gnina_engine).
    """
    names = [f"{stem}_{target}_docked.pdbqt", f"{stem}.pdbqt"]
    # ``{stem}_docked.pdbqt`` is the legacy per-target name. Skip it when the stem
    # already ends in ``_<target>``: that file is ligand ``stem[:-len(target)-1]``'s
    # current pose, not this ligand's.
    if not stem.endswith("_docked") and not stem.endswith(f"_{target}"):
        names.append(f"{stem}_docked.pdbqt")
    roots: list[Path] = []
    if run_id:
        try:
            safe = _safe_run_id(run_id)
        except HTTPException:
            safe = ""
        if safe:
            roots.append(rel("runs", safe, "docked_poses", target))
    roots.append(rel("results", "docked_poses", target))
    for root in roots:
        for name in names:
            path = root / name
            if path.is_file():
                return path
    return None


def _pdbqt_model_to_pdb_text(pdbqt_path: Path, model_index: int = 0) -> str | None:
    """Convert one MODEL from a PDBQT file to PDB text for viewing."""
    if not pdbqt_path.is_file():
        return None
    lines: list[str] = []
    current_model = -1
    with open(pdbqt_path, encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("MODEL"):
                current_model += 1
                continue
            if line.startswith("ENDMDL"):
                if current_model >= model_index:
                    break
                lines.clear()
                continue
            if current_model == model_index and line.startswith(("ATOM", "HETATM")):
                # Column 77+ is an AutoDock type (A, OA, HD, Cl ...), not an element.
                from docking_pro.viz.pose_interactions import pdbqt_line_to_pdb

                lines.append(pdbqt_line_to_pdb(line))
    return "".join(lines) if lines else None


def _receptor_for_target(target: str) -> tuple[Path | None, str | None]:
    """The receptor PDB the viewer, PLIP and pose exports use for ``target``."""
    from docking_pro.pipeline.receptor_paths import resolve_protonated_receptor

    receptor_path = resolve_protonated_receptor(target)
    if receptor_path is None:
        raw = rel("proteins", "raw")
        receptor_path = next(raw.glob("*.pdb"), None) if raw.is_dir() else None
    if receptor_path is None or not receptor_path.is_file():
        return None, None
    try:
        return receptor_path, receptor_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return receptor_path, None


def _ligand_smiles_hint(station_id: str, ligand: str) -> str | None:
    try:
        entry = (_load_master(station_id).get("ligands") or {}).get(ligand)
    except Exception:
        return None
    if isinstance(entry, dict):
        smiles = entry.get("smiles")
        return str(smiles) if smiles else None
    if isinstance(entry, str):
        return entry or None
    return None


# Run-record fields written by input preparation. Read whatever exists; the
# producer owns the names, so unknown or missing keys are simply skipped.
_RUN_CONTEXT_KEYS = (
    "binding_site_source",
    "binding_site",
    "binding_site_method",
    "grid_source",
    "prep_steps",
    "prep_steps_applied",
    "preparation_steps",
    "prep_warnings",
    "preparation_warnings",
    "validation_warnings",
    "warnings",
)


def _json_safe(value: Any, depth: int = 0) -> Any:
    if depth > 4:
        return str(value)
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple)):
        return [_json_safe(v, depth + 1) for v in list(value)[:200]]
    if isinstance(value, dict):
        return {str(k): _json_safe(v, depth + 1) for k, v in list(value.items())[:200]}
    return str(value)


def _run_context(run_id: str | None, target: str) -> dict[str, Any]:
    """Prep / binding-site notes for ``target`` from ``runs/<id>/manifest.json``."""
    if not run_id:
        return {}
    try:
        safe = sanitize_run_id(run_id)
    except ValueError:
        return {}
    path = rel("runs", safe, "manifest.json")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(manifest, dict):
        return {}
    sources: list[dict[str, Any]] = [manifest]
    for container in ("targets", "receptors", "preparation", "prep", "binding_sites"):
        block = manifest.get(container)
        if isinstance(block, dict):
            sources.append(block)
            per_target = block.get(target)
            if isinstance(per_target, dict):
                sources.append(per_target)
    context: dict[str, Any] = {}
    for source in sources:
        for key in _RUN_CONTEXT_KEYS:
            if key in source and key not in context and source[key] not in (None, "", [], {}):
                context[key] = _json_safe(source[key])
    warnings = context.get("warnings")
    if isinstance(warnings, list):
        # Keep run-level warnings that concern this target (or none in particular).
        context["warnings"] = [
            w for w in warnings if not isinstance(w, str) or "Target " not in w or f"Target {target} " in w
        ]
        if not context["warnings"]:
            context.pop("warnings")
    return context


def _count_pdbqt_models(pdbqt_path: Path) -> int:
    if not pdbqt_path.is_file():
        return 0
    count = 0
    with open(pdbqt_path, encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("MODEL"):
                count += 1
    return max(count, 1)


def _scores_from_run(run_id: str) -> tuple[dict[str, float], str]:
    """Return ``({ligand: best score across targets}, score_column)`` for a run.

    "Best" follows the score column: max for GNINA CNN affinity, min for Vina.
    """
    from docking_pro.shared.score_direction import VINA_SCORE_COLUMN
    from docking_pro.workflow.run_manager import manifest_best_ligand_scores

    safe = _safe_run_id(run_id)
    manifest_path = rel("runs", safe, "manifest.json")
    if not manifest_path.is_file():
        return {}, VINA_SCORE_COLUMN
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}, VINA_SCORE_COLUMN
    return manifest_best_ligand_scores(manifest)


def _run_engine_signature(run_id: str) -> dict[str, str]:
    safe = _safe_run_id(run_id)
    manifest_path = rel("runs", safe, "manifest.json")
    if not manifest_path.is_file():
        return {"scoring_engine": "vina", "cnn_scoring": "", "docking_mode": "standard"}
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"scoring_engine": "vina", "cnn_scoring": "", "docking_mode": "standard"}
    docking_params = ((manifest.get("inputs") or {}).get("docking_params") or {})
    return {
        "scoring_engine": str(docking_params.get("scoring_engine") or "vina"),
        "cnn_scoring": str(docking_params.get("cnn_scoring") or ""),
        "docking_mode": str(docking_params.get("docking_mode") or "standard"),
    }


class PlipBackfillBody(BaseModel):
    regenerate_heatmap: bool = True


class PublicationBody(BaseModel):
    selected_ligands: list[str] | None = None


class ChimeraXBody(BaseModel):
    selected_ligands: list[str] | None = None


class BenchmarkBody(BaseModel):
    mode: str = "demo"  # demo | labeled_csv
    target_name: str | None = None
    run_id: str | None = None
    include_redock: bool = False


def _overview_affinity_assets() -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    figures_dir = rel("figures")
    if figures_dir.is_dir():
        for path in sorted(figures_dir.glob("*_affinities.png")):
            target = path.name.replace("_affinities.png", "")
            out.append(
                {
                    "target": target,
                    "kind": "affinity",
                    "filename": path.name,
                    "url": f"figures/{path.name}",
                }
            )
    return out


def _overview_heatmap_assets() -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    plots_dir = rel("results", "plots")
    if plots_dir.is_dir():
        for path in sorted(plots_dir.glob("*interaction_heatmap*.png")):
            target = path.name.replace("_interaction_heatmap.png", "")
            out.append(
                {
                    "target": target,
                    "kind": "heatmap",
                    "filename": path.name,
                    "url": f"plots/{path.name}",
                }
            )
    return out


def _pdb_quality_rows(receptors: dict[str, Any] | None) -> list[dict[str, Any]]:
    from docking_pro.pipeline.pdb_quality import (
        RESOLUTION_WARNING_THRESHOLD_ANGSTROM,
        get_cached_pdb_quality,
    )

    rows: list[dict[str, Any]] = []
    for target_name in sorted(receptors or {}):
        info = (receptors or {}).get(target_name) or {}
        if not isinstance(info, dict) or info.get("custom_pdb_path"):
            continue
        pdb_id = str(info.get("pdb_id", "")).strip().upper()
        if not pdb_id:
            continue
        metadata = get_cached_pdb_quality(pdb_id)
        if metadata is None:
            continue
        if metadata.is_ensemble_method:
            level = "ensemble"
        elif metadata.resolution_is_coarse:
            level = "coarse"
        elif metadata.resolution_angstrom is not None:
            level = "good"
        else:
            level = "unknown"
        method = metadata.experimental_method or "unknown method"
        if metadata.resolution_angstrom is not None:
            text = f"Resolution: {metadata.resolution_angstrom:.2f} Å ({method})"
            if metadata.r_free is not None:
                text += f" · R-free {metadata.r_free:.3f}"
        else:
            text = f"Resolution: n/a ({method})"
        rows.append(
            {
                "target": target_name,
                "pdb_id": pdb_id,
                "level": level,
                "text": text,
                "resolution_angstrom": metadata.resolution_angstrom,
                "r_free": metadata.r_free,
                "experimental_method": metadata.experimental_method,
                "warning_threshold": RESOLUTION_WARNING_THRESHOLD_ANGSTROM,
            }
        )
    return rows


def _receptor_prep_rows(
    receptor_prep: dict[str, Any] | None,
    receptors_config: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    badges = {
        "meeko": ("good", "Meeko", "Primary toolchain — best atom typing/charges."),
        "adfr": ("warn", "ADFR", "Secondary fallback — atom typing/charges may differ slightly."),
        "openbabel": (
            "caution",
            "OpenBabel",
            "Last-resort fallback — lower-fidelity charges, treat scores with extra caution.",
        ),
    }
    rows: list[dict[str, Any]] = []
    for target_name in sorted(receptor_prep or {}):
        entry = (receptor_prep or {}).get(target_name) or {}
        if not isinstance(entry, dict):
            continue
        tool = str(entry.get("tool", "")).lower()
        level, label, blurb = badges.get(tool, ("unknown", "Unknown", "Prep tool not recorded for this run."))
        heterogens = entry.get("heterogens_stripped") or []
        require_cofactors = bool(((receptors_config or {}).get(target_name) or {}).get("require_cofactors"))
        rows.append(
            {
                "target": target_name,
                "tool": tool or None,
                "level": level,
                "label": label,
                "blurb": blurb,
                "heterogens_stripped": list(heterogens),
                "cofactor_conflict": bool(require_cofactors and heterogens),
            }
        )
    return rows


def register_results_export_routes(router: APIRouter, *, auth_fn) -> None:
    """Attach Prompt-3 Results/Export endpoints to ``router``."""

    @router.get("/stations/{station_id}/results/capabilities")
    def results_capabilities(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        tm = get_tier_manager()
        export_reason: str | None = None
        try:
            _require_export_permission(caller)
        except HTTPException as exc:
            export_reason = str(exc.detail)
        station_zip = tm.is_feature_enabled(Feature.REST_API)
        # Must agree with the gate on POST /stations/import-zip below, or the
        # UI offers a button the server then refuses.
        may_import = station_zip and (
            caller is None
            or not (api_rbac_active() or getattr(caller, "rbac_enforced", False))
            or has_permission(caller.role, Permission.MANAGE_USERS)
        )
        return {
            "station_id": station_id,
            "tier": tm.tier.value if hasattr(tm.tier, "value") else str(tm.tier),
            "permissions": {
                "export": export_reason is None,
                "export_reason": export_reason,
                "station_zip_export": station_zip and export_reason is None,
                "station_zip_import": bool(may_import),
            },
            "features": {
                "admet": tm.is_feature_enabled(Feature.ADMET_DASHBOARD),
                "plip": tm.is_feature_enabled(Feature.PLIP),
                "run_compare": tm.is_feature_enabled(Feature.RUN_COMPARISON),
                "pdf": True,
                "excel": True,
                # Methods download follows the same Pro+ rule as New docking step 5.
                "methods": tm.is_pro_accessible(),
                "station_zip": station_zip,
                "structure_viewer": True,
                "team_workspace": tm.is_feature_enabled(Feature.TEAM_WORKSPACE),
                "gnina": tm.is_feature_enabled(Feature.GNINA),
                "benchmark_pack": tm.is_feature_enabled(Feature.BENCHMARK_PACK),
                "medchem_pack": tm.is_feature_enabled(Feature.MEDCHEM_PACK),
                "publication_figures": tm.is_feature_enabled(Feature.PUBLICATION_FIGURES),
                "chimerax_export": tm.is_feature_enabled(Feature.PUBLICATION_FIGURES),
                "eln_connectors": tm.is_feature_enabled(Feature.ELN_CONNECTORS),
                # Cluster-aware export is Pro+; the scaffold/cluster columns and
                # the diversity summary they feed are on every tier.
                "diversity_export": tm.is_feature_enabled(Feature.DIVERSITY_EXPORT),
            },
            "large_export_row_threshold": LARGE_EXPORT_ROW_THRESHOLD,
        }

    @router.get("/stations/{station_id}/results/overview")
    def results_overview(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        view_scope: str = "comparable",
        selected_run_id: str | None = None,
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_export_permission(caller)
        scope = (view_scope or "comparable").strip().lower()
        if scope not in {"comparable", "all", "latest", "selected"}:
            raise HTTPException(status_code=400, detail="view_scope must be comparable|all|latest|selected")
        if scope == "selected" and not selected_run_id:
            raise HTTPException(status_code=400, detail="selected_run_id required when view_scope=selected")
        # The id is joined into runs/<id>/manifest.json below: refuse "..", separators.
        selected_run_id = _optional_safe_run_id(selected_run_id)
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.shared.matrix_results import build_multi_target_long_table
            from docking_pro.shared.receptor_prep import load_receptor_prep_sidecar

            master = _load_master(station_id)
            receptors = master.get("receptors") or {}
            affinity_assets = _overview_affinity_assets()
            heatmap_assets = _overview_heatmap_assets()
            long_table = build_multi_target_long_table(scope, selected_run_id)
            matrix_rows: list[dict[str, Any]] = []
            matrix_targets: list[str] = []
            if long_table is not None and not getattr(long_table, "empty", True):
                matrix = long_table.pivot(
                    index="Ligand", columns="Target", values="Best_Affinity_kcal_mol"
                ).sort_index()
                matrix_targets = [str(c) for c in matrix.columns]
                for ligand, row in matrix.iterrows():
                    cells: dict[str, float | None] = {}
                    for target in matrix_targets:
                        val = row.get(target)
                        try:
                            f = float(val)
                            cells[target] = f if f == f else None
                        except (TypeError, ValueError):
                            cells[target] = None
                    matrix_rows.append({"ligand": str(ligand), "scores": cells})

            # Scoped affinity series for live bar preview when PNGs are campaign-wide
            scoped_series: dict[str, list[dict[str, Any]]] = {}
            scoped_series_meta: dict[str, dict[str, Any]] = {}
            if scope != "all":
                import glob as _glob

                import pandas as pd

                from docking_pro.workflow.results_view import filter_dataframe_by_scope

                pattern = rel("results", "docked_poses", "*", "*_screening_results.csv")
                for csv_path in _glob.glob(str(pattern)):
                    target = Path(csv_path).parent.name
                    try:
                        df = pd.read_csv(csv_path)
                    except Exception:
                        continue
                    df = filter_dataframe_by_scope(df, scope, selected_run_id)
                    if df.empty or "ligand_name" not in df.columns:
                        continue
                    from docking_pro.shared.score_direction import (
                        higher_is_better,
                        primary_score_column,
                        score_label,
                        sort_best_first,
                    )

                    engine = ""
                    if "scoring_engine" in df.columns and df["scoring_engine"].notna().any():
                        engine = str(df["scoring_engine"].dropna().astype(str).iloc[0]).lower()
                    score_col = primary_score_column(df, engine)
                    if not score_col:
                        continue
                    # Sort best-first *before* dropping duplicate ligands, so each
                    # ligand keeps its best row (CNN affinity: highest wins).
                    chart = sort_best_first(
                        df[["ligand_name", score_col]].dropna(), score_column=score_col
                    ).drop_duplicates(subset="ligand_name", keep="first")
                    scoped_series[target] = [
                        {"ligand": str(r.ligand_name), "score": float(getattr(r, score_col))}
                        for r in chart.itertuples(index=False)
                    ]
                    scoped_series_meta[target] = {
                        "score_column": score_col,
                        "score_label": score_label(score_col),
                        "higher_is_better": higher_is_better(score_col),
                    }

            from docking_pro.workflow.results_view import latest_run_id, ranking_gate_reasons

            run_id = selected_run_id or latest_run_id()
            manifest: dict[str, Any] = {}
            if run_id:
                manifest_path = rel("runs", str(run_id), "manifest.json")
                if manifest_path.is_file():
                    try:
                        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                    except (OSError, json.JSONDecodeError):
                        manifest = {}
            inputs = manifest.get("inputs") if isinstance(manifest.get("inputs"), dict) else {}
            dock_params = inputs.get("docking_params") if isinstance(inputs.get("docking_params"), dict) else {}
            # The run's own record of what it did. ``finalize_run_manifest`` writes
            # it at top level; ``inputs`` holds what the run was *given*, and the
            # two differ exactly when a tier gate refused something that was asked
            # for. ``used_features`` answers "what did this run actually use", so
            # it reads the record. Reading ``inputs.workflow.run_enable_plip``
            # here -- the request -- was wrong twice over: nothing has ever
            # written ``inputs.workflow``, so the field read ``false`` for every
            # run ever made including the Pro runs that did profile; and had the
            # key existed, keying off the request would have reported PLIP for an
            # Academic run that was refused it, which is the defect #142 fixed in
            # the methods paragraph.
            run_record = manifest.get("workflow") if isinstance(manifest.get("workflow"), dict) else {}
            prep_rows = _receptor_prep_rows(
                load_receptor_prep_sidecar(),
                receptors if isinstance(receptors, dict) else {},
            )
            modes = []
            if any(str(row.get("docking_mode_used") or "").upper() == "FLEX" for row in (long_table.to_dict("records") if hasattr(long_table, "to_dict") else [])):
                modes.append("FLEX")
            used_features = {
                "run_id": run_id,
                "scoring_engine": dock_params.get("scoring_engine") or manifest.get("scoring_engine") or "vina",
                # True/False from the run's post-gate record; None for a manifest
                # written before ``plip_profiled`` existed, where neither answer
                # is true. A bool cannot say "unrecorded", and saying ``false``
                # for a run that may well have profiled is how this field came to
                # be wrong in the first place.
                "plip_enabled": (
                    None
                    if run_record.get("plip_profiled") is None
                    else bool(run_record.get("plip_profiled"))
                ),
                "receptor_prep_tools": [row.get("tool") for row in prep_rows if isinstance(row, dict)],
                "docking_modes": modes or ["RIGID"],
                "ranking_gate_reasons": ranking_gate_reasons(manifest=manifest, config={"receptors": receptors}),
            }
            return {
                "station_id": station_id,
                "view_scope": scope,
                "selected_run_id": selected_run_id,
                "affinity_assets": affinity_assets,
                "heatmap_assets": heatmap_assets,
                "scoped_affinity_series": scoped_series,
                "scoped_affinity_series_meta": scoped_series_meta,
                "matrix": {"targets": matrix_targets, "rows": matrix_rows},
                "pdb_quality": _pdb_quality_rows(receptors if isinstance(receptors, dict) else {}),
                "receptor_prep": prep_rows,
                "used_features": used_features,
            }

    @router.get("/stations/{station_id}/results/assets/{kind}/{filename}")
    def results_asset(
        station_id: str,
        kind: str,
        filename: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        safe_name = Path(filename).name
        if safe_name != filename or ".." in filename:
            raise HTTPException(status_code=400, detail="Invalid filename")
        kind_norm = (kind or "").strip().lower()
        with active_station_context(station_id):
            clear_paths_cache()
            if kind_norm == "figures":
                path = rel("figures", safe_name)
            elif kind_norm == "plots":
                path = rel("results", "plots", safe_name)
            elif kind_norm == "publication":
                path = rel("figures", "publication", safe_name)
            else:
                raise HTTPException(status_code=400, detail="kind must be figures|plots|publication")
            if not path.is_file():
                raise HTTPException(status_code=404, detail="Asset not found")
            media = "image/png" if path.suffix.lower() == ".png" else "application/octet-stream"
            return FileResponse(path, media_type=media, filename=safe_name)

    @router.get("/stations/{station_id}/results/publication-figures/plan")
    def publication_figures_plan(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_feature(Feature.PUBLICATION_FIGURES, "Publication figures")
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.viz.publication_plots import plan_publication_figures

            items = plan_publication_figures()
            return {
                "ok": True,
                "items": items,
                "ready_count": sum(1 for item in items if item.get("ready")),
            }

    @router.post("/stations/{station_id}/results/publication-figures")
    def publication_figures(
        station_id: str,
        body: PublicationBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_feature(Feature.PUBLICATION_FIGURES, "Publication figures")
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.viz.publication_plots import (
                generate_publication_figures,
                plan_publication_figures,
            )

            selected = set(body.selected_ligands or [])
            try:
                out_dir = generate_publication_figures(
                    config_path=rel("config.yaml"),
                    selected_ligands=selected or None,
                )
            except Exception as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            files = sorted(p.name for p in Path(out_dir).glob("*") if p.is_file())
            plan = plan_publication_figures(selected or None)
            ready = [str(item["title"]) for item in plan if item.get("ready")]
            skipped = [
                f"{item['title']} ({item['reason']})" for item in plan if not item.get("ready")
            ]
            caption_parts = []
            if files:
                caption_parts.append(
                    f"Wrote {len(files)} file(s)"
                    + (f": {', '.join(ready)}" if ready else "")
                    + "."
                )
            else:
                caption_parts.append("No figures were ready from the current results.")
            if skipped:
                caption_parts.append("Skipped: " + "; ".join(skipped) + ".")
            caption_parts.append(
                "CNN scores rank ligands within one protein only; they are not measured Kd values."
            )
            return {
                "ok": True,
                "output_dir": str(out_dir),
                "files": files,
                "plan": plan,
                "caption": " ".join(caption_parts),
            }

    @router.post("/stations/{station_id}/results/chimerax-export")
    def chimerax_export(
        station_id: str,
        body: ChimeraXBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        # Same tier as the rest of the post-docking analysis suite (publication figures).
        _require_feature(Feature.PUBLICATION_FIGURES, "ChimeraX export")
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.viz.chimerax_export import export_chimerax_visualizations

            selected = set(body.selected_ligands or [])
            try:
                success, total = export_chimerax_visualizations(
                    config_path=rel("config.yaml"),
                    selected_ligands=selected or None,
                )
            except Exception as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            vis_dir = rel("results", "visualizations")
            return {
                "ok": True,
                "success": success,
                "total": total,
                "output_dir": str(vis_dir),
                "caption": (
                    "Open each *_load.cxc in UCSF ChimeraX. Headless PNG rendering requires "
                    "ChimeraX on the host — inside Docker only scripts and PDB/PDBQT files are written."
                ),
            }

    @router.get("/stations/{station_id}/results/publication-assets")
    def publication_assets(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        with active_station_context(station_id):
            clear_paths_cache()
            pub_dir = rel("figures", "publication")
            files = sorted(p.name for p in pub_dir.glob("*") if p.is_file()) if pub_dir.is_dir() else []
            vis_dir = rel("results", "visualizations")
            cxc_count = 0
            if vis_dir.is_dir():
                cxc_count = sum(1 for _ in vis_dir.rglob("*.cxc"))
            return {
                "publication_files": files,
                "chimerax_script_count": cxc_count,
                "visualizations_dir": str(vis_dir) if vis_dir.is_dir() else None,
            }

    @router.post("/stations/{station_id}/results/benchmark")
    async def results_benchmark(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        mode: str = Form(default="demo"),
        target_name: str | None = Form(default=None),
        run_id: str | None = Form(default=None),
        include_redock: bool = Form(default=False),
        file: UploadFile | None = File(default=None),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_feature(Feature.BENCHMARK_PACK, "Benchmark / enrichment pack")
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.benchmark.export import report_to_markdown, report_to_pdf_bytes
            from docking_pro.benchmark.pipeline import (
                attach_redock,
                build_benchmark_report,
                build_demo_benchmark_report,
            )

            mode_norm = (mode or "demo").strip().lower()
            try:
                if mode_norm == "demo":
                    report = build_demo_benchmark_report(
                        target_name=target_name if include_redock else None,
                        attach_redock_summary=bool(include_redock and target_name),
                    )
                    if run_id and not report.run_id:
                        report.run_id = run_id
                else:
                    if file is None:
                        raise HTTPException(status_code=400, detail="Labeled CSV required")
                    import io

                    import pandas as pd

                    raw = await read_upload_capped(
                        file, max_bytes=batch_csv_max_bytes(), label="Benchmark labels CSV"
                    )
                    labels_df = pd.read_csv(io.BytesIO(raw))
                    report = build_benchmark_report(
                        labels_df,
                        source="labeled_csv",
                        is_demo=False,
                        target_name=target_name,
                        run_id=run_id,
                    )
                    if include_redock and target_name:
                        attach_redock(report, target_name)
            except HTTPException:
                raise
            except PermissionError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
            except Exception as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

            import base64

            return {
                "report": report.to_dict() if hasattr(report, "to_dict") else report.__dict__,
                "markdown_b64": base64.b64encode(report_to_markdown(report).encode("utf-8")).decode("ascii"),
                "pdf_b64": base64.b64encode(report_to_pdf_bytes(report)).decode("ascii"),
            }

    @router.post("/stations/{station_id}/results/vs-metrics")
    async def results_vs_metrics(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        file: UploadFile = File(...),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        import io

        import pandas as pd

        from docking_pro.shared.vs_metrics import compute_vs_metrics_from_frame

        raw = await read_upload_capped(
            file, max_bytes=batch_csv_max_bytes(), label="Benchmark labels CSV"
        )
        if not raw:
            raise HTTPException(status_code=400, detail="Empty CSV")
        try:
            labels_df = pd.read_csv(io.BytesIO(raw))
            metrics = compute_vs_metrics_from_frame(labels_df)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"roc_auc": metrics["roc_auc"], "ef_1pct": metrics["ef_1pct"]}

    @router.get("/stations/{station_id}/results/vs-metrics/template")
    def vs_metrics_template(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        view_scope: str = "comparable",
        selected_run_id: str | None = None,
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        scope = (view_scope or "all").strip().lower()
        selected_run_id = _optional_safe_run_id(selected_run_id)
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.export.report_export import build_export_dataframe
            from docking_pro.shared.vs_metrics import scores_df_to_vs_template

            df = build_export_dataframe(
                view_scope=scope,
                selected_run_id=selected_run_id,
                collapse_by_parent=True,
                include_all_enumerants=False,
            )
            template = scores_df_to_vs_template(df)
            csv_text = template.to_csv(index=False)
            return Response(
                content=csv_text.encode("utf-8"),
                media_type="text/csv",
                headers={
                    "Content-Disposition": f'attachment; filename="{station_id}_vs_metrics_template.csv"'
                },
            )

    @router.get("/stations/{station_id}/results/export")
    def results_export_table(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        view_scope: str = "comparable",
        selected_run_id: str | None = None,
        collapse_by_parent: bool = True,
        include_all_enumerants: bool = False,
        limit: int = 500,
        offset: int = 0,
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_export_permission(caller)
        scope = (view_scope or "all").strip().lower()
        if scope not in {"comparable", "all", "latest", "selected"}:
            raise HTTPException(status_code=400, detail="view_scope must be comparable|all|latest|selected")
        if scope == "selected" and not selected_run_id:
            raise HTTPException(status_code=400, detail="Choose a run to export.")
        selected_run_id = _optional_safe_run_id(selected_run_id)
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.export.report_export import build_export_dataframe
            from docking_pro.workflow.results_view import (
                filter_dataframe_by_scope,
                latest_run_id,
                load_comparable_ranking_gates,
                unique_frame_run_id,
            )

            try:
                df = build_export_dataframe(
                    view_scope=scope,
                    selected_run_id=selected_run_id,
                    collapse_by_parent=collapse_by_parent,
                    include_all_enumerants=include_all_enumerants,
                )
            except Exception as exc:
                logger.exception("build_export_dataframe failed")
                raise HTTPException(status_code=500, detail=str(exc)) from exc
            total = int(len(df))
            gate_reasons: list[str] = []
            scoped_run_id = unique_frame_run_id(df)
            if scope == "comparable":
                gates = load_comparable_ranking_gates()
                if gates and df.empty:
                    try:
                        probe = build_export_dataframe(
                            view_scope="all",
                            collapse_by_parent=collapse_by_parent,
                            include_all_enumerants=include_all_enumerants,
                        )
                    except Exception:
                        probe = None
                    if probe is not None and not getattr(probe, "empty", True):
                        gate_reasons = list(gates)
                        from docking_pro.export.report_export import _load_screening_results

                        screening = _load_screening_results(include_all_enumerants=include_all_enumerants)
                        comparable = filter_dataframe_by_scope(
                            screening,
                            "comparable",
                            selected_run_id,
                            ranking_gates=[],
                        )
                        scoped_run_id = unique_frame_run_id(comparable) or latest_run_id()
            if scoped_run_id is None and scope == "selected":
                scoped_run_id = selected_run_id
            elif scoped_run_id is None and scope == "latest":
                scoped_run_id = latest_run_id()
            start = max(0, offset)
            end = start + max(1, min(limit, 5000))
            page = df.iloc[start:end] if total else df
            return {
                "station_id": station_id,
                "view_scope": scope,
                "selected_run_id": selected_run_id,
                "scoped_run_id": scoped_run_id,
                "ranking_gate_reasons": gate_reasons,
                "total": total,
                "offset": start,
                "limit": end - start,
                "columns": list(df.columns) if total else [],
                "rows": _df_to_records(page),
            }

    @router.get("/stations/{station_id}/results/plip")
    def results_plip(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        limit: int = 500,
        offset: int = 0,
        view_scope: str = "comparable",
        selected_run_id: str | None = None,
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        scope, selected_run_id = _normalize_results_scope(view_scope, selected_run_id)
        with active_station_context(station_id):
            clear_paths_cache()
            rows, total = _scoped_profile_rows(
                "interaction_profile.csv",
                scope=scope,
                selected_run_id=selected_run_id,
                limit=limit,
                offset=offset,
            )
            return {
                "station_id": station_id,
                "view_scope": scope,
                "selected_run_id": selected_run_id,
                "total": total,
                "offset": max(0, offset),
                "limit": max(1, min(limit, 2000)),
                "rows": rows,
                "plip_enabled": get_tier_manager().is_feature_enabled(Feature.PLIP),
            }

    @router.get("/stations/{station_id}/results/admet")
    def results_admet(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        limit: int = 500,
        offset: int = 0,
        view_scope: str = "comparable",
        selected_run_id: str | None = None,
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_feature(Feature.ADMET_DASHBOARD, "ADMET dashboard")
        scope, selected_run_id = _normalize_results_scope(view_scope, selected_run_id)
        with active_station_context(station_id):
            clear_paths_cache()
            rows, total = _scoped_profile_rows(
                "admet_profile.csv",
                scope=scope,
                selected_run_id=selected_run_id,
                limit=limit,
                offset=offset,
            )
            return {
                "station_id": station_id,
                "view_scope": scope,
                "selected_run_id": selected_run_id,
                "total": total,
                "offset": max(0, offset),
                "limit": max(1, min(limit, 2000)),
                "rows": rows,
            }

    @router.post("/stations/{station_id}/plip/backfill")
    def plip_backfill(
        station_id: str,
        body: PlipBackfillBody,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_feature(Feature.PLIP, "PLIP analysis")
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.pipeline.plip_backfill import backfill_missing_plip

            try:
                filled = backfill_missing_plip(regenerate_heatmap=body.regenerate_heatmap)
            except PermissionError as exc:
                raise HTTPException(status_code=403, detail=str(exc)) from exc
            except Exception as exc:
                logger.exception("PLIP backfill failed")
                raise HTTPException(status_code=500, detail=str(exc)) from exc
            return {"station_id": station_id, "filled": filled, "count": len(filled)}

    @router.get("/stations/{station_id}/poses")
    def list_pose_targets(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        view_scope: str = "comparable",
        selected_run_id: str | None = None,
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_export_permission(caller)
        scope, selected_run_id = _normalize_results_scope(view_scope, selected_run_id)
        with active_station_context(station_id):
            clear_paths_cache()
            grouped: dict[str, list[tuple[Path, str | None]]] = {}
            order: list[str] = []
            for target, path, run_id in _scoped_pose_files(scope, selected_run_id):
                if target not in grouped:
                    order.append(target)
                    grouped[target] = []
                grouped[target].append((path, run_id))
            targets: list[dict[str, Any]] = []
            for target in order:
                poses = grouped[target]
                targets.append(
                    {
                        "target": target,
                        "pose_count": len(poses),
                        "poses": [
                            {
                                "stem": path.stem,
                                "ligand": _ligand_from_pose_stem(path.stem, target),
                                "model_count": _count_pdbqt_models(path),
                                "run_id": run_id,
                            }
                            for path, run_id in poses[:MAX_POSE_LIST]
                        ],
                        "truncated": len(poses) > MAX_POSE_LIST,
                    }
                )
            return {
                "station_id": station_id,
                "view_scope": scope,
                "selected_run_id": selected_run_id,
                "targets": targets,
            }

    @router.get("/stations/{station_id}/poses/{target}/{stem}/pdb")
    def pose_pdb(
        station_id: str,
        target: str,
        stem: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        model: int = 0,
        include_receptor: bool = False,
        run_id: str | None = None,
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_export_permission(caller)
        safe_target = Path(target).name
        safe_stem = Path(stem).name
        with active_station_context(station_id):
            clear_paths_cache()
            pose_path = _pose_pdbqt_path(safe_target, safe_stem, (run_id or "").strip() or None)
            if pose_path is None:
                raise HTTPException(status_code=404, detail="Pose not found")
            ligand_pdb = _pdbqt_model_to_pdb_text(pose_path, model_index=max(0, model))
            if not ligand_pdb:
                raise HTTPException(status_code=400, detail="Could not convert pose to PDB")
            receptor_pdb = None
            receptor_path = None
            pocket: list[dict[str, Any]] = []
            ligand_center = None
            from docking_pro.viz import pose_interactions as pose_tools

            try:
                text = pose_path.read_text(encoding="utf-8", errors="replace")
                models = pose_tools.split_pdbqt_models(text)
                model_lines = models[max(0, min(model, len(models) - 1))] if models else []
                pose_scores = pose_tools.model_scores(model_lines)
                lig_atoms = pose_tools.parse_receptor_pdb(ligand_pdb)
                lig_xyz = np.array([a.xyz for a in lig_atoms if a.element != "H"], dtype=float).reshape(-1, 3)
                if lig_xyz.size:
                    ligand_center = [round(float(v), 3) for v in lig_xyz.mean(axis=0)]
            except OSError:
                pose_scores = {}
                lig_xyz = np.zeros((0, 3))
            if include_receptor:
                receptor_path, receptor_pdb = _receptor_for_target(safe_target)
                if receptor_pdb and lig_xyz.size:
                    pocket = pose_tools.pocket_residues(pose_tools.parse_receptor_pdb(receptor_pdb), lig_xyz)
            # Grid box from master config when available
            box_center = None
            box_size = None
            try:
                master = _load_master(station_id)
                entry = (master.get("receptors") or {}).get(safe_target) or {}
                if isinstance(entry, dict):
                    center = entry.get("force_center") or entry.get("center")
                    size = entry.get("force_size") or entry.get("size")
                    if isinstance(center, (list, tuple)) and len(center) == 3:
                        box_center = [float(c) for c in center]
                    if isinstance(size, (list, tuple)) and len(size) == 3:
                        box_size = [float(s) for s in size]
            except Exception:
                pass
            return {
                "station_id": station_id,
                "target": safe_target,
                "stem": pose_path.stem,
                "model": model,
                "model_count": _count_pdbqt_models(pose_path),
                "ligand_pdb": ligand_pdb,
                "receptor_pdb": receptor_pdb,
                "receptor_path": str(receptor_path) if receptor_path else None,
                "box_center": box_center,
                "box_size": box_size,
                "ligand_center": ligand_center,
                "pocket_residues": pocket,
                "pocket_cutoff_a": pose_tools.POCKET_CUTOFF,
                "scores": pose_scores,
                "run_context": _run_context(run_id, safe_target),
            }

    @router.get("/stations/{station_id}/poses/{target}/{stem}/pdbqt")
    def pose_pdbqt_download(
        station_id: str,
        target: str,
        stem: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        run_id: str | None = None,
    ):
        """Download docked pose PDBQT (ligand detail drawer).

        Exact file names only, looked up in ``runs/<run_id>/docked_poses`` first
        when the row's run is given. There is no prefix fallback: a ligand
        without its own pose gets 404, not a longer-named ligand's pose.
        """
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_export_permission(caller)
        safe_target = Path(target).name
        safe_stem = Path(stem).name
        safe_run = _optional_safe_run_id(run_id)
        with active_station_context(station_id):
            clear_paths_cache()
            pose_path = _pose_pdbqt_path(safe_target, safe_stem, safe_run)
            if pose_path is None:
                raise HTTPException(status_code=404, detail="Pose PDBQT not found")
            return FileResponse(
                path=str(pose_path),
                media_type="chemical/x-pdbqt",
                filename=pose_path.name,
            )

    @router.get("/stations/{station_id}/poses/{target}/{stem}/interactions")
    def pose_interactions(
        station_id: str,
        target: str,
        stem: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        model: int = 0,
        run_id: str | None = None,
    ):
        """Per-pose contacts and 2D layout for the interaction diagram."""
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_export_permission(caller)
        safe_target = Path(target).name
        safe_stem = Path(stem).name
        with active_station_context(station_id):
            clear_paths_cache()
            pose_path = _pose_pdbqt_path(safe_target, safe_stem, (run_id or "").strip() or None)
            if pose_path is None:
                raise HTTPException(status_code=404, detail="Pose not found")
            receptor_path, receptor_text = _receptor_for_target(safe_target)
            ligand = _ligand_from_pose_stem(pose_path.stem, safe_target)
            key = (
                str(pose_path),
                pose_path.stat().st_mtime_ns,
                max(0, model),
                str(receptor_path),
                receptor_path.stat().st_mtime_ns if receptor_path else 0,
            )
            cached = _INTERACTION_CACHE.get(key)
            if cached is not None:
                return cached
            from docking_pro.viz import pose_interactions as pose_tools

            pose = pose_tools.load_pose(pose_path, max(0, model), _ligand_smiles_hint(station_id, ligand))
            if pose is None:
                raise HTTPException(status_code=422, detail="This pose could not be read from its PDBQT file.")
            warnings = list(pose.warnings)
            interactions: list[dict[str, Any]] = []
            engine = "none"
            if receptor_text is None:
                warnings.append(
                    f"No receptor structure was found for target {safe_target}, so contacts cannot be computed."
                )
            else:
                engine, interactions, more = pose_tools.detect_interactions(receptor_text, pose)
                warnings.extend(more)
            try:
                layout = pose_tools.ligand_2d(pose.mol)
            except Exception as exc:
                logger.warning("2D layout failed for %s: %s", pose_path, exc)
                raise HTTPException(status_code=422, detail=f"2D depiction failed: {exc}") from exc
            result = {
                "station_id": station_id,
                "target": safe_target,
                "stem": pose_path.stem,
                "ligand": ligand,
                "model": pose.model_index,
                "model_count": pose.model_count,
                "scores": pose.scores,
                "engine": engine,
                "bond_source": pose.bond_source,
                "ligand_2d": layout,
                "interactions": interactions,
                "receptor_path": str(receptor_path) if receptor_path else None,
                "warnings": warnings,
            }
            if len(_INTERACTION_CACHE) >= 256:
                _INTERACTION_CACHE.pop(next(iter(_INTERACTION_CACHE)))
            _INTERACTION_CACHE[key] = result
            return result

    def _select_export_poses(
        station_id: str,
        *,
        view_scope: str,
        selected_run_id: str | None,
        target: str | None,
        stem: str | None,
        models: str | None,
        run_id: str | None,
        top_n: int,
        poses_per_ligand: int,
    ) -> tuple[list[dict[str, Any]], list[str]]:
        """Poses to export: one explicit pose (stem) or the top-ranked ligands of a scope."""
        notes: list[str] = []
        poses_per_ligand = max(1, min(int(poses_per_ligand or 1), 50))
        if stem:
            if not target:
                raise HTTPException(status_code=400, detail="target is required with stem.")
            safe_target = Path(target).name
            path = _pose_pdbqt_path(safe_target, Path(stem).name, (run_id or "").strip() or None)
            if path is None:
                raise HTTPException(status_code=404, detail="Pose not found")
            wanted: list[int] | None = None
            if models:
                try:
                    wanted = sorted({max(0, int(m)) for m in models.split(",") if m.strip()})
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail="models must be comma-separated pose numbers") from exc
            return (
                [
                    {
                        "target": safe_target,
                        "path": path,
                        "run_id": (run_id or "").strip() or None,
                        "ligand": _ligand_from_pose_stem(path.stem, safe_target),
                        "models": wanted,
                        "row": {},
                    }
                ],
                notes,
            )
        scope, selected = _normalize_results_scope(view_scope, selected_run_id)
        from docking_pro.export.report_export import build_export_dataframe

        frame = build_export_dataframe(view_scope=scope, selected_run_id=selected)
        records = _df_to_records(frame)
        picked: list[dict[str, Any]] = []
        seen: set[tuple[str, str, str]] = set()
        missing = 0
        for record in records:
            ligand = str(record.get("Ligand_ID") or "").strip()
            row_target = str(record.get("Target") or "").strip()
            row_run = str(record.get("run_id") or "").strip() or selected
            if not ligand or not row_target or (target and row_target != Path(target).name):
                continue
            key = (row_target, ligand, row_run or "")
            if key in seen:
                continue
            seen.add(key)
            path = _resolve_pose_file(row_target, ligand, row_run)
            if path is None:
                missing += 1
                continue
            picked.append(
                {
                    "target": row_target,
                    "path": path,
                    "run_id": row_run,
                    "ligand": ligand,
                    "models": list(range(poses_per_ligand)),
                    "row": record,
                }
            )
            if top_n and len(picked) >= top_n:
                break
        if missing:
            notes.append(f"{missing} ranked ligand(s) have no pose file on disk and were left out.")
        return picked, notes

    def _empty_export(reason: str, media_type: str) -> Response:
        return Response(
            content=b"",
            media_type=media_type,
            headers={
                "X-Arene-Export-Empty": "1",
                "X-Arene-Export-Empty-Reason": reason.encode("ascii", "replace").decode("ascii"),
            },
        )

    def _pose_records(station_id: str, selection: list[dict[str, Any]]) -> tuple[list[tuple[Any, dict[str, Any], str]], list[str]]:
        """(PoseMol, properties, label) for every selected pose model; plus skip reasons."""
        from docking_pro.viz import pose_interactions as pose_tools

        out: list[tuple[Any, dict[str, Any], str]] = []
        skipped: list[str] = []
        for item in selection:
            hint = _ligand_smiles_hint(station_id, item["ligand"])
            first = pose_tools.load_pose(item["path"], 0, hint)
            if first is None:
                skipped.append(f"{item['ligand']}: pose file could not be read")
                continue
            models = item["models"] if item["models"] is not None else list(range(first.model_count))
            for model_index in models:
                if model_index >= first.model_count:
                    continue
                pose = first if model_index == 0 else pose_tools.load_pose(item["path"], model_index, hint)
                if pose is None:
                    skipped.append(f"{item['ligand']} pose {model_index + 1}: could not be read")
                    continue
                props: dict[str, Any] = {
                    "Ligand_ID": item["ligand"],
                    "Target": item["target"],
                    "Run_ID": item["run_id"] or "",
                    "Pose_Rank": model_index + 1,
                    "Pose_Count": pose.model_count,
                }
                if "vina_kcal_mol" in pose.scores:
                    props["Pose_Vina_Score_kcal_mol"] = pose.scores["vina_kcal_mol"]
                if "minimized_affinity_kcal_mol" in pose.scores:
                    props["Pose_Minimized_Affinity_kcal_mol"] = pose.scores["minimized_affinity_kcal_mol"]
                if "cnn_score" in pose.scores:
                    props["Pose_CNN_Score"] = pose.scores["cnn_score"]
                if "cnn_affinity" in pose.scores:
                    props["Pose_CNN_Affinity"] = pose.scores["cnn_affinity"]
                props["Bond_Orders_From"] = pose.bond_source
                for col, value in (item["row"] or {}).items():
                    if col in {"Ligand_ID", "Target", "run_id"}:
                        continue
                    props[f"Table_{col}"] = value
                label = f"{item['ligand']}_{item['target']}_pose{model_index + 1}"
                out.append((pose, props, label))
        return out, skipped

    def _pose_export_headers(response: Response, notes: list[str], skipped: list[str]) -> Response:
        parts = list(notes)
        if skipped:
            parts.append(f"{len(skipped)} pose(s) skipped: " + "; ".join(skipped[:5]))
        if parts:
            response.headers["X-Arene-Export-Note"] = " ".join(parts).encode("ascii", "replace").decode("ascii")[:900]
        return response

    @router.get("/stations/{station_id}/exports/poses.sdf")
    def export_poses_sdf(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        view_scope: str = "comparable",
        selected_run_id: str | None = None,
        target: str | None = None,
        stem: str | None = None,
        models: str | None = None,
        run_id: str | None = None,
        top_n: int = 0,
        poses_per_ligand: int = 1,
        timezone: str | None = None,
    ):
        """Docked poses as SDF with per-pose scores and the results-table columns as properties."""
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_export_permission(caller)
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.viz import pose_interactions as pose_tools

            # 03#9: top_n=0 means every ligand, and each pose becomes an RDKit
            # molecule before the whole file is joined into one string, encoded,
            # saved and returned — gigabytes of the API process's memory on a
            # real screening library. The PyMOL route caps top_n at 200; this
            # one had no cap at all.
            pose_cap = _sdf_pose_cap()
            per_ligand = max(1, int(poses_per_ligand))
            requested_top_n = max(0, top_n)
            capped_scope = False
            if requested_top_n <= 0:
                requested_top_n = max(1, pose_cap // per_ligand)
                capped_scope = True
            elif requested_top_n * per_ligand > pose_cap:
                raise HTTPException(
                    status_code=413,
                    detail=(
                        f"That would export {requested_top_n * per_ligand} poses; the limit is "
                        f"{pose_cap}. Lower top_n or poses_per_ligand, or narrow the scope."
                    ),
                )
            selection, notes = _select_export_poses(
                station_id,
                view_scope=view_scope,
                selected_run_id=selected_run_id,
                target=target,
                stem=stem,
                models=models,
                run_id=run_id,
                top_n=requested_top_n,
                poses_per_ligand=poses_per_ligand,
            )
            # `selection` has one entry per LIGAND while `pose_cap` counts POSES, so
            # comparing them hid the note whenever poses_per_ligand >= 2: the ligand
            # count is capped at requested_top_n == pose_cap // per_ligand and never
            # reaches pose_cap. Compare with requested_top_n. This says "the selection
            # filled the cap", not "something was cut": it also fires when the ranked
            # ligands number exactly requested_top_n (as it always has at one pose per
            # ligand with pose_cap ligands); telling those apart needs one more ligand
            # read, which would change the "no pose file ... left out" count. A single
            # explicit pose (stem) is not a ligand-capped export.
            if capped_scope and not stem and len(selection) >= requested_top_n:
                notes = list(notes) + [
                    f"Capped at {pose_cap} poses; pass top_n to choose which ligands to export."
                ]
            if not selection:
                reason = " ".join(notes) or "this scope has no docked poses."
                return _empty_export(reason, "chemical/x-mdl-sdfile")
            records, skipped = _pose_records(station_id, selection)
            if not records:
                raise HTTPException(
                    status_code=422,
                    detail="No pose could be converted to SDF: " + "; ".join(skipped[:10]),
                )
            payload = "".join(pose_tools.pose_sdf_block(pose, label, props) for pose, props, label in records)
            response = _export_response(
                station_id=station_id,
                kind="poses_sdf",
                payload=payload.encode("utf-8"),
                media_type="chemical/x-mdl-sdfile",
                view_scope=view_scope,
                selected_run_id=selected_run_id or run_id,
                timezone_name=timezone,
            )
            response.headers["X-Arene-Export-Count"] = str(len(records))
            return _pose_export_headers(response, notes, skipped)

    @router.get("/stations/{station_id}/exports/pymol.pml")
    def export_pymol_script(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        view_scope: str = "comparable",
        selected_run_id: str | None = None,
        target: str | None = None,
        stem: str | None = None,
        models: str | None = None,
        run_id: str | None = None,
        top_n: int = 10,
        poses_per_ligand: int = 1,
        timezone: str | None = None,
    ):
        """Self-contained PyMOL script: the receptor plus the chosen poses, focused on the pocket."""
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_export_permission(caller)
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.viz import pose_interactions as pose_tools

            selection, notes = _select_export_poses(
                station_id,
                view_scope=view_scope,
                selected_run_id=selected_run_id,
                target=target,
                stem=stem,
                models=models,
                run_id=run_id,
                top_n=max(0, min(top_n or 10, 200)),
                poses_per_ligand=poses_per_ligand,
            )
            if not selection:
                reason = " ".join(notes) or "this scope has no docked poses."
                return _empty_export(reason, "text/plain")
            targets = sorted({item["target"] for item in selection})
            if len(targets) > 1:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "A PyMOL session shows one protein. These poses span targets "
                        f"{', '.join(targets)}; choose one target."
                    ),
                )
            chosen_target = targets[0]
            receptor_path, receptor_text = _receptor_for_target(chosen_target)
            if receptor_text is None:
                notes.append(f"No receptor structure was found for {chosen_target}; the script has poses only.")
            records, skipped = _pose_records(station_id, selection)
            if not records:
                raise HTTPException(
                    status_code=422,
                    detail="No pose could be converted for PyMOL: " + "; ".join(skipped[:10]),
                )
            from rdkit import Chem

            pose_blocks = [(label, Chem.MolToMolBlock(pose.mol)) for pose, _props, label in records]
            pocket: list[dict[str, Any]] = []
            if receptor_text:
                lig_xyz = np.vstack([pose.heavy_coords() for pose, _p, _l in records])
                pocket = pose_tools.pocket_residues(pose_tools.parse_receptor_pdb(receptor_text), lig_xyz)
            script = pose_tools.pymol_script(
                receptor_name=chosen_target,
                receptor_pdb=receptor_text,
                poses=pose_blocks,
                pocket_selection=pocket,
                title=f"Arene Docking - {station_id} - {chosen_target} - {len(pose_blocks)} pose(s)",
            )
            response = _export_response(
                station_id=station_id,
                kind="pymol_pml",
                payload=script.encode("utf-8"),
                media_type="text/plain",
                view_scope=view_scope,
                selected_run_id=selected_run_id or run_id,
                timezone_name=timezone,
            )
            response.headers["X-Arene-Export-Count"] = str(len(pose_blocks))
            return _pose_export_headers(response, notes, skipped)

    @router.get("/stations/{station_id}/results/plip/shared-pocket")
    def plip_shared_pocket(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        view_scope: str = "comparable",
        selected_run_id: str | None = None,
        top_n: int = 5,
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_feature(Feature.PLIP, "PLIP analysis")
        selected_run_id = _optional_safe_run_id(selected_run_id)
        with active_station_context(station_id):
            clear_paths_cache()
            import pandas as pd

            from docking_pro.shared.plip import shared_pocket_residues

            path = rel("results", "interaction_profile.csv")
            if not path.is_file():
                return {"station_id": station_id, "residues": [], "top_n": top_n}
            try:
                plip_df = pd.read_csv(path)
            except Exception:
                plip_df = pd.DataFrame()
            residues = shared_pocket_residues(
                plip_df,
                top_n=max(1, min(int(top_n), 50)),
                view_scope=view_scope,
                selected_run_id=selected_run_id,
            )
            return {"station_id": station_id, "residues": residues, "top_n": top_n}

    @router.get("/stations/{station_id}/runs/compare")
    def runs_compare(
        station_id: str,
        run_a: str,
        run_b: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_feature(Feature.RUN_COMPARISON, "Run comparison")
        a = _safe_run_id(run_a)
        b = _safe_run_id(run_b)
        if a == b:
            raise HTTPException(status_code=400, detail="Choose two different runs")
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.shared.score_direction import higher_is_better, score_label

            scores_a, column_a = _scores_from_run(a)
            scores_b, column_b = _scores_from_run(b)
            sig_a = _run_engine_signature(a)
            sig_b = _run_engine_signature(b)
            warnings: list[str] = []
            same_scale = column_a == column_b
            if not same_scale:
                warnings.append(
                    f"The runs are scored on different scales ({score_label(column_a)} vs "
                    f"{score_label(column_b)}); deltas are withheld."
                )
            elif sig_a.get("scoring_engine") != sig_b.get("scoring_engine"):
                warnings.append(
                    f"Scoring engines differ ({sig_a['scoring_engine']} vs {sig_b['scoring_engine']}); "
                    "deltas are directional only."
                )
            if sig_a.get("docking_mode") != sig_b.get("docking_mode"):
                warnings.append(
                    f"Docking modes differ ({sig_a['docking_mode']} vs {sig_b['docking_mode']})."
                )
            ligands = sorted(set(scores_a) | set(scores_b))
            rows = []
            for lig in ligands:
                va = scores_a.get(lig)
                vb = scores_b.get(lig)
                delta = None
                if same_scale and va is not None and vb is not None:
                    delta = round(vb - va, 3)
                rows.append(
                    {
                        "Ligand": lig,
                        "Baseline_kcal_mol": va,
                        "Compare_kcal_mol": vb,
                        "Delta_kcal_mol": delta,
                    }
                )
            # Biggest improvement first: a drop in kcal/mol, a rise in CNN affinity.
            # The *_kcal_mol keys are kept for API compatibility; score_column
            # and score_label say what the numbers really are.
            sign = -1.0 if higher_is_better(column_a) else 1.0
            rows.sort(
                key=lambda r: (
                    r["Delta_kcal_mol"] is None,
                    sign * (r["Delta_kcal_mol"] or 0),
                ),
            )
            return {
                "station_id": station_id,
                "run_a": a,
                "run_b": b,
                "signature_a": sig_a,
                "signature_b": sig_b,
                "warnings": warnings,
                "rows": rows,
                "score_column": column_a if same_scale else None,
                "score_label": score_label(column_a) if same_scale else None,
                "higher_is_better": higher_is_better(column_a) if same_scale else None,
            }

    def _export_kwargs(
        view_scope: str,
        selected_run_id: str | None,
        timezone_name: str | None = None,
        plip_cutoff_a: float | None = None,
    ) -> dict[str, Any]:
        scope = (view_scope or "all").strip().lower()
        if scope not in {"comparable", "all", "latest", "selected"}:
            raise HTTPException(status_code=400, detail="view_scope must be comparable|all|latest|selected")
        if scope == "selected" and not selected_run_id:
            raise HTTPException(status_code=400, detail="Choose a run to export.")
        kwargs: dict[str, Any] = {
            "view_scope": scope,
            "selected_run_id": _optional_safe_run_id(selected_run_id),
        }
        if timezone_name and timezone_name.strip():
            kwargs["timezone_name"] = timezone_name.strip()
        if plip_cutoff_a is not None:
            from docking_pro.export.pdf_export import resolve_plip_pdf_cutoff

            try:
                kwargs["plip_cutoff_a"] = resolve_plip_pdf_cutoff(plip_cutoff_a)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        return kwargs

    def _export_response(
        *,
        station_id: str,
        kind: str,
        payload: bytes,
        media_type: str,
        view_scope: str,
        selected_run_id: str | None,
        timezone_name: str | None,
    ) -> Response:
        from docking_pro.export.export_paths import build_export_basename

        basename = build_export_basename(
            station_id,
            kind,
            view_scope=view_scope,
            run_id=selected_run_id,
            timezone_name=timezone_name,
        )
        ext = {
            "results_csv": "csv",
            "results_xlsx": "xlsx",
            "report_pdf": "pdf",
            "medchem_pack_pdf": "pdf",
            "medchem_pack_zip": "zip",
            "methods": "txt",
            "summary": "txt",
            "screening_csv": "csv",
            "poses_sdf": "sdf",
            "pymol_pml": "pml",
        }.get(kind, "bin")
        filename = f"{basename}.{ext}"
        # 03#10: every download used to write a second, permanent copy into
        # workspaces/<station>/results/exports/, and nothing ever deleted one, so
        # repeatedly exporting a large table filled the station's disk — which
        # then breaks runs and job-store writes. Capping it was the other option;
        # not writing it is what was chosen, because the copy was never an audit
        # record: nothing in the tree reads the directory back, no audit event is
        # written for it, and it is in neither the station zip nor the install
        # backup. The user already has the file, in their browser's downloads.
        #
        # The directory itself stays, and so does everything in it: the Streamlit
        # export panel writes there on an explicit Save, which is a feature and
        # is untouched. What stops is the automatic copy nobody asked for.
        #
        # X-Arene-Export-Path goes with it. web/src/api.ts reads that header and
        # web/src/download.ts renders "Project copy: <path>"; with no header, it
        # falls back to its Downloads-folder sentence, which it already has for
        # any server that sends none.
        headers = {
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Arene-Export-Filename": filename,
        }
        return Response(content=payload, media_type=media_type, headers=headers)

    @router.get("/stations/{station_id}/exports/report.csv")
    def export_report_csv(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        view_scope: str = "comparable",
        selected_run_id: str | None = None,
        timezone: str | None = None,
        diversity_mode: str = "off",
        diversity_per_group: int = 1,
        diversity_top_n: int = 0,
    ):
        """Results CSV, optionally thinned to distinct chemotypes.

        ``diversity_mode=per_scaffold|per_cluster`` turns the download into the
        purchasing list a chemist actually wants: at most
        ``diversity_per_group`` rows from each Murcko scaffold (or fingerprint
        cluster) before a second comes from any, in the export's own ranking
        order, optionally capped at ``diversity_top_n`` rows. Off by default —
        an export is a record of a run, and the CSV says in its comment header
        exactly how many rows a diversified selection left out.
        """
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_export_permission(caller)
        mode = (diversity_mode or "off").strip().lower()
        from docking_pro.export.report_export import DIVERSITY_EXPORT_MODES

        if mode not in DIVERSITY_EXPORT_MODES:
            raise HTTPException(
                status_code=400,
                detail=f"diversity_mode must be {'|'.join(DIVERSITY_EXPORT_MODES)}",
            )
        if mode != "off":
            _require_feature(Feature.DIVERSITY_EXPORT, "Diverse (cluster-aware) export")
        kwargs = _export_kwargs(view_scope, selected_run_id, timezone)
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.export.report_export import (
                build_export_dataframe,
                export_csv_bytes,
                select_diverse_frame,
            )

            try:
                frame = build_export_dataframe(
                    view_scope=kwargs["view_scope"], selected_run_id=kwargs["selected_run_id"]
                )
                if getattr(frame, "empty", True):
                    return _empty_export("this scope has no result rows.", "text/csv")
                frame, selection_note = select_diverse_frame(
                    frame,
                    mode=mode,
                    per_group=diversity_per_group,
                    top_n=diversity_top_n,
                )
                payload = export_csv_bytes(df=frame, diversity_selection=selection_note, **kwargs)
            except HTTPException:
                raise
            except Exception as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc
            return _export_response(
                station_id=station_id,
                kind="results_csv",
                payload=payload,
                media_type="text/csv",
                view_scope=view_scope,
                selected_run_id=selected_run_id,
                timezone_name=timezone,
            )

    @router.get("/stations/{station_id}/exports/report.xlsx")
    def export_report_xlsx(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        view_scope: str = "comparable",
        selected_run_id: str | None = None,
        timezone: str | None = None,
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_export_permission(caller)
        kwargs = _export_kwargs(view_scope, selected_run_id, timezone)
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.export.report_export import export_excel_bytes

            try:
                payload = export_excel_bytes(**kwargs)
            except Exception as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc
            if not payload:
                raise HTTPException(status_code=500, detail="Excel export unavailable")
            return _export_response(
                station_id=station_id,
                kind="results_xlsx",
                payload=payload,
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                view_scope=view_scope,
                selected_run_id=selected_run_id,
                timezone_name=timezone,
            )

    @router.get("/stations/{station_id}/exports/report.pdf")
    def export_report_pdf(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        view_scope: str = "comparable",
        selected_run_id: str | None = None,
        timezone: str | None = None,
        plip_cutoff_a: float | None = None,
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_export_permission(caller)
        kwargs = _export_kwargs(view_scope, selected_run_id, timezone, plip_cutoff_a)
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.export.pdf_export import export_pdf_bytes

            master = _load_master(station_id)
            project = str(master.get("project_name") or station_id)
            try:
                payload = export_pdf_bytes(project, **kwargs)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            except Exception as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc
            return _export_response(
                station_id=station_id,
                kind="report_pdf",
                payload=payload,
                media_type="application/pdf",
                view_scope=view_scope,
                selected_run_id=selected_run_id,
                timezone_name=timezone,
            )

    @router.get("/stations/{station_id}/exports/medchem-pack.pdf")
    def export_medchem_pack_pdf(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        view_scope: str = "comparable",
        selected_run_id: str | None = None,
        timezone: str | None = None,
        top_n: int = 10,
    ):
        """Landscape medchem / investor pack PDF (Pro+). Prefer the ZIP for PPT assets."""
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_export_permission(caller)
        _require_feature(Feature.MEDCHEM_PACK, "Medchem pack")
        kwargs = _export_kwargs(view_scope, selected_run_id, timezone)
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.export.medchem_pack import clamp_top_n, export_medchem_pack_pdf_bytes

            master = _load_master(station_id)
            project = str(master.get("project_name") or station_id)
            try:
                payload = export_medchem_pack_pdf_bytes(
                    project,
                    top_n=clamp_top_n(top_n),
                    config=master,
                    **kwargs,
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            except Exception as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc
            return _export_response(
                station_id=station_id,
                kind="medchem_pack_pdf",
                payload=payload,
                media_type="application/pdf",
                view_scope=view_scope,
                selected_run_id=selected_run_id,
                timezone_name=timezone,
            )

    @router.get("/stations/{station_id}/exports/medchem-pack.zip")
    def export_medchem_pack_zip(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        view_scope: str = "comparable",
        selected_run_id: str | None = None,
        timezone: str | None = None,
        top_n: int = 10,
    ):
        """Medchem pack ZIP: landscape PDF + PNGs for PowerPoint / Google Slides (Pro+)."""
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_export_permission(caller)
        _require_feature(Feature.MEDCHEM_PACK, "Medchem pack")
        kwargs = _export_kwargs(view_scope, selected_run_id, timezone)
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.export.export_paths import build_export_basename
            from docking_pro.export.medchem_pack import clamp_top_n, export_medchem_pack_zip_bytes

            master = _load_master(station_id)
            project = str(master.get("project_name") or station_id)
            pdf_basename = build_export_basename(
                station_id,
                "medchem_pack",
                view_scope=view_scope,
                run_id=selected_run_id,
                timezone_name=timezone,
            )
            pdf_filename = f"{pdf_basename}.pdf"
            try:
                payload = export_medchem_pack_zip_bytes(
                    project,
                    top_n=clamp_top_n(top_n),
                    config=master,
                    pdf_filename=pdf_filename,
                    **kwargs,
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            except Exception as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from exc
            return _export_response(
                station_id=station_id,
                kind="medchem_pack_zip",
                payload=payload,
                media_type="application/zip",
                view_scope=view_scope,
                selected_run_id=selected_run_id,
                timezone_name=timezone,
            )

    def _methods_run_id(view_scope: str | None, run_id: str | None) -> str | None:
        """Resolve the run the methods paragraph describes, matching CSV/Excel/PDF."""
        run_id = _optional_safe_run_id(run_id)
        if not view_scope:
            return run_id
        scope = view_scope.strip().lower()
        if scope not in {"comparable", "all", "latest", "selected"}:
            raise HTTPException(status_code=400, detail="view_scope must be comparable|all|latest|selected")
        if scope == "selected":
            if not run_id:
                raise HTTPException(status_code=400, detail="Choose a run to export.")
            return run_id
        from docking_pro.export.report_export import build_export_dataframe, resolve_scope_run_id

        df = None
        if scope == "comparable":
            try:
                df = build_export_dataframe(view_scope=scope, selected_run_id=run_id)
            except Exception:
                logger.exception("build_export_dataframe failed for methods run")
        return resolve_scope_run_id(scope, run_id, df)

    @router.get("/stations/{station_id}/exports/methods.txt")
    def export_methods(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        run_id: str | None = None,
        view_scope: str | None = None,
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_export_permission(caller)
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.export.methods_export import build_methods_paragraph

            master = _load_master(station_id)
            resolved = _methods_run_id(view_scope, run_id)
            # This route returns the paragraph alone -- it exports no table, so
            # there is no collapse choice for it to describe. The table routes
            # above all pass ``collapse_by_parent=False``, so even a joined-up
            # claim would be "not collapsed"; None states nothing instead.
            text = build_methods_paragraph(master, run_id=resolved, collapse_by_parent=None)
            return {
                "station_id": station_id,
                "run_id": resolved,
                "text": text,
            }

    @router.get("/stations/{station_id}/exports/methods.txt/download")
    def download_methods(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        run_id: str | None = None,
        view_scope: str | None = None,
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_export_permission(caller)
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.export.methods_export import export_methods_bytes

            master = _load_master(station_id)
            resolved = _methods_run_id(view_scope, run_id)
            payload = export_methods_bytes(master, run_id=resolved)
            return Response(
                content=payload,
                media_type="text/plain",
                headers={"Content-Disposition": f'attachment; filename="{station_id}_methods.txt"'},
            )

    @router.get("/stations/{station_id}/export.zip")
    def station_export_zip(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_export_permission(caller)
        # Local project backup is available on Pro+ (REST API), not only Enterprise.
        from docking_pro.workflow.station_io import export_station_zip_to_path

        email = caller.email if caller and api_rbac_active() else None
        role = caller.role if caller and api_rbac_active() else None
        # 11#15: build the archive on disk and stream it, so a multi-GB station
        # cannot push the API process (which also runs the docking jobs) into an
        # OOM kill. The temp copy is deleted once the response has been sent.
        temp_dir = Path(tempfile.mkdtemp(prefix="station_export_"))
        dest = temp_dir / f"{station_id}_backup.zip"
        try:
            export_station_zip_to_path(
                station_id, dest, caller_email=email, caller_role=role
            )
        except PermissionError as exc:
            shutil.rmtree(temp_dir, ignore_errors=True)
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            shutil.rmtree(temp_dir, ignore_errors=True)
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            shutil.rmtree(temp_dir, ignore_errors=True)
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return FileResponse(
            dest,
            media_type="application/zip",
            filename=f"{station_id}_backup.zip",
            background=BackgroundTask(shutil.rmtree, temp_dir, ignore_errors=True),
        )

    @router.post("/stations/import-zip")
    async def station_import_zip(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        file: UploadFile = File(...),
        station_name: str | None = Form(default=None),
    ):
        caller = auth_fn(x_api_key)
        # Restore is available on Pro+ so a professor can recover a project ZIP.
        # ``rbac_enforced`` is what survives a downgrade or lapse (#140/#160);
        # ``api_rbac_active()`` alone follows the tier and would wave a resolved
        # per-user caller through once Enterprise is gone.
        if caller is not None and (
            api_rbac_active() or getattr(caller, "rbac_enforced", False)
        ):
            if not has_permission(caller.role, Permission.MANAGE_USERS):
                raise HTTPException(
                    status_code=403,
                    detail="Station zip import requires Admin role",
                )
        raw = await read_upload_capped(
            file, max_bytes=station_zip_max_bytes(), label="Station zip"
        )
        if not raw:
            raise HTTPException(status_code=400, detail="Empty zip upload")
        from docking_pro.workflow.station_io import import_station_zip

        email = caller.email if caller and api_rbac_active() else None
        role = caller.role if caller and api_rbac_active() else None
        try:
            new_id = import_station_zip(
                raw,
                station_name=station_name or None,
                caller_email=email,
                caller_role=role,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return {"station_id": new_id}
