"""Receptor preparation: PDB download, cleaning, protonation, PDBQT."""

from __future__ import annotations

import contextlib
import glob
import math
import os
import random
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import requests
from Bio.PDB import PDBIO, PDBParser, Select

from docking_pro.logging_config import get_logger
from docking_pro.paths import contained_join, rel, validate_path_component
from docking_pro.pipeline.docking_engine import add_run_warning
from docking_pro.pipeline.pdb_quality import ensure_pdb_quality_cached
from docking_pro.pipeline.pipeline_utils import (
    clean_subprocess_env,
    resolve_tool_path,
    run_external_command,
)
from docking_pro.pipeline.prep_policy import (
    KEEP_METALS_AND_COFACTORS_KEY as _KEEP_METALS_AND_COFACTORS_KEY,
    SOLVENT_RESNAMES,
    WATER_RESNAMES,
    ReceptorPrepPolicy,
    ReceptorPrepRecord,
    classify_heteroresidue,
    is_modified_polymer_residue,
)

logger = get_logger(__name__)

@dataclass
class ReceptorPrepResult:
    """Outcome of receptor PDBQT preparation, recording which toolchain succeeded.

    ``tool`` is one of ``"meeko"``, ``"adfr"``, or ``"openbabel"`` (best fidelity
    first) so manifest/UI consumers can render a prep-quality badge without
    re-parsing pipeline logs. ``heterogens_stripped`` carries any non-water
    HETATM residue names PDBFixer removed upstream (see
    :func:`add_hydrogens_pdbfixer`), merged in by the caller.

    ``preparation`` is the serialised :class:`ReceptorPrepRecord` — the full
    account of what was done to the structure (pH, heterogen dispositions,
    modelled loops and side chains) for the run manifest and audit trail. It
    is empty when prep ran without an explicit policy.
    """

    pdbqt_path: str
    tool: str
    heterogens_stripped: list[str] = field(default_factory=list)
    preparation: dict = field(default_factory=dict)


#: Re-exported so the API, the Setup UI and the benchmark script all name the
#: same key. The resolution itself lives in
#: :meth:`docking_pro.pipeline.prep_policy.ReceptorPrepPolicy.from_config`, so
#: every receptor-prep call site honours it without knowing it exists.
#:
#: Why it exists: metalloproteins are a large slice of real targets, and the
#: shipped default strips their metal. ``docs/SCIENTIFIC_LIMITATIONS.md`` says
#: so, but a user who has not read it docks into a pocket missing its catalytic
#: zinc and gets a plausible-looking score for the wrong site. One named switch
#: makes that a choice rather than an accident. It does not change the default:
#: unset or false, prep is byte-for-byte what it was.
KEEP_METALS_AND_COFACTORS_KEY = _KEEP_METALS_AND_COFACTORS_KEY

#: Label and help text for the Setup UI, kept next to the key so the two cannot
#: drift. Waters are deliberately not part of this switch: a conserved bridging
#: water and a catalytic metal are different decisions.
KEEP_METALS_AND_COFACTORS_LABEL = "Keep metals and cofactors"

KEEP_METALS_AND_COFACTORS_HELP = (
    "Keep the receptor's metal ions and cofactors (Zn, Mg, Mn, Fe, Ca, HEM, NAD, ...) "
    "instead of stripping them. Turn this on for a metalloprotein: docking into a site "
    "whose catalytic metal has been removed still returns a score, and that score is for "
    "the wrong pocket. Equivalent to setting both Ions/metals and Other heteroatoms to "
    "Keep; the per-category dropdowns still win where they are set explicitly. Buffers "
    "and cryoprotectants are still removed, and waters remain a separate choice."
)


def keep_metals_and_cofactors_overrides() -> dict[str, str]:
    """The per-category dispositions this switch is shorthand for.

    One function so the API, the UI and
    ``scripts/run_validation_benchmark.py``'s ``--keep-ions`` /
    ``--keep-cofactors`` cannot disagree about what it means.
    """
    return {"prep_ions": "keep", "prep_cofactors": "keep"}


def _crystallographic_heterogen_resnames(pdb_path: Path) -> set[str]:
    """Return distinct non-water HETATM residue names present in a PDB file.

    Used to detect whether PDBFixer's ``removeHeterogens`` is about to drop
    metals/cofactors (as opposed to only crystallographic water), so the
    caller can decide whether a run-warning is warranted.
    """
    resnames: set[str] = set()
    try:
        text = pdb_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return resnames
    for line in text.splitlines():
        if line.startswith("HETATM"):
            resname = line[17:20].strip()
            if resname and resname not in SOLVENT_RESNAMES:
                resnames.add(resname)
    return resnames


def _strip_non_protein_hetatms(pdb_path: Path) -> list[str]:
    """Remove HETATM records from a PDB file (PDBFixer-equivalent default).

    Returns the distinct non-water heterogen residue names that were removed.
    ATOM records and non-coordinate records are preserved.
    """
    path = Path(pdb_path)
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return []
    stripped_resnames = _crystallographic_heterogen_resnames(path)
    kept: list[str] = []
    for line in text.splitlines(keepends=True):
        if line.startswith("HETATM"):
            continue
        kept.append(line)
    path.write_text("".join(kept), encoding="utf-8")
    return sorted(stripped_resnames)


def preferred_receptor_prep_tool() -> str:
    """Return the highest-fidelity receptor PDBQT tool that is actually runnable.

    Resolves against the same PATH the tools are invoked with (see
    :func:`resolve_tool_path`), so the reported preference does not disagree with
    what :func:`protein_to_pdbqt` manages to run.

    READ THE CAVEAT BEFORE RELYING ON THAT, because it is a guarantee about
    *agreement*, not about dispatch. :func:`protein_to_pdbqt` does **not**
    dispatch on this function: ``_try_meeko`` runs unconditionally with
    ``resolve_tool_path(...) or "mk_prepare_receptor.py"``, and that bare-name
    fallback is resolved by the OS against the parent process's real PATH. The
    two therefore agree only while :func:`clean_subprocess_env`'s PATH can
    resolve the tools the OS would resolve. It could not off POSIX until
    2026-12-23 — the PATH was ``":".join(...)`` over ``/usr/local/bin``,
    ``/usr/bin`` and ``/bin``, so it had no usable entry at all, this function
    reported ``"openbabel"`` whatever was installed, and a run could still come
    back tagged ``"meeko"``. Fixed in :func:`_cleaned_path`, and pinned by
    tests/test_pipeline_utils.py::test_off_posix_the_preference_reports_the_tool_that_is_on_the_real_path.
    If that PATH is ever narrowed again so that it cannot see a tool the OS can,
    this sentence stops being true and that test is what will say so.
    """
    if resolve_tool_path("mk_prepare_receptor.py"):
        return "meeko"
    if resolve_tool_path("prepare_receptor"):
        return "adfr"
    return "openbabel"


#: Receptor prep toolchains, **best fidelity first**. This tuple is the only
#: place the fidelity order lives: :data:`_RECEPTOR_PREP_TOOL_RANK` is derived
#: from it, so reordering these entries reorders the ranking.
#:
#: ``"unknown"`` is deliberately **not** a member. It is the sentinel
#: ``orchestrator._read_prep_result_cache`` injects when a workspace's
#: ``.prep_tool.json`` sidecar is missing or unreadable — the absence of a
#: record, not a toolchain — so it must rank exactly as every other name this
#: table does not know: not at all.
_RECEPTOR_PREP_TOOLS: tuple[str, ...] = ("meeko", "adfr", "openbabel")

#: Fidelity rank of a receptor prep toolchain, **higher = better prepared**.
#: One scale, one polarity, written down once.
#:
#: Until 2026-12-29 ``orchestrator`` held a *second* table over these same names
#: with the opposite polarity — ``_PREP_TOOL_RANK = {"meeko": 0, "adfr": 1,
#: "openbabel": 2, "unknown": 3}``, higher = *worse* — seven lines below its
#: import of this one, and read both through a bare ``.get(name, N)``. The
#: integer ``3`` meant "the best tool there is" in this table and "the worst tool
#: there is" in that one, and the two call sites were visually identical. Neither
#: default was wrong — both happened to fail safe — but a third table copied
#: from them was not: see ``export/methods_export.py``.
_RECEPTOR_PREP_TOOL_RANK: dict[str, int] = {
    tool: rank for rank, tool in enumerate(reversed(_RECEPTOR_PREP_TOOLS), start=1)
}


def receptor_prep_tool_rank(tool: str) -> int | None:
    """Fidelity rank of *tool*, **higher = better prepared**, or ``None``.

    ``None`` means this scale does not rank *tool*: the ``"unknown"`` sentinel a
    workspace with no prep sidecar yields, or any name no release of this
    pipeline writes. **There is deliberately no default**, because a default is
    how a rank scale lies — a caller reading an integer out of a bare
    ``.get(name, N)`` cannot tell a ranked tool from an unranked one, and the
    ``N`` it picked means opposite things under opposite polarities.

    Callers must therefore decide for themselves what an unranked tool means.
    Both callers in this codebase decide "treat it as the lowest fidelity there
    is", but in opposite mechanical directions, which is why they go through
    :func:`receptor_prep_tool_is_at_least` and
    :func:`lowest_fidelity_receptor_prep` rather than compare these integers.
    """
    return _RECEPTOR_PREP_TOOL_RANK.get(str(tool).strip().lower())


def receptor_prep_tool_is_at_least(candidate: str, required: str) -> bool:
    """Is *candidate* at least as high-fidelity a prep toolchain as *required*?

    ``False`` whenever either name is unranked, which is the cautious direction
    on both sides: a cached receptor of unknown provenance is never good enough
    to reuse, and an unranked *required* tool is not a bar anything can clear.
    Under the old bare ``.get(name, 0)`` an unranked *required* tool ranked
    ``0`` and was therefore cleared by everything, ``"unknown"`` included —
    unreachable today only because :func:`preferred_receptor_prep_tool` returns
    a closed set of three ranked names.
    """
    candidate_rank = receptor_prep_tool_rank(candidate)
    required_rank = receptor_prep_tool_rank(required)
    if candidate_rank is None or required_rank is None:
        return False
    return candidate_rank >= required_rank


def _receptor_prep_fidelity_key(tool: str) -> tuple[int, int]:
    """Sort key over prep toolchains, **lowest fidelity first**.

    ``(0, 0)`` for an unranked tool puts it below every ranked one, so ``min``
    over this key picks it; ranked tools sort by rank inside ``(1, ...)``.
    """
    rank = receptor_prep_tool_rank(tool)
    return (0, 0) if rank is None else (1, rank)


def lowest_fidelity_receptor_prep(
    results: Sequence[ReceptorPrepResult],
) -> ReceptorPrepResult:
    """The lowest-fidelity result in *results*; the first of them, on a tie.

    An unranked ``tool`` — ``"unknown"`` included — is the lowest fidelity
    there is, so a target whose prep provenance is partly unrecorded is reported
    at that provenance rather than at its best member's. That is the cautious
    direction, and it is decided here rather than by a table default.

    Raises :exc:`ValueError` on an empty sequence, as the ``max`` it replaced
    did.
    """
    if not results:
        raise ValueError("lowest_fidelity_receptor_prep() given no results")
    return min(results, key=lambda result: _receptor_prep_fidelity_key(result.tool))


def run_system_command(cmd: list[str], **kwargs):
    """Run an external tool as an argument list with a sanitized environment.

    Never uses ``shell=True`` — commands are always passed as argument lists so
    receptor/ligand paths or residue tokens containing spaces or shell
    metacharacters cannot break or alter the invoked command (P1-007).
    """
    return run_external_command(cmd, env=clean_subprocess_env(), **kwargs)


def chain_suffix(chain_mode: str, chains: list[str]) -> str:
    """Build a filename suffix describing selected chains."""
    if chain_mode == "all" or not chains:
        return "allchains"
    if len(chains) == 1:
        return f"chain{chains[0]}"
    return "chains" + "".join(chains)


def receptor_basename(
    target_name: str,
    chain_mode: str,
    chains: list[str],
    *,
    member_suffix: str = "",
    reduced: bool = False,
) -> str:
    """Return the base filename stem for prepared receptor artifacts."""
    base = f"{target_name}_{chain_suffix(chain_mode, chains)}_protonated"
    if reduced:
        base = f"{base}_reduced"
    if member_suffix:
        safe_suffix = member_suffix.strip("_")
        return f"{base}__{safe_suffix}"
    return base


def normalize_chain_selection(target_info: dict) -> tuple[str, list[str]]:
    """Resolve chain_mode and chains list from receptor config."""
    chain_mode = target_info.get("chain_mode", "single")
    if chain_mode == "all":
        return "all", []
    chains = target_info.get("chains")
    if chains:
        return chain_mode, [str(c).strip() for c in chains if str(c).strip()]
    legacy_chain = str(target_info.get("chain", "A")).strip() or "A"
    return chain_mode, [legacy_chain]


def download_pdb(pdb_id: str, output_dir: str | Path | None = None) -> str:
    """Download a structure from RCSB PDB.

    Also parses and caches structural quality metadata (resolution, R-free,
    experimental method) from the legacy header on every call — cheap since
    the full text is already in hand (fresh download) or on disk (cache hit),
    and :func:`ensure_pdb_quality_cached` no-ops once a PDB id is recorded.
    """
    target_dir = Path(output_dir) if output_dir else rel("proteins", "raw")
    target_dir.mkdir(parents=True, exist_ok=True)
    output_path = target_dir / f"{pdb_id.upper()}.pdb"

    if output_path.exists():
        ensure_pdb_quality_cached(pdb_id, output_path)
        return str(output_path)

    url = f"https://files.rcsb.org/download/{pdb_id.upper()}.pdb"
    logger.info("Downloading PDB %s from RCSB", pdb_id)
    response = requests.get(url, timeout=60)
    response.raise_for_status()
    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=target_dir,
            prefix=f".{output_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_path = Path(handle.name)
            handle.write(response.text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, output_path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    ensure_pdb_quality_cached(pdb_id, output_path)
    return str(output_path)


def _is_hetero_residue(residue) -> bool:
    """True for HETATM residues (including waters), False for polymer residues.

    Biopython encodes this in the residue id's hetero flag: ``" "`` for
    standard polymer residues, ``"W"`` for water, ``"H_<resname>"`` for other
    heterogens. Relying on the flag rather than the residue name matters —
    classifying by name alone would send every amino acid down the heterogen
    path (``ALA`` is not a known water/ion/buffer, so it would be treated as a
    cofactor and dropped when cofactors are removed).
    """
    try:
        hetflag = residue.get_id()[0]
    except (AttributeError, IndexError, TypeError):
        return False
    return bool(str(hetflag).strip())


class ChainSelect(Select):
    """Filter chains and apply the heterogen disposition policy.

    With no policy the historical behaviour is reproduced exactly: every
    water, ion and buffer residue in :data:`SOLVENT_RESNAMES` is dropped and
    everything else is kept. With a policy, waters, ions and cofactors are
    decided independently and each decision is tallied into ``record``.
    """

    def __init__(
        self,
        chain_ids: list[str] | None = None,
        policy: ReceptorPrepPolicy | None = None,
        record: ReceptorPrepRecord | None = None,
    ) -> None:
        self.chain_ids = chain_ids
        self.policy = policy
        self.record = record

    def accept_chain(self, chain) -> bool:
        if self.chain_ids is None:
            return True
        return chain.id in self.chain_ids

    def accept_residue(self, residue) -> bool:
        resname = residue.get_resname().strip().upper()
        if self.policy is None:
            return resname not in SOLVENT_RESNAMES

        if not _is_hetero_residue(residue) and resname not in WATER_RESNAMES:
            return True

        # 07#2: a modified polymer residue (MSE, SEP, HYP, MLY...) carries a
        # HETATM flag but is part of the chain. Classifying it sent it to the
        # "cofactor" catch-all and deleted it under the default policy, leaving
        # a backbone gap and robbing PDBFixer's replaceNonstandardResidues() of
        # the residue it exists to convert.
        if is_modified_polymer_residue(resname):
            if self.record is not None:
                self.record.modified_residues_retained.append(resname)
            return True

        category = classify_heteroresidue(resname)
        keep = self.policy.disposition_for(category) == "keep"
        if self.record is not None:
            self._tally(category, resname, keep)
        return keep

    def _tally(self, category: str, resname: str, keep: bool) -> None:
        record = self.record
        if record is None:
            return
        if category == "water":
            if keep:
                record.waters_kept += 1
            else:
                record.waters_removed += 1
        elif category == "ion":
            (record.ions_kept if keep else record.ions_removed).append(resname)
        elif category == "buffer":
            if not keep:
                record.buffers_removed.append(resname)
        else:
            (record.cofactors_kept if keep else record.cofactors_removed).append(resname)


def clean_protein(
    pdb_path: str | Path,
    chain_ids: list[str] | None = None,
    output_dir: str | Path | None = None,
    output_suffix: str | None = None,
    *,
    policy: ReceptorPrepPolicy | None = None,
    record: ReceptorPrepRecord | None = None,
) -> str:
    """Extract selected chains (or all chains) from a PDB file.

    When ``policy`` is given, waters/ions/cofactors are kept or dropped per
    that policy and the decisions are tallied into ``record``; otherwise the
    historical flat solvent strip is applied.
    """
    pdb_path = Path(pdb_path)
    target_dir = Path(output_dir) if output_dir else rel("proteins", "clean")
    target_dir.mkdir(parents=True, exist_ok=True)

    if output_suffix:
        suffix = output_suffix
    elif chain_ids is None:
        suffix = "allchains"
    elif len(chain_ids) == 1:
        suffix = f"chain{chain_ids[0]}"
    else:
        suffix = "chains" + "".join(chain_ids)

    output_path = target_dir / f"{pdb_path.stem}_{suffix}.pdb"

    parser = PDBParser(QUIET=True)
    structure = parser.get_structure(pdb_path.stem, str(pdb_path))
    io = PDBIO()
    io.set_structure(structure)
    io.save(str(output_path), ChainSelect(chain_ids, policy=policy, record=record))
    return str(output_path)


def _distance(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))


def _mirror_bond_position(
    center: tuple[float, float, float],
    neighbor_a: tuple[float, float, float],
    neighbor_b: tuple[float, float, float],
) -> tuple[float, float, float]:
    """Return an ideal sp2 substituent position for ``center``'s third bond.

    Given two existing bonded neighbors of a trigonal-planar atom, the third
    substituent direction is (to a good approximation) the negated sum of the
    other two normalized bond vectors. Bond length is taken from
    ``center``-``neighbor_b`` so the new position matches the local geometry
    (e.g. a carboxylate C-O bond length).
    """

    def _unit(vec: tuple[float, float, float]) -> tuple[float, float, float]:
        norm = math.sqrt(sum(component**2 for component in vec)) or 1.0
        return tuple(component / norm for component in vec)

    e1 = _unit(tuple(neighbor_a[i] - center[i] for i in range(3)))
    e2 = _unit(tuple(neighbor_b[i] - center[i] for i in range(3)))
    bond_length = _distance(center, neighbor_b)
    summed = tuple(-(e1[i] + e2[i]) for i in range(3))
    e3 = _unit(summed)
    return tuple(center[i] + bond_length * e3[i] for i in range(3))


_OXT_IMPLAUSIBLE_DISTANCE_A = 2.0


def _fix_implausible_terminal_oxt(pdb_path: str | Path) -> int:
    """Repair C-terminal OXT atoms placed implausibly close to CA.

    PDBFixer's ``addMissingAtoms()`` occasionally places a newly-added
    C-terminal carboxylate oxygen (OXT) only ~1.8 Å from CA instead of the
    expected ~2.2-2.5 Å for a non-bonded 1-3 contact. Downstream, Meeko's
    RDKit-based bond-order perception (``mk_prepare_receptor.py``) reads that
    implausibly short contact as a real bond, inflating CA to five bonds and
    raising an ``AtomValenceException`` — observed on 1HSG (HIV protease
    chain A), which otherwise has no altLoc/missing-atom/multi-chain issues.

    Re-derives OXT from ideal sp2 carboxylate geometry (mirroring the
    existing C-O bond across the CA-C axis) whenever the CA-OXT distance
    looks implausible. Returns the number of residues corrected; a no-op
    (returns 0) for receptors that never had a poorly-placed OXT, so it is
    safe to call unconditionally on every prepared receptor.
    """
    path = Path(pdb_path)
    try:
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    except OSError:
        return 0

    residues: dict[tuple[str, str, str], dict[str, int]] = {}
    for idx, line in enumerate(lines):
        if not (line.startswith("ATOM") or line.startswith("HETATM")):
            continue
        if len(line) < 54:
            continue
        name = line[12:16].strip()
        key = (line[21], line[22:26], line[26])
        residues.setdefault(key, {})[name] = idx

    def _coord(idx: int) -> tuple[float, float, float]:
        line = lines[idx]
        return (float(line[30:38]), float(line[38:46]), float(line[46:54]))

    def _set_coord(idx: int, xyz: tuple[float, float, float]) -> None:
        line = lines[idx]
        lines[idx] = f"{line[:30]}{xyz[0]:8.3f}{xyz[1]:8.3f}{xyz[2]:8.3f}{line[54:]}"

    fixed = 0
    for atom_idx in residues.values():
        if not {"CA", "C", "O", "OXT"}.issubset(atom_idx):
            continue
        ca = _coord(atom_idx["CA"])
        c = _coord(atom_idx["C"])
        o = _coord(atom_idx["O"])
        oxt = _coord(atom_idx["OXT"])
        if _distance(ca, oxt) >= _OXT_IMPLAUSIBLE_DISTANCE_A:
            continue
        new_oxt = _mirror_bond_position(c, ca, o)
        _set_coord(atom_idx["OXT"], new_oxt)
        fixed += 1

    if fixed:
        path.write_text("".join(lines), encoding="utf-8")
    return fixed


def _residue_label(chain_id: Any, resname: Any, resnum: Any) -> str:
    """Format a residue as ``CHAIN:RESNAME<number>`` for the prep record."""
    chain = str(chain_id or "?")
    name = str(resname or "UNK").strip().upper()
    return f"{chain}:{name}{resnum}"


def _record_missing_residues(fixer: Any, record: ReceptorPrepRecord, *, modelled: bool) -> list[str]:
    """Describe PDBFixer's ``missingResidues`` as ``chain:after-residue`` labels.

    ``fixer.missingResidues`` maps ``(chain_index, insert_position)`` to the
    list of residue names that are absent from the deposited coordinates. The
    insert position is an index into the chain's *present* residues, so the
    label is anchored to the residue the gap follows — which is what a
    reviewer needs to locate a modelled loop in the structure.
    """
    labels: list[str] = []
    missing = getattr(fixer, "missingResidues", None) or {}
    try:
        chains = list(fixer.topology.chains())
    except Exception:  # pragma: no cover - defensive, topology always present
        chains = []
    for (chain_index, insert_at), resnames in sorted(missing.items()):
        chain_id = "?"
        anchor = ""
        if 0 <= chain_index < len(chains):
            chain = chains[chain_index]
            chain_id = str(getattr(chain, "id", chain_index))
            residues = list(chain.residues())
            if residues:
                position = min(max(int(insert_at) - 1, 0), len(residues) - 1)
                anchor_residue = residues[position]
                anchor = str(getattr(anchor_residue, "id", "") or "")
        count = len(list(resnames))
        suffix = f" after {anchor}" if anchor else ""
        labels.append(f"{chain_id}:{count} residue(s){suffix}")
    if modelled:
        record.missing_residues_modelled = labels
    else:
        record.missing_residues_left_unmodelled = labels
    return labels


def _record_missing_side_chains(fixer: Any, record: ReceptorPrepRecord) -> None:
    """Record residues whose absent heavy atoms PDBFixer completed."""
    labels: list[str] = []
    for residue, atoms in (getattr(fixer, "missingAtoms", None) or {}).items():
        if not atoms:
            continue
        chain = getattr(getattr(residue, "chain", None), "id", "?")
        labels.append(_residue_label(chain, getattr(residue, "name", "UNK"), getattr(residue, "id", "")))
    record.missing_side_chains_completed = sorted(set(labels))


def _obabel() -> str:
    """Absolute path to the Open Babel the prep stages should use.

    More than one ``obabel`` can be installed (the container has 3.1.1 in
    ``/usr/bin`` and 3.2.1 in ``/opt/venv/bin``), and ``subprocess`` picks
    whichever the *launching shell's* PATH finds first — so the same code
    silently used a different Open Babel depending on how the process was
    started, which showed up as benchmark numbers that would not reproduce.
    Resolve against the cleaned PATH instead and run the absolute path.
    """
    return resolve_tool_path("obabel") or "obabel"


def _validated_ph(pH: float) -> float:
    """The pH to protonate at, or a hard failure (07#8).

    Open Babel reads this value with ``strtod``, which does not report an error:
    anything it cannot parse silently becomes 0.0, which would protonate the
    receptor as if in strong acid while the manifest recorded whatever was asked
    for. Rejecting it here means a configuration mistake stops the run instead.
    """
    try:
        value = float(pH)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Protonation pH is not a number: {pH!r}") from exc
    if not math.isfinite(value) or not 0.0 <= value <= 14.0:
        raise ValueError(f"Protonation pH is out of range (0-14): {value}")
    return value


def _obabel_protonate_command(input_path: Path, output_path: Path, pH: float) -> list[str]:
    """Open Babel's pH-dependent protonation command (07#8).

    The option is ``-p <pH>``. ``--pH`` is not an Open Babel option at all:
    ``obabel`` has no whitelist for long options, so it stored ``--pH`` under
    that name in its general-options map and nothing ever read it. The call was
    accepted without error or a non-zero exit, and the pH was silently dropped -
    leaving ``-h``, which adds hydrogens in their neutral form, so Asp, Glu, Lys
    and His came out in the wrong charge states.

    ``-h`` is deliberately not passed alongside ``-p``. Open Babel applies ``-h``
    first and then skips ``-p`` with only a warning, so the two together mean no
    pH model at all - exactly the behaviour being fixed.
    """
    return [
        _obabel(),
        str(input_path),
        "-O",
        str(output_path),
        "-p",
        f"{float(pH):.2f}",
    ]


# Receptor preparation has to be reproducible: the same input PDB and the same
# policy must give byte-identical output, or a benchmark number cannot be
# republished and two users comparing the same target see different scores.
#
# Two stages of the PDBFixer/OpenMM path are stochastic:
#   * ``PDBFixer.addMissingAtoms`` minimises rebuilt atoms with a Langevin
#     integrator whose random seed defaults to a nondeterministic value.
#   * ``openmm.app.Modeller.addHydrogens`` (called by ``addMissingHydrogens``)
#     places every new hydrogen at a *random* position drawn from the stdlib
#     ``random`` module and then runs only a short local minimisation, so the
#     final hydrogen coordinates depend on the process-wide RNG state.
#   * both of those minimisations run on OpenMM's CPU platform, which sums
#     forces across threads in nondeterministic order. Measured: even with
#     both seeds pinned, two calls *in the same process* gave different
#     coordinates until the CPU platform was pinned to a single thread.
#
# Measured before this was fixed: two identical runs of 1H23 produced receptors
# differing in 901 hydrogen positions (up to 2.18 A, zero heavy-atom
# differences), and the redocked pose moved from 2.57 A to 3.14 A RMSD.
PREP_RANDOM_SEED = 20250101


@contextlib.contextmanager
def _deterministic_openmm(seed: int = PREP_RANDOM_SEED):
    """Make the PDBFixer/OpenMM prep block reproducible, then undo the changes.

    Pins the stdlib RNG and forces the OpenMM CPU platform onto a single
    thread, then restores both, so preparing a receptor cannot silently make
    the rest of the process deterministic or hold the thread count down for
    code that wants the parallel platform.

    The thread count is set through ``Platform.setPropertyDefaultValue``
    rather than ``OPENMM_CPU_THREADS``: that variable is only read when the
    CPU plugin is loaded, so setting it after ``openmm`` has been imported
    has no effect. Yields the pinned platform (``None`` if OpenMM is absent)
    for the caller to hand to PDBFixer.
    """
    state = random.getstate()
    random.seed(seed)
    platform = None
    previous_threads = None
    try:
        from openmm import Platform

        platform = Platform.getPlatformByName("CPU")
        previous_threads = platform.getPropertyDefaultValue("Threads")
        platform.setPropertyDefaultValue("Threads", "1")
    except Exception as exc:  # pragma: no cover - OpenMM missing or no CPU platform
        logger.debug("Could not pin the OpenMM CPU platform to one thread: %s", exc)
        platform = None
    try:
        yield platform
    finally:
        random.setstate(state)
        if platform is not None and previous_threads is not None:
            platform.setPropertyDefaultValue("Threads", previous_threads)


def add_hydrogens_pdbfixer(
    input_pdb: str | Path,
    output_pdb: str | Path,
    pH: float = 7.4,
    *,
    retain_heterogens: bool = False,
    policy: ReceptorPrepPolicy | None = None,
    record: ReceptorPrepRecord | None = None,
) -> tuple[str, list[str]]:
    """Protonate a receptor using PDBFixer or OpenBabel fallback.

    When ``policy`` is supplied it is authoritative: its ``ph`` overrides the
    ``pH`` argument, its heterogen dispositions replace ``retain_heterogens``,
    and ``rebuild_missing_loops``/``complete_side_chains`` control whether
    absent residues and side-chain atoms are modelled. Everything the stage
    does is tallied into ``record`` (see :class:`ReceptorPrepRecord`).

    Returns ``(output_pdb_path, heterogens_stripped)`` where
    ``heterogens_stripped`` lists any non-water, non-buffer HETATM residue
    names removed at this stage. Note that when a policy is active the
    categorical strip already happened in :func:`clean_protein`, so this list
    is normally empty and the authoritative detail lives in ``record``.
    """
    input_pdb = Path(input_pdb)
    output_pdb = Path(output_pdb)
    output_pdb.parent.mkdir(parents=True, exist_ok=True)
    heterogens_stripped: list[str] = []

    if policy is not None:
        pH = float(policy.ph)
        retain_heterogens = policy.keeps_any_heterogen
    if record is not None:
        record.protonation_engine = "pdbfixer"

    try:
        from openmm.app import PDBFile
        from pdbfixer import PDBFixer

        heterogen_resnames = _crystallographic_heterogen_resnames(input_pdb)

        fixer = PDBFixer(filename=str(input_pdb))
        fixer.findMissingResidues()
        if policy is not None and not policy.rebuild_missing_loops:
            if record is not None:
                _record_missing_residues(fixer, record, modelled=False)
            fixer.missingResidues = {}
        elif record is not None:
            modelled = _record_missing_residues(fixer, record, modelled=True)
            if modelled:
                loop_warning = (
                    f"{input_pdb.name}: {len(modelled)} missing-residue gap(s) were rebuilt by "
                    f"PDBFixer ({'; '.join(modelled)}). Modelled loops are predictions, not "
                    "experimental coordinates — if one borders the binding site, treat poses and "
                    "scores for this target with caution."
                )
                logger.warning(loop_warning)
                add_run_warning(loop_warning)
        fixer.findNonstandardResidues()
        if record is not None:
            record.nonstandard_residues_replaced = sorted(
                {
                    f"{getattr(residue, 'name', 'UNK')}->{replacement}"
                    for residue, replacement in (getattr(fixer, "nonstandardResidues", None) or [])
                }
            )
        fixer.replaceNonstandardResidues()
        if retain_heterogens:
            if policy is not None:
                logger.info(
                    "%s: heterogen removal already applied by the preparation policy "
                    "(waters=%s, ions=%s, cofactors=%s); leaving PDBFixer's removeHeterogens off.",
                    input_pdb.name,
                    policy.waters,
                    policy.ions,
                    policy.cofactors,
                )
            else:
                logger.info(
                    "Retaining heterogens in %s (custom receptor / retain_heterogens=True).",
                    input_pdb.name,
                )
        else:
            fixer.removeHeterogens(keepWater=False)
            if heterogen_resnames:
                heterogens_stripped = sorted(heterogen_resnames)
                heterogen_warning = (
                    f"{input_pdb.name}: PDBFixer removed non-water heterogen(s) "
                    f"({', '.join(heterogens_stripped)}) — if any of these is a catalytic "
                    "metal ion or cofactor required for ligand binding, this receptor is no longer "
                    "structurally representative and results may not reflect true binding-site "
                    "geometry. Upload a custom PDB and enable Retain heterogens/cofactors."
                )
                logger.warning(heterogen_warning)
                add_run_warning(heterogen_warning)
            else:
                logger.info(
                    "Removed crystallographic heterogens (water/ions only) from %s.",
                    input_pdb.name,
                )
        fixer.findMissingAtoms()
        if record is not None:
            _record_missing_side_chains(fixer, record)
        if policy is not None and not policy.complete_side_chains:
            fixer.missingAtoms = {}
            fixer.missingTerminals = {}
            if record is not None and record.missing_side_chains_completed:
                record.notes.append(
                    "complete_side_chains=false: "
                    f"{len(record.missing_side_chains_completed)} residue(s) were left with "
                    "incomplete heavy atoms"
                )
                record.missing_side_chains_completed = []
        # See PREP_RANDOM_SEED: both calls below are stochastic by default.
        with _deterministic_openmm() as deterministic_platform:
            if deterministic_platform is not None:
                fixer.platform = deterministic_platform
            try:
                fixer.addMissingAtoms(seed=PREP_RANDOM_SEED)
            except TypeError:
                # Older PDBFixer: addMissingAtoms() takes no seed argument.
                fixer.addMissingAtoms()
            fixer.addMissingHydrogens(pH)
        if record is not None:
            record.notes.append(
                f"hydrogens added by PDBFixer at pH {float(pH):.2f} "
                f"(deterministic, seed {PREP_RANDOM_SEED})"
            )
        with open(output_pdb, "w", encoding="utf-8") as handle:
            PDBFile.writeFile(fixer.topology, fixer.positions, handle)
    except ImportError:
        warning = (
            f"PDBFixer unavailable; {input_pdb.name} was protonated with OpenBabel instead — "
            "missing residues/atoms will not be rebuilt, which can affect binding-site accuracy."
        )
        logger.warning(warning)
        add_run_warning(warning)
        if record is not None:
            record.protonation_engine = "openbabel"
            record.missing_residues_modelled = []
            record.missing_side_chains_completed = []
        # 07#8: the pH note is appended after the command succeeds, not before,
        # so the manifest cannot claim a protonation that never ran.
        ph_value = _validated_ph(pH)
        if retain_heterogens:
            cmd = _obabel_protonate_command(input_pdb, output_pdb, ph_value)
            run_system_command(cmd, check=True)
        else:
            # Strip HETATMs before OpenBabel so the fallback matches PDBFixer defaults.
            staging = output_pdb.with_name(output_pdb.stem + "_obabel_input.pdb")
            staging.write_text(
                input_pdb.read_text(encoding="utf-8", errors="ignore"),
                encoding="utf-8",
            )
            heterogens_stripped = _strip_non_protein_hetatms(staging)
            if heterogens_stripped:
                heterogen_warning = (
                    f"{input_pdb.name}: OpenBabel protonation fallback stripped non-water "
                    f"heterogen(s) ({', '.join(heterogens_stripped)}) to match PDBFixer defaults — "
                    "if any of these is a catalytic metal ion or cofactor required for ligand "
                    "binding, enable Retain heterogens/cofactors."
                )
                logger.warning(heterogen_warning)
                add_run_warning(heterogen_warning)
            cmd = _obabel_protonate_command(staging, output_pdb, ph_value)
            run_system_command(cmd, check=True)
            try:
                staging.unlink(missing_ok=True)
            except OSError:
                pass
        if record is not None:
            record.notes.append(
                f"PDBFixer unavailable — hydrogens added by OpenBabel at pH "
                f"{ph_value:.2f} (obabel -p); missing residues and side-chain atoms "
                "were NOT rebuilt"
            )

    oxt_fixed = _fix_implausible_terminal_oxt(output_pdb)
    if record is not None:
        record.terminal_oxt_corrected = int(oxt_fixed)
    if oxt_fixed:
        logger.info(
            "%s: corrected %d implausible terminal OXT placement(s) before receptor typing "
            "(prevents spurious valence errors in downstream receptor prep).",
            output_pdb.name,
            oxt_fixed,
        )

    return str(output_pdb), heterogens_stripped


def strip_disulfide_bonds(pdb_path: str | Path) -> None:
    """Remove SSBOND records so reduced structures can be relaxed."""
    path = Path(pdb_path)
    lines = [line for line in path.read_text(encoding="utf-8").splitlines(keepends=True) if not line.startswith("SSBOND")]
    path.write_text("".join(lines), encoding="utf-8")


def _is_pdb_hydrogen_name(atom_name: str) -> bool:
    token = atom_name.strip().upper()
    if not token or token.startswith("HO"):
        return False
    if token[0] == "H":
        return True
    return len(token) > 1 and token[0].isdigit() and token[1] == "H"


def _strip_hetatm_hydrogens(pdb_path: str | Path) -> Path:
    """Drop HETATM hydrogens using element / PDB hydrogen naming, not H* prefix."""
    src = Path(pdb_path)
    dest = src.with_name(src.stem + "_nohetH.pdb")
    kept: list[str] = []
    for line in src.read_text(encoding="utf-8", errors="ignore").splitlines(keepends=True):
        if line.startswith("HETATM"):
            element = line[76:78].strip().upper() if len(line) >= 78 else ""
            if element in {"H", "D"}:
                continue
            if not element and _is_pdb_hydrogen_name(line[12:16]):
                continue
        kept.append(line)
    dest.write_text("".join(kept), encoding="utf-8")
    return dest


def minimize_sterics(pdb_path: str | Path) -> None:
    """Refuse whole-receptor UFF; it can move the binding site."""
    warning = (
        f"relax_sterics requested for {Path(pdb_path).name} but whole-receptor UFF "
        "minimization is disabled because it can move binding-site atoms. "
        "Coordinates were left unchanged."
    )
    logger.warning(warning)
    add_run_warning(warning)
    raise RuntimeError(warning)


def _first_match(basename: str) -> str | None:
    matches = sorted(glob.glob(f"{basename}*.pdbqt"))
    return matches[0] if matches else None


def _stderr_detail(result) -> str:
    """Extract a short diagnosable error string from a CompletedProcess."""
    detail = (getattr(result, "stderr", "") or getattr(result, "stdout", "") or "").strip()
    return detail or "no stderr captured"


def protein_to_pdbqt(
    protonated_pdb: str | Path,
    output_dir: str | Path | None = None,
) -> ReceptorPrepResult:
    """Prepare a rigid receptor PDBQT (Meeko → ADFR → OpenBabel).

    Returns a :class:`ReceptorPrepResult` recording which toolchain actually
    produced the PDBQT (``"meeko"``, ``"adfr"``, or ``"openbabel"``) so
    callers can surface a prep-quality signal instead of only a path.
    """
    protonated_pdb = Path(protonated_pdb)
    target_dir = Path(output_dir) if output_dir else rel("pdbqt_receptors")
    target_dir.mkdir(parents=True, exist_ok=True)
    output_path = target_dir / f"{protonated_pdb.stem}.pdbqt"
    output_basename = target_dir / protonated_pdb.stem

    def _try_meeko(source: Path) -> ReceptorPrepResult | None:
        meeko_exe = resolve_tool_path("mk_prepare_receptor.py") or "mk_prepare_receptor.py"
        cmd = [meeko_exe, "-i", str(source), "-o", str(output_basename), "-p"]
        result = run_system_command(cmd, capture_output=True, text=True)
        produced = output_path if output_path.exists() else _first_match(str(output_basename))
        if result.returncode == 0 and produced:
            if produced != str(output_path):
                shutil.move(produced, output_path)
            return ReceptorPrepResult(str(output_path), "meeko")
        logger.warning(
            "Meeko receptor prep unavailable for %s (rc=%s): %s",
            source.name,
            result.returncode,
            _stderr_detail(result),
        )
        return None

    prepared = _try_meeko(protonated_pdb)
    fallback_pdb = protonated_pdb
    if prepared is None:
        try:
            fallback_pdb = _strip_hetatm_hydrogens(protonated_pdb)
            logger.info("Retrying receptor prep on cofactor-H-stripped %s", fallback_pdb.name)
            prepared = _try_meeko(fallback_pdb)
        except OSError as exc:
            logger.warning("Could not strip HETATM hydrogens for %s: %s", protonated_pdb.name, exc)
    if prepared is not None:
        return prepared

    logger.warning("Trying ADFR prepare_receptor on %s", fallback_pdb.name)
    cmd = [
        resolve_tool_path("prepare_receptor") or "prepare_receptor",
        "-r",
        str(fallback_pdb),
        "-o",
        str(output_path),
        "-A",
        "hydrogens",
        "-U",
        "nphs_lps_waters_deleteAltB",
    ]
    result = run_system_command(cmd, capture_output=True, text=True)
    if result.returncode == 0 and output_path.exists():
        warning = (
            f"Meeko receptor prep was unavailable for {protonated_pdb.name}; "
            "fell back to ADFR prepare_receptor. Atom typing/charges may differ "
            "slightly from the primary Meeko toolchain."
        )
        logger.warning(warning)
        add_run_warning(warning)
        return ReceptorPrepResult(str(output_path), "adfr")

    logger.warning(
        "ADFR unavailable for %s (rc=%s): %s; using OpenBabel receptor conversion",
        fallback_pdb.name,
        result.returncode,
        _stderr_detail(result),
    )
    warning = (
        f"Meeko and ADFR receptor prep were both unavailable for {protonated_pdb.name}; "
        "fell back to a basic OpenBabel PDBQT conversion. Charges and atom typing are "
        "lower fidelity than the primary toolchain — treat scores with extra caution."
    )
    logger.warning(warning)
    add_run_warning(warning)
    cmd = [_obabel(), str(fallback_pdb), "-O", str(output_path), "-xr"]
    run_system_command(cmd, check=True)
    return ReceptorPrepResult(str(output_path), "openbabel")


def save_uploaded_receptor(
    upload_bytes: bytes,
    filename: str,
    target_name: str | None = None,
    *,
    validate: Callable[[Path], tuple[bool, str]] | None = None,
) -> str:
    """Save an uploaded receptor PDB to the custom proteins directory.

    With ``validate``, the bytes are staged beside the destination and checked
    first, and the file already on disk is replaced only if the check passes
    (15#5) — a truncated or wrong upload no longer destroys a working receptor.
    ``validate`` returns ``(ok, message)``; a failure raises ``ValueError``.
    """
    from docking_pro.validation.pdb_validator import MAX_PDB_BYTES

    if len(upload_bytes) > MAX_PDB_BYTES:
        raise ValueError(
            f"PDB file is too large ({len(upload_bytes) // (1024 * 1024)} MB). "
            f"Limit is {MAX_PDB_BYTES // (1024 * 1024)} MB."
        )
    if target_name:
        file_name = f"{validate_path_component(target_name, kind='target name')}.pdb"
    else:
        # Browsers may send a full client path; keep only its last component
        # whichever separator it uses.
        file_name = validate_path_component(
            str(filename or "").replace("\\", "/").rsplit("/", 1)[-1], kind="uploaded filename"
        )
    custom_dir = rel("proteins", "custom")
    custom_dir.mkdir(parents=True, exist_ok=True)
    target = contained_join(custom_dir, file_name)
    if validate is None:
        target.write_bytes(upload_bytes)
        return str(target)

    staged = contained_join(custom_dir, f"{file_name}.incoming")
    staged.write_bytes(upload_bytes)
    try:
        ok, message = validate(staged)
        if not ok:
            raise ValueError(message or "The uploaded PDB file was rejected.")
        os.replace(staged, target)
    finally:
        staged.unlink(missing_ok=True)
    return str(target)
