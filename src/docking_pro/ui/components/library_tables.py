"""Receptor and ligand library table editors."""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

from docking_pro.chemistry.warhead_presets import WARHEAD_CHOICES
from docking_pro.licensing.tier import pro_feature_label
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.pipeline.config_utils import MasterConfigSaveBlockedError, save_library_config
from docking_pro.paths import UnsafePathError, is_safe_path_component, rel
from docking_pro.ui.components.help_text import HELP
from docking_pro.ui.session_keys import station_key


def _float_or_default(value: Any, default: float) -> float:
    """Coerce table cell values; Streamlit data_editor may leave numeric cells as None."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _cell_str(value: Any) -> str:
    """Normalize data_editor cells; None/NaN must not become the literal string 'None'."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    text = str(value).strip()
    if text.lower() in {"", "none", "nan"}:
        return ""
    return text


def _sanitize_receptor_registry(receptors: dict[str, Any] | None) -> dict[str, Any]:
    """Drop corrupted placeholder keys saved before None-coercion fixes."""
    clean: dict[str, Any] = {}
    for name, info in (receptors or {}).items():
        if not _cell_str(name):
            continue
        if isinstance(info, dict):
            clean[name] = info
    return clean


def _covalent_docking_enabled() -> bool:
    return get_tier_manager().is_feature_enabled(Feature.COVALENT_DOCKING)


def _receptor_table_columns() -> list[str]:
    columns = [
        "Active",
        "Target Name",
        "PDB ID",
        "Chain",
        "Native Ligand Res",
        "Padding (Å)",
        "Flexible Residues",
    ]
    if _covalent_docking_enabled():
        columns.append("Covalent Residue")
    columns.append("Ensemble")
    return columns


def master_to_receptor_df(receptors: dict[str, Any]) -> pd.DataFrame:
    rows = []
    for name, info in _sanitize_receptor_registry(receptors).items():
        row = {
            "Active": info.get("active", True),
            "Target Name": name,
            "PDB ID": _cell_str(info.get("pdb_id")),
            "Chain": _cell_str(info.get("chain")) or "A",
            "Native Ligand Res": _cell_str(info.get("native_ligand_resname")),
            "Padding (Å)": _float_or_default(info.get("padding"), 6.0),
            "Flexible Residues": ", ".join(info.get("flexible_residues", [])),
            "Ensemble": bool(info.get("ensemble_enabled", False)),
        }
        if _covalent_docking_enabled():
            row["Covalent Residue"] = _cell_str(info.get("covalent_residue"))
        rows.append(row)
    columns = _receptor_table_columns()
    return pd.DataFrame(rows) if rows else pd.DataFrame(columns=columns)


def receptor_df_to_master(
    df: pd.DataFrame,
    previous: dict[str, Any] | None = None,
    *,
    original_df: pd.DataFrame | None = None,
) -> dict[str, Any]:
    """Convert table rows to receptor config, preserving hidden YAML fields."""
    previous = previous or {}
    orig_names: list[str] = []
    if original_df is not None and not original_df.empty:
        orig_names = [
            str(row.get("Target Name", "")).strip()
            for _, row in original_df.iterrows()
        ]
    hidden_keys = (
        "force_center",
        "force_size",
        "base_pdb_id",
        "custom_pdb_path",
        "chain_mode",
        "chains",
        "key_residues",
        "selected_pocket",
        "pocket_method",
        "detected_pockets",
        "covalent_residue_type",
        "ensemble_enabled",
        "ensemble_members",
    )
    receptors: dict[str, Any] = {}
    for row_idx, (_, row) in enumerate(df.iterrows()):
        name = _cell_str(row.get("Target Name"))
        if not name:
            continue
        flex_raw = _cell_str(row.get("Flexible Residues"))
        flex_list = [t.strip() for t in flex_raw.split(",") if t.strip()] if flex_raw else []
        if name in previous:
            entry = dict(previous[name])
            source_name = name
        elif row_idx < len(orig_names):
            source_name = orig_names[row_idx]
            entry = dict(previous.get(source_name, {}))
        else:
            source_name = None
            entry = {}
        entry.update(
            {
                "active": bool(row.get("Active", True)),
                "pdb_id": _cell_str(row.get("PDB ID")),
                "chain": _cell_str(row.get("Chain")) or "A",
                "native_ligand_resname": _cell_str(row.get("Native Ligand Res")),
                "padding": _float_or_default(row.get("Padding (Å)"), 6.0),
                "flexible_residues": flex_list,
                "ensemble_enabled": bool(row.get("Ensemble", False)),
            }
        )
        if _covalent_docking_enabled():
            entry["covalent_residue"] = _cell_str(row.get("Covalent Residue"))
        elif "covalent_residue" not in entry:
            entry["covalent_residue"] = ""
        if source_name:
            for key in hidden_keys:
                if key in previous.get(source_name, {}):
                    entry[key] = previous[source_name][key]
        receptors[name] = entry
    return receptors


def _ligand_table_columns() -> list[str]:
    columns = ["Active", "Ligand Name", "SMILES"]
    if _covalent_docking_enabled():
        columns.append("Warhead")
    return columns


def master_to_ligand_df(ligands: dict[str, Any]) -> pd.DataFrame:
    rows = []
    for name, entry in (ligands or {}).items():
        smiles = entry.get("smiles", entry) if isinstance(entry, dict) else entry
        active = entry.get("active", True) if isinstance(entry, dict) else True
        row = {
            "Active": active,
            "Ligand Name": name,
            "SMILES": smiles or "",
        }
        if _covalent_docking_enabled():
            row["Warhead"] = _cell_str(entry.get("warhead", "")) if isinstance(entry, dict) else ""
        rows.append(row)
    columns = _ligand_table_columns()
    return pd.DataFrame(rows) if rows else pd.DataFrame(columns=columns)


def ligand_df_to_master(df: pd.DataFrame) -> dict[str, Any]:
    ligands: dict[str, Any] = {}
    for _, row in df.iterrows():
        name = _cell_str(row.get("Ligand Name"))
        smiles = _cell_str(row.get("SMILES"))
        if not name or not smiles:
            continue
        ligand_entry: dict[str, Any] = {
            "active": bool(row.get("Active", True)),
            "smiles": smiles,
        }
        if _covalent_docking_enabled():
            warhead_val = str(row.get("Warhead", "")).strip().lower()
            if warhead_val:
                ligand_entry["warhead"] = warhead_val
        ligands[name] = ligand_entry
    return ligands


def render_receptor_library_editor(
    master: dict[str, Any],
    *,
    station_id: str | None = None,
) -> dict[str, Any]:
    st.subheader("Target protein registry")
    st.caption(
        "Edit the table below, then click **Apply table changes**. "
        "Sidebar controls no longer interrupt table edits."
    )
    with st.expander("Protein chain selection — single vs A + B", expanded=False):
        st.markdown(
            "Most targets use **one chain** (column **Chain** = `A`). Use **multiple chains** when "
            "the binding site sits at a protein–protein interface or needs two subunits together."
        )
        st.markdown(
            "**How to dock with A and B:** open **Grid box override** below → choose your target → "
            "**Advanced receptor fields** → **Chain selection: Multiple chains** → enter `A, B` → "
            "click **Apply grid & receptor overrides**."
        )
        st.caption("Hover the ? icons on Chain selection widgets for more detail.")
    master = dict(master)
    df = master_to_receptor_df(_sanitize_receptor_registry(master.get("receptors", {})))
    column_config: dict[str, Any] = {
        "Active": st.column_config.CheckboxColumn("Active", default=True),
        "Target Name": st.column_config.TextColumn("Target Name", help=HELP["target_name"]),
        "PDB ID": st.column_config.TextColumn("PDB ID", help=HELP["pdb_id"]),
        "Chain": st.column_config.TextColumn("Chain", help=HELP["receptor_chain_column"]),
        "Native Ligand Res": st.column_config.TextColumn(
            "Native Ligand Res",
            help=HELP["native_ligand_resname"],
        ),
        "Flexible Residues": st.column_config.TextColumn("Flexible Residues"),
        "Padding (Å)": st.column_config.NumberColumn("Padding (Å)", min_value=1.0, max_value=30.0),
        "Ensemble": st.column_config.CheckboxColumn("Ensemble", default=False, help=HELP["ensemble_enabled"]),
    }
    if _covalent_docking_enabled():
        column_config["Covalent Residue"] = st.column_config.TextColumn(
            "Covalent Residue",
            help=HELP["covalent_residue"],
        )
    with st.form(station_key(station_id, "receptor_library_form"), clear_on_submit=False):
        edited = st.data_editor(
            df,
            num_rows="dynamic",
            use_container_width=True,
            column_config=column_config,
            key=station_key(station_id, "receptor_library_editor"),
        )
        if not _covalent_docking_enabled():
            st.caption(pro_feature_label("Covalent residue column"))
        apply_col, save_col = st.columns(2)
        with apply_col:
            apply_clicked = st.form_submit_button("Apply table changes", type="primary", use_container_width=True)
        with save_col:
            save_clicked = st.form_submit_button("Save target library to disk", use_container_width=True)
    with st.popover("?"):
        st.markdown(HELP["save_target_library"])
    if apply_clicked or save_clicked:
        master["receptors"] = receptor_df_to_master(
            edited,
            _sanitize_receptor_registry(master.get("receptors", {})),
            original_df=df,
        )
        if save_clicked and station_id:
            try:
                save_library_config(master, station_id)
            except (MasterConfigSaveBlockedError, UnsafePathError) as exc:
                st.error(str(exc))
            else:
                st.success("Target library saved to disk.")
        elif apply_clicked:
            st.success("Target table applied to this session.")
    return master


def render_ligand_library_editor(
    master: dict[str, Any],
    *,
    station_id: str | None = None,
) -> dict[str, Any]:
    st.subheader("Ligand library")
    st.caption("Edit the table, then click **Apply table changes** before leaving this tab.")
    master = dict(master)
    df = master_to_ligand_df(master.get("ligands", {}))
    ligand_column_config: dict[str, Any] = {
        "Active": st.column_config.CheckboxColumn("Active", default=True),
        "Ligand Name": st.column_config.TextColumn("Ligand Name"),
        "SMILES": st.column_config.TextColumn("SMILES"),
    }
    if _covalent_docking_enabled():
        ligand_column_config["Warhead"] = st.column_config.SelectboxColumn(
            "Warhead",
            options=[""] + list(WARHEAD_CHOICES),
            help=HELP["warhead"],
        )
    with st.form(station_key(station_id, "ligand_library_form"), clear_on_submit=False):
        edited = st.data_editor(
            df,
            num_rows="dynamic",
            use_container_width=True,
            column_config=ligand_column_config,
            key=station_key(station_id, "ligand_library_editor"),
        )
        if not _covalent_docking_enabled():
            st.caption(pro_feature_label("Warhead column"))
        elif not df.empty:
            st.caption(
                "Warhead applies only when Run → **Covalent (TCI)** mode is selected. "
                "Leave blank for standard (non-covalent) docking."
            )
        apply_col, save_col = st.columns(2)
        with apply_col:
            apply_clicked = st.form_submit_button("Apply table changes", type="primary", use_container_width=True)
        with save_col:
            save_clicked = st.form_submit_button("Save ligand library to disk", use_container_width=True)
    with st.popover("?"):
        st.markdown(HELP["save_ligand_library"])
    if apply_clicked or save_clicked:
        master["ligands"] = ligand_df_to_master(edited)
        if save_clicked and station_id:
            try:
                save_library_config(master, station_id)
            except (MasterConfigSaveBlockedError, UnsafePathError) as exc:
                st.error(str(exc))
            else:
                st.success("Ligand library saved to disk.")
        elif apply_clicked:
            st.success("Ligand table applied to this session.")
    return master


def render_pdb_cache_status(receptors: dict[str, Any]) -> None:
    """Show whether raw PDB files are cached for offline/air-gapped installs."""
    active = [(name, info) for name, info in (receptors or {}).items() if isinstance(info, dict) and info.get("active", True)]
    if not active:
        return
    st.caption("PDB cache status (air-gapped labs: copy files into `proteins/raw/` before docking)")
    for name, info in active:
        pdb_code = str(info.get("pdb_id", "")).strip().upper()
        if len(pdb_code) != 4:
            st.caption(f"**{name}**: no PDB ID configured")
            continue
        raw_path = rel("proteins", "raw", f"{pdb_code}.pdb")
        if raw_path.is_file():
            st.caption(f"**{name}** (`{pdb_code}`): cached at `proteins/raw/{pdb_code}.pdb`")
        else:
            st.warning(f"**{name}** (`{pdb_code}`): missing — pre-stage `proteins/raw/{pdb_code}.pdb` for offline use")


def render_quick_add_target(master: dict[str, Any], *, station_id: str | None = None) -> dict[str, Any]:
    with st.expander("Quick add target", expanded=False):
        name = st.text_input("Target name", key=station_key(station_id, "quick_target_name"), help=HELP["target_name"])
        pdb_id = st.text_input("PDB ID", value="6WV3", key=station_key(station_id, "quick_pdb_id"))
        chain = st.text_input("Chain", value="A", key=station_key(station_id, "quick_chain"))
        native = st.text_input("Native ligand resname", value="SWF", key=station_key(station_id, "quick_native"))
        if st.button("Add target (inactive)", key=station_key(station_id, "quick_add_target_btn")):
            if not name.strip():
                st.error("Target name is required.")
            elif not is_safe_path_component(name.strip()):
                st.error("Target name cannot contain '/' or '\\', a drive prefix such as 'C:', or be '.' / '..'.")
            elif len(pdb_id.strip()) != 4:
                st.error("PDB ID must be exactly 4 characters (e.g. 6WV3).")
            elif len(native.strip()) != 3:
                st.error("Native ligand resname must be exactly 3 characters (e.g. SWF).")
            else:
                master = dict(master)
                receptors = dict(master.get("receptors", {}))
                receptors[name.strip()] = {
                    "active": False,
                    "pdb_id": pdb_id.strip(),
                    "chain": chain.strip() or "A",
                    "native_ligand_resname": native.strip(),
                    "padding": 6.0,
                    "flexible_residues": [],
                }
                master["receptors"] = receptors
                st.success(f"Added {name.strip()} — enable Active in the table to dock.")
    return master
