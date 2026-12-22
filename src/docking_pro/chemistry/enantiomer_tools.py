"""Generate explicit R/S enantiomer SMILES pairs for the ligand library."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from rdkit import Chem
from rdkit.Chem.EnumerateStereoisomers import EnumerateStereoisomers, StereoEnumerationOptions


@dataclass
class EnantiomerPair:
    base_name: str
    r_name: str
    s_name: str
    r_smiles: str
    s_smiles: str
    r_chiral_centers: list[tuple[int, str]] = field(default_factory=list)
    s_chiral_centers: list[tuple[int, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def chiral_centers(self) -> list[tuple[int, str]]:
        """Backward-compatible alias for the R enantiomer centers."""
        return self.r_chiral_centers


def format_stereocenters(centers: list[tuple[int, str]]) -> str:
    """Human-readable list of all stereocenters, e.g. 'atom 4:R, atom 11:S'."""
    if not centers:
        return "none"
    return ", ".join(f"atom {idx}:{lab}" for idx, lab in sorted(centers))


def count_chiral_centers(smiles: str) -> int:
    mol = Chem.MolFromSmiles(str(smiles).strip())
    if mol is None:
        return 0
    Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
    return len(
        Chem.FindMolChiralCenters(mol, includeUnassigned=True, useLegacyImplementation=False)
    )


def canonicalize_ligand_smiles(smiles: str) -> str:
    """Parse and return canonical isomeric SMILES for a single library entry."""
    mol = Chem.MolFromSmiles(str(smiles).strip())
    if mol is None:
        raise ValueError("Could not parse SMILES.")
    Chem.SanitizeMol(mol)
    Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
    return Chem.MolToSmiles(mol, isomericSmiles=True, kekuleSmiles=True)


def _invert_tetrahedral_stereo(mol: Chem.Mol) -> Chem.Mol:
    """Return the enantiomer by inverting all tetrahedral atom tags."""
    dup = Chem.Mol(mol)
    for atom in dup.GetAtoms():
        tag = atom.GetChiralTag()
        if tag == Chem.ChiralType.CHI_TETRAHEDRAL_CW:
            atom.SetChiralTag(Chem.ChiralType.CHI_TETRAHEDRAL_CCW)
        elif tag == Chem.ChiralType.CHI_TETRAHEDRAL_CCW:
            atom.SetChiralTag(Chem.ChiralType.CHI_TETRAHEDRAL_CW)
    Chem.AssignStereochemistry(dup, cleanIt=True, force=True)
    return dup


def _cip_labels(mol: Chem.Mol) -> list[tuple[int, str]]:
    Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
    return [
        (idx, label)
        for idx, label in Chem.FindMolChiralCenters(
            mol, includeUnassigned=False, useLegacyImplementation=False
        )
        if label in ("R", "S")
    ]


def _cip_suffix(mol: Chem.Mol) -> str:
    labels = _cip_labels(mol)
    return "".join(lab for _, lab in sorted(labels, key=lambda item: item[0]))


def _primary_cip(mol: Chem.Mol) -> str | None:
    labels = _cip_labels(mol)
    if not labels:
        return None
    labels.sort(key=lambda item: item[0])
    return labels[0][1]


def _canon_smiles(mol: Chem.Mol) -> str:
    Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
    return Chem.MolToSmiles(mol, isomericSmiles=True)


def _strip_suffix(name: str) -> str:
    stripped = re.sub(r"_iso\d+$", "", name)
    stripped = re.sub(r"_[RS]+$", "", stripped)
    return stripped


def _first_defined_isomer(mol: Chem.Mol) -> Chem.Mol:
    """Return a fully assigned stereoisomer, using enumeration when needed."""
    centers = Chem.FindMolChiralCenters(
        mol, includeUnassigned=True, useLegacyImplementation=False
    )
    undefined = [idx for idx, lab in centers if lab == "?"]
    if not undefined:
        return Chem.Mol(mol)

    opts = StereoEnumerationOptions(onlyUnassigned=True, tryEmbedding=False, maxIsomers=64)
    unique_isomers: dict[str, Chem.Mol] = {}
    for isomer in EnumerateStereoisomers(mol, options=opts):
        unique_isomers.setdefault(_canon_smiles(isomer), Chem.Mol(isomer))
    if not unique_isomers:
        raise ValueError("Could not assign stereochemistry to input.")
    chosen_key = sorted(unique_isomers)[0]
    return unique_isomers[chosen_key]


def generate_rs_enantiomer_pair(base_name: str, smiles: str) -> EnantiomerPair:
    """
    Build a mirror-image enantiomer pair from a SMILES string.

    One chiral center keeps ``{base}_R`` / ``{base}_S``. Two or more centers use
    CIP at every center (e.g. ``ephedrine_SR`` / ``ephedrine_RS``). Undefined
    stereo is assigned to one isomer, then inverted; a 2^N warning is attached.
    """
    base_name = _strip_suffix(base_name.strip())
    if not base_name:
        raise ValueError("Base name is required.")
    if not smiles or not str(smiles).strip():
        raise ValueError("SMILES is required.")

    mol = Chem.MolFromSmiles(str(smiles).strip())
    if mol is None:
        raise ValueError("Could not parse SMILES.")

    Chem.SanitizeMol(mol)
    Chem.AssignStereochemistry(mol, cleanIt=True, force=True)

    centers = Chem.FindMolChiralCenters(
        mol, includeUnassigned=True, useLegacyImplementation=False
    )
    chiral_idxs = [idx for idx, _ in centers]
    undefined = [idx for idx, lab in centers if lab == "?"]
    if not chiral_idxs:
        raise ValueError(
            "No chiral centers detected — use single-ligand mode for achiral compounds."
        )

    n_centers = len(chiral_idxs)
    max_isomers = 2**n_centers
    warnings: list[str] = []
    if undefined:
        warnings.append(
            f"{len(undefined)} unspecified chiral center(s). Generating one enantiomer pair "
            f"from a fully assigned isomer. Up to {max_isomers} stereoisomers exist "
            f"(2^{n_centers}); this pair is not the full set. Use Expand stereoisomers "
            "to enumerate all."
        )
    if n_centers > 1:
        warnings.append(
            f"{n_centers} chiral centers detected → up to {max_isomers} stereoisomers. "
            "This pair is the mirror-image pair only (all centers inverted), not all "
            "diastereomers."
        )

    mol_a = _first_defined_isomer(mol)
    if undefined:
        warnings.append(f"Selected representative SMILES: {_canon_smiles(mol_a)}")
    mol_b = _invert_tetrahedral_stereo(mol_a)
    if _canon_smiles(mol_a) == _canon_smiles(mol_b):
        raise ValueError("Input appears achiral or meso — R/S pair would be identical.")

    if n_centers == 1:
        r_mol, s_mol = mol_a, mol_b
        r_cip = _primary_cip(r_mol)
        s_cip = _primary_cip(s_mol)
        if r_cip == "S" and s_cip == "R":
            r_mol, s_mol = s_mol, r_mol
        r_name = f"{base_name}_R"
        s_name = f"{base_name}_S"
    else:
        suffix_a = _cip_suffix(mol_a) or "iso1"
        suffix_b = _cip_suffix(mol_b) or "iso2"
        r_mol, s_mol = mol_a, mol_b
        r_name = f"{base_name}_{suffix_a}"
        s_name = f"{base_name}_{suffix_b}"

    r_smiles = _canon_smiles(r_mol)
    s_smiles = _canon_smiles(s_mol)
    if r_smiles == s_smiles:
        raise ValueError("Generated R and S SMILES are identical.")

    return EnantiomerPair(
        base_name=base_name,
        r_name=r_name,
        s_name=s_name,
        r_smiles=r_smiles,
        s_smiles=s_smiles,
        r_chiral_centers=_cip_labels(r_mol),
        s_chiral_centers=_cip_labels(s_mol),
        warnings=warnings,
    )


def enumerate_undefined_stereoisomers(
    base_name: str, smiles: str, max_isomers: int = 32
) -> list[tuple[str, str]]:
    """
    Expand a SMILES into explicit isomer library entries (all 2^n combinations).

    Enumerates every tetrahedral stereoisomer even when stereo is already
    assigned. One-center pairs keep ``_R`` / ``_S``; multi-center names use CIP
    concatenation (e.g. ``_SR``). Falls back to ``_isoN`` when CIP is missing
    or collides.
    """
    return enumerate_stereoisomers(base_name, smiles, max_isomers=max_isomers)


def count_undefined_chiral_centers(smiles: str) -> int:
    """Count tetrahedral stereocenters with no assigned configuration.

    An undefined center means the library does not say which isomer to dock —
    the case where enumeration is scientifically necessary rather than merely
    expensive.
    """
    mol = Chem.MolFromSmiles(str(smiles).strip())
    if mol is None:
        return 0
    Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
    centers = Chem.FindMolChiralCenters(
        mol, includeUnassigned=True, useLegacyImplementation=False
    )
    return sum(1 for _idx, label in centers if str(label) == "?")


def enumerate_stereoisomers(
    base_name: str,
    smiles: str,
    max_isomers: int = 32,
    *,
    only_unassigned: bool = False,
) -> list[tuple[str, str]]:
    """Enumerate tetrahedral stereoisomers for a SMILES string.

    With ``only_unassigned=True`` the centers the library already specifies are
    left alone and only undefined ones are expanded, so docking never silently
    substitutes an isomer the chemist did specify.

    The caller's name is kept as given (08#6). Stripping a trailing ``_R``,
    ``_S`` or ``_isoN`` made ``drug_R`` and ``drug_S`` — a common way to name
    two library compounds — both expand to the keys ``drug_R``/``drug_S``, so
    one compound was silently overwritten and its variants pointed at the wrong
    parent. ``generate_rs_enantiomer_pair`` still strips, since naming a pair
    from one member of it is what that function is for.
    """
    base_name = base_name.strip()
    if not base_name:
        raise ValueError("Base name is required.")
    mol = Chem.MolFromSmiles(str(smiles).strip())
    if mol is None:
        raise ValueError("Could not parse SMILES.")
    Chem.SanitizeMol(mol)
    Chem.AssignStereochemistry(mol, cleanIt=True, force=True)
    centers = Chem.FindMolChiralCenters(mol, includeUnassigned=True, useLegacyImplementation=False)
    if not centers:
        raise ValueError("No stereocenters — SMILES has nothing to expand.")

    opts = StereoEnumerationOptions(
        onlyUnassigned=bool(only_unassigned),
        tryEmbedding=False,
        maxIsomers=max(1, int(max_isomers)),
    )
    isomers = list(EnumerateStereoisomers(mol, options=opts))
    if not isomers:
        raise ValueError("Stereoisomer enumeration produced no structures.")

    unique: list[Chem.Mol] = []
    seen: set[str] = set()
    for iso in isomers:
        canon = _canon_smiles(iso)
        if canon in seen:
            continue
        seen.add(canon)
        unique.append(Chem.Mol(iso))

    n_centers = len(centers)
    entries: list[tuple[str, str]] = []
    if n_centers == 1 and len(unique) == 2:
        mol_a, mol_b = unique
        cip_a = _primary_cip(mol_a)
        cip_b = _primary_cip(mol_b)
        if {cip_a, cip_b} == {"R", "S"}:
            r_mol, s_mol = (mol_a, mol_b) if cip_a == "R" else (mol_b, mol_a)
            entries.append((f"{base_name}_R", _canon_smiles(r_mol)))
            entries.append((f"{base_name}_S", _canon_smiles(s_mol)))
            return entries

    used_names: set[str] = set()
    for index, iso in enumerate(unique, start=1):
        suffix = _cip_suffix(iso)
        name = f"{base_name}_{suffix}" if suffix else f"{base_name}_iso{index}"
        if name in used_names:
            name = f"{base_name}_iso{index}"
        used_names.add(name)
        entries.append((name, _canon_smiles(iso)))
    return entries


def expand_ligands_with_stereoisomers(
    ligands: dict[str, str],
    *,
    max_isomers: int = 8,
    only_undefined: bool = True,
) -> tuple[dict[str, str], dict[str, str]]:
    """Expand a ligand dict with explicit stereoisomers.

    Mirrors :func:`docking_pro.chemistry.tautomer_tools.expand_ligands_with_tautomers`:
    returns ``(expanded, variant_to_base_map)`` so screening results can be
    collapsed back to one row per parent compound.

    With ``only_undefined`` (the default) a ligand whose stereochemistry is
    fully specified passes through untouched — docking what the chemist drew —
    and only undefined centers are enumerated. A ligand with no stereocenters
    at all, or one whose enumeration fails, also passes through unchanged with
    a run warning rather than being dropped.
    """
    expanded: dict[str, str] = {}
    base_map: dict[str, str] = {}
    for base_name, smiles in ligands.items():
        if only_undefined and count_undefined_chiral_centers(smiles) == 0:
            expanded[base_name] = smiles
            base_map[base_name] = base_name
            continue
        try:
            entries = enumerate_stereoisomers(
                base_name,
                smiles,
                max_isomers=max_isomers,
                only_unassigned=bool(only_undefined),
            )
        except ValueError as exc:
            _emit_stereo_warning(f"Stereoisomer enumeration skipped for {base_name}: {exc}")
            expanded[base_name] = smiles
            base_map[base_name] = base_name
            continue
        if len(entries) <= 1:
            expanded[base_name] = entries[0][1] if entries else smiles
            base_map[base_name] = base_name
            continue
        _emit_stereo_warning(
            f"{base_name}: stereochemistry was undefined at "
            f"{count_undefined_chiral_centers(smiles)} center(s); docked {len(entries)} "
            "explicit stereoisomer(s) and reported the best-scoring one. The crystal "
            "pose and activity may belong to a different isomer."
        )
        for index, (variant_name, variant_smiles) in enumerate(entries, start=1):
            # 08#6: never let one compound's variant overwrite another's.
            name = variant_name
            if name in expanded or (name in ligands and name != base_name):
                name = f"{base_name}_iso{index}"
                suffix = 0
                while name in expanded or (name in ligands and name != base_name):
                    suffix += 1
                    name = f"{base_name}_iso{index}_{suffix}"
                _emit_stereo_warning(
                    f"{base_name}: stereoisomer name {variant_name} was already taken, "
                    f"so this isomer was docked as {name}."
                )
            expanded[name] = variant_smiles
            base_map[name] = base_name
    return expanded, base_map


def _emit_stereo_warning(message: str) -> None:
    """Surface a stereo-expansion note as a run warning (best effort)."""
    try:
        from docking_pro.pipeline.docking_engine import add_run_warning

        add_run_warning(message)
    except Exception:  # noqa: BLE001 - warnings must never break a run
        pass


def collapse_stereoisomer_screening_results(
    df,
    base_map: dict[str, str] | None = None,
    *,
    scoring_engine: str = "vina",
):
    """Keep the best-scoring stereoisomer row per parent ligand.

    Delegates to the tautomer collapse, which is generic once an explicit
    variant->base map is supplied.
    """
    from docking_pro.chemistry.tautomer_tools import collapse_tautomer_screening_results

    return collapse_tautomer_screening_results(df, base_map, scoring_engine=scoring_engine)
