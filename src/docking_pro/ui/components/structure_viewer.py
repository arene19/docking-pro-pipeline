"""3D structure viewer component."""

from __future__ import annotations

import base64
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

from docking_pro.paths import rel
from docking_pro.pipeline.receptor_paths import resolve_protonated_receptor
from docking_pro.ui.components.help_text import HELP

MAX_POSE_PICKER_OPTIONS = 200


def _pdbqt_model_to_pdb_text(pdbqt_path: Path, model_index: int = 0) -> str | None:
    """Convert one MODEL from a PDBQT file to PDB text for viewing."""
    if not pdbqt_path.exists():
        return None
    lines: list[str] = []
    current_model = -1
    with open(pdbqt_path, encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("MODEL"):
                current_model += 1
                continue
            if line.startswith("ENDMDL"):
                if current_model >= model_index:
                    break
                lines.clear()
                continue
            if current_model == model_index and line.startswith(("ATOM", "HETATM")):
                element = line[76:78].strip() if len(line) >= 78 else "C"
                clean = element[0].upper() if element else "C"
                lines.append(f"{line[:66]:<76}{clean:>2}\n")
    return "".join(lines) if lines else None


def _count_pdbqt_models(pdbqt_path: Path) -> int:
    if not pdbqt_path.exists():
        return 0
    count = 0
    with open(pdbqt_path, encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("MODEL"):
                count += 1
    return max(count, 1)


def _pdbqt_top_pose_to_pdb(pdbqt_path: Path, model_index: int = 0) -> str | None:
    return _pdbqt_model_to_pdb_text(pdbqt_path, model_index=model_index)


def _filter_pose_paths(
    poses: list[Path],
    *,
    ligand_id: str | None = None,
    query: str = "",
) -> list[Path]:
    filtered = poses
    if ligand_id:
        ligand_matches = [path for path in filtered if path.stem.startswith(ligand_id)]
        if ligand_matches:
            filtered = ligand_matches
    if query.strip():
        needle = query.strip().lower()
        filtered = [path for path in filtered if needle in path.stem.lower()]
    return filtered


def render_structure_viewer(
    ligand_id: str | None = None,
    target_name: str = "VKORC1_Human",
    *,
    box_center: list[float] | tuple[float, float, float] | None = None,
    box_size: list[float] | tuple[float, float, float] | None = None,
) -> None:
    """Render an in-browser 3D viewer for the selected docked pose."""
    st.subheader("3D Structure Viewer")

    pose_dir = rel("results", "docked_poses", target_name)
    if not pose_dir.exists():
        st.info("Docked poses will appear here after a successful run.")
        return

    all_poses = sorted(pose_dir.glob("*_docked.pdbqt"))
    if not all_poses:
        st.info("No docked pose files found yet.")
        return

    filter_query = ""
    if len(all_poses) > MAX_POSE_PICKER_OPTIONS or ligand_id:
        filter_query = st.text_input(
            "Filter poses",
            value=ligand_id or "",
            help="Narrow the pose list by ligand name or substring.",
            key=f"pose_filter_{target_name}",
        )

    poses = _filter_pose_paths(all_poses, ligand_id=ligand_id, query=filter_query)
    if not poses:
        st.warning("No docked poses match the current filter.")
        return

    truncated = False
    if len(poses) > MAX_POSE_PICKER_OPTIONS:
        truncated = True
        poses = poses[:MAX_POSE_PICKER_OPTIONS]

    if len(all_poses) != len(poses) or truncated:
        detail = f"{len(poses)} matching pose(s)"
        if truncated:
            detail += f" (showing first {MAX_POSE_PICKER_OPTIONS})"
        st.caption(f"{detail} of {len(all_poses)} total in {target_name}.")

    options = [path.stem for path in poses]
    default_index = 0
    if ligand_id:
        for idx, name in enumerate(options):
            if name.startswith(ligand_id):
                default_index = idx
                break

    selected = st.selectbox(
        "Select docked pose",
        options,
        index=default_index,
        help=HELP["pose_selector"],
    )
    pose_path = pose_dir / f"{selected}.pdbqt"
    model_count = _count_pdbqt_models(pose_path)
    pose_index = 0
    if model_count > 1:
        pose_index = st.selectbox(
            "Pose rank (MODEL)",
            list(range(model_count)),
            format_func=lambda i: f"Pose {i + 1} of {model_count}",
            key=f"pose_rank_{target_name}_{selected}",
        )

    include_receptor = st.checkbox(
        "Show receptor",
        value=True,
        help="Load the receptor structure in the viewer (can be slow for large proteins).",
        key=f"show_receptor_{target_name}",
    )

    ligand_pdb = _pdbqt_top_pose_to_pdb(pose_path, model_index=pose_index)
    if ligand_pdb is None:
        st.warning("Could not read the selected pose for visualization.")
        return

    receptor_pdb: Path | None = None
    if include_receptor:
        receptor_pdb = resolve_protonated_receptor(target_name)
        if receptor_pdb is None:
            raw_pdb = rel("proteins", "raw")
            receptor_pdb = next(raw_pdb.glob("*.pdb"), None) if raw_pdb.exists() else None

    view_html = _build_py3dmol_view(
        ligand_pdb,
        receptor_pdb if include_receptor else None,
        box_center=box_center,
        box_size=box_size,
    )
    components.html(view_html, height=520, scrolling=False)


def _build_py3dmol_view(
    ligand_pdb: str,
    receptor_pdb: Path | None,
    *,
    box_center: list[float] | tuple[float, float, float] | None = None,
    box_size: list[float] | tuple[float, float, float] | None = None,
) -> str:
    ligand_b64 = base64.b64encode(ligand_pdb.encode("utf-8")).decode("ascii")
    receptor_block = ""
    ligand_model_index = 0
    if receptor_pdb and Path(receptor_pdb).exists():
        receptor_b64 = base64.b64encode(
            Path(receptor_pdb).read_text(encoding="utf-8", errors="ignore").encode("utf-8")
        ).decode("ascii")
        receptor_block = f"""
        viewer.addModel(atob("{receptor_b64}"), "pdb");
        viewer.setStyle({{model: 0}}, {{cartoon: {{color: "lightgray"}}}});
        """
        ligand_model_index = 1

    box_block = ""
    if box_center and box_size:
        cx, cy, cz = [float(v) for v in box_center]
        sx, sy, sz = [float(v) for v in box_size]
        box_block = f"""
        viewer.addSphere({{center: {{x:{cx}, y:{cy}, z:{cz}}}, radius: 1.5, color: "orange", opacity: 0.35}});
        viewer.addBox({{center: {{x:{cx}, y:{cy}, z:{cz}}}, dimensions: {{w:{sx}, h:{sy}, d:{sz}}}, color: "orange", opacity: 0.15}});
        """

    return f"""
    <!DOCTYPE html>
    <html>
    <head>
      <script src="https://3Dmol.org/build/3Dmol-min.js"></script>
      <style>html,body,#container{{width:100%;height:500px;margin:0;padding:0;position:relative;}}</style>
    </head>
    <body>
      <div id="container"></div>
      <script>
        const viewer = $3Dmol.createViewer(document.getElementById("container"), {{backgroundColor:"white"}});
        {receptor_block}
        viewer.addModel(atob("{ligand_b64}"), "pdb");
        viewer.setStyle({{model: {ligand_model_index}}}, {{stick: {{colorscheme:"greenCarbon"}}}});
        {box_block}
        viewer.zoomTo();
        viewer.render();
      </script>
    </body>
    </html>
    """
