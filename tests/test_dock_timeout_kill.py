"""Focused tests for docking timeout orphan cleanup (BETA-REL-002)."""

from __future__ import annotations

import signal
from unittest.mock import MagicMock


def test_dock_with_timeout_kills_stuck_process(monkeypatch) -> None:
    """After terminate + join timeout, stuck Process must be SIGKILL'd (no orphan hang)."""
    from docking_pro.pipeline import docking_engine

    signal_calls: list[tuple[int, int]] = []
    alive_box = {"alive": True}

    class ControllableProc:
        pid = 4242

        def start(self):
            return None

        def join(self, timeout=None):
            if signal_calls and signal_calls[-1][1] == signal.SIGKILL:
                alive_box["alive"] = False

        def is_alive(self):
            return alive_box["alive"]

        def terminate(self):
            pass

        def kill(self):
            alive_box["alive"] = False

    class Ctx:
        def Queue(self):
            return MagicMock()

        def Process(self, **kwargs):
            return ControllableProc()

    monkeypatch.setattr(
        docking_engine.multiprocessing,
        "get_context",
        lambda _name: Ctx(),
    )

    def fake_signal_tree(pid: int, sig: int) -> None:
        signal_calls.append((pid, sig))

    monkeypatch.setattr(
        "docking_pro.pipeline.cancel._signal_process_tree",
        fake_signal_tree,
    )

    result = docking_engine._dock_with_timeout(
        maps_prefix="/tmp/maps",
        ligand_pdbqt="/tmp/lig.pdbqt",
        output_pdbqt="/tmp/out.pdbqt",
        target_name="T1",
        exhaustiveness=8,
        num_modes=9,
        min_rmsd=1.0,
        energy_range=3.0,
        seed=42,
        n_cpu=1,
        dock_timeout=1,
    )
    assert "timeout" in result.error
    assert result.success is False
    assert any(sig == signal.SIGTERM for _, sig in signal_calls)
    assert any(sig == signal.SIGKILL for _, sig in signal_calls)
