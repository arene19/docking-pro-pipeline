"""Tests for pipeline subprocess helpers."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from docking_pro.pipeline.pipeline_utils import clean_subprocess_env


def test_clean_subprocess_env_preserves_venv_bin_on_path() -> None:
    """Splits on ``os.pathsep``, so this runs on every host.

    It was marked POSIX-only for one commit, when the helper joined with a
    literal ``":"`` and this ``split`` had it hard-coded too: off POSIX the
    split cut the drive letter in half and the first entry came back as ``"C"``.
    Both ends are fixed now, so the venv-first guarantee is pinned everywhere
    rather than on Linux alone.
    """
    env = clean_subprocess_env()
    path_entries = env["PATH"].split(os.pathsep)
    venv_bin = str(Path(sys.executable).resolve().parent)
    assert path_entries[0] == venv_bin
    if Path("/opt/venv/bin").is_dir():
        assert "/opt/venv/bin" in path_entries
    assert "PYTHONPATH" not in env


def test_clean_subprocess_env_strips_polluting_vars() -> None:
    import os

    os.environ["PYTHONPATH"] = "/polluted"
    os.environ["LD_LIBRARY_PATH"] = "/polluted"
    try:
        env = clean_subprocess_env()
        assert "PYTHONPATH" not in env
        assert "LD_LIBRARY_PATH" not in env
    finally:
        os.environ.pop("PYTHONPATH", None)
        os.environ.pop("LD_LIBRARY_PATH", None)


# ---------------------------------------------------------------------------
# The cleaned PATH, both branches (traced 2026-12-23, fixed 2026-12-23).
#
# The helper used to join with a literal ``":"`` over ``/usr/local/bin``,
# ``/usr/bin`` and ``/bin``. Off POSIX that produced one entry that was not a
# directory — not even the venv bin, since the join glued the drive letter onto
# ``/usr/local/bin`` — so ``resolve_tool_path`` returned ``None`` for every tool.
# The damage was a reporting one: ``preferred_receptor_prep_tool``
# (protein_prep.py:110-112) consults ``resolve_tool_path`` with no fallback,
# unlike ``workflow/run_manager.py:51``, while the exec sites fall back to the
# bare program name and the OS resolves that against the *real* PATH — and
# ``protein_to_pdbqt`` does not dispatch on the preference, so the reported tool
# and the tool that ran could differ. Fixed by branching in ``_cleaned_path``:
# POSIX is byte-for-byte unchanged, and off POSIX the venv goes first with the
# inherited PATH after it, which resolves the same binaries the bare-name
# fallback already reached — so it reports and executes the same thing.
# ---------------------------------------------------------------------------


def test_cleaned_path_keeps_the_posix_branch_byte_for_byte() -> None:
    """Measured from a non-POSIX host too, which is why ``_cleaned_path`` exists.

    ``os.name`` cannot be patched to simulate POSIX — ``pathlib`` reads the same
    attribute and refuses to build a ``PosixPath`` on Windows — so the branch
    takes its inputs as arguments instead of resting on an argument about what
    ``os.pathsep`` equals.
    """
    from docking_pro.pipeline.pipeline_utils import _cleaned_path

    built = _cleaned_path(
        ["/venv/bin", "/opt/venv/bin"], posix=True, inherited="/ignored:/entirely", sep=":"
    )

    assert built == "/venv/bin:/opt/venv/bin:/usr/local/bin:/usr/bin:/bin"


def test_cleaned_path_off_posix_puts_the_venv_first_and_keeps_the_inherited_path() -> None:
    """And drops the three POSIX directories, which exist on no such host."""
    from docking_pro.pipeline.pipeline_utils import _cleaned_path

    built = _cleaned_path(
        ["C:/venv/Scripts"],
        posix=False,
        inherited="C:/Windows;C:/venv/Scripts;;C:/conda",
        sep=";",
    )

    assert built.split(";")[0] == "C:/venv/Scripts"
    # The venv is not repeated, the empty entry is dropped, order is preserved,
    # and no /usr/... directory is invented.
    assert built == "C:/venv/Scripts;C:/Windows;C:/conda"


def test_cleaned_path_has_usable_entries_on_this_host() -> None:
    """The end-to-end form of the above: the real value must be usable.

    Before the fix this was the measurement that showed the defect — off POSIX
    the split yielded exactly one entry and zero directories.
    """
    env = clean_subprocess_env()
    entries = env["PATH"].split(os.pathsep)

    assert entries[0] == str(Path(sys.executable).resolve().parent)
    assert [p for p in entries if Path(p).is_dir()], entries


@pytest.mark.skipif(
    os.name == "posix",
    reason="the inherited-PATH branch only runs off POSIX; POSIX pins its own directories",
)
def test_off_posix_the_preference_reports_the_tool_that_is_on_the_real_path(tmp_path, monkeypatch) -> None:
    """The reported prep tool and the tool an exec site runs must agree.

    This test is the inverse of the one it replaces, which pinned the defect:
    before the fix the three assertions below read ``is None``, ``is None`` and
    ``== "openbabel"``.
    """
    import shutil

    from docking_pro.pipeline import pipeline_utils, protein_prep

    tool_dir = tmp_path / "real_bin"
    tool_dir.mkdir()
    for name in ("mk_prepare_receptor.py", "mk_prepare_receptor.exe", "prepare_receptor.exe"):
        (tool_dir / name).write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setenv("PATH", f"{tool_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("PATHEXT", ".COM;.EXE;.BAT;.CMD;.PY")

    # Findable on the PATH the OS will actually use ...
    assert shutil.which("mk_prepare_receptor.py")
    # ... and now findable through the cleaned PATH as well.
    resolved = pipeline_utils.resolve_tool_path("mk_prepare_receptor.py")
    assert resolved is not None
    assert Path(resolved).is_absolute()
    # So the preference names the tool that is actually there ...
    assert protein_prep.preferred_receptor_prep_tool() == "meeko"
    # ... and the exec site runs that absolute path rather than a bare name the
    # OS would have to resolve for itself. That is the determinism
    # resolve_tool_path exists to provide.
    assert (resolved or "mk_prepare_receptor.py") != "mk_prepare_receptor.py"
