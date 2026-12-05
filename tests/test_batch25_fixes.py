"""Batch 25 — cancel provenance and export helper coverage."""

from __future__ import annotations

from pathlib import Path

import pytest


def test_cancel_pipeline_source_prefers_lock_run_id_not_latest_marker() -> None:
    """NEW-003: cancel must not mark _latest_run_id while lock run_id is pending."""
    source = Path("src/docking_pro/ui/app.py").read_text(encoding="utf-8")
    assert "lock_run_id" in source
    assert 'lock_run_id.lower() != "pending"' in source
    cancel_idx = source.index("sidebar_cancel_pipeline")
    cancel_block = source[cancel_idx : cancel_idx + 900]
    # Executable cancel path uses lock run_id, not the latest-marker file read.
    assert 'rel("runs", "_latest_run_id")' not in cancel_block
    assert "mark_run_cancelled" in cancel_block
    assert "read_lock" in cancel_block


def test_export_output_dir_and_cache_key(tmp_path, monkeypatch) -> None:
    """OPEN-P12-001 partial: export_panel pure helpers."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root
    from docking_pro.ui.components.export_panel import _large_export_cache_key, export_output_dir

    get_project_root.cache_clear()
    clear_paths_cache()
    out = export_output_dir()
    assert out.name == "exports"
    assert out.is_dir()
    key = _large_export_cache_key("20260101", view_scope="latest", selected_run_id=None)
    assert key.startswith("_large_export_latest_latest_")
    assert key.endswith("_20260101")
    key2 = _large_export_cache_key("20260101", view_scope="run", selected_run_id="run_abc")
    assert "run_abc" in key2


def test_complexity_panel_proxy_caption_present() -> None:
    """OPEN-P5-008: complexity panel must disclose task-count proxy limits."""
    source = Path("src/docking_pro/ui/components/complexity_panel.py").read_text(encoding="utf-8")
    assert "Task-count proxy" in source
    assert "protonation_multiplier" in source
    assert "Still omits conformer generation" in source


def test_orchestrator_main_preflight_when_not_dry_run() -> None:
    """OPEN-P4-012: CLI main validates before full run_pipeline."""
    source = Path("src/docking_pro/pipeline/orchestrator.py").read_text(encoding="utf-8")
    main_idx = source.index("def main() -> None:")
    main_block = source[main_idx : main_idx + 1200]
    assert "validate_pipeline_config_file" in main_block
    assert "if not args.dry_run:" in main_block
