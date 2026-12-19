"""Tests for customer pack ship-safety asserts and related beta fixes."""

from __future__ import annotations

import subprocess

from conftest import posix_shell
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_assert_customer_pack_script_passes_scrubbed_release() -> None:
    script = ROOT / "scripts" / "assert-customer-pack.sh"
    packs = sorted((ROOT / "release").glob("docking-pro-*-v*"))
    if not packs:
        pytest.skip("no release packs on disk")
    assert script.is_file()
    for pack in packs:
        # R-001: a bare "bash" resolves to the WSL launcher on Windows and hangs.
        shell = posix_shell()
        if shell is None:
            pytest.skip("no POSIX shell available")
        result = subprocess.run(
            [shell, str(script), str(pack)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr


def test_additive_param_fingerprint_warns_when_column_missing() -> None:
    from docking_pro.workflow.results_policy import additive_param_fingerprint_warning

    df_old = pd.DataFrame([{"ligand_name": "lig_a", "best_affinity": -8.0}])
    warning = additive_param_fingerprint_warning(
        df_old,
        current_fingerprint="abc123",
        target_name="Target1",
    )
    assert warning is not None
    assert "lack a param_fingerprint" in warning


def test_drop_old_rows_sharing_parent() -> None:
    from docking_pro.workflow.results_policy import drop_old_rows_sharing_parent

    df_old = pd.DataFrame(
        [
            {"ligand_name": "lig_a", "best_affinity": -7.0},
            {"ligand_name": "lig_a_prot_1", "best_affinity": -8.0},
            {"ligand_name": "lig_b", "best_affinity": -6.0},
        ]
    )
    kept = drop_old_rows_sharing_parent(df_old, ["lig_a_prot_2"])
    assert set(kept["ligand_name"]) == {"lig_b"}


def test_sanitize_run_id_rejects_dotdot() -> None:
    from docking_pro.compliance.audit_trail import sanitize_run_id

    with pytest.raises(ValueError):
        sanitize_run_id("..")
    with pytest.raises(ValueError):
        sanitize_run_id("../foo")
    assert sanitize_run_id("run_20260101_120000") == "run_20260101_120000"


def test_redact_log_text_drops_secret_lines() -> None:
    from docking_pro.shared.diagnostics import redact_log_text

    text = "ok line\nDOCKING_PRO_API_KEY=supersecret\nanother ok"
    out = redact_log_text(text)
    assert "supersecret" not in out
    assert "ok line" in out
