"""ADMET profiling, PLIP interaction analysis, and publication plotting."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import warnings
from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping
from pathlib import Path

import numpy as np
import pandas as pd
from Bio.PDB import PDBIO, PDBParser, Select
from rdkit import Chem
from rdkit.Chem import AllChem, Descriptors, QED, rdMolAlign
from docking_pro.chemistry.sascorer import calculate_sa_score
from docking_pro.logging_config import get_logger
from docking_pro.paths import rel
from docking_pro.pipeline.pipeline_utils import python_worker_env
from docking_pro.pipeline.rmsd_verdict import rmsd_summary_suffix
from docking_pro.workflow.pre_dock_filter import _pains_catalog

logger = get_logger(__name__)
warnings.filterwarnings("ignore")


def _adjust_text():
    """Lazy-load adjustText so API/Vina workers skip the matplotlib tax."""
    try:
        from adjustText import adjust_text

        return adjust_text
    except ImportError:
        return None


def sanitize_interaction_field(value) -> str:
    """Clean interaction strings for CSV/Excel export."""
    if value is None:
        return "None"
    if isinstance(value, list):
        cleaned = [str(item).replace("\n", "").replace("\r", "").strip() for item in value]
        cleaned = [item for item in cleaned if item]
        return ", ".join(cleaned) if cleaned else "None"
    val_str = " ".join(str(value).replace("\n", " ").replace("\r", " ").split())
    return val_str if val_str else "None"


#: What ``Descriptor_Basis`` says when the descriptors are the parent's.
DESCRIPTOR_BASIS_PARENT = "parent compound as supplied"
#: ...and when no parent was recorded, so they are the docked species'.
DESCRIPTOR_BASIS_PREPARED = (
    "prepared species as docked - no parent SMILES was recorded for this run"
)


def _descriptor_source(
    name: str, docked_smiles: str, parent_smiles: dict[str, str] | None
) -> tuple[str, str]:
    """Pick the molecule the descriptors are computed on, and name the choice.

    ``parent_smiles`` maps *parent* ligand IDs to the SMILES the user supplied,
    before desalting's enumeration suffixes are added, so an enumerant name
    (``lig_prot_2``, ``lig_iso1_taut_1``) is peeled back to its parent first.
    The suffixes carry the only difference between the enumerants of one
    compound, and every descriptor computed here is topological, so the parent
    is the right molecule for all of them -- including a stereoisomer row, since
    MolWt, Crippen cLogP, the H-bond counts, TPSA, QED and the SA score are all
    stereochemistry-invariant.

    Falls back to the docked species, and says so, rather than inventing a
    parent by neutralising the anion: a quaternary ammonium has no neutral form,
    and a user who typed a zwitterion did not type its conjugate.
    """
    if parent_smiles:
        # Imported here, not at module scope: ``docking_pro.export.__init__``
        # imports ``report_export``, which imports this module.
        from docking_pro.export.ligand_provenance import resolve_parent_ligand_id

        parent = parent_smiles.get(name) or parent_smiles.get(
            resolve_parent_ligand_id(name)
        )
        if isinstance(parent, str) and parent.strip():
            return parent, DESCRIPTOR_BASIS_PARENT
    return docked_smiles, DESCRIPTOR_BASIS_PREPARED


def admet_cache_keys(frame: pd.DataFrame | None) -> dict[str, str]:
    """Name -> the docked SMILES each cached ADMET row was computed from.

    ``results/admet_profile.csv`` accumulates across runs, and the orchestrator
    decides what to recompute by comparing this against the SMILES it is about
    to dock. The key must therefore be ``Docked_SMILES``, not ``SMILES``: since
    descriptors moved to the parent basis, ``SMILES`` holds the parent, which
    never equals the docked ion, so keying on it would recompute every ligand on
    every run.

    A row with no ``Docked_SMILES`` predates that change, which means its
    descriptors were computed on the pH-7.4 species. It is deliberately left out
    of the returned mapping, so the ligand misses the cache and is recomputed on
    the current basis the next time it is docked. That is what stops a cumulative
    file from mixing two bases for a compound the lab is still working on.
    """
    if frame is None or getattr(frame, "empty", True):
        return {}
    if "Name" not in frame.columns or "Docked_SMILES" not in frame.columns:
        return {}
    keys: dict[str, str] = {}
    for name, docked in zip(frame["Name"].astype(str), frame["Docked_SMILES"]):
        if isinstance(docked, str) and docked.strip():
            keys[name] = docked
    return keys


def mixed_descriptor_basis_warning(frame: pd.DataFrame | None) -> str | None:
    """A caveat when one ADMET frame carries rows from more than one basis.

    ``results/admet_profile.csv`` is cumulative, so after the basis changed it
    can hold pre-change rows (descriptors computed on the pH-7.4 species, no
    ``Descriptor_Basis``) beside post-change rows, in the same columns, with
    nothing on the face of the file to separate them. A lab head ranking the
    whole file by ``Score_Derived_LipE`` would then be comparing two different
    quantities while the file looks internally consistent -- which is worse than
    the defect it came from. Rows are labelled individually (``Descriptor_Basis``,
    surfaced per row by ``Efficiency_Basis``); this is the file-level statement
    that goes into the run's caveats, so the mixture cannot be silent.

    ``None`` when every row agrees, which is the normal case.
    """
    if frame is None or getattr(frame, "empty", True) or "Name" not in frame.columns:
        return None
    if "Descriptor_Basis" not in frame.columns:
        bases = {""}
    else:
        bases = set()
        for value in frame["Descriptor_Basis"]:
            bases.add(value.strip() if isinstance(value, str) and value.strip() else "")
    if len(bases) < 2:
        return None
    stale = int(
        sum(
            1
            for value in frame.get("Descriptor_Basis", [])
            if not (isinstance(value, str) and value.strip())
        )
    )
    return (
        f"{stale} of {len(frame)} row(s) in results/admet_profile.csv were computed "
        "before physicochemical descriptors moved to the parent compound, so their "
        "MW, LogP, HBD, HBA, TPSA, QED, SA_Score and rule-based pass/fail columns "
        "describe the pH-7.4 species that was docked rather than the compound as "
        "supplied. Those rows are not recomputed by this run, and Efficiency_Basis "
        "reports them as unrecorded on the row. Do not rank the whole file by "
        "Score_Derived_LipE across both: re-dock the affected compounds to refresh "
        "them, or compare only within one Efficiency_Basis."
    )


def compute_admet_profile(
    smiles_dict: dict[str, str],
    *,
    max_sa_score: float = 6.0,
    parent_smiles: dict[str, str] | None = None,
) -> pd.DataFrame:
    """Compute Lipinski, QED, SA score, PAINS, and basic ADMET descriptors.

    ``smiles_dict`` is what the pipeline *docks*: after
    ``expand_ligands_with_protonation`` (on by default, pH 7.4) every ionisable
    compound in it is an ion. ``parent_smiles`` is what the user supplied, and
    it is what every descriptor here is computed on.

    WHY THE PARENT. Every rule this function applies is published on the neutral
    molecule: Lipinski counts H-bond donors on the drawn structure, Egan's
    thresholds are cLogP and TPSA of the neutral form, QED's desirability
    functions were fitted to it, and the PAINS filters are substructure alerts
    on drawn structures. Computed on the pH-7.4 species instead, aspirin's
    Crippen cLogP reads -0.025 against 1.31 neutral and ~1.2 experimental, its
    HBD reads 0 against 1, and ``Score_Derived_LipE`` -- the column
    ``docs/VALIDATION_FOR_LABS.md`` section 4 tells lab heads to rank on -- rises
    by exactly the cLogP error. The tilt is systematic, not noise: ionisation of
    either sign lowers Crippen cLogP, so every ionisable compound's LipE rises
    while neutral ones are unchanged (measured: aspirin +1.335, ibuprofen
    +1.335, propranolol +1.027, diazepam 0.000). The parent is also what the
    pre-dock PAINS/SA gate already scores (``filter_ligands_pre_dock``, P3-012),
    so the column and the gate can no longer contradict each other, and it is
    what a reviewer recomputing the row from its printed SMILES will get.

    The docked species is not dropped: it is reported in ``Docked_SMILES``, and
    ``Descriptor_Basis`` states on every row which molecule the numbers describe.
    """
    pains_catalog = _pains_catalog()
    records: list[dict] = []
    for name, docked in smiles_dict.items():
        if not isinstance(docked, str) or docked.startswith("/") or docked.endswith(".pdbqt"):
            continue
        value, basis = _descriptor_source(name, docked, parent_smiles)
        mol = Chem.MolFromSmiles(value)
        if mol is None:
            # An unparseable parent must not silently become the docked ion's
            # numbers under a "parent" label: fall back and relabel.
            if basis == DESCRIPTOR_BASIS_PARENT:
                value, basis = docked, DESCRIPTOR_BASIS_PREPARED
                mol = Chem.MolFromSmiles(value)
            if mol is None:
                continue

        mw = Descriptors.MolWt(mol)
        logp = Descriptors.MolLogP(mol)
        hbd = Descriptors.NumHDonors(mol)
        hba = Descriptors.NumHAcceptors(mol)
        tpsa = Descriptors.TPSA(mol)
        rb = Descriptors.NumRotatableBonds(mol)
        qed_score = QED.qed(mol)
        sa_score = calculate_sa_score(value)
        pains_entry = pains_catalog.GetFirstMatch(mol)
        pains_alert = pains_entry.GetDescription() if pains_entry else ""
        pains_pass = pains_entry is None
        sa_pass = sa_score is None or sa_score <= float(max_sa_score)
        basic_n = sum(1 for atom in mol.GetAtoms() if atom.GetAtomicNum() == 7 and atom.GetTotalNumHs(includeNeighbors=True) > 0)
        herg_risk = "high" if basic_n >= 2 and mw > 350 else "medium" if basic_n >= 1 else "low"
        cyp_risk = "high" if logp > 3.5 and mw > 400 else "medium" if logp > 2.5 else "low"
        logS_estimate = round(0.16 - 0.63 * logp - 0.0062 * mw + 0.066 * tpsa - 0.74 * rb, 3)

        records.append(
            {
                "Name": name,
                # The molecule the numbers on this row describe, so a reviewer
                # recomputing from the printed structure reproduces the row.
                "SMILES": value,
                # The species the pipeline actually docked, kept beside it: the
                # exported SMILES used to be this one, silently.
                "Docked_SMILES": docked,
                "Descriptor_Basis": basis,
                "MW": round(mw, 2),
                "LogP": round(logp, 3),
                "HBD": hbd,
                "HBA": hba,
                "TPSA": round(tpsa, 2),
                "RotBonds": rb,
                "QED": round(qed_score, 4),
                "SA_Score": round(sa_score, 3) if sa_score is not None else None,
                "SA_Pass": sa_pass,
                "PAINS_Alert": pains_alert or "None",
                "PAINS_Pass": pains_pass,
                "Egan_Pass": bool(logp <= 5.88 and tpsa <= 131.6),
                "Lipinski": bool(mw <= 500 and logp <= 5 and hbd <= 5 and hba <= 10),
                "heuristic_hERG_risk": herg_risk,
                "heuristic_cyp_inhibition_risk": cyp_risk,
                "heuristic_logS_estimate": logS_estimate,
            }
        )

    return pd.DataFrame(records)


def key_interactions_from_row(row: dict) -> str:
    """Summarize PLIP residues into a single human-readable string."""
    parts: list[str] = []
    for label, column in [
        ("H-bond", "H_Bond_Residues"),
        ("Hydrophobic", "Hydrophobic_Residues"),
        ("Pi-stack", "Pi_Stacking_Residues"),
        ("Salt", "Salt_Bridge_Residues"),
        ("Halogen", "Halogen_Residues"),
        ("Water", "Water_Bridge_Residues"),
        ("Metal", "Metal_Residues"),
    ]:
        value = row.get(column, "None")
        # NaN is TRUTHY and ``str(nan)`` is "nan", so the old ``value and
        # str(value).lower() != "none"`` emitted "H-bond: nan". Reached on every
        # read-back of interaction_profile.csv: this function writes the literal
        # "None" for an absent contact, and "None" is in pandas' default NA list,
        # so read_csv turns it into NaN. Flatten every spelling of "nothing".
        if value is None or (isinstance(value, float) and pd.isna(value)):
            continue
        if str(value).strip().lower() in {"", "none", "nan", "<na>"}:
            continue
        parts.append(f"{label}: {value}")
    return "; ".join(parts) if parts else "None"


DEFAULT_PLIP_WEIGHTS = {
    "hbond": 2.0,
    "hydrophobic": 1.0,
    "pistacking": 1.5,
    "salt_bridge": 2.5,
    "halogen": 1.5,
    "water_bridge": 1.0,
    "metal": 2.0,
}


def _residue_label(intxn) -> str:
    resname = getattr(intxn, "restype", None) or getattr(intxn, "resname", "") or ""
    resnum = getattr(intxn, "resnr", None) or getattr(intxn, "resnum", "") or ""
    chain = getattr(intxn, "reschain", None) or getattr(intxn, "chain", "") or ""
    dist = getattr(intxn, "distance_ad", None) or getattr(intxn, "distance", None)
    core = f"{resname}{resnum}".strip()
    label = f"{chain}:{core}" if str(chain).strip() and core else core
    if dist is not None:
        label += f"({float(dist):.2f}A)"
    return label


def _classify_plip_interactions(interactions) -> dict[str, list]:
    buckets = {
        "hbonds": [],
        "hydrophobics": [],
        "pistackings": [],
        "salt_bridges": [],
        "halogens": [],
        "water_bridges": [],
        "metals": [],
    }
    for intxn in getattr(interactions, "all_itypes", []):
        class_name = intxn.__class__.__name__.lower()
        if "hbond" in class_name:
            buckets["hbonds"].append(intxn)
        elif "hydroph" in class_name:
            buckets["hydrophobics"].append(intxn)
        elif "pistack" in class_name:
            buckets["pistackings"].append(intxn)
        elif "salt" in class_name:
            buckets["salt_bridges"].append(intxn)
        elif "halogen" in class_name:
            buckets["halogens"].append(intxn)
        elif "water" in class_name:
            buckets["water_bridges"].append(intxn)
        elif "metal" in class_name:
            buckets["metals"].append(intxn)
    return buckets


def _interaction_score(counts: dict[str, int], weights: dict[str, float] | None = None) -> float:
    weights = weights or DEFAULT_PLIP_WEIGHTS
    mapping = {
        "hbonds": "hbond",
        "hydrophobics": "hydrophobic",
        "pistackings": "pistacking",
        "salt_bridges": "salt_bridge",
        "halogens": "halogen",
        "water_bridges": "water_bridge",
        "metals": "metal",
    }
    score = 0.0
    for bucket, weight_key in mapping.items():
        score += counts.get(bucket, 0) * float(weights.get(weight_key, 1.0))
    return round(score, 2)


# AutoDock/PDBQT atom-type column (cols 77+) — not the same as PDB element symbols.
_PDBQT_AD4_TYPE_TO_ELEMENT: dict[str, str] = {
    "C": "C",
    "A": "C",  # aromatic carbon
    "N": "N",
    "NA": "N",
    "NS": "N",
    "O": "O",
    "OA": "O",
    "OS": "O",
    "S": "S",
    "SA": "S",
    "H": "H",
    "HD": "H",
    "HS": "H",
    "P": "P",
    "F": "F",
    "CL": "CL",
    "BR": "BR",
    "I": "I",
    "B": "B",
}

_PLIP_SUPPORTED_ELEMENTS = frozenset({"C", "O", "N", "S", "H", "P", "F", "B", "CL", "BR", "I"})


def _extract_pdbqt_atom_type(line: str) -> str:
    """Return the AutoDock atom-type token from a PDBQT ATOM/HETATM line."""
    if len(line) <= 76:
        return ""
    tail = line[76:].strip()
    if not tail:
        return ""
    return tail.split()[0]


def _pdbqt_type_to_element(atom_type: str) -> str:
    """Map a PDBQT AutoDock atom type (or literal element) to an element symbol."""
    token = atom_type.strip().upper()
    if not token:
        return "C"
    if token in _PDBQT_AD4_TYPE_TO_ELEMENT:
        return _PDBQT_AD4_TYPE_TO_ELEMENT[token]
    if token in _PLIP_SUPPORTED_ELEMENTS:
        return token
    if len(token) == 1 and token in "CONSPFH":
        return token
    return token


def _pdbqt_has_unsupported_elements(pdbqt_path: Path, model_index: int = 0) -> list[str]:
    """Return element symbols in a pose that PLIP cannot model faithfully."""
    current_model = -1
    unsupported: set[str] = set()
    with open(pdbqt_path, encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("MODEL"):
                current_model += 1
                continue
            if line.startswith("ENDMDL") and current_model >= model_index:
                break
            if current_model == model_index and line.startswith(("ATOM", "HETATM")):
                element = _pdbqt_type_to_element(_extract_pdbqt_atom_type(line))
                if element.upper() not in _PLIP_SUPPORTED_ELEMENTS:
                    unsupported.add(element.upper())
    return sorted(unsupported)


#: Vina's flexible side-chain docking writes the receptor side-chains it was
#: allowed to move into the pose file, each wrapped in these markers. The
#: atoms between them are RECEPTOR atoms in their docked rotamer; they are not
#: part of the ligand, and a reader that takes them for ligand atoms is handed
#: two disconnected fragments.
PDBQT_FLEX_RES_BEGIN = "BEGIN_RES"
PDBQT_FLEX_RES_END = "END_RES"


def iter_pdbqt_model_atoms(
    pdbqt_path: Path, model_index: int = 0
) -> Iterator[tuple[str, bool]]:
    """Yield ``(line, is_flexible_residue)`` for one model's atom records.

    One state machine for the PDBQT model layout, so that every caller which
    has to tell the docked ligand from the moved receptor side-chains reads
    the file the same way. ``is_flexible_residue`` is True for atoms inside a
    ``BEGIN_RES``/``END_RES`` block.

    A file with no ``MODEL`` records has no model 0 and yields nothing, which
    is the behaviour every caller here was already built on.
    """
    current_model = -1
    in_flexible = False
    with open(pdbqt_path, encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("MODEL"):
                current_model += 1
                in_flexible = False
                continue
            if line.startswith("ENDMDL"):
                if current_model == model_index:
                    return
                in_flexible = False
                continue
            if line.startswith(PDBQT_FLEX_RES_BEGIN):
                in_flexible = True
                continue
            if line.startswith(PDBQT_FLEX_RES_END):
                in_flexible = False
                continue
            if current_model == model_index and line.startswith(("ATOM", "HETATM")):
                yield line, in_flexible


def _pdbqt_model_to_pdb(
    pdbqt_path: Path,
    output_pdb: Path,
    model_index: int = 0,
    *,
    drop_flexible_residues: bool = False,
) -> bool:
    """Write one pose model from a multi-model PDBQT to PDB.

    With ``drop_flexible_residues`` the ``BEGIN_RES``/``END_RES`` blocks are
    left out, so what is written is the ligand alone. Callers that want the
    ligand *as a molecule* need that; the default keeps every atom, because
    the complex PLIP is given is supposed to carry the moved side-chains.
    """
    lines: list[str] = []
    try:
        for line, in_flexible in iter_pdbqt_model_atoms(pdbqt_path, model_index):
            if in_flexible and drop_flexible_residues:
                continue
            element = _pdbqt_type_to_element(_extract_pdbqt_atom_type(line))
            if element.upper() not in _PLIP_SUPPORTED_ELEMENTS:
                element = "C"
            lines.append(f"{line[:66]:<76}{element:>2}\n")
        if not lines:
            return False
        output_pdb.parent.mkdir(parents=True, exist_ok=True)
        output_pdb.write_text("".join(lines), encoding="utf-8")
        return True
    except OSError:
        return False


def _pose_residue_key(ligand_pdb: Path) -> tuple[str, str, str] | None:
    """Return (resname, chain, resnum) of the docked pose written into the complex."""
    try:
        with open(ligand_pdb, encoding="utf-8") as handle:
            for line in handle:
                if line.startswith(("ATOM", "HETATM")):
                    return (
                        line[17:20].strip().upper(),
                        line[21:22].strip().upper(),
                        line[22:26].strip().lstrip("0"),
                    )
    except OSError:
        return None
    return None


def _select_pose_interaction_set(interaction_sets, pose_key: tuple[str, str, str] | None):
    """Pick the PLIP interaction set that belongs to the docked pose.

    08#5: the complex keeps every receptor line, so a receptor that still holds
    cofactors, ions or modified residues gives PLIP more than one ligand, and
    taking the first set reported a cofactor's contacts as the pose's — counts,
    residue lists, Interaction_Score and therefore the post-dock H-bond filter.
    PLIP keys its sets ``RESNAME:CHAIN:RESNUM``, so the pose is matched by the
    residue it was written with; when it cannot be identified the result is no
    contacts, never another ligand's.
    """
    keys = list(interaction_sets)
    if not keys:
        return None
    if pose_key is not None:
        resname, chain, resnum = pose_key
        exact = []
        by_resname = []
        for key in keys:
            parts = [part.strip().upper() for part in str(key).split(":")]
            if parts and parts[0] == resname:
                by_resname.append(key)
                if len(parts) == 3 and (not chain or parts[1] == chain) and parts[2].lstrip("0") == resnum:
                    exact.append(key)
        if len(exact) == 1:
            return exact[0]
        if len(by_resname) == 1:
            return by_resname[0]
        logger.warning(
            "PLIP found %s ligand(s) in the complex and none matches the docked pose "
            "(%s:%s:%s); reporting no interactions rather than another ligand's",
            len(keys),
            resname,
            chain or "?",
            resnum or "?",
        )
        return None
    if len(keys) > 1:
        logger.warning(
            "PLIP found %s ligands in the complex and the docked pose's residue could not "
            "be read; reporting no interactions rather than guessing",
            len(keys),
        )
        return None
    return keys[0]


def _analyze_plip_complex(
    receptor_pdb: str,
    ligand_pdb: Path,
    complex_pdb: Path,
    *,
    plip_weights: dict[str, float] | None = None,
) -> dict:
    from plip.structure.preparation import PDBComplex

    with (
        open(receptor_pdb, encoding="utf-8") as receptor_file,
        open(ligand_pdb, encoding="utf-8") as ligand_file,
        open(complex_pdb, "w", encoding="utf-8") as complex_file,
    ):
        for line in receptor_file:
            if not line.startswith(("END", "CONECT")):
                complex_file.write(line)
        for line in ligand_file:
            if line.startswith(("ATOM", "HETATM")):
                complex_file.write(line)

    atoms = PDBComplex()
    atoms.load_pdb(str(complex_pdb))
    atoms.analyze()

    buckets = {key: [] for key in ("hbonds", "hydrophobics", "pistackings", "salt_bridges", "halogens", "water_bridges", "metals")}
    if atoms.interaction_sets:
        ligand_key = _select_pose_interaction_set(
            atoms.interaction_sets, _pose_residue_key(ligand_pdb)
        )
        if ligand_key is not None:
            buckets = _classify_plip_interactions(atoms.interaction_sets[ligand_key])

    def _res_list(items: list) -> str:
        return sanitize_interaction_field(sorted({_residue_label(item) for item in items if _residue_label(item)}))

    counts = {key: len(items) for key, items in buckets.items()}
    total_contacts = sum(counts.values())
    return {
        "Num_H_Bonds": counts["hbonds"],
        "H_Bond_Residues": _res_list(buckets["hbonds"]),
        "Num_Hydrophobic": counts["hydrophobics"],
        "Hydrophobic_Residues": _res_list(buckets["hydrophobics"]),
        "Num_Pi_Stacking": counts["pistackings"],
        "Pi_Stacking_Residues": _res_list(buckets["pistackings"]),
        "Num_Salt_Bridges": counts["salt_bridges"],
        "Salt_Bridge_Residues": _res_list(buckets["salt_bridges"]),
        "Num_Halogen": counts["halogens"],
        "Halogen_Residues": _res_list(buckets["halogens"]),
        "Num_Water_Bridges": counts["water_bridges"],
        "Water_Bridge_Residues": _res_list(buckets["water_bridges"]),
        "Num_Metal": counts["metals"],
        "Metal_Residues": _res_list(buckets["metals"]),
        "Num_Total_Contacts": total_contacts,
        "Weighted_Contact_Count": _interaction_score(counts, plip_weights),
        "Interaction_Score": _interaction_score(counts, plip_weights),
    }


def parse_residue_tokens(cell) -> list[str]:
    """Parse comma-separated PLIP residue tokens from a CSV cell."""
    if pd.isna(cell):
        return []
    val_str = str(cell).strip()
    if val_str.lower() in {"none", "nan", ""} or "c++ abort" in val_str.lower():
        return []
    parsed: list[str] = []
    for token in val_str.split(","):
        token = token.strip()
        if not token or token.lower() == "none":
            continue
        res_id = token.split("(")[0].strip()
        if res_id:
            parsed.append(res_id)
    return parsed


def match_plip_rows(
    plip_df: pd.DataFrame,
    ligand_id: str,
    receptor: str | None = None,
    *,
    pose_ligand_id: str | None = None,
) -> pd.DataFrame:
    """Return PLIP rows for a ligand id.

    Match order:
    1. Exact ``pose_ligand_id`` (pre-collapse / docked PDBQT stem) when provided
    2. Exact ``ligand_id``
    3. Known enum-suffix children of ``ligand_id`` (not bare ``startswith``)
    4. Legacy ``{ligand_id}_{receptor}`` compound key when receptor is set
    """
    from docking_pro.export.ligand_provenance import is_enumerant_of

    if plip_df.empty or "Ligand" not in plip_df.columns:
        return plip_df.iloc[0:0]
    ligand_id = str(ligand_id)
    ligands = plip_df["Ligand"].astype(str)

    match = plip_df.iloc[0:0]
    pose_id = str(pose_ligand_id).strip() if pose_ligand_id else ""
    if pose_id:
        match = plip_df[ligands == pose_id]
    if match.empty:
        match = plip_df[ligands == ligand_id]
    if match.empty:
        match = plip_df[ligands.map(lambda name: is_enumerant_of(ligand_id, name) and name != ligand_id)]
    if match.empty and receptor:
        legacy_key = f"{ligand_id}_{receptor}"
        match = plip_df[ligands == legacy_key]
    if receptor and "Receptor" in plip_df.columns and not match.empty:
        match = match[match["Receptor"].astype(str) == str(receptor)]
    return match


def _run_plip_analysis_impl(
    receptor_pdb: str,
    docked_ligand_pdbqt: str,
    output_csv: str | Path | None = None,
    *,
    run_id: str | None = None,
    run_timestamp: str | None = None,
    merge_mode: str = "additive",
    target_display_name: str | None = None,
    ligand_display_name: str | None = None,
    max_poses: int = 1,
    plip_weights: dict[str, float] | None = None,
) -> dict | None:
    """Run PLIP in the current process (internal helper)."""
    output_csv = Path(output_csv) if output_csv else rel("results", "interaction_profile.csv")
    pdbqt_path = Path(docked_ligand_pdbqt)
    unsupported = _pdbqt_has_unsupported_elements(pdbqt_path, model_index=0)
    if unsupported:
        logger.warning(
            "Skipping PLIP for %s — unsupported elements %s (PLIP requires standard organic atoms)",
            pdbqt_path.name,
            ", ".join(unsupported),
        )
        return None
    stem = pdbqt_path.stem
    temp_prefix = stem.split("_docked")[0] if "_docked" in stem else stem.split("_")[0]
    ligand_record_name = ligand_display_name or temp_prefix
    target_name = target_display_name or Path(receptor_pdb).stem

    # 08#8: these files used to be `results/temp_<temp_prefix>_*`, and the prefix
    # collides - `lig_1` and `lig_2` both reduce to `lig` - so two analyses of
    # different ligands shared one set of pose files. The cleanup below then
    # globbed `temp_<prefix>_pose*.pdb` and deleted the other call's poses.
    # Sequential station runs never noticed; `plip_backfill.backfill_missing_plip`
    # can run while a station run is profiling, and that pairing yields
    # interactions computed from the wrong pose. A private directory per call
    # removes both the sharing and the destructive glob. `temp_prefix` stays as
    # the fallback ligand record name, which is all it is still used for.
    temp_dir = Path(tempfile.mkdtemp(prefix="plip_"))
    temp_ligand_pdb = temp_dir / "ligand.pdb"
    temp_complex_pdb = temp_dir / f"{target_name}_complex.pdb"

    try:
        pose_limit = max(1, int(max_poses))
        pose_stats: list[dict] = []
        for pose_index in range(pose_limit):
            pose_pdb = temp_dir / f"pose{pose_index}.pdb"
            if pose_index == 0 and not _pdbqt_model_to_pdb(pdbqt_path, pose_pdb, model_index=0):
                with open(pdbqt_path, encoding="utf-8") as fin, open(temp_ligand_pdb, "w", encoding="utf-8") as fout:
                    for line in fin:
                        if line.startswith("ENDMDL"):
                            break
                        if line.startswith(("ATOM", "HETATM")):
                            element = _pdbqt_type_to_element(_extract_pdbqt_atom_type(line))
                            if element.upper() not in _PLIP_SUPPORTED_ELEMENTS:
                                element = "C"
                            fout.write(f"{line[:66]:<76}{element:>2}\n")
                pose_pdb = temp_ligand_pdb
            elif pose_index > 0 and not _pdbqt_model_to_pdb(pdbqt_path, pose_pdb, model_index=pose_index):
                break
            stats = _analyze_plip_complex(
                receptor_pdb,
                pose_pdb,
                temp_complex_pdb,
                plip_weights=plip_weights,
            )
            stats["Pose_Index"] = pose_index + 1
            pose_stats.append(stats)

        if not pose_stats:
            raise ValueError("No poses available for PLIP")

        primary = pose_stats[0]
        best_interaction = max(pose_stats, key=lambda item: item.get("Interaction_Score", 0))
        interaction_data = {
            "Receptor": target_name,
            "Ligand": ligand_record_name,
            "PLIP_Status": "ok",
            "PLIP_Error": "",
            **{k: v for k, v in primary.items() if not k.startswith("Pose_")},
            "Best_Interaction_Pose": best_interaction.get("Pose_Index", 1),
            "Best_Interaction_Score": best_interaction.get("Interaction_Score", 0),
            "Poses_Analyzed": len(pose_stats),
            "Consensus_Contacts": sanitize_interaction_field(
                _consensus_residues(pose_stats) if len(pose_stats) > 1 else []
            ),
        }
        interaction_data["Key_Interactions"] = key_interactions_from_row(interaction_data)
        if run_id:
            interaction_data["run_id"] = run_id
        if run_timestamp:
            interaction_data["run_timestamp"] = run_timestamp

        output_csv.parent.mkdir(parents=True, exist_ok=True)
        df_new = pd.DataFrame([interaction_data])
        if output_csv.exists() and merge_mode == "additive":
            df_old = pd.read_csv(output_csv)
            df_old = df_old[~((df_old["Receptor"] == target_name) & (df_old["Ligand"] == ligand_record_name))]
            df_all = pd.concat([df_old, df_new], ignore_index=True)
        elif output_csv.exists():
            # 08#7: a non-additive policy means this run's results only. Keeping
            # every older row made "replace" identical to "additive", so the
            # heatmap and the post-dock filter still saw previous runs.
            df_old = pd.read_csv(output_csv)
            df_old = df_old[~((df_old["Receptor"] == target_name) & (df_old["Ligand"] == ligand_record_name))]
            if run_id and "run_id" in df_old.columns:
                df_old = df_old[df_old["run_id"].astype(str) == str(run_id)]
            else:
                df_old = df_old.iloc[0:0]
            df_all = pd.concat([df_old, df_new], ignore_index=True)
        else:
            df_all = df_new
        df_all.to_csv(output_csv, index=False)
        logger.info("PLIP profile saved for %s (score=%s)", ligand_record_name, interaction_data.get("Interaction_Score"))
        return interaction_data

    except Exception as exc:
        logger.warning("PLIP analysis skipped for %s: %s", ligand_record_name, exc)
        failure = {
            "Receptor": target_name,
            "Ligand": ligand_record_name,
            "PLIP_Status": "failed",
            "PLIP_Error": str(exc),
            "Key_Interactions": "None",
            "Num_Total_Contacts": 0,
            "Interaction_Score": 0.0,
        }
        if run_id:
            failure["run_id"] = run_id
        if run_timestamp:
            failure["run_timestamp"] = run_timestamp
        try:
            output_csv.parent.mkdir(parents=True, exist_ok=True)
            df_new = pd.DataFrame([failure])
            if output_csv.exists():
                df_old = pd.read_csv(output_csv)
                df_old = df_old[~((df_old["Receptor"] == target_name) & (df_old["Ligand"] == ligand_record_name))]
                df_all = pd.concat([df_old, df_new], ignore_index=True)
            else:
                df_all = df_new
            df_all.to_csv(output_csv, index=False)
        except OSError:
            pass
        return failure

    finally:
        # The whole private directory goes, so nothing can reach another call's
        # files (08#8).
        shutil.rmtree(temp_dir, ignore_errors=True)


def _plip_subprocess_result(
    receptor_pdb: str,
    docked_ligand_pdbqt: str,
    output_csv: str | Path | None,
    *,
    run_id: str | None,
    run_timestamp: str | None,
    merge_mode: str,
    target_display_name: str | None,
    ligand_display_name: str | None,
    max_poses: int,
    plip_weights: dict[str, float] | None,
) -> dict | None:
    """Run PLIP in a fresh Python process to avoid Vina SWIG conflicts."""
    payload = {
        "receptor_pdb": receptor_pdb,
        "docked_ligand_pdbqt": docked_ligand_pdbqt,
        "output_csv": str(output_csv) if output_csv is not None else None,
        "run_id": run_id,
        "run_timestamp": run_timestamp,
        "merge_mode": merge_mode,
        "target_display_name": target_display_name,
        "ligand_display_name": ligand_display_name,
        "max_poses": max_poses,
        "plip_weights": plip_weights,
    }
    worker_code = """
import json, os, sys
os.environ["_DOCKING_PRO_PLIP_WORKER"] = "1"
payload = json.loads(sys.argv[1])
from docking_pro.pipeline.analysis import _run_plip_analysis_impl
result = _run_plip_analysis_impl(
    payload["receptor_pdb"],
    payload["docked_ligand_pdbqt"],
    payload["output_csv"],
    run_id=payload["run_id"],
    run_timestamp=payload["run_timestamp"],
    merge_mode=payload["merge_mode"],
    target_display_name=payload["target_display_name"],
    ligand_display_name=payload["ligand_display_name"],
    max_poses=payload["max_poses"],
    plip_weights=payload["plip_weights"],
)
print(json.dumps(result))
"""
    from docking_pro.pipeline.cancel import (
        PipelineCancelledError,
        check_cancelled,
        clear_subprocess,
        is_cancelled,
        register_subprocess,
        terminate_subprocess_tree,
    )

    check_cancelled()
    # 08#4: the loop below polls without reading, so with pipes a PLIP run that
    # writes more than one pipe buffer (~64 KiB) blocks on write, is killed at
    # the 600 s deadline, and its result is lost - once per ligand. Files never
    # fill, so the child always runs to completion.
    with tempfile.TemporaryDirectory(prefix="plip_io_") as io_dir:
        stdout_path = Path(io_dir) / "stdout.txt"
        stderr_path = Path(io_dir) / "stderr.txt"
        with (
            open(stdout_path, "w", encoding="utf-8") as stdout_handle,
            open(stderr_path, "w", encoding="utf-8") as stderr_handle,
        ):
            proc = subprocess.Popen(
                [sys.executable, "-c", worker_code, json.dumps(payload)],
                stdout=stdout_handle,
                stderr=stderr_handle,
                text=True,
                env=python_worker_env(),
                start_new_session=True,
            )
            register_subprocess(proc)
            deadline = time.time() + 600
            try:
                while proc.poll() is None:
                    if is_cancelled():
                        terminate_subprocess_tree(proc, wait_timeout=5)
                        raise PipelineCancelledError("Docking run cancelled by user")
                    if time.time() > deadline:
                        terminate_subprocess_tree(proc, wait_timeout=5)
                        logger.warning("PLIP subprocess timed out for %s", docked_ligand_pdbqt)
                        return None
                    time.sleep(0.2)
                proc.wait()
            finally:
                clear_subprocess()
        stdout = stdout_path.read_text(encoding="utf-8", errors="replace")
        stderr = stderr_path.read_text(encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        logger.warning(
            "PLIP subprocess failed for %s (rc=%s): %s",
            docked_ligand_pdbqt,
            proc.returncode,
            (stderr or "").strip() or (stdout or "").strip(),
        )
        return None
    lines = [line for line in (stdout or "").splitlines() if line.strip()]
    if not lines:
        return None
    try:
        return json.loads(lines[-1])
    except json.JSONDecodeError:
        logger.warning("PLIP subprocess returned invalid JSON for %s", docked_ligand_pdbqt)
        return None


def run_plip_analysis(
    receptor_pdb: str,
    docked_ligand_pdbqt: str,
    output_csv: str | Path | None = None,
    *,
    run_id: str | None = None,
    run_timestamp: str | None = None,
    merge_mode: str = "additive",
    target_display_name: str | None = None,
    ligand_display_name: str | None = None,
    max_poses: int = 1,
    plip_weights: dict[str, float] | None = None,
) -> dict | None:
    """Profile protein-ligand interactions with PLIP."""
    if os.environ.get("_DOCKING_PRO_PLIP_WORKER") == "1":
        return _run_plip_analysis_impl(
            receptor_pdb,
            docked_ligand_pdbqt,
            output_csv,
            run_id=run_id,
            run_timestamp=run_timestamp,
            merge_mode=merge_mode,
            target_display_name=target_display_name,
            ligand_display_name=ligand_display_name,
            max_poses=max_poses,
            plip_weights=plip_weights,
        )

    import importlib.util

    if importlib.util.find_spec("plip") is None:
        logger.warning("PLIP is not installed; skipping interaction profiling")
        return None

    return _plip_subprocess_result(
        receptor_pdb,
        docked_ligand_pdbqt,
        output_csv,
        run_id=run_id,
        run_timestamp=run_timestamp,
        merge_mode=merge_mode,
        target_display_name=target_display_name,
        ligand_display_name=ligand_display_name,
        max_poses=max_poses,
        plip_weights=plip_weights,
    )


def _consensus_residues(pose_stats: list[dict], min_poses: int = 2) -> list[str]:
    """Residues appearing in multiple pose analyses (high-confidence contacts)."""
    from collections import Counter

    counter: Counter[str] = Counter()
    residue_columns = (
        "H_Bond_Residues",
        "Hydrophobic_Residues",
        "Pi_Stacking_Residues",
        "Salt_Bridge_Residues",
        "Halogen_Residues",
        "Water_Bridge_Residues",
        "Metal_Residues",
    )
    for stats in pose_stats:
        seen_in_pose: set[str] = set()
        for column in residue_columns:
            raw = str(stats.get(column, "None"))
            if raw.lower() in {"none", ""}:
                continue
            for token in raw.split(","):
                residue = token.strip().split("(")[0].strip()
                if residue:
                    seen_in_pose.add(residue)
        for residue in seen_in_pose:
            counter[residue] += 1
    return sorted(res for res, count in counter.items() if count >= min_poses)


def set_publication_style() -> None:
    """Apply clean, standard formatting for publication-grade figures."""
    import matplotlib.pyplot as plt
    import seaborn as sns

    plt.rcParams.update(
        {
            "font.family": "serif",
            "font.serif": ["Times New Roman", "DejaVu Serif"],
            "font.size": 11,
            "axes.labelsize": 12,
            "axes.titlesize": 13,
            "axes.linewidth": 1.2,
            "xtick.labelsize": 10,
            "ytick.labelsize": 10,
            "legend.fontsize": 10,
            "figure.dpi": 300,
            "savefig.bbox": "tight",
            "savefig.format": "png",
        }
    )
    sns.set_style("ticks")


def _pdb_element_field(element: str) -> str:
    """Right-justify a one- or two-character element symbol in PDB columns 77–78."""
    token = (element or "C").strip()
    if not token:
        token = "C"
    if len(token) >= 2:
        return token[:2].upper()
    return f"{token.upper():>2}"


def _pdbqt_line_to_pdb(line: str) -> str:
    element = _pdbqt_type_to_element(_extract_pdbqt_atom_type(line))
    return f"{line[:66]:<76}{_pdb_element_field(element)}\n"


def coordinate_fallback_rmsd(mol1, mol2) -> float | None:
    """RMSD only when heavy-atom element counts and order match 1:1.

    Nearest-neighbor pairing can invent a low RMSD after template assignment
    fails. Incomplete or ambiguous correspondence returns None.
    """
    try:
        conf1 = mol1.GetConformer(0)
        conf2 = mol2.GetConformer(0)
    except Exception:
        return None

    atoms1 = [
        (atom.GetSymbol(), conf1.GetAtomPosition(atom.GetIdx()))
        for atom in mol1.GetAtoms()
        if atom.GetSymbol() != "H"
    ]
    atoms2 = [
        (atom.GetSymbol(), conf2.GetAtomPosition(atom.GetIdx()))
        for atom in mol2.GetAtoms()
        if atom.GetSymbol() != "H"
    ]
    if not atoms1 or not atoms2:
        return None
    if len(atoms1) != len(atoms2):
        return None
    symbols1 = [symbol for symbol, _ in atoms1]
    symbols2 = [symbol for symbol, _ in atoms2]
    if Counter(symbols1) != Counter(symbols2):
        return None
    if symbols1 != symbols2:
        return None

    squared_distances = [
        (pos1.x - pos2.x) ** 2 + (pos1.y - pos2.y) ** 2 + (pos1.z - pos2.z) ** 2
        for (_, pos1), (_, pos2) in zip(atoms1, atoms2)
    ]
    return float(np.sqrt(np.mean(squared_distances)))


def native_ligand_selector(
    resname: str,
    native_chain: str | None = None,
    native_resnum: int | None = None,
) -> Select:
    wanted_resname = str(resname or "").strip()
    wanted_chain = str(native_chain).strip() if native_chain else None
    wanted_resnum = int(native_resnum) if native_resnum is not None else None

    class LigandSelect(Select):
        def accept_residue(self, residue):
            if residue.get_resname().strip() != wanted_resname:
                return False
            _hetflag, resseq, _icode = residue.id
            if wanted_resnum is not None and int(resseq) != wanted_resnum:
                return False
            if wanted_chain:
                chain = residue.get_parent()
                chain_id = getattr(chain, "id", "")
                if str(chain_id).strip() != wanted_chain:
                    return False
            return True

    return LigandSelect()


def calculate_docking_rmsd(
    docked_pdbqt_path: str | Path,
    native_pdb_path: str | Path,
    resname: str,
    ref_smiles: str | None = None,
    native_chain: str | None = None,
    native_resnum: int | None = None,
) -> float | None:
    """Extract one native ligand instance and compute heavy-atom RMSD vs top pose."""
    temp_native_pdb = None
    temp_docked_pdb = None
    try:
        native_handle = tempfile.NamedTemporaryFile(
            prefix="rmsd_native_", suffix=".pdb", delete=False
        )
        docked_handle = tempfile.NamedTemporaryFile(
            prefix="rmsd_docked_", suffix=".pdb", delete=False
        )
        temp_native_pdb = Path(native_handle.name)
        temp_docked_pdb = Path(docked_handle.name)
        native_handle.close()
        docked_handle.close()

        parser = PDBParser(QUIET=True)
        structure = parser.get_structure("native", str(native_pdb_path))
        selector = native_ligand_selector(resname, native_chain, native_resnum)
        io = PDBIO()
        io.set_structure(structure)
        io.save(str(temp_native_pdb), selector)

        with (
            open(docked_pdbqt_path, encoding="utf-8") as fin,
            open(temp_docked_pdb, "w", encoding="utf-8") as fout,
        ):
            for line in fin:
                if line.startswith("ENDMDL"):
                    break
                if line.startswith(("ATOM", "HETATM")):
                    fout.write(_pdbqt_line_to_pdb(line))
                elif line.startswith(("TER", "CONECT")):
                    fout.write(line)

        native_mol = Chem.MolFromPDBFile(str(temp_native_pdb), removeHs=True)
        docked_mol = Chem.MolFromPDBFile(str(temp_docked_pdb), removeHs=True)
        if native_mol is None or docked_mol is None:
            return None

        # CalcRMS, never GetBestRMS. GetBestRMS *superimposes* the probe onto the
        # reference before measuring, so it reports conformational similarity with
        # position discarded: a pose in the wrong pocket, 28 A from the crystal
        # ligand, comes back as 0.067 A and passes the < 2 A docking-power
        # criterion. CalcRMS is symmetry-aware but does not move either molecule,
        # which is what redocking accuracy means. Do not "simplify" this back.
        if ref_smiles:
            try:
                template = Chem.MolFromSmiles(ref_smiles)
                if template is not None:
                    template = Chem.RemoveHs(template)
                    native_assigned = AllChem.AssignBondOrdersFromTemplate(template, native_mol)
                    docked_assigned = AllChem.AssignBondOrdersFromTemplate(template, docked_mol)
                    return float(rdMolAlign.CalcRMS(docked_assigned, native_assigned))
            except Exception as exc:
                # Reported, never swallowed: these three paths have materially
                # different reliability and used to be indistinguishable in the
                # one column they all report into.
                logger.warning(
                    "RMSD %s: template-assigned path failed (%s); falling back to "
                    "perceived bond orders",
                    resname,
                    exc,
                )

        try:
            return float(rdMolAlign.CalcRMS(docked_mol, native_mol))
        except Exception as exc:
            logger.warning(
                "RMSD %s: symmetry-aware path failed (%s); falling back to "
                "coordinate comparison",
                resname,
                exc,
            )

        fallback = coordinate_fallback_rmsd(docked_mol, native_mol)
        if fallback is None:
            logger.warning(
                "RMSD %s: no path could measure this pose; reporting no RMSD", resname
            )
        return fallback

    except Exception as exc:
        logger.warning("RMSD calculation failed: %s", exc)
        return None

    finally:
        for path in (temp_native_pdb, temp_docked_pdb):
            if path is not None and path.exists():
                try:
                    path.unlink()
                except OSError:
                    pass


def _primary_score_column(df: pd.DataFrame, scoring_engine: str = "vina") -> tuple[str, str]:
    """Return ``(column, label)`` for the score a run is ranked on.

    Direction differs by column (CNN affinity: higher is better); sort with
    ``shared.score_direction.sort_best_first``, never a bare ``sort_values``.
    """
    from docking_pro.shared.score_direction import CNN_SCORE_COLUMN, primary_score_column, score_label

    column = primary_score_column(df, scoring_engine)
    if column != CNN_SCORE_COLUMN:
        column = "best_affinity"
    return column, score_label(column)


def plot_binding_affinities(
    results_df: pd.DataFrame,
    target_name: str = "Target",
    output_path: str | Path | None = None,
    scoring_engine: str = "vina",
) -> None:
    """Generate vertical bar plots of docking / ranking scores."""
    import seaborn as sns
    from matplotlib.figure import Figure

    output_path = Path(output_path) if output_path else rel("figures", "affinities.png")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    score_col, ylabel = _primary_score_column(results_df, scoring_engine)
    if score_col not in results_df.columns:
        score_col = "best_affinity"
        ylabel = "Docking score (kcal/mol)"

    df = results_df.copy()
    if "success" in df.columns:
        df = df[df["success"].astype(bool)]
    scores = pd.to_numeric(df[score_col], errors="coerce")
    valid = scores.notna() & np.isfinite(scores)
    df = df.loc[valid].copy()
    scores = scores.loc[valid]
    if df.empty:
        return

    # Best binder on the left for both engines (CNN affinity sorts descending).
    from docking_pro.shared.score_direction import sort_best_first

    df = sort_best_first(df, score_column=score_col, tiebreak=False)
    scores = pd.to_numeric(df[score_col], errors="coerce")

    n = len(df)
    if n == 1:
        fig_w, fig_h, bar_width = 4.0, 3.6, 0.36
    else:
        fig_w = max(5.0, min(12.0, 0.85 * n + 3.0))
        fig_h = 4.5
        bar_width = min(0.65, 0.8)

    fig = Figure(figsize=(fig_w, fig_h))
    ax = fig.subplots()
    colors = sns.color_palette("viridis", n)
    x_pos = np.arange(n)

    bars = ax.bar(
        x_pos,
        scores,
        color=colors,
        edgecolor="black",
        linewidth=0.8,
        width=bar_width,
    )
    # Mark the bars whose top-ranked pose failed physical validity: hatched,
    # red-edged, glyph on the label. The bar stays — never drop or reorder a
    # result because of a validity failure — but it cannot look like the others.
    from docking_pro.pipeline.pose_validity import (
        POSE_INVALID_FIGURE_GLYPH,
        failures_by_ligand,
        figure_caption_line,
    )

    flagged = failures_by_ligand(df)
    if flagged:
        for bar, name in zip(bars, df["ligand_name"].astype(str)):
            if name in flagged:
                bar.set_hatch("xx")
                bar.set_edgecolor("#c0392b")
                bar.set_linewidth(1.6)

    ax.set_xticks(x_pos)
    ax.set_xticklabels(
        [
            f"{name}{POSE_INVALID_FIGURE_GLYPH}" if name in flagged else name
            for name in df["ligand_name"].astype(str)
        ],
        rotation=0 if n <= 4 else 45,
        ha="center" if n <= 4 else "right",
    )

    if n == 1:
        ax.set_xlim(-1.5, 1.5)
    else:
        ax.set_xlim(-0.5, n - 0.5)

    for bar, val in zip(bars, scores):
        if pd.isna(val):
            continue
        label_y = float(val) - 0.15 if float(val) < 0 else float(val) + 0.12
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            label_y,
            f"{float(val):.2f}",
            ha="center",
            va="top" if float(val) < 0 else "bottom",
            fontsize=9,
            fontweight="semibold",
        )

    ax.set_ylabel(ylabel, fontweight="medium")
    ax.set_xlabel("Evaluated Compounds", fontweight="medium")
    ax.set_title(f"Docking score profile: {target_name}", fontweight="bold", pad=16)
    sns.despine(ax=ax, top=True, right=True)
    ax.axhline(0, color="#444444", linewidth=0.8, linestyle="-", alpha=0.55, zorder=0)
    ax.yaxis.grid(True, linestyle="--", alpha=0.5, color="grey")
    ax.set_axisbelow(True)

    score_min = float(scores.min())
    score_max = float(scores.max())
    span = max(0.5, score_max - score_min)
    pad_low = max(0.45, span * 0.12, abs(score_min) * 0.06)
    pad_high = max(0.35, span * 0.08)
    # Bars grow from zero: keep zero in view for positive (CNN pK) scores too.
    ax.set_ylim(min(0.0, score_min - pad_low), max(0.5, score_max + pad_high))

    caption = figure_caption_line(flagged)
    if caption:
        fig.text(0.5, 0.005, caption, ha="center", va="bottom", fontsize=6.5,
                 wrap=True, color="#c0392b")

    fig.tight_layout(pad=1.2, rect=(0, 0.06, 1, 1) if caption else None)
    fig.savefig(output_path, dpi=300, bbox_inches="tight", pad_inches=0.35, facecolor="white")


def generate_summary_report(
    screening_results: dict[str, pd.DataFrame],
    admet_df: pd.DataFrame,
    rmsd_results: dict[str, float] | None = None,
    output_path: str | Path | None = None,
    include_ligands: list[str] | None = None,
    project_name: str = "Docking Study",
    pre_dock_skips: list[str] | None = None,
    scoring_engine: str = "vina",
    rmsd_unavailable: Mapping[str, str] | None = None,
) -> str:
    """Write a text summary of screening, ADMET, and optional RMSD results.

    *rmsd_unavailable* is keyed as *rmsd_results* is and says why a reference
    ligand has no number.  Somebody who docked a molecule whose crystal pose
    they already know came here to read a verdict; printing nothing at all is
    the one answer they cannot tell from a broken install.
    """
    output_path = Path(output_path) if output_path else rel("results", "summary_report.txt")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    rmsd_results = rmsd_results or {}
    rmsd_unavailable = rmsd_unavailable or {}
    include_set = set(include_ligands) if include_ligands else None

    if include_set is not None:
        from docking_pro.export.ligand_provenance import resolve_parent_ligand_id

        wanted = {str(name) for name in include_set}
        wanted_parents = {resolve_parent_ligand_id(name) for name in wanted}

        def _summary_name_wanted(name: object) -> bool:
            token = str(name)
            return token in wanted or resolve_parent_ligand_id(token) in wanted_parents

        scoped_results: dict[str, pd.DataFrame] = {}
        for target_name, df in screening_results.items():
            if df is not None and not df.empty and "ligand_name" in df.columns:
                scoped_results[target_name] = df[df["ligand_name"].map(_summary_name_wanted)]
            else:
                scoped_results[target_name] = df
        screening_results = scoped_results
        if admet_df is not None and not admet_df.empty and "Name" in admet_df.columns:
            admet_df = admet_df[admet_df["Name"].map(_summary_name_wanted)]

    lines = [
        "=" * 70,
        f"  {project_name.upper()} - SUMMARY REPORT",
        "=" * 70,
        "",
    ]

    for target_name, df in screening_results.items():
        lines.append(f"\n[TARGET] {target_name}")
        lines.append("-" * 50)
        if df is None or df.empty:
            lines.append("  (no results)")
            continue

        score_col, score_label = _primary_score_column(df, scoring_engine)
        if score_col not in df.columns:
            score_col = "best_affinity"
            score_label = "Vina Score (kcal/mol)"
        # Best first, so iloc[0] below is the best binder for either engine.
        from docking_pro.shared.score_direction import sort_best_first

        df_sorted = sort_best_first(df, score_column=score_col)

        # 08#9: the scores are coerced once, here, and every line below reads
        # this Series rather than the raw cells. Two shapes used to abort the
        # whole report instead of printing one [FAIL] line:
        #   * an engine failure path that writes a frame with no score column at
        #     all (only `ligand_name` and `error`) - `row.get` then returned None
        #     and `np.isfinite(None)` raised TypeError;
        #   * a non-numeric cell such as "n/a", which makes the column object
        #     dtype and raises the same way.
        # A missing column is treated as "no ligand has a score", which is what
        # such a frame means.
        if score_col in df_sorted.columns:
            scores = pd.to_numeric(df_sorted[score_col], errors="coerce")
        else:
            scores = pd.Series(np.nan, index=df_sorted.index, dtype="float64")

        for idx, row in df_sorted.iterrows():
            ligand_name = row["ligand_name"]
            affinity = scores.loc[idx]
            row_success = bool(row.get("success", True)) if "success" in df_sorted.columns else True
            if (not row_success) or (not np.isfinite(affinity)):
                err = str(row.get("error", "") if "error" in df_sorted.columns else "")
                detail = f" ({err[:40]})" if err else ""
                lines.append(f"  [FAIL] {ligand_name:<25} docking failed{detail}")
                continue

            rmsd_key = f"{target_name}_{ligand_name}"
            if rmsd_key in rmsd_results:
                rmsd_str = f" | RMSD: {rmsd_results[rmsd_key]:.2f} Å"
            elif rmsd_key in rmsd_unavailable:
                rmsd_str = rmsd_summary_suffix(str(rmsd_unavailable[rmsd_key]))
            else:
                rmsd_str = ""
            lines.append(f"        {ligand_name:<25} {score_label} = {affinity:.2f}{rmsd_str}")

        finite_df = df_sorted[np.isfinite(scores)] if not df_sorted.empty else df_sorted
        if not finite_df.empty:
            best = finite_df.iloc[0]
            # Reading the raw cell here raised `ValueError: Unknown format code
            # 'f'` on a numeric string, which the mask above accepts (08#9).
            best_score = scores.loc[finite_df.index[0]]
            lines.append(
                f"\n  => Best binder: {best['ligand_name']} ({score_label} = {best_score:.2f})"
            )
        elif not df_sorted.empty:
            lines.append("\n  => No successful dockings for this target.")

    if pre_dock_skips:
        lines.extend(["\n" + "=" * 70, "  PRE-DOCK FILTER (SKIPPED LIGANDS)", "=" * 70])
        for message in pre_dock_skips:
            lines.append(f"  [SKIP] {message}")

    if admet_df is not None and not admet_df.empty:
        lines.extend(["\n" + "=" * 70, "  ADMET PROFILE", "=" * 70])
        for _, row in admet_df.iterrows():
            lines.append(
                f"\n  {row['Name']:<25} | "
                f"MW={row['MW']:.0f}  LogP={row['LogP']:.2f}  "
                f"QED={row['QED']:.3f}  "
                f"Lipinski={'PASS' if row['Lipinski'] else 'FAIL'}"
            )

    report = "\n".join(lines)
    output_path.write_text(report, encoding="utf-8")
    logger.info("Summary report saved to %s", output_path)
    return report


def generate_interaction_heatmap(
    csv_path: str | Path | None = None,
    output_dir: str | Path | None = None,
    include_ligands: list[str] | None = None,
) -> None:
    """Build publication-ready heatmaps from a PLIP interaction CSV."""
    import seaborn as sns
    from matplotlib.figure import Figure

    csv_path = Path(csv_path) if csv_path else rel("results", "interaction_profile.csv")
    output_dir = Path(output_dir) if output_dir else rel("results", "plots")
    output_dir.mkdir(parents=True, exist_ok=True)

    if not csv_path.exists():
        logger.warning("Interaction profile not found: %s", csv_path)
        return

    try:
        df = pd.read_csv(csv_path)
    except Exception as exc:
        logger.warning("Could not read interaction profile %s: %s", csv_path, exc)
        return

    if df.empty:
        return

    if include_ligands and "Ligand" in df.columns:
        include_set = set(include_ligands)
        scoped_frames = [match_plip_rows(df, ligand_id) for ligand_id in include_set]
        df = pd.concat(scoped_frames, ignore_index=True).drop_duplicates() if scoped_frames else df.iloc[0:0]
        if df.empty:
            logger.warning("No interaction rows match selected ligands")
            return

    residue_cols = [col for col in df.columns if col.endswith("_Residues")]
    if not residue_cols:
        return

    def get_residue_sort_key(res_name: str) -> tuple:
        match = re.search(r"\d+", res_name)
        if match:
            return (int(match.group()), res_name)
        return (9999, res_name)

    for receptor in df["Receptor"].unique():
        sub_df = df[df["Receptor"] == receptor]
        matrix_data: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for ligand in sub_df["Ligand"].unique():
            matrix_data[ligand] = defaultdict(int)

        for _, row in sub_df.iterrows():
            ligand = row["Ligand"]
            for col in residue_cols:
                for res in parse_residue_tokens(row[col]):
                    matrix_data[ligand][res] += 1

        matrix_df = pd.DataFrame.from_dict(matrix_data, orient="index").fillna(0).astype(int)
        if matrix_df.empty or matrix_df.shape[1] == 0:
            continue

        max_val = int(matrix_df.values.max())
        if max_val == 0:
            continue

        sorted_cols = sorted(matrix_df.columns, key=get_residue_sort_key)
        matrix_df = matrix_df[sorted_cols]
        n_rows, n_cols = matrix_df.shape
        figsize = (max(8, n_cols * 0.6), max(5, n_rows * 0.5))
        output_path = output_dir / f"{receptor}_interaction_heatmap.png"

        try:
            from matplotlib.colors import BoundaryNorm, ListedColormap

            boundaries = list(range(0, max_val + 2))
            n_bins = max_val + 1
            cmap = ListedColormap(sns.color_palette("Blues", n_colors=n_bins))
            norm = BoundaryNorm(boundaries, ncolors=n_bins)
            fig = Figure(figsize=figsize)
            ax = fig.subplots()
            sns.heatmap(
                matrix_df,
                cmap=cmap,
                norm=norm,
                annot=True,
                fmt="d",
                linewidths=1.0,
                linecolor="lightgrey",
                square=True,
                cbar_kws={
                    "shrink": 0.6,
                    "label": "Total Contacts",
                    "pad": 0.03,
                    "ticks": list(range(1, max_val + 1)),
                },
                ax=ax,
            )
            ax.set_xticklabels(ax.get_xticklabels(), rotation=45, ha="right", fontsize=10, fontweight="medium")
            ax.set_yticklabels(ax.get_yticklabels(), rotation=0, fontsize=10, fontweight="medium")
            ax.set_ylabel("Ligand Name", fontweight="bold", labelpad=10)
            ax.set_xlabel("Receptor Residues", fontweight="bold", labelpad=10)
            ax.set_title(f"PLIP Interaction Matrix: {receptor}", fontweight="bold", fontsize=14, pad=20)
            fig.tight_layout()
            fig.savefig(output_path, dpi=300, bbox_inches="tight", facecolor="white")
            logger.info("Interaction heatmap saved: %s", output_path)
        except Exception as exc:
            logger.warning("Could not generate heatmap for %s: %s", receptor, exc)


def generate_chemical_space_map(
    df: pd.DataFrame,
    smiles_dict: dict[str, str],
    output_dir: str | Path | None = None,
    affinity_column: str | None = None,
) -> None:
    """Build a 2D PCA chemical-space map colored by binding affinity."""
    import seaborn as sns
    from matplotlib.figure import Figure

    output_dir = Path(output_dir) if output_dir else rel("results", "plots")
    output_dir.mkdir(parents=True, exist_ok=True)

    # One definition of "the Morgan fingerprint this app uses" lives in
    # docking_pro.chemistry.diversity; the clustering layer and this map share
    # it rather than each declaring its own radius and bit count. Chirality
    # stays on here (it was on before, and the map is a per-ligand figure);
    # clustering turns it off, because a pair of enantiomers is one idea to buy.
    from docking_pro.chemistry.diversity import morgan_generator

    mf_gen = morgan_generator(include_chirality=True)

    fps: list[np.ndarray] = []
    valid_ligands: list[str] = []
    for ligand_name, smiles in smiles_dict.items():
        if not isinstance(smiles, str) or smiles.startswith("/") or smiles.endswith(".pdbqt"):
            continue
        mol = Chem.MolFromSmiles(smiles)
        if mol is not None:
            fps.append(mf_gen.GetFingerprintAsNumPy(mol))
            valid_ligands.append(ligand_name)

    if len(valid_ligands) < 4:
        logger.warning("Not enough valid ligands for chemical space mapping (need >= 4)")
        return

    try:
        from sklearn.decomposition import PCA
    except ImportError:
        logger.warning("scikit-learn is required for chemical space mapping")
        return

    reduced_coords = PCA(n_components=2, random_state=42).fit_transform(np.array(fps))
    plot_df = pd.DataFrame({"Ligand": valid_ligands, "PC1": reduced_coords[:, 0], "PC2": reduced_coords[:, 1]})

    ligand_col = "Ligand" if "Ligand" in df.columns else ("Compound" if "Compound" in df.columns else None)
    if affinity_column is None:
        numeric_cols = [
            col
            for col in df.columns
            if col not in {ligand_col, "best_affinity", "success", "error", "SMILES"}
            and pd.api.types.is_numeric_dtype(df[col])
        ]
        affinity_column = numeric_cols[0] if numeric_cols else "best_affinity"

    if ligand_col and affinity_column in df.columns:
        affinity_df = df[[ligand_col, affinity_column]].rename(columns={ligand_col: "Ligand"})
        plot_df = plot_df.merge(affinity_df, on="Ligand", how="left")
    else:
        logger.warning("Binding affinity column not found; chemical space map will not be color-coded")
        plot_df[affinity_column or "affinity"] = 0
        affinity_column = affinity_column or "affinity"

    fig = Figure(figsize=(9, 6))
    ax = fig.subplots()
    sns.scatterplot(
        data=plot_df,
        x="PC1",
        y="PC2",
        hue=affinity_column,
        palette="viridis_r",
        s=100,
        edgecolor="black",
        linewidth=0.8,
        ax=ax,
    )

    x_range = plot_df["PC1"].max() - plot_df["PC1"].min()
    y_range = plot_df["PC2"].max() - plot_df["PC2"].min()
    x_range = x_range if x_range > 1e-5 else 1.0
    y_range = y_range if y_range > 1e-5 else 1.0
    jitter_x = x_range * 0.015
    jitter_y = y_range * 0.015

    np.random.seed(42)
    texts = []
    for i in range(plot_df.shape[0]):
        dx = np.random.uniform(-jitter_x, jitter_x)
        dy = np.random.uniform(-jitter_y, jitter_y)
        texts.append(
            ax.text(
                plot_df["PC1"].iloc[i] + dx,
                plot_df["PC2"].iloc[i] + dy,
                plot_df["Ligand"].iloc[i],
                size=9,
                color="black",
                weight="medium",
            )
        )

    adjust_text = _adjust_text()
    if adjust_text is not None:
        try:
            adjust_text(
                texts,
                # ax is required now that the figure is not registered with pyplot:
                # adjustText falls back to plt.gca(), which under a bare Figure() is a
                # brand-new empty axes, so the labels were placed against the wrong
                # axes and a stray pyplot figure was left open.
                ax=ax,
                x=plot_df["PC1"].values,
                y=plot_df["PC2"].values,
                expand=(1.5, 1.8),
                arrowprops={"arrowstyle": "-", "color": "gray", "lw": 0.5, "alpha": 0.6},
            )
        except TypeError:
            adjust_text(
                texts,
                ax=ax,
                expand_points=(2.0, 2.0),
                force_text=(0.8, 1.2),
                arrowprops={"arrowstyle": "-", "color": "gray", "lw": 0.5, "alpha": 0.6},
            )

    ax.set_title("Chemical Space Map (PCA of Morgan Fingerprints)", pad=15, fontweight="bold")
    ax.set_xlabel("Principal Component 1", fontweight="semibold")
    ax.set_ylabel("Principal Component 2", fontweight="semibold")
    handles, labels = ax.get_legend_handles_labels()
    if handles:
        ax.legend(handles, labels, title="Ranking score (kcal/mol)", bbox_to_anchor=(1.05, 1), loc="upper left")
    sns.despine(ax=ax, top=True, right=True)
    ax.grid(True, linestyle="--", alpha=0.3)
    fig.tight_layout()

    out_path = output_dir / "publication_chemical_space.png"
    fig.savefig(out_path, dpi=300)
    logger.info("Chemical space map saved: %s", out_path)

    _chemical_space_scaffold_map(plot_df, smiles_dict, output_dir)


def _chemical_space_scaffold_map(
    plot_df: pd.DataFrame,
    smiles_dict: dict[str, str],
    output_dir: Path,
) -> Path | None:
    """The same PCA, coloured by scaffold cluster instead of by score.

    The affinity-coloured map answers "which compounds scored well"; it says
    nothing about whether the cluster of good scores is one chemotype. This
    companion figure colours the identical coordinates by Butina cluster and
    names each cluster's Murcko scaffold in the legend, so a glance says how
    many ideas the good corner of the map contains.

    Written as a second file rather than by re-colouring the first: the
    affinity map is a published figure, and silently changing what its colours
    mean would invalidate every caption already written against it.
    """
    import seaborn as sns
    from matplotlib.figure import Figure

    try:
        from docking_pro.chemistry.diversity import cluster_assignments
        from docking_pro.chemistry.scaffolds import scaffold_smiles
    except Exception as exc:  # pragma: no cover - chemistry layer is a hard dep
        logger.warning("Scaffold-coloured chemical space map skipped: %s", exc)
        return None

    ligands = [str(name) for name in plot_df["Ligand"]]
    smiles = [smiles_dict.get(name) for name in ligands]
    if not any(smiles):
        return None

    try:
        assignment = cluster_assignments(smiles)
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("Scaffold clustering for the chemical space map failed: %s", exc)
        return None
    if not assignment.cluster_of:
        logger.info("No fingerprint clusters for this library; scaffold map skipped")
        return None

    cluster_ids = [assignment.cluster_for_smiles(s) for s in smiles]
    sizes: dict[int, int] = {}
    for cluster_id in cluster_ids:
        if cluster_id is not None:
            sizes[cluster_id] = sizes.get(cluster_id, 0) + 1

    def _legend_label(cluster_id: int | None, smi: str | None) -> str:
        if cluster_id is None:
            return "unclustered (SMILES unreadable)"
        scaffold = scaffold_smiles(smi) or "?"
        if len(scaffold) > 28:
            scaffold = scaffold[:27] + "\u2026"
        return f"{cluster_id}: {scaffold} (n={sizes.get(cluster_id, 0)})"

    frame = plot_df.copy()
    frame["Scaffold cluster"] = [
        _legend_label(cluster_id, smi) for cluster_id, smi in zip(cluster_ids, smiles)
    ]

    fig = Figure(figsize=(9.5, 6))
    ax = fig.subplots()
    sns.scatterplot(
        data=frame,
        x="PC1",
        y="PC2",
        hue="Scaffold cluster",
        palette="tab20",
        s=110,
        edgecolor="black",
        linewidth=0.8,
        ax=ax,
    )
    ax.set_title(
        "Chemical Space by Scaffold Cluster (PCA of Morgan Fingerprints)",
        pad=15,
        fontweight="bold",
    )
    ax.set_xlabel("Principal Component 1", fontweight="semibold")
    ax.set_ylabel("Principal Component 2", fontweight="semibold")
    ax.legend(
        title=f"Butina cluster at Tanimoto {assignment.cutoff:g}",
        bbox_to_anchor=(1.02, 1),
        loc="upper left",
        fontsize=8,
        title_fontsize=9,
    )
    ax.text(
        0.0,
        -0.14,
        "Murcko scaffolds are a structural grouping, not a med-chem series definition; "
        "the Tanimoto cutoff is a convention, not a threshold of biological meaning.",
        transform=ax.transAxes,
        fontsize=7.5,
        color="dimgray",
    )
    sns.despine(ax=ax, top=True, right=True)
    ax.grid(True, linestyle="--", alpha=0.3)
    fig.tight_layout()

    out_path = output_dir / "publication_chemical_space_scaffolds.png"
    fig.savefig(out_path, dpi=300, bbox_inches="tight")
    logger.info("Scaffold-coloured chemical space map saved: %s", out_path)
    return out_path
