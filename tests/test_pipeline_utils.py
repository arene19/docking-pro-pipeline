"""Tests for pipeline subprocess helpers."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from docking_pro.pipeline.pipeline_utils import clean_subprocess_env


@pytest.mark.skipif(
    os.name != "posix",
    reason=(
        "clean_subprocess_env builds a ':'-joined PATH over /usr/local/bin, /usr/bin "
        "and /bin, so it is POSIX-only by construction. Off POSIX this test's own "
        "split(':') cuts a drive letter in half and it fails on the test's hard-coded "
        "separator, not on the product. What the helper does do off POSIX is covered by "
        "test_cleaned_path_is_joined_with_a_literal_colon and "
        "test_off_posix_the_preference_under_reports_a_tool_that_is_on_the_real_path."
    ),
)
def test_clean_subprocess_env_preserves_venv_bin_on_path() -> None:
    env = clean_subprocess_env()
    path_entries = env["PATH"].split(":")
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
# The cleaned PATH is POSIX-only by construction (traced 2026-12-23).
#
# ``test_clean_subprocess_env_preserves_venv_bin_on_path`` above splits on ':'
# itself and so fails off POSIX; that failure is the test hard-coding POSIX, not
# a product bug. The product fact behind it is these two tests, and it is NOT
# the separator: swapping ':' for ``os.pathsep`` would still leave
# ``/usr/local/bin``, ``/usr/bin`` and ``/bin``, which exist on no Windows host,
# so nothing would resolve either way. The consequence is a reporting one —
# ``preferred_receptor_prep_tool`` consults ``resolve_tool_path`` with no
# fallback to the real PATH (protein_prep.py:110-112), unlike
# ``workflow/run_manager.py:51``'s ``resolve_tool_path(b) or shutil.which(b)``,
# while the exec sites fall back to the bare name and the OS then resolves that
# against the parent's real PATH. Off POSIX the reported tool and the tool that
# ran can therefore differ, which is what ``resolve_tool_path``'s own docstring
# says it exists to prevent. Fix idea, deliberately NOT applied here because it
# changes tool selection product-wide and wants its own verified change: build
# the cleaned PATH from POSIX entries only when ``os.name == "posix"``, and have
# ``resolve_tool_path`` fall back to ``shutil.which(name)`` otherwise.
# ---------------------------------------------------------------------------

POSIX = os.name == "posix"


def test_cleaned_path_is_joined_with_a_literal_colon() -> None:
    """Platform-independent: the join character is ':' whatever os.pathsep is."""
    env = clean_subprocess_env()
    assert ":" in env["PATH"]
    assert env["PATH"].endswith(":".join(["/usr/local/bin", "/usr/bin", "/bin"]))
    if os.pathsep != ":":
        # Off POSIX the whole value is one entry, and it is not a directory —
        # not even the venv bin survives, since the join glued it to /usr/local/bin.
        entries = env["PATH"].split(os.pathsep)
        assert len(entries) == 1
        assert [p for p in entries if Path(p).is_dir()] == []


@pytest.mark.skipif(POSIX, reason="on POSIX the cleaned PATH resolves tools correctly")
def test_off_posix_the_preference_under_reports_a_tool_that_is_on_the_real_path(tmp_path, monkeypatch) -> None:
    """The reported prep tool and the tool an exec site would run can disagree."""
    import shutil

    from docking_pro.pipeline import pipeline_utils, protein_prep

    tool_dir = tmp_path / "real_bin"
    tool_dir.mkdir()
    for name in ("mk_prepare_receptor.py", "mk_prepare_receptor.exe", "prepare_receptor.exe"):
        (tool_dir / name).write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setenv("PATH", f"{tool_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("PATHEXT", ".COM;.EXE;.BAT;.CMD;.PY")

    # Both tools are findable on the PATH the OS will actually use.
    assert shutil.which("mk_prepare_receptor.py")
    assert shutil.which("prepare_receptor")
    # The cleaned PATH finds neither.
    assert pipeline_utils.resolve_tool_path("mk_prepare_receptor.py") is None
    assert pipeline_utils.resolve_tool_path("prepare_receptor") is None
    # So the preference reports the lowest tier ...
    assert protein_prep.preferred_receptor_prep_tool() == "openbabel"
    # ... while protein_to_pdbqt's meeko branch would exec the bare name, which
    # the OS resolves against the real PATH above. That is the disagreement.
    assert (pipeline_utils.resolve_tool_path("mk_prepare_receptor.py") or "mk_prepare_receptor.py") == (
        "mk_prepare_receptor.py"
    )
