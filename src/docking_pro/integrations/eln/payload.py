"""Shared hit-export payload for ELN/LIMS connectors."""

from __future__ import annotations

import csv
import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from docking_pro.logging_config import get_logger

logger = get_logger(__name__)

ELN_MAX_LIGANDS_ENV = "DOCKING_PRO_ELN_MAX_LIGANDS"
_DEFAULT_MAX_LIGANDS = 100
_SCHEMA_VERSION = 1
_SOURCE = "arene_docking"
_DRY_RUN_SOURCE = "arene_docking_eln_dryrun"
_DRY_RUN_RUN_ID = "ELN_DRYRUN_SAMPLE"
_DRY_RUN_STATION_ID = "eln_dryrun_station"
_DRY_RUN_PROJECT = "ELN dry-run (integration test — not a real docking result)"
_DEFAULT_DRY_RUN_LIGANDS = 2
_MAX_DRY_RUN_LIGANDS = 3

_LIGAND_NAME_COLS = ("ligand_name", "Ligand", "ligand", "name")
_AFFINITY_COLS = ("best_affinity", "affinity", "vina_score")
_CNN_AFFINITY_COLS = ("best_cnn_affinity", "cnn_affinity")
_TARGET_COLS = ("target_name", "Target", "target", "receptor")
_SMILES_COLS = ("SMILES", "smiles", "Smiles")
_INTERACTIONS_COLS = ("interactions_summary", "interactions", "plip_summary")


@dataclass
class HitLigand:
    ligand_name: str
    smiles: str | None = None
    best_affinity: float | None = None
    best_cnn_affinity: float | None = None
    target: str | None = None
    interactions_summary: str | None = None


@dataclass
class HitExportPayload:
    station_id: str
    run_id: str
    project_name: str | None = None
    user_id: str | None = None
    completed_at: str = ""
    ligands: list[HitLigand] = field(default_factory=list)
    source: str = _SOURCE
    schema_version: int = _SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_run_artifacts(
        cls,
        station_id: str,
        run_id: str,
        *,
        project_name: str | None = None,
        user_id: str | None = None,
        manifest_path: str | Path | None = None,
        manifest: dict[str, Any] | None = None,
        max_ligands: int | None = None,
    ) -> HitExportPayload:
        """Build a payload from screening CSVs / run manifest (best-effort)."""
        resolved_manifest = manifest if manifest is not None else _load_manifest(manifest_path)
        run_dir = _resolve_run_dir(run_id, manifest_path=manifest_path, manifest=resolved_manifest)
        limit = max_ligands if max_ligands is not None else _max_ligands_from_env()
        redact = _smiles_redaction_enabled()

        project = project_name
        completed_at = datetime.now(timezone.utc).isoformat()
        if resolved_manifest:
            project = project or resolved_manifest.get("project_name")
            completed_raw = str(resolved_manifest.get("completed_at") or "").strip()
            if completed_raw:
                completed_at = completed_raw

        ligands = _load_ligands_from_artifacts(run_dir, limit=limit, redact_smiles=redact)
        return cls(
            station_id=station_id or "unknown",
            run_id=run_id,
            project_name=project,
            user_id=user_id,
            completed_at=completed_at,
            ligands=ligands,
        )


def build_eln_dry_run_payload(
    *,
    ligand_count: int = _DEFAULT_DRY_RUN_LIGANDS,
    station_id: str | None = None,
) -> HitExportPayload:
    """Tiny synthetic payload for Admin Benchling dry-run (no real docking run).

    Ligands are labeled ``ELN_DRYRUN_01``… and ``source`` is
    ``arene_docking_eln_dryrun`` so rows are obvious in the customer tenant.
    """
    count = max(1, min(int(ligand_count), _MAX_DRY_RUN_LIGANDS))
    # Fixed demo affinities / SMILES — not scientific results.
    demo_rows = (
        ("CCO", -8.5, -7.2, "DEMO_TARGET", "ELN dry-run sample (not a docking hit)"),
        ("CCN", -7.1, -6.4, "DEMO_TARGET", "ELN dry-run sample (not a docking hit)"),
        ("CCC", -6.0, None, "DEMO_TARGET", "ELN dry-run sample (not a docking hit)"),
    )
    ligands = [
        HitLigand(
            ligand_name=f"ELN_DRYRUN_{idx:02d}",
            smiles=smiles,
            best_affinity=affinity,
            best_cnn_affinity=cnn,
            target=target,
            interactions_summary=summary,
        )
        for idx, (smiles, affinity, cnn, target, summary) in enumerate(
            demo_rows[:count], start=1
        )
    ]
    return HitExportPayload(
        station_id=(station_id or _DRY_RUN_STATION_ID).strip() or _DRY_RUN_STATION_ID,
        run_id=_DRY_RUN_RUN_ID,
        project_name=_DRY_RUN_PROJECT,
        completed_at=datetime.now(timezone.utc).isoformat(),
        ligands=ligands,
        source=_DRY_RUN_SOURCE,
    )


def _max_ligands_from_env() -> int:
    raw = os.environ.get(ELN_MAX_LIGANDS_ENV, "").strip()
    if not raw:
        return _DEFAULT_MAX_LIGANDS
    try:
        value = int(raw)
    except ValueError:
        return _DEFAULT_MAX_LIGANDS
    return max(value, 0)


def _smiles_redaction_enabled() -> bool:
    """Omit SMILES when API job redaction is on (no shared helper outside api/)."""
    return os.environ.get("DOCKING_PRO_API_REDACT_JOBS", "").strip().lower() in {
        "1",
        "true",
        "yes",
    }


def _load_manifest(manifest_path: str | Path | None) -> dict[str, Any] | None:
    if not manifest_path:
        return None
    try:
        return json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError):
        return None


def _resolve_run_dir(
    run_id: str,
    *,
    manifest_path: str | Path | None,
    manifest: dict[str, Any] | None,
) -> Path | None:
    if manifest_path:
        path = Path(manifest_path)
        if path.name == "manifest.json" and path.parent.is_dir():
            return path.parent
    if manifest:
        artifact = str(manifest.get("artifact_dir") or "").strip()
        if artifact:
            candidate = Path(artifact)
            if candidate.is_dir():
                return candidate
    try:
        from docking_pro.paths import rel

        candidate = rel("runs", run_id)
        if candidate.is_dir():
            return candidate
    except Exception:
        pass
    return None


def _first_col(row: dict[str, Any], candidates: tuple[str, ...]) -> Any:
    lower_map = {str(k).lower(): k for k in row}
    for name in candidates:
        if name in row and row[name] not in (None, ""):
            return row[name]
        key = lower_map.get(name.lower())
        if key is not None and row[key] not in (None, ""):
            return row[key]
    return None


def _to_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _row_to_ligand(row: dict[str, Any], *, redact_smiles: bool) -> HitLigand | None:
    name_val = _first_col(row, _LIGAND_NAME_COLS)
    if name_val is None:
        return None
    smiles: str | None = None
    if not redact_smiles:
        raw_smiles = _first_col(row, _SMILES_COLS)
        if raw_smiles is not None:
            smiles = str(raw_smiles).strip() or None
    interactions = _first_col(row, _INTERACTIONS_COLS)
    target = _first_col(row, _TARGET_COLS)
    return HitLigand(
        ligand_name=str(name_val).strip(),
        smiles=smiles,
        best_affinity=_to_float(_first_col(row, _AFFINITY_COLS)),
        best_cnn_affinity=_to_float(_first_col(row, _CNN_AFFINITY_COLS)),
        target=str(target).strip() if target is not None else None,
        interactions_summary=str(interactions).strip() if interactions is not None else None,
    )


def _collect_csvs(roots: list[Path]) -> list[Path]:
    paths: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        if not root.is_dir():
            continue
        for pattern in ("*_screening_results.csv", "screening_results.csv"):
            matches = root.rglob(pattern) if "*" in pattern else root.glob(pattern)
            for csv_path in sorted(matches):
                key = str(csv_path.resolve())
                if key in seen:
                    continue
                seen.add(key)
                paths.append(csv_path)
    return paths


def _iter_screening_csvs(run_dir: Path | None) -> list[Path]:
    """Only this run's CSVs. Never the live ``results/`` tree (11#5).

    This used to fall back to ``results/docked_poses`` and ``results/`` whenever
    the run folder held no ``*_screening_results.csv`` — a run that scored
    nothing, an archive copy that failed and was only logged, a manual push of a
    run whose folder has since gone. Those directories are shared and
    cumulative, so the fallback took whatever the station happened to hold and
    pushed it to Benchling, CDD or Dotmatics **labelled with this run_id**. The
    ELN is a system of record and that is a wrong record in it, written by a
    feature whose whole job is provenance; it is worse than a push that carries
    nothing, which is at least visibly empty.

    So: no run folder, or no CSVs in it, means no ligands.
    """
    if run_dir is None:
        logger.warning(
            "ELN push: no run folder resolved — sending no ligands rather than live results"
        )
        return []
    from_run = _collect_csvs([run_dir / "docked_poses", run_dir])
    if not from_run:
        logger.warning(
            "ELN push: run folder %s holds no screening CSV — sending no ligands", run_dir
        )
    return from_run


def _read_csv_rows(path: Path) -> list[dict[str, Any]]:
    try:
        with path.open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            return [dict(row) for row in reader]
    except (OSError, csv.Error) as exc:
        logger.warning("Could not read screening CSV %s: %s", path, exc)
        return []


def _load_ligands_from_artifacts(
    run_dir: Path | None,
    *,
    limit: int,
    redact_smiles: bool,
) -> list[HitLigand]:
    if limit <= 0:
        return []

    ligands: list[HitLigand] = []
    for csv_path in _iter_screening_csvs(run_dir):
        for row in _read_csv_rows(csv_path):
            ligand = _row_to_ligand(row, redact_smiles=redact_smiles)
            if ligand is None:
                continue
            # Infer target from parent folder name when column missing.
            if not ligand.target and csv_path.parent.name and csv_path.parent.name != "docked_poses":
                if csv_path.parent.name not in {"results", "runs"}:
                    ligand.target = csv_path.parent.name
            ligands.append(ligand)

    # Prefer better (more negative) affinities first; unknowns last.
    def _sort_key(item: HitLigand) -> tuple[int, float]:
        if item.best_affinity is None:
            return (1, 0.0)
        return (0, item.best_affinity)

    ligands.sort(key=_sort_key)
    return ligands[:limit]
