"""A run archive must never carry another run's poses as its own (12#3).

``_archive_target_poses`` scopes poses with
``results/docked_poses/<target>/<target>_screening_results.csv``. When that CSV
could not be used -- missing, unreadable, or an older copy with no ``run_id``
column -- ``wanted`` fell back to ``None`` and **every** pose in the station's
cumulative ``docked_poses`` tree was copied into this run's folder, with a
``logger.warning`` as the only trace. The run folder is what
``/runs/{run_id}/download`` serves and what a scientist keeps beside a paper,
so a neighbouring project's poses then read as this run's results.

11#13 (tests/test_analysis_filters_pr17.py) covers the scoped path. These cover
the fallback: poses that cannot be shown to belong to this run stay out of the
archive and are named in ``ARCHIVE_INCOMPLETE.txt``. Nothing is lost -- they are
still in ``results/docked_poses/``.
"""

from __future__ import annotations

import pandas as pd
import pytest

from docking_pro.paths import clear_paths_cache, get_project_root, rel, set_active_station
from docking_pro.workflow import run_manager
from docking_pro.workflow.run_manager import archive_run_outputs
from docking_pro.workspace.manager import create_station, delete_station

# Resolved at import so this module still collects against a tree that predates
# the fix, and so these read as test failures rather than a collection error.
ARCHIVE_NOTE_NAME = getattr(run_manager, "ARCHIVE_NOTE_NAME", "ARCHIVE_INCOMPLETE.txt")

THIS_RUN = "run_B"
OTHER_RUN = "run_A"


@pytest.fixture
def station(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    clear_paths_cache()
    station_id = create_station("RunArchiveScope")
    set_active_station(station_id)
    yield tmp_path
    set_active_station(None)
    delete_station(station_id)


def _poses_dir():
    poses = rel("results", "docked_poses", "T")
    poses.mkdir(parents=True, exist_ok=True)
    (poses / "mine_T_docked.pdbqt").write_text("MODEL mine\n", encoding="utf-8")
    (poses / "theirs_T_docked.pdbqt").write_text("MODEL theirs\n", encoding="utf-8")
    return poses


def _run_dir():
    run_dir = rel("runs", THIS_RUN)
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_dir


def _archived_poses(run_dir):
    target = run_dir / "docked_poses" / "T"
    if not target.is_dir():
        return set()
    return {path.name for path in target.iterdir() if path.suffix == ".pdbqt"}


@pytest.mark.parametrize(
    "shape, write_csv",
    [
        ("no screening CSV at all", None),
        ("a screening CSV truncated to nothing", lambda path: path.write_bytes(b"")),
        (
            "an older screening CSV with no run_id column",
            lambda path: pd.DataFrame(
                [
                    {"ligand_name": "mine", "docked_pdbqt": "mine_T_docked.pdbqt"},
                    {"ligand_name": "theirs", "docked_pdbqt": "theirs_T_docked.pdbqt"},
                ]
            ).to_csv(path, index=False),
        ),
        (
            "a screening CSV with no docked_pdbqt column",
            lambda path: pd.DataFrame(
                [
                    {"ligand_name": "mine", "run_id": THIS_RUN},
                    {"ligand_name": "theirs", "run_id": OTHER_RUN},
                ]
            ).to_csv(path, index=False),
        ),
    ],
)
def test_unscopable_poses_are_left_out_and_declared(station, shape, write_csv) -> None:
    poses = _poses_dir()
    if write_csv is not None:
        write_csv(poses / "T_screening_results.csv")
    run_dir = _run_dir()

    archive_run_outputs(run_dir)

    assert "theirs_T_docked.pdbqt" not in _archived_poses(run_dir), (
        f"with {shape}, another run's pose was filed as this run's record"
    )
    note = run_dir / ARCHIVE_NOTE_NAME
    assert note.is_file(), f"with {shape}, the archive is short and says nothing about it"
    text = note.read_text(encoding="utf-8")
    assert "theirs_T_docked.pdbqt" in text, text
    assert "results/docked_poses/T" in text, "the note must say where the poses still are"
    # The originals are untouched: this is about the copy, not the data.
    assert (poses / "theirs_T_docked.pdbqt").is_file()
    assert (poses / "mine_T_docked.pdbqt").is_file()


def test_scoped_run_still_archives_its_own_poses_and_leaves_no_note(station) -> None:
    """The fix must not make every archive incomplete (guards 11#13's path)."""
    poses = _poses_dir()
    pd.DataFrame(
        [
            {"ligand_name": "mine", "run_id": THIS_RUN, "docked_pdbqt": str(poses / "mine_T_docked.pdbqt")},
            {"ligand_name": "theirs", "run_id": OTHER_RUN, "docked_pdbqt": str(poses / "theirs_T_docked.pdbqt")},
        ]
    ).to_csv(poses / "T_screening_results.csv", index=False)
    run_dir = _run_dir()

    archive_run_outputs(run_dir)

    assert _archived_poses(run_dir) == {"mine_T_docked.pdbqt"}
    assert not (run_dir / ARCHIVE_NOTE_NAME).exists(), "a fully scoped archive needs no caveat"
    archived_csv = pd.read_csv(run_dir / "docked_poses" / "T" / "T_screening_results.csv")
    assert set(archived_csv["run_id"].astype(str)) == {THIS_RUN}


def test_unscopable_screening_csv_is_declared_as_holding_other_runs(station) -> None:
    """A whole-copied cumulative CSV must be flagged, not passed off as this run's."""
    poses = _poses_dir()
    pd.DataFrame(
        [
            {"ligand_name": "mine", "docked_pdbqt": "mine_T_docked.pdbqt", "best_affinity": -7.4},
            {"ligand_name": "theirs", "docked_pdbqt": "theirs_T_docked.pdbqt", "best_affinity": -8.9},
        ]
    ).to_csv(poses / "T_screening_results.csv", index=False)
    run_dir = _run_dir()

    archive_run_outputs(run_dir)

    text = (run_dir / ARCHIVE_NOTE_NAME).read_text(encoding="utf-8")
    assert "T_screening_results.csv" in text
    assert "other runs" in text, text


def test_a_later_clean_archive_drops_a_stale_note(station) -> None:
    """Re-archiving a run folder that has since been scoped must not keep the caveat."""
    poses = _poses_dir()
    run_dir = _run_dir()
    archive_run_outputs(run_dir)
    assert (run_dir / ARCHIVE_NOTE_NAME).is_file()

    pd.DataFrame(
        [
            {"ligand_name": "mine", "run_id": THIS_RUN, "docked_pdbqt": str(poses / "mine_T_docked.pdbqt")},
            {"ligand_name": "theirs", "run_id": OTHER_RUN, "docked_pdbqt": str(poses / "theirs_T_docked.pdbqt")},
        ]
    ).to_csv(poses / "T_screening_results.csv", index=False)
    archive_run_outputs(run_dir)

    assert not (run_dir / ARCHIVE_NOTE_NAME).exists()
    assert _archived_poses(run_dir) == {"mine_T_docked.pdbqt"}
