"""ChimeraX automated structural visualization for docked poses."""

from __future__ import annotations

import argparse
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

import pandas as pd
import yaml

from docking_pro.logging_config import get_logger
from docking_pro.paths import rel
from docking_pro.pipeline.config_utils import load_config
from docking_pro.pipeline.protein_prep import normalize_chain_selection, receptor_basename
from docking_pro.shared.residue_names import is_valid_pdb_resname

logger = get_logger(__name__)


def _cxc_safe_path(value: str) -> str:
    """Return ``value`` for use inside a quoted ``.cxc`` path, or raise.

    A ``.cxc`` line is terminated by a newline and a path argument is delimited
    by ``"``; neither can be escaped, so a value carrying one is rejected rather
    than written into the script (09#1).
    """
    text = str(value)
    if any(ch in text for ch in ('"', "\n", "\r")):
        raise ValueError(f"path is not writable into a ChimeraX script: {text!r}")
    return text

AMINO_ACIDS = {
    "ALA",
    "CYS",
    "ASP",
    "GLU",
    "PHE",
    "GLY",
    "HIS",
    "ILE",
    "LYS",
    "LEU",
    "MET",
    "ASN",
    "PRO",
    "GLN",
    "ARG",
    "SER",
    "THR",
    "VAL",
    "TRP",
    "TYR",
}


def setup_arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Automate publication-quality ChimeraX structural renders from docking runs."
    )
    parser.add_argument("--config", type=str, default=None, help="Path to station config.yaml")
    parser.add_argument(
        "--output_dir",
        type=str,
        default=None,
        help="Target folder for rendered images and sessions",
    )
    parser.add_argument(
        "--clean_dir",
        type=str,
        default=None,
        help="Folder containing protonated receptor structures",
    )
    parser.add_argument(
        "--raw_dir",
        type=str,
        default=None,
        help="Folder containing raw crystal structures with native ligands",
    )
    parser.add_argument(
        "--dock_dir",
        type=str,
        default=None,
        help="Folder containing target docked poses",
    )
    parser.add_argument(
        "--ligands",
        type=str,
        default="",
        help="Comma-separated ligand/compound names to render. Empty = every docked pose found.",
    )
    return parser.parse_args()


def parse_ligand_selection(raw: str) -> set[str]:
    if not raw:
        return set()
    return {item.strip() for item in raw.split(",") if item.strip()}


def _is_wsl() -> bool:
    """Return True when running under Windows Subsystem for Linux."""
    try:
        return "microsoft" in Path("/proc/version").read_text(encoding="utf-8").lower()
    except OSError:
        return False


def _chimerax_gl_mode() -> str:
    """Resolve GL sanitization mode: auto|wsl|host (DOCKING_PRO_CHIMERAX_GL)."""
    raw = (os.environ.get("DOCKING_PRO_CHIMERAX_GL") or "auto").strip().lower()
    if raw in {"auto", "wsl", "host"}:
        return raw
    return "auto"


def sanitize_environment() -> dict[str, str]:
    """Sanitize environment variables for headless ChimeraX execution.

    WSL-specific GL/PATH scrubbing (strip ``/usr/lib/wsl``, force llvmpipe) runs
    only when ``DOCKING_PRO_CHIMERAX_GL=wsl`` or ``auto`` detects WSL. Use
    ``DOCKING_PRO_CHIMERAX_GL=host`` on native Linux/Docker to keep GPU/offscreen
    libs intact.
    """
    clean_env = os.environ.copy()
    venv_path = clean_env.pop("VIRTUAL_ENV", None)
    clean_env.pop("PYTHONPATH", None)

    gl_mode = _chimerax_gl_mode()
    apply_wsl_gl = gl_mode == "wsl" or (gl_mode == "auto" and _is_wsl())

    path_dirs = clean_env.get("PATH", "").split(os.pathsep)
    sanitized_dirs = []
    for directory in path_dirs:
        if venv_path and venv_path in directory:
            continue
        if "venv/bin" in directory or "venv/sbin" in directory:
            continue
        if apply_wsl_gl and "/usr/lib/wsl" in directory:
            continue
        sanitized_dirs.append(directory)
    clean_env["PATH"] = os.pathsep.join(sanitized_dirs)

    if apply_wsl_gl:
        if "LD_LIBRARY_PATH" in clean_env:
            ld_paths = clean_env["LD_LIBRARY_PATH"].split(os.pathsep)
            sanitized_ld = [path for path in ld_paths if "/usr/lib/wsl" not in path]
            clean_env["LD_LIBRARY_PATH"] = "/usr/lib/x86_64-linux-gnu:" + os.pathsep.join(sanitized_ld)
        else:
            clean_env["LD_LIBRARY_PATH"] = "/usr/lib/x86_64-linux-gnu:/usr/lib"
        clean_env["LIBGL_ALWAYS_SOFTWARE"] = "1"
        clean_env["GALLIUM_DRIVER"] = "llvmpipe"
    return clean_env


def _parse_model_number(line: str) -> int | None:
    """Parse the numeric MODEL index from a PDB MODEL record."""
    parts = line.split()
    if len(parts) >= 2 and parts[0] == "MODEL":
        try:
            return int(parts[1])
        except ValueError:
            return None
    return None


def _relative_path(from_dir: Path, target: Path) -> str:
    """Return a portable relative path from ``from_dir`` to ``target``."""
    return os.path.relpath(target.resolve(), from_dir.resolve())


def _load_screening_names(target_dock_folder: Path, target_name: str) -> pd.DataFrame:
    for csv_name in (f"{target_name}_screening_results.csv", "screening_results.csv"):
        csv_path = target_dock_folder / csv_name
        if csv_path.is_file():
            try:
                return pd.read_csv(csv_path)
            except Exception:
                return pd.DataFrame()
    return pd.DataFrame()


def _compound_name_from_screening(
    dock_path: Path,
    target_name: str,
    screening_df: pd.DataFrame,
) -> str:
    stem = dock_path.stem
    suffix = f"_{target_name}_docked"
    if not screening_df.empty and "ligand_name" in screening_df.columns:
        for ligand_name in screening_df["ligand_name"].astype(str):
            if stem == f"{ligand_name}{suffix}":
                return ligand_name
    match = re.match(rf"^(.+){re.escape(suffix)}$", stem)
    if match:
        return match.group(1)
    return stem.replace("_docked", "")


def extract_ligand_only(input_path: Path, output_path: Path) -> bool:
    """Extract the first docked model, keeping only non-amino-acid atoms."""
    try:
        with open(input_path, encoding="utf-8") as fin, open(output_path, "w", encoding="utf-8") as fout:
            in_first_model = False
            for line in fin:
                if line.startswith("MODEL"):
                    model_num = _parse_model_number(line)
                    in_first_model = model_num == 1
                    continue
                if line.startswith("ENDMDL"):
                    break
                if in_first_model:
                    if line.startswith(("BEGIN_RES", "END_RES")):
                        continue
                    if line.startswith(("ATOM", "HETATM")):
                        res_name = line[17:20].strip()
                        if res_name in AMINO_ACIDS:
                            continue
                    fout.write(line)
        return output_path.exists() and output_path.stat().st_size > 0
    except Exception as exc:
        logger.warning("Failed to extract clean ligand from %s: %s", input_path, exc)
        return False


def convert_pdbqt_to_pdb(pdbqt_path: Path, pdb_path: Path) -> Path:
    """Convert a clean PDBQT ligand to PDB using OpenBabel when available."""
    try:
        cmd = ["obabel", str(pdbqt_path), "-O", str(pdb_path)]
        subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=sanitize_environment(),
            check=True,
        )
        if pdb_path.exists() and pdb_path.stat().st_size > 0:
            return pdb_path
    except Exception:
        pass
    return pdbqt_path


def generate_headless_cxc(
    receptor_pdb: Path,
    docked_pose_path: Path,
    output_png: Path,
    output_cxs: Path,
) -> str:
    """Write a transient headless ChimeraX script."""
    cxc_lines = [
        f'open "{receptor_pdb.resolve()}"',
        f'open "{docked_pose_path.resolve()}"',
        "view",
        f'save "{output_cxs.resolve()}"',
        f'save "{output_png.resolve()}" width 1200 height 900 supersample 3',
        "exit",
    ]
    temp_cxc = tempfile.NamedTemporaryFile(suffix=".cxc", delete=False, mode="w", encoding="utf-8")
    temp_cxc.write("\n".join(cxc_lines))
    temp_cxc.close()
    return temp_cxc.name


def pose_validity_cxc_lines(failures: Sequence[str]) -> list[str]:
    """ChimeraX commands that mark a failing pose in the scene, not just in a comment.

    A comment at the top of a script is not a mark: the script is opened, the
    scene is rendered, and the comment never reaches the image that ends up in
    a slide deck. So the marker is drawn as a 2D label over the render and the
    ligand is recoloured red, and the comment block is there as well for anyone
    reading the file.

    The label text is built only from :data:`CHECK_LABELS` values and the
    module's own constants, never from user or structure data — ChimeraX
    atom-specs and command arguments have no escape syntax, which is why the
    native-ligand residue name is validated before interpolation a few lines
    below (09#1).
    """
    from docking_pro.pipeline.pose_validity import (
        CHECK_LABELS,
        POSE_INVALID_EXPLANATION,
        POSE_INVALID_MARKER,
        pose_marker_lines,
    )

    safe = [CHECK_LABELS[name] for name in failures if name in CHECK_LABELS]
    lines = [f"# {line}" for line in pose_marker_lines(failures)]
    lines += [
        "",
        "# This pose failed physical validity: mark it in the scene itself, so the",
        "# marker survives into any image rendered from this session.",
        f'2dlabels text "{POSE_INVALID_MARKER}" xpos 0.03 ypos 0.94 size 22 color red',
    ]
    if safe:
        lines.append(
            f'2dlabels text "Failed: {"; ".join(safe)}" '
            "xpos 0.03 ypos 0.90 size 14 color red"
        )
    lines.append(
        f'2dlabels text "{POSE_INVALID_EXPLANATION}" xpos 0.03 ypos 0.03 size 11 color red'
    )
    lines.append("")
    return lines


def generate_universal_cxc(
    receptor_pdb_rel: str,
    docked_pose_rel: str,
    output_cxc_path: Path,
    raw_crystal_rel: str | None = None,
    native_resname: str | None = None,
    pose_validity_failures: Sequence[str] | None = None,
) -> None:
    """Write a portable ChimeraX script with publication styling.

    ``pose_validity_failures`` names the physical-validity checks this pose
    failed. When it is non-empty the script marks the pose: the ligand is drawn
    red instead of magenta and the marker is labelled over the scene. The pose
    is still drawn — a chemist who wants to see *why* it failed needs to see it.
    """
    failing = list(pose_validity_failures or [])
    cxc_lines = [
        "# Load models (Model #1 = Protein, Model #2 = Clean Ligand)",
        f'open "{_cxc_safe_path(receptor_pdb_rel)}"',
        f'open "{_cxc_safe_path(docked_pose_rel)}"',
        "",
        "# Graphical styling & Quality",
        "set bgColor white",
        "lighting soft",
        "graphics silhouettes true width 1.5",
        "camera ortho",
        "",
        "# Style protein ribbon",
        "hide #1 atoms",
        "show #1 cartoons",
        "color #1 lightgrey",
        "",
        "# Style docked ligand",
        "show #2",
        "style #2 stick",
        "size #2 stickRadius 0.25",
        # Red for a pose that failed physical validity, magenta otherwise, so
        # the colour itself says which one a viewer is looking at.
        "color #2 red" if failing else "color #2 magenta",
        "color #2 byhetero",
        "",
    ]
    if failing:
        cxc_lines = pose_validity_cxc_lines(failing) + cxc_lines

    if raw_crystal_rel and native_resname and not is_valid_pdb_resname(native_resname):
        # The name is interpolated into an atom-spec, which has no escape
        # syntax, so an unusable name means no reference block rather than a
        # script that carries the name's contents as commands (09#1). The name
        # itself is deliberately kept out of the script, comments included.
        logger.warning(
            "Native crystal reference omitted from %s: native_ligand_resname is not a "
            "PDB residue name (1-3 letters or digits)",
            output_cxc_path.name,
        )
        cxc_lines.append("# Native crystal reference omitted: invalid native_ligand_resname")
        cxc_lines.append("")
    elif raw_crystal_rel and native_resname:
        cxc_lines.extend(
            [
                "# Load native crystal reference as Model #3",
                f'open "{_cxc_safe_path(raw_crystal_rel)}"',
                "hide #3 atoms",
                f"show #3:{native_resname}",
                f"style #3:{native_resname} stick",
                f"size #3:{native_resname} stickRadius 0.10",
                f"color #3:{native_resname} green",
                f"color #3:{native_resname} byhetero",
                "",
            ]
        )

    cxc_lines.extend(
        [
            "# Isolate and style active-site binding pocket residues",
            "show #1 within 5.0 of #2 & sideonly",
            "color #1 within 5.0 of #2 & sideonly cyan",
            "color #1 within 5.0 of #2 & sideonly byhetero",
            "hide #1 within 5.0 of #2 & mainchain",
            "hide H",
            "",
            "# Map and color polar contacts (H-bonds)",
            "hbonds #1 restrict #2 color #f1c40f lineWidth 2.5",
            "",
            "# Center view to the ligand",
            "view #2",
        ]
    )
    output_cxc_path.write_text("\n".join(cxc_lines), encoding="utf-8")


def _pose_validity_failures(screening_df: pd.DataFrame, compound_name: str) -> list[str]:
    """The checks this compound's top pose failed, read off the screening frame.

    Empty when the pose passed, when it was never checked, or when the frame
    predates pose-validity checking — all three mean "nothing to mark", and
    only a recorded *failure* ever produces a marker.
    """
    from docking_pro.pipeline.pose_validity import (
        POSE_VALIDITY_CHECKS_COLUMN,
        PoseValidity,
        decode_checks,
    )

    if screening_df is None or screening_df.empty:
        return []
    if POSE_VALIDITY_CHECKS_COLUMN not in screening_df.columns:
        return []
    if "ligand_name" not in screening_df.columns:
        return []
    match = screening_df[screening_df["ligand_name"].astype(str) == str(compound_name)]
    if match.empty:
        return []
    checks = decode_checks(match.iloc[-1][POSE_VALIDITY_CHECKS_COLUMN])
    return list(PoseValidity(checks=checks).failures)


def check_chimerax_installation() -> str | None:
    """Return the ChimeraX executable path if available."""
    clean_path = "/usr/bin:/usr/local/bin:/bin:" + os.environ.get("PATH", "")
    for bin_name in ("chimerax", "ucsf-chimerax"):
        found = shutil.which(bin_name, path=clean_path)
        if found:
            return found
    return None


def export_chimerax_visualizations(
    *,
    config_path: str | Path | None = None,
    output_dir: str | Path | None = None,
    clean_dir: str | Path | None = None,
    raw_dir: str | Path | None = None,
    dock_dir: str | Path | None = None,
    selected_ligands: set[str] | None = None,
    render_headless: bool | None = None,
) -> tuple[int, int]:
    """Generate ChimeraX scripts and optional headless renders for docked poses."""
    config = load_config(config_path)
    receptors_meta = config.get("receptors") or {}
    if not receptors_meta:
        raise ValueError("No receptors found in configuration")

    selected_ligands = selected_ligands or set()
    output_dir = Path(output_dir) if output_dir else rel("results", "visualizations")
    clean_dir = Path(clean_dir) if clean_dir else rel("proteins", "protonated")
    raw_dir = Path(raw_dir) if raw_dir else rel("proteins", "raw")
    dock_dir = Path(dock_dir) if dock_dir else rel("results", "docked_poses")

    chimerax_bin = check_chimerax_installation()
    if render_headless is None:
        render_headless = chimerax_bin is not None
    if render_headless and not chimerax_bin:
        logger.warning("ChimeraX not found on PATH; generating .cxc scripts only")
        render_headless = False

    total_runs = 0
    success_runs = 0

    for target_name, target_info in receptors_meta.items():
        chain_mode, chains = normalize_chain_selection(target_info)
        receptor_base = receptor_basename(target_name, chain_mode, chains)
        expected_receptors = [
            clean_dir / f"{receptor_base}.pdb",
            clean_dir / f"{target_name}.pdb",
        ]
        receptor_pdb = next((path for path in expected_receptors if path.exists()), None)
        if receptor_pdb is None:
            logger.info("No protonated receptor PDB found for %s; skipping", target_name)
            continue

        # An uploaded receptor has no pdb_id: the upload route pops it with the
        # other fetch-only keys. Subscripting it raised KeyError('pdb_id'), and
        # the chimerax-export route turns any exception into HTTP 400 -- so one
        # uploaded receptor took down the export for the whole station, the
        # fetched targets included. No pdb_id just means there is no deposited
        # crystal structure to overlay, which generate_universal_cxc handles.
        pdb_code = str(target_info.get("pdb_id") or "").strip()
        raw_crystal_pdb = raw_dir / f"{pdb_code}.pdb" if pdb_code else None
        native_resname = target_info.get("native_ligand_resname")
        target_vis_dir = output_dir / target_name
        target_vis_dir.mkdir(parents=True, exist_ok=True)

        target_dock_folder = dock_dir / target_name
        if not target_dock_folder.exists():
            logger.info("No docked poses folder found at %s; skipping", target_dock_folder)
            continue

        screening_df = _load_screening_names(target_dock_folder, target_name)

        docked_files = sorted(target_dock_folder.glob("*_docked.pdbqt")) + sorted(
            target_dock_folder.glob("*_docked.pdb")
        )
        if not docked_files:
            logger.info("No docking poses parsed in %s; skipping", target_dock_folder)
            continue

        for dock_path in docked_files:
            compound_name = _compound_name_from_screening(dock_path, target_name, screening_df)
            if selected_ligands and compound_name not in selected_ligands:
                continue
            if dock_path.stat().st_size == 0:
                logger.warning("Empty pose file encountered at %s; skipping", dock_path)
                continue

            total_runs += 1
            output_cxs = target_vis_dir / f"{compound_name}_ligand_only.cxs"
            output_png = target_vis_dir / f"{compound_name}_ligand_only.png"
            output_cxc_universal = target_vis_dir / f"{compound_name}_load.cxc"
            single_pose_raw = target_vis_dir / f"{compound_name}_temp.pdbqt"
            if not extract_ligand_only(dock_path, single_pose_raw):
                single_pose_raw = dock_path

            output_ligand_pdb = target_vis_dir / f"{compound_name}_ligand_only.pdb"
            output_ligand_pdbqt = target_vis_dir / f"{compound_name}_ligand_only.pdbqt"
            active_pose_path = convert_pdbqt_to_pdb(single_pose_raw, output_ligand_pdb)
            if active_pose_path == single_pose_raw:
                shutil.copy2(single_pose_raw, output_ligand_pdbqt)
                active_pose_path = output_ligand_pdbqt

            receptor_rel = _relative_path(target_vis_dir, receptor_pdb)
            ligand_rel = _relative_path(target_vis_dir, Path(active_pose_path))
            raw_crystal_rel = (
                _relative_path(target_vis_dir, raw_crystal_pdb)
                if raw_crystal_pdb is not None and raw_crystal_pdb.exists()
                else None
            )

            generate_universal_cxc(
                receptor_pdb_rel=receptor_rel,
                docked_pose_rel=ligand_rel,
                output_cxc_path=output_cxc_universal,
                raw_crystal_rel=raw_crystal_rel,
                native_resname=native_resname,
                pose_validity_failures=_pose_validity_failures(
                    screening_df, compound_name
                ),
            )

            if not render_headless or not chimerax_bin:
                # Script-only mode: .cxc write counts as success.
                success_runs += 1
                continue

            cxc_headless_script = generate_headless_cxc(
                receptor_pdb=receptor_pdb,
                docked_pose_path=Path(active_pose_path),
                output_png=output_png,
                output_cxs=output_cxs,
            )
            try:
                subprocess.run(
                    [chimerax_bin, "--offscreen", "--exit", cxc_headless_script],
                    capture_output=True,
                    text=True,
                    env=sanitize_environment(),
                    check=True,
                )
                if output_png.exists() and output_png.stat().st_size > 0:
                    success_runs += 1
                    logger.info("Rendered ChimeraX image for %s / %s", target_name, compound_name)
                else:
                    logger.warning(
                        "ChimeraX headless render produced no PNG for %s / %s",
                        target_name,
                        compound_name,
                    )
            except subprocess.CalledProcessError as err:
                logger.warning(
                    "ChimeraX headless render failed for %s / %s: %s",
                    target_name,
                    compound_name,
                    err.stderr.strip() if err.stderr else err,
                )
            finally:
                Path(cxc_headless_script).unlink(missing_ok=True)
                if single_pose_raw != dock_path and "temp" in single_pose_raw.name:
                    single_pose_raw.unlink(missing_ok=True)

    return success_runs, total_runs


def main() -> None:
    args = setup_arguments()
    selected = parse_ligand_selection(args.ligands)
    success, total = export_chimerax_visualizations(
        config_path=args.config,
        output_dir=args.output_dir,
        clean_dir=args.clean_dir,
        raw_dir=args.raw_dir,
        dock_dir=args.dock_dir,
        selected_ligands=selected,
    )
    logger.info("ChimeraX export complete: %s/%s outputs generated", success, total)
    if total == 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
