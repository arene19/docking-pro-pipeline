"""A batch chunk whose scores never arrived is not a finished batch (12#2).

``run_batch_queue`` read each chunk's scores out of
``results/docked_poses/<receptor>/<receptor>_screening_results.csv``. When that
file could not be parsed the exception was swallowed with a ``logger.warning``,
every ligand in the chunk came back ``status="partial"`` with an empty score,
each one was still added to ``completed_ids`` -- so it left
``remaining_ligands`` -- and the tail check accepted ``partial`` as a finished
state and deleted the checkpoint. The API reports ``outcome="completed"``
unless a row's status is exactly ``"failed"``
(``api/batch_routes.py`` ``_batch_worker``), so the lab saw a finished run, no
scores, and nothing left to resume: the docking had to be paid for twice.

A ligand is finished when it has a score. Anything else stays queued and the
checkpoint stays on disk, which is what the "Checkpoint found - Resume or
clear" card in ``ui/components/batch_run.py`` exists for.
"""

from __future__ import annotations

import pandas as pd
import pytest

from docking_pro.batch.queue_runner import load_batch_checkpoint, run_batch_queue
from docking_pro.paths import clear_paths_cache, get_project_root, rel, set_active_station
from docking_pro.workspace.manager import create_station, delete_station

RECEPTOR = "T1"
RECEPTOR_INFO = {"pdb_id": "6WV3", "chain": "A", "active": True}


@pytest.fixture
def batch_station(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    clear_paths_cache()
    station_id = create_station("BatchPartialScore")
    set_active_station(station_id)
    rel("config", "default.yaml").parent.mkdir(parents=True, exist_ok=True)
    rel("config", "default.yaml").write_text(
        "project_name: Batch\nworkflow:\n  pre_dock_filter_pains: false\n"
        "docking_params:\n  num_conformers: 1\nreceptors: {}\nligands: {}\n",
        encoding="utf-8",
    )
    yield tmp_path
    set_active_station(None)
    delete_station(station_id)


def _screening_csv():
    return rel("results", "docked_poses", RECEPTOR, f"{RECEPTOR}_screening_results.csv")


def _stub_pipeline(monkeypatch, writer):
    """Replace run_pipeline with one that writes whatever ``writer`` produces."""
    from docking_pro.pipeline.dry_run import DryRunResult

    def fake_pipeline(**kwargs):
        path = _screening_csv()
        path.parent.mkdir(parents=True, exist_ok=True)
        writer(path)
        return {}

    monkeypatch.setattr("docking_pro.batch.queue_runner.run_pipeline", fake_pipeline)
    monkeypatch.setattr(
        "docking_pro.batch.queue_runner.validate_pipeline_config",
        lambda *a, **k: DryRunResult(messages=["ok"]),
    )


def _run(ligands):
    return run_batch_queue(
        ligands,
        receptor_name=RECEPTOR,
        receptor_info=RECEPTOR_INFO,
        enable_plip=False,
        workflow={"pre_dock_filter_pains": False},
        skip_pre_dock_filter=True,
    )


def _scored(path, rows):
    pd.DataFrame(rows).to_csv(path, index=False)


def test_unreadable_screening_csv_keeps_the_checkpoint(batch_station, monkeypatch) -> None:
    """A write cut short by a crash or a full disk leaves a zero-byte CSV."""
    _stub_pipeline(monkeypatch, lambda path: path.write_bytes(b""))

    df = _run({"lig_a": "CCO", "lig_b": "CCN"})

    assert set(df["status"]) == {"failed"}, (
        "an unread chunk reported as success/partial makes the API answer "
        f"outcome=completed: {df.to_dict(orient='records')}"
    )
    assert df["error"].iloc[0], "the row must carry why the scores could not be read"
    checkpoint = load_batch_checkpoint()
    assert checkpoint is not None, "the only record of what still needs docking was deleted"
    assert set(checkpoint["remaining_ligands"]) == {"lig_a", "lig_b"}
    assert checkpoint["completed_ids"] == []


def test_unparseable_screening_csv_keeps_the_checkpoint(batch_station, monkeypatch) -> None:
    """Same for a CSV that is not text at all."""
    _stub_pipeline(monkeypatch, lambda path: path.write_bytes(bytes(range(256)) * 4))

    df = _run({"lig_a": "CCO"})

    assert set(df["status"]) == {"failed"}
    assert load_batch_checkpoint() is not None


def test_screening_csv_without_a_ligand_column_keeps_the_checkpoint(batch_station, monkeypatch) -> None:
    """A CSV that parses but is the wrong shape must not read as a clean run."""
    _stub_pipeline(monkeypatch, lambda path: path.write_text("a,b\n1,2\n", encoding="utf-8"))

    df = _run({"lig_a": "CCO"})

    assert set(df["status"]) == {"failed"}
    assert load_batch_checkpoint() is not None


def test_ligand_without_a_score_stays_queued_for_resume(batch_station, monkeypatch) -> None:
    """The CSV is readable and one ligand simply is not in it."""
    _stub_pipeline(
        monkeypatch,
        lambda path: _scored(path, [{"ligand_name": "lig_a", "best_affinity": -7.4}]),
    )

    df = _run({"lig_a": "CCO", "lig_b": "CCN"})

    by_id = {row["ligand_id"]: row for row in df.to_dict(orient="records")}
    assert by_id["lig_a"]["status"] == "success"
    assert by_id["lig_b"]["status"] == "partial"
    checkpoint = load_batch_checkpoint()
    assert checkpoint is not None, "a batch with an unscored ligand is not finished"
    assert set(checkpoint["remaining_ligands"]) == {"lig_b"}, (
        "the unscored ligand must still be queued, or Resume has nothing to retry"
    )
    assert checkpoint["completed_ids"] == ["lig_a"]


def test_blank_affinity_is_not_a_score(batch_station, monkeypatch) -> None:
    """A row with an empty best_affinity carries no result either."""
    _stub_pipeline(
        monkeypatch,
        lambda path: _scored(
            path,
            [
                {"ligand_name": "lig_a", "best_affinity": -7.4},
                {"ligand_name": "lig_b", "best_affinity": None},
            ],
        ),
    )

    df = _run({"lig_a": "CCO", "lig_b": "CCN"})

    by_id = {row["ligand_id"]: row for row in df.to_dict(orient="records")}
    assert by_id["lig_b"]["status"] == "partial", (
        "a NaN affinity passed the `score is None` test and was called a success"
    )
    checkpoint = load_batch_checkpoint()
    assert checkpoint is not None
    assert set(checkpoint["remaining_ligands"]) == {"lig_b"}


def test_fully_scored_batch_still_clears_the_checkpoint(batch_station, monkeypatch) -> None:
    """The fix must not leave a resumable checkpoint behind a clean run."""
    _stub_pipeline(
        monkeypatch,
        lambda path: _scored(
            path,
            [
                {"ligand_name": "lig_a", "best_affinity": -7.4},
                {"ligand_name": "lig_b", "best_affinity": -6.1},
            ],
        ),
    )

    df = _run({"lig_a": "CCO", "lig_b": "CCN"})

    assert set(df["status"]) == {"success"}
    assert load_batch_checkpoint() is None, "a fully scored batch has nothing left to resume"


def test_resume_retries_the_ligand_that_had_no_score(batch_station, monkeypatch) -> None:
    """End to end: the unscored ligand is re-docked and then finishes."""
    attempts: list[tuple[str, ...]] = []

    def writer(path):
        existing = (
            pd.read_csv(path).to_dict(orient="records")
            if path.is_file() and path.stat().st_size
            else []
        )
        scored = {str(row["ligand_name"]) for row in existing}
        # First pass scores lig_a only; once lig_a is on file, score lig_b too.
        if "lig_a" not in scored:
            existing.append({"ligand_name": "lig_a", "best_affinity": -7.4})
        else:
            existing.append({"ligand_name": "lig_b", "best_affinity": -6.1})
        attempts.append(tuple(sorted({str(row["ligand_name"]) for row in existing})))
        _scored(path, existing)

    _stub_pipeline(monkeypatch, writer)

    _run({"lig_a": "CCO", "lig_b": "CCN"})
    assert set(load_batch_checkpoint()["remaining_ligands"]) == {"lig_b"}

    resumed = run_batch_queue(
        {"lig_a": "CCO", "lig_b": "CCN"},
        receptor_name=RECEPTOR,
        receptor_info=RECEPTOR_INFO,
        enable_plip=False,
        workflow={"pre_dock_filter_pains": False},
        skip_pre_dock_filter=True,
        resume=True,
    )

    assert len(attempts) == 2, "lig_b must actually be re-docked on resume"
    by_id = {row["ligand_id"]: row for row in resumed.to_dict(orient="records")}
    assert by_id["lig_b"]["status"] == "success"
    assert load_batch_checkpoint() is None
