"""Ligand preparation: SMILES → 3D SDF → PDBQT."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
from rdkit import Chem
from rdkit.Chem import AllChem, Descriptors

from docking_pro.logging_config import get_logger
from docking_pro.paths import rel
from docking_pro.pipeline.config_utils import get_smiles
from docking_pro.pipeline.docking_engine import add_run_warning
from docking_pro.pipeline.pipeline_utils import (
    clean_subprocess_env,
    resolve_cpu_count,
    resolve_tool_path,
    run_external_command,
)

logger = get_logger(__name__)


def _largest_organic_fragment(smiles: str) -> tuple[str, bool]:
    """Return the largest organic fragment for multi-component SMILES (e.g. salts)."""
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return smiles, False
    frags = Chem.GetMolFrags(mol, asMols=True, sanitizeFrags=False)
    if len(frags) <= 1:
        return smiles, False
    organic = [frag for frag in frags if any(atom.GetAtomicNum() > 1 for atom in frag.GetAtoms())]
    if not organic:
        return smiles, False
    largest = max(organic, key=lambda frag: frag.GetNumHeavyAtoms())
    Chem.SanitizeMol(largest)
    return Chem.MolToSmiles(largest), True


def extract_largest_organic_fragment(smiles: str) -> tuple[str, bool]:
    """Public alias for salt / counter-ion SMILES handling."""
    return _largest_organic_fragment(smiles)


def desalt_ligand_smiles_dict(ligands: dict[str, str]) -> dict[str, str]:
    """Reduce multi-fragment SMILES to the largest organic fragment before protonation/ADMET."""
    desalted: dict[str, str] = {}
    for name, smiles in ligands.items():
        stripped, was_desalted = _largest_organic_fragment(smiles)
        if was_desalted:
            logger.warning(
                "[%s] Multi-fragment SMILES detected; using largest organic fragment: %s (was %s)",
                name,
                stripped,
                smiles,
            )
            add_run_warning(
                f"{name}: multi-fragment SMILES (salt/counter-ion) reduced to largest organic "
                f"fragment for docking — original SMILES was {smiles}."
            )
        desalted[name] = stripped
    return desalted


def prepare_ligand_library(smiles_dict: dict[str, str]) -> pd.DataFrame:
    """Build a ligand DataFrame with descriptors from SMILES strings."""
    records: list[dict] = []

    for name, entry in smiles_dict.items():
        smiles = get_smiles(entry) if not isinstance(entry, str) else entry
        if not smiles:
            logger.error("Could not resolve SMILES for %s", name)
            continue
        stripped_smiles, desalted = _largest_organic_fragment(smiles)
        if desalted:
            logger.warning(
                "[%s] Multi-fragment SMILES detected; using largest organic fragment: %s (was %s)",
                name,
                stripped_smiles,
                smiles,
            )
            add_run_warning(
                f"{name}: multi-fragment SMILES (salt/counter-ion) reduced to largest organic "
                f"fragment for docking — original SMILES was {smiles}."
            )
            smiles = stripped_smiles
        try:
            mol = Chem.MolFromSmiles(smiles)
            if mol is None:
                logger.error("Invalid SMILES for %s", name)
                continue

            Chem.SanitizeMol(mol)
            records.append(
                {
                    "Name": name,
                    "SMILES": smiles,
                    "MW": round(Descriptors.MolWt(mol), 2),
                    "LogP": round(Descriptors.MolLogP(mol), 2),
                    "HBD": Descriptors.NumHDonors(mol),
                    "HBA": Descriptors.NumHAcceptors(mol),
                    "TPSA": round(Descriptors.TPSA(mol), 2),
                    "RotBonds": Descriptors.NumRotatableBonds(mol),
                    "Lipinski_Pass": bool(
                        Descriptors.MolWt(mol) <= 500
                        and Descriptors.MolLogP(mol) <= 5
                        and Descriptors.NumHDonors(mol) <= 5
                        and Descriptors.NumHAcceptors(mol) <= 10
                    ),
                    "Mol": mol,
                }
            )
        except Exception as exc:
            logger.error("Processing failed for %s: %s", name, exc)

    return pd.DataFrame(records)


def generate_3d_conformers(
    mol: Chem.Mol,
    mol_name: str,
    output_dir: str | Path | None = None,
    num_confs: int = 50,
    random_seed: int = 42,
    record: dict | None = None,
) -> str:
    """Generate ETKDGv3 3D conformers and write the lowest-energy pose to SDF.

    When ``record`` is given it is filled in place with the embedding detail
    (conformers requested/embedded, whether MMFF94s optimisation succeeded,
    and the selected conformer's energy) for the run manifest's ligand-prep
    block.
    """
    target_dir = Path(output_dir) if output_dir else rel("results", "ligands")
    target_dir.mkdir(parents=True, exist_ok=True)

    mol_h = Chem.AddHs(mol)
    params = AllChem.ETKDGv3()
    params.randomSeed = int(random_seed)
    n_threads = resolve_cpu_count(None)
    params.numThreads = n_threads

    conf_ids = AllChem.EmbedMultipleConfs(mol_h, numConfs=num_confs, params=params)
    if record is not None:
        record.update(
            {
                "embedding": "ETKDGv3",
                "forcefield": "MMFF94s",
                "conformers_requested": int(num_confs),
                "conformers_embedded": int(len(conf_ids)),
                "random_seed": int(random_seed),
            }
        )
    if len(conf_ids) == 0:
        raise ValueError(f"No 3D conformer could be embedded for {mol_name}")

    results = AllChem.MMFFOptimizeMoleculeConfs(mol_h, mmffVariant="MMFF94s", numThreads=n_threads)
    success_energies = [(idx, res[1]) for idx, res in enumerate(results) if res[0] == 0]

    if success_energies:
        best_conf_id, best_energy = min(success_energies, key=lambda item: item[1])
        logger.info("[%s] Selected conformer %s (energy %.4f kcal/mol)", mol_name, best_conf_id, best_energy)
        if record is not None:
            record["mmff_optimized"] = True
            record["selected_conformer_energy_kcal_mol"] = round(float(best_energy), 4)
    else:
        best_conf_id = 0
        logger.warning("[%s] MMFF optimization failed; using conformer 0", mol_name)
        if record is not None:
            record["mmff_optimized"] = False
            record.setdefault("notes", []).append(
                f"MMFF94s optimization failed for all {num_confs} embedded conformer(s); "
                "docked an un-optimized geometry"
            )
        add_run_warning(
            f"{mol_name}: MMFF94s conformer optimization failed for all {num_confs} embedded "
            "conformers — docking used an un-optimized (higher-energy) 3D geometry, which may "
            "bias the pose/score."
        )

    output_path = target_dir / f"{mol_name}.sdf"
    with Chem.SDWriter(str(output_path)) as writer:
        writer.write(mol_h, confId=best_conf_id)
    return str(output_path)


def sdf_to_pdbqt_meeko(sdf_path: str | Path, output_dir: str | Path | None = None) -> str:
    """Convert one SDF file to PDBQT using Meeko with OpenBabel fallback."""
    path, _tool = sdf_to_pdbqt_with_tool(sdf_path, output_dir=output_dir)
    return path


def preferred_ligand_prep_tool() -> str:
    """Return the highest-fidelity ligand PDBQT tool currently importable."""
    try:
        import meeko  # noqa: F401

        return "meeko"
    except ImportError:
        return "openbabel"


def sdf_to_pdbqt_with_tool(
    sdf_path: str | Path, output_dir: str | Path | None = None
) -> tuple[str, str]:
    """Convert one SDF to PDBQT; return ``(path, tool)`` where tool is meeko/openbabel."""
    sdf_path = Path(sdf_path)
    target_dir = Path(output_dir) if output_dir else rel("pdbqt_ligands")
    target_dir.mkdir(parents=True, exist_ok=True)
    output_path = target_dir / f"{sdf_path.stem}.pdbqt"

    try:
        from meeko import MoleculePreparation, PDBQTWriterLegacy

        supplier = Chem.SDMolSupplier(str(sdf_path), removeHs=False)
        mol = next(supplier)
        if mol is None:
            raise ValueError(f"RDKit could not read molecule from {sdf_path}")

        preparator = MoleculePreparation(
            merge_these_atom_types=["H"],
            hydrate=False,
            rigid_macrocycles=False,
        )
        for setup in preparator.prepare(mol):
            # write_string returns (text, is_ok, error_msg). On failure the text
            # is empty, so writing it would cache a zero-byte PDBQT as a Meeko
            # success and skip the OpenBabel fallback (07#3).
            pdbqt_string, is_ok, error_msg = PDBQTWriterLegacy.write_string(setup)
            if not is_ok or not str(pdbqt_string or "").strip():
                raise RuntimeError(
                    f"Meeko could not write a PDBQT ({str(error_msg or '').strip() or 'empty output'})"
                )
            output_path.write_text(pdbqt_string, encoding="utf-8")
            return str(output_path), "meeko"
        raise RuntimeError("Meeko returned no setups")

    except Exception as exc:
        logger.warning("Meeko failed for %s (%s); trying OpenBabel", sdf_path.stem, exc)
        warning = (
            f"{sdf_path.stem}: Meeko PDBQT preparation failed ({exc}); fell back to OpenBabel, "
            "a lower-fidelity conversion that does not assign Gasteiger/AutoDock atom types or "
            "rotatable-bond torsion trees the same way Meeko does."
        )
        add_run_warning(warning)
        cmd = [resolve_tool_path("obabel") or "obabel", str(sdf_path), "-O", str(output_path)]
        result = run_external_command(cmd, capture_output=True, env=clean_subprocess_env())
        if result.returncode == 0 and output_path.exists():
            return str(output_path), "openbabel"
        multi_output = target_dir / f"{sdf_path.stem}1.pdbqt"
        if multi_output.exists():
            multi_output.rename(output_path)
            return str(output_path), "openbabel"
        raise RuntimeError(f"All conversion pipelines failed for {sdf_path.stem}") from exc


def _is_usable_pdbqt(path: Path) -> bool:
    """True if ``path`` exists and holds at least one atom record.

    Earlier builds could cache an empty PDBQT when Meeko failed (07#3). Those
    files must be rebuilt, not reused by every later run.
    """
    try:
        with path.open(encoding="utf-8", errors="replace") as handle:
            return any(line.startswith(("ATOM", "HETATM")) for line in handle)
    except OSError:
        return False


def batch_convert_ligands(
    sdf_dir: str | Path | None = None,
    pdbqt_dir: str | Path | None = None,
) -> dict[str, str]:
    """Convert all SDF files in a directory to PDBQT.

    Returns ligand stem → absolute PDBQT path. Also writes a ``.prep_tool``
    sidecar next to each newly converted PDBQT so cache keys can invalidate
    when a higher-fidelity tool becomes available.
    """
    sdf_path = Path(sdf_dir) if sdf_dir else rel("results", "ligands")
    pdbqt_path = Path(pdbqt_dir) if pdbqt_dir else rel("pdbqt_ligands")
    results: dict[str, str] = {}

    for sdf_file in sdf_path.glob("*.sdf"):
        expected = pdbqt_path / f"{sdf_file.stem}.pdbqt"
        tool_sidecar = expected.with_suffix(".prep_tool")
        if _is_usable_pdbqt(expected):
            results[sdf_file.stem] = str(expected)
            continue
        try:
            path, tool = sdf_to_pdbqt_with_tool(sdf_file, pdbqt_path)
            results[sdf_file.stem] = path
            tool_sidecar.write_text(tool, encoding="utf-8")
        except Exception as exc:
            logger.error("PDBQT conversion failed for %s: %s", sdf_file.stem, exc)

    return results
