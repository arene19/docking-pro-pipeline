"""Medchem / investor pack — landscape PDF + ZIP for slide decks.

Composes existing run artifacts (scores, methods context, redock sidecar,
publication/PLIP PNGs, optional RDKit 2D depictions). No new docking.
"""

from __future__ import annotations

import io
import re
import zipfile
from pathlib import Path
from typing import Any

import pandas as pd
from fpdf import FPDF
from fpdf.enums import XPos, YPos

from docking_pro.export.pose_marks import pose_mark_legend, pose_validity_glyph
from docking_pro.export.limitations import SCORE_DISCLAIMER, build_export_metadata
from docking_pro.export.methods_export import (
    NO_RUN_PREFIX,
    _configured_engine_text,
    _configured_search_sentence,
    _engine_clause,
    _resolve_context,
    _search_clause,
)
from docking_pro.export.pdf_export import _embed_figure, _pdf_safe
from docking_pro.export.report_export import build_export_dataframe, sort_export_dataframe
from docking_pro.paths import rel
from docking_pro.workflow.results_view import latest_run_id

TOP_N_DEFAULT = 10
TOP_N_MIN = 5
TOP_N_MAX = 20

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


def clamp_top_n(value: int | None) -> int:
    """Clamp top-N hits to the v1 product range (5–20)."""
    if value is None:
        return TOP_N_DEFAULT
    try:
        n = int(value)
    except (TypeError, ValueError):
        return TOP_N_DEFAULT
    return max(TOP_N_MIN, min(TOP_N_MAX, n))


def _safe_token(value: str, *, fallback: str = "item") -> str:
    text = _SAFE_NAME.sub("_", (value or "").strip()).strip("._-")
    return (text[:60] or fallback)


def _fmt_score(value: object) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return "n/a"
    try:
        return f"{float(value):.2f}"
    except (TypeError, ValueError):
        return "n/a"


def _resolve_run_id(view_scope: str, selected_run_id: str | None) -> str | None:
    scope = (view_scope or "all").strip().lower()
    if scope == "selected" and selected_run_id:
        return selected_run_id
    if scope == "latest":
        return latest_run_id()
    return selected_run_id or latest_run_id()


def _box_lines_for_targets(
    receptors: dict[str, Any],
    target_names: list[str],
    *,
    has_run: bool = True,
) -> list[str]:
    lines: list[str] = []
    names = target_names or list(receptors.keys())
    for name in names:
        info = receptors.get(name) if isinstance(receptors.get(name), dict) else {}
        if not info:
            continue
        center = info.get("force_center") or info.get("center") or info.get("box_center")
        size = info.get("force_size") or info.get("size") or info.get("box_size")
        native = info.get("native_ligand_resname")
        if isinstance(center, (list, tuple)) and len(center) == 3:
            size_txt = ""
            if isinstance(size, (list, tuple)) and len(size) == 3:
                size_txt = (
                    f", size [{float(size[0]):.1f}, {float(size[1]):.1f}, {float(size[2]):.1f}] A"
                )
            lines.append(
                f"{name}: box center "
                f"[{float(center[0]):.2f}, {float(center[1]):.2f}, {float(center[2]):.2f}]"
                f"{size_txt}"
            )
        elif native:
            lines.append(f"{name}: grid box auto from native ligand ({native})")
        elif info.get("box_center_x") is not None:
            lines.append(
                f"{name}: box center "
                f"[{info.get('box_center_x')}, {info.get('box_center_y')}, "
                f"{info.get('box_center_z')}]"
            )
    if not lines and names:
        # Without a run there is no "this run" to have a config, so the fallback
        # must not imply one -- the same no-run hole this function's caller fixes.
        lines.append(
            "Grid box: not recorded in this run's config (see Setup / methods export)."
            if has_run
            else "Grid box: none configured for these targets (see Setup / methods export)."
        )
    return lines


def _redock_lines_for_targets(target_names: list[str]) -> list[str]:
    try:
        from docking_pro.validation.receptor_validation import load_redocking_validation_sidecar
    except Exception:
        return []
    sidecar = load_redocking_validation_sidecar()
    if not sidecar:
        return []
    lines: list[str] = []
    names = target_names or list(sidecar.keys())
    for name in names:
        entry = sidecar.get(name)
        if not isinstance(entry, dict):
            continue
        rmsd = entry.get("rmsd_angstrom")
        status = entry.get("status") or "n/a"
        if rmsd is not None:
            try:
                rmsd_txt = f"{float(rmsd):.2f} A"
            except (TypeError, ValueError):
                rmsd_txt = str(rmsd)
            lines.append(f"Redock RMSD ({name}): {rmsd_txt} ({status})")
        elif status:
            lines.append(f"Redock ({name}): {status}" + (f" — {entry.get('detail')}" if entry.get("detail") else ""))
    return lines


def build_medchem_methods_block(
    config: dict[str, Any] | None = None,
    *,
    run_id: str | None = None,
    target_names: list[str] | None = None,
) -> str:
    """Short methods block for the pack (not the full manuscript limitations dump).

    With no run manifest to read, every clause switches to the configured voice
    (:data:`~docking_pro.export.methods_export.NO_RUN_PREFIX`). This block is
    pasted into medchem and investor decks, where "Molecular docking was
    performed" over an install that has docked nothing is the costliest sentence
    in the product; the past tense is earned by a manifest or it is not used.
    """
    ctx = _resolve_context(config, run_id)
    dock_params = ctx["docking_params"]
    receptors = ctx["receptors"]
    targets = target_names or list(ctx["receptor_names"] or [])
    has_run = bool(ctx.get("has_run"))

    mode = dock_params.get("docking_mode") or (ctx.get("workflow") or {}).get("docking_mode")

    parts: list[str] = []
    if has_run:
        # The run's own record of which engine produced the rows, not the
        # request re-gated against the licence that happens to be installed
        # when this pack is built. ``_resolve_context`` carries it; a caller
        # that dropped it would put this block back on the export-time licence.
        parts.append(_engine_clause(dock_params, ctx.get("scoring_engines_used")))
        search = _search_clause(dock_params)
        if search:
            parts.append(search.rstrip("."))
        if mode:
            parts.append(f"Docking mode: {mode}")
    else:
        parts.append(NO_RUN_PREFIX)
        engine_text = _configured_engine_text(dock_params)
        if engine_text:
            parts.append(engine_text)
        search_sentence = _configured_search_sentence(dock_params)
        if search_sentence:
            parts.append(search_sentence)
        if mode:
            parts.append(f"Configured docking mode: {mode}")

    box_lines = _box_lines_for_targets(receptors, targets, has_run=has_run)
    redock_lines = _redock_lines_for_targets(targets)

    body = " ".join(p if p.endswith(".") else f"{p}." for p in parts if p)
    bullets = box_lines + redock_lines
    if bullets:
        body = body + "\n" + "\n".join(f"- {line}" for line in bullets)
    body = body + "\n\n" + SCORE_DISCLAIMER
    body += (
        "\nThis pack is a communication aid for medchem / investor meetings — "
        "not clinical validation and not a substitute for crystal structures."
    )
    return body


def _try_rdkit_2d_png(smiles: str, out_path: Path) -> bool:
    """Best-effort 2D ligand depiction. Returns False if RDKit unavailable or SMILES invalid."""
    smiles = (smiles or "").strip()
    if not smiles:
        return False
    try:
        from rdkit import Chem
        from rdkit.Chem import Draw
    except Exception:
        return False
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return False
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        Draw.MolToFile(mol, str(out_path), size=(400, 300))
        return out_path.is_file()
    except Exception:
        return False


def collect_medchem_assets(
    df: pd.DataFrame,
    *,
    top_n: int = TOP_N_DEFAULT,
    view_scope: str = "all",
    work_dir: Path | None = None,
) -> list[tuple[str, Path]]:
    """Return ``(zip_relative_name, path)`` pairs for PNGs to embed / ship in the ZIP."""
    assets: list[tuple[str, Path]] = []
    seen: set[str] = set()
    scoped_targets = (
        set(df["Target"].astype(str)) if not df.empty and "Target" in df.columns else set()
    )

    plots_dir = rel("results", "plots")
    figures_dir = rel("figures")
    pub_dir = rel("figures", "publication")

    # Interaction heatmaps / affinity plots — prefer scoped targets; fall back to any on disk.
    heatmap_candidates = sorted(plots_dir.glob("*interaction_heatmap*.png")) if plots_dir.is_dir() else []
    for path in heatmap_candidates:
        target_guess = path.name.replace("_interaction_heatmap.png", "")
        if scoped_targets and target_guess not in scoped_targets:
            continue
        key = f"png/01_interaction_{_safe_token(target_guess)}.png"
        if key not in seen:
            assets.append((key, path))
            seen.add(key)

    if view_scope == "all" or not scoped_targets:
        for path in sorted(figures_dir.glob("*_affinities.png")) if figures_dir.is_dir() else []:
            target_guess = path.name[: -len("_affinities.png")]
            if scoped_targets and target_guess not in scoped_targets:
                continue
            key = f"png/02_affinity_{_safe_token(target_guess)}.png"
            if key not in seen:
                assets.append((key, path))
                seen.add(key)

    if pub_dir.is_dir():
        for path in sorted(pub_dir.glob("*.png")):
            key = f"png/03_publication_{_safe_token(path.stem)}.png"
            if key not in seen:
                assets.append((key, path))
                seen.add(key)

    # Optional RDKit 2D depictions for top hits missing 3D screenshots.
    if work_dir is not None and not df.empty:
        top = sort_export_dataframe(df).head(top_n)
        for idx, (_, row) in enumerate(top.iterrows(), start=1):
            smiles = str(row.get("SMILES") or "").strip()
            ligand = str(row.get("Ligand_ID") or f"ligand_{idx}")
            if not smiles:
                continue
            out = work_dir / f"ligand_{idx:02d}_{_safe_token(ligand)}.png"
            if _try_rdkit_2d_png(smiles, out):
                key = f"png/04_ligand_{idx:02d}_{_safe_token(ligand)}.png"
                if key not in seen:
                    assets.append((key, out))
                    seen.add(key)

    return assets


def _engine_label(config: dict[str, Any] | None, run_id: str | None) -> str:
    """The cover's engine, from the same record the methods block names it from.

    ``build_medchem_methods_block`` words the engine with ``_engine_clause`` over
    ``ctx["scoring_engines_used"]``, the engine(s) the run's own rows say produced
    them. This cover used to read the *request* (``docking_params.scoring_engine``)
    instead, so a run that asked for GNINA and recorded Vina put "GNINA" on the
    cover and "AutoDock Vina" on the methods page, and a covalent run (request
    ``vina``, rows ``vina_covalent``) had its method left off the cover. A run
    that recorded nothing (no manifest, or one older than the key) keeps the
    configured engine, as before.
    """
    ctx = _resolve_context(config, run_id)
    recorded = [engine for engine in (ctx.get("scoring_engines_used") or []) if engine]
    if len(recorded) > 1:
        return f"Multiple scoring functions ({', '.join(sorted(recorded))})"
    engine = str(
        recorded[0] if recorded else ((ctx["docking_params"] or {}).get("scoring_engine") or "vina")
    ).lower()
    if engine == "gnina":
        return "GNINA"
    if engine == "vina":
        return "AutoDock Vina"
    if engine == "vina_covalent":
        return "AutoDock Vina (covalent)"
    return engine.upper()


def _docking_mode_label(config: dict[str, Any] | None, run_id: str | None) -> str | None:
    ctx = _resolve_context(config, run_id)
    mode = (ctx["docking_params"] or {}).get("docking_mode") or (ctx.get("workflow") or {}).get(
        "docking_mode"
    )
    return str(mode) if mode else None


class _LandscapePackPDF(FPDF):
    pass


def build_medchem_pack_pdf(
    project_name: str | None = None,
    *,
    view_scope: str = "all",
    selected_run_id: str | None = None,
    timezone_name: str | None = None,
    top_n: int | None = None,
    config: dict[str, Any] | None = None,
    work_dir: Path | None = None,
) -> bytes:
    """Build a landscape, slide-friendly medchem pack PDF."""
    n = clamp_top_n(top_n)
    project = project_name or "Arene Docking"
    run_id = _resolve_run_id(view_scope, selected_run_id)
    df = build_export_dataframe(view_scope=view_scope, selected_run_id=selected_run_id)
    sorted_df = sort_export_dataframe(df)
    top = sorted_df.head(n)
    targets = (
        sorted({str(t) for t in top["Target"].astype(str).tolist()})
        if not top.empty and "Target" in top.columns
        else []
    )
    metadata = build_export_metadata(run_id=run_id, timezone_name=timezone_name)
    methods = build_medchem_methods_block(config, run_id=run_id, target_names=targets)
    assets = collect_medchem_assets(
        df, top_n=n, view_scope=view_scope, work_dir=work_dir
    )
    interaction_assets = [a for a in assets if a[0].startswith("png/01_")]
    pose_assets = [a for a in assets if a[0].startswith("png/02_") or a[0].startswith("png/03_")]
    ligand_assets = [a for a in assets if a[0].startswith("png/04_")]

    pdf = _LandscapePackPDF(orientation="L", format="A4")
    pdf.set_auto_page_break(auto=True, margin=12)

    # --- Cover ---
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 20)
    pdf.cell(0, 12, _pdf_safe("Arene Docking - Medchem pack"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 11)
    pdf.cell(0, 7, _pdf_safe(f"Station / project: {project}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.cell(0, 7, _pdf_safe(f"Run ID: {metadata['run_id']}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.cell(
        0,
        7,
        _pdf_safe(f"Target(s): {', '.join(targets) if targets else 'n/a'}"),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.cell(0, 7, _pdf_safe(f"Date: {metadata['generated_at']}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.cell(
        0,
        7,
        _pdf_safe(f"Engine: {_engine_label(config, run_id)}"),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    mode = _docking_mode_label(config, run_id)
    if mode:
        pdf.cell(0, 7, _pdf_safe(f"Docking mode: {mode}"), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(4)
    pdf.set_font("Helvetica", "I", 9)
    pdf.multi_cell(
        pdf.epw,
        5,
        _pdf_safe(
            "Slide-friendly summary of top poses for tomorrow's medchem / investor meeting. "
            "Not clinical validation."
        ),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )

    # --- Methods ---
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 9, "Methods (brief)", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 9)
    for line in methods.splitlines():
        safe = _pdf_safe(line)
        if not safe.strip():
            pdf.ln(3)
            continue
        pdf.multi_cell(pdf.epw, 4.5, safe, new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    # --- Top hits ---
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 9, f"Top {n} hits", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "I", 8)
    pdf.multi_cell(
        pdf.epw,
        4,
        _pdf_safe("Docking scores are ranking proxies, not calibrated Kd/IC50."),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    # limitations.py promises a failing pose is marked on EVERY surface that renders
    # it. This pack rendered a clashing pose as hit #1 with nothing to say so, and a
    # deck is exactly where that misleads hardest.
    if any(pose_validity_glyph(row) for _, row in top.iterrows()):
        pdf.multi_cell(
            pdf.epw,
            4,
            _pdf_safe(pose_mark_legend()),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
    pdf.ln(1)

    has_cnn = "CNN_Affinity_pK" in top.columns and top["CNN_Affinity_pK"].notna().any()
    headers = ["#", "Ligand", "Affinity", "Target"]
    widths = [12.0, 90.0, 40.0, 90.0]
    if has_cnn:
        headers = ["#", "Ligand", "Affinity", "CNN aff.", "Target"]
        widths = [12.0, 70.0, 32.0, 32.0, 98.0]

    pdf.set_font("Helvetica", "B", 8)
    for header, width in zip(headers, widths):
        pdf.cell(width, 6, header, border=1)
    pdf.ln()
    pdf.set_font("Helvetica", "", 8)
    if top.empty:
        pdf.cell(0, 6, "No docking rows in this Results scope.", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    else:
        for i, (_, row) in enumerate(top.iterrows(), start=1):
            if pdf.will_page_break(6):
                pdf.add_page()
                pdf.set_font("Helvetica", "B", 8)
                for header, width in zip(headers, widths):
                    pdf.cell(width, 6, header, border=1)
                pdf.ln()
                pdf.set_font("Helvetica", "", 8)
            cells = [
                str(i),
                f'{str(row.get("Ligand_ID", ""))[:40]}{pose_validity_glyph(row)}',
                _fmt_score(row.get("Docking_Score_kcal_mol")),
            ]
            if has_cnn:
                cells.append(_fmt_score(row.get("CNN_Affinity_pK")))
            cells.append(str(row.get("Target", ""))[:40])
            for text, width in zip(cells, widths):
                pdf.cell(width, 6, _pdf_safe(text), border=1)
            pdf.ln()

    # --- 2D interaction maps ---
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 9, "2D interaction maps", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    if interaction_assets:
        for zip_name, path in interaction_assets[:4]:
            title = Path(zip_name).stem.replace("_", " ")
            _embed_figure(pdf, path, title[:60], max_width=min(220.0, pdf.epw))
    else:
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(
            pdf.epw,
            5,
            _pdf_safe(
                "No PLIP interaction heatmap found for this station. "
                "Enable PLIP on the next run (Pro+) to include 2D contact maps here. "
                "The rest of this pack is still valid."
            ),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )

    # --- Pose / ligand visuals ---
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 9, "Top pose / ligand visuals", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    visual_assets = pose_assets[:3] + ligand_assets[: min(6, n)]
    if visual_assets:
        for zip_name, path in visual_assets:
            title = Path(zip_name).stem.replace("_", " ")
            _embed_figure(pdf, path, title[:60], max_width=min(160.0, pdf.epw * 0.55))
    else:
        pdf.set_font("Helvetica", "", 10)
        pdf.multi_cell(
            pdf.epw,
            5,
            _pdf_safe(
                "No publication or pose preview PNGs available yet. "
                "Generate publication figures on Results, or ensure ligands have SMILES "
                "for 2D depictions. ChimeraX is not required for this pack."
            ),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )

    # --- Appendix ---
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 14)
    pdf.cell(0, 9, "Appendix", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "", 10)
    pdf.multi_cell(
        pdf.epw,
        5,
        _pdf_safe(
            "Full screening tables (CSV / Excel / detailed PDF report) and methods.txt "
            "live under Results → Export. This pack intentionally keeps only top hits "
            "for slide decks.\n\n"
            "Distinct from: Benchmark / enrichment (AUC/EF), Benchling / ELN push, "
            "and the Pro first-run guided flow."
        ),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )

    raw = pdf.output()
    return bytes(raw) if isinstance(raw, (bytes, bytearray)) else bytes(raw)


def build_medchem_pack_zip(
    project_name: str | None = None,
    *,
    view_scope: str = "all",
    selected_run_id: str | None = None,
    timezone_name: str | None = None,
    top_n: int | None = None,
    config: dict[str, Any] | None = None,
    pdf_filename: str = "medchem_pack.pdf",
) -> bytes:
    """ZIP containing the landscape PDF plus individual PNGs for PowerPoint insertion."""
    import tempfile

    n = clamp_top_n(top_n)
    with tempfile.TemporaryDirectory(prefix="medchem_pack_") as tmp:
        work = Path(tmp)
        pdf_bytes = build_medchem_pack_pdf(
            project_name,
            view_scope=view_scope,
            selected_run_id=selected_run_id,
            timezone_name=timezone_name,
            top_n=n,
            config=config,
            work_dir=work / "rdkit",
        )
        df = build_export_dataframe(view_scope=view_scope, selected_run_id=selected_run_id)
        assets = collect_medchem_assets(
            df, top_n=n, view_scope=view_scope, work_dir=work / "rdkit"
        )

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(pdf_filename, pdf_bytes)
            readme = (
                "Arene Docking — Medchem pack\n"
                "============================\n"
                f"PDF: {pdf_filename}\n"
                "png/: individual figures for PowerPoint / Google Slides.\n"
                "Scores are docking ranking proxies, not calibrated affinities.\n"
                "Not clinical validation. Distinct from Benchmark enrichment and ELN push.\n"
            )
            zf.writestr("README.txt", readme)
            for zip_name, path in assets:
                if path.is_file():
                    zf.write(path, arcname=zip_name)
        return buf.getvalue()


def export_medchem_pack_pdf_bytes(project_name: str | None = None, **kwargs: Any) -> bytes:
    # Same leading positional ``project_name`` as the builder: the API routes
    # pass the project positionally, and a ``**kwargs``-only wrapper made every
    # call raise TypeError (HTTP 500).
    return build_medchem_pack_pdf(project_name, **kwargs)


def export_medchem_pack_zip_bytes(project_name: str | None = None, **kwargs: Any) -> bytes:
    return build_medchem_pack_zip(project_name, **kwargs)
