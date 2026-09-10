"""Results / Export action routes for the React UI (Prompt 3).

Mounted onto the workspace router. Wraps existing export, PLIP, ADMET,
structure, run-compare, and station-zip helpers without Streamlit.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from docking_pro.api.auth import (
    ApiCaller,
    api_rbac_active,
    assert_station_access,
    assert_station_id_required,
)
from docking_pro.api.upload_limits import batch_csv_max_bytes, read_upload_capped
from docking_pro.compliance.audit_trail import sanitize_run_id
from docking_pro.licensing.rbac import Permission, has_permission
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.logging_config import get_logger
from docking_pro.paths import active_station_context, clear_paths_cache, rel
from docking_pro.workspace.manager import station_exists, validate_station_id
from docking_pro.workflow.station_io import station_zip_max_bytes

logger = get_logger(__name__)

MAX_POSE_LIST = 200
LARGE_EXPORT_ROW_THRESHOLD = 2000


def _load_master(station_id: str) -> dict[str, Any]:
    from docking_pro.pipeline.config_utils import load_master_config

    return dict(load_master_config(station_id))


def _safe_run_id(run_id: str) -> str:
    try:
        return sanitize_run_id(run_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _require_feature(feature: Feature, label: str) -> None:
    if not get_tier_manager().is_feature_enabled(feature):
        raise HTTPException(status_code=403, detail=f"{label} requires Pro tier or higher")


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
                element = line[76:78].strip() if len(line) >= 78 else "C"
                clean = element[0].upper() if element else "C"
                lines.append(f"{line[:66]:<76}{clean:>2}\n")
    return "".join(lines) if lines else None


def _count_pdbqt_models(pdbqt_path: Path) -> int:
    if not pdbqt_path.is_file():
        return 0
    count = 0
    with open(pdbqt_path, encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("MODEL"):
                count += 1
    return max(count, 1)


def _scores_from_run(run_id: str) -> dict[str, float]:
    safe = _safe_run_id(run_id)
    manifest_path = rel("runs", safe, "manifest.json")
    if not manifest_path.is_file():
        return {}
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    scores: dict[str, float] = {}
    for ligand_id, target_scores in (manifest.get("outputs", {}).get("ligand_scores") or {}).items():
        if isinstance(target_scores, dict):
            values = [v for v in target_scores.values() if v is not None]
            if values:
                scores[str(ligand_id)] = float(min(values))
    return scores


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
        return {
            "station_id": station_id,
            "tier": tm.tier.value if hasattr(tm.tier, "value") else str(tm.tier),
            "features": {
                "admet": tm.is_feature_enabled(Feature.ADMET_DASHBOARD),
                "plip": tm.is_feature_enabled(Feature.PLIP),
                "run_compare": tm.is_feature_enabled(Feature.RUN_COMPARISON),
                "pdf": True,
                "excel": True,
                "methods": True,
                "structure_viewer": True,
                "team_workspace": tm.is_feature_enabled(Feature.TEAM_WORKSPACE),
                "gnina": tm.is_feature_enabled(Feature.GNINA),
                "benchmark_pack": tm.is_feature_enabled(Feature.BENCHMARK_PACK),
                "medchem_pack": tm.is_feature_enabled(Feature.MEDCHEM_PACK),
                "publication_figures": tm.is_feature_enabled(Feature.PUBLICATION_FIGURES),
                "chimerax_export": True,
                "eln_connectors": tm.is_feature_enabled(Feature.ELN_CONNECTORS),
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
                    engine = ""
                    if "scoring_engine" in df.columns and df["scoring_engine"].notna().any():
                        engine = str(df["scoring_engine"].dropna().astype(str).iloc[0]).lower()
                    if engine == "gnina" and "best_cnn_affinity" in df.columns and df["best_cnn_affinity"].notna().any():
                        score_col = "best_cnn_affinity"
                    elif "best_affinity" in df.columns:
                        score_col = "best_affinity"
                    elif "best_cnn_affinity" in df.columns:
                        score_col = "best_cnn_affinity"
                    else:
                        score_col = None
                    if not score_col:
                        continue
                    chart = (
                        df[["ligand_name", score_col]]
                        .dropna()
                        .drop_duplicates(subset="ligand_name")
                        .sort_values(score_col)
                    )
                    scoped_series[target] = [
                        {"ligand": str(r.ligand_name), "score": float(getattr(r, score_col))}
                        for r in chart.itertuples(index=False)
                    ]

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
            workflow = inputs.get("workflow") if isinstance(inputs.get("workflow"), dict) else {}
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
                "plip_enabled": bool(workflow.get("run_enable_plip", False)),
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
        scope = (view_scope or "all").strip().lower()
        if scope not in {"comparable", "all", "latest", "selected"}:
            raise HTTPException(status_code=400, detail="view_scope must be comparable|all|latest|selected")
        if scope == "selected" and not selected_run_id:
            raise HTTPException(status_code=400, detail="selected_run_id required when view_scope=selected")
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.export.report_export import build_export_dataframe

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
            start = max(0, offset)
            end = start + max(1, min(limit, 5000))
            page = df.iloc[start:end] if total else df
            return {
                "station_id": station_id,
                "view_scope": scope,
                "selected_run_id": selected_run_id,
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
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        with active_station_context(station_id):
            clear_paths_cache()
            rows = _read_csv_rows(rel("results", "interaction_profile.csv"))
            total = len(rows)
            start = max(0, offset)
            end = start + max(1, min(limit, 2000))
            return {
                "station_id": station_id,
                "total": total,
                "offset": start,
                "limit": end - start,
                "rows": rows[start:end],
                "plip_enabled": get_tier_manager().is_feature_enabled(Feature.PLIP),
            }

    @router.get("/stations/{station_id}/results/admet")
    def results_admet(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        limit: int = 500,
        offset: int = 0,
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_feature(Feature.ADMET_DASHBOARD, "ADMET dashboard")
        with active_station_context(station_id):
            clear_paths_cache()
            rows = _read_csv_rows(rel("results", "admet_profile.csv"))
            total = len(rows)
            start = max(0, offset)
            end = start + max(1, min(limit, 2000))
            return {
                "station_id": station_id,
                "total": total,
                "offset": start,
                "limit": end - start,
                "rows": rows[start:end],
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
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_export_permission(caller)
        with active_station_context(station_id):
            clear_paths_cache()
            root = rel("results", "docked_poses")
            targets: list[dict[str, Any]] = []
            if root.is_dir():
                for folder in sorted(root.iterdir()):
                    if not folder.is_dir():
                        continue
                    poses = sorted(folder.glob("*_docked.pdbqt"))
                    targets.append(
                        {
                            "target": folder.name,
                            "pose_count": len(poses),
                            "poses": [
                                {
                                    "stem": p.stem,
                                    "ligand": p.stem[: -len(f"_{folder.name}_docked")]
                                    if p.stem.endswith(f"_{folder.name}_docked")
                                    else p.stem.replace("_docked", ""),
                                    "model_count": _count_pdbqt_models(p),
                                }
                                for p in poses[:MAX_POSE_LIST]
                            ],
                            "truncated": len(poses) > MAX_POSE_LIST,
                        }
                    )
            return {"station_id": station_id, "targets": targets}

    @router.get("/stations/{station_id}/poses/{target}/{stem}/pdb")
    def pose_pdb(
        station_id: str,
        target: str,
        stem: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        model: int = 0,
        include_receptor: bool = False,
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_export_permission(caller)
        safe_target = Path(target).name
        safe_stem = Path(stem).name
        with active_station_context(station_id):
            clear_paths_cache()
            pose_path = rel("results", "docked_poses", safe_target, f"{safe_stem}.pdbqt")
            if not pose_path.is_file():
                # Allow stem without .pdbqt suffix already handled; try with _docked
                alt = rel("results", "docked_poses", safe_target, f"{safe_stem}_docked.pdbqt")
                pose_path = alt if alt.is_file() else pose_path
            if not pose_path.is_file():
                raise HTTPException(status_code=404, detail="Pose not found")
            ligand_pdb = _pdbqt_model_to_pdb_text(pose_path, model_index=max(0, model))
            if not ligand_pdb:
                raise HTTPException(status_code=400, detail="Could not convert pose to PDB")
            receptor_pdb = None
            receptor_path = None
            if include_receptor:
                from docking_pro.pipeline.receptor_paths import resolve_protonated_receptor

                receptor_path = resolve_protonated_receptor(safe_target)
                if receptor_path is None:
                    raw = rel("proteins", "raw")
                    receptor_path = next(raw.glob("*.pdb"), None) if raw.is_dir() else None
                if receptor_path and receptor_path.is_file():
                    try:
                        receptor_pdb = receptor_path.read_text(encoding="utf-8", errors="replace")
                    except OSError:
                        receptor_pdb = None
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
            }

    @router.get("/stations/{station_id}/poses/{target}/{stem}/pdbqt")
    def pose_pdbqt_download(
        station_id: str,
        target: str,
        stem: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    ):
        """Download docked pose PDBQT (ligand detail drawer)."""
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_export_permission(caller)
        safe_target = Path(target).name
        safe_stem = Path(stem).name
        with active_station_context(station_id):
            clear_paths_cache()
            pose_path = rel("results", "docked_poses", safe_target, f"{safe_stem}.pdbqt")
            if not pose_path.is_file():
                alt = rel("results", "docked_poses", safe_target, f"{safe_stem}_docked.pdbqt")
                pose_path = alt if alt.is_file() else pose_path
            if not pose_path.is_file():
                # Fall back to ligand-prefix search
                folder = rel("results", "docked_poses", safe_target)
                matches = sorted(folder.glob(f"{safe_stem}*_docked.pdbqt")) if folder.is_dir() else []
                if not matches:
                    matches = sorted(folder.glob(f"{safe_stem}*.pdbqt")) if folder.is_dir() else []
                pose_path = matches[0] if matches else pose_path
            if not pose_path.is_file():
                raise HTTPException(status_code=404, detail="Pose PDBQT not found")
            return FileResponse(
                path=str(pose_path),
                media_type="chemical/x-pdbqt",
                filename=pose_path.name,
            )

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
            scores_a = _scores_from_run(a)
            scores_b = _scores_from_run(b)
            sig_a = _run_engine_signature(a)
            sig_b = _run_engine_signature(b)
            warnings: list[str] = []
            if sig_a.get("scoring_engine") != sig_b.get("scoring_engine"):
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
                if va is not None and vb is not None:
                    delta = round(vb - va, 3)
                rows.append(
                    {
                        "Ligand": lig,
                        "Baseline_kcal_mol": va,
                        "Compare_kcal_mol": vb,
                        "Delta_kcal_mol": delta,
                    }
                )
            rows.sort(
                key=lambda r: (
                    r["Delta_kcal_mol"] is None,
                    r["Delta_kcal_mol"] if r["Delta_kcal_mol"] is not None else 0,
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
            raise HTTPException(status_code=400, detail="selected_run_id required when view_scope=selected")
        kwargs: dict[str, Any] = {"view_scope": scope, "selected_run_id": selected_run_id}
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
        from docking_pro.export.export_paths import build_export_basename, save_export_copy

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
        }.get(kind, "bin")
        filename = f"{basename}.{ext}"
        saved = save_export_copy(payload, filename)
        headers = {
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Arene-Export-Path": str(saved),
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
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_export_permission(caller)
        kwargs = _export_kwargs(view_scope, selected_run_id, timezone)
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.export.report_export import export_csv_bytes

            try:
                payload = export_csv_bytes(**kwargs)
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

    @router.get("/stations/{station_id}/exports/methods.txt")
    def export_methods(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        run_id: str | None = None,
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_export_permission(caller)
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.export.methods_export import build_methods_paragraph

            master = _load_master(station_id)
            text = build_methods_paragraph(master, run_id=run_id)
            return {
                "station_id": station_id,
                "run_id": run_id,
                "text": text,
            }

    @router.get("/stations/{station_id}/exports/methods.txt/download")
    def download_methods(
        station_id: str,
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        run_id: str | None = None,
    ):
        caller = auth_fn(x_api_key)
        station_id = _station_guard(station_id, caller)
        _require_export_permission(caller)
        with active_station_context(station_id):
            clear_paths_cache()
            from docking_pro.export.methods_export import export_methods_bytes

            master = _load_master(station_id)
            payload = export_methods_bytes(master, run_id=run_id)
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
        from docking_pro.workflow.station_io import export_station_zip

        email = caller.email if caller and api_rbac_active() else None
        role = caller.role if caller and api_rbac_active() else None
        try:
            payload = export_station_zip(station_id, caller_email=email, caller_role=role)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        return Response(
            content=payload,
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{station_id}_backup.zip"'},
        )

    @router.post("/stations/import-zip")
    async def station_import_zip(
        x_api_key: str | None = Header(default=None, alias="X-API-Key"),
        file: UploadFile = File(...),
        station_name: str | None = Form(default=None),
    ):
        caller = auth_fn(x_api_key)
        # Restore is available on Pro+ so a professor can recover a project ZIP.
        if api_rbac_active() and caller is not None:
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
