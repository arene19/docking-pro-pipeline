"""Launcher GPU image switching + VERSION defaults."""

from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_start_sh_gpu_forces_gpu_image_when_cpu_tag_set() -> None:
    text = (ROOT / "start.sh").read_text(encoding="utf-8")
    assert 'if [[ "${DOCKING_PRO_IMAGE:-}" != docking-pro-gpu:* ]]; then' in text
    assert "DEFAULT_GPU_IMAGE=" in text
    assert "docking-pro-gpu:1.0.1" not in text
    assert "${DOCKING_PRO_IMAGE:-docking-pro-gpu:1.0.1}" not in text


def test_start_sh_defaults_read_version_file() -> None:
    text = (ROOT / "start.sh").read_text(encoding="utf-8")
    assert 'APP_VERSION="$(tr -d' in text
    assert "DEFAULT_CPU_IMAGE=" in text
    assert "docking-pro:1.0.1" not in text


def test_start_bat_forces_gpu_after_env_load() -> None:
    text = (ROOT / "start.bat").read_text(encoding="utf-8")
    assert "Force GPU image after .env load" in text
    assert "docking-pro-gpu:%APP_VERSION%" in text
    assert "set DOCKING_PRO_IMAGE=docking-pro:1.0.1" not in text


def test_customer_install_documents_gpu_auto_switch() -> None:
    text = (ROOT / "CUSTOMER_INSTALL.md").read_text(encoding="utf-8")
    assert "forces the GPU image tag" in text
    assert "docking-pro-gpu:1.0.4" in text
