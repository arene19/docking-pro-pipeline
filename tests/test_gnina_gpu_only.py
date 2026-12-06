"""GNINA is a GPU-edition feature: the CPU edition must hide it and refuse it.

See docs/decisions/GNINA_CPU_AND_ADFR.md: every GNINA build links NVIDIA
CUDA/cuDNN, which NVIDIA licenses only for systems with NVIDIA GPUs.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from docking_pro.pipeline import gnina_engine

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("gpu_env", "binary", "expected"),
    [
        ("1", "/usr/local/bin/gnina", True),
        ("1", None, False),
        ("0", "/usr/local/bin/gnina", False),
        ("0", None, False),
    ],
)
def test_gnina_available_only_in_gpu_edition(monkeypatch, gpu_env, binary, expected) -> None:
    monkeypatch.setenv("GNINA_GPU", gpu_env)
    monkeypatch.setattr(gnina_engine, "gnina_binary", lambda: binary)
    assert gnina_engine.is_gnina_available() is expected


def test_require_gnina_available_explains_gpu_edition(monkeypatch) -> None:
    monkeypatch.setenv("GNINA_GPU", "0")
    monkeypatch.setattr(gnina_engine, "gnina_binary", lambda: "/usr/local/bin/gnina")
    with pytest.raises(RuntimeError, match="GPU edition"):
        gnina_engine.require_gnina_available()


def test_cpu_dockerfile_does_not_install_gnina() -> None:
    cpu = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    gpu = (ROOT / "Dockerfile.gpu").read_text(encoding="utf-8")
    assert "install_gnina.sh" not in cpu
    assert "GNINA_GPU=0" in cpu
    assert "install_gnina.sh" in gpu


def test_preflight_reports_gnina_availability() -> None:
    routes = (ROOT / "src" / "docking_pro" / "api" / "workspace_routes.py").read_text(encoding="utf-8")
    assert '"gnina_available": is_gnina_available()' in routes
