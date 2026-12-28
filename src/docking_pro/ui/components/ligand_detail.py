"""Ligand detail drawer for the Results tab."""

from __future__ import annotations

import glob
from pathlib import Path

import pandas as pd
import streamlit as st

from docking_pro.export.report_export import binder_band_value, plip_cell_text
from docking_pro.paths import rel
from docking_pro.ui.session_keys import station_key


def _find_pose_file(ligand_id: str, target: str | None = None) -> Path | None:
    pattern = rel("results", "docked_poses", "*", f"{glob.escape(str(ligand_id))}_*_docked.pdbqt")
    matches = sorted(glob.glob(str(pattern)))
    # Exact pose names only: the glob is a prefix match ("foo_*" also finds foo_bar's poses).
    matches = [m for m in matches if Path(m).name == f"{ligand_id}_{Path(m).parent.name}_docked.pdbqt"]
    if target:
        for match in matches:
            if Path(match).parent.name == target:
                return Path(match)
    return Path(matches[0]) if matches else None


def _ligand_target_options(df: pd.DataFrame) -> list[tuple[str, str]]:
    if "Target" not in df.columns:
        return [(ligand_id, "") for ligand_id in sorted(df["Ligand_ID"].astype(str).unique())]
    pairs = df[["Ligand_ID", "Target"]].astype(str).drop_duplicates().sort_values(["Ligand_ID", "Target"])
    return list(zip(pairs["Ligand_ID"], pairs["Target"], strict=False))


def _ligand_target_label(ligand_id: str, target: str) -> str:
    return f"{ligand_id} @ {target}" if target else ligand_id


def _row_for_ligand_target(df: pd.DataFrame, ligand_id: str, target: str) -> pd.Series:
    """Return the export row for a ligand, scoped to target when duplicates exist."""
    mask = df["Ligand_ID"].astype(str) == ligand_id
    if target:
        mask &= df["Target"].astype(str) == target
    return df[mask].iloc[0]


def render_ligand_detail_drawer(df: pd.DataFrame, *, station_id: str | None = None) -> None:
    """Show expandable detail for a selected ligand row."""
    if df.empty:
        return

    options = _ligand_target_options(df)
    labels = [_ligand_target_label(ligand_id, target) for ligand_id, target in options]
    selected_label = st.selectbox("Ligand detail", labels, key=station_key(station_id, "ligand_detail_select"))
    selected_index = labels.index(selected_label)
    selected_ligand, selected_target = options[selected_index]
    row = _row_for_ligand_target(df, selected_ligand, selected_target)

    with st.container(border=True):
        st.markdown(f"### {_ligand_target_label(selected_ligand, selected_target)}")
        c1, c2, c3 = st.columns(3)
        c1.metric("Docking score", f"{row.get('Docking_Score_kcal_mol', 'n/a')}")
        c2.metric("Binder strength", binder_band_value(row))
        c3.metric("Interaction score", str(row.get("Interaction_Score", "n/a")))
        st.write(f"**Target:** {row.get('Target', '')}")
        st.write(f"**SMILES:** `{row.get('SMILES', '')}`")
        # Falls back to PLIP_Status, not to "None": on a row nothing profiled --
        # the shipped default -- "None" read as "we looked and found no
        # contacts". The status says which absence it is.
        plip_readout = (
            plip_cell_text(row.get("Key_Interactions_PLIP"))
            or plip_cell_text(row.get("PLIP_Status"))
            or "not recorded"
        )
        st.write(f"**PLIP:** {plip_readout}")
        st.write(
            f"**ADMET:** MW={row.get('MW')} LogP={row.get('LogP')} QED={row.get('QED')} "
            f"Lipinski={row.get('Lipinski_Pass')}"
        )

        pose_path = _find_pose_file(selected_ligand, str(row.get("Target", "")) or None)
        if pose_path and pose_path.is_file():
            from docking_pro.ui.components.structure_viewer import _count_pdbqt_models

            pose_count = _count_pdbqt_models(pose_path)
            st.caption(f"Docked pose file contains {pose_count} ranked pose(s). Use the Structures tab to preview each MODEL.")
            st.download_button(
                "Download best pose (PDBQT)",
                data=pose_path.read_bytes(),
                file_name=pose_path.name,
                mime="chemical/x-pdbqt",
                key=station_key(station_id, f"download_pose_{selected_ligand}_{selected_target}"),
            )
        st.session_state.last_ligand_id = selected_ligand
        if selected_target:
            st.session_state.last_target = selected_target
