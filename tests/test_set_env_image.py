"""scripts/set-env-image.{sh,ps1}: keep DOCKING_PRO_IMAGE in .env in step with VERSION.

Every row of the rule table is run against the POSIX sh script and against the
.ps1 twin, with the same cases and the same log wording. No one machine here
runs both: the container leg has sh and no PowerShell, a Windows host runs only
the .ps1 half (pwsh on PATH, or Windows PowerShell).
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SH_SCRIPT = ROOT / "scripts" / "set-env-image.sh"
PS_SCRIPT = ROOT / "scripts" / "set-env-image.ps1"

API_KEY = "DOCKING_PRO_API_KEY=sk-test-SECRET-api-7f3a9c"
LICENSE_KEY = "DOCKING_PRO_LICENSE_KEY=LIC-SECRET-license-b81e44"
SECRET_VALUES = ("sk-test-SECRET-api-7f3a9c", "LIC-SECRET-license-b81e44")


def _powershell() -> list[str] | None:
    pwsh = shutil.which("pwsh")
    if pwsh:
        return [pwsh]
    if sys.platform == "win32":
        ps = shutil.which("powershell.exe") or shutil.which("powershell")
        if ps:
            return [ps]
    return None


HAS_SH = sys.platform != "win32" and shutil.which("sh") is not None
POWERSHELL = _powershell()

RUNNERS = [
    pytest.param("sh", marks=pytest.mark.skipif(not HAS_SH, reason="POSIX sh not available")),
    pytest.param(
        "ps1",
        marks=pytest.mark.skipif(POWERSHELL is None, reason="pwsh not on PATH"),
    ),
]


def _run(runner: str, install: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    if runner == "sh":
        cmd = ["sh", str(SH_SCRIPT), str(install), *extra]
    else:
        assert POWERSHELL is not None
        cmd = [
            *POWERSHELL,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(PS_SCRIPT),
            str(install),
            *extra,
        ]
    return subprocess.run(cmd, capture_output=True, text=True, check=False)


def _install(tmp_path: Path, env: bytes | None, version: str = "1.0.4") -> Path:
    install = tmp_path / "install"
    install.mkdir()
    (install / "VERSION").write_text(version + "\n", encoding="utf-8")
    if env is not None:
        (install / ".env").write_bytes(env)
    return install


def _env(*lines: str, eol: str = "\n", trailing: bool = True) -> bytes:
    text = eol.join(lines) + (eol if trailing else "")
    return text.encode("utf-8")


def _backups(install: Path) -> list[Path]:
    return sorted(install.glob(".env.pre-upgrade.*"))


def _image_lines(data: bytes) -> list[bytes]:
    return [
        line
        for line in data.split(b"\n")
        if line.lstrip().startswith(b"DOCKING_PRO_IMAGE=")
    ]


def _assert_no_secrets(result: subprocess.CompletedProcess[str]) -> None:
    for secret in SECRET_VALUES:
        assert secret not in result.stdout
        assert secret not in result.stderr


@pytest.fixture(params=RUNNERS)
def runner(request) -> str:
    return request.param


# ── Table rows ──────────────────────────────────────────────────────────────


def test_missing_line_is_appended(runner: str, tmp_path: Path) -> None:
    original = _env("DOCKING_PRO_TIER=pro", API_KEY, LICENSE_KEY)
    install = _install(tmp_path, original)
    result = _run(runner, install)
    assert result.returncode == 0, result.stderr
    data = (install / ".env").read_bytes()
    assert data == original + b"DOCKING_PRO_IMAGE=docking-pro:1.0.4\n"
    assert "DOCKING_PRO_IMAGE was not set; added docking-pro:1.0.4" in result.stdout
    backups = _backups(install)
    assert len(backups) == 1 and backups[0].name.startswith(".env.pre-upgrade.none.")
    assert backups[0].read_bytes() == original
    _assert_no_secrets(result)


def test_empty_value_is_filled_in_place(runner: str, tmp_path: Path) -> None:
    original = _env("DOCKING_PRO_IMAGE=", API_KEY)
    install = _install(tmp_path, original)
    result = _run(runner, install)
    assert result.returncode == 0, result.stderr
    assert (install / ".env").read_bytes() == _env("DOCKING_PRO_IMAGE=docking-pro:1.0.4", API_KEY)


def test_older_cpu_tag_is_bumped_and_backed_up(runner: str, tmp_path: Path) -> None:
    original = _env("DOCKING_PRO_TIER=enterprise", "DOCKING_PRO_IMAGE=docking-pro:1.0.3", API_KEY, LICENSE_KEY)
    install = _install(tmp_path, original)
    result = _run(runner, install)
    assert result.returncode == 0, result.stderr
    data = (install / ".env").read_bytes()
    assert data == original.replace(b"docking-pro:1.0.3", b"docking-pro:1.0.4")
    assert "DOCKING_PRO_IMAGE: docking-pro:1.0.3 -> docking-pro:1.0.4 (backup: .env.pre-upgrade.1.0.3." in result.stdout
    backups = _backups(install)
    assert len(backups) == 1
    assert backups[0].name.startswith(".env.pre-upgrade.1.0.3.")
    assert backups[0].read_bytes() == original
    _assert_no_secrets(result)


def test_older_gpu_tag_stays_gpu(runner: str, tmp_path: Path) -> None:
    original = _env("DOCKING_PRO_IMAGE=docking-pro-gpu:1.0.1", API_KEY)
    install = _install(tmp_path, original)
    result = _run(runner, install)
    assert result.returncode == 0, result.stderr
    assert _image_lines((install / ".env").read_bytes()) == [b"DOCKING_PRO_IMAGE=docking-pro-gpu:1.0.4"]
    assert len(_backups(install)) == 1


def test_equal_tag_is_unchanged(runner: str, tmp_path: Path) -> None:
    original = _env("DOCKING_PRO_IMAGE=docking-pro:1.0.4", API_KEY)
    install = _install(tmp_path, original)
    result = _run(runner, install)
    assert result.returncode == 0, result.stderr
    assert (install / ".env").read_bytes() == original
    assert "matches VERSION 1.0.4; unchanged." in result.stdout
    assert _backups(install) == []


def test_newer_tag_is_never_downgraded(runner: str, tmp_path: Path) -> None:
    original = _env("DOCKING_PRO_IMAGE=docking-pro:1.0.5", API_KEY)
    install = _install(tmp_path, original)
    result = _run(runner, install)
    assert result.returncode == 0, result.stderr
    assert (install / ".env").read_bytes() == original
    assert "WARNING: DOCKING_PRO_IMAGE=docking-pro:1.0.5 is newer than VERSION 1.0.4; not downgrading." in result.stdout
    assert _backups(install) == []


@pytest.mark.parametrize(
    "value",
    [
        "registry.example.com/docking-pro:1.0.3",
        "docking-pro:latest",
        "docking-pro@sha256:" + "a" * 64,
        "docking-pro:1.0.3-rc1",
        "other-image:1.0.3",
    ],
)
def test_custom_images_are_left_alone(runner: str, tmp_path: Path, value: str) -> None:
    original = _env(f"DOCKING_PRO_IMAGE={value}", API_KEY)
    install = _install(tmp_path, original)
    result = _run(runner, install)
    assert result.returncode == 0, result.stderr
    assert (install / ".env").read_bytes() == original
    assert f"WARNING: DOCKING_PRO_IMAGE={value} is not a docking-pro:<version> tag; left unchanged." in result.stdout
    assert _backups(install) == []


def test_pin_keeps_an_older_tag(runner: str, tmp_path: Path) -> None:
    original = _env("DOCKING_PRO_IMAGE=docking-pro:1.0.3", "DOCKING_PRO_IMAGE_PIN=1", API_KEY)
    install = _install(tmp_path, original)
    result = _run(runner, install)
    assert result.returncode == 0, result.stderr
    assert (install / ".env").read_bytes() == original
    assert "DOCKING_PRO_IMAGE_PIN=1 in .env; leaving DOCKING_PRO_IMAGE=docking-pro:1.0.3 unchanged." in result.stdout
    assert _backups(install) == []


def test_versions_compare_numerically(runner: str, tmp_path: Path) -> None:
    install = _install(tmp_path, _env("DOCKING_PRO_IMAGE=docking-pro:1.0.9"), version="1.0.10")
    result = _run(runner, install)
    assert result.returncode == 0, result.stderr
    assert _image_lines((install / ".env").read_bytes()) == [b"DOCKING_PRO_IMAGE=docking-pro:1.0.10"]

    other = tmp_path / "other"
    other.mkdir()
    newer = _install(other, _env("DOCKING_PRO_IMAGE=docking-pro:1.0.10"), version="1.0.9")
    result = _run(runner, newer)
    assert result.returncode == 0, result.stderr
    assert _image_lines((newer / ".env").read_bytes()) == [b"DOCKING_PRO_IMAGE=docking-pro:1.0.10"]
    assert "not downgrading" in result.stdout


# ── Byte preservation ──────────────────────────────────────────────────────


def test_crlf_file_stays_crlf(runner: str, tmp_path: Path) -> None:
    original = _env("DOCKING_PRO_TIER=pro", "DOCKING_PRO_IMAGE=docking-pro:1.0.3", API_KEY, eol="\r\n")
    install = _install(tmp_path, original)
    assert _run(runner, install).returncode == 0
    data = (install / ".env").read_bytes()
    assert data == original.replace(b"1.0.3", b"1.0.4")
    assert data.count(b"\r\n") == data.count(b"\n") == 3


def test_crlf_file_append_uses_crlf(runner: str, tmp_path: Path) -> None:
    original = _env("DOCKING_PRO_TIER=pro", API_KEY, eol="\r\n")
    install = _install(tmp_path, original)
    assert _run(runner, install).returncode == 0
    assert (install / ".env").read_bytes() == original + b"DOCKING_PRO_IMAGE=docking-pro:1.0.4\r\n"


def test_lf_file_stays_lf(runner: str, tmp_path: Path) -> None:
    original = _env("DOCKING_PRO_IMAGE=docking-pro:1.0.3", API_KEY)
    install = _install(tmp_path, original)
    assert _run(runner, install).returncode == 0
    data = (install / ".env").read_bytes()
    assert b"\r" not in data
    assert data == original.replace(b"1.0.3", b"1.0.4")


def test_file_without_trailing_newline(runner: str, tmp_path: Path) -> None:
    original = _env(API_KEY, "DOCKING_PRO_IMAGE=docking-pro:1.0.3", trailing=False)
    install = _install(tmp_path, original)
    assert _run(runner, install).returncode == 0
    assert (install / ".env").read_bytes() == original.replace(b"1.0.3", b"1.0.4")

    other = tmp_path / "other"
    other.mkdir()
    no_line = _install(other, _env(API_KEY, trailing=False))
    assert _run(runner, no_line).returncode == 0
    assert (no_line / ".env").read_bytes() == _env(API_KEY, "DOCKING_PRO_IMAGE=docking-pro:1.0.4")


def test_only_the_image_line_changes(runner: str, tmp_path: Path) -> None:
    lines = [
        "# Arene Docking customer settings",
        "DOCKING_PRO_USE_PREBUILT=true",
        "DOCKING_PRO_IMAGE=docking-pro:1.0.2",
        "   ",
        API_KEY,
        LICENSE_KEY,
        "DOCKING_PRO_AUDIT_HMAC_KEY=hmac with spaces = and equals",
        "# DOCKING_PRO_IMAGE=docking-pro:0.9.0",
        "DOCKING_PRO_TIER=enterprise",
    ]
    original = _env(*lines)
    install = _install(tmp_path, original)
    assert _run(runner, install).returncode == 0
    before = original.split(b"\n")
    after = (install / ".env").read_bytes().split(b"\n")
    assert len(before) == len(after)
    changed = [i for i, (a, b) in enumerate(zip(before, after)) if a != b]
    assert changed == [2]
    assert after[2] == b"DOCKING_PRO_IMAGE=docking-pro:1.0.4"


def test_last_of_duplicate_lines_wins(runner: str, tmp_path: Path) -> None:
    original = _env("DOCKING_PRO_IMAGE=docking-pro:1.0.1", API_KEY, "DOCKING_PRO_IMAGE=docking-pro:1.0.3")
    install = _install(tmp_path, original)
    assert _run(runner, install).returncode == 0
    assert (install / ".env").read_bytes() == _env(
        "DOCKING_PRO_IMAGE=docking-pro:1.0.1", API_KEY, "DOCKING_PRO_IMAGE=docking-pro:1.0.4"
    )


# ── Idempotence, --check, safety ───────────────────────────────────────────


def test_second_run_is_a_no_op(runner: str, tmp_path: Path) -> None:
    install = _install(tmp_path, _env("DOCKING_PRO_IMAGE=docking-pro:1.0.3", API_KEY))
    assert _run(runner, install).returncode == 0
    after_first = (install / ".env").read_bytes()
    second = _run(runner, install)
    assert second.returncode == 0
    assert (install / ".env").read_bytes() == after_first
    assert len(_backups(install)) == 1
    assert "unchanged" in second.stdout


def test_check_writes_nothing(runner: str, tmp_path: Path) -> None:
    original = _env("DOCKING_PRO_IMAGE=docking-pro:1.0.3", API_KEY, LICENSE_KEY)
    install = _install(tmp_path, original)
    result = _run(runner, install, "--check")
    assert result.returncode == 0, result.stderr
    assert "--check: would change DOCKING_PRO_IMAGE: docking-pro:1.0.3 -> docking-pro:1.0.4 (nothing written)." in result.stdout
    assert (install / ".env").read_bytes() == original
    assert sorted(p.name for p in install.iterdir()) == [".env", "VERSION"]
    _assert_no_secrets(result)


def test_secrets_never_printed(runner: str, tmp_path: Path) -> None:
    for i, image in enumerate(("docking-pro:1.0.3", "docking-pro:1.0.4", "docking-pro:9.9.9", "custom:x")):
        sub = tmp_path / f"case{i}"
        sub.mkdir()
        install = _install(sub, _env(API_KEY, LICENSE_KEY, f"DOCKING_PRO_IMAGE={image}"))
        _assert_no_secrets(_run(runner, install))
        _assert_no_secrets(_run(runner, install, "--check"))


def test_no_temp_files_left_behind(runner: str, tmp_path: Path) -> None:
    install = _install(tmp_path, _env("DOCKING_PRO_IMAGE=docking-pro:1.0.3"))
    assert _run(runner, install).returncode == 0
    names = sorted(p.name for p in install.iterdir())
    assert names[0] == ".env" and names[-1] == "VERSION" and len(names) == 3


def test_missing_env_is_not_created(runner: str, tmp_path: Path) -> None:
    install = _install(tmp_path, None)
    result = _run(runner, install)
    assert result.returncode == 0, result.stderr
    assert not (install / ".env").exists()


def test_missing_install_dir_is_an_error(runner: str, tmp_path: Path) -> None:
    result = _run(runner, tmp_path / "nope")
    assert result.returncode != 0


@pytest.mark.skipif(not HAS_SH, reason="POSIX permissions")
def test_sh_keeps_env_owner_only(tmp_path: Path) -> None:
    install = _install(tmp_path, _env("DOCKING_PRO_IMAGE=docking-pro:1.0.3", API_KEY))
    os.chmod(install / ".env", 0o644)
    assert _run("sh", install).returncode == 0
    for path in (install / ".env", *_backups(install)):
        assert not path.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO), path


@pytest.mark.skipif(not HAS_SH or os.geteuid() == 0, reason="needs POSIX non-root")
def test_sh_unreadable_env_is_an_error(tmp_path: Path) -> None:
    original = _env("DOCKING_PRO_IMAGE=docking-pro:1.0.3")
    install = _install(tmp_path, original)
    os.chmod(install / ".env", 0)
    try:
        result = _run("sh", install)
    finally:
        os.chmod(install / ".env", 0o600)
    assert result.returncode != 0
    assert (install / ".env").read_bytes() == original
    assert _backups(install) == []


def test_scripts_share_log_wording() -> None:
    sh = SH_SCRIPT.read_text(encoding="utf-8")
    ps = PS_SCRIPT.read_text(encoding="utf-8")
    for phrase in (
        "[set-env-image]",
        "is not a docking-pro:<version> tag; left unchanged.",
        "not downgrading.",
        "DOCKING_PRO_IMAGE_PIN=1 in .env; leaving DOCKING_PRO_IMAGE=",
        "--check: would change DOCKING_PRO_IMAGE:",
        "was not set; added",
        ".env.pre-upgrade.",
    ):
        assert phrase in sh, phrase
        assert phrase in ps, phrase
    # PowerShell 5.1 on customer hosts: no pwsh-only syntax, byte-exact I/O.
    assert "ReadAllBytes" in ps and "WriteAllBytes" in ps
    assert "??" not in ps
    # POSIX sh only.
    assert sh.startswith("#!/bin/sh\n")
    assert "[[" not in sh
