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


def test_with_no_completed_run_the_newest_run_is_still_returned(tmp_path, monkeypatch) -> None:
    _run(tmp_path, "run_20270101_010000", "failed")
    _run(tmp_path, "run_20270101_020000", "cancelled")
    assert _latest(tmp_path, monkeypatch) == "run_20270101_020000"
