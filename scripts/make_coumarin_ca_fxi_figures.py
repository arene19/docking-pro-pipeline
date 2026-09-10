#!/usr/bin/env python3
"""Verify ligand identity / CIP labels and write publication figures."""
from __future__ import annotations

import csv
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
import yaml
from rdkit import Chem
from rdkit.Chem import rdDepictor
from rdkit.Chem.Draw import rdMolDraw2D

ROOT = Path(__file__).resolve().parents[1]
STATION = ROOT / "workspaces" / "Coumarin_CA_FXI"
OUT = STATION / "results" / "figures"
TARGETS = ["CA_IX", "CA_XII", "FXIa", "FXIIa"]
LIGAND_ORDER = [
    "BENZ_R",
    "BENZ_S",
    "p_nitro_R",
    "p_nitro_S",
    "m_nitro_R",
    "m_nitro_S",
    "m_bromo_R",
    "m_bromo_S",
    "dimethoxy_23_R",
    "dimethoxy_23_S",
    "warfarin_R",
    "warfarin_S",
    "AZM_ref",
]
NAVY = "#3F5D7D"
SLATE = "#A5B8C4"
GOLD = "#C4A35A"
GREEN = "#2E7D4F"
RED = "#B23A3A"

SCAFFOLD_SMARTS = {
    # RDKit aromatizes the 4-olate pyrone (c1c([O-])c2ccccc2oc1=O).
    "4-hydroxycoumarin-olate": [
        "c1c([O-])c2ccccc2oc1=O",
        "[#8-]-[c]1[c](=O)[o][c]2[c][c][c][c][c]2[c]1",
        "O=C1Oc2ccccc2C([O-])=C1",
        "O=C1OC2=CC=CC=C2C([O-])=C1",
    ],
    "acetamide linker": ["CC(=O)N[C]"],
    "acetonyl linker (warfarin)": ["CC(=O)C[C]"],
    "unsubstituted phenyl": ["[C](-[c]1[cH][cH][cH][cH][cH]1)"],
    "para-nitrophenyl": ["[C](-[c]1[cH][cH][c]([N+](=O)[O-])[cH][cH]1)"],
    "meta-nitrophenyl": ["[C](-[c]1[cH][c]([N+](=O)[O-])[cH][cH][cH]1)"],
    "meta-bromophenyl": ["[C](-[c]1[cH][c](Br)[cH][cH][cH]1)"],
    "2,3-dimethoxyphenyl": ["[C](-[c]1[c](OC)[c](OC)[cH][cH][cH]1)"],
    "acetazolamide": ["CC(=O)Nc1nnc(s1)S(N)(=O)=O"],
}

EXPECTED_HITS = {
    "BENZ_R": {"4-hydroxycoumarin-olate", "acetamide linker", "unsubstituted phenyl"},
    "BENZ_S": {"4-hydroxycoumarin-olate", "acetamide linker", "unsubstituted phenyl"},
    "p_nitro_R": {"4-hydroxycoumarin-olate", "acetamide linker", "para-nitrophenyl"},
    "p_nitro_S": {"4-hydroxycoumarin-olate", "acetamide linker", "para-nitrophenyl"},
    "m_nitro_R": {"4-hydroxycoumarin-olate", "acetamide linker", "meta-nitrophenyl"},
    "m_nitro_S": {"4-hydroxycoumarin-olate", "acetamide linker", "meta-nitrophenyl"},
    "m_bromo_R": {"4-hydroxycoumarin-olate", "acetamide linker", "meta-bromophenyl"},
    "m_bromo_S": {"4-hydroxycoumarin-olate", "acetamide linker", "meta-bromophenyl"},
    "dimethoxy_23_R": {"4-hydroxycoumarin-olate", "acetamide linker", "2,3-dimethoxyphenyl"},
    "dimethoxy_23_S": {"4-hydroxycoumarin-olate", "acetamide linker", "2,3-dimethoxyphenyl"},
    "warfarin_R": {"4-hydroxycoumarin-olate", "acetonyl linker (warfarin)", "unsubstituted phenyl"},
    "warfarin_S": {"4-hydroxycoumarin-olate", "acetonyl linker (warfarin)", "unsubstituted phenyl"},
    "AZM_ref": {"acetazolamide"},
}

FORBIDDEN = {
    "BENZ_R": {"para-nitrophenyl", "meta-nitrophenyl", "meta-bromophenyl", "2,3-dimethoxyphenyl", "acetonyl linker (warfarin)"},
    "BENZ_S": {"para-nitrophenyl", "meta-nitrophenyl", "meta-bromophenyl", "2,3-dimethoxyphenyl", "acetonyl linker (warfarin)"},
    "p_nitro_R": {"meta-nitrophenyl", "meta-bromophenyl", "2,3-dimethoxyphenyl", "acetonyl linker (warfarin)"},
    "p_nitro_S": {"meta-nitrophenyl", "meta-bromophenyl", "2,3-dimethoxyphenyl", "acetonyl linker (warfarin)"},
    "m_nitro_R": {"para-nitrophenyl", "meta-bromophenyl", "2,3-dimethoxyphenyl", "acetonyl linker (warfarin)"},
    "m_nitro_S": {"para-nitrophenyl", "meta-bromophenyl", "2,3-dimethoxyphenyl", "acetonyl linker (warfarin)"},
    "m_bromo_R": {"para-nitrophenyl", "meta-nitrophenyl", "2,3-dimethoxyphenyl", "acetonyl linker (warfarin)"},
    "m_bromo_S": {"para-nitrophenyl", "meta-nitrophenyl", "2,3-dimethoxyphenyl", "acetonyl linker (warfarin)"},
    "dimethoxy_23_R": {"para-nitrophenyl", "meta-nitrophenyl", "meta-bromophenyl", "acetonyl linker (warfarin)"},
    "dimethoxy_23_S": {"para-nitrophenyl", "meta-nitrophenyl", "meta-bromophenyl", "acetonyl linker (warfarin)"},
    "warfarin_R": {"acetamide linker", "para-nitrophenyl", "meta-nitrophenyl", "meta-bromophenyl", "2,3-dimethoxyphenyl"},
    "warfarin_S": {"acetamide linker", "para-nitrophenyl", "meta-nitrophenyl", "meta-bromophenyl", "2,3-dimethoxyphenyl"},
    "AZM_ref": {"4-hydroxycoumarin-olate", "acetamide linker", "acetonyl linker (warfarin)"},
}


def _style() -> None:
    plt.rcParams.update(
        {
            "font.family": "sans-serif",
            "font.sans-serif": ["DejaVu Sans", "Arial", "Helvetica"],
            "font.size": 10,
            "axes.labelsize": 11,
            "axes.titlesize": 12,
            "axes.linewidth": 1.0,
            "figure.dpi": 300,
            "savefig.dpi": 300,
            "savefig.bbox": "tight",
            "savefig.facecolor": "white",
        }
    )
    sns.set_theme(style="ticks")


def load_ligands() -> dict[str, str]:
    with (STATION / "config.yaml").open() as fh:
        cfg = yaml.safe_load(fh)
    out = {}
    for name, entry in (cfg.get("ligands") or {}).items():
        if isinstance(entry, dict) and entry.get("smiles"):
            out[name] = str(entry["smiles"]).strip()
    return out


def cip_labels(mol: Chem.Mol) -> list[tuple[int, str]]:
    Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
    return [
        (idx, lab)
        for idx, lab in Chem.FindMolChiralCenters(
            mol, includeUnassigned=False, useLegacyImplementation=False
        )
        if lab in ("R", "S")
    ]


def name_stereo(name: str) -> str | None:
    if name.endswith("_R"):
        return "R"
    if name.endswith("_S"):
        return "S"
    return None


def verify(ligands: dict[str, str]) -> list[dict]:
    queries: dict[str, list] = {}
    for label, smarts_list in SCAFFOLD_SMARTS.items():
        parsed = []
        for smarts in smarts_list:
            q = Chem.MolFromSmarts(smarts)
            if q is None:
                raise ValueError(f"Bad SMARTS for {label}: {smarts}")
            parsed.append(q)
        queries[label] = parsed
    rows = []
    for name in LIGAND_ORDER:
        smiles = ligands[name]
        mol = Chem.MolFromSmiles(smiles)
        if mol is None:
            raise ValueError(f"{name}: SMILES did not parse")
        Chem.SanitizeMol(mol)
        hits = {
            label
            for label, qs in queries.items()
            if any(mol.HasSubstructMatch(q) for q in qs)
        }
        missing = sorted(EXPECTED_HITS[name] - hits)
        unexpected = sorted(hits & FORBIDDEN.get(name, set()))
        centers = cip_labels(mol)
        primary = centers[0][1] if centers else None
        expected = name_stereo(name)
        stereo_ok = expected is None or primary == expected
        structure_ok = not missing and not unexpected
        rows.append(
            {
                "ligand": name,
                "smiles": smiles,
                "named_stereo": expected or "achiral",
                "cip_primary": primary or "none",
                "cip_all": ",".join(f"{i}:{lab}" for i, lab in centers) or "none",
                "stereo_match": stereo_ok,
                "structure_match": structure_ok,
                "missing_features": ";".join(missing),
                "unexpected_features": ";".join(unexpected),
                "matched_features": ";".join(sorted(hits)),
                "inchikey": Chem.MolToInchiKey(mol),
            }
        )
    return rows


def write_verification(rows: list[dict]) -> Path:
    path = OUT / "ligand_identity_check.csv"
    with path.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    return path


def _draw_mol(mol: Chem.Mol, highlight: list[int] | None = None) -> object:
    try:
        rdDepictor.SetPreferCoordGen(True)
    except Exception:
        pass
    rdDepictor.Compute2DCoords(mol)
    drawer = rdMolDraw2D.MolDraw2DCairo(420, 320)
    opts = drawer.drawOptions()
    opts.clearBackground = True
    opts.bondLineWidth = 1.6
    opts.padding = 0.12
    highlight = highlight or []
    colors = {i: (0.75, 0.15, 0.15) for i in highlight}
    drawer.DrawMolecule(
        mol,
        highlightAtoms=highlight,
        highlightAtomColors=colors,
    )
    drawer.FinishDrawing()
    png = drawer.GetDrawingText()
    from io import BytesIO

    from PIL import Image

    return Image.open(BytesIO(png)).convert("RGB")


def fig_structures(rows: list[dict]) -> Path:
    images = []
    for rec in rows:
        mol = Chem.MolFromSmiles(rec["smiles"])
        Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
        centers = cip_labels(mol)
        images.append(_draw_mol(mol, highlight=[c[0] for c in centers]))

    path = OUT / "fig1_ligand_structures.png"
    fig, axes = plt.subplots(4, 4, figsize=(12.5, 12.0))
    axes = axes.ravel()
    for ax in axes:
        ax.axis("off")
    for ax, rec, img in zip(axes, rows, images):
        ax.imshow(img)
        ok = rec["stereo_match"] and rec["structure_match"]
        ax.set_title(
            f"{rec['ligand']}\nname {rec['named_stereo']} · CIP {rec['cip_primary']}",
            fontsize=9,
            color=GREEN if ok else RED,
            pad=4,
        )
        ax.axis("off")
    fig.suptitle(
        "Ligand structures used in the Coumarin CA / FXI screen\n"
        "Red atom = CIP stereocenter. Green title = name, substitution, and R/S match.",
        fontsize=12,
        y=0.995,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    fig.savefig(path)
    plt.close(fig)
    return path


def load_scores() -> pd.DataFrame:
    frames = []
    for target in TARGETS:
        csv_path = STATION / "results" / "docked_poses" / target / f"{target}_screening_results.csv"
        df = pd.read_csv(csv_path)
        frames.append(df)
    return pd.concat(frames, ignore_index=True)


def score_source_label(df: pd.DataFrame) -> str:
    if "run_id" not in df.columns:
        return "GNINA rescore"
    runs = sorted({str(v) for v in df["run_id"].dropna().astype(str) if str(v).strip()})
    fxiia = df.loc[df["target_name"] == "FXIIa", "run_id"] if "target_name" in df.columns else pd.Series(dtype=str)
    fxiia_runs = sorted({str(v) for v in fxiia.dropna().astype(str) if str(v).strip()})
    label = " + ".join(runs)
    if fxiia_runs:
        label += "  ·  FXIIa re-prepped with 6B77 IOD kept, CWV stripped"
    return label


def pivot_cnn(df: pd.DataFrame) -> pd.DataFrame:
    mat = df.pivot_table(index="ligand_name", columns="target_name", values="best_cnn_affinity")
    return mat.reindex(index=LIGAND_ORDER, columns=TARGETS)


def fig_heatmap(mat: pd.DataFrame, source: str) -> Path:
    fig, ax = plt.subplots(figsize=(6.4, 7.2))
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
        -0.02,
        f"Source: {source}. Rank within a column only; do not compare CA vs FXI raw scores.",
        ha="center",
        fontsize=8,
        color="#555555",
    )
    path = OUT / "fig2_cnn_affinity_heatmap.png"
    fig.savefig(path)
    plt.close(fig)
    return path


def fig_ranks(mat: pd.DataFrame) -> Path:
    fig, axes = plt.subplots(2, 2, figsize=(10.5, 8.4))
    for ax, target in zip(axes.ravel(), TARGETS):
        series = mat[target].sort_values(ascending=True)
        colors = []
        for name in series.index:
            if name.startswith("AZM"):
                colors.append(GREEN)
            elif name.startswith("warfarin"):
                colors.append(GOLD)
            elif name.endswith("_S"):
                colors.append(NAVY)
            else:
                colors.append(SLATE)
        ax.barh(series.index, series.values, color=colors, edgecolor="black", linewidth=0.4)
        ax.set_title(target, fontweight="semibold")
        ax.set_xlabel("CNN affinity")
        ax.set_xlim(4.2, 7.2)
        ax.axvline(mat.loc["warfarin_R", target], color=GOLD, linestyle="--", linewidth=0.9)
        sns.despine(ax=ax)
    fig.legend(
        handles=[
            plt.Rectangle((0, 0), 1, 1, facecolor=SLATE, edgecolor="black", label="R analogue"),
            plt.Rectangle((0, 0), 1, 1, facecolor=NAVY, edgecolor="black", label="S analogue"),
            plt.Rectangle((0, 0), 1, 1, facecolor=GOLD, edgecolor="black", label="warfarin"),
            plt.Rectangle((0, 0), 1, 1, facecolor=GREEN, edgecolor="black", label="AZM"),
        ],
        loc="upper center",
        ncol=4,
        frameon=False,
        bbox_to_anchor=(0.5, 1.02),
    )
    fig.suptitle("Ranked CNN affinity per target", fontweight="semibold", y=1.05)
    fig.tight_layout()
    path = OUT / "fig3_cnn_ranks_by_target.png"
    fig.savefig(path)
    plt.close(fig)
    return path


def fig_stereo(mat: pd.DataFrame) -> Path:
    pairs = ["BENZ", "p_nitro", "m_nitro", "m_bromo", "dimethoxy_23", "warfarin"]
    fig, axes = plt.subplots(2, 2, figsize=(10.5, 7.6), sharey=True)
    x = np.arange(len(pairs))
    width = 0.38
    for ax, target in zip(axes.ravel(), TARGETS):
        r_vals = [mat.loc[f"{p}_R", target] for p in pairs]
        s_vals = [mat.loc[f"{p}_S", target] for p in pairs]
        ax.bar(x - width / 2, r_vals, width, color=SLATE, edgecolor="black", linewidth=0.4, label="R")
        ax.bar(x + width / 2, s_vals, width, color=NAVY, edgecolor="black", linewidth=0.4, label="S")
        ax.set_xticks(x)
        ax.set_xticklabels(pairs, rotation=25, ha="right")
        ax.set_title(target, fontweight="semibold")
        ax.set_ylabel("CNN affinity")
        ax.set_ylim(4.2, 7.2)
        sns.despine(ax=ax)
        ax.legend(frameon=False, loc="upper right")
    fig.suptitle("R vs S CNN affinity (same scaffold)", fontweight="semibold")
    fig.tight_layout()
    path = OUT / "fig4_stereoselectivity.png"
    fig.savefig(path)
    plt.close(fig)
    return path


def fig_deltas(mat: pd.DataFrame) -> Path:
    pairs = ["BENZ", "p_nitro", "m_nitro", "m_bromo", "dimethoxy_23", "warfarin"]
    delta = pd.DataFrame(
        {t: [mat.loc[f"{p}_S", t] - mat.loc[f"{p}_R", t] for p in pairs] for t in TARGETS},
        index=pairs,
    )
    fig, ax = plt.subplots(figsize=(6.2, 4.4))
    sns.heatmap(
        delta,
        annot=True,
        fmt="+0.2f",
        cmap="RdBu",
        center=0,
        linewidths=0.5,
        linecolor="white",
        cbar_kws={"label": "CNN affinity (S − R)"},
        ax=ax,
    )
    ax.set_title("Stereochemical preference (positive = S better)", fontweight="semibold", pad=10)
    ax.set_xlabel("Target")
    ax.set_ylabel("Scaffold")
    path = OUT / "fig5_rs_delta.png"
    fig.savefig(path)
    plt.close(fig)
    return path


def fig_vs_warfarin(mat: pd.DataFrame) -> Path:
    rows = [n for n in LIGAND_ORDER if n != "AZM_ref" and not n.startswith("warfarin")]
    data = {}
    for t in TARGETS:
        vals = []
        for name in rows:
            ref = "warfarin_R" if name.endswith("_R") else "warfarin_S"
            vals.append(mat.loc[name, t] - mat.loc[ref, t])
        data[t] = vals
    data["AZM vs warfarin_R"] = None
    vs = pd.DataFrame(data, index=rows)
    vs = vs[TARGETS]
    azm = pd.DataFrame(
        {t: [mat.loc["AZM_ref", t] - mat.loc["warfarin_R", t]] for t in TARGETS},
        index=["AZM_ref"],
    )
    vs = pd.concat([vs, azm])
    fig, ax = plt.subplots(figsize=(6.4, 6.6))
    sns.heatmap(
        vs,
        annot=True,
        fmt="+0.2f",
        cmap="RdBu",
        center=0,
        linewidths=0.5,
        linecolor="white",
        cbar_kws={"label": "Δ CNN affinity vs same-enantiomer warfarin"},
        ax=ax,
    )
    ax.set_title("Analogue minus warfarin (AZM vs warfarin_R)", fontweight="semibold", pad=10)
    path = OUT / "fig6_vs_warfarin.png"
    fig.savefig(path)
    plt.close(fig)
    return path


def _ranks(series: pd.Series, *, ascending: bool) -> pd.Series:
    return series.rank(method="min", ascending=ascending).astype(int)


def fig_combined_rank_table(df: pd.DataFrame, source: str) -> Path:
    cnn = df.pivot_table(index="ligand_name", columns="target_name", values="best_cnn_affinity")
    vina = df.pivot_table(index="ligand_name", columns="target_name", values="best_affinity")
    pose = df.pivot_table(index="ligand_name", columns="target_name", values="best_cnn_score")
    cnn = cnn.reindex(index=LIGAND_ORDER, columns=TARGETS)
    vina = vina.reindex(index=LIGAND_ORDER, columns=TARGETS)
    pose = pose.reindex(index=LIGAND_ORDER, columns=TARGETS)
    cnn_rank = cnn.apply(lambda s: _ranks(s, ascending=False), axis=0)
    vina_rank = vina.apply(lambda s: _ranks(s, ascending=True), axis=0)

    headers = [
        "Ligand",
        "CA IX\nCNN rk · aff · pose",
        "CA IX\nVina rk · score",
        "CA XII\nCNN rk · aff · pose",
        "CA XII\nVina rk · score",
        "FXIa\nCNN rk · aff · pose",
        "FXIa\nVina rk · score",
        "FXIIa\nCNN rk · aff · pose",
        "FXIIa\nVina rk · score",
    ]
    cells = []
    row_kind = []
    for lig in LIGAND_ORDER:
        row = [lig]
        for t in TARGETS:
            cr, ca, cs = int(cnn_rank.loc[lig, t]), float(cnn.loc[lig, t]), float(pose.loc[lig, t])
            vr, va = int(vina_rank.loc[lig, t]), float(vina.loc[lig, t])
            row.append(f"#{cr}   {ca:.2f}   {cs:.2f}")
            row.append(f"#{vr}   {va:.2f}")
        cells.append(row)
        if lig.startswith("AZM"):
            row_kind.append("azm")
        elif lig.startswith("warfarin"):
            row_kind.append("warf")
        else:
            row_kind.append("analogue")

    export = pd.DataFrame(cells, columns=[h.replace("\n", " ") for h in headers])
    export.to_csv(OUT / "all_ranks_cnn_and_vina.csv", index=False)

    fig, ax = plt.subplots(figsize=(13.6, 6.8))
    ax.axis("off")
    ax.set_title(
        "Coumarin CA / FXI screen — all ligands, enzymes, and ranks",
        fontweight="semibold",
        pad=18,
        fontsize=13,
    )
    table = ax.table(cellText=cells, colLabels=headers, loc="center", cellLoc="center")
    table.auto_set_font_size(False)
    table.set_fontsize(8)
    table.scale(1.0, 1.55)
    table.auto_set_column_width(list(range(len(headers))))

    fill = {"azm": "#E8F5EC", "warf": "#F7F0DC", "analogue": "#FFFFFF"}
    alt = {"azm": "#DCEFE2", "warf": "#F3E8C8", "analogue": "#F4F6F8"}
    for (r, c), cell in table.get_celld().items():
        cell.set_edgecolor("#D0D0D0")
        cell.set_linewidth(0.4)
        if r == 0:
            cell.set_facecolor(NAVY)
            cell.get_text().set_color("white")
            cell.get_text().set_weight("bold")
            cell.set_height(0.12)
            continue
        kind = row_kind[r - 1]
        cell.set_facecolor(fill[kind] if r % 2 else alt[kind])
        if c == 0:
            cell.get_text().set_ha("left")
            cell.set_text_props(ha="left")
            cell.PAD = 0.04
            if kind == "azm":
                cell.get_text().set_color(GREEN)
                cell.get_text().set_weight("semibold")
            elif kind == "warf":
                cell.get_text().set_color("#8A6D1B")
                cell.get_text().set_weight("semibold")
        else:
            text = str(cells[r - 1][c])
            if text.startswith("#1 "):
                cell.get_text().set_weight("bold")
                cell.get_text().set_color(GREEN if c % 2 == 1 else NAVY)

    fig.text(
        0.5,
        0.02,
        "CNN rank: higher affinity is better (1 = best).  Vina rank: more negative kcal/mol is better.  "
        "Pose = CNN score 0–1.  Rank within one enzyme only — do not compare CA vs FXI raw scores.  "
        f"Source: {source}  ·  GNINA rescore",
        ha="center",
        fontsize=8,
        color="#555555",
    )
    fig.tight_layout(rect=(0, 0.05, 1, 0.96))
    path = OUT / "fig7_all_ranks_table.png"
    fig.savefig(path)
    plt.close(fig)
    return path


def write_ranking_summary(df: pd.DataFrame, mat: pd.DataFrame, source: str) -> Path:
    vina = df.pivot_table(index="ligand_name", columns="target_name", values="best_affinity")
    pose = df.pivot_table(index="ligand_name", columns="target_name", values="best_cnn_score")
    vina = vina.reindex(index=LIGAND_ORDER, columns=TARGETS)
    pose = pose.reindex(index=LIGAND_ORDER, columns=TARGETS)
    lines = [
        "Coumarin CA IX/XII and FXIa/FXIIa screen — ranking summary",
        f"Source: {source}",
        "Engine: GNINA cnn_scoring=rescore",
        "Metric: CNN affinity (higher better). Vina kcal/mol is secondary.",
        "Do not compare raw scores across CA vs FXI families.",
        "",
        "FXIIa receptor: custom 6B77 chain B with IOD kept and native CWV stripped.",
        "Native CWV redock must pass < 2.0 A before ranks are trusted.",
        "",
    ]
    for target in TARGETS:
        lines.append(target)
        ranked = mat[target].sort_values(ascending=False)
        for i, (name, aff) in enumerate(ranked.items(), start=1):
            lines.append(
                f"  {i:>2}  {name:<16} {aff:6.3f}   CNN={pose.loc[name, target]:.2f}  "
                f"Vina={vina.loc[name, target]:.2f}"
            )
        lines.append("")
    pairs = ["BENZ", "p_nitro", "m_nitro", "m_bromo", "dimethoxy_23", "warfarin"]
    lines.append("R vs S  (CNN affinity, S minus R; + = S better)")
    header = f"{'':16}" + "".join(f"{t:>8}" for t in TARGETS)
    lines.append(header)
    for pair in pairs:
        deltas = [mat.loc[f"{pair}_S", t] - mat.loc[f"{pair}_R", t] for t in TARGETS]
        lines.append(f"{pair:<16}" + "".join(f"{d:>+8.3f}" for d in deltas))
    path = OUT / "ranking_summary.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    run_dir = STATION / "runs" / "_latest_run_id"
    if run_dir.is_file():
        latest = (STATION / "runs" / run_dir.read_text(encoding="utf-8").strip())
        if latest.is_dir():
            (latest / "ranking_summary.txt").write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
    return path


def fig_check_table(rows: list[dict]) -> Path:
    fig, ax = plt.subplots(figsize=(10.8, 5.4))
    ax.axis("off")
    headers = ["Ligand", "Named", "CIP", "Stereo", "Scaffold / substitution"]
    cells = []
    colors = []
    for rec in rows:
        stereo = "match" if rec["stereo_match"] else "MISMATCH"
        struct = "match" if rec["structure_match"] else "MISMATCH"
        cells.append([rec["ligand"], rec["named_stereo"], rec["cip_primary"], stereo, struct])
        row_color = "#E8F5EC" if rec["stereo_match"] and rec["structure_match"] else "#FDECEA"
        colors.append([row_color] * 5)
    table = ax.table(cellText=cells, colLabels=headers, loc="center", cellLoc="center")
    table.auto_set_font_size(False)
    table.set_fontsize(9)
    table.scale(1.0, 1.45)
    for (r, c), cell in table.get_celld().items():
        cell.set_edgecolor("#D0D0D0")
        cell.set_linewidth(0.4)
        if r == 0:
            cell.set_facecolor(NAVY)
            cell.get_text().set_color("white")
            cell.get_text().set_weight("bold")
        else:
            cell.set_facecolor(colors[r - 1][c])
    ax.set_title("Name, CIP stereochemistry, and substitution check", fontweight="semibold", pad=16)
    path = OUT / "fig0_identity_check.png"
    fig.savefig(path)
    plt.close(fig)
    return path


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    _style()
    ligands = load_ligands()
    missing = [n for n in LIGAND_ORDER if n not in ligands]
    if missing:
        raise SystemExit(f"Config missing ligands: {missing}")
    rows = verify(ligands)
    write_verification(rows)
    scores = load_scores()
    mat = pivot_cnn(scores)
    if mat.isna().any().any():
        raise SystemExit(f"Missing scores:\n{mat}")
    source = score_source_label(scores)

    paths = [
        fig_check_table(rows),
        fig_structures(rows),
        fig_heatmap(mat, source),
        fig_ranks(mat),
        fig_stereo(mat),
        fig_deltas(mat),
        fig_vs_warfarin(mat),
        fig_combined_rank_table(scores, source),
    ]
    summary = write_ranking_summary(scores, mat, source)
    mismatches = [r["ligand"] for r in rows if not (r["stereo_match"] and r["structure_match"])]
    print("Wrote:")
    for p in paths:
        print(f"  {p}")
    print(f"  {summary}")
    print(f"Verification CSV: {OUT / 'ligand_identity_check.csv'}")
    if mismatches:
        print("MISMATCHES:", ", ".join(mismatches))
    else:
        print("All 13 ligands: substitution pattern and CIP R/S match the names.")


if __name__ == "__main__":
    main()
