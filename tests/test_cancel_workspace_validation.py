"""Tests for cancel.py, workspace_db.py, duplicate_ligands.py, receptor_validation.py (DP-035)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from docking_pro.db.workspace_db import init_team_db, list_team_runs, upsert_run_record
from docking_pro.pipeline.cancel import (
    PipelineCancelledError,
    check_cancelled,
    clear_cancel,
    is_cancelled,
    request_cancel,
)
from docking_pro.validation.receptor_validation import CheckResult, ValidationReport, _parse_flex_residue
from docking_pro.workflow.duplicate_ligands import find_duplicate_smiles


def test_dock_and_batch_cancel_do_not_clear_each_other() -> None:
    from docking_pro.pipeline.cancel import (
        batch_cancel_scope,
        is_batch_cancelled,
        request_batch_cancel,
    )

    clear_cancel()
    with batch_cancel_scope():
        clear_cancel()
    request_cancel()
    with batch_cancel_scope():
        clear_cancel()
    assert is_cancelled()
    assert not is_batch_cancelled()

    clear_cancel()
    with batch_cancel_scope("StationA"):
        assert request_batch_cancel("StationA") is True
        assert is_cancelled()
        assert is_batch_cancelled("StationA")
        clear_cancel()
        assert not is_cancelled()
    assert not is_cancelled()
    assert not is_batch_cancelled()

    # Cancel state is per run (D4): a batch cancel with no batch running is a
    # no-op, so it cannot linger and abort, or be cleared by, the next batch.
    assert request_batch_cancel() is False
    assert not is_batch_cancelled()
    with batch_cancel_scope():
        assert not is_cancelled()


def test_cancel_request_and_check() -> None:
    clear_cancel()
    assert not is_cancelled()
    request_cancel()
    assert is_cancelled()
    with pytest.raises(PipelineCancelledError):
        check_cancelled()
    clear_cancel()
    assert not is_cancelled()


def test_cancel_terminates_tracked_subprocess() -> None:
    clear_cancel()
    proc = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    from docking_pro.pipeline import cancel as cancel_mod

    cancel_mod.register_subprocess(proc)
    request_cancel()
    proc.wait(timeout=10)
    assert proc.returncode is not None
    cancel_mod.clear_subprocess()
    clear_cancel()


def test_terminate_subprocess_tree_kills_child_process() -> None:
    proc = subprocess.Popen(
        [
            sys.executable,
            "-c",
            (
                "import subprocess, sys, time; "
                "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); "
                "time.sleep(60)"
            ),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    from docking_pro.pipeline.cancel import terminate_subprocess_tree

    terminate_subprocess_tree(proc, wait_timeout=10)
    assert proc.poll() is not None


@pytest.mark.skipif(os.name == "nt", reason="POSIX process-group path; Windows uses taskkill (test_local_followups)")
def test_signal_process_tree_skips_killpg_for_own_process_group(monkeypatch) -> None:
    """BETA-REL-001: never killpg the API/orchestrator process group."""
    import os

    from docking_pro.pipeline import cancel as cancel_mod

    calls: list[tuple[str, int]] = []

    def fake_getpgid(pid: int) -> int:
        return os.getpgrp()

    def fake_killpg(pgid: int, sig: int) -> None:
        calls.append(("killpg", pgid))
        raise AssertionError("killpg must not run for own process group")

    def fake_kill(pid: int, sig: int) -> None:
        calls.append(("kill", pid))

    monkeypatch.setattr(os, "getpgid", fake_getpgid)
    monkeypatch.setattr(os, "killpg", fake_killpg)
    monkeypatch.setattr(os, "kill", fake_kill)
    cancel_mod._signal_process_tree(12345, 15)
    assert calls == [("kill", 12345)]


def test_workspace_db_upsert_and_list(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import get_project_root

    get_project_root.cache_clear()
    init_team_db()
    upsert_run_record(
        run_id="run_test_01",
        station_id="StationA",
        user_id="alice",
        project_name="Test project",
        status="completed",
        manifest_path="runs/run_test_01/manifest.json",
    )
    rows = list_team_runs(user_id="alice", limit=10)
    assert len(rows) == 1
    assert rows[0]["run_id"] == "run_test_01"
    assert rows[0]["project_name"] == "Test project"


def test_find_duplicate_smiles_groups_active_ligands() -> None:
    ligands = {
        "ethanol_a": {"smiles": "CCO", "active": True},
        "ethanol_b": {"smiles": "CCO", "active": True},
        "aspirin": {"smiles": "CC(=C)OC(=O)C1=CC=CC=C1C(=O)O", "active": True},
    }
    dups = find_duplicate_smiles(ligands)
    assert len(dups) == 1
    _canon, _example, names = dups[0]
    assert set(names) == {"ethanol_a", "ethanol_b"}


def test_parse_flex_residue_valid_and_invalid() -> None:
    assert _parse_flex_residue("A:217") == ("A", 217)
    assert _parse_flex_residue("bad") is None


def test_validation_report_overall_pass() -> None:
    report = ValidationReport(
        target_name="T1",
        checks=[
            CheckResult("pdb", "PDB", True),
            CheckResult("optional_note", "Note", False),
        ],
    )
    assert report.overall_pass is True
    report.checks.append(CheckResult("grid", "Grid", False))
    assert report.overall_pass is False


@pytest.mark.skipif(os.name == "nt", reason="POSIX process-group path; Windows uses taskkill (test_local_followups)")
def test_signal_process_tree_uses_killpg_for_new_session(monkeypatch) -> None:
    """Worker with start_new_session gets killpg (own session ≠ parent pgrp)."""
    import os
    import signal

    from docking_pro.pipeline import cancel as cancel_mod

    calls: list[tuple[str, int, int]] = []

    monkeypatch.setattr(os, "getpgid", lambda pid: 9001)
    monkeypatch.setattr(os, "getpgrp", lambda: 1000)

    def fake_killpg(pgid: int, sig: int) -> None:
        calls.append(("killpg", pgid, sig))

    def fake_kill(pid: int, sig: int) -> None:
        calls.append(("kill", pid, sig))

    monkeypatch.setattr(os, "killpg", fake_killpg)
    monkeypatch.setattr(os, "kill", fake_kill)

    cancel_mod._signal_process_tree(4242, signal.SIGTERM)
    assert calls == [("killpg", 9001, signal.SIGTERM)]


@pytest.mark.skipif(os.name == "nt", reason="POSIX process-group path; Windows uses taskkill (test_local_followups)")
def test_signal_process_tree_avoids_killpg_when_same_pgrp(monkeypatch) -> None:
    """When pgid == own pgrp, only kill the pid — never killpg the API group."""
    import os
    import signal

    from docking_pro.pipeline import cancel as cancel_mod

    calls: list[tuple[str, int, int]] = []

    monkeypatch.setattr(os, "getpgid", lambda pid: 5555)
    monkeypatch.setattr(os, "getpgrp", lambda: 5555)

    def fake_killpg(pgid: int, sig: int) -> None:
        calls.append(("killpg", pgid, sig))

    def fake_kill(pid: int, sig: int) -> None:
        calls.append(("kill", pid, sig))

    monkeypatch.setattr(os, "killpg", fake_killpg)
    monkeypatch.setattr(os, "kill", fake_kill)

    cancel_mod._signal_process_tree(777, signal.SIGKILL)
    assert calls == [("kill", 777, signal.SIGKILL)]
    assert not any(c[0] == "killpg" for c in calls)


def test_run_python_worker_uses_start_new_session(monkeypatch) -> None:
    """API cancel safety: Vina/GNINA workers must get their own process group."""
    import subprocess

    from docking_pro.pipeline import docking_engine

    captured: dict = {}

    class FakeProc:
        def __init__(self, *args, **kwargs):
            captured.update(kwargs)
            self.pid = 12345
            self.returncode = 0

        def poll(self):
            return 0

        def communicate(self, timeout=None):
            return ("{}", "")

    monkeypatch.setattr(subprocess, "Popen", FakeProc)
    monkeypatch.setattr(
        "docking_pro.pipeline.cancel.check_cancelled",
        lambda: None,
    )
    monkeypatch.setattr("docking_pro.pipeline.cancel.register_subprocess", lambda p: None)
    monkeypatch.setattr("docking_pro.pipeline.cancel.clear_subprocess", lambda: None)
    monkeypatch.setattr("docking_pro.pipeline.cancel.is_cancelled", lambda: False)

    result = docking_engine._run_python_worker("print(1)", "{}", timeout=10)
    assert captured.get("start_new_session") is True
    assert result.returncode == 0
