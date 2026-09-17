"""PLIP interaction cards and shared pocket residue highlights."""

from __future__ import annotations

import glob

import pandas as pd
import streamlit as st

from docking_pro.export.report_export import build_export_dataframe
from docking_pro.paths import rel
from docking_pro.pipeline.analysis import match_plip_rows, run_plip_analysis
from docking_pro.pipeline.plip_contact_types import (
    STACK_TYPES,
    TYPE_LABELS,
    classify_plip_row,
    display_residue_label,
    looks_like_6wv3_vkor_fusion,
)
from docking_pro.pipeline.receptor_paths import resolve_protonated_receptor
from docking_pro.shared.plip import (  # noqa: F401 — re-export for Streamlit / tests
    _scoped_plip_df,
    shared_pocket_residues,
)
from docking_pro.ui.session_keys import station_key


def _load_plip_df() -> pd.DataFrame:
    path = rel("results", "interaction_profile.csv")
    if not path.is_file():
        return pd.DataFrame()
    try:
        return pd.read_csv(path)
    except Exception:
        return pd.DataFrame()


def _docked_ligand_targets(
    view_scope: str = "all",
    selected_run_id: str | None = None,
) -> list[tuple[str, str]]:
    export_df = build_export_dataframe(view_scope=view_scope, selected_run_id=selected_run_id)
    if export_df.empty or "Ligand_ID" not in export_df.columns:
        return []
    if "Target" not in export_df.columns:
        return [(ligand_id, "") for ligand_id in sorted(export_df["Ligand_ID"].astype(str).unique())]
    pairs = (
        export_df[["Ligand_ID", "Target"]]
        .astype(str)
        .drop_duplicates()
        .sort_values(["Ligand_ID", "Target"])
    )
    return list(zip(pairs["Ligand_ID"], pairs["Target"], strict=False))


def _ligand_target_label(ligand_id: str, target: str) -> str:
    return f"{ligand_id} @ {target}" if target else ligand_id


def _plip_row_for_ligand(
    plip_df: pd.DataFrame,
    ligand_id: str,
    target: str | None,
    view_scope: str,
    selected_run_id: str | None,
) -> pd.Series | None:
    if plip_df.empty or "Ligand" not in plip_df.columns:
        return None
    scoped = _scoped_plip_df(plip_df, view_scope, selected_run_id)
    match = match_plip_rows(scoped, ligand_id, target or None)
    if match.empty:
        return None
    return match.iloc[-1]


def _contact_badges(row: pd.Series) -> None:
    assigned = classify_plip_row(row)
    identities = [(resn, resi) for (_chain, resi), (resn, _kind, _note) in assigned.items()]
    remap = looks_like_6wv3_vkor_fusion(str(row.get("Receptor", "")), identities)
    grouped: dict[str, list[str]] = {kind: [] for kind in STACK_TYPES}
    for (_chain, resi), (resn, kind, note) in assigned.items():
        label = display_residue_label(resn, resi, remap_6wv3=remap)
        if note and note not in {"hydrophobic", "hydrophobic aromatic", "PLIP pi-stack", "salt bridge", "halogen", "H-bond"}:
            grouped.setdefault(kind, []).append(f"{label} ({note})")
        else:
            grouped.setdefault(kind, []).append(label)

    badges = []
    for kind in STACK_TYPES:
        names = grouped.get(kind) or []
        if names:
            badges.append(f"**{TYPE_LABELS[kind]}** ({len(names)}): {', '.join(names)}")
    for extra_label, count_col, res_col in (
        ("Water", "Num_Water_Bridges", "Water_Bridge_Residues"),
        ("Metal", "Num_Metal", "Metal_Residues"),
    ):
        count = row.get(count_col, 0)
        if pd.notna(count) and int(count) > 0:
            badges.append(f"**{extra_label}** ({int(count)}): {row.get(res_col, 'None')}")
    if badges:
        for badge in badges:
            st.markdown(f"- {badge}")
    else:
        st.caption("No contacts detected.")


def render_plip_panel(
    view_scope: str = "all",
    selected_run_id: str | None = None,
    *,
    station_id: str | None = None,
) -> None:
    """Render PLIP interaction cards and shared pocket summary."""
    plip_df = _load_plip_df()
    ligand_targets = _docked_ligand_targets(view_scope, selected_run_id)
    if not ligand_targets:
        st.info("Run docking to populate interaction profiles.")
        return

    labels = [_ligand_target_label(ligand_id, target) for ligand_id, target in ligand_targets]
    selected_label = st.selectbox(
        "Ligand interaction card",
        labels,
        key=station_key(station_id, "plip_card_ligand"),
    )
    selected_index = labels.index(selected_label)
    selected_ligand, selected_target = ligand_targets[selected_index]
    row = _plip_row_for_ligand(
        plip_df,
        selected_ligand,
        selected_target or None,
        view_scope,
        selected_run_id,
    )

    if row is None:
        st.warning(
            f"PLIP not analyzed for **{selected_ligand}** yet. "
            "Enable PLIP on Tab 3 or use **Analyze missing PLIP interactions** above."
        )
        return

    status = str(row.get("PLIP_Status", "ok"))
    if status == "failed":
        st.error(f"PLIP failed: {row.get('PLIP_Error', 'unknown error')}")
        if st.button("Retry PLIP for this ligand", key=station_key(station_id, "plip_retry_btn")):
            receptor_name = str(row.get("Receptor", selected_target or "")).strip()
            receptor_pdb = resolve_protonated_receptor(receptor_name) if receptor_name else None
            pose_glob: list[str] = []
            if receptor_name:
                pose_glob = glob.glob(
                    str(rel("results", "docked_poses", receptor_name, f"{selected_ligand}_*_docked.pdbqt"))
                )
            if not pose_glob:
                pose_glob = glob.glob(str(rel("results", "docked_poses", "*", f"{selected_ligand}_*_docked.pdbqt")))
            if receptor_pdb and pose_glob:
                try:
                    run_plip_analysis(
                        str(receptor_pdb),
                        pose_glob[0],
                        target_display_name=receptor_name,
                        ligand_display_name=selected_ligand,
                    )
                except Exception as exc:
                    st.error(f"PLIP retry failed: {exc}")
                else:
                    st.success("PLIP retry completed.")
                    st.rerun()
            else:
                st.error("Could not locate receptor or docked pose for retry.")
    else:
        c1, c2, c3 = st.columns(3)
        c1.metric("Total contacts", str(row.get("Num_Total_Contacts", 0)))
        c2.metric("Interaction score", str(row.get("Interaction_Score", 0)))
        c3.metric("Poses analyzed", str(row.get("Poses_Analyzed", 1)))
        _contact_badges(row)
        consensus = row.get("Consensus_Contacts")
        if consensus and str(consensus).lower() not in {"none", "nan", ""}:
            st.caption(f"Consensus contacts (Pro multi-pose): {consensus}")

    if not plip_df.empty:
        shared = shared_pocket_residues(plip_df, view_scope=view_scope, selected_run_id=selected_run_id)
        if shared:
            st.markdown("**Shared pocket residues (top binders)**")
            st.write(", ".join(shared))
