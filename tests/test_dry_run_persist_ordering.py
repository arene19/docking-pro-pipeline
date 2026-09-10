"""Regression test: dry-run must validate before persisting sidebar settings.

The dry-run flow in `ui/app.py` previously called `_persist_run_config()` (which
writes sidebar settings to disk via `_save_master_safe`) *before* running
`validate_pipeline_config()`. That meant an invalid configuration was still
saved to disk, contradicting the help text in `ui/components/help_text.py`
("Settings are saved automatically when validation passes.").

Because the dry-run button handler lives inline inside a large Streamlit
render function (not a standalone unit), we regression-test the fix at the
source level: within the `dry_clicked` branch, the disk-persisting call must
appear textually *after* the `validate_pipeline_config` call and *inside* the
`result.ok` success branch, not before validation runs.
"""

from __future__ import annotations

import re
from pathlib import Path

APP_PY = Path(__file__).resolve().parents[1] / "src" / "docking_pro" / "ui" / "app.py"


def _dry_run_block() -> str:
    source = APP_PY.read_text(encoding="utf-8")
    start = source.index("if dry_clicked and st.session_state.get(")
    end = source.index("if run_clicked and st.session_state.get(", start)
    return source[start:end]


def test_dry_run_validates_before_persisting_settings() -> None:
    block = _dry_run_block()

    validate_idx = block.index("validate_pipeline_config(")
    save_idx = block.index("_save_master_safe(")

    assert validate_idx < save_idx, (
        "Dry-run must call validate_pipeline_config() before persisting settings "
        "with _save_master_safe() — settings should only be saved after validation passes."
    )


def test_dry_run_only_saves_inside_result_ok_branch() -> None:
    block = _dry_run_block()

    match = re.search(
        r"if result\.ok:\s*\n(?P<body>(?:[ \t].*\n|\s*\n)+?)(?=^\s+else:|\Z)",
        block,
        re.MULTILINE,
    )
    assert match, "Expected an `if result.ok:` success branch in the dry-run handler."
    success_body = match.group("body")

    assert "_save_master_safe(" in success_body, (
        "Persisting the config to disk must happen inside the `result.ok` success "
        "branch of the dry-run handler, not unconditionally before validation."
    )


def test_dry_run_does_not_call_persist_run_config_before_validation() -> None:
    """The old helper that saved-then-validated must not be called from the dry-run branch."""
    block = _dry_run_block()
    validate_idx = block.index("validate_pipeline_config(")
    before_validation = block[:validate_idx]

    assert "_persist_run_config()" not in before_validation
