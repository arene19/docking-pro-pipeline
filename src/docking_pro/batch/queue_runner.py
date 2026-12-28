"""Batch docking queue with checkpoint resume."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from docking_pro.logging_config import get_logger
from docking_pro.paths import is_safe_path_component, rel
from docking_pro.pipeline.cancel import (
    PipelineCancelledError,
    batch_cancel_scope,
    is_cancelled,
)
from docking_pro.pipeline.config_utils import build_config_from_inputs, load_config
from docking_pro.pipeline.dry_run import validate_pipeline_config
from docking_pro.pipeline.orchestrator import run_pipeline
from docking_pro.pipeline.run_defaults import pipeline_options_from_workflow
from docking_pro.pipeline.run_lock import PipelineLockError
from docking_pro.validation.smiles_validator import validate_smiles
from docking_pro.workflow.pre_dock_filter import filter_ligands_pre_dock

logger = get_logger(__name__)

ProgressCallback = Callable[[int, int, str, str], None]
CHECKPOINT_NAME = "batch_checkpoint.json"
# Group pending ligands into one virtual-screening run per chunk.
BATCH_CHUNK_SIZE = 50


def checkpoint_path() -> Path:
    return rel("results", CHECKPOINT_NAME)


def load_batch_checkpoint() -> dict[str, Any] | None:
    path = checkpoint_path()
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        logger.warning("Corrupt batch checkpoint %s: %s", path, exc)
        return None


def save_batch_checkpoint(payload: dict[str, Any]) -> None:
    path = checkpoint_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp_path.replace(path)


def clear_batch_checkpoint() -> None:
    path = checkpoint_path()
    if path.exists():
        path.unlink(missing_ok=True)


def _checkpoint_payload(
    *,
    receptor_name: str,
    total: int,
    completed_ids: set[str],
    remaining_ligands: dict[str, str],
    results: list[dict[str, Any]],
    status: str | None = None,
) -> dict[str, Any]:
    """Compact checkpoint: completed IDs + remaining tail (avoid rewriting full pending)."""
    payload: dict[str, Any] = {
        "receptor_name": receptor_name,
        "total": total,
        "completed": len(completed_ids),
        "completed_ids": sorted(completed_ids),
        "remaining_ligands": remaining_ligands,
        "results": results,
    }
    if status is not None:
        payload["status"] = status
    return payload


def checkpoint_finished_count(checkpoint: dict[str, Any] | None) -> int:
    """Ligands finished for the checkpoint fraction.

    Failed rows used to increment ``completed`` while staying in
    ``remaining_ligands``, so the card could read ``10/10`` with ligands
    still queued. Finished count excludes anything still remaining.
    """
    if not checkpoint:
        return 0
    total = int(checkpoint.get("total") or 0)
    stored = int(checkpoint.get("completed") or 0)
    remaining = checkpoint.get("remaining_ligands")
    remaining_map = remaining if isinstance(remaining, dict) else {}
    completed_ids = checkpoint.get("completed_ids")
    if isinstance(completed_ids, list):
        remaining_keys = {str(key) for key in remaining_map}
        finished = sum(1 for ligand_id in completed_ids if str(ligand_id) not in remaining_keys)
    elif remaining_map:
        finished = max(0, total - len(remaining_map))
    else:
        return max(0, stored)
    if total:
        finished = min(finished, total)
    return max(0, finished)


def parse_ligand_csv(csv_path: str | Path) -> tuple[dict[str, str], list[str], list[str]]:
    """Parse a batch CSV and return valid ligands, errors, and duplicate-SMILES warnings."""
    df = pd.read_csv(csv_path)
    columns = {col.lower().strip(): col for col in df.columns}
    id_col = columns.get("ligand_id") or columns.get("name") or columns.get("id")
    smiles_col = columns.get("smiles")
    if not id_col or not smiles_col:
        raise ValueError("CSV must contain columns: ligand_id,smiles")

    ligands: dict[str, str] = {}
    errors: list[str] = []
    warnings: list[str] = []
    first_row_for_id: dict[str, int] = {}
    smiles_groups: dict[str, list[str]] = {}

    for idx, row in df.iterrows():
        row_num = int(idx) + 2
        ligand_id = str(row[id_col]).strip()
        smiles = str(row[smiles_col]).strip()
        if not ligand_id or ligand_id.lower() == "nan":
            errors.append(f"Row {row_num}: missing ligand_id")
            continue
        if not is_safe_path_component(ligand_id):
            errors.append(
                f"Row {row_num}: invalid ligand_id {ligand_id!r} (no '/', '\\', drive prefix, "
                "control characters, or '.' / '..')"
            )
            continue
        if ligand_id in first_row_for_id:
            first_row = first_row_for_id[ligand_id]
            errors.append(
                f"Row {row_num}: duplicate ligand_id '{ligand_id}' (first seen row {first_row})"
            )
            continue
        result = validate_smiles(smiles)
        if not result.ok:
            errors.append(f"{ligand_id}: {result.message}")
            continue
        canonical = result.canonical_smiles or smiles
        first_row_for_id[ligand_id] = row_num
        ligands[ligand_id] = canonical
        smiles_groups.setdefault(canonical, []).append(ligand_id)

    for canon, names in smiles_groups.items():
        if len(names) > 1:
            warnings.append(
                f"Duplicate SMILES across ligand_id values: {', '.join(sorted(names))}"
            )
    return ligands, errors, warnings


def _chunk_items(items: list[tuple[str, str]], chunk_size: int) -> list[list[tuple[str, str]]]:
    size = max(1, int(chunk_size))
    return [items[i : i + size] for i in range(0, len(items), size)]


def run_batch_queue(
    ligands: dict[str, str],
    receptor_name: str,
    receptor_info: dict[str, Any],
    enable_plip: bool = True,
    docking_params: dict[str, Any] | None = None,
    workflow: dict[str, Any] | None = None,
    progress_callback: ProgressCallback | None = None,
    resume: bool = False,
    *,
    skip_pre_dock_filter: bool = False,
    chunk_size: int = BATCH_CHUNK_SIZE,
) -> pd.DataFrame:
    """Run ligands through the pipeline in batched virtual-screening chunks."""
    # Joins the caller's batch scope when it opened one for its station (API
    # and Streamlit batch workers), otherwise opens a fresh one. Either way the
    # scope is this batch's own and starts uncancelled, so there is no earlier
    # cancel to clear, and clearing here could drop a cancel requested for
    # this batch after its worker started (04#4).
    with batch_cancel_scope():
        return _run_batch_queue_scoped(
            ligands,
            receptor_name,
            receptor_info,
            enable_plip,
            docking_params,
            workflow,
            progress_callback,
            resume,
            skip_pre_dock_filter=skip_pre_dock_filter,
            chunk_size=chunk_size,
        )


def _run_batch_queue_scoped(
    ligands: dict[str, str],
    receptor_name: str,
    receptor_info: dict[str, Any],
    enable_plip: bool = True,
    docking_params: dict[str, Any] | None = None,
    workflow: dict[str, Any] | None = None,
    progress_callback: ProgressCallback | None = None,
    resume: bool = False,
    *,
    skip_pre_dock_filter: bool = False,
    chunk_size: int = BATCH_CHUNK_SIZE,
) -> pd.DataFrame:
    if not ligands:
        raise ValueError("No valid ligands to dock")

    from docking_pro.licensing.tier_manager import get_tier_manager

    max_batch = int(get_tier_manager().limits.max_batch_ligands)
    if max_batch > 0 and len(ligands) > max_batch:
        raise ValueError(
            f"Batch queue has {len(ligands)} ligands but the current tier allows "
            f"at most {max_batch} (Tier limit max_batch_ligands). "
            "Reduce the CSV size, apply pre-dock filters, or upgrade tier."
        )

    base_config = load_config()
    params = docking_params or base_config.get("docking_params", {})
    workflow_cfg = workflow or base_config.get("workflow", {})
    if not skip_pre_dock_filter:
        filtered, skip_messages = filter_ligands_pre_dock(
            ligands,
            skip_pains=bool(workflow_cfg.get("pre_dock_filter_pains", True)),
            max_sa_score=float(workflow_cfg.get("pre_dock_max_sa", 6.0)),
            skip_sa=not bool(workflow_cfg.get("pre_dock_filter_sa", True)),
        )
        for message in skip_messages:
            logger.warning("Pre-dock filter skipped ligand: %s", message)
        if not filtered:
            raise ValueError("All ligands were filtered out by pre-dock PAINS/SA gates")
        ligands = filtered

    batch_results_path = rel("results", "batch_results.csv")
    # This run has not written a results file yet. Drop a previous CSV so
    # download cannot serve it if we cancel, hit the pipeline lock, or fail
    # before writing a replacement.
    if batch_results_path.is_file():
        batch_results_path.unlink()
    all_rows: list[dict[str, Any]] = []
    completed_ids: set[str] = set()

    if resume:
        checkpoint = load_batch_checkpoint()
        if checkpoint:
            if checkpoint.get("receptor_name") and checkpoint.get("receptor_name") != receptor_name:
                logger.warning(
                    "Checkpoint receptor %s does not match requested %s — starting fresh",
                    checkpoint.get("receptor_name"),
                    receptor_name,
                )
            else:
                if checkpoint.get("results"):
                    all_rows.extend(checkpoint["results"])
                for lid in checkpoint.get("completed_ids") or []:
                    completed_ids.add(str(lid))

    ligand_items = list(ligands.items())
    total = len(ligand_items)
    # 12#2: "partial" means the chunk ran but no score came back for the ligand,
    # so it is unfinished work, not a result. Seeding completed_ids from partial
    # rows made a resume skip exactly the ligands that still had nothing to show.
    completed_ids |= {
        str(row.get("ligand_id")) for row in all_rows if row.get("status") == "success"
    }
    # 04#6: a resumed checkpoint also carries the previous attempt's failed
    # rows. Those ligands are retried below, so keeping their old rows wrote
    # each retried ligand into batch_results.csv twice (once failed, once with
    # its new outcome) and left a "failed" row behind — which made the
    # all-success check at the end false, so the checkpoint was never cleared
    # and the API reported a fully successful resume as failed.
    stale_rows = [row for row in all_rows if str(row.get("ligand_id")) not in completed_ids]
    if stale_rows:
        logger.info(
            "Resume: dropping %d unfinished row(s) from the checkpoint; those ligands are retried",
            len(stale_rows),
        )
        all_rows = [row for row in all_rows if str(row.get("ligand_id")) in completed_ids]

    pending_items = [(lid, smi) for lid, smi in ligand_items if lid not in completed_ids]
    save_batch_checkpoint(
        _checkpoint_payload(
            receptor_name=receptor_name,
            total=total,
            completed_ids=completed_ids,
            remaining_ligands=dict(pending_items),
            results=all_rows,
        )
    )

    done_count = total - len(pending_items)
    chunks = _chunk_items(pending_items, chunk_size)
    for chunk in chunks:
        if is_cancelled():
            remaining = {lid: smi for lid, smi in pending_items if lid not in completed_ids}
            logger.warning("Batch queue cancelled after %d/%d ligand(s)", len(all_rows), total)
            save_batch_checkpoint(
                _checkpoint_payload(
                    receptor_name=receptor_name,
                    total=total,
                    completed_ids=completed_ids,
                    remaining_ligands=remaining,
                    results=all_rows,
                    status="cancelled",
                )
            )
            raise PipelineCancelledError("Batch queue cancelled by user")

        chunk_ligands = dict(chunk)
        chunk_ids = [lid for lid, _ in chunk]
        if progress_callback:
            for lid in chunk_ids:
                progress_callback(done_count, total, lid, "running")

        config = build_config_from_inputs(
            ligands=chunk_ligands,
            receptor_name=receptor_name,
            receptor_info=receptor_info,
            docking_params=params,
            project_name=f"Batch run — {len(chunk_ligands)} ligand(s)",
            workflow=workflow_cfg,
        )
        validation = validate_pipeline_config(config, download_missing_pdb=False)
        if not validation.ok:
            error_text = "; ".join(validation.errors)
            logger.error("Batch chunk validation failed: %s", error_text)
            for ligand_id, smiles in chunk:
                all_rows.append(
                    {"ligand_id": ligand_id, "smiles": smiles, "status": "failed", "error": error_text}
                )
                if progress_callback:
                    done_count += 1
                    progress_callback(done_count, total, ligand_id, "failed")
            remaining = {lid: smi for lid, smi in pending_items if lid not in completed_ids and lid not in chunk_ligands}
            # Failed ligands are not in completed_ids so resume can retry.
            save_batch_checkpoint(
                _checkpoint_payload(
                    receptor_name=receptor_name,
                    total=total,
                    completed_ids=completed_ids,
                    remaining_ligands={
                        **{lid: smi for lid, smi in chunk},
                        **remaining,
                    },
                    results=all_rows,
                    status="paused",
                )
            )
            continue

        with tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False, encoding="utf-8") as handle:
            yaml.safe_dump(config, handle, default_flow_style=False, sort_keys=False)
            temp_config = handle.name

        run_opts = pipeline_options_from_workflow(workflow_cfg, enable_plip=enable_plip, skip_pre_dock_filter=True)
        try:
            run_pipeline(
                config_path=temp_config,
                progress_callback=None,
                reset_cancel=False,
                **run_opts.as_kwargs(),
            )
        except PipelineCancelledError:
            remaining = {lid: smi for lid, smi in pending_items if lid not in completed_ids}
            logger.warning("Batch queue cancelled after %d/%d ligand(s)", len(all_rows), total)
            save_batch_checkpoint(
                _checkpoint_payload(
                    receptor_name=receptor_name,
                    total=total,
                    completed_ids=completed_ids,
                    remaining_ligands=remaining,
                    results=all_rows,
                    status="cancelled",
                )
            )
            raise PipelineCancelledError("Batch queue cancelled by user")
        except PipelineLockError as exc:
            logger.error("Batch aborted — pipeline lock held by another run: %s", exc)
            for ligand_id, smiles in chunk:
                all_rows.append(
                    {"ligand_id": ligand_id, "smiles": smiles, "status": "failed", "error": str(exc)}
                )
            remaining = dict(chunk)
            remaining.update(
                {lid: smi for lid, smi in pending_items if lid not in completed_ids and lid not in chunk_ligands}
            )
            save_batch_checkpoint(
                _checkpoint_payload(
                    receptor_name=receptor_name,
                    total=total,
                    completed_ids=completed_ids,
                    remaining_ligands=remaining,
                    results=all_rows,
                    status="paused",
                )
            )
            if progress_callback:
                for ligand_id, _ in chunk:
                    done_count += 1
                    progress_callback(done_count, total, ligand_id, "failed")
            raise
        except Exception as exc:
            logger.error("Batch chunk failed (%s): %s", ",".join(chunk_ids), exc)
            for ligand_id, smiles in chunk:
                all_rows.append(
                    {"ligand_id": ligand_id, "smiles": smiles, "status": "failed", "error": str(exc)}
                )
                if progress_callback:
                    done_count += 1
                    progress_callback(done_count, total, ligand_id, "failed")
            remaining = {lid: smi for lid, smi in chunk}
            remaining.update(
                {lid: smi for lid, smi in pending_items if lid not in completed_ids and lid not in chunk_ligands}
            )
            save_batch_checkpoint(
                _checkpoint_payload(
                    receptor_name=receptor_name,
                    total=total,
                    completed_ids=completed_ids,
                    remaining_ligands=remaining,
                    results=all_rows,
                    status="paused",
                )
            )
            continue
        finally:
            Path(temp_config).unlink(missing_ok=True)

        screening_csv = rel("results", "docked_poses", receptor_name, f"{receptor_name}_screening_results.csv")
        scores: dict[str, Any] = {}
        unreadable: str | None = None
        if screening_csv.exists():
            try:
                df = pd.read_csv(screening_csv)
                for ligand_id in chunk_ids:
                    match = df[df["ligand_name"] == ligand_id]
                    if not match.empty:
                        value = match.iloc[-1].get("best_affinity")
                        # A row with a blank affinity is no score either.
                        if value is not None and not pd.isna(value):
                            scores[ligand_id] = value
            except Exception as exc:
                unreadable = f"Could not read {screening_csv.name}: {exc}"
                logger.error("Could not read screening results for batch chunk: %s", exc)

        # 12#2: when the screening CSV could not be read, every ligand in the
        # chunk used to come back status="partial" with an empty score, go into
        # completed_ids anyway, and the all-"partial" check at the end cleared
        # the checkpoint -- so a chunk whose outcome was never read presented as
        # a finished run and its ligands were never retried. A chunk we cannot
        # read is not a finished chunk: record it the way the other chunk-level
        # failures above do, leave its ligands queued, and keep the checkpoint.
        if unreadable is not None:
            for ligand_id, smiles in chunk:
                all_rows.append(
                    {
                        "ligand_id": ligand_id,
                        "smiles": smiles,
                        "status": "failed",
                        "error": unreadable,
                    }
                )
                if progress_callback:
                    done_count += 1
                    progress_callback(done_count, total, ligand_id, "failed")
            remaining = {
                lid: smi
                for lid, smi in pending_items
                if lid not in completed_ids and lid not in chunk_ligands
            }
            save_batch_checkpoint(
                _checkpoint_payload(
                    receptor_name=receptor_name,
                    total=total,
                    completed_ids=completed_ids,
                    remaining_ligands={**dict(chunk), **remaining},
                    results=all_rows,
                    status="paused",
                )
            )
            continue

        scoreless: list[str] = []
        for ligand_id, smiles in chunk:
            score = scores.get(ligand_id)
            status = "success"
            if score is None:
                status = "partial"
                scoreless.append(ligand_id)
            all_rows.append(
                {
                    "ligand_id": ligand_id,
                    "smiles": smiles,
                    "status": status,
                    "docking_score_kcal_mol": score,
                }
            )
            # 12#2: a ligand with no score is unfinished work. Marking it
            # complete dropped it from remaining_ligands, so Resume had nothing
            # left to retry and the run read as done with the scores missing.
            if score is not None:
                completed_ids.add(ligand_id)
            if progress_callback:
                done_count += 1
                progress_callback(done_count, total, ligand_id, status)
        if scoreless:
            logger.warning(
                "No docking score for %d of %d ligand(s) in this chunk (%s) — "
                "they stay queued for resume",
                len(scoreless),
                len(chunk),
                ", ".join(scoreless[:10]),
            )

        remaining = {lid: smi for lid, smi in pending_items if lid not in completed_ids}
        save_batch_checkpoint(
            _checkpoint_payload(
                receptor_name=receptor_name,
                total=total,
                completed_ids=completed_ids,
                remaining_ligands=remaining,
                results=all_rows,
                # Mid-run, remaining_ligands is non-empty simply because later
                # chunks have not run yet; what the card needs to say is whether
                # some ligand came back with no score at all.
                status=(
                    "partial"
                    if any(row.get("status") == "partial" for row in all_rows)
                    else None
                ),
            )
        )

    batch_df = pd.DataFrame(all_rows)
    batch_df.to_csv(batch_results_path, index=False)
    # 12#2: "partial" rows carry no score, so a batch holding them has work
    # that was never accounted for. Clearing the checkpoint there deleted the
    # only record of which ligands still need docking.
    if all_rows and all(row.get("status") == "success" for row in all_rows):
        clear_batch_checkpoint()
    return batch_df


def iter_batch_progress(
    ligands: dict[str, str],
    receptor_name: str,
    receptor_info: dict[str, Any],
    enable_plip: bool = True,
) -> Iterator[tuple[int, int, str, str]]:
    """Yield progress tuples while running a batch (for non-Streamlit callers)."""
    progress: list[tuple[int, int, str, str]] = []

    def _callback(current: int, total: int, ligand_id: str, status: str) -> None:
        progress.append((current, total, ligand_id, status))

    run_batch_queue(ligands, receptor_name, receptor_info, enable_plip, progress_callback=_callback)
    yield from progress


def main(argv: list[str] | None = None) -> int:
    """CLI entry for Slurm/cloud batch execution."""
    parser = argparse.ArgumentParser(description="Arene Docking batch queue runner")
    parser.add_argument("--config", help="Batch YAML config from job_submitter")
    parser.add_argument("--ligands-csv", help="CSV with ligand_id,smiles columns")
    parser.add_argument("--s3-input-prefix", help="S3 URI prefix containing batch_config.yaml and ligands.csv")
    parser.add_argument("--receptor-name", required=True, help="Target receptor name")
    parser.add_argument("--no-plip", action="store_true", help="Disable PLIP profiling")
    args = parser.parse_args(argv)

    config_path = args.config
    ligands_csv = args.ligands_csv
    if args.s3_input_prefix:
        from docking_pro.cloud.aws_batch import download_s3_prefix

        with tempfile.TemporaryDirectory(prefix="docking_pro_batch_") as tmp:
            work = Path(tmp)
            download_s3_prefix(args.s3_input_prefix, work)
            config_path = str(work / "batch_config.yaml")
            ligands_csv = str(work / "ligands.csv")
            if not Path(config_path).is_file() or not Path(ligands_csv).is_file():
                logger.error("S3 prefix %s must contain batch_config.yaml and ligands.csv", args.s3_input_prefix)
                return 1
            code = _run_from_paths(
                config_path,
                ligands_csv,
                receptor_name=args.receptor_name,
                enable_plip=not args.no_plip,
            )
            if code != 0:
                return code
            # 10#4: the container's results/ is discarded when the job ends and
            # the submitter imports from the S3 prefix, so the worker is the
            # only thing that can put them there.
            from docking_pro.cloud.aws_batch import (
                ResultsUploadError,
                results_upload_required,
                upload_results_to_s3,
            )

            try:
                upload_results_to_s3(args.s3_input_prefix, rel("results"), args.receptor_name)
            except ResultsUploadError as exc:
                # FAIL SAFE. A job role without s3:PutObject must not turn a
                # partially succeeding job into a totally failing one, so the
                # run's own exit code stands and the worker degrades to exactly
                # what it did before it uploaded anything. The submitter is not
                # left guessing: import_results_from_s3 refuses a prefix with no
                # batch_results.csv in it and says so. A site that would rather
                # fail closed sets DOCKING_PRO_REQUIRE_RESULTS_UPLOAD=1.
                logger.error("%s", exc)
                if results_upload_required():
                    logger.error(
                        "Failing the job because DOCKING_PRO_REQUIRE_RESULTS_UPLOAD is set."
                    )
                    return 1
                logger.error(
                    "The docking run itself succeeded; its results stayed in the container. "
                    "Set DOCKING_PRO_REQUIRE_RESULTS_UPLOAD=1 to fail the job on this instead."
                )
            return code

    if not config_path or not ligands_csv:
        parser.error("Provide --config and --ligands-csv, or --s3-input-prefix")
    return _run_from_paths(
        config_path,
        ligands_csv,
        receptor_name=args.receptor_name,
        enable_plip=not args.no_plip,
    )


def _run_from_paths(
    config_path: str,
    ligands_csv: str,
    *,
    receptor_name: str,
    enable_plip: bool,
) -> int:
    with open(config_path, encoding="utf-8") as handle:
        batch_cfg = yaml.safe_load(handle) or {}

    ligands, errors, _warnings = parse_ligand_csv(ligands_csv)
    if errors:
        for err in errors:
            logger.error(err)
        return 1

    receptor_info = batch_cfg.get("receptor_info") or {}
    run_batch_queue(
        ligands,
        receptor_name=receptor_name,
        receptor_info=receptor_info,
        enable_plip=enable_plip,
        docking_params=batch_cfg.get("docking_params"),
        workflow=batch_cfg.get("workflow"),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
