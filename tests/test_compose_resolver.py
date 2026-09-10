"""Tests for canonical compose file resolver (DP-027)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _resolve(root: Path, *, gpu: bool = False, env: dict | None = None) -> str:
    script = ROOT / "scripts" / "resolve-compose-file.py"
    cmd = [sys.executable, str(script), "--root", str(root)]
    if gpu:
        cmd.append("--gpu")
    run_env = {**os.environ, **(env or {})}
    return subprocess.check_output(cmd, env=run_env, text=True).strip()


def _resolve_fail(root: Path, *, gpu: bool = False, env: dict | None = None) -> str:
    script = ROOT / "scripts" / "resolve-compose-file.py"
    cmd = [sys.executable, str(script), "--root", str(root)]
    if gpu:
        cmd.append("--gpu")
    run_env = {**os.environ, **(env or {})}
    proc = subprocess.run(cmd, env=run_env, text=True, capture_output=True, check=False)
    assert proc.returncode != 0, proc.stdout
    return proc.stderr


def test_resolve_default_compose(tmp_path: Path) -> None:
    (tmp_path / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    assert _resolve(tmp_path) == "docker-compose.yml"


def test_resolve_prebuilt_customer(tmp_path: Path) -> None:
    (tmp_path / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    (tmp_path / "docker-compose.customer.yml").write_text("services: {}\n", encoding="utf-8")
    (tmp_path / ".env").write_text("DOCKING_PRO_USE_PREBUILT=true\n", encoding="utf-8")
    assert _resolve(tmp_path) == "docker-compose.customer.yml"


def test_resolve_gpu_compose(tmp_path: Path) -> None:
    (tmp_path / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    (tmp_path / "docker-compose.gpu.yml").write_text("services: {}\n", encoding="utf-8")
    assert _resolve(tmp_path, gpu=True) == "docker-compose.gpu.yml"


def test_resolve_gpu_customer_compose_preferred(tmp_path: Path) -> None:
    (tmp_path / "docker-compose.customer.yml").write_text("services: {}\n", encoding="utf-8")
    (tmp_path / "docker-compose.customer.gpu.yml").write_text("services: {}\n", encoding="utf-8")
    (tmp_path / "docker-compose.gpu.yml").write_text("services: {}\n", encoding="utf-8")
    (tmp_path / ".env").write_text("DOCKING_PRO_USE_PREBUILT=true\n", encoding="utf-8")
    assert _resolve(tmp_path, gpu=True) == "docker-compose.customer.gpu.yml"


def test_resolve_gpu_with_prebuilt_env(tmp_path: Path) -> None:
    (tmp_path / "docker-compose.customer.yml").write_text("services: {}\n", encoding="utf-8")
    (tmp_path / "docker-compose.gpu.yml").write_text("services: {}\n", encoding="utf-8")
    (tmp_path / ".env").write_text(
        "DOCKING_PRO_USE_PREBUILT=true\nDOCKING_PRO_GPU=1\n",
        encoding="utf-8",
    )
    assert _resolve(tmp_path, gpu=True) == "docker-compose.gpu.yml"


def test_resolve_gpu_via_docking_pro_gpu_env(tmp_path: Path) -> None:
    (tmp_path / "docker-compose.customer.yml").write_text("services: {}\n", encoding="utf-8")
    (tmp_path / "docker-compose.gpu.yml").write_text("services: {}\n", encoding="utf-8")
    (tmp_path / ".env").write_text(
        "DOCKING_PRO_USE_PREBUILT=true\n",
        encoding="utf-8",
    )
    assert _resolve(tmp_path, env={"DOCKING_PRO_GPU": "1"}) == "docker-compose.gpu.yml"


def test_dev_mode_skips_customer(tmp_path: Path, monkeypatch) -> None:
    (tmp_path / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    (tmp_path / "docker-compose.customer.yml").write_text("services: {}\n", encoding="utf-8")
    (tmp_path / ".env").write_text("DOCKING_PRO_USE_PREBUILT=true\n", encoding="utf-8")
    assert _resolve(tmp_path, env={"DOCKING_PRO_DEV": "1"}) == "docker-compose.yml"


@pytest.mark.parametrize(
    "env_line",
    [
        "DOCKING_PRO_USE_PREBUILT=True\n",
        "DOCKING_PRO_USE_PREBUILT = true\n",
        'DOCKING_PRO_USE_PREBUILT="true"\n',
    ],
)
def test_resolve_prebuilt_env_variations(tmp_path: Path, env_line: str) -> None:
    (tmp_path / "docker-compose.customer.yml").write_text("services: {}\n", encoding="utf-8")
    (tmp_path / ".env").write_text(env_line, encoding="utf-8")
    assert _resolve(tmp_path) == "docker-compose.customer.yml"


def test_resolve_customer_only_folder_without_env_errors(tmp_path: Path) -> None:
    (tmp_path / "docker-compose.customer.yml").write_text("services: {}\n", encoding="utf-8")
    err = _resolve_fail(tmp_path)
    assert "DOCKING_PRO_USE_PREBUILT=true" in err


def test_resolve_missing_default_compose_errors(tmp_path: Path) -> None:
    err = _resolve_fail(tmp_path)
    assert "No Docker Compose file found" in err


def test_update_customer_ships_install_scripts() -> None:
    text = (ROOT / "scripts" / "update-customer.sh").read_text(encoding="utf-8")
    assert "install-docker-wsl.sh" in text
    assert "link-desktop-to-wsl.ps1" in text


def test_update_customer_documents_docker_load() -> None:
    text = (ROOT / "scripts" / "update-customer.sh").read_text(encoding="utf-8")
    assert "docker load -i docking-pro-image.tar" in text
    assert "CUSTOMER_INSTALL.md" in text


def test_pipeline_e2e_admet_assertion_is_tier_gated() -> None:
    text = (ROOT / "scripts" / "verify_pipeline_e2e.py").read_text(encoding="utf-8")
    assert "Feature.ADMET_DASHBOARD" in text
    assert "_active_export_columns" in text
    assert "Gated tier must not archive admet_profile.csv" in text
    assert 'pd.read_csv(csv_path, comment="#")' in text
