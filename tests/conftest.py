"""Pytest configuration for Arene Docking."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))


def pytest_configure(config: pytest.Config) -> None:
    """Register optional markers (P12-007) even when unused in a given run."""
    config.addinivalue_line("markers", "docker: tests that require Docker")
    config.addinivalue_line("markers", "gpu: tests that require a GPU / GNINA CUDA stack")
    config.addinivalue_line("markers", "aws: tests that hit live AWS (not default CI)")
    config.addinivalue_line("markers", "integration: broader integration / smoke tests")


@pytest.fixture(autouse=True)
def _reset_cancel_flag():
    """A cancel requested by one test must not leak into the next.

    ``request_cancel()`` sets a process-wide ``threading.Event`` that nothing
    resets between tests, and six test files call it. Whatever ran next then saw
    ``is_cancelled()`` return True and died with ``PipelineCancelledError``, so
    the outcome depended on collection order: ``tests/test_covalent_engine.py``
    passes 10/10 on its own and loses five tests in a full run. That made the
    full-suite failure set order-dependent, which is exactly what the audit's
    baseline comparisons rest on — two checkouts of the same commit disagreed by
    those five names.

    Cleared before as well as after: a leak from an earlier session-scoped
    fixture would otherwise reach the first test that runs. ``clear_cancel()``
    touches only the scope bound to the caller, which outside a job or batch
    scope is the process default — the one ``request_cancel()`` sets. Job and
    batch scopes are context-managed and unwind with their own ``with`` blocks.
    """
    from docking_pro.pipeline.cancel import clear_cancel

    clear_cancel()
    yield
    clear_cancel()


@pytest.fixture(autouse=True)
def _reset_active_station():
    """A station set by one test must not leak into the next (P3-019).

    ``set_active_station`` writes both the ContextVar and ``DOCKING_PRO_STATION``
    directly, so a test that sets a station without clearing it leaves both
    behind for the rest of the session — ``monkeypatch`` does not manage either.
    That used to be invisible: the env var took precedence, so the next test's
    own ``monkeypatch.setenv`` overrode the leak. Now that the ContextVar wins,
    a leaked station would shadow the next test's env var instead, so clear both
    after every test. This fixture is set up first and therefore torn down last,
    after ``monkeypatch`` has already undone the test's own env changes.
    """
    yield
    from docking_pro.paths import get_active_station, set_active_station

    if get_active_station() is not None:
        set_active_station(None)


@pytest.fixture
def tmp_station(tmp_path, monkeypatch):
    """Create an isolated station under a temporary DOCKING_PRO_ROOT (P12-007)."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station
    from docking_pro.workspace.manager import create_station, delete_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station(None)
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    default_yaml = ROOT / "config" / "default.yaml"
    if default_yaml.is_file():
        (tmp_path / "config" / "default.yaml").write_text(
            default_yaml.read_text(encoding="utf-8"), encoding="utf-8"
        )
    station_id = create_station("TmpStation")
    set_active_station(station_id)
    yield station_id, tmp_path
    set_active_station(None)
    delete_station(station_id)
    clear_paths_cache()
