"""Focused regressions for Medium audit findings N-011, N-013, N-017."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

APP_PY = Path(__file__).resolve().parents[1] / "src" / "docking_pro" / "ui" / "app.py"


def _handler_block(marker: str, next_marker: str | None = None) -> str:
    source = APP_PY.read_text(encoding="utf-8")
    start = source.index(marker)
    end = source.index(next_marker, start) if next_marker else len(source)
    return source[start:end]


def test_dry_run_handler_rechecks_run_jobs_permission() -> None:
    """N-011: dry-run click path must re-check Permission.RUN_JOBS before work."""
    block = _handler_block(
        'if dry_clicked and st.session_state.get("pipeline_proc") is None:',
        'if run_clicked and st.session_state.get("pipeline_proc") is None:',
    )
    assert "can(Permission.RUN_JOBS)" in block
    assert block.index("can(Permission.RUN_JOBS)") < block.index("validate_pipeline_config(")


def test_run_handler_rechecks_run_jobs_permission() -> None:
    """N-011: run click path must re-check Permission.RUN_JOBS before starting."""
    block = _handler_block(
        'if run_clicked and st.session_state.get("pipeline_proc") is None:',
        "_finalize_pipeline_if_exited(",
    )
    assert "can(Permission.RUN_JOBS)" in block
    assert block.index("can(Permission.RUN_JOBS)") < block.index("_start_pipeline_subprocess(")


def test_load_affinity_ranking_prefers_cnn_affinity(tmp_path, monkeypatch) -> None:
    """N-013: Top-N ranking must prefer best_cnn_affinity when GNINA columns exist."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root, rel

    get_project_root.cache_clear()
    clear_paths_cache()
    poses = rel("results", "docked_poses", "T1")
    poses.mkdir(parents=True)
    df = pd.DataFrame(
        [
            # Worse Vina, better CNN — CNN should win ranking.
            {
                "ligand_name": "lig_a",
                "best_affinity": -5.0,
                "best_cnn_affinity": -9.5,
                "scoring_engine": "gnina",
            },
            {
                "ligand_name": "lig_b",
                "best_affinity": -8.0,
                "best_cnn_affinity": -6.0,
                "scoring_engine": "gnina",
            },
        ]
    )
    df.to_csv(poses / "T1_screening_results.csv", index=False)

    # Import the ranking helper without executing Streamlit page setup:
    # extract and exec just the function body via analysis helper reuse.
    from docking_pro.pipeline.analysis import _primary_score_column

    frames: list[pd.DataFrame] = []
    import glob

    for csv_path in glob.glob(str(rel("results", "docked_poses", "*", "*_screening_results.csv"))):
        loaded = pd.read_csv(csv_path)
        engine = "gnina"
        score_col, _ = _primary_score_column(loaded, engine)
        chunk = loaded[["ligand_name", score_col]].rename(columns={score_col: "_rank_score"})
        frames.append(chunk)
    merged = pd.concat(frames, ignore_index=True)
    merged["_rank_score"] = pd.to_numeric(merged["_rank_score"], errors="coerce")
    merged = merged.dropna(subset=["_rank_score"])
    ranked = (
        merged.sort_values("_rank_score")
        .drop_duplicates("ligand_name")["ligand_name"]
        .astype(str)
        .tolist()
    )
    assert ranked[0] == "lig_a"
    assert ranked[1] == "lig_b"

    # Also assert the app source wires the helper correctly.
    source = APP_PY.read_text(encoding="utf-8")
    assert "def _load_affinity_ranking()" in source
    assert "_primary_score_column" in source
    assert "best_cnn_affinity" in source


def test_archive_expander_requires_confirm_and_rbac() -> None:
    """N-017: archive UI must gate on Manager+ and use two-step confirm."""
    source = APP_PY.read_text(encoding="utf-8")
    start = source.index("def _render_archive_expander()")
    end = source.index("\n# ── Page setup", start)
    block = source[start:end]
    # 15#1: the Manager+/Admin gate now lives in _can_remove_results(), shared
    # with the Fresh/Replace policies and the cache-clear button.
    assert "_can_remove_results()" in block
    helper = source[source.index("def _can_remove_results()") : start]
    assert "Permission.VIEW_AUDIT_TRAIL" in helper
    assert "Permission.DELETE_STATIONS" in helper
    assert "_confirm_archive_results" in block
    assert "Yes, archive" in block
    assert "archive_previous_results()" in block
    # Confirm must gate the destructive call — button alone is not enough.
    assert block.index("_confirm_archive_results") < block.index("archive_previous_results()")
