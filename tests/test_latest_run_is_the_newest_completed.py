"""KNOWN-PROBLEMS #23(b): "latest run" skips runs that failed, were cancelled or are running."""

from __future__ import annotations

import json


def _run(root, name: str, status: str | None) -> None:
    folder = root / "runs" / name
    folder.mkdir(parents=True)
    if status is not None:
        (folder / "manifest.json").write_text(json.dumps({"status": status}), encoding="utf-8")


def _latest(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root
    from docking_pro.workflow.results_view import latest_run_id

    get_project_root.cache_clear()
    clear_paths_cache()
    return latest_run_id()


def test_a_cancelled_newest_run_does_not_hide_the_last_good_one(tmp_path, monkeypatch) -> None:
    _run(tmp_path, "run_20270101_010000", "completed")
    _run(tmp_path, "run_20270101_020000", "failed")
    _run(tmp_path, "run_20270101_030000", "cancelled")
    assert _latest(tmp_path, monkeypatch) == "run_20270101_010000"


def test_the_newest_completed_run_wins_over_an_older_completed_one(tmp_path, monkeypatch) -> None:
    _run(tmp_path, "run_20270101_010000", "completed")
    _run(tmp_path, "run_20270101_020000", "completed")
    assert _latest(tmp_path, monkeypatch) == "run_20270101_020000"


def test_with_no_completed_run_there_is_no_latest_run(tmp_path, monkeypatch) -> None:
    """Decided 2027-01-01: no fall-back to a failed or cancelled run; the callers' empty state shows."""
    _run(tmp_path, "run_20270101_010000", "failed")
    _run(tmp_path, "run_20270101_020000", "cancelled")
    assert _latest(tmp_path, monkeypatch) is None


def test_a_run_that_is_still_going_is_never_the_latest_run(tmp_path, monkeypatch) -> None:
    """Decided 2027-01-01: running is not completed; the last good run stays the default."""
    _run(tmp_path, "run_20270101_010000", "completed")
    _run(tmp_path, "run_20270101_020000", "in_progress")
    _run(tmp_path, "run_20270101_030000", None)  # no manifest yet: reported as in_progress
    assert _latest(tmp_path, monkeypatch) == "run_20270101_010000"


def test_a_first_run_still_going_leaves_the_results_empty(tmp_path, monkeypatch) -> None:
    _run(tmp_path, "run_20270101_010000", "in_progress")
    assert _latest(tmp_path, monkeypatch) is None


def test_a_manifest_from_before_statuses_existed_counts_as_completed(tmp_path, monkeypatch) -> None:
    folder = tmp_path / "runs" / "run_20260101_010000"
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps({"run_id": "run_20260101_010000"}), encoding="utf-8")
    assert _latest(tmp_path, monkeypatch) == "run_20260101_010000"


def test_the_comparable_view_is_empty_when_runs_exist_but_none_completed(tmp_path, monkeypatch) -> None:
    import pandas as pd

    _run(tmp_path, "run_20270101_010000", "failed")
    _run(tmp_path, "run_20270101_020000", "failed")
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root
    from docking_pro.workflow.results_view import _comparable_subset

    get_project_root.cache_clear()
    clear_paths_cache()
    frame = pd.DataFrame({"run_id": ["run_20270101_010000", "run_20270101_020000"], "Ligand": ["a", "b"]})
    assert _comparable_subset(frame).empty


def test_the_comparable_view_is_unchanged_when_there_is_no_run_history_at_all(tmp_path, monkeypatch) -> None:
    import pandas as pd

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root
    from docking_pro.workflow.results_view import _comparable_subset

    get_project_root.cache_clear()
    clear_paths_cache()
    frame = pd.DataFrame({"run_id": ["x", "y"], "Ligand": ["a", "b"]})
    assert len(_comparable_subset(frame)) == 2
