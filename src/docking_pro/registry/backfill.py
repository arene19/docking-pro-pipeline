"""One-shot backfill: index the runs a station already has.

The registry is only useful on day one if it knows about yesterday's work, so
this walks ``workspaces/<station>/runs/<run_id>/`` and records every ligand it
finds in a screening CSV.

Resumable and idempotent
------------------------
Each run's CSV set gets a fingerprint (path, size, mtime). The fingerprint is
stored in ``registry_meta`` under ``backfill:run:<run_id>``, so a second pass
skips runs whose artefacts have not changed and re-indexes the ones that have.
Even without the checkpoint the result would be identical — observations are
keyed on ``(compound, run, target, ligand name)`` and upserted — so an
interrupted backfill can simply be run again.

Where the SMILES come from
--------------------------
A normal run's ``<target>_screening_results.csv`` has ``ligand_name, target_name,
best_affinity, ...`` and **no SMILES column**, so reading the CSV alone indexed nothing
and said nothing (tier test 2.23). The structure a ligand was docked as is in the run's
own ``config_snapshot.yaml`` (``ligands: <name>: {smiles: ...}``), written when the run
folder was created and kept through retention purges. A CSV that does carry a SMILES
column still wins; the snapshot fills in the rows that have none. A row with no SMILES
in either place is counted and reported, never dropped without a word.

Nothing here writes to a run folder, and nothing in a run folder is changed:
the backfill only reads.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import yaml

from docking_pro.db.workspace_db import station_registry_connection
from docking_pro.logging_config import get_logger
from docking_pro.paths import station_root, validate_station_id
from docking_pro.registry.identity import CompoundIdentityError, compound_identity
from docking_pro.registry.store import record_observation, set_meta

logger = get_logger(__name__)

_CHECKPOINT_PREFIX = "backfill:run:"
# Bump when a run would index differently from what its checkpoint recorded. v2: the
# SMILES also come from config_snapshot.yaml. A run indexed before that (0 compounds, but
# checkpointed as "up to date") has no version in its checkpoint, so it is read again.
_CHECKPOINT_VERSION = 2


@dataclass
class BackfillReport:
    station_id: str
    runs_seen: int = 0
    runs_indexed: int = 0
    runs_skipped: int = 0
    compounds_registered: int = 0
    observations: int = 0
    unparseable: int = 0
    rows_without_smiles: int = 0
    problems: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "station_id": self.station_id,
            "runs_seen": self.runs_seen,
            "runs_indexed": self.runs_indexed,
            "runs_skipped": self.runs_skipped,
            "compounds_registered": self.compounds_registered,
            "observations": self.observations,
            "unparseable": self.unparseable,
            "rows_without_smiles": self.rows_without_smiles,
            "problems": self.problems[:50],
        }


def _run_dirs(station_id: str) -> list[Path]:
    runs_root = station_root(station_id) / "runs"
    if not runs_root.is_dir():
        return []
    return sorted(path for path in runs_root.iterdir() if path.is_dir())


def _screening_csvs(run_dir: Path) -> list[Path]:
    # The same artefact discovery the ELN push uses, so the registry and the
    # ELN never disagree about which CSVs belong to a run.
    from docking_pro.integrations.eln.payload import _collect_csvs

    return _collect_csvs([run_dir / "docked_poses", run_dir])


def _snapshot_smiles(run_dir: Path) -> dict[str, str]:
    """``ligand name -> SMILES`` from the run's ``config_snapshot.yaml`` (empty if unreadable)."""
    path = run_dir / "config_snapshot.yaml"
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        if path.exists():
            logger.warning("Could not read %s for the compound registry: %s", path, exc)
        return {}
    ligands = data.get("ligands") if isinstance(data, dict) else None
    out: dict[str, str] = {}
    if isinstance(ligands, dict):
        for name, info in ligands.items():
            raw = info.get("smiles") if isinstance(info, dict) else info
            if isinstance(raw, str) and raw.strip():
                out[str(name).strip()] = raw.strip()
    return out


def _fingerprint(paths: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in sorted(paths, key=lambda item: str(item)):
        try:
            stat = path.stat()
        except OSError:
            continue
        digest.update(str(path.name).encode("utf-8"))
        digest.update(str(stat.st_size).encode("utf-8"))
        digest.update(str(int(stat.st_mtime)).encode("utf-8"))
    return digest.hexdigest()


def _target_for(csv_path: Path, row_target: str | None) -> str:
    """Target name: the row's own column, else the CSV's name, else its folder.

    Poses are written to ``docked_poses/<target>/<target>_screening_results.csv``,
    so the file name carries the target even when the column is absent.
    """
    if row_target:
        return str(row_target).strip()
    name = csv_path.name
    suffix = "_screening_results.csv"
    if name.endswith(suffix) and len(name) > len(suffix):
        return name[: -len(suffix)]
    parent = csv_path.parent.name
    if parent and parent not in {"docked_poses", "results", "runs"}:
        return parent
    return ""


def _pose_path(csv_path: Path, ligand_name: str, target: str, station_dir: Path) -> str | None:
    if not ligand_name or not target:
        return None
    candidate = csv_path.parent / f"{ligand_name}_{target}_docked.pdbqt"
    if not candidate.is_file():
        return None
    try:
        return str(candidate.relative_to(station_dir)).replace("\\", "/")
    except ValueError:
        return str(candidate)


def _mirror_backfilled_to_team_index(station_id: str, identities: dict[str, Any]) -> None:
    """Best-effort Enterprise cross-project edge for everything just indexed."""
    if not identities:
        return
    from docking_pro.registry.store import _mirror_to_team_index

    for identity in identities.values():
        _mirror_to_team_index(station_id, identity)


def backfill_station(
    station_id: str,
    *,
    force: bool = False,
    progress: Callable[[str], None] | None = None,
) -> BackfillReport:
    """Index every run under this station. Safe to call repeatedly."""
    station_id = validate_station_id(station_id)
    report = BackfillReport(station_id=station_id)
    station_dir = station_root(station_id)
    # Every identity touched this pass, for the Enterprise cross-project index.
    # record_observation skips that mirror when it is handed a connection, so
    # the backfill does it once at the end rather than per row.
    mirrored: dict[str, Any] = {}

    from docking_pro.integrations.eln.payload import _read_csv_rows, _row_to_ligand

    for run_dir in _run_dirs(station_id):
        run_id = run_dir.name
        report.runs_seen += 1
        csvs = _screening_csvs(run_dir)
        if not csvs:
            report.runs_skipped += 1
            continue
        fingerprint = _fingerprint(csvs)
        checkpoint_key = f"{_CHECKPOINT_PREFIX}{run_id}"
        with station_registry_connection(station_id) as conn:
            row = conn.execute(
                "SELECT value FROM registry_meta WHERE key = ?", (checkpoint_key,)
            ).fetchone()
        if row is not None and not force:
            try:
                previous = json.loads(str(row["value"]))
            except (TypeError, ValueError):
                previous = {}
            if (
                previous.get("fingerprint") == fingerprint
                and previous.get("version") == _CHECKPOINT_VERSION
            ):
                report.runs_skipped += 1
                continue

        if progress:
            progress(f"Indexing run {run_id}…")

        seen_keys: set[str] = set()
        observations = 0
        without_smiles = 0
        snapshot_smiles = _snapshot_smiles(run_dir)
        with station_registry_connection(station_id) as conn:
            for csv_path in csvs:
                for raw_row in _read_csv_rows(csv_path):
                    ligand = _row_to_ligand(raw_row, redact_smiles=False)
                    if ligand is None:
                        continue
                    smiles = ligand.smiles or snapshot_smiles.get(ligand.ligand_name)
                    if not smiles:
                        without_smiles += 1
                        continue
                    try:
                        identity = compound_identity(smiles)
                    except CompoundIdentityError as exc:
                        report.unparseable += 1
                        if len(report.problems) < 50:
                            report.problems.append(f"{run_id}/{ligand.ligand_name}: {exc}")
                        continue
                    target = _target_for(csv_path, ligand.target)
                    record_observation(
                        station_id,
                        identity=identity,
                        run_id=run_id,
                        target=target,
                        ligand_name=ligand.ligand_name,
                        score=ligand.best_affinity,
                        cnn_affinity=ligand.best_cnn_affinity,
                        pose_path=_pose_path(csv_path, ligand.ligand_name, target, station_dir),
                        conn=conn,
                    )
                    seen_keys.add(identity.inchikey)
                    mirrored.setdefault(identity.inchikey, identity)
                    observations += 1

        report.runs_indexed += 1
        report.observations += observations
        report.compounds_registered += len(seen_keys)
        if without_smiles:
            report.rows_without_smiles += without_smiles
            if len(report.problems) < 50:
                report.problems.append(
                    f"{run_id}: {without_smiles} result row(s) have no SMILES, in the results CSV "
                    "or in the run's config snapshot, so they are not in the registry"
                )
        set_meta(
            station_id,
            checkpoint_key,
            json.dumps(
                {
                    "fingerprint": fingerprint,
                    "observations": observations,
                    "version": _CHECKPOINT_VERSION,
                },
                sort_keys=True,
            ),
        )

    _mirror_backfilled_to_team_index(station_id, mirrored)

    logger.info(
        "Compound registry backfill for %s: %s runs indexed, %s skipped, %s observations",
        station_id,
        report.runs_indexed,
        report.runs_skipped,
        report.observations,
    )
    return report


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        description="Index existing docking runs into the compound registry."
    )
    parser.add_argument("station_id", help="Docking Station (project) to index")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-index every run, ignoring the per-run checkpoints",
    )
    args = parser.parse_args(argv)
    report = backfill_station(args.station_id, force=args.force, progress=print)
    print(json.dumps(report.to_dict(), indent=2))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
