"""PDB structural quality (resolution / R-free / experimental method) display
for the Setup and Results tabs — Task 1, PDB structural quality gate.

Reads only the ``results/pdb_quality.json`` sidecar (via
:mod:`docking_pro.pipeline.pdb_quality`), which is populated by
``download_pdb()`` the first time a structure is fetched. Purely
informational — never blocks docking, matches the pattern established by
``receptor_prep_badge.py`` for the Meeko/ADFR/OpenBabel prep-tool badges.
"""

from __future__ import annotations

from typing import Any

import streamlit as st

from docking_pro.pipeline.pdb_quality import (
    RESOLUTION_WARNING_THRESHOLD_ANGSTROM,
    PdbQualityMetadata,
    ensure_pdb_quality_cached,
    get_cached_pdb_quality,
)
from docking_pro.pipeline.protein_prep import download_pdb


def _format_metadata(metadata: PdbQualityMetadata) -> str:
    method = metadata.experimental_method or "unknown method"
    if metadata.resolution_angstrom is not None:
        text = f"Resolution: {metadata.resolution_angstrom:.2f} Å ({method})"
        if metadata.r_free is not None:
            text += f" · R-free {metadata.r_free:.3f}"
        return text
    return f"Resolution: n/a ({method})"


def render_pdb_quality_setup_info(
    pdb_id: str,
    *,
    custom_pdb: bool = False,
    key_prefix: str = "",
) -> None:
    """Render structural quality info for one target's PDB id on the Setup tab.

    If the structure hasn't been downloaded/parsed yet, shows a button to
    fetch it (a real RCSB download) rather than triggering that automatically
    on every rerun. No-ops for custom uploaded receptors, which have no RCSB
    header to parse.
    """
    if custom_pdb:
        st.caption("Custom uploaded receptor — no RCSB resolution/R-free metadata available.")
        return

    pdb_id = (pdb_id or "").strip().upper()
    if not pdb_id:
        return

    metadata = get_cached_pdb_quality(pdb_id)
    if metadata is None:
        from docking_pro.paths import rel

        raw_pdb = rel("proteins", "raw", f"{pdb_id}.pdb")
        if raw_pdb.is_file():
            metadata = ensure_pdb_quality_cached(pdb_id, raw_pdb)
        else:
            if st.button(
                f"Check structure quality for {pdb_id}",
                key=f"{key_prefix}pdb_quality_fetch_{pdb_id}",
            ):
                try:
                    downloaded = download_pdb(pdb_id)
                except Exception as exc:
                    st.error(f"Could not fetch {pdb_id}: {exc}")
                    return
                metadata = ensure_pdb_quality_cached(pdb_id, downloaded)
            else:
                st.caption(
                    f"Structure quality (resolution/R-free) for {pdb_id} not yet checked."
                )
                return

    if metadata is None:
        return

    if metadata.is_ensemble_method:
        st.info(
            f"{_format_metadata(metadata)} — this is a solution-state conformational "
            "ensemble, not a single static structure. Docking uses one model from the "
            "ensemble; treat scores as representing one plausible conformation, not "
            "the only one."
        )
    elif metadata.resolution_is_coarse:
        st.warning(
            f"{_format_metadata(metadata)} — resolution is coarser than "
            f"{RESOLUTION_WARNING_THRESHOLD_ANGSTROM:.1f} Å. Binding-site atom positions "
            "(especially side chains and waters) may be less precise; consider an "
            "alternative PDB entry for this target, or treat docking scores as lower "
            "confidence."
        )
    elif metadata.resolution_angstrom is not None:
        st.caption(f"✅ {_format_metadata(metadata)}")
    else:
        st.caption(_format_metadata(metadata))


def render_pdb_quality_badges(
    receptors: dict[str, dict[str, Any]] | None,
    *,
    title: str | None = "Structural quality (resolution / R-free)",
) -> None:
    """Render a terse per-target PDB quality badge line for the Results tab.

    ``receptors`` is the station's target registry (target_name -> receptor
    info dict with a ``pdb_id`` field), so this can resolve each target's
    structure even though the underlying sidecar is keyed by PDB id (shared
    across targets that reference the same entry). No-ops silently when there
    is nothing cached yet, so old workspaces never see a crash or empty panel.
    """
    if not receptors:
        return

    rows: list[str] = []
    for target_name in sorted(receptors):
        info = receptors.get(target_name) or {}
        if not isinstance(info, dict) or info.get("custom_pdb_path"):
            continue
        pdb_id = str(info.get("pdb_id", "")).strip().upper()
        if not pdb_id:
            continue
        metadata = get_cached_pdb_quality(pdb_id)
        if metadata is None:
            continue

        if metadata.is_ensemble_method:
            icon = "⚪"
        elif metadata.resolution_is_coarse:
            icon = "🟡"
        elif metadata.resolution_angstrom is not None:
            icon = "🟢"
        else:
            icon = "⚪"
        rows.append(f"{icon} **{target_name}** ({pdb_id}) — {_format_metadata(metadata)}")

    if not rows:
        return

    if title:
        st.markdown(f"**{title}**")
    for row in rows:
        st.caption(row)
