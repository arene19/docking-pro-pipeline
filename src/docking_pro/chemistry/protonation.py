"""Physiological pH protonation via Dimorphite-DL."""

from __future__ import annotations

import re

import pandas as pd

from docking_pro.logging_config import get_logger

logger = get_logger(__name__)

PROTONATION_SUFFIX_RE = re.compile(r"^(?P<base>.+)_prot_\d+$")


def _emit_run_warning(message: str) -> None:
    logger.warning(message)
    try:
        from docking_pro.pipeline.docking_engine import add_run_warning

        add_run_warning(message)
    except ImportError:
        pass


def dominant_state_at_ph(pka_mean: float, pH: float) -> str:
    """Return ``protonated`` or ``deprotonated`` for the major species at *pH*."""
    fraction_protonated = 1.0 / (1.0 + 10.0 ** (float(pH) - float(pka_mean)))
    return "protonated" if fraction_protonated >= 0.5 else "deprotonated"


def apply_dimorphite_dominant(smiles: str, *, pH: float = 7.4) -> str:
    """Return the single dominant Dimorphite protomer at an exact pH."""
    try:
        from dimorphite_dl.mol import MoleculeRecord
        from dimorphite_dl.protonate.change import set_protonation_charge
        from dimorphite_dl.protonate.detect import ProtonationSiteDetector
        from dimorphite_dl.protonate.site import ProtonationState
        from rdkit import Chem
    except ImportError as exc:
        raise ImportError(
            "dimorphite-dl is not installed. Rebuild the Docker image with ./start.sh --build"
        ) from exc

    mol_record = MoleculeRecord(smiles, "")
    detector = ProtonationSiteDetector(validate_sites=True, max_sites_per_molecule=50)
    mol_record, sites = detector.find_sites(mol_record)
    if mol_record.mol is None or not sites:
        _emit_run_warning(
            f"Dominant protonation fallback for input '{smiles}': no protonation sites were detected."
        )
        return smiles

    molecules = [mol_record.mol]
    for site in sites:
        atom_states: dict[int, ProtonationState] = {}
        for pka in site.pkas:
            atom_index = site.idxs_match[pka.idx_site]
            dominant = dominant_state_at_ph(pka.mean, pH)
            atom_states[atom_index] = (
                ProtonationState.PROTONATED
                if dominant == "protonated"
                else ProtonationState.DEPROTONATED
            )

        updated: list = []
        for mol in molecules:
            current = [mol]
            for atom_index, state in atom_states.items():
                processed = set_protonation_charge(
                    current,
                    atom_index,
                    state.get_charges(),
                    site.name,
                )
                if not processed:
                    _emit_run_warning(
                        "Dominant protonation fallback for input "
                        f"'{smiles}': failed at site '{site.name}', returning input SMILES."
                    )
                    return smiles
                current = processed
            updated.extend(current)
        molecules = updated or molecules

    if not molecules:
        _emit_run_warning(
            f"Dominant protonation fallback for input '{smiles}': no molecules remained after processing."
        )
        return smiles

    try:
        canonical = Chem.MolToSmiles(molecules[0], isomericSmiles=True, canonical=True)
    except Exception as exc:
        _emit_run_warning(
            f"Dominant protonation fallback for input '{smiles}': canonicalization failed ({exc})."
        )
        return smiles
    canonical = canonical.strip()
    if not canonical:
        _emit_run_warning(
            f"Dominant protonation fallback for input '{smiles}': canonicalized SMILES was empty."
        )
        return smiles
    return canonical


def apply_dimorphite(
    smiles: str,
    *,
    pH: float = 7.4,
    max_states: int = 2,
    dominant_only: bool = False,
) -> list[str]:
    """Return protonation-state SMILES variants for a single input SMILES."""
    if dominant_only:
        return [apply_dimorphite_dominant(smiles, pH=pH)]

    try:
        from dimorphite_dl import protonate_smiles
    except ImportError as exc:
        raise ImportError(
            "dimorphite-dl is not installed. Rebuild the Docker image with ./start.sh --build"
        ) from exc

    # Request extra variants so truncation can prefer the physiological dominant
    # state rather than Dimorphite's arbitrary first-N ordering.
    request_variants = max(int(max_states) * 4, int(max_states), 1)
    variants = protonate_smiles(
        smiles,
        ph_min=float(pH),
        ph_max=float(pH),
        precision=1.0,
        max_variants=request_variants,
    )
    if not variants:
        _emit_run_warning(
            f"Dimorphite-DL returned no protonation states for '{smiles}' at pH {pH} — "
            "docking will use the original (un-protonated) input SMILES, which may not "
            "represent the physiologically dominant ionization state."
        )
        return [smiles]
    unique: list[str] = []
    seen: set[str] = set()
    for variant in variants:
        value = str(variant).strip()
        if value and value not in seen:
            seen.add(value)
            unique.append(value)
    if not unique:
        _emit_run_warning(
            f"Dimorphite-DL protonation states for '{smiles}' at pH {pH} were empty/invalid "
            "after deduplication — docking will use the original (un-protonated) input SMILES."
        )
        return [smiles]
    if len(unique) <= max_states:
        return unique

    kept: list[str] = []
    try:
        dominant = apply_dimorphite_dominant(smiles, pH=pH).strip()
    except Exception:
        dominant = ""
    if dominant and dominant in unique:
        kept.append(dominant)
    for state in unique:
        if state not in kept:
            kept.append(state)
        if len(kept) >= max_states:
            break
    _emit_run_warning(
        f"Dimorphite-DL returned {len(unique)} distinct protonation states for '{smiles}' "
        f"at pH {pH}; kept {len(kept)} state(s) preferring the dominant protomer "
        f"(max_states={max_states}): {', '.join(kept)} — "
        "additional plausible ionization states were not docked."
    )
    return kept


def expand_ligands_with_protonation_detailed(
    ligands: dict[str, str],
    *,
    pH: float = 7.4,
    max_states: int = 2,
    dominant_only: bool = False,
) -> tuple[dict[str, str], list[str]]:
    """``(expanded, skipped)`` — the protonated library and the names it skipped.

    The second value is the OUTCOME, and it exists because the first one cannot
    carry it: a ligand whose protonation was skipped comes back under its own
    name with its own input SMILES, which is byte-identical to the result of a
    successful run that found a single dominant state. The caller cannot tell
    the two apart, and nothing else in the run records the difference.

    With ``dimorphite-dl`` absent (``apply_dimorphite`` raises ``ImportError``
    from its own import guard) *every* ligand lands in ``skipped`` while this
    returns the input dict unchanged — and the run then docked the neutral
    species of every ionisable compound. ``run warnings`` said so;
    ``manifest.ligand_prep.policy.protonation`` said ``True`` with
    ``protonation_engine: "dimorphite-dl"``, and the methods paragraph said
    "ligands were protonated at pH 7.4". That is the whole reason this function
    reports what it skipped instead of only what it produced.
    """
    expanded: dict[str, str] = {}
    skipped: list[str] = []
    for name, smiles in ligands.items():
        try:
            states = apply_dimorphite(
                smiles,
                pH=pH,
                max_states=max_states,
                dominant_only=dominant_only,
            )
        except Exception as exc:
            message = f"Physiological protonation skipped for {name}: {exc}"
            _emit_run_warning(message)
            expanded[name] = smiles
            skipped.append(str(name))
            continue
        if len(states) == 1:
            expanded[name] = states[0]
        else:
            for index, state_smiles in enumerate(states, start=1):
                variant_name = f"{name}_prot_{index}"
                expanded[variant_name] = state_smiles
    return expanded, skipped


def expand_ligands_with_protonation(
    ligands: dict[str, str],
    *,
    pH: float = 7.4,
    max_states: int = 2,
    dominant_only: bool = False,
) -> dict[str, str]:
    """Expand ligands with Dimorphite-DL protonation states when multiple forms exist.

    Drops the skip list. Correct for a caller that only previews the expansion
    (``dry_run``) and wrong for one that writes a manifest: use
    :func:`expand_ligands_with_protonation_detailed` there.
    """
    expanded, _skipped = expand_ligands_with_protonation_detailed(
        ligands,
        pH=pH,
        max_states=max_states,
        dominant_only=dominant_only,
    )
    return expanded


def base_ligand_id_from_protonation(ligand_name: str) -> str:
    match = PROTONATION_SUFFIX_RE.match(ligand_name)
    return match.group("base") if match else ligand_name


def collapse_protonation_screening_results(
    df: pd.DataFrame | None,
    *,
    scoring_engine: str = "vina",
) -> pd.DataFrame:
    """Keep the best-scoring protomer row per parent ligand.

    "Best" follows the run's scoring engine: highest CNN affinity for GNINA,
    lowest Vina affinity otherwise (see ``shared.score_direction``).
    """
    from docking_pro.shared.score_direction import primary_score_column, sort_best_first

    if df is None or df.empty or "ligand_name" not in df.columns:
        return df if df is not None else pd.DataFrame()
    working = df.copy()
    score_col = primary_score_column(working, scoring_engine)
    if score_col is None:
        raise ValueError(
            "Protonation collapse requires best_cnn_affinity and/or best_affinity columns."
        )
    working = sort_best_first(working, score_column=score_col)
    working["_base_ligand"] = working["ligand_name"].astype(str).map(base_ligand_id_from_protonation)
    collapsed = working.drop_duplicates("_base_ligand", keep="first").copy()
    collapsed["ligand_name"] = collapsed["_base_ligand"]
    return collapsed.drop(columns=["_base_ligand"]).reset_index(drop=True)
