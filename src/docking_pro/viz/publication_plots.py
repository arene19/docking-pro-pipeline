"""Publication-quality docking figure generation."""

from __future__ import annotations

import argparse
import re
import threading
import time
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
from matplotlib.figure import Figure

from docking_pro.logging_config import get_logger
from docking_pro.export.limitations import SCORE_DISCLAIMER
from docking_pro.paths import rel
from docking_pro.pipeline.analysis import generate_chemical_space_map
from docking_pro.pipeline.config_utils import ligands_to_smiles_dict, load_config

logger = get_logger(__name__)

DOCKING_SCORE_AXIS_LABEL = "Docking score (kcal/mol, heuristic)"


# 09#2: the figures themselves are now built on `matplotlib.figure.Figure`, which
# pyplot never registers, so no two callers can share a "current figure". What
# stays global is the style: `plt.rcParams` and seaborn's theme are process-wide
# and are read as each artist is created. `generate_publication_figures` is
# therefore serialized on this lock, so one caller cannot restyle another's
# figures mid-draw.
_STYLE_LOCK = threading.Lock()


def set_academic_style() -> None:
    """Set standard matplotlib parameters for academic publishing.

    Mutates process-global state; callers hold ``_STYLE_LOCK``.
    """
    plt.rcParams.update(
        {
            "font.family": "sans-serif",
            "font.sans-serif": ["Arial", "Helvetica", "DejaVu Sans"],
            "font.size": 10,
            "axes.labelsize": 11,
            "axes.titlesize": 12,
            "axes.linewidth": 1.0,
            "xtick.labelsize": 9,
            "ytick.labelsize": 9,
            "legend.fontsize": 9,
            "figure.dpi": 300,
            "savefig.bbox": "tight",
            "savefig.format": "png",
        }
    )
    sns.set_theme(style="ticks")


def load_docking_results(receptor_names: list[str] | None = None) -> pd.DataFrame:
    """Load combined docking results, rebuilding from per-target CSVs when needed."""
    receptor_names = receptor_names or []
    candidate_paths = [
        rel("results", "docking_results.csv"),
        rel("docking_results.csv"),
        rel("results", "screening_results.csv"),
    ]

    for path in candidate_paths:
        if not path.exists():
            continue
        try:
            df = pd.read_csv(path)
            if receptor_names and any(col in df.columns for col in receptor_names):
                return df
            if not receptor_names and len(df.columns) > 1:
                return df
        except Exception:
            continue

    logger.info("Combined docking file missing; merging target screening files")
    merged_df = None
    docked_root = rel("results", "docked_poses")
    if docked_root.exists():
        for target_dir in sorted(docked_root.iterdir()):
            if not target_dir.is_dir():
                continue
            target_name = target_dir.name
            if receptor_names and target_name not in receptor_names:
                continue
            for csv_name in (f"{target_name}_screening_results.csv", "screening_results.csv"):
                csv_path = target_dir / csv_name
                if not csv_path.exists():
                    continue
                target_df = pd.read_csv(csv_path)
                ligand_col = "ligand_name" if "ligand_name" in target_df.columns else "Ligand"
                target_df = target_df[[ligand_col, "best_affinity"]].rename(
                    columns={"best_affinity": target_name, ligand_col: "Ligand"}
                )
                merged_df = target_df if merged_df is None else pd.merge(
                    merged_df, target_df, on="Ligand", how="outer"
                )
                break

    if merged_df is not None:
        out_path = rel("results", "docking_results.csv")
        out_path.parent.mkdir(parents=True, exist_ok=True)
        merged_df.to_csv(out_path, index=False)
        return merged_df

    raise FileNotFoundError("No docking result files or target-specific screening CSVs detected")


def load_pose_validity_flags(receptor_names: list[str] | None = None) -> dict[str, tuple[str, ...]]:
    """Compounds whose top-ranked pose failed physical validity, per figure run.

    Read from the per-target screening CSVs rather than from the combined
    affinity matrix, because the matrix is reshaped to ligand x target and
    drops every column that is not a score. Figures are built from that matrix,
    so without this they would render a failing pose with no sign of it — which
    is the slide-deck failure this whole check exists to prevent.

    Returns ``{}`` when nothing failed or when the results predate pose-validity
    checking; an empty map means "mark nothing", never "all clear".
    """
    from docking_pro.pipeline.pose_validity import failures_by_ligand

    receptor_names = receptor_names or []
    flagged: dict[str, tuple[str, ...]] = {}
    docked_root = rel("results", "docked_poses")
    if not docked_root.exists():
        return flagged
    for target_dir in sorted(docked_root.iterdir()):
        if not target_dir.is_dir():
            continue
        if receptor_names and target_dir.name not in receptor_names:
            continue
        for csv_name in (f"{target_dir.name}_screening_results.csv", "screening_results.csv"):
            csv_path = target_dir / csv_name
            if not csv_path.exists():
                continue
            try:
                frame = pd.read_csv(csv_path)
            except Exception as exc:
                logger.warning("Could not read %s for pose-validity flags: %s", csv_path, exc)
                break
            flagged.update(failures_by_ligand(frame))
            break
    return flagged


def label_with_pose_flag(name: str, flagged: dict[str, tuple[str, ...]]) -> str:
    """A figure's axis label for *name*, glyph-marked when its pose failed."""
    from docking_pro.pipeline.pose_validity import POSE_INVALID_FIGURE_GLYPH

    return f"{name}{POSE_INVALID_FIGURE_GLYPH}" if name in flagged else str(name)


def _figure_caption(base: str, flagged: dict[str, tuple[str, ...]]) -> str:
    """A figure caption with the pose-validity line appended when needed."""
    from docking_pro.pipeline.pose_validity import figure_caption_line

    extra = figure_caption_line(flagged)
    return f"{base}\n{extra}" if extra else base


def load_admet_results() -> pd.DataFrame:
    """Load ADMET profiling data."""
    from docking_pro.licensing.tier_manager import Feature, get_tier_manager

    if not get_tier_manager().is_feature_enabled(Feature.ADMET_DASHBOARD):
        return pd.DataFrame()
    for path in [
        rel("results", "admet_profiles.csv"),
        rel("results", "admet_profile.csv"),
        rel("admet_profile.csv"),
    ]:
        if path.exists():
            return pd.read_csv(path)
    logger.warning("No ADMET profile CSV detected; ADMET figure will be skipped")
    return pd.DataFrame()


def load_interaction_results() -> pd.DataFrame:
    """Load PLIP interaction profiling data."""
    for path in [rel("results", "interaction_profile.csv"), rel("interaction_profile.csv")]:
        if path.exists():
            return pd.read_csv(path)
    logger.warning("No interaction profile CSV detected; fingerprint figure will be skipped")
    return pd.DataFrame()


def parse_ligand_selection(raw: str) -> set[str]:
    if not raw:
        return set()
    return {item.strip() for item in raw.split(",") if item.strip()}


def filter_by_ligands(df: pd.DataFrame, selected: set[str], name_cols: list[str]) -> pd.DataFrame:
    if not selected or df is None or df.empty:
        return df
    for col in name_cols:
        if col in df.columns:
            return df[df[col].astype(str).isin(selected)].copy()
    return df


NAVY = "#3F5D7D"
SLATE = "#A5B8C4"
GOLD = "#C4A35A"
GREEN = "#2E7D4F"


def load_cnn_matrix(selected_ligands: set[str] | None = None) -> pd.DataFrame:
    """Pivot GNINA CNN affinities to ligands × targets. Empty if CNN scores are missing."""
    frames: list[pd.DataFrame] = []
    docked_root = rel("results", "docked_poses")
    if docked_root.is_dir():
        for target_dir in sorted(docked_root.iterdir()):
            if not target_dir.is_dir():
                continue
            for csv_name in (f"{target_dir.name}_screening_results.csv", "screening_results.csv"):
                csv_path = target_dir / csv_name
                if csv_path.is_file():
                    try:
                        frame = pd.read_csv(csv_path)
                    except Exception:
                        continue
                    if not any(c in frame.columns for c in ("best_cnn_affinity", "cnn_affinity")):
                        break
                    if "target_name" not in frame.columns and "Target" not in frame.columns:
                        frame["target_name"] = target_dir.name
                    frames.append(frame)
                    break
    for path in (rel("results", "docking_results.csv"), rel("results", "screening_results.csv")):
        if path.is_file():
            try:
                frame = pd.read_csv(path)
            except Exception:
                continue
            if any(c in frame.columns for c in ("best_cnn_affinity", "cnn_affinity")):
                frames.append(frame)
    if not frames:
        return pd.DataFrame()
    df = pd.concat(frames, ignore_index=True)
    if selected_ligands:
        name_col = next((c for c in ("ligand_name", "Ligand", "Compound") if c in df.columns), None)
        if name_col:
            df = df[df[name_col].astype(str).isin(selected_ligands)].copy()
    ligand_col = next((c for c in ("ligand_name", "Ligand", "Compound") if c in df.columns), None)
    target_col = next((c for c in ("target_name", "Target", "Receptor") if c in df.columns), None)
    score_col = next((c for c in ("best_cnn_affinity", "cnn_affinity") if c in df.columns), None)
    if not ligand_col or not score_col:
        return pd.DataFrame()
    scores = pd.to_numeric(df[score_col], errors="coerce")
    df = df.assign(_cnn=scores)
    df = df[df["_cnn"].notna() & np.isfinite(df["_cnn"])]
    if df.empty:
        return pd.DataFrame()
    if target_col and df[target_col].nunique() >= 1:
        mat = df.pivot_table(index=ligand_col, columns=target_col, values="_cnn", aggfunc="max")
    else:
        mat = df.pivot_table(index=ligand_col, values="_cnn", aggfunc="max")
        if isinstance(mat, pd.Series):
            mat = mat.to_frame(name="CNN")
        elif mat.shape[1] == 1:
            mat.columns = ["CNN"]
    return mat


def _ligand_bar_color(name: str) -> str:
    lower = str(name).lower()
    if lower.startswith("azm") or "acetazolamide" in lower:
        return GREEN
    if "warfarin" in lower:
        return GOLD
    if str(name).endswith("_S"):
        return NAVY
    if str(name).endswith("_R"):
        return SLATE
    return "#6B8E9F"


def generate_cnn_affinity_heatmap(mat: pd.DataFrame, out_dir: Path, suffix: str) -> Path | None:
    if mat is None or mat.empty:
        return None
    fig = Figure(figsize=(max(6.4, 1.4 * mat.shape[1] + 3.5), max(5.5, 0.38 * mat.shape[0] + 2.8)))
    ax = fig.subplots()
    sns.heatmap(
        mat,
        annot=True,
        fmt=".2f",
        cmap="YlGnBu",
        linewidths=0.5,
        linecolor="white",
        cbar_kws={"label": "GNINA CNN affinity (higher is better)"},
        ax=ax,
        annot_kws={"size": 8},
    )
    ax.set_title("CNN affinity by ligand and target", fontweight="semibold", pad=12)
    ax.set_xlabel("Target")
    ax.set_ylabel("Ligand")
    fig.text(
        0.5,
        -0.03,
        "GNINA CNN affinity is a ranking score, not a measured Kd. Rank within a column only; "
        "do not compare raw CNN scores across different proteins.",
        ha="center",
        fontsize=8,
        color="#555555",
        wrap=True,
    )
    fig.tight_layout()
    out_path = out_dir / f"publication_cnn_affinity_heatmap_{suffix}.png"
    fig.savefig(out_path, dpi=300)
    logger.info("Saved CNN heatmap: %s", out_path)
    return out_path


def generate_cnn_ranks_by_target(mat: pd.DataFrame, out_dir: Path, suffix: str) -> Path | None:
    if mat is None or mat.empty:
        return None
    targets = [c for c in mat.columns if mat[c].notna().any()]
    if not targets:
        return None
    n = len(targets)
    ncols = 1 if n == 1 else (2 if n <= 4 else 3)
    nrows = int(np.ceil(n / ncols))
    fig = Figure(figsize=(5.2 * ncols, 4.1 * nrows))
    axes = fig.subplots(nrows, ncols, squeeze=False)
    for idx, target in enumerate(targets):
        ax = axes[idx // ncols][idx % ncols]
        series = mat[target].dropna().sort_values(ascending=True)
        colors = [_ligand_bar_color(name) for name in series.index]
        ax.barh(series.index.astype(str), series.values, color=colors, edgecolor="black", linewidth=0.4)
        ax.set_title(str(target), fontweight="semibold")
        ax.set_xlabel("CNN affinity (higher is better)")
        if len(series):
            pad = max(0.15, 0.08 * (float(series.max()) - float(series.min()) or 1.0))
            ax.set_xlim(float(series.min()) - pad, float(series.max()) + pad)
        ref = next((name for name in series.index if str(name).lower() in {"warfarin_r", "warfarin_s"}), None)
        if ref is not None:
            ax.axvline(float(series.loc[ref]), color=GOLD, linestyle="--", linewidth=0.9)
        sns.despine(ax=ax)
    for idx in range(n, nrows * ncols):
        axes[idx // ncols][idx % ncols].axis("off")
    fig.legend(
        handles=[
            plt.Rectangle((0, 0), 1, 1, facecolor=SLATE, edgecolor="black", label="R analogue"),
            plt.Rectangle((0, 0), 1, 1, facecolor=NAVY, edgecolor="black", label="S analogue"),
            plt.Rectangle((0, 0), 1, 1, facecolor=GOLD, edgecolor="black", label="warfarin / reference"),
            plt.Rectangle((0, 0), 1, 1, facecolor=GREEN, edgecolor="black", label="AZM / carbonic anhydrase ref"),
        ],
        loc="upper center",
        ncol=4,
        frameon=False,
        bbox_to_anchor=(0.5, 1.02),
    )
    fig.suptitle("Ranked CNN affinity per target", fontweight="semibold", y=1.04)
    fig.tight_layout()
    out_path = out_dir / f"publication_cnn_ranks_by_target_{suffix}.png"
    fig.savefig(out_path, dpi=300, bbox_inches="tight")
    logger.info("Saved CNN ranks: %s", out_path)
    return out_path


def plan_publication_figures(selected_ligands: set[str] | None = None) -> list[dict[str, str | bool]]:
    """Describe which figures can be generated from current station results."""
    selected = selected_ligands or set()
    planned: list[dict[str, str | bool]] = []
    try:
        docking_df = load_docking_results()
        docking_df = filter_by_ligands(docking_df, selected, ["Ligand", "Compound"])
        docking_ok = not docking_df.empty
    except FileNotFoundError:
        docking_df = pd.DataFrame()
        docking_ok = False
    cnn_mat = load_cnn_matrix(selected)
    admet_df = filter_by_ligands(load_admet_results(), selected, ["Name", "Compound"])
    interaction_df = filter_by_ligands(load_interaction_results(), selected, ["Ligand", "Compound"])
    has_stereo = False
    if docking_ok:
        ligand_col = "Ligand" if "Ligand" in docking_df.columns else "Compound"
        names = {str(n) for n in docking_df[ligand_col].unique()}
        bases = {n[:-2] for n in names if n.endswith("_R") or n.endswith("_S")}
        has_stereo = any(f"{base}_R" in names and f"{base}_S" in names for base in bases)

    def item(fid: str, title: str, ready: bool, reason: str) -> dict[str, str | bool]:
        return {"id": fid, "title": title, "ready": ready, "reason": reason}

    planned.append(
        item(
            "cnn_heatmap",
            "CNN affinity heatmap (ligands × targets, GNINA)",
            not cnn_mat.empty,
            "Will generate from GNINA CNN scores."
            if not cnn_mat.empty
            else "Needs a GNINA run (CNN scores). Fast Vina runs cannot make this figure.",
        )
    )
    planned.append(
        item(
            "cnn_ranks",
            "Ranked CNN affinity bars per target",
            not cnn_mat.empty,
            "Will generate ranked bars, colored by R/S when names end in _R/_S."
            if not cnn_mat.empty
            else "Needs a GNINA run (CNN scores).",
        )
    )
    planned.append(
        item(
            "score_heatmap",
            "Docking score heatmap (Vina / kcal/mol)",
            docking_ok,
            "Will generate from docking scores." if docking_ok else "Dock a protein and compounds first.",
        )
    )
    planned.append(
        item(
            "stereoselectivity",
            "R vs S stereoselectivity bars",
            has_stereo,
            "Will generate for paired _R/_S names."
            if has_stereo
            else "Add compounds named like warfarin_R and warfarin_S, then dock.",
        )
    )
    planned.append(
        item(
            "admet",
            "ADMET heuristic table",
            not admet_df.empty,
            "Will generate from the Pro ADMET profile."
            if not admet_df.empty
            else "Pro ADMET table appears after a Pro docking run.",
        )
    )
    planned.append(
        item(
            "plip_fingerprint",
            "PLIP residue interaction fingerprint",
            not interaction_df.empty,
            "Will generate from PLIP contacts."
            if not interaction_df.empty
            else "Turn PLIP on (guided Pro default) or use Results → Analyze missing PLIP.",
        )
    )
    planned.append(
        item(
            "plip_heatmap",
            "PLIP interaction heatmap",
            not interaction_df.empty,
            "Will generate a residue×ligand contact map."
            if not interaction_df.empty
            else "Needs PLIP results from a docking run or backfill.",
        )
    )
    planned.append(
        item(
            "chemical_space",
            "Chemical space map",
            docking_ok,
            "Will generate from library SMILES and scores."
            if docking_ok
            else "Dock compounds first.",
        )
    )
    return planned


def generate_heatmap_figure(df: pd.DataFrame, out_dir: Path, suffix: str, primary_target: str | None = None) -> None:
    if df.empty:
        return

    ligand_col = "Ligand" if "Ligand" in df.columns else "Compound"
    receptor_cols = [col for col in df.columns if col != ligand_col]
    if primary_target and primary_target in df.columns:
        df_sorted = df.sort_values(by=primary_target, ascending=True)
    else:
        df_sorted = df

    flagged = load_pose_validity_flags()
    heatmap_data = df_sorted.set_index(ligand_col)[receptor_cols]
    # Mark the flagged rows on the axis itself, not only in the caption: an
    # axis label travels with a cropped figure and a caption does not.
    heatmap_data.index = [label_with_pose_flag(str(name), flagged) for name in heatmap_data.index]
    figure_flagged = {name: fails for name, fails in flagged.items() if name in set(df_sorted[ligand_col].astype(str))}
    fig = Figure(figsize=(6, 8))
    ax = fig.subplots()
    sns.heatmap(
        heatmap_data,
        annot=True,
        fmt=".2f",
        cmap="Blues_r",
        linewidths=0.5,
        linecolor="white",
        cbar_kws={"label": DOCKING_SCORE_AXIS_LABEL},
        ax=ax,
        annot_kws={"size": 8, "weight": "medium"},
    )
    ax.set_title("Molecular Docking Target Affinity Heatmap", pad=15, fontweight="bold")
    ax.set_xlabel("Biological Targets", fontweight="semibold")
    ax.set_ylabel("Evaluated Compounds", fontweight="semibold")
    plt.setp(ax.get_xticklabels(), rotation=15, ha="right")
    fig.text(
        0.5,
        -0.02,
        _figure_caption(SCORE_DISCLAIMER, figure_flagged),
        ha="center",
        va="top",
        fontsize=7,
        wrap=True,
    )
    fig.tight_layout()
    out_path = out_dir / f"publication_heatmap_{suffix}.png"
    fig.savefig(out_path, dpi=300)
    logger.info("Saved heatmap figure: %s", out_path)


def generate_stereoselectivity_figure(
    df: pd.DataFrame, out_dir: Path, suffix: str, target_name: str
) -> None:
    if df.empty or target_name not in df.columns:
        return

    ligand_col = "Ligand" if "Ligand" in df.columns else "Compound"
    base_enantiomers = {
        name[:-2]
        for name in df[ligand_col].unique()
        if str(name).endswith("_S") or str(name).endswith("_R")
    }
    paired_data = []
    for base in sorted(base_enantiomers):
        s_name = f"{base}_S"
        r_name = f"{base}_R"
        if s_name in df[ligand_col].values and r_name in df[ligand_col].values:
            paired_data.append(
                {
                    "Compound": base,
                    "S Enantiomer": df.loc[df[ligand_col] == s_name, target_name].values[0],
                    "R Enantiomer": df.loc[df[ligand_col] == r_name, target_name].values[0],
                }
            )
    if not paired_data:
        logger.warning("No paired enantiomers found; skipping stereoselectivity figure")
        return

    pair_df = pd.DataFrame(paired_data)
    fig = Figure(figsize=(8, 5))
    ax = fig.subplots()
    x = np.arange(len(pair_df))
    width = 0.35
    ax.bar(
        x - width / 2,
        pair_df["S Enantiomer"],
        width,
        label="S Enantiomer",
        color="#3F5D7D",
        edgecolor="black",
        linewidth=0.5,
    )
    ax.bar(
        x + width / 2,
        pair_df["R Enantiomer"],
        width,
        label="R Enantiomer",
        color="#A5B8C4",
        edgecolor="black",
        linewidth=0.5,
    )
    ax.set_ylabel(DOCKING_SCORE_AXIS_LABEL, fontweight="semibold")
    ax.set_title(f"Stereoselective Binding Analysis ({target_name})", pad=15, fontweight="bold")
    ax.set_xticks(x)
    ax.set_xticklabels(pair_df["Compound"], rotation=15, ha="right")
    ax.legend(frameon=True, facecolor="white", edgecolor="none")
    sns.despine(ax=ax, top=True, right=True)
    ax.yaxis.grid(True, linestyle="--", alpha=0.5)
    ax.set_axisbelow(True)
    fig.text(
        0.5,
        -0.02,
        SCORE_DISCLAIMER,
        ha="center",
        va="top",
        fontsize=7,
        wrap=True,
    )
    fig.tight_layout()
    out_path = out_dir / f"publication_stereoselectivity_{suffix}.png"
    fig.savefig(out_path, dpi=300)
    logger.info("Saved stereoselectivity figure: %s", out_path)


def generate_admet_table_figure(df: pd.DataFrame, out_dir: Path, suffix: str) -> None:
    if df.empty:
        return

    from docking_pro.export.limitations import ADMET_HEURISTIC_CAPTION

    name_col = "Name" if "Name" in df.columns else ("Compound" if "Compound" in df.columns else df.columns[0])
    lipinski_col = "Lipinski" if "Lipinski" in df.columns else "Lipinski_Pass"
    if lipinski_col not in df.columns or "MW" not in df.columns:
        logger.warning("Required ADMET columns missing; skipping ADMET table figure")
        return

    herg_col = next(
        (c for c in ("heuristic_hERG_risk", "hERG_risk") if c in df.columns),
        None,
    )
    cyp_col = next(
        (c for c in ("heuristic_cyp_inhibition_risk", "cyp_inhibition_risk") if c in df.columns),
        None,
    )
    logs_col = next(
        (c for c in ("heuristic_logS_estimate", "logS_estimate") if c in df.columns),
        None,
    )

    cols = [name_col, "MW", "LogP", "QED", lipinski_col]
    headers = ["Compound", "MW (g/mol)", "LogP", "QED Score", "Lipinski Pass"]
    if herg_col:
        cols.append(herg_col)
        headers.append("hERG (heur.)")
    if cyp_col:
        cols.append(cyp_col)
        headers.append("CYP (heur.)")
    if logs_col:
        cols.append(logs_col)
        headers.append("logS (heur.)")

    table_data = df[cols].copy()
    table_data.columns = headers
    table_data = table_data.sort_values(by="Compound").reset_index(drop=True)

    fig_w = 8.5 if len(headers) <= 5 else 11.0
    fig = Figure(figsize=(fig_w, len(table_data) * 0.35 + 1.4))
    ax = fig.subplots()
    ax.axis("off")
    ax.axis("tight")
    tbl = ax.table(cellText=table_data.values, colLabels=table_data.columns, loc="center", cellLoc="center")
    tbl.auto_set_font_size(False)
    tbl.set_fontsize(8 if len(headers) > 5 else 9)
    tbl.scale(1.0, 1.4)

    for key, cell in tbl.get_celld().items():
        row, _col = key
        cell.set_linewidth(0.4)
        cell.set_edgecolor("#D3D3D3")
        if row == 0:
            cell.set_facecolor("#3F5D7D")
            cell.get_text().set_color("white")
            cell.get_text().set_weight("bold")
        else:
            cell.set_facecolor("#F4F6F8" if row % 2 == 0 else "white")

    fig.text(
        0.5,
        0.02,
        ADMET_HEURISTIC_CAPTION,
        ha="center",
        va="bottom",
        fontsize=7,
        wrap=True,
        style="italic",
        color="#555555",
    )
    fig.tight_layout(rect=(0, 0.06, 1, 1))
    out_path = out_dir / f"publication_admet_table_{suffix}.png"
    fig.savefig(out_path, dpi=300)
    logger.info("Saved ADMET table figure: %s", out_path)


def generate_fingerprint_figure(
    df: pd.DataFrame, out_dir: Path, suffix: str, target_receptor: str | None = None
) -> None:
    if df.empty or "Receptor" not in df.columns:
        return

    df_filtered = df
    if target_receptor:
        df_filtered = df[df["Receptor"] == target_receptor]
        if df_filtered.empty:
            matches = [name for name in df["Receptor"].unique() if target_receptor in str(name)]
            if matches:
                df_filtered = df[df["Receptor"] == matches[0]]
    if df_filtered.empty:
        df_filtered = df

    def parse_residues(res_str):
        if pd.isna(res_str) or not isinstance(res_str, str):
            return {}
        matches = re.findall(r"([A-Z]{3}\d+)", res_str, re.IGNORECASE)
        counts: dict[str, int] = {}
        for match in matches:
            counts[match.upper()] = counts.get(match.upper(), 0) + 1
        return counts

    residue_data = []
    for _, row in df_filtered.iterrows():
        ligand = row["Ligand"]
        hb_counts = parse_residues(row.get("H_Bond_Residues", ""))
        hp_counts = parse_residues(row.get("Hydrophobic_Residues", ""))
        for residue in set(list(hb_counts.keys()) + list(hp_counts.keys())):
            residue_data.append(
                {
                    "Ligand": ligand,
                    "Residue": residue,
                    "Hydrogen Bonds": hb_counts.get(residue, 0),
                    "Hydrophobic Contacts": hp_counts.get(residue, 0),
                }
            )

    if not residue_data:
        logger.warning("No residue interactions extracted; skipping fingerprint figure")
        return

    rf_df = pd.DataFrame(residue_data)
    rf_df["Total_Contacts"] = rf_df["Hydrogen Bonds"] + rf_df["Hydrophobic Contacts"]
    top_residues = rf_df.groupby("Residue")["Total_Contacts"].sum().sort_values(ascending=False).index.tolist()
    summary_df = rf_df.groupby("Residue")[["Hydrogen Bonds", "Hydrophobic Contacts"]].sum().loc[top_residues]

    fig = Figure(figsize=(10, 5))
    ax = fig.subplots()
    x = np.arange(len(summary_df))
    width = 0.6
    ax.bar(
        x,
        summary_df["Hydrogen Bonds"],
        width,
        label="Hydrogen Bonds",
        color="#4F81BD",
        edgecolor="black",
        linewidth=0.5,
    )
    ax.bar(
        x,
        summary_df["Hydrophobic Contacts"],
        width,
        bottom=summary_df["Hydrogen Bonds"],
        label="Hydrophobic Contacts",
        color="#D99694",
        edgecolor="black",
        linewidth=0.5,
    )
    ax.set_ylabel("Total Interaction Count", fontweight="semibold")
    ax.set_xlabel("Active-Site Residues", fontweight="semibold")
    ax.set_title("Residue-Specific Interaction Fingerprint", pad=15, fontweight="bold")
    ax.set_xticks(x)
    ax.set_xticklabels(summary_df.index, rotation=45)
    ax.legend(frameon=True, facecolor="white", edgecolor="none")
    sns.despine(ax=ax, top=True, right=True)
    ax.yaxis.grid(True, linestyle="--", alpha=0.5)
    ax.set_axisbelow(True)
    fig.tight_layout()
    out_path = out_dir / f"publication_residue_interactions_{suffix}.png"
    fig.savefig(out_path, dpi=300)
    logger.info("Saved fingerprint figure: %s", out_path)


def generate_publication_figures(
    *,
    config_path: str | Path | None = None,
    output_dir: str | Path | None = None,
    selected_ligands: set[str] | None = None,
) -> Path:
    """Generate the full publication figure set for the active station.

    Serialized: the route behind this is a sync ``def``, so FastAPI runs it in
    its threadpool and two requests can be inside it at once, while the
    matplotlib style it sets up is process-global (09#2).
    """
    with _STYLE_LOCK:
        return _generate_publication_figures(
            config_path=config_path,
            output_dir=output_dir,
            selected_ligands=selected_ligands,
        )


def _generate_publication_figures(
    *,
    config_path: str | Path | None = None,
    output_dir: str | Path | None = None,
    selected_ligands: set[str] | None = None,
) -> Path:
    selected_ligands = selected_ligands or set()
    config = load_config(config_path)
    receptor_names = list((config.get("receptors") or {}).keys())
    primary_target = receptor_names[0] if receptor_names else None

    set_academic_style()
    target_dir = Path(output_dir) if output_dir else rel("figures", "publication")
    target_dir.mkdir(parents=True, exist_ok=True)

    exh_val = config.get("docking_params", {}).get("exhaustiveness", "Unknown")
    file_suffix = f"exh{exh_val}_{time.strftime('%b%d_%Hh%Mm')}"

    try:
        docking_df = load_docking_results(receptor_names)
    except FileNotFoundError:
        docking_df = pd.DataFrame()
    admet_df = load_admet_results()
    interaction_df = load_interaction_results()

    docking_df = filter_by_ligands(docking_df, selected_ligands, ["Ligand", "Compound"])
    admet_df = filter_by_ligands(admet_df, selected_ligands, ["Name", "Compound"])
    interaction_df = filter_by_ligands(interaction_df, selected_ligands, ["Ligand", "Compound"])

    cnn_mat = load_cnn_matrix(selected_ligands)
    generate_cnn_affinity_heatmap(cnn_mat, target_dir, file_suffix)
    generate_cnn_ranks_by_target(cnn_mat, target_dir, file_suffix)

    generate_heatmap_figure(docking_df, target_dir, file_suffix, primary_target=primary_target)
    if primary_target:
        generate_stereoselectivity_figure(docking_df, target_dir, file_suffix, primary_target)
    generate_admet_table_figure(admet_df, target_dir, file_suffix)
    generate_fingerprint_figure(interaction_df, target_dir, file_suffix, target_receptor=primary_target)

    plip_csv = rel("results", "interaction_profile.csv")
    if not interaction_df.empty and plip_csv.is_file():
        from docking_pro.pipeline.analysis import generate_interaction_heatmap

        try:
            generate_interaction_heatmap(
                plip_csv,
                output_dir=target_dir,
                include_ligands=list(selected_ligands) if selected_ligands else None,
            )
        except Exception as exc:
            logger.warning("PLIP interaction heatmap skipped: %s", exc)

    ligands_dict = ligands_to_smiles_dict(config.get("ligands") or {})
    if selected_ligands and ligands_dict:
        ligands_dict = {k: v for k, v in ligands_dict.items() if k in selected_ligands}
    if ligands_dict and not docking_df.empty:
        generate_chemical_space_map(docking_df, ligands_dict, target_dir, affinity_column=primary_target)

    return target_dir


def parse_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate publication-quality docking figures.")
    parser.add_argument("--ligands", type=str, default="", help="Comma-separated ligand names to include")
    parser.add_argument("--config", type=str, default=None, help="Path to station config.yaml")
    parser.add_argument("--output-dir", type=str, default=None, help="Output directory for figures")
    return parser.parse_args()


def main() -> None:
    args = parse_arguments()
    selected = parse_ligand_selection(args.ligands)
    output_dir = generate_publication_figures(
        config_path=args.config,
        output_dir=args.output_dir,
        selected_ligands=selected,
    )
    logger.info("Publication figures saved to %s", output_dir)


if __name__ == "__main__":
    main()
