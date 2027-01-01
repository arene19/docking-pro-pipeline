"""View-scope filtering for accumulated docking results."""

from __future__ import annotations

from typing import Any

import pandas as pd

from docking_pro.pipeline.grid_box import is_oversized_box
from docking_pro.workflow.run_manager import list_run_history

DEFAULT_VIEW_SCOPE = "comparable"
VIEW_SCOPES = ("comparable", "all", "latest", "selected")
INSPECTION_SCOPES = frozenset({"all"})


def latest_run_id() -> str | None:
    """Return the newest run that COMPLETED, or None when no run has.

    A run that failed, was cancelled or is still going has no results worth
    defaulting to, so a lab that cancels a run keeps seeing the previous good one
    (owner decision, 2027-01-01, KNOWN-PROBLEMS #23b). With no completed run the
    answer is None, which every caller already treats as "nothing to show yet" (a
    first-time install gives the same answer): a failed or running run is never the
    default. Every run stays listed in the run history. A manifest with no status
    at all predates the field and counts as completed.
    """
    for entry in list_run_history(limit=200):
        status = str(entry.get("status") or "")
        if not status or status.startswith("completed"):
            return entry.get("run_id")
    return None


def unique_frame_run_id(df: pd.DataFrame) -> str | None:
    """Return the only run id in *df*, or None when the frame is empty or mixed."""
    if df is None or getattr(df, "empty", True) or "run_id" not in getattr(df, "columns", []):
        return None
    ids: list[str] = []
    for value in df["run_id"].dropna().astype(str):
        text = value.strip()
        if not text or text.lower() == "nan" or text in ids:
            continue
        ids.append(text)
    if len(ids) == 1:
        return ids[0]
    return None


def load_comparable_ranking_gates() -> list[str]:
    """Ranking-gate sentences for the active station config (empty when none apply)."""
    try:
        from docking_pro.pipeline.config_utils import load_config

        return ranking_gate_reasons(config=load_config())
    except Exception:
        return ranking_gate_reasons()


def count_distinct_runs(df: pd.DataFrame) -> int:
    if df.empty or "run_id" not in df.columns:
        return 0
    return int(df["run_id"].dropna().nunique())


def scope_filter_available(df: pd.DataFrame, scope: str) -> bool:
    """Return True when the dataframe can be filtered for the requested scope."""
    if scope == "all" or df.empty:
        return True
    if scope == "comparable":
        return True
    return "run_id" in df.columns


def scope_filter_warning(df: pd.DataFrame, scope: str) -> str | None:
    """Human-readable warning when scope cannot be applied to this table."""
    if scope == "all" or df.empty or scope_filter_available(df, scope):
        return None
    label = "latest run" if scope == "latest" else "selected run"
    return (
        f"Results lack a `run_id` column — **{label}** scope cannot filter this table; "
        "showing no rows to avoid mixing results from different runs."
    )


def _fingerprint_column(df: pd.DataFrame) -> str | None:
    for name in ("param_fingerprint", "Param_Fingerprint"):
        if name in df.columns:
            return name
    return None


def _comparable_subset(df: pd.DataFrame, selected_run_id: str | None = None) -> pd.DataFrame:
    working = df
    run_id = selected_run_id or latest_run_id()
    if not run_id and "run_id" in working.columns and list_run_history(limit=1):
        # Runs exist but none has completed: show nothing rather than the last
        # fingerprint across every run (KNOWN-PROBLEMS #23b, fail closed as below).
        return working.iloc[0:0].copy()
    if run_id and "run_id" in working.columns:
        # 11#16: fail closed, as the latest/selected scopes do. Falling back to
        # the whole additive frame presented an older run's rows, under a banner
        # claiming one parameter fingerprint from the current run.
        working = working[working["run_id"].astype(str) == str(run_id)]
        if working.empty:
            return working
    fp_col = _fingerprint_column(working)
    if fp_col is None:
        return working
    fps = working[fp_col].dropna().astype(str)
    fps = fps[fps.str.strip() != ""]
    if fps.empty:
        return working
    target_fp = str(fps.iloc[-1])
    return working[working[fp_col].astype(str) == target_fp]


def ranking_gate_reasons(
    *,
    manifest: dict[str, Any] | None = None,
    config: dict[str, Any] | None = None,
) -> list[str]:
    """Reasons a run must not appear as a normal comparable ranking."""
    reasons: list[str] = []
    payload = manifest or {}
    inputs = payload.get("inputs") if isinstance(payload.get("inputs"), dict) else {}
    prep = (
        payload.get("receptor_prep_tool")
        or payload.get("receptor_prep")
        or inputs.get("receptor_prep_tool")
        or ""
    )
    if isinstance(prep, dict):
        tools = [str(v).lower() for v in prep.values()]
    elif isinstance(prep, list):
        tools = [str(v).lower() for v in prep]
    else:
        tools = [str(prep).lower()]
    if any("openbabel" in tool or "obabel" in tool for tool in tools):
        reasons.append(
            "Receptor prepared with OpenBabel — ranking is gated; inspect under All runs only."
        )

    receptors = {}
    if isinstance(config, dict):
        receptors = config.get("receptors") or {}
    snapshot = inputs.get("receptors") if isinstance(inputs, dict) else None
    if isinstance(snapshot, dict):
        receptors = snapshot or receptors
    if isinstance(receptors, dict):
        for name, info in receptors.items():
            if not isinstance(info, dict) or info.get("active") is False:
                continue
            size = info.get("force_size")
            if size is None:
                continue
            if is_oversized_box(size):
                reasons.append(
                    f"{name}: box edge exceeds 28 Å — ranking is gated; inspect under All runs only."
                )
    return reasons


def filter_dataframe_by_scope(
    df: pd.DataFrame,
    scope: str,
    selected_run_id: str | None = None,
    *,
    ranking_gates: list[str] | None = None,
) -> pd.DataFrame:
    """Filter results by run scope, failing closed when provenance is unavailable."""
    normalized = (scope or DEFAULT_VIEW_SCOPE).strip().lower()
    if df.empty:
        return df
    if normalized == "all":
        return df
    if normalized == "comparable":
        if ranking_gates:
            return df.iloc[0:0].copy()
        return _comparable_subset(df, selected_run_id)
    if not scope_filter_available(df, normalized):
        return df.iloc[0:0].copy()

    if normalized == "latest":
        run_id = latest_run_id()
        if not run_id:
            return df.iloc[0:0].copy()
        return df[df["run_id"].astype(str) == str(run_id)]

    if normalized == "selected" and selected_run_id:
        return df[df["run_id"].astype(str) == str(selected_run_id)]

    return df.iloc[0:0].copy()


def scope_banner_text(
    df: pd.DataFrame,
    scope: str,
    results_policy: str,
    selected_run_id: str | None = None,
) -> str:
    """Human-readable banner for the Results tab."""
    n_rows = len(df)
    n_runs = count_distinct_runs(df)
    policy_label = results_policy.replace("_", " ")
    normalized = (scope or DEFAULT_VIEW_SCOPE).strip().lower()
    if normalized == "comparable":
        return (
            f"Showing {n_rows} comparable row(s) from one parameter fingerprint "
            f"({policy_label}). All runs is inspection-only."
        )
    if normalized == "all":
        return (
            f"Showing {n_rows} row(s) from {max(n_runs, 1)} run(s) — "
            f"inspection only, mixed setups are not a ranking ({policy_label})"
        )
    if normalized == "latest":
        run_id = latest_run_id() or "unknown"
        if not scope_filter_available(df, normalized):
            return (
                f"Showing {n_rows} row(s) — latest-run scope unavailable (no run_id column); "
                f"most recent run folder is `{run_id}`"
            )
        return f"Showing {n_rows} row(s) from latest run `{run_id}`"
    if normalized == "selected" and selected_run_id:
        return f"Showing {n_rows} row(s) from run `{selected_run_id}`"
    return f"Showing {n_rows} row(s)"
