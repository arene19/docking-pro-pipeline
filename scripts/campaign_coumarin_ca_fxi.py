#!/usr/bin/env python3
"""Create and prepare the Coumarin_CA_FXI docking station.

Builds custom receptors that keep catalytic Zn (CA) or site ions (FXIIa IOD)
and strip co-crystal ligands, computes native-ligand boxes from the raw PDBs,
and writes high-accuracy config.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

os.environ.setdefault("DOCKING_PRO_ROOT", str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(os.environ["DOCKING_PRO_ROOT"]) / "src"))

from Bio.PDB import PDBIO, PDBParser, Select  # noqa: E402
from docking_pro.pipeline.grid_box import auto_box_from_native_ligand  # noqa: E402
from docking_pro.pipeline.protein_prep import SOLVENT_RESNAMES, download_pdb  # noqa: E402
from docking_pro.pipeline.config_utils import save_master_config  # noqa: E402
from docking_pro.workspace.manager import (  # noqa: E402
    STATION_DIRS,
    create_station,
    station_exists,
    station_root,
)

STATION_ID = "Coumarin_CA_FXI"
METAL_RESNAMES = {"ZN", "ZN2", "NI", "CO", "FE", "MN", "CU", "MG"}
SITE_ION_RESNAMES = {"IOD", "BR", "CL", "NA", "K", "CA"}

LIGANDS = {
    "BENZ_R": "CC(=O)N[C@H](C1=CC=CC=C1)C2=C([O-])C3=CC=CC=C3OC2=O",
    "BENZ_S": "CC(=O)N[C@@H](C1=CC=CC=C1)C2=C([O-])C3=CC=CC=C3OC2=O",
    "p_nitro_R": "CC(=O)N[C@H](C1=CC=C([N+](=O)[O-])C=C1)C2=C([O-])C3=CC=CC=C3OC2=O",
    "p_nitro_S": "CC(=O)N[C@@H](C1=CC=C([N+](=O)[O-])C=C1)C2=C([O-])C3=CC=CC=C3OC2=O",
    "m_nitro_R": "CC(=O)N[C@H](C1=CC(=CC=C1)[N+](=O)[O-])C2=C([O-])C3=CC=CC=C3OC2=O",
    "m_nitro_S": "CC(=O)N[C@@H](C1=CC(=CC=C1)[N+](=O)[O-])C2=C([O-])C3=CC=CC=C3OC2=O",
    "m_bromo_R": "CC(=O)N[C@H](C1=CC(=CC=C1)Br)C2=C([O-])C3=CC=CC=C3OC2=O",
    "m_bromo_S": "CC(=O)N[C@@H](C1=CC(=CC=C1)Br)C2=C([O-])C3=CC=CC=C3OC2=O",
    "dimethoxy_23_R": "CC(=O)N[C@H](c1c(OC)c(OC)ccc1)C2=C([O-])C3=CC=CC=C3OC2=O",
    "dimethoxy_23_S": "CC(=O)N[C@@H](c1c(OC)c(OC)ccc1)C2=C([O-])C3=CC=CC=C3OC2=O",
    "warfarin_R": "CC(=O)C[C@H](C1=CC=CC=C1)C2=C([O-])C3=CC=CC=C3OC2=O",
    "warfarin_S": "CC(=O)C[C@@H](C1=CC=CC=C1)C2=C([O-])C3=CC=CC=C3OC2=O",
    "AZM_ref": "CC(=O)Nc1nnc(s1)S(N)(=O)=O",
}

RECEPTORS = {
    "CA_IX": {
        "pdb_id": "3IAI",
        "chain": "A",
        "native_ligand_resname": "AZM",
        "native_ligand_chain": "A",
        "retain_heterogens": True,
        "keep_metal": True,
    },
    "CA_XII": {
        "pdb_id": "1JD0",
        "chain": "A",
        "native_ligand_resname": "AZM",
        "native_ligand_chain": "A",
        "retain_heterogens": True,
        "keep_metal": True,
    },
    "FXIa": {
        "pdb_id": "4CRG",
        "chain": "A",
        "native_ligand_resname": "J4X",
        "native_ligand_chain": "A",
        "retain_heterogens": False,
        "keep_metal": False,
    },
    "FXIIa": {
        "pdb_id": "6B77",
        "chain": "B",
        "native_ligand_resname": "CWV",
        "native_ligand_chain": "B",
        "retain_heterogens": True,
        "keep_metal": False,
        "keep_site_ions": True,
    },
}


class ProteinAndKeptHetSelect(Select):
    """Keep protein of selected chains plus named metals/site ions; drop ligands/solvent."""

    def __init__(self, chain_ids: list[str], keep_resnames: set[str]) -> None:
        self.chain_ids = set(chain_ids)
        self.keep_resnames = set(keep_resnames)

    def accept_chain(self, chain) -> bool:
        return chain.id in self.chain_ids

    def accept_residue(self, residue) -> bool:
        resname = residue.get_resname().strip()
        if resname in SOLVENT_RESNAMES:
            return False
        hetflag = residue.id[0].strip()
        if not hetflag:
            return True
        return resname in self.keep_resnames


def _ligand_entries() -> dict:
    return {name: {"active": True, "smiles": smiles} for name, smiles in LIGANDS.items()}


def base_config(receptors: dict) -> dict:
    return {
        "project_name": "Coumarin CA IX/XII and FXIa/FXIIa screen",
        "docking_params": {
            "exhaustiveness": 64,
            "num_modes": 20,
            "energy_range": 4.0,
            "min_rmsd": 1.0,
            "num_conformers": 40,
            "random_seed": 42,
            "n_cpu": None,
            "dock_timeout_s": 3600,
            "scoring_engine": "gnina",
            "cnn_scoring": "rescore",
            "cnn_model": "default",
            "docking_mode": "standard",
        },
        "workflow": {
            "results_policy": "replace_run",
            "physiological_protonation": True,
            "physiological_ph": 7.4,
            "max_protonation_states": 2,
            "protonation_dominant_only": False,
            "tautomer_enum": False,
            "max_tautomers": 3,
            "cloud_backend": "local",
            "pre_dock_filter_pains": False,
            "pre_dock_filter_sa": True,
            "pre_dock_max_sa": 6.0,
            "required_hbond_residues": [],
            "post_dock_enforce_hbond": False,
            "allow_flexible_rigid_fallback": False,
            "run_enable_flexible": False,
            "run_enable_plip": True,
            "run_force_reprotonation": False,
            "run_report_current_only": True,
        },
        "receptors": receptors,
        "ligands": _ligand_entries(),
    }


def _residue_coords(residue) -> list[tuple[float, float, float]]:
    coords = []
    for atom in residue.get_atoms():
        x, y, z = atom.coord
        coords.append((float(x), float(y), float(z)))
    return coords


def _min_distance(left: list[tuple[float, float, float]], right: list[tuple[float, float, float]]) -> float:
    best = float("inf")
    for ax, ay, az in left:
        for bx, by, bz in right:
            dist = ((ax - bx) ** 2 + (ay - by) ** 2 + (az - bz) ** 2) ** 0.5
            if dist < best:
                best = dist
    return best


def write_custom_receptor(raw_pdb: Path, dest: Path, chain: str, keep_resnames: set[str]) -> dict:
    parser = PDBParser(QUIET=True)
    structure = parser.get_structure(raw_pdb.stem, str(raw_pdb))
    dest.parent.mkdir(parents=True, exist_ok=True)
    io = PDBIO()
    io.set_structure(structure)
    io.save(str(dest), ProteinAndKeptHetSelect([chain], keep_resnames))
    counts: dict[str, int] = {}
    for model in PDBParser(QUIET=True).get_structure("chk", str(dest)):
        for ch in model:
            for residue in ch:
                resname = residue.get_resname().strip()
                hetflag = residue.id[0].strip()
                if hetflag:
                    counts[resname] = counts.get(resname, 0) + 1
    return counts


def _ion_distances_to_ligand(
    raw_pdb: Path,
    ligand_resname: str,
    ligand_chain: str,
    ion_resnames: set[str],
) -> list[dict]:
    parser = PDBParser(QUIET=True)
    structure = parser.get_structure(raw_pdb.stem, str(raw_pdb))
    ligand_coords: list[tuple[float, float, float]] = []
    ions: list[tuple[str, int, list[tuple[float, float, float]]]] = []
    for model in structure:
        for chain in model:
            for residue in chain:
                resname = residue.get_resname().strip()
                hetflag = residue.id[0].strip()
                if not hetflag:
                    continue
                if resname == ligand_resname and chain.id == ligand_chain:
                    ligand_coords.extend(_residue_coords(residue))
                elif resname in ion_resnames:
                    ions.append((resname, int(residue.id[1]), _residue_coords(residue)))
    rows = []
    for resname, resnum, coords in ions:
        dist = _min_distance(coords, ligand_coords) if ligand_coords else None
        rows.append(
            {
                "resname": resname,
                "resnum": resnum,
                "min_dist_to_native_A": None if dist is None else round(dist, 2),
            }
        )
    return rows


def setup() -> Path:
    from docking_pro.paths import set_active_station
    from docking_pro.workspace.manager import _default_station_config, save_station_meta

    root = station_root(STATION_ID)
    if not station_exists(STATION_ID):
        if not root.exists():
            create_station(
                "Coumarin_CA_FXI",
                "Acetamidocoumarin analogue screen vs CA IX/XII and FXIa/FXIIa",
            )
        else:
            # Incomplete folder (e.g. logs only) — finish station files without deleting.
            root.mkdir(parents=True, exist_ok=True)
            for subdir in STATION_DIRS:
                (root / subdir).mkdir(parents=True, exist_ok=True)
            meta = _default_station_config(
                "Coumarin_CA_FXI",
                "Acetamidocoumarin analogue screen vs CA IX/XII and FXIa/FXIIa",
            )
            save_station_meta(STATION_ID, meta)
    set_active_station(STATION_ID)
    root = station_root(STATION_ID)
    for subdir in STATION_DIRS:
        (root / subdir).mkdir(parents=True, exist_ok=True)

    raw_dir = root / "proteins" / "raw"
    custom_dir = root / "proteins" / "custom"
    raw_dir.mkdir(parents=True, exist_ok=True)
    custom_dir.mkdir(parents=True, exist_ok=True)

    receptor_cfg: dict = {}
    box_notes: dict = {}
    for name, spec in RECEPTORS.items():
        pdb_id = spec["pdb_id"]
        raw_path = Path(download_pdb(pdb_id, raw_dir))
        box = auto_box_from_native_ligand(
            str(raw_path),
            spec["native_ligand_resname"],
            padding=6.0,
            ligand_chain=spec["native_ligand_chain"],
        )
        entry = {
            "active": True,
            "pdb_id": pdb_id,
            "chain": spec["chain"],
            "flexible_residues": [],
            "native_ligand_resname": spec["native_ligand_resname"],
            "native_ligand_chain": spec["native_ligand_chain"],
            "padding": 6.0,
            "retain_heterogens": spec["retain_heterogens"],
            "force_center": [round(c, 3) for c in box["center"]],
            "force_size": [round(s, 3) for s in box["size"]],
            "covalent_residue": "",
            "ensemble_enabled": False,
        }
        keep_resnames: set[str] = set()
        if spec.get("keep_metal"):
            keep_resnames |= METAL_RESNAMES
        if spec.get("keep_site_ions"):
            keep_resnames |= SITE_ION_RESNAMES
        if keep_resnames:
            custom_path = custom_dir / f"{name}.pdb"
            kept = write_custom_receptor(raw_path, custom_path, spec["chain"], keep_resnames)
            n_metals = sum(kept.get(res, 0) for res in METAL_RESNAMES)
            n_ions = sum(kept.get(res, 0) for res in SITE_ION_RESNAMES)
            if spec.get("keep_metal") and n_metals < 1:
                raise RuntimeError(f"{name}: custom receptor has no catalytic metal after filtering")
            if spec.get("keep_site_ions") and n_ions < 1:
                raise RuntimeError(f"{name}: custom receptor has no site ions after filtering")
            # Rely on proteins/custom/{target}.pdb — do not store a host absolute path
            # (it would break Docker where the station lives under /app/workspaces).
            box_notes[name] = {
                "metals_kept": n_metals,
                "site_ions_kept": n_ions,
                "kept_heterogens": kept,
                "ion_distances": _ion_distances_to_ligand(
                    raw_path,
                    spec["native_ligand_resname"],
                    spec["native_ligand_chain"],
                    SITE_ION_RESNAMES if spec.get("keep_site_ions") else set(),
                ),
                "custom": str(custom_path),
                "box": box,
            }
        else:
            box_notes[name] = {"metals_kept": 0, "site_ions_kept": 0, "box": box}
        receptor_cfg[name] = entry

    config = base_config(receptor_cfg)
    save_master_config(config, STATION_ID)
    notes_path = root / "prep_notes.json"
    serializable = {
        k: {
            **{kk: vv for kk, vv in v.items() if kk != "box"},
            "box_center": list(v["box"]["center"]),
            "box_size": list(v["box"]["size"]),
        }
        for k, v in box_notes.items()
    }
    notes_path.write_text(json.dumps(serializable, indent=2), encoding="utf-8")
    print(f"Station ready: {root}")
    print(json.dumps(serializable, indent=2))
    return root


def redock_natives() -> int:
    """Redock each native ligand from the RAW PDB into the docking receptor.

    CA custom PDBs keep Zn but drop AZM, so native coordinates/SMILES are
    always taken from proteins/raw while receptor prep uses the custom file.
    """
    from docking_pro.paths import rel, set_active_station
    from docking_pro.pipeline.analysis import calculate_docking_rmsd
    from docking_pro.pipeline.config_utils import load_master_config
    from docking_pro.pipeline.docking_engine import virtual_screening
    from docking_pro.pipeline.grid_box import resolve_docking_box
    from docking_pro.pipeline.ligand_prep import generate_3d_conformers, sdf_to_pdbqt_meeko
    from docking_pro.pipeline.orchestrator import _prepare_receptor_conformer
    from docking_pro.pipeline.protein_prep import normalize_chain_selection
    from docking_pro.pipeline.config_utils import receptor_prep_flags
    from docking_pro.validation.receptor_validation import (
        REDOCKING_RMSD_MARGINAL_ANGSTROM,
        REDOCKING_RMSD_PASS_ANGSTROM,
        RedockingResult,
        classify_redocking_rmsd,
        extract_native_ligand_smiles,
        find_native_ligand_for_redocking,
        save_redocking_result,
    )
    from docking_pro.workflow.cache_fingerprint import docking_param_fingerprint, file_content_fingerprint
    from rdkit import Chem

    set_active_station(STATION_ID)
    config = load_master_config(STATION_ID)
    dock_cfg = config.get("docking_params") or {}
    failed = 0
    for target_name, info in (config.get("receptors") or {}).items():
        if not info.get("active", True):
            print(f"{target_name}: skipped (inactive)")
            continue
        pdb_id = str(info["pdb_id"]).upper()
        raw_pdb = rel("proteins", "raw", f"{pdb_id}.pdb")
        custom_pdb = rel("proteins", "custom", f"{target_name}.pdb")
        source_pdb = custom_pdb if custom_pdb.is_file() else raw_pdb
        native = find_native_ligand_for_redocking(raw_pdb, info)
        if native is None:
            print(f"{target_name}: no native ligand in {raw_pdb.name}")
            failed += 1
            continue
        smiles = extract_native_ligand_smiles(
            raw_pdb, native["resname"], native["chain"], native["resnum"]
        )
        mol = Chem.MolFromSmiles(smiles) if smiles else None
        if mol is None:
            print(f"{target_name}: could not perceive native {native['resname']}")
            failed += 1
            continue

        validation_dir = rel("validation", "redocking", target_name)
        ligand_pdbqt_dir = validation_dir / "ligand_pdbqt"
        ligand_pdbqt_dir.mkdir(parents=True, exist_ok=True)
        ligand_name = f"__redock_native_{native['resname']}"
        sdf_path = generate_3d_conformers(
            mol,
            ligand_name,
            output_dir=validation_dir,
            num_confs=int(dock_cfg.get("num_conformers", 40)),
            random_seed=int(dock_cfg.get("random_seed", 42)),
        )
        sdf_to_pdbqt_meeko(sdf_path, output_dir=ligand_pdbqt_dir)
        box_params = dict(resolve_docking_box(str(raw_pdb), info))
        box_params["exhaustiveness"] = int(dock_cfg.get("exhaustiveness", 64))
        box_params["num_modes"] = int(dock_cfg.get("num_modes", 20))
        chain_mode, chains = normalize_chain_selection(info)
        strip_disulfides, relax_sterics = receptor_prep_flags(target_name, info)
        cache_identity = docking_param_fingerprint(
            num_conformers=int(dock_cfg.get("num_conformers", 40)),
            seed=int(dock_cfg.get("random_seed", 42)),
            box_params=box_params,
            exhaustiveness=box_params["exhaustiveness"],
            engine=str(dock_cfg.get("scoring_engine", "gnina")),
            tier="redocking_validation",
            extra={"target_name": target_name, "source_fp": file_content_fingerprint(source_pdb)},
        )
        receptor_pdbqt, protonated_pdb, _raw, _prep = _prepare_receptor_conformer(
            source_pdb,
            target_name,
            chain_mode,
            chains,
            strip_disulfides=strip_disulfides,
            relax_sterics=relax_sterics,
            cache_identity=cache_identity,
            retain_heterogens=bool(info.get("retain_heterogens")),
        )
        docked_dir = validation_dir / "docked_poses"
        virtual_screening(
            ligand_pdbqt_dir=ligand_pdbqt_dir,
            receptor_pdbqt=receptor_pdbqt,
            target_name=target_name,
            box_params=box_params,
            output_dir=docked_dir,
            exhaustiveness=box_params["exhaustiveness"],
            receptor_pdb=str(protonated_pdb if Path(protonated_pdb).exists() else source_pdb),
            flex_res_list=[],
            needed_ligands=[ligand_name],
            num_modes=box_params["num_modes"],
            min_rmsd=float(dock_cfg.get("min_rmsd", 1.0)),
            energy_range=float(dock_cfg.get("energy_range", 4.0)),
            seed=int(dock_cfg.get("random_seed", 42)),
            merge_mode="replace",
            scoring_engine=str(dock_cfg.get("scoring_engine", "gnina")),
            cnn_scoring=str(dock_cfg.get("cnn_scoring", "rescore")),
            cnn_model=dock_cfg.get("cnn_model"),
            param_fingerprint=cache_identity,
            dock_timeout=int(dock_cfg.get("dock_timeout_s", 3600)),
        )
        docked_pose = docked_dir / f"{ligand_name}_{target_name}_docked.pdbqt"
        if not docked_pose.is_file():
            result = RedockingResult(
                target_name=target_name,
                status="error",
                native_ligand_resname=native["resname"],
                native_ligand_chain=native["chain"],
                engine=str(dock_cfg.get("scoring_engine", "gnina")),
                detail="Docking produced no pose",
            )
            save_redocking_result(result)
            print(f"{target_name}: ERROR no pose")
            failed += 1
            continue
        rmsd = calculate_docking_rmsd(docked_pose, raw_pdb, native["resname"], ref_smiles=smiles)
        status = classify_redocking_rmsd(float(rmsd)) if rmsd is not None else "error"
        detail = (
            f"{rmsd:.2f} A vs crystal {native['resname']} "
            f"(pass < {REDOCKING_RMSD_PASS_ANGSTROM:.1f}, "
            f"marginal <= {REDOCKING_RMSD_MARGINAL_ANGSTROM:.1f})"
            if rmsd is not None
            else "RMSD could not be computed"
        )
        result = RedockingResult(
            target_name=target_name,
            status=status,
            rmsd_angstrom=None if rmsd is None else round(float(rmsd), 3),
            native_ligand_resname=native["resname"],
            native_ligand_chain=native["chain"],
            engine=str(dock_cfg.get("scoring_engine", "gnina")),
            detail=detail,
        )
        save_redocking_result(result)
        print(f"{target_name}: {status.upper()} {detail}")
        if status == "fail" or status == "error":
            failed += 1
    n_active = sum(1 for info in (config.get("receptors") or {}).values() if info.get("active", True))
    print(f"Redock finished: {failed} failed / {n_active} active targets")
    return 0


def apply_redock_gate() -> int:
    """Deactivate targets that failed native redock; abort if none remain."""
    from docking_pro.paths import set_active_station
    from docking_pro.pipeline.config_utils import load_master_config, save_master_config
    from docking_pro.validation.receptor_validation import load_redocking_validation_sidecar

    set_active_station(STATION_ID)
    sidecar = load_redocking_validation_sidecar()
    if not sidecar:
        print("No redocking sidecar; aborting")
        return 1
    cfg = load_master_config(STATION_ID)
    receptors = cfg.setdefault("receptors", {})
    ok, bad = [], []
    for name, entry in sidecar.items():
        if name in receptors and not receptors[name].get("active", True):
            print(f"GATE {name}: skipped (inactive)")
            continue
        status = str((entry or {}).get("status") or "")
        detail = (entry or {}).get("detail") or ""
        print(f"GATE {name}: {status} {detail}")
        if status in {"pass", "marginal"}:
            ok.append(name)
        else:
            bad.append(name)
    if not ok:
        print("All targets failed native redock; not starting analogue screen")
        return 1
    if bad:
        for name in bad:
            if name in receptors:
                receptors[name]["active"] = False
                print(f"Deactivated failed target {name}")
        save_master_config(cfg, STATION_ID)
    print("Proceeding with targets:", ", ".join(ok))
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "setup"
    if cmd == "setup":
        setup()
    elif cmd == "redock":
        raise SystemExit(redock_natives())
    elif cmd == "gate":
        raise SystemExit(apply_redock_gate())
    else:
        raise SystemExit(f"Unknown command {cmd!r} (use setup|redock|gate)")
