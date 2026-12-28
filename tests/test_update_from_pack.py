"""Customer upgrades must end up running docking-pro:<pack VERSION>.

- update-from-pack.sh end to end with a fake ``docker`` on PATH.
- start.sh / start-desktop.sh: a running container with an older image is
  recreated (compose up -d) instead of attached; the matching image attaches.
- update-from-pack.bat / open.bat: static checks (the host suite runs on Linux).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
POSIX = sys.platform != "win32" and shutil.which("bash") is not None
posix_only = pytest.mark.skipif(not POSIX, reason="needs bash (Linux/macOS)")

API_KEY = "DOCKING_PRO_API_KEY=sk-test-SECRET-api-55aa01"
LICENSE_KEY = "DOCKING_PRO_LICENSE_KEY=LIC-SECRET-license-77bb02"
PACK_API_KEY = "DOCKING_PRO_API_KEY=pack-NEW-random-key-should-not-land"

FAKE_DOCKER = r"""#!/bin/sh
# Fake docker for tests: records every call, answers what the launchers ask.
printf '%s\n' "$*" >> "${FAKE_DOCKER_LOG}"
case "$1" in
  info|version) exit 0 ;;
  load)
    [ "${FAKE_DOCKER_FAIL_LOAD:-0}" = "1" ] && { echo "fake: load failed" >&2; exit 1; }
    # With FAKE_DOCKER_STORE, a "tar" holds the tags it provides, one per line.
    [ -n "${FAKE_DOCKER_STORE:-}" ] && { cat "$3"; echo; } >> "${FAKE_DOCKER_STORE}"
    echo "Loaded image: fake"; exit 0 ;;
  image)
    case "$2" in
      inspect)
        [ "${FAKE_DOCKER_FAIL_INSPECT:-0}" = "1" ] && exit 1
        [ -n "${FAKE_DOCKER_STORE:-}" ] || exit 0
        grep -qxF "$3" "${FAKE_DOCKER_STORE}" 2>/dev/null; exit $? ;;
      ls)
        # image ls -q <repo>
        [ -n "${FAKE_DOCKER_STORE:-}" ] || exit 0
        grep "^$4:" "${FAKE_DOCKER_STORE}" 2>/dev/null | sed 's/.*/0123456789ab/'
        exit 0 ;;
    esac
    exit 0 ;;
  inspect) printf '%s\n' "${FAKE_OWN_IMAGE:-}"; exit 0 ;;
  ps)
    case "$*" in *publish=8000*) [ -n "${FAKE_OWN_ID:-}" ] && printf '%s\n' "${FAKE_OWN_ID}" ;; esac
    exit 0 ;;
  compose)
    case "$*" in *" ps -q "*) [ -n "${FAKE_OWN_ID:-}" ] && printf '%s\n' "${FAKE_OWN_ID}" ;; esac
    exit 0 ;;
  *) exit 0 ;;
esac
"""

FAKE_CURL = """#!/bin/sh
printf '{"status":"ok"}\\n200'
"""


def _write_exe(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def _fake_bin(tmp_path: Path) -> Path:
    fake = tmp_path / "fakebin"
    fake.mkdir()
    _write_exe(fake / "docker", FAKE_DOCKER)
    _write_exe(fake / "curl", FAKE_CURL)
    for noop in ("ss", "netstat", "xdg-open", "open", "cmd.exe", "sg"):
        _write_exe(fake / noop, "#!/bin/sh\nexit 0\n")
    return fake


def _env(tmp_path: Path, fake: Path, **extra: str) -> dict[str, str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("DOCKING_PRO") and k not in ("LOCALAPPDATA", "ARENE_SILENT")
    }
    env["PATH"] = f"{fake}:/usr/bin:/bin"
    env["HOME"] = str(tmp_path)
    env["FAKE_DOCKER_LOG"] = str(tmp_path / "docker.log")
    env.update(extra)
    return env


def _docker_calls(tmp_path: Path) -> list[str]:
    log = tmp_path / "docker.log"
    return log.read_text(encoding="utf-8").splitlines() if log.is_file() else []


# ── update-from-pack.sh ─────────────────────────────────────────────────────


def _make_old_install(tmp_path: Path) -> tuple[Path, bytes]:
    install = tmp_path / "install"
    install.mkdir()
    (install / "VERSION").write_text("1.0.3\n", encoding="utf-8")
    (install / "docker-compose.customer.yml").write_text("services: {}\n", encoding="utf-8")
    (install / "start.sh").write_text("#!/bin/sh\necho old start\n", encoding="utf-8")
    env = (
        "DOCKING_PRO_USE_PREBUILT=true\r\n"
        "DOCKING_PRO_IMAGE=docking-pro:1.0.3\r\n"
        "DOCKING_PRO_TIER=enterprise\r\n"
        f"{API_KEY}\r\n{LICENSE_KEY}\r\n"
    ).encode()
    (install / ".env").write_bytes(env)
    (install / "workspaces" / "station-a").mkdir(parents=True)
    (install / "workspaces" / "station-a" / "project.txt").write_text("customer data", encoding="utf-8")
    return install, env


def _make_new_pack(tmp_path: Path) -> Path:
    pack = tmp_path / "docking-pro-enterprise-v1.0.4"
    (pack / "scripts").mkdir(parents=True)
    (pack / "VERSION").write_text("1.0.4\n", encoding="utf-8")
    (pack / "docker-compose.customer.yml").write_text("services: {} # new\n", encoding="utf-8")
    (pack / "docking-pro-image.tar").write_bytes(b"not a real image")
    (pack / "start.sh").write_text("#!/bin/sh\necho new start\n", encoding="utf-8")
    (pack / ".env").write_text(
        f"DOCKING_PRO_IMAGE=docking-pro:1.0.4\n{PACK_API_KEY}\n", encoding="utf-8"
    )
    (pack / "workspaces" / "station-a").mkdir(parents=True)
    (pack / "workspaces" / "station-a" / "project.txt").write_text("pack sample", encoding="utf-8")
    shutil.copy2(ROOT / "update-from-pack.sh", pack / "update-from-pack.sh")
    shutil.copy2(ROOT / "scripts" / "set-env-image.sh", pack / "scripts" / "set-env-image.sh")
    return pack


def _tool_bin_without_rsync(tmp_path: Path, fake: Path) -> str:
    """PATH with only the tools the script needs, so the cp -a fallback runs."""
    tools = tmp_path / "tools"
    tools.mkdir()
    for name in (
        "bash", "sh", "awk", "sed", "tr", "cp", "basename", "dirname", "date",
        "tail", "od", "mv", "chmod", "cat", "rm", "mkdir", "env", "head", "cmp", "grep",
    ):
        found = shutil.which(name)
        if found:
            (tools / name).symlink_to(found)
    return f"{fake}:{tools}"


@posix_only
@pytest.mark.parametrize("copier", ["default", "cp-fallback"])
@pytest.mark.parametrize("invocation", ["from-install", "from-pack"])
def test_update_from_pack_sh_success(tmp_path: Path, copier: str, invocation: str) -> None:
    install, env_before = _make_old_install(tmp_path)
    pack = _make_new_pack(tmp_path)
    fake = _fake_bin(tmp_path)
    env = _env(tmp_path, fake)
    if copier == "cp-fallback":
        env["PATH"] = _tool_bin_without_rsync(tmp_path, fake)
    if invocation == "from-install":
        shutil.copy2(ROOT / "update-from-pack.sh", install / "update-from-pack.sh")
        cmd = ["bash", str(install / "update-from-pack.sh"), str(pack)]
    else:
        # 1.0.3 installs have no update-from-pack.sh: run the pack's copy from the install.
        cmd = ["bash", str(pack / "update-from-pack.sh"), str(pack)]
    result = subprocess.run(cmd, cwd=install, env=env, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr

    env_after = (install / ".env").read_bytes()
    assert env_after == env_before.replace(b"docking-pro:1.0.3", b"docking-pro:1.0.4")
    for key in (API_KEY, LICENSE_KEY):
        assert key.encode() + b"\r\n" in env_after
    assert PACK_API_KEY.encode() not in env_after
    backups = sorted(install.glob(".env.pre-upgrade.1.0.3.*"))
    assert len(backups) == 1 and backups[0].read_bytes() == env_before

    out = result.stdout
    assert re.search(
        r"Updated 1\.0\.3 -> 1\.0\.4\. Image: docking-pro:1\.0\.4\. "
        r"Your \.env keys were kept \(backup: \.env\.pre-upgrade\.1\.0\.3\.[0-9-]+\)\.",
        out,
    ), out
    assert "./start-desktop.sh" in out
    for secret in ("sk-test-SECRET", "LIC-SECRET", "pack-NEW-random"):
        assert secret not in result.stdout + result.stderr

    # New files in, customer data untouched.
    assert (install / "VERSION").read_text(encoding="utf-8").strip() == "1.0.4"
    assert "new start" in (install / "start.sh").read_text(encoding="utf-8")
    assert (install / "scripts" / "set-env-image.sh").is_file()
    assert (install / "workspaces" / "station-a" / "project.txt").read_text(encoding="utf-8") == "customer data"

    calls = _docker_calls(tmp_path)
    load = next(i for i, c in enumerate(calls) if c.startswith("load -i"))
    inspect = next(i for i, c in enumerate(calls) if c == "image inspect docking-pro:1.0.4")
    down = next(i for i, c in enumerate(calls) if c.startswith("compose") and c.endswith(" down"))
    assert load < inspect < down, calls


@posix_only
@pytest.mark.parametrize("failure", ["FAKE_DOCKER_FAIL_LOAD", "FAKE_DOCKER_FAIL_INSPECT"])
def test_update_from_pack_sh_failed_load_changes_nothing(tmp_path: Path, failure: str) -> None:
    install, env_before = _make_old_install(tmp_path)
    shutil.copy2(ROOT / "update-from-pack.sh", install / "update-from-pack.sh")
    pack = _make_new_pack(tmp_path)
    fake = _fake_bin(tmp_path)
    result = subprocess.run(
        ["bash", str(install / "update-from-pack.sh"), str(pack)],
        cwd=install,
        env=_env(tmp_path, fake, **{failure: "1"}),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert (install / ".env").read_bytes() == env_before
    assert list(install.glob(".env.pre-upgrade.*")) == []
    assert (install / "VERSION").read_text(encoding="utf-8").strip() == "1.0.3"
    assert "Nothing was changed" in result.stderr
    # The old install was never stopped.
    assert not any(c.startswith("compose") for c in _docker_calls(tmp_path))


@posix_only
def test_update_from_pack_sh_rejects_bad_pack(tmp_path: Path) -> None:
    install, env_before = _make_old_install(tmp_path)
    shutil.copy2(ROOT / "update-from-pack.sh", install / "update-from-pack.sh")
    bad = tmp_path / "not-a-pack"
    bad.mkdir()
    fake = _fake_bin(tmp_path)
    for target in (bad, install):
        result = subprocess.run(
            ["bash", str(install / "update-from-pack.sh"), str(target)],
            cwd=install, env=_env(tmp_path, fake), capture_output=True, text=True, check=False,
        )
        assert result.returncode != 0
    assert (install / ".env").read_bytes() == env_before
    assert _docker_calls(tmp_path) == []


# ── start.sh / start-desktop.sh never attach to a stale container ──────────


def _make_customer_install(tmp_path: Path, env_image: str) -> Path:
    install = tmp_path / "install"
    (install / "scripts" / "lib").mkdir(parents=True)
    for rel in (
        "start.sh",
        "start-desktop.sh",
        "scripts/set-env-image.sh",
        "scripts/resolve-compose-file.py",
        "scripts/lib/compose-file.sh",
        "docker-compose.customer.yml",
    ):
        shutil.copy2(ROOT / rel, install / rel)
    (install / "VERSION").write_text("1.0.4\n", encoding="utf-8")
    (install / ".env").write_text(
        "DOCKING_PRO_USE_PREBUILT=true\n"
        f"DOCKING_PRO_IMAGE={env_image}\n"
        "DOCKING_PRO_DEPLOY=customer\n"
        "DOCKING_PRO_TIER=academic\n"
        "DOCKING_PRO_UI=react\n"
        f"{API_KEY}\n",
        encoding="utf-8",
    )
    # Skip seeding from the image (no docker run in tests).
    (install / "config").mkdir()
    (install / "config" / "default.yaml").write_text("x: 1\n", encoding="utf-8")
    (install / "data" / "examples" / "sample_report_pack").mkdir(parents=True)
    return install


def _run_start(tmp_path: Path, install: Path, own_image: str) -> subprocess.CompletedProcess[str]:
    fake = _fake_bin(tmp_path)
    env = _env(tmp_path, fake, FAKE_OWN_ID="c0ffee123456", FAKE_OWN_IMAGE=own_image)
    return subprocess.run(
        ["bash", str(install / "start.sh")],
        cwd=install, env=env, capture_output=True, text=True, check=False, timeout=120,
    )


def _up_calls(tmp_path: Path) -> list[str]:
    return [c for c in _docker_calls(tmp_path) if c.startswith("compose") and " up " in f"{c} "]


@posix_only
def test_start_sh_recreates_container_running_old_image(tmp_path: Path) -> None:
    install = _make_customer_install(tmp_path, "docking-pro:1.0.4")
    result = _run_start(tmp_path, install, own_image="docking-pro:1.0.3")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "uses docking-pro:1.0.3, expected docking-pro:1.0.4; recreating" in result.stdout
    assert _up_calls(tmp_path) == ["compose -f docker-compose.customer.yml up -d"]
    assert "attaching" not in result.stdout


@posix_only
def test_start_sh_attaches_when_image_matches(tmp_path: Path) -> None:
    install = _make_customer_install(tmp_path, "docking-pro:1.0.4")
    result = _run_start(tmp_path, install, own_image="docking-pro:1.0.4")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "already running and healthy; attaching" in result.stdout
    assert _up_calls(tmp_path) == []
    assert not any(c.startswith("rm -f") for c in _docker_calls(tmp_path))


@posix_only
def test_start_sh_heals_env_then_recreates(tmp_path: Path) -> None:
    """Files copied in by hand: .env still says 1.0.3 and 1.0.3 is running."""
    install = _make_customer_install(tmp_path, "docking-pro:1.0.3")
    result = _run_start(tmp_path, install, own_image="docking-pro:1.0.3")
    assert result.returncode == 0, result.stdout + result.stderr
    env_text = (install / ".env").read_text(encoding="utf-8")
    assert "DOCKING_PRO_IMAGE=docking-pro:1.0.4\n" in env_text
    assert API_KEY in env_text
    assert len(list(install.glob(".env.pre-upgrade.1.0.3.*"))) == 1
    assert "recreating it with docker compose up -d" in result.stdout
    assert _up_calls(tmp_path) == ["compose -f docker-compose.customer.yml up -d"]
    assert "sk-test-SECRET" not in result.stdout + result.stderr


@posix_only
def test_start_sh_pinned_install_keeps_old_image(tmp_path: Path) -> None:
    install = _make_customer_install(tmp_path, "docking-pro:1.0.3")
    with (install / ".env").open("a", encoding="utf-8") as fh:
        fh.write("DOCKING_PRO_IMAGE_PIN=1\n")
    result = _run_start(tmp_path, install, own_image="docking-pro:1.0.3")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "DOCKING_PRO_IMAGE=docking-pro:1.0.3\n" in (install / ".env").read_text(encoding="utf-8")
    assert "attaching" in result.stdout
    assert _up_calls(tmp_path) == []


@posix_only
@pytest.mark.parametrize("own_image,recreate", [("docking-pro:1.0.3", True), ("docking-pro:1.0.4", False)])
def test_start_desktop_sh_recreates_stale_container_before_app(
    tmp_path: Path, own_image: str, recreate: bool
) -> None:
    install = _make_customer_install(tmp_path, "docking-pro:1.0.3")
    (install / "bin").mkdir()
    _write_exe(install / "bin" / "docking-pro-desktop", "#!/bin/sh\necho desktop-launched\n")
    fake = _fake_bin(tmp_path)
    env = _env(tmp_path, fake, FAKE_OWN_ID="c0ffee123456", FAKE_OWN_IMAGE=own_image)
    result = subprocess.run(
        ["bash", str(install / "start-desktop.sh")],
        cwd=install, env=env, capture_output=True, text=True, check=False, timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "desktop-launched" in result.stdout
    assert "DOCKING_PRO_IMAGE=docking-pro:1.0.4\n" in (install / ".env").read_text(encoding="utf-8")
    assert _up_calls(tmp_path) == (["compose -f docker-compose.customer.yml up -d"] if recreate else [])


# ── Windows scripts: static checks ─────────────────────────────────────────


def _bat(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def _label_body(text: str, label: str) -> str:
    start = text.index(f"\n:{label}\n")
    end = text.find("\n:", start + 2)
    return text[start : end if end != -1 else len(text)]


def test_update_from_pack_bat_sets_image_only_after_load_and_inspect() -> None:
    text = _bat("update-from-pack.bat")
    main = text[text.index("\n:main\n") :]
    load = main.index('docker load -i "!SRC!\\docking-pro-image.tar"')
    inspect = main.index('docker image inspect "!NEW_IMAGE!"')
    stop = main.index("docker compose -f docker-compose.customer.yml down")
    copy = main.index('robocopy "!SRC!" "%CD%"')
    sei = main.index('-File "scripts\\set-env-image.ps1"')
    # Image loaded and checked before anything is stopped or copied; .env last.
    assert load < inspect < stop < copy < sei
    assert main[load:inspect].count("if errorlevel 1 goto load_failed") == 1
    assert "if errorlevel 1 goto tag_missing" in main[inspect:stop]
    for label in ("load_failed", "tag_missing", "copy_failed", "load_failed_after_copy"):
        body = _label_body(text, label)
        assert "set-env-image" not in body, label
        assert "exit /b 1" in body, label
    # Existing guarantees: keep .env and customer data.
    assert '/XD workspaces runs results backups .git "!SRC!\\config" "!SRC!\\data" /XF .env' in text
    assert "Updated !OLD_VERSION! -^> !NEW_VERSION!. Image: !CUR_IMAGE!." in text
    assert "docking-pro-enterprise-v1.0.4" in text
    assert "v1.0.3" not in text


def test_update_from_pack_bat_runs_from_a_temp_copy() -> None:
    text = _bat("update-from-pack.bat")
    main = text[text.index("\n:main\n") :]
    assert 'copy /y "%~f0" "!ARENE_UPDATE_SELF!"' in main
    call_line = next(line for line in main.splitlines() if line.strip().startswith('call "!ARENE_UPDATE_SELF!"'))
    # The call and the exit must be one parsed line: the original file is
    # overwritten while the temp copy runs.
    assert "& exit /b !ARENE_RC!" in call_line
    assert main.index("ARENE_UPDATE_SELF") < main.index("robocopy")


# The update-from-pack.bat shipped in 1.0.1-1.0.3 packs: its robocopy line ends
# at byte 1052 (LF file) / 1083 (CRLF). cmd resumes reading the NEW file there.
OLD_BAT_RESUME_OFFSETS = (1052, 1083)


def test_update_from_pack_bat_legacy_resume_offsets() -> None:
    data = (ROOT / "update-from-pack.bat").read_bytes()
    assert data.count(b"\n") == data.count(b"\r\n"), "keep update-from-pack.bat CRLF (see .gitattributes)"
    for offset in OLD_BAT_RESUME_OFFSETS:
        assert data[offset - 2 : offset] == b"\r\n", offset
        line = data[offset:].split(b"\r\n", 1)[0]
        assert line.startswith(b"goto :legacy_resume"), (offset, line)
    text = data.decode("utf-8").replace("\r\n", "\n")
    assert "\n:legacy_resume\n:legacy_resume_lf_ending\n" in text
    legacy = text[text.index("\n:legacy_resume\n") : text.index("\n:apply_image\n")]
    load = legacy.index('docker load -i "%CD%\\docking-pro-image.tar"')
    inspect = legacy.index('docker image inspect "!NEW_IMAGE!"')
    assert load < inspect < legacy.index("goto apply_image")
    assert "GEQ 8 goto copy_failed" in legacy


def test_old_bat_offsets_match_the_file_that_shipped() -> None:
    """The fixture is the blob at 6ecc16e, unchanged until 435e484 rewrote it.

    This used to read a 1.0.3 pack out of release/, which no machine still has.
    """
    fixture = ROOT / "tests" / "fixtures" / "update_from_pack" / "update-from-pack-1.0.3.bat"
    # A Windows checkout may hold either ending, so derive both from one.
    lf = fixture.read_bytes().replace(b"\r\n", b"\n")
    ends = tuple(old.index(b"\n", old.index(b"robocopy ")) + 1 for old in (lf, lf.replace(b"\n", b"\r\n")))
    assert ends == OLD_BAT_RESUME_OFFSETS


def test_customer_bats_are_crlf() -> None:
    """cmd could not find :http_ok in an LF-only open.bat (1.0.4 rehearsal)."""
    for name in ("open.bat", "update-from-pack.bat"):
        data = (ROOT / name).read_bytes()
        assert data.count(b"\n") == data.count(b"\r\n") > 0, name
    attrs = (ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert "open.bat text eol=crlf" in attrs
    assert "update-from-pack.bat text eol=crlf" in attrs


def test_open_bat_heals_env_before_resolving_image() -> None:
    text = _bat("open.bat")
    sei = text.index('-File "scripts\\set-env-image.ps1"')
    assert text.index('if exist "scripts\\set-env-image.ps1"') < sei
    assert sei < text.index('set "IMAGE=docking-pro:!APP_VERSION!"')
    assert sei < text.index('if /I "%%A"=="DOCKING_PRO_IMAGE"')


def test_open_bat_checks_config_image_before_attaching_on_8000() -> None:
    text = _bat("open.bat")
    # First step probes only the dev UIs; :8000 waits for the image check.
    first = text.index("call :pick_ui")
    assert text[first:].startswith("call :pick_ui dev")
    pick = _label_body(text, "pick_ui")
    assert pick.index('if /I "%~1"=="dev" exit /b 1') < pick.index("8000/health")
    own = text[text.index("if defined OWN_API (") :]
    check = own.index('docker inspect --format "{{.Config.Image}}" "!OWN_API!"')
    mismatch = own.index('if /I not "!OWN_IMAGE!"=="!IMAGE!"')
    attach = own.index('set "UI_URL=http://127.0.0.1:8000/app"')
    assert check < mismatch < attach
    assert "goto compose_up" in own[mismatch:attach]
    assert own.index(":compose_up") < own.index("docker compose -f docker-compose.customer.yml up -d")
    # Docker unreachable but :8000 healthy: attach, and say the version was not checked.
    unchecked = _label_body(text, "attach_unchecked")
    assert "without checking its image version" in unchecked
    # Still never touches other containers or processes on :8000.
    assert "docker rm -f" not in text
    assert "PORT_8000_CONTAINER_CONFLICT" in text and "PORT_8000_PROCESS_CONFLICT" in text


# ── Review 16#1: customer config/ and data/ survive an upgrade ──────────────
# ── Review 16#2: GPU installs get the GPU image, or nothing changes ─────────

CUSTOMER_YAML = "docking_params:\n  exhaustiveness: 64  # customer edit\n"
PACK_YAML = "docking_params:\n  exhaustiveness: 16\n"
SNAPSHOT_GLOB = "backups/pre-upgrade-1.0.3-*"


def _add_customer_config_and_data(install: Path) -> None:
    (install / "config").mkdir()
    (install / "config" / "default.yaml").write_text(CUSTOMER_YAML, encoding="utf-8")
    (install / "config" / "lab.yaml").write_text("mine: true\n", encoding="utf-8")
    (install / "data" / "ccd_cache").mkdir(parents=True)
    (install / "data" / "ccd_cache" / "ABC.cif").write_text("customer ABC\n", encoding="utf-8")


def _add_pack_config_and_data(pack: Path) -> None:
    (pack / "config").mkdir()
    (pack / "config" / "default.yaml").write_text(PACK_YAML, encoding="utf-8")
    (pack / "config" / "product.example.yaml").write_text("new: file\n", encoding="utf-8")
    (pack / "data" / "ccd_cache").mkdir(parents=True)
    (pack / "data" / "ccd_cache" / "ABC.cif").write_text("vendor ABC\n", encoding="utf-8")
    (pack / "data" / "ccd_cache" / "NEW.cif").write_text("vendor NEW\n", encoding="utf-8")
    (pack / "data" / "examples").mkdir()
    (pack / "data" / "examples" / "sample.txt").write_text("sample\n", encoding="utf-8")


def _assert_config_and_data_kept(install: Path, env_before: bytes) -> None:
    cfg = install / "config"
    assert (cfg / "default.yaml").read_text(encoding="utf-8") == CUSTOMER_YAML
    assert (cfg / "default.yaml.pack-1.0.4").read_text(encoding="utf-8") == PACK_YAML
    assert (cfg / "lab.yaml").read_text(encoding="utf-8") == "mine: true\n"
    assert (cfg / "product.example.yaml").read_text(encoding="utf-8") == "new: file\n"
    data = install / "data"
    assert (data / "ccd_cache" / "ABC.cif").read_text(encoding="utf-8") == "customer ABC\n"
    assert (data / "ccd_cache" / "NEW.cif").read_text(encoding="utf-8") == "vendor NEW\n"
    assert (data / "examples" / "sample.txt").read_text(encoding="utf-8") == "sample\n"
    assert not (data / "ccd_cache" / "ABC.cif.pack-1.0.4").exists()
    snaps = sorted(install.glob(SNAPSHOT_GLOB))
    assert len(snaps) == 1, snaps
    assert (snaps[0] / "config" / "default.yaml").read_text(encoding="utf-8") == CUSTOMER_YAML
    assert (snaps[0] / ".env").read_bytes() == env_before


def _image_pack(tmp_path: Path, *, gpu_tar: bool) -> Path:
    """A pack whose fake tars provide the tags they are named for."""
    pack = _make_new_pack(tmp_path)
    (pack / "docking-pro-image.tar").write_text("docking-pro:1.0.4\n", encoding="utf-8")
    if gpu_tar:
        (pack / "docking-pro-gpu-image.tar").write_text("docking-pro-gpu:1.0.4\n", encoding="utf-8")
    return pack


def _gpu_install(tmp_path: Path, signal: str) -> tuple[Path, bytes, Path]:
    """An install that runs GPU by `signal`; returns (install, .env bytes, image store)."""
    install, _ = _make_old_install(tmp_path)
    store = tmp_path / "images.txt"
    store.write_text("docking-pro:1.0.3\n", encoding="utf-8")
    env = (install / ".env").read_bytes()
    if signal == "env-image":
        env = env.replace(b"docking-pro:1.0.3", b"docking-pro-gpu:1.0.3")
        store.write_text("docking-pro-gpu:1.0.3\n", encoding="utf-8")
    elif signal == "env-gpu-flag":
        env += b"DOCKING_PRO_GPU=1\r\n"
    elif signal == "gpu-image-loaded":
        store.write_text("docking-pro:1.0.3\ndocking-pro-gpu:1.0.3\n", encoding="utf-8")
    (install / ".env").write_bytes(env)
    return install, env, store


def _run_update_sh(tmp_path: Path, install: Path, pack: Path, **extra: str) -> subprocess.CompletedProcess[str]:
    fake = tmp_path / "fakebin"
    if not fake.is_dir():
        _fake_bin(tmp_path)
    env = _env(tmp_path, fake, **extra)
    shutil.copy2(ROOT / "update-from-pack.sh", install / "update-from-pack.sh")
    return subprocess.run(
        ["bash", str(install / "update-from-pack.sh"), str(pack)],
        cwd=install, env=env, capture_output=True, text=True, check=False,
    )


def _first(calls: list[str], pred) -> int:
    return next(i for i, c in enumerate(calls) if pred(c))


@posix_only
@pytest.mark.parametrize("copier", ["default", "cp-fallback"])
def test_update_from_pack_sh_keeps_customer_config_and_data(tmp_path: Path, copier: str) -> None:
    install, env_before = _make_old_install(tmp_path)
    _add_customer_config_and_data(install)
    pack = _make_new_pack(tmp_path)
    _add_pack_config_and_data(pack)
    fake = _fake_bin(tmp_path)
    extra = {}
    if copier == "cp-fallback":
        extra["PATH"] = _tool_bin_without_rsync(tmp_path, fake)
    result = _run_update_sh(tmp_path, install, pack, **extra)
    assert result.returncode == 0, result.stdout + result.stderr
    _assert_config_and_data_kept(install, env_before)
    assert "The new pack changes config/default.yaml" in result.stdout
    assert "default.yaml.pack-1.0.4" in result.stdout
    # The rest of the pack still lands.
    assert (install / "VERSION").read_text(encoding="utf-8").strip() == "1.0.4"
    assert "new start" in (install / "start.sh").read_text(encoding="utf-8")


@posix_only
@pytest.mark.parametrize("signal", ["env-image", "env-gpu-flag", "gpu-image-loaded"])
def test_update_from_pack_sh_gpu_install_loads_gpu_image_first(tmp_path: Path, signal: str) -> None:
    install, _, store = _gpu_install(tmp_path, signal)
    pack = _image_pack(tmp_path, gpu_tar=True)
    result = _run_update_sh(tmp_path, install, pack, FAKE_DOCKER_STORE=str(store))
    assert result.returncode == 0, result.stdout + result.stderr
    calls = _docker_calls(tmp_path)
    gpu_load = _first(calls, lambda c: c.startswith("load -i") and c.endswith("docking-pro-gpu-image.tar"))
    gpu_check = _first(calls, lambda c: c == "image inspect docking-pro-gpu:1.0.4")
    down = _first(calls, lambda c: c.startswith("compose") and c.endswith(" down"))
    assert gpu_load < gpu_check < down, calls
    image = "docking-pro-gpu:1.0.4" if signal == "env-image" else "docking-pro:1.0.4"
    assert f"DOCKING_PRO_IMAGE={image}\r\n".encode() in (install / ".env").read_bytes()
    assert f"Image: {image}." in result.stdout


@posix_only
@pytest.mark.parametrize("signal", ["env-image", "env-gpu-flag"])
def test_update_from_pack_sh_gpu_install_without_gpu_tar_changes_nothing(tmp_path: Path, signal: str) -> None:
    install, env_before, store = _gpu_install(tmp_path, signal)
    pack = _image_pack(tmp_path, gpu_tar=False)
    result = _run_update_sh(tmp_path, install, pack, FAKE_DOCKER_STORE=str(store))
    assert result.returncode != 0, result.stdout + result.stderr
    assert "docking-pro-gpu-image.tar" in result.stderr
    assert "Nothing was changed" in result.stderr
    assert (install / ".env").read_bytes() == env_before
    assert (install / "VERSION").read_text(encoding="utf-8").strip() == "1.0.3"
    assert "old start" in (install / "start.sh").read_text(encoding="utf-8")
    assert not (install / "backups").exists()
    assert not any(c.startswith("compose") or c.startswith("load") for c in _docker_calls(tmp_path))


@posix_only
def test_update_from_pack_sh_cpu_install_with_gpu_image_warns_without_gpu_tar(tmp_path: Path) -> None:
    """A GPU image is loaded (./start.sh --gpu) but .env is CPU: upgrade, and say --gpu needs the GPU pack."""
    install, _, store = _gpu_install(tmp_path, "gpu-image-loaded")
    pack = _image_pack(tmp_path, gpu_tar=False)
    result = _run_update_sh(tmp_path, install, pack, FAKE_DOCKER_STORE=str(store))
    assert result.returncode == 0, result.stdout + result.stderr
    assert b"DOCKING_PRO_IMAGE=docking-pro:1.0.4\r\n" in (install / ".env").read_bytes()
    assert "no docking-pro-gpu-image.tar" in result.stdout
    assert "--gpu needs docking-pro-gpu:1.0.4" in result.stdout


@posix_only
def test_update_from_pack_sh_cpu_install_skips_pack_gpu_tar(tmp_path: Path) -> None:
    """Guard: a CPU-only install does not load the (large) GPU tar."""
    install, _ = _make_old_install(tmp_path)
    store = tmp_path / "images.txt"
    store.write_text("docking-pro:1.0.3\n", encoding="utf-8")
    pack = _image_pack(tmp_path, gpu_tar=True)
    result = _run_update_sh(tmp_path, install, pack, FAKE_DOCKER_STORE=str(store))
    assert result.returncode == 0, result.stdout + result.stderr
    assert not any("docking-pro-gpu" in c for c in _docker_calls(tmp_path) if c.startswith("load"))
    assert b"DOCKING_PRO_IMAGE=docking-pro:1.0.4\r\n" in (install / ".env").read_bytes()


def test_update_from_pack_bat_checks_gpu_image_before_changing_anything() -> None:
    text = _bat("update-from-pack.bat").replace("\r\n", "\n")
    main = text[text.index("\n:main\n") : text.index("\n:legacy_resume\n")]
    detect = main.index('call :detect_gpu "!SRC!"')
    refuse = main.index('if "!GPU_INSTALL!"=="2" if "!LOAD_GPU!"=="0" goto gpu_tar_missing')
    cpu_load = main.index('docker load -i "!SRC!\\docking-pro-image.tar"')
    gpu_load = main.index("call :load_gpu_image")
    stop = main.index("docker compose -f docker-compose.customer.yml down")
    assert detect < refuse < cpu_load < gpu_load < stop
    assert "if errorlevel 1 goto gpu_load_failed" in main[gpu_load:stop]
    detect_body = _label_body(text, "detect_gpu")
    assert '"docking-pro-gpu:"' in detect_body and "DOCKING_PRO_GPU" in text
    assert "docker image ls -q docking-pro-gpu" in detect_body
    assert "docking-pro-gpu-image.tar" in detect_body
    load_body = _label_body(text, "load_gpu_image")
    assert 'docker load -i "!GPU_TAR!"' in load_body
    assert 'docker image inspect "!NEW_GPU_IMAGE!"' in load_body
    for label in ("gpu_tar_missing", "gpu_load_failed", "gpu_tar_missing_after_copy", "env_image_missing"):
        body = _label_body(text, label)
        assert "set-env-image" not in body, label
        assert "exit /b 1" in body, label
    # Legacy (pre-1.0.4 copy already copied the files): load the GPU image too.
    legacy = text[text.index("\n:legacy_resume\n") : text.index("\n:apply_image\n")]
    assert legacy.index('call :detect_gpu "%CD%"') < legacy.index("call :load_gpu_image")
    # .env must end up naming a loaded image.
    apply = text[text.index("\n:apply_image\n") : text.index("\n:read_env_image\n")]
    assert apply.index("-File \"scripts\\set-env-image.ps1\"") < apply.index('docker image inspect "!CHECK_IMAGE!"')


def test_update_from_pack_bat_snapshots_and_merges_config_and_data() -> None:
    text = _bat("update-from-pack.bat").replace("\r\n", "\n")
    main = text[text.index("\n:main\n") : text.index("\n:legacy_resume\n")]
    snap = main.index('robocopy "config" "!SNAP!\\config"')
    env_snap = main.index('copy /y ".env" "!SNAP!\\.env"')
    stop = main.index("docker compose -f docker-compose.customer.yml down")
    copy = main.index('robocopy "!SRC!" "%CD%"')
    assert snap < env_snap < stop < copy
    assert 'set "SNAP=backups\\pre-upgrade-!OLD_VERSION!-!STAMP!"' in main
    # The bulk copy skips config/ and data/; they only gain new files.
    copy_line = main[copy:].split("\n", 1)[0]
    assert '"!SRC!\\config" "!SRC!\\data"' in copy_line
    for d in ("config", "data"):
        line = next(ln for ln in main.splitlines() if ln.startswith(f'robocopy "!SRC!\\{d}" "{d}"'))
        assert "/XC /XN /XO" in line, line
    keep = _label_body(text, "keep_config")
    assert 'fc /b "%~1" "config\\%~2"' in keep
    assert '"config\\%~2.pack-!NEW_VERSION!"' in keep


# ── update-from-pack.bat end to end (Windows only: cmd, robocopy, powershell) ──

def _script_maker():
    try:
        from pip._vendor.distlib.scripts import ScriptMaker
    except ImportError:
        return None
    return ScriptMaker


WINDOWS = sys.platform == "win32" and shutil.which("robocopy") is not None and _script_maker() is not None
windows_only = pytest.mark.skipif(not WINDOWS, reason="needs cmd.exe, robocopy and pip's launcher (Windows)")

# A batch file that runs docker.cmd/.bat without `call` never returns, so the
# fake must be an .exe: pip's console-script launcher running main() below.
FAKE_DOCKER_PY = r'''
import os, sys


def main():
    _main(sys.argv[1:])


def _main(args):
    with open(os.environ["FAKE_DOCKER_LOG"], "a", encoding="utf-8") as log:
        log.write(" ".join(args) + "\n")
    store = os.environ["FAKE_DOCKER_STORE"]
    tags = open(store, encoding="utf-8").read().split() if os.path.exists(store) else []
    if args[:1] == ["load"]:
        with open(store, "a", encoding="utf-8") as fh:
            fh.write(open(args[2], encoding="utf-8").read() + "\n")
        print("Loaded image: fake")
    elif args[:2] == ["image", "inspect"]:
        sys.exit(0 if args[2] in tags else 1)
    elif args[:2] == ["image", "ls"]:
        for t in tags:
            if t.startswith(args[-1] + ":"):
                print("0123456789ab")
    sys.exit(0)
'''


def _run_update_bat(tmp_path: Path, install: Path, pack: Path, store: Path) -> subprocess.CompletedProcess[str]:
    fake = tmp_path / "fakebin"
    fake.mkdir(exist_ok=True)
    (fake / "fake_docker_win.py").write_text(FAKE_DOCKER_PY, encoding="utf-8")
    maker = _script_maker()(None, str(fake), add_launchers=True)
    maker.executable = sys.executable
    maker.variants = {""}
    maker.make("docker = fake_docker_win:main")
    shutil.copy2(ROOT / "update-from-pack.bat", install / "update-from-pack.bat")
    (install / "scripts").mkdir(exist_ok=True)
    shutil.copy2(ROOT / "scripts" / "set-env-image.ps1", pack / "scripts" / "set-env-image.ps1")
    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    env = {k: v for k, v in os.environ.items() if not k.startswith("DOCKING_PRO") and k != "ARENE_UPDATE_INSTALL_DIR"}
    env["PATH"] = os.pathsep.join(
        [str(fake), rf"{system_root}\System32", rf"{system_root}\System32\WindowsPowerShell\v1.0"]
    )
    env["FAKE_DOCKER_LOG"] = str(tmp_path / "docker.log")
    env["FAKE_DOCKER_STORE"] = str(store)
    env["PYTHONPATH"] = str(fake)
    return subprocess.run(
        ["cmd.exe", "/d", "/c", str(install / "update-from-pack.bat"), str(pack)],
        cwd=install, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
        check=False, timeout=180,
    )


@windows_only
def test_update_from_pack_bat_keeps_customer_config_and_data(tmp_path: Path) -> None:
    install, env_before = _make_old_install(tmp_path)
    _add_customer_config_and_data(install)
    store = tmp_path / "images.txt"
    store.write_text("docking-pro:1.0.3\n", encoding="utf-8")
    pack = _image_pack(tmp_path, gpu_tar=False)
    _add_pack_config_and_data(pack)
    result = _run_update_bat(tmp_path, install, pack, store)
    assert result.returncode == 0, result.stdout + result.stderr
    _assert_config_and_data_kept(install, env_before)
    assert "The new pack changes config\\default.yaml" in result.stdout
    assert (install / "VERSION").read_text(encoding="utf-8").strip() == "1.0.4"
    assert b"DOCKING_PRO_IMAGE=docking-pro:1.0.4\r\n" in (install / ".env").read_bytes()


@windows_only
def test_update_from_pack_bat_copies_version_even_when_timestamps_match(tmp_path: Path) -> None:
    """robocopy's size+timestamp quick check must not leave a stale VERSION behind.

    "1.0.3" and "1.0.4" are the same size, so a pack VERSION stamped at the same
    moment as the install's looks unchanged to robocopy (/IS and /IT do not
    override that check). set-env-image.ps1 reads the INSTALL's VERSION, so a
    skipped VERSION leaves .env pinned to the old image while this script
    reports success. update-from-pack.sh avoids this with rsync --ignore-times.
    """
    install, _ = _make_old_install(tmp_path)
    store = tmp_path / "images.txt"
    store.write_text("docking-pro:1.0.3\n", encoding="utf-8")
    pack = _image_pack(tmp_path, gpu_tar=False)
    old = (install / "VERSION").stat()
    os.utime(pack / "VERSION", ns=(old.st_atime_ns, old.st_mtime_ns))
    assert (pack / "VERSION").stat().st_mtime_ns == old.st_mtime_ns
    assert (pack / "VERSION").stat().st_size == old.st_size
    result = _run_update_bat(tmp_path, install, pack, store)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (install / "VERSION").read_text(encoding="utf-8").strip() == "1.0.4"
    assert b"DOCKING_PRO_IMAGE=docking-pro:1.0.4\r\n" in (install / ".env").read_bytes()


@windows_only
@pytest.mark.parametrize("signal", ["env-image", "env-gpu-flag", "gpu-image-loaded"])
def test_update_from_pack_bat_gpu_install_loads_gpu_image_first(tmp_path: Path, signal: str) -> None:
    install, _, store = _gpu_install(tmp_path, signal)
    pack = _image_pack(tmp_path, gpu_tar=True)
    result = _run_update_bat(tmp_path, install, pack, store)
    assert result.returncode == 0, result.stdout + result.stderr
    calls = _docker_calls(tmp_path)
    gpu_load = _first(calls, lambda c: c.startswith("load -i") and c.endswith("docking-pro-gpu-image.tar"))
    gpu_check = _first(calls, lambda c: c == "image inspect docking-pro-gpu:1.0.4")
    down = _first(calls, lambda c: c.startswith("compose") and c.endswith(" down"))
    assert gpu_load < gpu_check < down, calls
    image = "docking-pro-gpu:1.0.4" if signal == "env-image" else "docking-pro:1.0.4"
    assert f"DOCKING_PRO_IMAGE={image}\r\n".encode() in (install / ".env").read_bytes()


@windows_only
@pytest.mark.parametrize("signal", ["env-image", "env-gpu-flag"])
def test_update_from_pack_bat_gpu_install_without_gpu_tar_changes_nothing(tmp_path: Path, signal: str) -> None:
    install, env_before, store = _gpu_install(tmp_path, signal)
    pack = _image_pack(tmp_path, gpu_tar=False)
    result = _run_update_bat(tmp_path, install, pack, store)
    assert result.returncode != 0, result.stdout + result.stderr
    assert "docking-pro-gpu-image.tar" in result.stdout
    assert "Nothing was changed" in result.stdout
    assert (install / ".env").read_bytes() == env_before
    assert (install / "VERSION").read_text(encoding="utf-8").strip() == "1.0.3"
    assert not (install / "backups").exists()
    assert not any(c.startswith("compose") or c.startswith("load") for c in _docker_calls(tmp_path))
