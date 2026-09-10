"""Smoke tests for Streamlit app helper imports."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def _boot_app_in_subprocess(tmp_path: Path, env_overrides: dict[str, str]) -> str:
    """Boot ui/app.py's real module-level code (the actual boot sequence,
    including enforce_sso_gate()) in an isolated subprocess.

    A subprocess — rather than importlib.reload() in-process — avoids
    cross-test pollution: app.py defines module-level classes (e.g.
    _StreamlitLogHandler) that other test modules import and compare via
    isinstance/identity, and reloading the module in-process would silently
    swap those classes out from under already-imported references.
    """
    env = os.environ.copy()
    env["PYTHONPATH"] = str(REPO_ROOT / "src")
    env["DOCKING_PRO_ROOT"] = str(tmp_path)
    env.update(env_overrides)
    script = "import docking_pro.ui.app as app_module\nprint('SSO_IDENTITY=' + repr(app_module._sso_identity))\n"
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, f"app.py boot failed:\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
    return result.stdout


def test_streamlit_logging_helpers_importable():
    from docking_pro.paths import clear_paths_cache, set_active_station
    from docking_pro.ui.app import (
        _StreamlitLogHandler,
        _attach_streamlit_logging,
        _detach_streamlit_logging,
        _safe_coord_triplet,
        _safe_n_cpu_value,
        _safe_results_policy_index,
    )

    assert _safe_results_policy_index({"results_policy": "additive"}) == 0
    assert _safe_results_policy_index({"results_policy": "invalid_policy"}) == 0
    assert _safe_n_cpu_value({"n_cpu": "bad"}) == 0
    assert _safe_coord_triplet([1, 2], [0.0, 0.0, 0.0]) == [0.0, 0.0, 0.0]
    assert _attach_streamlit_logging is not None
    assert _detach_streamlit_logging is not None
    assert _StreamlitLogHandler is not None
    set_active_station(None)
    clear_paths_cache()


@pytest.mark.parametrize("tier", ["academic", "pro"])
def test_app_boots_with_sso_env_set_on_non_enterprise_tier_is_still_a_no_op(tmp_path, tier: str) -> None:
    """Decision #1, exercised at the real app.py boot-sequence level (not just
    the pure docking_pro.ui.auth.sso_active() unit test): setting
    DOCKING_PRO_SSO_ENABLED=1 on a non-Enterprise install must not make the
    module fail to boot, and must not resolve an SSO identity — i.e. the
    login gate stays a true no-op all the way through app.py's actual boot
    sequence, not just in isolation."""
    stdout = _boot_app_in_subprocess(
        tmp_path,
        {
            "DOCKING_PRO_TIER": tier,
            "DOCKING_PRO_SSO_ENABLED": "1",
            "DOCKING_PRO_SSO_PROVIDER": "okta",
        },
    )
    assert "SSO_IDENTITY=None" in stdout


def test_app_boots_with_sso_enabled_enterprise_without_login(tmp_path) -> None:
    """Enterprise + DOCKING_PRO_SSO_ENABLED=1 with no logged-in session must
    render the login gate without raising — under a bare script context
    (no real Streamlit browser session), st.stop() is a documented no-op (no
    ScriptRunContext), so this also exercises that enforce_sso_gate()
    explicitly returns None afterward rather than relying on st.stop() to
    halt execution for it."""
    stdout = _boot_app_in_subprocess(
        tmp_path,
        {
            "DOCKING_PRO_TIER": "enterprise",
            "DOCKING_PRO_SSO_ENABLED": "1",
            "DOCKING_PRO_SSO_PROVIDER": "okta",
        },
    )
    assert "SSO_IDENTITY=None" in stdout
