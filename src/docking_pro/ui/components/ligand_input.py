"""Ligand input widgets."""

from __future__ import annotations

import io

import pandas as pd
import streamlit as st

from docking_pro.batch.queue_runner import parse_ligand_csv
from docking_pro.logging_config import get_logger
from docking_pro.shared.ligands import (  # noqa: F401 — re-export for Streamlit / tests
    BATCH_CSV_TEMPLATE,
    CSV_READ_FAILED,
    STRUCTURE_PARSE_FAILED,
    _library_smiles_from_mol,
    _resolve_structure_ligand_id,
    _structure_stale_ligand_keys,
    merge_structure_imports,
    parse_structure_bytes,
)
from docking_pro.ui.components.help_text import HELP
from docking_pro.validation.smiles_validator import validate_smiles

logger = get_logger(__name__)


def render_csv_format_guide(*, key_prefix: str = "csv") -> None:
    """Show batch CSV column requirements, example, and downloadable template."""
    with st.expander("CSV format guide (?)", expanded=False):
        st.markdown(
            "| Column | Required | Notes |\n"
            "|--------|----------|-------|\n"
            "| **ligand_id** | Yes | Unique short name (aliases: `name`, `id`) |\n"
            "| **smiles** | Yes | Valid SMILES string, one compound per row |"
        )
        st.code(BATCH_CSV_TEMPLATE.strip(), language="csv")
        st.caption(
            "Duplicate `ligand_id` values are rejected. Duplicate SMILES with different IDs "
            "are allowed but shown as warnings before docking."
        )
        st.download_button(
            "Download template CSV",
            data=BATCH_CSV_TEMPLATE.encode("utf-8"),
            file_name="batch_ligand_template.csv",
            mime="text/csv",
            key=f"{key_prefix}_csv_template_dl",
        )





def render_structure_batch_upload(
    *, key: str = "ligand_structure_upload"
) -> tuple[dict[str, str], list[str], list[str], bool]:
    """Upload SDF/MOL2 and parse on form submit (file is not lost when the button is clicked)."""
    with st.form(f"{key}_form", clear_on_submit=False):
        uploaded = st.file_uploader(
            "Upload SDF or MOL2 library",
            type=["sdf", "mol", "mol2"],
            help="Industry formats: one structure per entry in SDF; MOL2 single or multi-entry.",
            key=f"{key}_file",
        )
        submitted = st.form_submit_button("Add structures to library", type="primary", use_container_width=True)
    if not submitted:
        return {}, [], [], False
    if uploaded is None:
        st.error("Choose an SDF or MOL2 file first.")
        return {}, ["No file selected"], [], True
    try:
        ligands, errors, drop_keys = parse_structure_bytes(uploaded.getvalue(), uploaded.name)
    except Exception as exc:
        logger.warning("Structure upload parse failed: %s", exc)
        st.error(STRUCTURE_PARSE_FAILED)
        return {}, [STRUCTURE_PARSE_FAILED], [], True
    if ligands:
        st.success(f"Parsed {len(ligands)} structure(s) from {uploaded.name}.")
    return ligands, errors, drop_keys, True


# Backwards-compatible alias (older app.py imports).
render_structure_import_form = render_structure_batch_upload


def render_single_smiles_input() -> tuple[str | None, str | None]:
    """Render single-ligand SMILES input. Returns (ligand_id, smiles) or (None, None)."""
    col1, col2 = st.columns([1, 2])
    with col1:
        ligand_id = st.text_input("Ligand ID", value="my_compound", help=HELP["ligand_id"])
    with col2:
        smiles = st.text_input(
            "SMILES string",
            placeholder="e.g. CCO or CC(=O)Oc1ccccc1C(=O)O",
            help=HELP["smiles"],
        )

    if smiles:
        result = validate_smiles(smiles)
        if not result.ok:
            st.error(result.message)
            return None, None
        st.success("SMILES looks valid.")
        return ligand_id.strip() or "ligand_1", result.canonical_smiles

    return None, None


def render_csv_batch_upload(*, key: str = "ligand_csv_upload") -> tuple[dict[str, str], list[str], list[str]]:
    """Render CSV batch upload. Returns ligand dict, errors, and duplicate-SMILES warnings."""
    render_csv_format_guide(key_prefix=key)
    uploaded = st.file_uploader(
        "Upload ligand CSV",
        type=["csv"],
        help=HELP["csv_upload"],
        key=key,
    )
    if not uploaded:
        return {}, [], []

    try:
        df = pd.read_csv(io.BytesIO(uploaded.getvalue()))
        with st.expander("Preview uploaded CSV", expanded=False):
            st.dataframe(df.head(20), use_container_width=True)

        upload_id = getattr(uploaded, "file_id", None) or (uploaded.name, uploaded.size)
        temp_path = st.session_state.get(f"{key}_path")
        cached_upload_id = st.session_state.get(f"{key}_upload_id")
        if temp_path is None or cached_upload_id != upload_id:
            import os
            import tempfile

            old_path = st.session_state.get(f"{key}_path")
            if old_path and os.path.exists(old_path):
                try:
                    os.remove(old_path)
                except OSError:
                    pass

            tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".csv")
            tmp.write(uploaded.getvalue())
            tmp.close()
            st.session_state[f"{key}_path"] = tmp.name
            st.session_state[f"{key}_upload_id"] = upload_id
            temp_path = tmp.name

        ligands, errors, warnings = parse_ligand_csv(temp_path)
        if errors:
            st.warning(f"{len(errors)} row(s) failed validation.")
            for err in errors[:10]:
                st.caption(f"• {err}")
        for warn in warnings:
            st.warning(warn)
        if ligands:
            st.info(f"Ready to dock {len(ligands)} valid ligand(s).")
        return ligands, errors, warnings
    except Exception as exc:
        logger.warning("Ligand CSV read failed: %s", exc)
        st.error(CSV_READ_FAILED)
        return {}, [CSV_READ_FAILED], []
