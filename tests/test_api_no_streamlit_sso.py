"""Regression: FastAPI auth/SSO path must not import Streamlit.

After extracting ``docking_pro.shared.sso`` / ``desktop_sso``, the React/API
ship path should load without the Streamlit package. Streamlit UI may still
re-export these helpers until it is deleted.

The no-streamlit check runs in a subprocess so it does not tear down
Streamlit's process-wide singletons (which breaks later UI tests).
"""

from __future__ import annotations

import importlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

_SRC = Path(__file__).resolve().parents[1] / "src"


def test_api_auth_module_does_not_reference_ui_auth() -> None:
    import docking_pro.api.auth as api_auth

    source = importlib.import_module("inspect").getsource(api_auth)
    assert "docking_pro.ui.auth" not in source
    assert "docking_pro.shared.sso" in source


def test_shared_helper_modules_have_no_streamlit_import() -> None:
    import inspect

    modules = [
        "docking_pro.shared.sso",
        "docking_pro.shared.desktop_sso",
        "docking_pro.shared.live_log",
        "docking_pro.shared.upgrade",
        "docking_pro.shared.onboarding",
        "docking_pro.shared.receptor_prep",
        "docking_pro.shared.vs_metrics",
        "docking_pro.shared.plip",
        "docking_pro.shared.matrix_results",
        "docking_pro.shared.ligands",
        "docking_pro.shared.library_presets",
    ]
    for name in modules:
        mod = importlib.import_module(name)
        assert "streamlit" not in inspect.getsource(mod), name


def test_api_modules_do_not_reference_docking_pro_ui_package() -> None:
    """API route modules must not import docking_pro.ui.* (ui_mode is fine)."""
    import inspect

    api_modules = [
        "docking_pro.api.auth",
        "docking_pro.api.workspace_routes",
        "docking_pro.api.results_export_routes",
        "docking_pro.api.setup_ligands_routes",
        "docking_pro.api.admin_routes",
        "docking_pro.api.server",
    ]
    for name in api_modules:
        mod = importlib.import_module(name)
        source = inspect.getsource(mod)
        assert "docking_pro.ui." not in source, name
        assert "docking_pro.ui " not in source and 'docking_pro.ui"' not in source


def test_api_auth_and_shared_sso_import_without_streamlit() -> None:
    """Fresh interpreter: block streamlit and import API/shared modules."""
    script = r"""
import sys
sys.modules["streamlit"] = None
import docking_pro.api.auth as api_auth
import docking_pro.shared.sso as sso
import docking_pro.shared.desktop_sso as desktop
import docking_pro.shared.live_log
import docking_pro.shared.upgrade
import docking_pro.shared.onboarding
import docking_pro.shared.receptor_prep
import docking_pro.shared.vs_metrics
import docking_pro.shared.plip
import docking_pro.shared.matrix_results
import docking_pro.shared.ligands
import docking_pro.shared.library_presets
assert hasattr(api_auth, "api_rbac_active")
assert callable(sso.sso_active)
assert callable(sso.resolve_identity_from_desktop_auth_code)
assert hasattr(desktop, "handle_desktop_auth_request")
assert "docking_pro.ui.auth" not in sys.modules
assert "docking_pro.ui.desktop_sso" not in sys.modules
print("ok")
"""
    env = os.environ.copy()
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(_SRC) if not existing else f"{_SRC}{os.pathsep}{existing}"

    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    if result.returncode != 0:
        pytest.fail(
            "subprocess import without streamlit failed:\n"
            f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    assert "ok" in result.stdout
