"""Tests for batch pre-dock filter deduplication (DP-024)."""

from __future__ import annotations

from unittest.mock import patch

from docking_pro.batch.queue_runner import run_batch_queue


@patch("docking_pro.batch.queue_runner.clear_batch_checkpoint")
@patch("docking_pro.batch.queue_runner.save_batch_checkpoint")
@patch("docking_pro.batch.queue_runner.run_pipeline", return_value={})
@patch("docking_pro.batch.queue_runner.validate_pipeline_config")
@patch("docking_pro.batch.queue_runner.filter_ligands_pre_dock")
def test_batch_queue_skips_filter_when_pre_filtered(
    mock_filter,
    mock_validate,
    mock_pipeline,
    _mock_save,
    _mock_clear,
    tmp_path,
    monkeypatch,
):
    from docking_pro.pipeline.dry_run import DryRunResult

    mock_validate.return_value = DryRunResult(messages=["ok"])
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    template = __import__("pathlib").Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True, exist_ok=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "results").mkdir(parents=True, exist_ok=True)
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station(None)

    run_batch_queue(
        {"lig_a": "C"},
        receptor_name="Target",
        receptor_info={"pdb_id": "6WV3", "chain": "A", "active": True},
        skip_pre_dock_filter=True,
    )
    mock_filter.assert_not_called()
    mock_pipeline.assert_called_once()
    assert mock_pipeline.call_args.kwargs.get("skip_pre_dock_filter") is True
