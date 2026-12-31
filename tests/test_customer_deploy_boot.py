"""Customer/prebuilt deployment boot checks (no Docker required)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from docking_pro.licensing.license_manager import (
    ProductionDeployError,
    enforce_production_deploy,
    generate_license_key,
)
from docking_pro.licensing.tier_manager import ProductTier, TierManager
from license_test_keys import install_test_keypair

ROOT = Path(__file__).resolve().parents[1]
HAS_REPO_ROOT_FILES = (ROOT / "start.sh").is_file()


@pytest.fixture(autouse=True)
def _clear_signing_secrets(monkeypatch):
    """Customer/prebuilt deploys must not carry HMAC/Ed25519 signing material."""
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)


def _load_compose(name: str) -> dict[str, Any]:
    text = (ROOT / name).read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    assert isinstance(data, dict) and "services" in data, f"{name} must declare services"
    return data


def _procedure_body(text: str, kind: str, name: str) -> str:
    start = text.find(f"{kind} {name}(")
    assert start != -1, f"{kind} {name}"
    end = text.find(f"\nEnd {kind}", start)
    assert end != -1, f"End {kind} {name}"
    return text[start:end]


def _service_env(compose: dict[str, Any], service: str) -> dict[str, str]:
    raw = compose["services"][service].get("environment") or []
    env: dict[str, str] = {}
    for item in raw:
        if isinstance(item, str) and "=" in item:
            key, _, value = item.partition("=")
            env[key] = value
        elif isinstance(item, dict):
            env.update({str(k): str(v) for k, v in item.items()})
    return env


def test_production_academic_boots_without_signing_secret(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_USE_PREBUILT", "true")
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    enforce_production_deploy()
    assert TierManager.resolve_tier() == ProductTier.ACADEMIC


def test_production_rejects_license_secret(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_USE_PREBUILT", "true")
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_SECRET", "must-not-be-present")
    with pytest.raises(ProductionDeployError, match="DOCKING_PRO_LICENSE_SECRET"):
        enforce_production_deploy()


def test_production_pro_without_license_key_starts_as_academic_and_says_why(monkeypatch) -> None:
    """Tier test 6.05: no key must not mean no page. It means Academic plus a reason."""
    monkeypatch.setenv("DOCKING_PRO_USE_PREBUILT", "true")
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    enforce_production_deploy()  # no longer raises
    assert TierManager.resolve_tier() == ProductTier.ACADEMIC
    from docking_pro.licensing.license_manager import license_status

    status = license_status()
    assert (status["state"], status["severity"]) == ("missing", "error")
    assert "DOCKING_PRO_LICENSE_KEY" in str(status["message"])


def test_production_pro_boots_with_valid_license(monkeypatch) -> None:
    install_test_keypair(monkeypatch)
    key = generate_license_key(ProductTier.PRO)
    # Customer runtime: verify-only — strip vendor signing material after minting.
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    monkeypatch.setenv("DOCKING_PRO_USE_PREBUILT", "true")
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", key)
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    enforce_production_deploy()
    assert TierManager.from_env().tier == ProductTier.PRO


@pytest.mark.skipif(not HAS_REPO_ROOT_FILES, reason="repo root files not mounted in container")
def test_customer_compose_api_is_primary_ship_path() -> None:
    dev = _load_compose("docker-compose.yml")
    customer = _load_compose("docker-compose.customer.yml")

    for name, compose in (("dev", dev), ("customer", customer)):
        assert "docking-pro-api" in compose["services"], name
        api = compose["services"]["docking-pro-api"]
        assert api.get("profiles") in (None, []), f"{name}: API must start without a profile"
        assert "depends_on" not in api, f"{name}: API must not depend on Streamlit"
        ports = str(api.get("ports") or [])
        assert "8000" in ports, name
        assert "8501" not in ports, name
        hc = str(api.get("healthcheck", {}).get("test") or "")
        assert "8000/health" in hc, name

        ui = compose["services"]["docking-pro"]
        assert ui.get("profiles") == ["streamlit"], f"{name}: Streamlit is optional profile only"
        ui_ports = str(ui.get("ports") or [])
        assert "8501" in ui_ports, name
        ui_hc = str(ui.get("healthcheck", {}).get("test") or "")
        assert "_stcore/health" in ui_hc, name

    cust_api_env = _service_env(customer, "docking-pro-api")
    assert cust_api_env.get("MPLCONFIGDIR") == "/tmp/matplotlib"
    assert cust_api_env.get("DOCKING_PRO_API_BIND") == "0.0.0.0"


@pytest.mark.skipif(not HAS_REPO_ROOT_FILES, reason="repo root files not mounted in container")
def test_dockerfile_defaults_to_api_on_8000() -> None:
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert 'CMD ["python", "-m", "docking_pro.api.server"]' in text
    assert "HEALTHCHECK CMD" in text
    assert "8000/health" in text
    # Image still ships Streamlit assets for optional rollback profile.
    assert "COPY .streamlit" in text
    # Default HEALTHCHECK must not target Streamlit.
    health_line = next(line for line in text.splitlines() if line.startswith("HEALTHCHECK"))
    assert "_stcore/health" not in health_line


@pytest.mark.skipif(not HAS_REPO_ROOT_FILES, reason="repo root files not mounted in container")
def test_customer_install_step2_requires_docker_load() -> None:
    text = (ROOT / "CUSTOMER_INSTALL.md").read_text(encoding="utf-8")
    step2 = re.search(
        r"## Step 2 — Load the application image.*?(?=## Step 3|\Z)",
        text,
        flags=re.DOTALL,
    )
    assert step2 is not None, "Step 2 (docker load) section missing from CUSTOMER_INSTALL.md"
    assert "docker load -i docking-pro-image.tar" in step2.group(0)


@pytest.mark.skipif(not HAS_REPO_ROOT_FILES, reason="repo root files not mounted in container")
def test_customer_install_warns_against_overwriting_env() -> None:
    text = (ROOT / "CUSTOMER_INSTALL.md").read_text(encoding="utf-8")
    assert "copy the new bundle's `.env`" in text
    assert "DOCKING_PRO_API_KEY" in text
    # Upgrades go through the update script, which keeps .env and switches the image.
    assert "update-from-pack.bat" in text
    assert "./update-from-pack.sh" in text
    assert "DOCKING_PRO_IMAGE_PIN=1" in text
    assert "edit only `DOCKING_PRO_IMAGE`" not in text


@pytest.mark.skipif(not HAS_REPO_ROOT_FILES, reason="repo root files not mounted in container")
def test_update_customer_release_notes_snapshot_and_rollback() -> None:
    text = (ROOT / "scripts" / "update-customer.sh").read_text(encoding="utf-8")
    notes = text[text.index('cat > "${release_dir}/RELEASE_NOTES.txt"') :]
    assert ".env.pre-upgrade" in notes
    assert "curl -sf http://localhost:8000/health" in notes
    assert "DO NOT copy this bundle's .env" in notes
    assert "Rollback" in notes
    # One script, then open the app; no manual .env edit step.
    upgrade = notes[notes.index("Customer upgrade") : notes.index("Rollback (if")]
    assert "update-from-pack.bat" in upgrade
    assert "./update-from-pack.sh" in upgrade
    assert "it updates DOCKING_PRO_IMAGE for you" in upgrade
    assert "change ONLY DOCKING_PRO_IMAGE" not in notes
    # Rollback restores the backup and pins it, or the launcher re-upgrades.
    rollback = notes[notes.index("Rollback (if") :]
    assert "cp .env.pre-upgrade." in rollback
    assert "DOCKING_PRO_IMAGE_PIN=1" in rollback
    assert "docker compose -f docker-compose.customer.yml down" in rollback


@pytest.mark.skipif(not HAS_REPO_ROOT_FILES, reason="repo root files not mounted in container")
def test_update_customer_ships_update_scripts_and_set_env_image() -> None:
    text = (ROOT / "scripts" / "update-customer.sh").read_text(encoding="utf-8")
    assert 'cp update-from-pack.bat update-from-pack.sh "${release_dir}/"' in text
    assert 'chmod +x "${release_dir}/update-from-pack.sh"' in text
    assert 'cp scripts/set-env-image.ps1 scripts/set-env-image.sh "${release_dir}/scripts/"' in text
    docs = (ROOT / "docs" / "UPDATES.md").read_text(encoding="utf-8")
    v104 = docs[docs.index("## v1.0.4") : docs.index("## v1.0.3")]
    assert "update-from-pack.bat" in v104 and "update-from-pack.sh" in v104
    assert "edit **only** `DOCKING_PRO_IMAGE" not in v104


@pytest.mark.skipif(not HAS_REPO_ROOT_FILES, reason="repo root files not mounted in container")
def test_start_sh_customer_missing_image_instructs_docker_load() -> None:
    text = (ROOT / "start.sh").read_text(encoding="utf-8")
    marker = 'error "Image ${IMAGE} not found locally."'
    idx = text.find(marker)
    assert idx != -1, "expected customer missing-image branch in start.sh"
    block = text[idx : idx + 700].split("exit 1", 1)[0]
    assert "docker-compose.customer.yml" in text[max(0, idx - 200) : idx + 200]
    assert "docker-compose.customer.gpu.yml" in text[max(0, idx - 200) : idx + 200]
    assert "docker load -i docking-pro-image.tar" in block
    assert "docker load -i docking-pro-gpu-image.tar" in block
    assert "building once" not in block


@pytest.mark.skipif(not HAS_REPO_ROOT_FILES, reason="repo root files not mounted in container")
def test_start_bat_routes_compose_through_resolver() -> None:
    text = (ROOT / "start.bat").read_text(encoding="utf-8")
    assert "resolve-compose-file.py --root . --gpu" in text
    assert "resolve-compose-file.py --root ." in text
    # Compose selection uses the Python resolver. findstr is OK for GPU image-tag
    # detection after resolve — do not require the whole file to avoid findstr.
    assert 'if exist "docker-compose.yml"' not in text
    after_missing = text.split("if not defined COMPOSE_FILE", 1)[-1]
    assert "docker-compose.yml" not in after_missing.split(":check_customer_image", 1)[0]


@pytest.mark.skipif(not HAS_REPO_ROOT_FILES, reason="repo root files not mounted in container")
def test_start_bat_customer_missing_image_instructs_docker_load() -> None:
    text = (ROOT / "start.bat").read_text(encoding="utf-8")
    assert "docker-compose.customer.gpu.yml" in text
    assert ":check_customer_image" in text
    cpu_idx = text.find("docker load -i docking-pro-image.tar")
    gpu_idx = text.find("docker load -i docking-pro-gpu-image.tar")
    assert cpu_idx != -1, "expected CPU customer missing-image guidance in start.bat"
    assert gpu_idx != -1, "expected GPU customer missing-image guidance in start.bat"
    # GPU branch must mention gpu compose + gpu tar together.
    gpu_block = text[text.find("docker-compose.customer.gpu.yml") :]
    assert "docking-pro-gpu-image.tar" in gpu_block[:800]

@pytest.mark.skipif(not HAS_REPO_ROOT_FILES, reason="repo root files not mounted in container")
def test_customer_install_documents_cpu_first_windows_open() -> None:
    text = (ROOT / "CUSTOMER_INSTALL.md").read_text(encoding="utf-8")
    assert r"C:\AreneDocking" in text
    assert "CPU-first" in text
    assert "open.bat" in text
    assert "start.bat" not in text
    assert "start-desktop.bat" not in text


@pytest.mark.skipif(not HAS_REPO_ROOT_FILES, reason="repo root files not mounted in container")
def test_verify_release_resolves_container_via_compose_ps() -> None:
    text = (ROOT / "scripts" / "verify-release.sh").read_text(encoding="utf-8")
    assert "docker compose -f" in text and "ps -q" in text
    assert "grep -qx 'docking-pro'" not in text
    assert "docker-compose.customer.yml" in text


@pytest.mark.skipif(not HAS_REPO_ROOT_FILES, reason="repo root files not mounted in container")
def test_open_bat_attaches_after_health_never_double_composes_blindly() -> None:
    """Windows one-click path: bat owns Docker; browser opens the newest live UI."""
    text = (ROOT / "open.bat").read_text(encoding="utf-8")
    assert ":pick_ui" in text
    assert "8001/health" in text
    pick_idx = text.find(":pick_ui")
    assert pick_idx != -1
    assert text.find("8001/health", pick_idx) < text.find("8000/health", pick_idx)
    assert 'start "" "!UI_URL!"' in text
    assert "arene-docking-launch.cmd" not in text
    assert "docker compose -f docker-compose.customer.yml up" in text
    assert 'set /p APP_VERSION=<"VERSION"' in text
    assert "DOCKING_PRO_IMAGE" in text
    assert "docker load -i" in text
    assert "docking-pro:1.0.2" not in text
    assert "docker rm -f" not in text
    assert 'docker ps --no-trunc -q --filter "publish=8000"' in text
    assert "PORT_8000_CONTAINER_CONFLICT" in text
    assert "PORT_8000_PROCESS_CONFLICT" in text
    assert "netstat -ano -p tcp" in text
    assert "launch.log" in text
    assert "python" not in text.lower()
    assert "curl.exe" in text
    assert "Invoke-WebRequest" in text
    assert ":open_app" in text

    vbs = (ROOT / "launch-silent.vbs").read_text(encoding="utf-8")
    assert "open.bat" in vbs
    assert "PORT_8000_IN_USE" in vbs
    assert "FirstHealthyUi" in vbs
    assert "PickNewestViaWsl" in vbs
    assert "active-ui.txt" in vbs
    assert "desktop_launch pick" in vbs
    assert "8001/health" in vbs
    assert "8000/health" in vbs
    assert "5173" in vbs
    assert 'sh.Run Quote(exe), 0, False' in vbs
    assert "FileProtocolHandler" not in vbs
    assert vbs.find("PickNewestViaWsl") < vbs.find("8000/health")
    assert vbs.find("8001/health") < vbs.find("8000/health")
    # Vite is optional: attach to a healthy UI before waiting on open.bat.
    assert vbs.find("serverUrl = FirstHealthyUi()") < vbs.find(
        'sh.Run("cmd.exe /c """ & bat'
    )


@pytest.mark.skipif(not HAS_REPO_ROOT_FILES, reason="repo root files not mounted in container")
def test_open_bat_attaches_when_api_already_healthy() -> None:
    text = (ROOT / "open.bat").read_text(encoding="utf-8")
    pick_idx = text.find("call :pick_ui dev")
    docker_idx = text.find("DOCKER_MISSING")
    compose_idx = text.find("if not exist \"%COMPOSE%\"")
    assert pick_idx != -1
    assert docker_idx != -1
    assert compose_idx != -1
    assert pick_idx < docker_idx
    assert pick_idx < compose_idx
    assert "API already healthy at !UI_URL!; opening without Docker/Vite" in text


@pytest.mark.skipif(not HAS_REPO_ROOT_FILES, reason="repo root files not mounted in container")
def test_ensure_react_dev_finds_nvm_and_does_not_pin_vite() -> None:
    text = (ROOT / "scripts" / "ensure-react-dev.sh").read_text(encoding="utf-8")
    assert "NVM_DIR" in text
    assert "versions/node" in text
    assert "desktop_launch pick" in text
    assert "http://127.0.0.1:8001/health" in text
    assert "DOCKING_PRO_REACT_URL=http://127.0.0.1:5173/app" not in text


@pytest.mark.skipif(not HAS_REPO_ROOT_FILES, reason="repo root files not mounted in container")
def test_tier_vbs_skips_wsl_wait_when_ui_already_up() -> None:
    text = (ROOT / "scripts" / "generate-tier-launchers.sh").read_text(encoding="utf-8")
    assert "NewestUiUrl" in text
    assert "PickNewestViaWsl" in text
    assert "active-ui.txt" in text
    assert "HealthOk" in text
    assert "DOCKING_PRO_DESKTOP_ATTACH_ONLY" in text
    assert "LaunchDesktopApp desktopExe" in text
    assert "Arene Docking.exe" in text
    assert "OpenUiInBrowser" not in text
    assert "FileProtocolHandler" not in text


@pytest.mark.skipif(not HAS_REPO_ROOT_FILES, reason="repo root files not mounted in container")
def test_windows_compatibility_alias_and_shortcut_target_open() -> None:
    alias = (ROOT / "start-windows.bat").read_text(encoding="utf-8")
    assert "open.bat" in alias
    assert "docker compose" not in alias

    shortcut = (ROOT / "scripts" / "create-desktop-shortcuts.ps1").read_text(
        encoding="utf-8"
    )
    assert "'Arene Docking.lnk'" in shortcut
    assert "launch-silent.vbs" in shortcut
    assert r"C:\Users" not in shortcut
    assert "//B" not in shortcut
    assert "//b" not in shortcut.lower()


@pytest.mark.skipif(not HAS_REPO_ROOT_FILES, reason="repo root files not mounted in container")
def test_professor_handoff_docs_have_one_windows_launcher() -> None:
    # One way to *start* the app: open.bat. Pack utilities that never start it
    # (patching from a new pack, backing up projects) may be named in the docs.
    utilities = {"update-from-pack.bat", "backup-projects.bat"}
    for path in (
        ROOT / "docs" / "START_HERE_PRO.md",
        ROOT / "docs" / "START_HERE_ACADEMIC.md",
        ROOT / "CUSTOMER_INSTALL.md",
    ):
        text = path.read_text(encoding="utf-8")
        windows_bats = set(re.findall(r"[A-Za-z0-9_-]+\.bat", text))
        launchers = windows_bats - utilities
        assert launchers == {"open.bat"}, f"{path}: {sorted(windows_bats)}"
        assert r"C:\AreneDocking" in text
        assert ".env" in text


@pytest.mark.skipif(not HAS_REPO_ROOT_FILES, reason="repo root files not mounted in container")
def test_lab_double_click_shows_failures_without_hanging_wsl() -> None:
    """A pack shortcut must show failure dialogs and must not block on WSL."""
    shortcut = (ROOT / "scripts" / "create-desktop-shortcuts.ps1").read_text(
        encoding="utf-8"
    )
    assert "//B" not in shortcut
    assert "//b" not in shortcut.lower()
    assert "wscript.exe" in shortcut
    assert "launch-silent.vbs" in shortcut
    assert "Arene Docking.exe" in shortcut
    assert '//nologo `"$launcher`"' in shortcut

    vbs = (ROOT / "launch-silent.vbs").read_text(encoding="utf-8")
    for token in (
        "DOCKER_NOT_RUNNING",
        "DOCKER_MISSING",
        "PORT_8000_IN_USE",
        "HEALTH_TIMEOUT",
        "COMPOSE_FAILED",
        "MISSING_EXE",
        "MISSING_IMAGE_TAR",
        "DISK_FULL",
        "MsgBox",
    ):
        assert token in vbs, token
    assert vbs.find("serverUrl = FirstHealthyUi()") < vbs.find(
        'sh.Run("cmd.exe /c """ & bat'
    )

    pick = _procedure_body(vbs, "Function", "PickNewestViaWsl")
    linux_at = pick.find("dev-root-linux.txt")
    assert linux_at != -1
    exists_at = pick.find("FileExists", linux_at)
    wsl_at = pick.find("wsl.exe -d")
    assert exists_at != -1 and wsl_at != -1 and exists_at < wsl_at
    assert "Exit Function" in pick[exists_at:wsl_at]
    read_at = pick.find("proc.StdOut.ReadAll")
    assert read_at != -1
    term_at = pick.find("proc.Terminate")
    assert term_at != -1 and term_at < read_at
    assert "Exit Function" in pick[term_at:read_at]
    assert "If proc.Status = 0 Then" in pick[:read_at]
    loop_at = pick.find("Do While proc.Status = 0")
    loop_end = pick.find("\n  Loop", loop_at)
    assert loop_at != -1 and loop_end != -1 and loop_end < term_at
    assert "proc.StdOut.ReadAll" not in pick[loop_at:loop_end]
    waited = re.search(r"elapsed >= (\d+)", pick)
    assert waited is not None, "PickNewestViaWsl must stop waiting after a few seconds"
    assert 1 <= int(waited.group(1)) <= 8

    attach = _procedure_body(vbs, "Sub", "AttachAndRun")
    run_at = attach.find("sh.Run Quote(exe), 0, False")
    assert run_at != -1
    assert attach.find("UnblockDesktopExe") != -1
    assert attach.find("UnblockDesktopExe") < run_at
    assert attach.find("WebView2Installed") < run_at
    assert "WScript.Quit" in attach[:run_at]
    assert "https://developer.microsoft.com/microsoft-edge/webview2/" in attach[:run_at]
    unblock = _procedure_body(vbs, "Sub", "UnblockDesktopExe")
    assert "unblock-desktop-exe.ps1" in unblock
    assert "-ExePath" in unblock
    unblock_ps1 = (ROOT / "scripts" / "unblock-desktop-exe.ps1").read_text(encoding="utf-8")
    assert "Unblock-File" in unblock_ps1
    assert "Zone.Identifier" in unblock_ps1
    assert "F3017226-FE2A-4295-8BDF-00C3A9A7E4C5" in vbs
    assert "EdgeWebView2" in vbs
    assert "%ProgramFiles%" in vbs
