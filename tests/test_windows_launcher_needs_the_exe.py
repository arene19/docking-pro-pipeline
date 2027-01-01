"""The Windows launcher ships only with the Windows desktop app (B1).

``docs/reviews/A5-FIRST-HOUR-REVIEW-2026-12-30.md`` (PR #303) pre-registered
eighteen claims about the professor's first hour and found one that does not
reproduce, B1: a clean clone of ``main`` cannot build an Academic pack that
passes ``scripts/assert-customer-pack.sh``.

The mechanism is a pair of files with opposite provenance. ``launch-silent.vbs``
is **tracked** at the repo root, so ``scripts/update-customer.sh`` copied it into
every pack; ``bin/Arene Docking.exe`` is **not** tracked -- it is a Windows cargo
build output, or an artefact staged by hand into the main checkout. The gate
refuses that combination, correctly, because the desktop shortcut it implies
targets the vbs and stops with "desktop app is missing". The early guard in the
assembler ("No desktop binary found ... pass --browser-only") does not catch it,
because a Linux ``.deb``/AppImage also sets ``desktop_copied=1`` -- which is the
WSL release box's own situation.

So the fix is in the assembler, not the gate: ``scripts/pack-windows-launcher.sh``
copies the launcher only once the exe is in the pack. These tests run that script
on real directories, both arms, and then run the real gate over both outcomes --
the refusal is the half that matters, so it is asserted too.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from _bash import require_posix_bash
from test_customer_pack_asserts import _make_pack, _run_assert  # the project's own fixture

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER_SCRIPT = ROOT / "scripts" / "pack-windows-launcher.sh"
ASSEMBLER = ROOT / "scripts" / "update-customer.sh"
VBS = "launch-silent.vbs"
SHORTCUT = "scripts/create-desktop-shortcuts.ps1"


def _run_launcher(pack: Path) -> subprocess.CompletedProcess[str]:
    assert LAUNCHER_SCRIPT.is_file()
    return subprocess.run(
        [require_posix_bash(), LAUNCHER_SCRIPT.as_posix(), pack.as_posix(), ROOT.as_posix()],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


def _bare_pack(tmp_path: Path, *, exe: bool) -> Path:
    pack = tmp_path / "pack"
    (pack / "bin").mkdir(parents=True)
    if exe:
        (pack / "bin" / "Arene Docking.exe").write_bytes(b"MZ")
    return pack


# ------------------------------------------------------------ the two arms ---
def test_a_pack_with_the_exe_gets_the_launcher(tmp_path: Path) -> None:
    """The accept arm, which also proves the script can copy at all."""
    pack = _bare_pack(tmp_path, exe=True)
    done = _run_launcher(pack)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (pack / VBS).is_file(), done.stdout + done.stderr
    assert (pack / SHORTCUT).is_file(), done.stdout + done.stderr
    assert (pack / VBS).read_bytes() == (ROOT / VBS).read_bytes()


def test_a_pack_without_the_exe_gets_no_launcher(tmp_path: Path) -> None:
    pack = _bare_pack(tmp_path, exe=False)
    done = _run_launcher(pack)
    assert done.returncode == 0, done.stdout + done.stderr
    assert not (pack / VBS).exists(), "shipped a launcher with no desktop app to launch"
    assert not (pack / SHORTCUT).exists()
    # The message has to tell the builder what the pack is, not just what it lacks.
    assert "open.bat" in done.stdout


def test_a_stale_launcher_is_removed_when_the_exe_is_gone(tmp_path: Path) -> None:
    """Release dirs are reused: update-customer.sh rm -fs stale desktop artefacts.

    A build with the exe staged, then one without, must not leave the first
    build's launcher behind -- that pack would be refused by the gate and the
    builder would have no idea which run put the file there.
    """
    pack = _bare_pack(tmp_path, exe=False)
    shutil.copyfile(ROOT / VBS, pack / VBS)
    (pack / "scripts").mkdir()
    shutil.copyfile(ROOT / SHORTCUT, pack / SHORTCUT)
    done = _run_launcher(pack)
    assert done.returncode == 0, done.stdout + done.stderr
    assert not (pack / VBS).exists(), "a launcher from an earlier build survived"
    assert not (pack / SHORTCUT).exists()


def test_a_missing_pack_dir_is_an_error(tmp_path: Path) -> None:
    """The script must be able to fail, or the arms above prove nothing."""
    done = _run_launcher(tmp_path / "not-a-pack")
    assert done.returncode == 1
    assert "no such pack dir" in done.stderr


# ------------------------------------- what the gate does with each outcome ---
def test_the_gate_passes_the_pack_this_script_leaves(tmp_path: Path) -> None:
    """B1's green half: a browser-mode pack is shippable and the gate says so."""
    pack = _make_pack(tmp_path)
    (pack / "bin").mkdir(exist_ok=True)
    assert _run_launcher(pack).returncode == 0
    result = _run_assert(pack)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "PASS" in result.stdout


def test_the_gate_still_refuses_the_pack_the_old_assembler_built(tmp_path: Path) -> None:
    """B1's red half, and the control for the test above.

    This is what an Academic pack built from a clean checkout used to look like:
    the tracked launcher, no exe. If this ever passes, the gate has gone soft and
    the test above is measuring nothing.
    """
    pack = _make_pack(tmp_path)
    shutil.copyfile(ROOT / VBS, pack / VBS)
    result = _run_assert(pack)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "Arene Docking.exe" in result.stderr


# ------------------------------------------------- the assembler's own copy ---
def _copy_lines(text: str) -> list[str]:
    """Lines that copy the launcher into a pack, however they are spelled."""
    return [
        line.strip()
        for line in text.splitlines()
        if "launch-silent.vbs" in line and line.strip().startswith("cp ")
    ]


def test_the_assembler_does_not_copy_the_launcher_itself(tmp_path: Path) -> None:
    """It must go through the script above, which is where the condition lives."""
    text = ASSEMBLER.read_text(encoding="utf-8", errors="replace")
    assert _copy_lines(text) == [], _copy_lines(text)
    assert "pack-windows-launcher.sh" in text, "the assembler never calls the helper"

    # Control: the probe finds a planted copy, so the empty result above is
    # evidence of absence and not of a probe that cannot match anything.
    planted = tmp_path / "planted.sh"
    planted.write_text(
        text.replace(
            '  bash scripts/pack-windows-launcher.sh "${release_dir}" . || return 1',
            '  cp launch-silent.vbs "${release_dir}/"',
        ),
        encoding="utf-8",
    )
    assert _copy_lines(planted.read_text(encoding="utf-8")) == [
        'cp launch-silent.vbs "${release_dir}/"'
    ]
