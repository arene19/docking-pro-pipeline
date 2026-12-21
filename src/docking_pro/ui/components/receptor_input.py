"""Receptor input widgets."""

from __future__ import annotations

import streamlit as st

from docking_pro.licensing.tier import pro_feature_label
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.pipeline.config_utils import is_vkorc1_target
from docking_pro.pipeline.grid_box import list_native_ligand_matches
from docking_pro.pipeline.protein_prep import save_uploaded_receptor
from docking_pro.pipeline.receptor_paths import resolve_custom_receptor_pdb
from docking_pro.paths import rel
from docking_pro.ui.components.help_text import HELP
from docking_pro.ui.session_keys import receptor_widget_key
from docking_pro.validation.pdb_validator import validate_pdb_file
from docking_pro.workflow.ensemble_io import extract_ensemble_zip


def _accept_upload(path) -> tuple[bool, str]:
    """15#5: gate for save_uploaded_receptor — reject before replacing."""
    result = validate_pdb_file(path)
    return bool(result.ok), result.message


def normalize_rcsb_pdb_id(raw: str, *, default: str = "6WV3") -> tuple[str, str | None]:
    """Normalize an RCSB PDB ID to 4 alphanumeric chars (P5-012).

    Returns ``(pdb_id, warning_or_none)``. Invalid input falls back to *default*
    with a warning rather than blocking the form.
    """
    candidate = (raw or "").strip().upper()
    if len(candidate) == 4 and candidate.isalnum():
        return candidate, None
    if not candidate:
        return default, None
    return default, f"PDB ID must be exactly 4 alphanumeric characters (got {raw!r}); using {default}."


def parse_comma_separated_list(raw: str) -> list[str]:
    """Split a comma-separated widget value into stripped non-empty tokens."""
    return [item.strip() for item in (raw or "").split(",") if item.strip()]


def render_receptor_input(
    default_pdb_id: str = "6WV3",
    existing: dict | None = None,
    target_name: str | None = None,
    station_id: str | None = None,
) -> dict:
    """Render receptor configuration controls."""
    existing = existing or {}
    detected_chains: list[str] = existing.get("_detected_chains", [])
    wk = lambda name: receptor_widget_key(station_id, target_name, name)

    mode = st.radio(
        "Receptor source",
        ["RCSB PDB ID", "Upload PDB file"],
        horizontal=True,
        help=HELP["receptor_source"],
        key=wk("source_mode"),
    )

    receptor_info = {
        "pdb_id": existing.get("pdb_id", default_pdb_id),
        "chain_mode": existing.get("chain_mode", "single"),
        "chain": existing.get("chain", "A"),
        "chains": existing.get("chains", [existing.get("chain", "A")]),
        "native_ligand_resname": existing.get("native_ligand_resname", "SWF"),
        "native_ligand_chain": existing.get("native_ligand_chain"),
        "require_cofactors": bool(existing.get("require_cofactors", False)),
        "padding": float(existing.get("padding", 6.0)),
        "flexible_residues": existing.get("flexible_residues", []),
        "covalent_residue": existing.get("covalent_residue", ""),
        "covalent_residue_type": existing.get("covalent_residue_type", ""),
        "ensemble_enabled": bool(existing.get("ensemble_enabled", False)),
        "ensemble_members": list(existing.get("ensemble_members") or []),
        "custom_pdb_path": existing.get("custom_pdb_path"),
    }

    if mode == "RCSB PDB ID":
        raw_pdb = st.text_input(
            "PDB ID",
            value=receptor_info["pdb_id"],
            help=HELP["pdb_id"],
            key=wk("pdb_id"),
        )
        pdb_id, pdb_warn = normalize_rcsb_pdb_id(raw_pdb, default=default_pdb_id)
        receptor_info["pdb_id"] = pdb_id
        if pdb_warn:
            st.warning(pdb_warn)
        st.caption("Example: 6WV3 (VKORC1). The structure will be downloaded automatically.")
    else:
        uploaded = st.file_uploader(
            "Drag and drop receptor PDB",
            type=["pdb", "ent"],
            help=HELP["upload_pdb"],
            key=wk("pdb_upload"),
        )
        saved = None
        if uploaded:
            # 15#5: write each uploaded file once, not on every rerun, and only
            # after it validates — a rejected file must not replace the good one.
            token = str(getattr(uploaded, "file_id", "") or uploaded.name)
            state_key = wk("pdb_upload_result")
            cached = st.session_state.get(state_key)
            if isinstance(cached, dict) and cached.get("token") == token:
                saved = cached.get("path")
                if cached.get("error"):
                    st.error(str(cached["error"]))
            else:
                try:
                    saved = save_uploaded_receptor(
                        uploaded.getvalue(),
                        uploaded.name,
                        target_name=target_name,
                        validate=_accept_upload,
                    )
                    st.session_state[state_key] = {"token": token, "path": saved}
                except ValueError as exc:
                    st.error(str(exc))
                    st.session_state[state_key] = {"token": token, "error": str(exc)}
        if saved:
            validation = validate_pdb_file(saved)
            if not validation.ok:
                st.error(validation.message)
            else:
                detected_chains = validation.chain_ids or []
                st.success(
                    f"PDB accepted ({validation.atom_count} atoms, chains: {', '.join(detected_chains)})"
                )
                receptor_info["custom_pdb_path"] = saved
                receptor_info["_detected_chains"] = detected_chains
                receptor_info["pdb_id"] = st.text_input(
                    "Reference PDB ID (for naming only)",
                    value=receptor_info["pdb_id"],
                    help=HELP["reference_pdb_id"],
                    key=wk("ref_pdb_id"),
                ).strip().upper() or default_pdb_id

    chain_mode = st.radio(
        "Chain selection",
        ["Single chain", "Multiple chains", "All chains"],
        index={"single": 0, "multi": 1, "all": 2}.get(receptor_info.get("chain_mode", "single"), 0),
        horizontal=True,
        help=HELP["chain_mode"],
        key=wk("chain_mode"),
    )
    st.caption(
        "Default is one chain. Choose **Multiple chains** and enter `A, B` when the pocket spans "
        "two chains; click **Apply grid & receptor overrides** to save."
    )
    mode_map = {"Single chain": "single", "Multiple chains": "multi", "All chains": "all"}
    receptor_info["chain_mode"] = mode_map[chain_mode]

    if receptor_info["chain_mode"] == "single":
        default_chain = receptor_info.get("chain", "A")
        if detected_chains and default_chain not in detected_chains:
            default_chain = detected_chains[0]
        if detected_chains:
            receptor_info["chain"] = st.selectbox(
                "Protein chain",
                detected_chains,
                index=detected_chains.index(default_chain) if default_chain in detected_chains else 0,
                help=HELP["protein_chain"],
                key=wk("protein_chain"),
            )
        else:
            receptor_info["chain"] = st.text_input(
                "Protein chain",
                value=default_chain,
                help=HELP["protein_chain"],
                key=wk("protein_chain"),
            )
        receptor_info["chains"] = [str(receptor_info["chain"]).strip()]
    elif receptor_info["chain_mode"] == "multi":
        default_text = ", ".join(receptor_info.get("chains") or ["A"])
        chains_text = st.text_input(
            "Protein chains",
            value=default_text,
            help=HELP["protein_chains"],
            placeholder="A, B",
            key=wk("protein_chains"),
        )
        receptor_info["chains"] = parse_comma_separated_list(chains_text)
        receptor_info["chain"] = receptor_info["chains"][0] if receptor_info["chains"] else "A"
        if len(receptor_info["chains"]) < 2:
            st.info("Enter at least two chains separated by commas (e.g. A, B).")
    else:
        receptor_info["chains"] = detected_chains or receptor_info.get("chains", [])
        receptor_info["chain"] = receptor_info["chains"][0] if receptor_info["chains"] else "A"
        st.info(
            "All protein chains will be kept. Waters and co-solvents are still removed automatically."
        )

    col1, col2 = st.columns(2)
    with col1:
        receptor_info["native_ligand_resname"] = st.text_input(
            "Co-crystal ligand code",
            value=receptor_info["native_ligand_resname"],
            help=HELP["native_ligand_resname"],
            key=wk("native_ligand_resname"),
        )
    with col2:
        receptor_info["padding"] = st.number_input(
            "Grid padding (Å)",
            min_value=1.0,
            max_value=30.0,
            value=float(receptor_info["padding"]),
            step=0.5,
            help=HELP["padding"],
            key=wk("padding"),
        )

    receptor_info["require_cofactors"] = st.toggle(
        "Require cofactors/metals in binding site",
        value=bool(receptor_info.get("require_cofactors")),
        help=(
            "Enable when the pocket depends on a metal ion or cofactor. "
            "A warning is shown if receptor prep stripped heterogens for this target."
        ),
        key=wk("require_cofactors"),
    )

    pdb_path = resolve_custom_receptor_pdb(target_name or "", receptor_info)
    if pdb_path is None:
        pdb_path = rel("proteins", "raw", f"{receptor_info.get('pdb_id', '6WV3')}.pdb")
    native_resname = str(receptor_info.get("native_ligand_resname") or "").strip()
    if pdb_path.is_file() and native_resname:
        matches = list_native_ligand_matches(str(pdb_path), native_resname)
        if len(matches) > 1:
            chain_labels = [f"model={model} chain={chain}" for model, chain in matches]
            default_chain = receptor_info.get("native_ligand_chain")
            default_index = 0
            if default_chain:
                for idx, (_, chain) in enumerate(matches):
                    if str(chain) == str(default_chain):
                        default_index = idx
                        break
            if bool(receptor_info.get("ensemble_enabled")):
                st.warning(
                    f"Native ligand **{native_resname}** appears {len(matches)} times in the receptor "
                    f"({', '.join(chain_labels)}). Select the **ligand chain** that defines the intended "
                    "binding site before ensemble docking — otherwise the grid box may target the wrong protomer."
                )
            else:
                st.warning(
                    f"Native ligand **{native_resname}** appears {len(matches)} times "
                    f"({', '.join(chain_labels)}). Select the chain for grid-box centering."
                )
            picked = st.selectbox(
                "Native ligand chain (grid box)",
                chain_labels,
                index=default_index,
                key=wk("native_ligand_chain_pick"),
            )
            receptor_info["native_ligand_chain"] = matches[chain_labels.index(picked)][1]
        elif len(matches) == 1:
            receptor_info["native_ligand_chain"] = matches[0][1]

    flex_default = ", ".join(receptor_info.get("flexible_residues") or [])
    flex_text = st.text_input(
        "Flexible residues (optional)",
        value=flex_default,
        help=HELP["flexible_residues"],
        key=wk("flexible_residues"),
    )
    receptor_info["flexible_residues"] = parse_comma_separated_list(flex_text)

    display_name = target_name or ""
    if is_vkorc1_target(display_name, receptor_info):
        st.markdown("**VKORC1 reduced-form testing**")
        st.caption(
            "Optional: compare oxidized (6WV3 as-is) vs reduced VKORC1 by removing the "
            "Cys185–Cys277 disulfide. Not for other proteins."
        )
        receptor_info["strip_disulfides"] = st.toggle(
            "Prepare reduced VKORC1 (remove SSBOND records)",
            value=bool(receptor_info.get("strip_disulfides", False)),
            help=HELP["strip_disulfides"],
            key=wk("strip_disulfides"),
        )
        receptor_info["relax_sterics"] = st.toggle(
            "Relax steric clashes after disulfide strip (Open Babel UFF)",
            value=bool(receptor_info.get("relax_sterics", False)),
            help=HELP["relax_sterics"],
            disabled=not receptor_info["strip_disulfides"],
            key=wk("relax_sterics"),
        )
    else:
        receptor_info["strip_disulfides"] = False
        receptor_info["relax_sterics"] = False

    st.markdown("**Covalent docking (Pro)**")
    if get_tier_manager().is_feature_enabled(Feature.COVALENT_DOCKING):
        col_cov_a, col_cov_b = st.columns(2)
        with col_cov_a:
            receptor_info["covalent_residue"] = st.text_input(
                "Reactive residue (covalent)",
                value=str(receptor_info.get("covalent_residue") or ""),
                help=HELP["covalent_residue"],
                placeholder="A:797",
                key=wk("covalent_residue"),
            ).strip()
        with col_cov_b:
            receptor_info["covalent_residue_type"] = st.text_input(
                "Residue type (optional)",
                value=str(receptor_info.get("covalent_residue_type") or ""),
                help="Three-letter code e.g. CYS — auto-detected from PDB if blank.",
                placeholder="CYS",
                key=wk("covalent_residue_type"),
            ).strip().upper()
    else:
        receptor_info["covalent_residue"] = ""
        receptor_info["covalent_residue_type"] = ""
        st.info(pro_feature_label("Covalent docking"))

    st.markdown("**Ensemble docking (Pro)**")
    display_target = target_name or receptor_info.get("pdb_id", "Target")
    if get_tier_manager().is_feature_enabled(Feature.ENSEMBLE_DOCKING):
        receptor_info["ensemble_enabled"] = st.toggle(
            "Ensemble docking (multiple receptor conformers)",
            value=bool(receptor_info.get("ensemble_enabled")),
            help=HELP["ensemble_enabled"],
            key=wk("ensemble_enabled"),
        )
        uploaded_zip = st.file_uploader(
            "Upload ensemble ZIP (5–10 PDB frames)",
            type=["zip"],
            help=HELP["ensemble_zip"],
            key=wk("ensemble_zip"),
        )
        if uploaded_zip is not None:
            if st.button("Extract ensemble frames", key=wk("ensemble_extract")):
                try:
                    receptor_info["ensemble_members"] = extract_ensemble_zip(
                        uploaded_zip.getvalue(),
                        display_target,
                    )
                    st.success(
                        f"Loaded {len(receptor_info['ensemble_members'])} ensemble frames for {display_target}."
                    )
                except ValueError as exc:
                    st.error(str(exc))
        members = receptor_info.get("ensemble_members") or []
        if members:
            st.caption(f"{len(members)} ensemble frame(s) ready for docking.")
    else:
        receptor_info["ensemble_enabled"] = False
        st.info(pro_feature_label("Ensemble docking"))
    return receptor_info
