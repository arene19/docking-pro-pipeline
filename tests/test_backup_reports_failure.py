"""backup-projects.bat must not say "Backup saved" over data it did not copy.

``Compress-Archive`` reports a file it cannot read as a NON-TERMINATING error,
so PowerShell still exits 0 and the script's ``if errorlevel 1`` never fired.
With one file in ``results/`` held open -- exactly what a running API does --
the script printed "Backup saved. Closing or updating the app does not delete
this zip." with exit code 0 and left either a short zip or, on Windows
PowerShell 5.1, no zip at all. A lab that then deletes originals loses them.

``backup-projects.sh`` has never had this hole: ``set -euo pipefail`` plus a
``zipfile`` write means an unreadable file aborts before "Backup saved".

The host suite runs on Linux, where there is no ``cmd.exe`` and no mandatory
file locking, so these drive the real script only on Windows.
"""

from __future__ import annotations

import ctypes
import shutil
import subprocess
import sys
import zipfile
from contextlib import contextmanager
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BACKUP_BAT = ROOT / "backup-projects.bat"
WINDOWS = sys.platform == "win32" and shutil.which("powershell.exe") is not None
windows_only = pytest.mark.skipif(
    not WINDOWS, reason="drives backup-projects.bat: needs cmd.exe and powershell.exe (Windows)"
)

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
OPEN_EXISTING = 3
FILE_ATTRIBUTE_NORMAL = 0x80
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
FILE_ATTRIBUTE_HIDDEN = 0x2
FILE_ATTRIBUTE_SYSTEM = 0x4
# The stable part of the success-path note about files a zip cannot hold.
NOT_IN_ZIP = "are not in the zip"


@contextmanager
def held_open(path: Path):
    """Hold ``path`` with FileShare.None, the way a process writing it does."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.restype = ctypes.c_void_p
    handle = kernel32.CreateFileW(
        str(path),
        GENERIC_READ | GENERIC_WRITE,
        0,  # dwShareMode 0: no other process may read it
        None,
        OPEN_EXISTING,
        FILE_ATTRIBUTE_NORMAL,
        None,
    )
    if handle in (None, 0, INVALID_HANDLE_VALUE):
        raise OSError(ctypes.get_last_error(), f"could not hold {path} open")
    try:
        yield
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


def _install(tmp_path: Path, name: str = "install") -> Path:
    install = tmp_path / name
    for folder in ("workspaces", "runs", "results/docked_poses"):
        (install / folder).mkdir(parents=True, exist_ok=True)
    shutil.copy2(BACKUP_BAT, install / "backup-projects.bat")
    (install / "workspaces" / "receptor.pdb").write_text("ATOM\n", encoding="utf-8")
    (install / "runs" / "run1.log").write_text("started\n", encoding="utf-8")
    (install / "results" / "docking_summary_report.txt").write_text("summary\n", encoding="utf-8")
    (install / "results" / "screening_results.csv").write_text("ligand,score\na,-7.4\n", encoding="utf-8")
    (install / "results" / "docked_poses" / "a_T_docked.pdbqt").write_text("MODEL\n", encoding="utf-8")
    return install


def _run_backup(install: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["cmd.exe", "/d", "/c", str(install / "backup-projects.bat")],
        cwd=install,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
        timeout=180,
    )


def _zips(install: Path) -> list[Path]:
    return sorted((install / "backups").glob("*.zip"))


def _data_files(install: Path) -> set[str]:
    found: set[str] = set()
    for folder in ("workspaces", "runs", "results"):
        base = install / folder
        for path in base.rglob("*"):
            if path.is_file():
                found.add(path.relative_to(install).as_posix())
    return found


def _entries(zip_path: Path) -> set[str]:
    with zipfile.ZipFile(zip_path) as archive:
        return {name.replace("\\", "/") for name in archive.namelist() if not name.endswith("/")}


def _set_attributes(path: Path, flags: int) -> None:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    if not kernel32.SetFileAttributesW(str(path), flags):
        raise OSError(ctypes.get_last_error(), f"could not set attributes on {path}")


HIDDEN_CASES = ("hidden_file", "file_in_hidden_dir", "hidden_system_desktop_ini")


def _add_hidden_files(install: Path, case: str) -> set[str]:
    """Add one file Windows PowerShell 5.1's Compress-Archive cannot store.

    Returns the install-relative path of the file that will be missing from the zip.
    Hidden files, and everything inside a Hidden folder, are skipped; a System-only
    file is not.
    """
    if case == "hidden_file":
        path = install / "results" / "hidden_notes.txt"
        path.write_text("kept by the lab\n", encoding="utf-8")
        _set_attributes(path, FILE_ATTRIBUTE_HIDDEN)
        return {"results/hidden_notes.txt"}
    if case == "file_in_hidden_dir":
        folder = install / "workspaces" / "hidden_dir"
        folder.mkdir()
        (folder / "inner.pdb").write_text("ATOM\n", encoding="utf-8")  # the file itself is not Hidden
        _set_attributes(folder, FILE_ATTRIBUTE_HIDDEN)
        return {"workspaces/hidden_dir/inner.pdb"}
    if case == "hidden_system_desktop_ini":
        path = install / "results" / "desktop.ini"
        path.write_text("[.ShellClassInfo]\n", encoding="utf-8")
        _set_attributes(path, FILE_ATTRIBUTE_HIDDEN | FILE_ATTRIBUTE_SYSTEM)
        return {"results/desktop.ini"}
    raise AssertionError(case)


@windows_only
def test_backup_bat_fails_loudly_when_a_results_file_is_open(tmp_path: Path) -> None:
    """The headline defect: success reported over data that never reached the zip."""
    install = _install(tmp_path)
    with held_open(install / "results" / "screening_results.csv"):
        result = _run_backup(install)

    assert result.returncode == 1, (
        "exit 0 tells update-from-pack and the customer that the copy is good:\n"
        + result.stdout
        + result.stderr
    )
    assert "Backup saved" not in result.stdout, (
        "the script claimed the copy is safe to rely on:\n" + result.stdout
    )
    assert "Backup FAILED" in result.stdout, result.stdout
    # Nothing half-written is left behind to be mistaken for a good copy.
    assert _zips(install) == [], "a short zip was kept and dated as if it were complete"


@windows_only
def test_backup_bat_zip_holds_every_file_when_nothing_is_open(tmp_path: Path) -> None:
    """The fix must not turn every backup into a failure."""
    install = _install(tmp_path, "clean")
    result = _run_backup(install)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Backup saved" in result.stdout, result.stdout
    zips = _zips(install)
    assert len(zips) == 1, f"expected one zip, got {[p.name for p in zips]}"
    assert _entries(zips[0]) == _data_files(install), (
        "the zip must hold every file under workspaces/, runs/ and results/"
    )
    assert NOT_IN_ZIP not in result.stdout, "nothing is hidden, so there is nothing to note"


@windows_only
def test_backup_bat_writes_a_zip_on_a_station_with_no_data_yet(tmp_path: Path) -> None:
    """A fresh install has empty folders; backup-projects.sh still writes a zip.

    Compress-Archive errors on a set of empty directories, so "stop on error"
    must not turn a brand-new lab's first backup into "Backup FAILED".
    """
    install = tmp_path / "fresh"
    install.mkdir()
    shutil.copy2(BACKUP_BAT, install / "backup-projects.bat")
    result = _run_backup(install)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Backup saved" in result.stdout, result.stdout
    zips = _zips(install)
    assert len(zips) == 1, f"expected one zip, got {[p.name for p in zips]}"
    assert _entries(zips[0]) == set()


@windows_only
def test_backup_bat_handles_an_install_path_with_an_apostrophe(tmp_path: Path) -> None:
    """docs/reviews/16-release-upgrade.md:165 -- %DEST% sat inside a single-quoted
    PowerShell string, so every backup under C:\\Users\\O'Brien\\... failed."""
    install = _install(tmp_path, "O'Brien Lab")
    result = _run_backup(install)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Backup saved" in result.stdout, result.stdout
    zips = _zips(install)
    assert len(zips) == 1
    assert _entries(zips[0]) == _data_files(install)


@windows_only
@pytest.mark.parametrize("case", HIDDEN_CASES)
def test_backup_bat_is_not_failed_by_hidden_files(tmp_path: Path, case: str) -> None:
    """A hidden file (desktop.ini, an Office lock file) is not a failed backup.

    Compress-Archive in Windows PowerShell 5.1 leaves hidden files, and everything in a
    hidden folder, out of the zip. The script counted them with -Force, so one desktop.ini
    made it throw "the zip holds 2 of 3 file(s)" and print "Backup FAILED" for a backup
    that held everything else. Every visible file must still be in the zip, and the files
    that cannot be are named in a note rather than left out in silence.
    """
    install = _install(tmp_path)
    hidden = _add_hidden_files(install, case)
    assert hidden <= _data_files(install), "the test did not place the hidden file"
    result = _run_backup(install)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Backup FAILED" not in result.stdout, result.stdout
    assert "Backup saved" in result.stdout, result.stdout
    zips = _zips(install)
    assert len(zips) == 1, f"expected one zip, got {[p.name for p in zips]}"
    assert _entries(zips[0]) == _data_files(install) - hidden, (
        "the zip must hold every visible file, and only the hidden ones may be missing"
    )
    assert f"Note: {len(hidden)} file(s)" in result.stdout, result.stdout
    assert NOT_IN_ZIP in result.stdout, result.stdout


@windows_only
def test_backup_bat_with_only_hidden_files_writes_an_empty_zip_and_says_so(tmp_path: Path) -> None:
    """Nothing visible to copy: the empty-zip branch, with the note, not a failure."""
    install = tmp_path / "only_hidden"
    (install / "results").mkdir(parents=True)
    shutil.copy2(BACKUP_BAT, install / "backup-projects.bat")
    hidden = _add_hidden_files(install, "hidden_system_desktop_ini")
    result = _run_backup(install)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "Backup saved" in result.stdout, result.stdout
    zips = _zips(install)
    assert len(zips) == 1, f"expected one zip, got {[p.name for p in zips]}"
    assert _entries(zips[0]) == set()
    assert f"Note: {len(hidden)} file(s)" in result.stdout, result.stdout
    assert NOT_IN_ZIP in result.stdout, result.stdout


@windows_only
def test_backup_bat_still_fails_closed_with_hidden_files_present(tmp_path: Path) -> None:
    """Not counting hidden files must not weaken the check for a file that IS missing.

    A file the app holds open is not hidden, so it is still expected, still absent
    from the zip, and still fails the backup. The hidden-file note is success-only.
    """
    install = _install(tmp_path)
    _add_hidden_files(install, "hidden_system_desktop_ini")
    with held_open(install / "results" / "screening_results.csv"):
        result = _run_backup(install)

    assert result.returncode == 1, result.stdout + result.stderr
    assert "Backup saved" not in result.stdout, result.stdout
    assert "Backup FAILED" in result.stdout, result.stdout
    assert NOT_IN_ZIP not in result.stdout, "the hidden-file note belongs to the success path only"
    assert _zips(install) == [], "a short zip was kept and dated as if it were complete"


def test_backup_bat_counts_only_what_compress_archive_includes() -> None:
    """Static guard, so the Linux suite notices -Force coming back onto the count.

    Compress-Archive (Windows PowerShell 5.1) does not use -Force, so the expected
    count must not either; the hidden files are counted on their own line.
    """
    lines = BACKUP_BAT.read_text(encoding="utf-8").splitlines()
    want = [line for line in lines if "$want = @(" in line]
    hidden = [line for line in lines if "$hidden = @(" in line]
    assert len(want) == 1 and len(hidden) == 1, (want, hidden)
    assert "-Recurse" in want[0] and "-File" in want[0], want[0]
    assert "-Force" not in want[0], "the expected count must match what Compress-Archive includes"
    assert "-Force" in hidden[0], "the files it leaves out are counted with -Force, to be named"
    assert "$hidden -gt 0" in "\n".join(lines), "the note is printed only when something was left out"


def test_backup_bat_checks_what_compress_archive_wrote() -> None:
    """Static guard, so the Linux suite notices the guard being removed."""
    text = BACKUP_BAT.read_text(encoding="utf-8")
    assert "-ErrorAction Stop" in text, "Compress-Archive's errors are non-terminating by default"
    assert "$ErrorActionPreference = 'Stop'" in text
    assert "exit 1" in text, "the PowerShell block must fail the batch file"
    assert "$got -lt $want" in text, "the entry count written must be checked against the files on disk"
    assert "Backup FAILED" in text
