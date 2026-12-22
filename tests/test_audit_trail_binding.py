"""Review 10#9: a signed audit record counts only for the run and station it was written for.

The log is append-only, so every line is verified, not just the last one.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from docking_pro.compliance.audit_trail import (
    AuditIntegrityError,
    export_audit_certificate_pdf_bytes,
    load_audit_trail,
    load_audit_trail_verified,
    write_audit_trail,
)
from docking_pro.paths import active_station_context, clear_paths_cache, get_project_root

_CONFIG = {"project_name": "Binding", "ligands": {}, "receptors": {}, "docking_params": {}}


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_STATION", raising=False)
    get_project_root.cache_clear()
    clear_paths_cache()
    yield tmp_path
    get_project_root.cache_clear()
    clear_paths_cache()


def _station(root: Path, station_id: str) -> None:
    station = root / "workspaces" / station_id
    station.mkdir(parents=True, exist_ok=True)
    (station / "station.yaml").write_text(f"station_id: {station_id}\n", encoding="utf-8")


def _write(root: Path, station_id: str, run_id: str) -> Path:
    run_dir = root / "workspaces" / station_id / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    with active_station_context(station_id):
        clear_paths_cache()
        return write_audit_trail(run_dir, _CONFIG)


def _assert_refused(run_id: str, station_id: str, reason: str) -> None:
    with pytest.raises(AuditIntegrityError, match=reason):
        load_audit_trail_verified(run_id, station_id=station_id)
    assert load_audit_trail(run_id, station_id=station_id) is None
    assert export_audit_certificate_pdf_bytes(run_id, station_id=station_id) == b""


def test_log_copied_from_another_run_is_refused(root) -> None:
    _station(root, "St1")
    source = _write(root, "St1", "run_a")
    target = root / "workspaces" / "St1" / "runs" / "run_b"
    target.mkdir(parents=True)
    shutil.copy(source, target / "audit.jsonl")

    assert load_audit_trail_verified("run_a", station_id="St1")["run_id"] == "run_a"
    _assert_refused("run_b", "St1", "different run")


@pytest.mark.parametrize("explicit", [True, False])
def test_log_copied_from_another_station_is_refused(root, explicit) -> None:
    _station(root, "St1")
    _station(root, "St2")
    source = _write(root, "St1", "run_a")
    target = root / "workspaces" / "St2" / "runs" / "run_a"
    target.mkdir(parents=True)
    shutil.copy(source, target / "audit.jsonl")

    if explicit:
        _assert_refused("run_a", "St2", "different station")
        return
    with active_station_context("St2"):
        clear_paths_cache()
        with pytest.raises(AuditIntegrityError, match="different station"):
            load_audit_trail_verified("run_a")


def test_station_imported_under_a_new_id_still_verifies(root) -> None:
    _station(root, "Old")
    _write(root, "Old", "run_a")
    (root / "workspaces" / "Old").rename(root / "workspaces" / "New")

    assert load_audit_trail_verified("run_a", station_id="New")["station_id"] == "Old"


@pytest.mark.parametrize(
    "damage",
    [
        lambda line: line.replace('"project_name":"Binding"', '"project_name":"Edited"'),
        lambda _line: "not json",
        lambda _line: json.dumps([1]),
    ],
    ids=["edited", "not-json", "not-an-envelope"],
)
def test_a_bad_earlier_line_fails_the_whole_log(root, damage) -> None:
    _station(root, "St1")
    _write(root, "St1", "run_a")
    log = _write(root, "St1", "run_a")
    first, last = log.read_text(encoding="utf-8").splitlines()
    assert damage(first) != first
    log.write_text(f"{damage(first)}\n{last}\n", encoding="utf-8")

    with pytest.raises(AuditIntegrityError):
        load_audit_trail_verified("run_a", station_id="St1")
    assert load_audit_trail("run_a", station_id="St1") is None
