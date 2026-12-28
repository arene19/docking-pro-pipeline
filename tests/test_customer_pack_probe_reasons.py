"""A pack check that cannot run must not be reported as a failed check.

``scripts/assert-customer-pack.sh`` decides whether a release pack is safe to
ship. One of its checks shells out to Python to read the ``.env`` file's mode,
and that program answers in exit codes: 0 not world-readable, 1 world-readable
on a filesystem that stores Unix permissions, 3 world-readable where chmod is a
no-op anyway (a Windows drive seen from WSL).

Every other exit code used to land in the same branch as 1, so on a machine
with no ``python3`` -- Git Bash on Windows ships ``python`` and nothing called
``python3`` -- the shell's 127 was read as "world-readable" and the gate
refused a perfectly good pack for a reason that was not true, with no mention
of the missing interpreter. The reason a gate gives is the whole of its value
to the person reading it at 2am before a release.

These tests pin the distinction from both sides: an unrunnable probe says so
(and still fails the gate, because it is a gate), and a real world-readable
verdict still says world-readable.

One consequence worth knowing before it surprises someone. With the probe
running again on Windows, ``test_assert_fails_world_readable_env`` in
``tests/test_customer_pack_asserts.py`` fails on a Windows host: it asserts
that a world-readable ``.env`` fails the gate, which is true on a filesystem
that stores Unix permissions and cannot be true on one that does not -- there
every file reads 0777 and the script warns by design. It passed here only
while the probe was crashing, which is the same accident this module is about.
In the container, where the suite's real baseline is measured, permissions are
stored, the probe answers 1 and that test passes. It wants a skip for
filesystems that cannot store a mode; that file belongs to another chat, so it
is reported rather than changed here.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from _bash import require_posix_bash

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / "scripts" / "assert-customer-pack.sh"


def _pack(tmp_path: Path) -> Path:
    """A pack that reaches the .env mode probe and stops there."""
    pack = tmp_path / "docking-pro-academic-v1.0.4"
    pack.mkdir()
    (pack / ".env").write_text("DOCKING_PRO_TIER=academic\n", encoding="utf-8")
    return pack


def _shim_dir(tmp_path: Path, exit_code: int) -> Path:
    """A directory whose `python3` answers with one exit code and no output."""
    shim = tmp_path / "shim"
    shim.mkdir()
    script = shim / "python3"
    script.write_text(f"#!/bin/sh\nexit {exit_code}\n", encoding="utf-8", newline="\n")
    script.chmod(0o755)
    return shim


def _run(pack: Path, shim: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    if shim is not None:
        env["PATH"] = f"{shim.as_posix()}{os.pathsep}{env.get('PATH', '')}"
    return subprocess.run(
        [require_posix_bash(), GATE.as_posix(), pack.as_posix()],
        capture_output=True, text=True, timeout=300, env=env, cwd=ROOT.as_posix(),
    )


def test_a_missing_interpreter_is_not_a_verdict_on_the_pack(tmp_path: Path) -> None:
    result = _run(_pack(tmp_path), _shim_dir(tmp_path, 127))
    assert result.returncode == 1, result.stdout + result.stderr
    assert "could not run" in result.stderr
    assert "world-readable" not in result.stderr, (
        "a check that never ran was reported as a failed check:\n" + result.stderr
    )


def test_a_probe_that_crashes_is_not_a_verdict_either(tmp_path: Path) -> None:
    result = _run(_pack(tmp_path), _shim_dir(tmp_path, 9))
    assert result.returncode == 1
    assert "could not run (exit 9)" in result.stderr
    assert "world-readable" not in result.stderr


def test_a_world_readable_env_is_still_refused(tmp_path: Path) -> None:
    """The check the gate exists for still fires, and says the right thing."""
    result = _run(_pack(tmp_path), _shim_dir(tmp_path, 1))
    assert result.returncode == 1
    assert "world-readable" in result.stderr
    assert "could not run" not in result.stderr


def test_an_unenforceable_mode_is_a_warning_and_the_gate_goes_on(tmp_path: Path) -> None:
    """On a Windows drive chmod is a no-op; that is not the pack's fault."""
    result = _run(_pack(tmp_path), _shim_dir(tmp_path, 3))
    assert "WARN" in result.stdout
    # It carried on to the next check instead of stopping at the .env.
    assert "start.sh" in result.stderr


def test_the_gate_finds_an_interpreter_on_this_machine(tmp_path: Path) -> None:
    """Whichever it is: python3 in the container, the python bridge in Git Bash."""
    result = _run(_pack(tmp_path))
    assert "could not run" not in result.stderr, (
        "the .env mode check could not run here, so the gate cannot check a pack:\n"
        + result.stdout + result.stderr
    )
