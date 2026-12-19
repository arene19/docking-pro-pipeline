"""Pytest configuration for Arene Docking."""

from __future__ import annotations

import os
import shutil
import sys
from functools import lru_cache
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@lru_cache(maxsize=1)
def posix_shell() -> str | None:
    """Absolute path to a real POSIX shell, or ``None`` if there is not one.

    R-001. On Windows ``CreateProcess`` searches the system directory *before*
    PATH, so ``subprocess.run(["bash", ...])`` does not run the Git Bash that
    ``shutil.which("bash")`` reports — it runs ``%SystemRoot%\\System32\\bash.exe``,
    the WSL launcher. When WSL has no distribution ready, that call blocks
    forever with no output and takes the whole test session with it; the suite
    appears to hang rather than fail. Resolving the shell here and passing the
    absolute path bypasses the search order entirely.

    Never invoke a bare ``"bash"`` or ``"sh"`` from a test. Use this, and skip
    when it returns ``None``.
    """
    system_root = Path(os.environ.get("SystemRoot", r"C:\Windows"))
    try:
        system_root = system_root.resolve()
    except OSError:  # pragma: no cover - exotic filesystem
        pass
    for candidate in ("bash", "sh"):
        found = shutil.which(candidate)
        if not found:
            continue
        path = Path(found)
        if sys.platform == "win32":
            try:
                resolved = path.resolve()
            except OSError:  # pragma: no cover
                resolved = path
            # The System32 entry is the WSL launcher, not a POSIX shell.
            if resolved == system_root / "bash.exe" or str(resolved).lower().startswith(
                str(system_root).lower() + os.sep
            ):
                continue
        return str(path)
    return None
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))


def pytest_configure(config: pytest.Config) -> None:
    """Register optional markers (P12-007) even when unused in a given run."""
    config.addinivalue_line("markers", "docker: tests that require Docker")
    config.addinivalue_line("markers", "gpu: tests that require a GPU / GNINA CUDA stack")
    config.addinivalue_line("markers", "aws: tests that hit live AWS (not default CI)")
    config.addinivalue_line("markers", "integration: broader integration / smoke tests")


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
