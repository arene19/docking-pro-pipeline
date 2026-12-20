"""Finding a real POSIX bash on Windows, for tests that run shell scripts.

Windows ships ``C:\\Windows\\System32\\bash.exe``: the WSL launcher, not a shell.
``CreateProcess`` searches the system directory *before* PATH, so handing the
bare name ``"bash"`` to :mod:`subprocess` runs that launcher even when
``shutil.which("bash")`` has just found Git's bash somewhere on PATH. The guard
and the call then disagree about which binary they mean, and on a machine with
no working WSL distribution the launcher blocks forever instead of failing, so
the test hangs and takes the whole suite with it.

Resolving the path here and passing the *absolute* path to subprocess keeps the
guard and the call talking about the same binary.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest


def _is_wsl_launcher(path: Path) -> bool:
    """True for ``%SystemRoot%\\System32\\bash.exe``, the WSL launcher."""
    if os.name != "nt":
        return False
    system32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    try:
        return path.parent.samefile(system32)
    except OSError:
        # Either path is gone or unreadable: compare the text instead.
        return path.parent.as_posix().lower() == system32.as_posix().lower()


def resolve_posix_bash() -> str | None:
    """Absolute path to a real POSIX bash, or None if there is none.

    Walks PATH in order and returns the first bash that is not the WSL
    launcher, so Git's bash wins on a stock Windows box.
    """
    for entry in os.environ.get("PATH", "").split(os.pathsep):
        if not entry:
            continue
        try:
            found = shutil.which("bash", path=entry)
        except OSError:  # pragma: no cover - unreadable PATH entry
            continue
        if not found:
            continue
        candidate = Path(found)
        if _is_wsl_launcher(candidate):
            continue
        return str(candidate)
    return None


def require_posix_bash() -> str:
    """resolve_posix_bash(), or skip the test when no POSIX bash is installed."""
    bash = resolve_posix_bash()
    if bash is None:
        pytest.skip("no POSIX bash on PATH (the Windows WSL launcher does not count)")
    return bash
