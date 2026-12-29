"""F11 acceptance, run against a built image: a real flexible docking run.

``reproduce.py`` beside this file demonstrates the defect on one saved pose.
This script proves the *artefact* carries the fix, by docking inside the image
with flexible side-chains on -- which is the Run page's default
(``run_pipeline(enable_flexible=True)``) -- and then asserting the EXACT set of
pose-validity checks that ran, as
``tests/test_pose_validity.py::test_a_flexible_pose_reaches_every_check_a_rigid_one_does``
does.  A verdict of ``valid`` with ``receptor_clash`` and ``inside_grid_box``
left unrun is the thing being guarded against, so the verdict alone is not
asserted.

Nothing from a checkout's ``src/`` is mounted: the image's own code runs.  The
receptor is staged from the mounted tree, so the run needs no network.

    docker run --rm --network none --name <job>-<tag> \
      -v "$PWD:/w:ro" \
      -e DOCKING_PRO_ROOT=/tmp/proof-root -e DOCKING_PRO_TIER=academic \
      -e HOME=/tmp -e MPLBACKEND=Agg -e MPLCONFIGDIR=/tmp/matplotlib \
      -e GNINA_GPU=0 -w /app <image> python /w/docs/reviews/a5-pose-validity-repro/prove_in_image.py

Exit 0 only when the pose really was flexible-docked AND every check a rigid
run reaches was reached here too.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

# The mounted tree supplies the receptor only. Everything imported below comes
# from the image's installed package, so /w is deliberately NOT on sys.path.
MOUNT = Path("/w")
RECEPTOR_SOURCE = MOUNT / "test_data" / "smoke_test" / "1HSG.pdb"

LIGAND_NAME = "aspirin"
LIGAND_SMILES = "CC(=O)OC1=CC=CC=C1C(=O)O"
TARGET_NAME = "HIV_Protease"
PDB_ID = "1HSG"
CHAIN = "A"
NATIVE_LIGAND = "MK1"
#: Two pocket-lining aspartates with movable side-chains -- the residues the
#: beta smoke-test README names as aspirin's H-bond partners in 1HSG.
FLEXIBLE_RESIDUES = ["A:29", "A:30"]

#: aspirin has no stereocentre, so there is nothing to compare: a chemical
#: reason for the skip, not a plumbing one. Every other check must run.
EXPECTED_SKIPS = {"stereochemistry"}


def write_control_context(
    root: Path,
    config: dict,
    raw_dir: Path,
    pose_path: Path,
    blocks: int,
) -> None:
    """Record what the control needs to replay this pose's check elsewhere.

    The box comes from the RAW receptor, which is what the orchestrator
    resolves it from: protein prep strips crystallographic heterogens, so the
    protonated copy no longer holds the co-crystal ligand the box is derived
    from, and asking it for a box raises "Could not define a docking grid".
    The receptor used for the CLASH check is the protonated copy, which is
    what ``annotate_screening_frame`` is given -- the two are deliberately
    different files.
    """
    from docking_pro.pipeline.grid_box import resolve_docking_box
    from docking_pro.paths import rel

    protonated_dir = rel("proteins", "protonated")
    protonated = sorted(protonated_dir.glob("*.pdb")) if protonated_dir.is_dir() else []
    raw_pdb = raw_dir / f"{PDB_ID}.pdb"
    receptor_for_check = str(protonated[0]) if protonated else str(raw_pdb)

    box = resolve_docking_box(
        str(raw_pdb),
        config["receptors"][TARGET_NAME],
        target_name=TARGET_NAME,
    )
    context = {
        "pose_pdbqt": str(pose_path),
        "receptor_path": receptor_for_check,
        "box_center": [float(v) for v in box["center"]],
        "box_size": [float(v) for v in box["size"]],
        "reference_smiles": LIGAND_SMILES,
        "begin_res_blocks": blocks,
        "expected_skips": sorted(EXPECTED_SKIPS),
    }
    (root / "proof-context.json").write_text(json.dumps(context, indent=2), encoding="utf-8")
    print(f"[context] box from {raw_pdb.name}: centre={context['box_center']} "
          f"size={context['box_size']}")
    print(f"[context] receptor for the clash check: {Path(receptor_for_check).name}")

    # The station lives on the container's own filesystem (a bind mount would
    # put every Vina write across 9p). Copy out just what the control needs.
    export_dir = os.environ.get("F11_EXPORT_DIR")
    if export_dir:
        out = Path(export_dir)
        out.mkdir(parents=True, exist_ok=True)
        for key in ("pose_pdbqt", "receptor_path"):
            source = Path(context[key])
            shutil.copy2(source, out / source.name)
            context[key] = str(out / source.name)
        (out / "proof-context.json").write_text(json.dumps(context, indent=2), encoding="utf-8")
        print(f"[context] exported pose, receptor and context to {out}")


def fail(message: str) -> None:
    print(f"\nFAIL: {message}", file=sys.stderr)
    raise SystemExit(1)


def main() -> int:
    os.environ.setdefault("DOCKING_PRO_TIER", "academic")
    os.environ.setdefault("MPLBACKEND", "Agg")
    root = Path(os.environ.get("DOCKING_PRO_ROOT") or "/tmp/proof-root")
    root.mkdir(parents=True, exist_ok=True)

    from docking_pro.pipeline.config_utils import build_config_from_inputs
    from docking_pro.pipeline.dry_run import validate_pipeline_config
    from docking_pro.pipeline.orchestrator import run_pipeline
    from docking_pro.pipeline.pose_validity import (
        CHECK_NAMES,
        POSE_VALID_COLUMN,
        POSE_VALIDITY_CHECKS_COLUMN,
        POSE_VALIDITY_FAILURES_COLUMN,
        decode_checks,
    )
    from docking_pro.paths import clear_paths_cache, rel, set_active_station, station_root
    from docking_pro.workspace.manager import (
        create_station,
        delete_station,
        save_station_config,
        station_exists,
    )

    import docking_pro

    print(f"[where] docking_pro package: {Path(docking_pro.__file__).resolve().parent}")
    print(f"[where] build mode marker  : "
          f"{Path('/app/.docking_pro_build_mode').read_text(encoding='utf-8').strip()}")
    print(f"[where] VERSION            : {Path('/app/VERSION').read_text(encoding='utf-8').strip()}")
    dist = Path("/app/web/dist")
    files = sorted(q for q in dist.rglob("*") if q.is_file()) if dist.is_dir() else []
    print(f"[where] web/dist           : {len(files)} file(s), "
          f"index.html {(dist / 'index.html').stat().st_size if (dist / 'index.html').is_file() else 0} bytes")

    # ── station, with the receptor staged from the mount (no network) ────────
    station_label = "f11_flexible_proof"
    if station_exists(station_label):
        delete_station(station_label)
    station_id = create_station(station_label, description="F11 flexible-pose acceptance")
    set_active_station(station_id)
    clear_paths_cache()

    if not RECEPTOR_SOURCE.is_file():
        fail(f"receptor not mounted at {RECEPTOR_SOURCE}")
    raw_dir = station_root(station_id) / "proteins" / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(RECEPTOR_SOURCE, raw_dir / f"{PDB_ID}.pdb")
    print(f"[setup] staged {PDB_ID}.pdb ({RECEPTOR_SOURCE.stat().st_size} bytes), station {station_id}")

    config = build_config_from_inputs(
        ligands={LIGAND_NAME: LIGAND_SMILES},
        receptor_name=TARGET_NAME,
        receptor_info={
            "pdb_id": PDB_ID,
            "chain": CHAIN,
            "native_ligand_resname": NATIVE_LIGAND,
            "padding": 6.0,
            "flexible_residues": list(FLEXIBLE_RESIDUES),
            "ensemble_enabled": False,
            "ensemble_members": [],
        },
        docking_params={
            "scoring_engine": "vina",
            "exhaustiveness": 8,
            "num_modes": 3,
            "energy_range": 3.0,
            "num_conformers": 1,
            "min_rmsd": 1.0,
            "dock_timeout_s": 900,
            "n_cpu": 4,
        },
        project_name="F11 flexible-pose acceptance",
        workflow={
            "results_policy": "additive",
            "physiological_protonation": False,
            "tautomer_enum": False,
            "pre_dock_filter_pains": False,
            "pre_dock_max_sa": 6.0,
            "post_dock_enforce_hbond": False,
            "required_hbond_residues": [],
            # No silent rigid fallback: a rigid run would make this proof vacuous.
            "allow_flexible_rigid_fallback": False,
        },
    )
    save_station_config(station_id, config)

    dry = validate_pipeline_config(config)
    if not dry.ok:
        fail(f"dry-run refused the flexible config: {dry.errors}")
    print(f"[setup] dry-run ok; flexible residues requested: {FLEXIBLE_RESIDUES}")

    # ── the run: flexible side-chains on, which is the Run page's default ─────
    print("[run] docking (vina, flexible side-chains on)...")
    screening = run_pipeline(
        config_path=rel("config.yaml"),
        enable_plip=False,
        enable_flexible=True,
    )
    frames = [df for df in (screening or {}).values() if df is not None and not df.empty]
    if not frames:
        fail("run_pipeline returned no screening rows")
    df = frames[0] if len(frames) == 1 else __import__("pandas").concat(frames, ignore_index=True)
    row = df.iloc[0]
    print(f"[run] {len(df)} row(s); best_affinity={row.get('best_affinity')} "
          f"mode_used={row.get('docking_mode_used')}")

    # ── guard 1: it really was a FLEXIBLE run ────────────────────────────────
    # Without this the proof is vacuous: a rigid pose passes these checks and
    # always did. The pose file must carry the receptor's own side-chains.
    pose_path = Path(str(row.get("docked_pdbqt") or ""))
    if not pose_path.is_file():
        fail(f"docked pose file missing: {pose_path}")
    pose_text = pose_path.read_text(encoding="utf-8", errors="replace")
    blocks = pose_text.count("BEGIN_RES")
    print(f"[guard] {pose_path.name}: {blocks} BEGIN_RES block(s), "
          f"docking_mode_used={row.get('docking_mode_used')}")
    if blocks < 1:
        fail(
            "the docked pose carries no BEGIN_RES block, so this was a RIGID run: "
            "the flexible path was not exercised and this proves nothing"
        )
    if str(row.get("docking_mode_used")).upper() != "FLEX":
        fail(f"docking_mode_used is {row.get('docking_mode_used')!r}, not FLEX")

    # ── context for the able-to-fail control ────────────────────────────────
    # recheck_pose.py replays the CHECK step alone, on this same pose, against
    # any image. Dumped before the assertions so a failing proof still leaves
    # it, and never fatal: the assertions below are the claim, this is only the
    # control, and a control that cannot be written must not hide a red proof.
    try:
        write_control_context(root, config, raw_dir, pose_path, blocks)
    except Exception as exc:  # noqa: BLE001 - reported, never fatal
        print(f"[context] WARNING: could not write the control context: {exc!r}")

    # ── guard 2: the EXACT set of checks that ran ────────────────────────────
    checks = decode_checks(row.get(POSE_VALIDITY_CHECKS_COLUMN))
    ran = {name for name, verdict in checks.items() if verdict is not None}
    expected = set(CHECK_NAMES) - EXPECTED_SKIPS
    print("\n[checks] " + "; ".join(f"{k}={checks.get(k)}" for k in CHECK_NAMES))
    print(f"[checks] ran      : {sorted(ran)}")
    print(f"[checks] expected : {sorted(expected)}")

    # The pipeline records WHAT WAS CHECKED (Pose_Validity_Checks); the export
    # layer decides what that means and derives Pose_Valid / the failure list
    # from it -- one definition of "valid", and blank is explicitly not a pass.
    # So the cell a lab reads only exists after add_derived_columns().
    from docking_pro.export.derived_columns import add_derived_columns

    exported = add_derived_columns(df.copy())
    cell = exported.iloc[0]
    print(f"[export] {POSE_VALID_COLUMN}={cell.get(POSE_VALID_COLUMN)!r} "
          f"{POSE_VALIDITY_FAILURES_COLUMN}={cell.get(POSE_VALIDITY_FAILURES_COLUMN)!r}")

    if ran != expected:
        fail(
            f"checks that ran {sorted(ran)} != expected {sorted(expected)}; "
            f"missing={sorted(expected - ran)} unexpected={sorted(ran - expected)}"
        )
    # Named individually, because these two are the ones the defect hid.
    for name in ("receptor_clash", "inside_grid_box"):
        if checks.get(name) is not True:
            fail(f"{name}={checks.get(name)!r}, expected True")
    if checks.get("stereochemistry") is not None:
        fail(f"stereochemistry={checks.get('stereochemistry')!r}, expected a skip")
    # The customer-visible verdict, in the CSV and the report PDF.
    if bool(cell.get(POSE_VALID_COLUMN)) is not True:
        fail(f"{POSE_VALID_COLUMN} is {cell.get(POSE_VALID_COLUMN)!r}, expected True")
    # The cell lists failed checks as bare labels and SKIPPED ones prefixed
    # "not checked: " (_compute_pose_validity_failures: "we checked and it
    # passed" and "we could not check" are different statements). So a bare
    # label here is a real failure; the stereochemistry skip is expected.
    failures_cell = str(cell.get(POSE_VALIDITY_FAILURES_COLUMN) or "")
    real = [
        part.strip()
        for part in failures_cell.split(";")
        if part.strip() and not part.strip().startswith("not checked: ")
    ]
    if real:
        fail(f"{POSE_VALIDITY_FAILURES_COLUMN} reports real failure(s) {real} in {failures_cell!r}")
    print(f"[export] no failed checks; skips listed: "
          f"{[p.strip() for p in failures_cell.split(';') if p.strip()]}")

    print(
        f"\nPASS: a flexible-docked pose ({blocks} BEGIN_RES block(s)) reached "
        f"{len(ran)} of {len(CHECK_NAMES)} checks -- every one a rigid run reaches -- "
        f"and is reported valid."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
