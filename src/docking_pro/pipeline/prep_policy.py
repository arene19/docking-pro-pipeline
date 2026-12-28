"""Explicit receptor-preparation policy and the record of what was applied.

Receptor prep used to be governed by a single all-or-nothing
``retain_heterogens`` switch, with the actual decisions split between a flat
``SOLVENT_RESNAMES`` strip in ``clean_protein`` and PDBFixer's
``removeHeterogens`` default. That made two things impossible: choosing
waters, ions and cofactors independently (a catalytic Zn and a glycerol
cryoprotectant are not the same decision), and telling a reviewer afterwards
what was actually done to the structure.

This module provides both halves:

* :class:`ReceptorPrepPolicy` — the explicit choices, resolved from receptor
  config plus workflow defaults, with legacy ``retain_heterogens`` mapped onto
  the new fields so existing projects prepare byte-for-byte as before.
* :class:`ReceptorPrepRecord` — what the prep stages actually did, serialised
  into ``manifest.json`` under ``receptor_prep[target].preparation`` so the UI
  and the audit trail can show it without re-reading pipeline logs.

Residue classification is deliberately conservative: anything not recognised
as water, a simple ion, or a known buffer/cryoprotectant is treated as a
*cofactor* (the category that may matter for binding), so an unknown HETATM is
never silently dismissed as solvent.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

HeteroDisposition = Literal["keep", "remove"]

#: What actually turns Pro on, named in every tier refusal these two modules
#: raise.  The parenthetical that used to end them - ``(DOCKING_PRO_TIER=pro)`` -
#: named the one lever that cannot work where the customer is standing:
#: :meth:`TierManager.resolve_tier` ignores that variable once
#: :func:`is_production_deploy` is true, so a lab that followed the hint would
#: set it, see nothing change, and open a support ticket.  It also reads as
#: though the tier were self-declared, which invites an attempt on a gate that
#: in fact holds - a trust problem even when the gate wins.
#:
#: **This names only the grant path, deliberately.**  An earlier draft added
#: "DOCKING_PRO_TIER is a development override and is ignored in a deployed
#: installation", which was accurate against ``main`` and stops being accurate
#: the moment that variable grants nothing anywhere - the direction
#: ``licence-hardening`` takes it, where the one grant path is a verified
#: signature and dev installs are issued a real key instead.  A refusal that
#: describes what some *other* variable does in which environment has to be
#: re-edited every time that answer changes; one that names the lever that
#: works stays true across the change.  The key is read from the environment
#: both before and after, and a real one always wins.
PRO_ACTIVATION_HINT = "Activate it with a signed licence key in DOCKING_PRO_LICENSE_KEY."

#: The one wording for "tautomer enumeration was asked for but the tier does not
#: license it". ``dry_run`` raises it as a config error before a run starts, and
#: :meth:`LigandPrepPolicy.from_config` records it on the policy when a run goes
#: ahead anyway with enumeration dropped, so the manifest -- and the methods
#: paragraph built from it -- say the same thing the validator would have said.
TAUTOMER_ENUM_TIER_MESSAGE = (
    f"Tautomer enumeration requires Pro tier. {PRO_ACTIVATION_HINT}"
)

#: The same, for stereoisomer enumeration. ``Feature.STEREOISOMER_ENUM`` is a
#: Pro+ feature exactly like ``Feature.TAUTOMER_ENUM``, but the expansion ran
#: ungated: ``orchestrator`` keyed straight off the config switch, and
#: ``dry_run`` did not check it at all, so an Academic run that asked for
#: stereoisomers got them. The gate now lives in one place --
#: :meth:`LigandPrepPolicy.from_config` -- and both layers read that record.
STEREOISOMER_ENUM_TIER_MESSAGE = (
    f"Stereoisomer enumeration requires Pro tier. {PRO_ACTIVATION_HINT}"
)

#: Per-receptor (or workflow) key that keeps metals and cofactors in one step,
#: instead of setting ``prep_ions`` and ``prep_cofactors`` separately. It is
#: the first-class form of the behaviour the validation benchmark has always
#: reached through ``--keep-ions`` / ``--keep-cofactors``.
#:
#: Resolved in :meth:`ReceptorPrepPolicy.from_config` below, so every call site
#: honours it without having to know it exists. Waters are deliberately not
#: part of it: a conserved bridging water and a catalytic metal are different
#: decisions, and a docking engine treats a retained water as a rigid obstacle.
#:
#: Absent or false, nothing changes: ions removed, cofactors removed, exactly
#: as before.
KEEP_METALS_AND_COFACTORS_KEY = "prep_keep_metals_and_cofactors"

#: Crystallographic water (and heavy-water / force-field water) residue names.
WATER_RESNAMES: frozenset[str] = frozenset(
    {"HOH", "WAT", "H2O", "DOD", "D2O", "SOL", "TIP", "TIP3", "TIP4"}
)

#: Monatomic ions and simple inorganic ion residues. These are the ones that
#: are plausibly catalytic or structurally required (Zn in metalloproteases,
#: Mg in kinases, Ca in proteases), so they get their own disposition.
ION_RESNAMES: frozenset[str] = frozenset(
    {
        "NA", "K", "LI", "CS", "RB", "CA", "MG", "ZN", "MN", "MN3", "FE", "FE2",
        "CO", "3CO", "NI", "CU", "CU1", "CU3", "CD", "HG", "AU", "AU3", "AG",
        "PT", "PD", "PB", "BA", "SR", "BE", "AL", "GA", "IN", "TL", "W", "MO",
        "V", "CR", "YB", "GD", "SM", "EU", "LU", "CE", "LA", "Y", "SC", "ZR",
        "CL", "BR", "IOD", "F", "FLO", "SCN", "AZI",
    }
)

#: Buffer components, cryoprotectants and crystallisation additives. These are
#: always removed — keeping a glycerol or a sulfate from the crystallisation
#: liquor in the pocket is an artefact, not chemistry — but they are recorded
#: so the removal is visible rather than silent.
BUFFER_RESNAMES: frozenset[str] = frozenset(
    {
        "SO4", "PO4", "GOL", "PEG", "PGE", "PG4", "1PE", "2PE", "P6G", "EDO",
        "DMS", "ACT", "ACY", "MES", "EPE", "TRS", "CIT", "FLC", "TLA", "TAR",
        "MLI", "MLA", "OXL", "FMT", "NO3", "CO3", "BCT", "NH4", "OH", "ACE",
        "EOH", "MOH", "IPA", "MPD", "DIO", "BME", "DTT", "IMD", "CAC", "BOG",
        "BNG", "LDA", "C8E", "SPM", "SPD", "URE", "GAI", "MRD", "PGO",
    }
)

#: Legacy flat solvent set, preserved **verbatim** for the no-policy code path
#: and for "what would PDBFixer's defaults have removed" reporting.
#:
#: Deliberately *not* the union of the category sets above: the category sets
#: are broader (they name many more metals and buffers), and widening this set
#: would change what the policy-free path strips — a Zn that used to survive
#: chain extraction and then be removed (with a warning) by PDBFixer would
#: instead vanish silently at extraction time.
SOLVENT_RESNAMES: frozenset[str] = frozenset(
    {
        "HOH", "WAT", "H2O", "DOD", "D2O", "SO4", "PO4", "GOL", "PEG", "EDO",
        "DMS", "ACT", "MES", "CIT", "OH", "CL", "BR", "IOD", "NA", "K", "CA",
        "MG", "NH4", "ACE", "EOH", "MOH", "FMT", "NO3", "CO3", "ACY",
    }
)

#: Modified **polymer** residues that PDB files encode as HETATM.
#:
#: 07#2: Biopython gives these a ``H_<resname>`` hetero flag, so they used to
#: fall through to :func:`classify_heteroresidue`, come back ``"cofactor"``, and
#: be deleted from the chain under the default ``cofactors="remove"``. They are
#: not cofactors — they are the protein. Deleting a selenomethionine leaves a
#: gap in the backbone, and it happens *before* PDBFixer's
#: ``replaceNonstandardResidues()``, which exists precisely to turn MSE into
#: MET, so the conversion has nothing left to convert.
#:
#: The list mirrors PDBFixer's own substitution map; :func:`_pdbfixer_substitutions`
#: prefers the installed map at runtime and falls back to this set.
MODIFIED_POLYMER_RESNAMES: frozenset[str] = frozenset(
    {
        # selenium / sulfur variants
        "MSE", "SEC", "SMC", "CSO", "CSD", "CSS", "CME", "OCS", "CAS", "CAF",
        "CSX", "CSW", "SNC", "YCM", "SCY",
        # phosphorylated
        "SEP", "TPO", "PTR", "NEP", "HIC", "PHD",
        # methylated / acetylated lysine and arginine
        "MLY", "MLZ", "M3L", "ALY", "KCX", "LLP", "2MR", "AGM", "MEN", "SAC",
        # hydroxy / carboxy
        "HYP", "HY3", "CGU", "3HP", "4HP",
        # termini and cyclised
        "PCA", "FME", "FOR", "NH2", "ACE",
        # unusual backbones still part of the chain
        "ABA", "NLE", "ORN", "AIB", "MVA", "DAB", "BMT", "SAR",
        # D-amino acids
        "DAL", "DAR", "DSG", "DAS", "DCY", "DGN", "DGL", "DHI", "DIL", "DLE",
        "DLY", "DPN", "DPR", "DSN", "DTH", "DTR", "DTY", "DVA",
        # sulfated / halogenated aromatics
        "TYS", "TYI", "IYR", "MHO", "TRQ", "TPQ",
        # modified nucleotides
        "5MC", "5MU", "PSU", "1MA", "7MG", "2MG", "M2G", "H2U", "OMC", "OMG",
        "4SU", "5BU", "CBR", "UMS", "5IU", "G7M",
    }
)


def _pdbfixer_substitutions() -> frozenset[str]:
    """Residue names PDBFixer can convert, read from the installed package.

    Falls back to :data:`MODIFIED_POLYMER_RESNAMES` when PDBFixer is not
    importable (it is an optional dependency of this checkout's test
    environment, though the prep path requires it).
    """
    try:  # pragma: no cover - depends on the installed environment
        from pdbfixer.pdbfixer import substitutions  # type: ignore[attr-defined]

        names = {str(key).strip().upper() for key in substitutions}
        if names:
            return frozenset(names)
    except Exception:
        pass
    return frozenset()


def is_modified_polymer_residue(resname: str) -> bool:
    """True for a modified amino acid or nucleotide that belongs to the chain.

    Checked **before** the heterogen categories, so a modified residue is never
    classified as a cofactor and removed (07#2).
    """
    token = str(resname).strip().upper()
    if not token:
        return False
    if token in WATER_RESNAMES or token in ION_RESNAMES or token in BUFFER_RESNAMES:
        return False
    return token in MODIFIED_POLYMER_RESNAMES or token in _pdbfixer_substitutions()


HeteroCategory = Literal["water", "ion", "buffer", "cofactor"]


def classify_heteroresidue(resname: str) -> HeteroCategory:
    """Classify a HETATM residue name into a prep-policy category.

    Unknown residue names are classified as ``"cofactor"`` on purpose: an
    unrecognised HETATM is far more likely to be a ligand, metal cluster or
    cofactor than an unlisted buffer, and treating it as solvent would strip
    it without the user ever being told.
    """
    token = str(resname).strip().upper()
    if token in WATER_RESNAMES:
        return "water"
    if token in ION_RESNAMES:
        return "ion"
    if token in BUFFER_RESNAMES:
        return "buffer"
    return "cofactor"


def _disposition(value: Any, default: HeteroDisposition) -> HeteroDisposition:
    token = str(value).strip().lower() if value is not None else ""
    if token in {"keep", "retain", "true", "1", "yes"}:
        return "keep"
    if token in {"remove", "strip", "delete", "false", "0", "no"}:
        return "remove"
    return default


def _truthy(value: Any) -> bool | None:
    """``True``/``False`` for a set flag, ``None`` when it was never set.

    "Unset" has to stay distinct from "false": an unset switch falls through to
    the next source of precedence, a false one does not.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    token = str(value).strip().lower()
    if token == "":
        return None
    return token not in {"0", "false", "no", "off", "none"}


@dataclass(frozen=True)
class ReceptorPrepPolicy:
    """Explicit, recorded choices for how a receptor structure is prepared.

    ``waters``/``ions``/``cofactors`` are independent ``keep``/``remove``
    decisions. Buffers and cryoprotectants have no knob — they are always
    removed — but every removed buffer residue name is recorded.

    ``rebuild_missing_loops`` defaults to ``True`` to match the behaviour the
    pipeline has always had (PDBFixer's ``addMissingAtoms()`` builds the
    residues found by ``findMissingResidues()``). Modelled loops are guesses,
    so whichever way this is set, the affected residue ranges are recorded and
    a run warning is raised when loops are actually built.
    """

    ph: float = 7.4
    waters: HeteroDisposition = "remove"
    ions: HeteroDisposition = "remove"
    cofactors: HeteroDisposition = "remove"
    rebuild_missing_loops: bool = True
    complete_side_chains: bool = True

    @property
    def keeps_any_heterogen(self) -> bool:
        """True when some non-buffer heterogen category is being retained."""
        return "keep" in {self.waters, self.ions, self.cofactors}

    def disposition_for(self, category: HeteroCategory) -> HeteroDisposition:
        """Return the keep/remove decision for a classified category."""
        if category == "water":
            return self.waters
        if category == "ion":
            return self.ions
        if category == "cofactor":
            return self.cofactors
        return "remove"  # buffers are never kept

    def keeps(self, resname: str) -> bool:
        """True when a HETATM residue name survives this policy."""
        return self.disposition_for(classify_heteroresidue(resname)) == "keep"

    def as_dict(self) -> dict[str, Any]:
        return {
            "ph": float(self.ph),
            "waters": self.waters,
            "ions": self.ions,
            "cofactors": self.cofactors,
            "rebuild_missing_loops": bool(self.rebuild_missing_loops),
            "complete_side_chains": bool(self.complete_side_chains),
        }

    @classmethod
    def from_config(
        cls,
        receptor_info: dict[str, Any] | None = None,
        workflow: dict[str, Any] | None = None,
    ) -> ReceptorPrepPolicy:
        """Resolve a policy from receptor config, falling back to workflow defaults.

        Precedence, highest first:

        1. explicit per-receptor ``prep_*`` keys;
        2. the legacy per-receptor ``retain_heterogens`` switch — it has to
           outrank the *workflow* ``prep_*`` defaults, or a project saved
           before this policy existed would silently lose a cofactor it had
           asked to keep;
        3. workflow ``prep_*`` defaults;
        4. workflow-level ``retain_heterogens``;
        5. the class defaults, which reproduce historical behaviour.

        Legacy mapping: ``retain_heterogens: true`` kept non-water HETATMs
        through PDBFixer while waters had already been stripped upstream, so it
        maps to ions=keep, cofactors=keep, waters=remove.
        """
        info = receptor_info or {}
        wf = workflow or {}

        ph_source = info.get("prep_ph", wf.get("physiological_ph", 7.4))
        try:
            ph = float(ph_source)
        except (TypeError, ValueError):
            ph = 7.4

        receptor_legacy = info.get("retain_heterogens")
        workflow_legacy = wf.get("retain_heterogens")

        # "Keep metals and cofactors" sits between the explicit per-category
        # keys and the legacy switch: somebody who set prep_ions explicitly
        # meant it, and the one-switch form must not override the finer control
        # it is a shorthand for.
        keep_metals = _truthy(info.get(KEEP_METALS_AND_COFACTORS_KEY))
        if keep_metals is None:
            keep_metals = _truthy(wf.get(KEEP_METALS_AND_COFACTORS_KEY))

        def _resolve_hetero(key: str, *, legacy_applies: bool) -> HeteroDisposition:
            if info.get(key) is not None:
                return _disposition(info.get(key), "remove")
            if keep_metals and key in {"prep_ions", "prep_cofactors"}:
                return "keep"
            if legacy_applies and receptor_legacy is not None:
                return "keep" if bool(receptor_legacy) else "remove"
            if wf.get(key) is not None:
                return _disposition(wf.get(key), "remove")
            if legacy_applies and workflow_legacy is not None:
                return "keep" if bool(workflow_legacy) else "remove"
            return "remove"

        # retain_heterogens never kept waters (they were stripped upstream of
        # PDBFixer), so it does not feed the water decision.
        waters = _resolve_hetero("prep_waters", legacy_applies=False)
        ions = _resolve_hetero("prep_ions", legacy_applies=True)
        cofactors = _resolve_hetero("prep_cofactors", legacy_applies=True)

        def _resolve_flag(key: str) -> bool:
            if info.get(key) is not None:
                return bool(info.get(key))
            if wf.get(key) is not None:
                return bool(wf.get(key))
            return True

        rebuild = _resolve_flag("prep_rebuild_missing_loops")
        side_chains = _resolve_flag("prep_complete_side_chains")

        return cls(
            ph=ph,
            waters=waters,
            ions=ions,
            cofactors=cofactors,
            rebuild_missing_loops=bool(rebuild),
            complete_side_chains=bool(side_chains),
        )


@dataclass
class ReceptorPrepRecord:
    """What receptor preparation actually did to one structure.

    Serialised into the run manifest so a reviewer can answer "what was done
    to this protein?" without the pipeline logs. Counts are used for waters
    (there are usually hundreds); residue names are listed for everything else.
    """

    policy: ReceptorPrepPolicy = field(default_factory=ReceptorPrepPolicy)
    protonation_engine: str = "pdbfixer"
    waters_removed: int = 0
    waters_kept: int = 0
    ions_removed: list[str] = field(default_factory=list)
    ions_kept: list[str] = field(default_factory=list)
    cofactors_removed: list[str] = field(default_factory=list)
    cofactors_kept: list[str] = field(default_factory=list)
    buffers_removed: list[str] = field(default_factory=list)
    missing_residues_modelled: list[str] = field(default_factory=list)
    missing_residues_left_unmodelled: list[str] = field(default_factory=list)
    missing_side_chains_completed: list[str] = field(default_factory=list)
    nonstandard_residues_replaced: list[str] = field(default_factory=list)
    modified_residues_retained: list[str] = field(default_factory=list)
    terminal_oxt_corrected: int = 0
    notes: list[str] = field(default_factory=list)

    @property
    def heterogens_stripped(self) -> list[str]:
        """Non-water, non-buffer residue names removed — the legacy signal."""
        return sorted(set(self.ions_removed) | set(self.cofactors_removed))

    def as_dict(self) -> dict[str, Any]:
        return {
            "policy": self.policy.as_dict(),
            "ph": float(self.policy.ph),
            "protonation_engine": self.protonation_engine,
            "waters_removed": int(self.waters_removed),
            "waters_kept": int(self.waters_kept),
            "ions_removed": sorted(set(self.ions_removed)),
            "ions_kept": sorted(set(self.ions_kept)),
            "cofactors_removed": sorted(set(self.cofactors_removed)),
            "cofactors_kept": sorted(set(self.cofactors_kept)),
            "buffers_removed": sorted(set(self.buffers_removed)),
            "missing_residues_modelled": list(self.missing_residues_modelled),
            "missing_residues_left_unmodelled": list(self.missing_residues_left_unmodelled),
            "missing_side_chains_completed": list(self.missing_side_chains_completed),
            "nonstandard_residues_replaced": sorted(set(self.nonstandard_residues_replaced)),
            "modified_residues_retained": sorted(set(self.modified_residues_retained)),
            "terminal_oxt_corrected": int(self.terminal_oxt_corrected),
            "notes": list(self.notes),
        }

    def merge_dict(self, payload: dict[str, Any]) -> None:
        """Merge a serialised record back in (used for prep-cache hits)."""
        for key, value in (payload or {}).items():
            if key in {"policy", "ph"}:
                continue
            if hasattr(self, key):
                setattr(self, key, value)


@dataclass(frozen=True)
class LigandPrepPolicy:
    """Explicit, recorded choices for how ligands are prepared for docking.

    Mirrors :class:`ReceptorPrepPolicy` on the ligand side. Defaults reproduce
    the pipeline's historical behaviour: desalting on, Dimorphite-DL
    protonation at the configured pH, tautomer and stereoisomer enumeration
    off, ETKDGv3 embedding with MMFF94s optimisation.
    """

    ph: float = 7.4
    desalt: bool = True
    protonation: bool = True
    max_protonation_states: int = 2
    protonation_dominant_only: bool = False
    tautomers: bool = False
    #: What the config asked for, as opposed to ``tautomers``, which is what the
    #: run will actually do. The two differ when the tier does not license
    #: :attr:`~docking_pro.licensing.tier_manager.Feature.TAUTOMER_ENUM`.
    tautomers_requested: bool = False
    #: Why ``tautomers`` is False while ``tautomers_requested`` is True; ``None``
    #: when they agree.
    tautomer_note: str | None = None
    max_tautomers: int = 3
    stereoisomers: bool = False
    #: What the config asked for, as opposed to ``stereoisomers``, which is what
    #: the run will actually do. The two differ when the tier does not license
    #: :attr:`~docking_pro.licensing.tier_manager.Feature.STEREOISOMER_ENUM`.
    stereoisomers_requested: bool = False
    #: Why ``stereoisomers`` is False while ``stereoisomers_requested`` is True;
    #: ``None`` when they agree.
    stereo_note: str | None = None
    max_stereoisomers: int = 8
    stereo_only_undefined: bool = True
    num_conformers: int = 20
    random_seed: int = 42

    def as_dict(self) -> dict[str, Any]:
        return {
            "ph": float(self.ph),
            "desalt": bool(self.desalt),
            # CONFIGURED, not performed. Unlike ``tautomers`` below, protonation
            # has no tier gate, so this pair mirrors
            # ``workflow.physiological_protonation`` and nothing more. The
            # OUTCOME is ``manifest.ligand_prep.protonation`` (written by
            # ``orchestrator._build_ligand_prep_summary``), whose ``engine`` is
            # None for a run that protonated nothing: these two keys read True /
            # "dimorphite-dl" for every run on an install without dimorphite-dl,
            # where ``chemistry.protonation`` warns and docks the input species.
            # Read the outcome, never this, to say what a run did.
            "protonation": bool(self.protonation),
            "protonation_engine": "dimorphite-dl" if self.protonation else None,
            "max_protonation_states": int(self.max_protonation_states),
            "protonation_dominant_only": bool(self.protonation_dominant_only),
            "tautomers": bool(self.tautomers),
            "tautomers_requested": bool(self.tautomers_requested),
            "tautomer_note": self.tautomer_note,
            "tautomer_engine": "rdkit-MolStandardize" if self.tautomers else None,
            "max_tautomers": int(self.max_tautomers),
            "stereoisomers": bool(self.stereoisomers),
            "stereoisomers_requested": bool(self.stereoisomers_requested),
            "stereo_note": self.stereo_note,
            "max_stereoisomers": int(self.max_stereoisomers),
            "stereo_only_undefined": bool(self.stereo_only_undefined),
            "embedding": "ETKDGv3",
            "forcefield": "MMFF94s",
            "num_conformers": int(self.num_conformers),
            "random_seed": int(self.random_seed),
        }

    @classmethod
    def from_config(
        cls,
        workflow: dict[str, Any] | None = None,
        docking_params: dict[str, Any] | None = None,
    ) -> LigandPrepPolicy:
        """Resolve the ligand policy from the workflow and docking-params blocks."""
        wf = workflow or {}
        dock = docking_params or {}

        def _float(value: Any, default: float) -> float:
            try:
                return float(value)
            except (TypeError, ValueError):
                return default

        def _int(value: Any, default: int) -> int:
            try:
                return int(value)
            except (TypeError, ValueError):
                return default

        # Record the OUTCOME, not the request. ``orchestrator.run_pipeline``
        # enumerates tautomers only when the tier licenses the feature *and* the
        # workflow asked for it, so a policy that mirrored the config key alone
        # put "tautomers were enumerated" in the manifest -- and from there into
        # the methods paragraph -- for every Academic run with the box ticked.
        # Imported here rather than at module scope: this module is otherwise
        # dependency-free and is imported from the licensing-adjacent side.
        from docking_pro.licensing.tier_manager import Feature, get_tier_manager

        tautomers_requested = bool(wf.get("tautomer_enum", False))
        tautomers_licensed = get_tier_manager().is_feature_enabled(Feature.TAUTOMER_ENUM)
        tautomers_ran = tautomers_requested and tautomers_licensed
        tautomer_note = (
            TAUTOMER_ENUM_TIER_MESSAGE if tautomers_requested and not tautomers_licensed else None
        )

        # Same gate for stereoisomers. Unlike tautomers, nothing checked this
        # one at all: the orchestrator expanded on the config switch alone and
        # ``dry_run`` had no stereo check, so an Academic run silently used a
        # Pro feature. Recording the outcome here closes both layers at once --
        # the orchestrator gates on ``stereoisomers`` and the validator raises
        # ``STEREOISOMER_ENUM_TIER_MESSAGE`` from the same two facts.
        stereo_requested = bool(wf.get("stereo_enum", False))
        stereo_licensed = get_tier_manager().is_feature_enabled(Feature.STEREOISOMER_ENUM)
        stereo_ran = stereo_requested and stereo_licensed
        stereo_note = (
            STEREOISOMER_ENUM_TIER_MESSAGE if stereo_requested and not stereo_licensed else None
        )

        return cls(
            ph=_float(wf.get("physiological_ph"), 7.4),
            desalt=bool(wf.get("allow_desalt", True)),
            protonation=bool(wf.get("physiological_protonation", True)),
            max_protonation_states=_int(wf.get("max_protonation_states"), 2),
            protonation_dominant_only=bool(wf.get("protonation_dominant_only", False)),
            tautomers=tautomers_ran,
            tautomers_requested=tautomers_requested,
            tautomer_note=tautomer_note,
            max_tautomers=_int(wf.get("max_tautomers"), 3),
            stereoisomers=stereo_ran,
            stereoisomers_requested=stereo_requested,
            stereo_note=stereo_note,
            max_stereoisomers=_int(wf.get("max_stereoisomers"), 8),
            stereo_only_undefined=bool(wf.get("stereo_only_undefined", True)),
            num_conformers=_int(dock.get("num_conformers"), 20),
            random_seed=_int(dock.get("random_seed"), 42),
        )


@dataclass
class LigandPrepRecord:
    """What ligand preparation did to one docked structure.

    One record per *docked* entry, which may be a variant of a parent library
    compound (``parent`` differs from the entry name, and ``variant_of`` names
    the expansion that produced it).
    """

    name: str = ""
    parent: str = ""
    smiles: str = ""
    input_smiles: str = ""
    variant_of: list[str] = field(default_factory=list)
    desalted: bool = False
    undefined_stereocenters: int = 0
    embedding: str = "ETKDGv3"
    forcefield: str = "MMFF94s"
    conformers_requested: int = 0
    conformers_embedded: int = 0
    mmff_optimized: bool = False
    selected_conformer_energy_kcal_mol: float | None = None
    pdbqt_tool: str = "unknown"
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "parent": self.parent or self.name,
            "smiles": self.smiles,
            "input_smiles": self.input_smiles or self.smiles,
            "variant_of": list(self.variant_of),
            "desalted": bool(self.desalted),
            "undefined_stereocenters": int(self.undefined_stereocenters),
            "embedding": self.embedding,
            "forcefield": self.forcefield,
            "conformers_requested": int(self.conformers_requested),
            "conformers_embedded": int(self.conformers_embedded),
            "mmff_optimized": bool(self.mmff_optimized),
            "selected_conformer_energy_kcal_mol": self.selected_conformer_energy_kcal_mol,
            "pdbqt_tool": self.pdbqt_tool,
            "notes": list(self.notes),
        }
