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
    """Return the most recent run id from run history."""
    history = list_run_history(limit=1)
    if not history:
        return None
    return history[0].get("run_id")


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
    if run_id and "run_id" in working.columns:
        scoped = working[working["run_id"].astype(str) == str(run_id)]
        if not scoped.empty:
            working = scoped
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


def latest_comparable_identity(
    df: pd.DataFrame,
    selected_run_id: str | None = None,
) -> dict[str, str]:
    """Identity of the newest scientifically comparable result group."""
    identity: dict[str, str] = {}
    run_id = str(selected_run_id).strip() if selected_run_id else ""
    if not run_id:
        run_id = str(latest_run_id() or "").strip()
    if run_id and "run_id" in df.columns and (df["run_id"].astype(str) == run_id).any():
        identity["run_id"] = run_id
        scoped = df[df["run_id"].astype(str) == run_id]
    else:
        scoped = df
    if scoped.empty:
        return identity
    fp_col = _fingerprint_column(scoped)
    if fp_col:
        values = [
            str(value).strip()
            for value in scoped[fp_col].dropna().astype(str).unique().tolist()
            if str(value).strip() and str(value).lower() not in {"nan", "none"}
        ]
        if values:
            identity["param_fingerprint"] = values[0]
    for column in ("scoring_engine", "docking_mode_used", "receptor_prep_tool"):
        if column not in scoped.columns:
            continue
        values = [
            str(value).strip()
            for value in scoped[column].dropna().astype(str).unique().tolist()
            if str(value).strip() and str(value).lower() not in {"nan", "none"}
        ]
        if values:
            identity[column] = values[0]
    return identity


def mixed_setup_warning(df: pd.DataFrame) -> str | None:
    """Warn when a ranking table would mix scientifically different setups."""
    if df.empty:
        return None
    mixed: list[str] = []
    for column, label in (
        ("param_fingerprint", "parameter fingerprint"),
        ("Param_Fingerprint", "parameter fingerprint"),
        ("scoring_engine", "scoring engine"),
        ("docking_mode_used", "docking mode"),
        ("receptor_prep_tool", "receptor preparation"),
    ):
        if column not in df.columns:
            continue
        values = {
            str(value)
            for value in df[column].dropna().astype(str).unique().tolist()
            if str(value).strip() and str(value).lower() not in {"nan", "none"}
        }
        if len(values) > 1:
            mixed.append(label)
    if not mixed:
        return None
    return (
        "These rows mix different " + ", ".join(dict.fromkeys(mixed))
        + ". Do not rank them as one list; switch to Comparable setup or a single run."
    )


def used_features_payload(
    df: pd.DataFrame | None = None,
    *,
    scope: str = DEFAULT_VIEW_SCOPE,
    selected_run_id: str | None = None,
    manifest: dict[str, Any] | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Engine / PLIP / prep / fallback actually present in the scoped results."""
    history = list_run_history(limit=20)
    latest = history[0] if history else {}
    run_id = selected_run_id or latest.get("run_id")
    resolved = manifest if isinstance(manifest, dict) and manifest else None
    if resolved is None:
        resolved = next((entry for entry in history if entry.get("run_id") == run_id), latest)
    docking_params = ((resolved.get("inputs") or {}).get("docking_params") or {})
    workflow = resolved.get("workflow") or (resolved.get("inputs") or {}).get("workflow") or {}
    outputs = resolved.get("outputs") or {}
    receptor_prep = resolved.get("receptor_prep") or {}
    modes = outputs.get("docking_modes_used") or {}
    mode_values = sorted(
        {
            str(mode)
            for value in modes.values()
            for mode in (value if isinstance(value, list) else [value])
            if str(mode).strip()
        }
    )
    if df is not None and not df.empty and "docking_mode_used" in df.columns:
        mode_values = sorted(
            {
                str(value)
                for value in df["docking_mode_used"].dropna().astype(str).unique().tolist()
                if str(value).strip()
            }
            or mode_values
        )
    prep_tools = sorted(
        {
            str(entry.get("tool") or "").lower()
            for entry in receptor_prep.values()
            if isinstance(entry, dict) and entry.get("tool")
        }
    )
    engine = str(docking_params.get("scoring_engine") or resolved.get("scoring_engine") or "vina").lower()
    if df is not None and not df.empty and "scoring_engine" in df.columns:
        engines = [
            str(value).lower()
            for value in df["scoring_engine"].dropna().astype(str).unique().tolist()
            if str(value).strip()
        ]
        if engines:
            engine = engines[0]
    plip_on = bool(workflow.get("run_enable_plip"))
    if df is not None and not df.empty:
        for column in ("PLIP_Status", "Key_Interactions_PLIP", "H_Bond_Residues"):
            if column in df.columns and df[column].notna().any():
                plip_on = True
                break
    identity = (
        latest_comparable_identity(df, selected_run_id=run_id) if df is not None else {}
    )
    return {
        "run_id": run_id,
        "view_scope": scope,
        "scoring_engine": engine,
        "cnn_scoring": docking_params.get("cnn_scoring"),
        "plip_enabled": plip_on,
        "receptor_prep_tools": prep_tools,
        "docking_modes_used": mode_values,
        "docking_modes": mode_values or ["RIGID"],
        "fallback_used": any("FALLBACK" in mode.upper() for mode in mode_values),
        "param_fingerprint": identity.get("param_fingerprint"),
        "mixed_setup_warning": mixed_setup_warning(df) if df is not None else None,
        "comparable_identity": identity,
        "ranking_gate_reasons": ranking_gate_reasons(manifest=resolved, config=config),
    }
