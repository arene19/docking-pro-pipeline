"""Auto-generated methods paragraph from run settings."""

from __future__ import annotations

import json
import platform
import sys
from typing import Any

import yaml

from docking_pro.export.derived_columns import derived_columns_block
from docking_pro.export.limitations import limitations_block
from docking_pro.licensing.tier_manager import Feature, get_tier_manager
from docking_pro.paths import rel
from docking_pro.workflow.results_view import latest_run_id
from docking_pro.workflow.run_manager import PREP_TIER_MISSING


def _load_manifest_context(run_id: str | None = None) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Return (manifest, config_snapshot) for the requested or latest run."""
    rid = run_id or latest_run_id()
    if not rid:
        return None, None
    run_dir = rel("runs", rid)
    manifest_path = run_dir / "manifest.json"
    if not manifest_path.is_file():
        return None, None
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None, None
    snapshot: dict[str, Any] | None = None
    snap_path = run_dir / "config_snapshot.yaml"
    if snap_path.is_file():
        try:
            snapshot = yaml.safe_load(snap_path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            snapshot = None
    return manifest, snapshot


def _context_from_manifest(manifest: dict[str, Any], snapshot: dict[str, Any] | None) -> dict[str, Any]:
    inputs = manifest.get("inputs") or {}
    dock_params = dict(inputs.get("docking_params") or {})
    if manifest.get("random_seed") is not None and "random_seed" not in dock_params:
        dock_params["random_seed"] = manifest["random_seed"]

    receptors = (snapshot or {}).get("receptors") or {}
    active_receptors = inputs.get("active_receptors") or []
    receptor_names = active_receptors or [
        name for name, info in receptors.items() if info.get("active", True)
    ]
    ligands = inputs.get("active_ligands") or list(((snapshot or {}).get("ligands") or {}).keys())

    return {
        # A manifest exists, so a run happened and the past tense is earned.
        "has_run": True,
        "docking_params": dock_params,
        "receptors": receptors,
        "receptor_names": receptor_names,
        "ligand_count": len(ligands),
        "workflow": (snapshot or {}).get("workflow") or manifest.get("workflow") or {},
        # Read from the manifest, never from the snapshot: the snapshot is the
        # config the run was given, and the whole point of this key is that the
        # run may not have done what the config asked. None means unrecorded.
        "hbond_enforced": (manifest.get("workflow") or {}).get("post_dock_hbond_enforced"),
        # Same rule for tautomers: ``ligand_prep.policy.tautomers`` is the run's
        # record of what ligand prep actually did (``prep_policy`` resolves it
        # from the request *and* the licensed feature), while the config key
        # ``workflow.tautomer_enum`` is only the request. None means unrecorded.
        **_tautomer_record(manifest),
        # And again for ligand protonation, which was the last clause in this
        # paragraph still keyed to a config switch. ``manifest.ligand_prep.protonation``
        # is the run's own record; None means unrecorded.
        **_protonation_record(manifest),
        # Same rule again for PLIP, and for the same reason: the snapshot key
        # ``workflow.run_enable_plip`` is the request, and ``effective_enable_plip``
        # returns False on a tier without ``Feature.PLIP`` without writing the
        # refusal anywhere the snapshot can see. ``manifest.workflow.plip_profiled``
        # is the run's own record of whether PLIP ran; None means unrecorded.
        "plip_profiled": (manifest.get("workflow") or {}).get("plip_profiled"),
        # The request, as the run recorded it. A caller that asked through
        # ``run_pipeline(enable_plip=True)`` or the API leaves nothing in the
        # snapshot, so reading the request from ``run_enable_plip`` alone cannot
        # tell "the tier refused it" from "nobody asked" -- and went silent on
        # exactly the run that needed telling. None means unrecorded, which falls
        # back to the snapshot key.
        "plip_requested": (manifest.get("workflow") or {}).get("plip_requested"),
        "environment": manifest.get("environment") or {},
        **_receptor_prep_record(manifest),
        # The engine that protonated the receptors, from the run's own record.
        # The receptor sentence used to be keyed to
        # ``workflow.physiological_protonation``, which gates LIGAND protonation
        # and nothing else. None means unrecorded.
        **_receptor_protonation_record(manifest),
        # Which scoring engine actually produced the rows, from the run's own
        # record. The engine sentence used to be re-derived at export time from
        # ``docking_params.scoring_engine`` plus ``is_feature_enabled``, so one
        # manifest rendered two different paragraphs depending on the licence
        # present when the lab clicked export. None means unrecorded.
        **_scoring_engine_record(manifest),
        # What the receptor was while the poses were docked (FLEX / RIGID), from
        # the rows' ``docking_mode_used`` column, aggregated into the manifest the
        # same way. None means unrecorded.
        **_docking_mode_record(manifest),
        "run_id": manifest.get("run_id"),
        "warning_count": len(manifest.get("warnings") or []),
        "status": manifest.get("status"),
    }


#: The recognised toolchains, **best fidelity first**, as (key, display name).
#: The keys are the values ``protein_prep.ReceptorPrepResult.tool`` can take.
#:
#: This order is the fidelity order, and it is the only place either fact lives:
#: the display-name map and the worst-first rank below are both derived from it.
#: They were two hand-written dicts that happened to share a key set, so adding a
#: tier to one and not the other let a tool through the filter and then raised
#: ``KeyError`` on the rank lookup -- inside an export a user triggers.
#: Reproduced before fixing: adding ``gnina_prep`` to the names map alone raised
#: ``KeyError('gnina_prep')`` from :func:`_receptor_prep_clause`.
#:
#: Adding a tier means adding one entry here, in its fidelity position.
#: **Reordering these entries changes the ranking**, which is what the polarity
#: assertion in ``test_methods_receptor_prep_provenance.py`` exists to catch.
_PREP_TOOLS: tuple[tuple[str, str], ...] = (
    ("meeko", "Meeko (mk_prepare_receptor)"),
    ("adfr", "ADFR prepare_receptor"),
    ("openbabel", "a basic OpenBabel (obabel) conversion"),
)

#: Display names. Derived -- never maintain in parallel with the rank below.
_PREP_TOOL_NAMES: dict[str, str] = dict(_PREP_TOOLS)

#: Worst fidelity first, for the per-target list: the reverse of the declaration
#: order. No default and no ``unknown`` entry, deliberately: a position in this
#: list is itself a fidelity claim, so a rank must never be handed out by
#: omission. A tool absent from this map must never reach it.
#:
#: That rule was written while this codebase still held two other
#: ``*_TOOL_RANK`` tables over these same names with OPPOSITE polarity --
#: ``orchestrator._PREP_TOOL_RANK`` (higher = worse, feeding the ``max`` that
#: produced the value read here) and ``protein_prep._RECEPTOR_PREP_TOOL_RANK``
#: (higher = better, gating the prep cache), both in scope in ``orchestrator``
#: at once -- so that a copied ``.get(tool, 3)`` meant "worst" in one and "best"
#: in the other. Those two were collapsed into the single best-first scale in
#: ``protein_prep`` on 2026-12-29 and ``_PREP_TOOL_RANK`` no longer exists. The
#: no-default rule stays: it is about what a place in THIS list asserts, which
#: the collapse did not change.
_WORST_FIRST: dict[str, int] = {
    key: index for index, (key, _) in enumerate(reversed(_PREP_TOOLS))
}

#: Which snapshot key holds the primary tier's availability. Compared against
#: :data:`PREP_TIER_MISSING` -- imported, never written out -- so a reword of that
#: sentinel cannot silently turn this comparison into a dead branch.
_MEEKO_TIER_KEY = "meeko_mk_prepare_receptor"


def _receptor_prep_record(manifest: dict[str, Any]) -> dict[str, Any]:
    """What the run recorded about the toolchain that typed each receptor.

    ``manifest.receptor_prep`` is written per target by
    ``orchestrator._summarize_receptor_prep`` from the ``tool`` field of each
    :class:`~docking_pro.pipeline.protein_prep.ReceptorPrepResult` -- the tool
    that actually produced the PDBQT, not the one the installation prefers. For
    an ensemble it is the *worst* tool used across members, which is the fidelity
    the target as a whole deserves.

    ``None`` when the manifest has no such record: runs that predate it, and runs
    whose receptors all came from cache, cannot answer, and the clause says so.
    Reconstructing the tier from what resolves on PATH *now* would answer a
    different question -- what this machine could do today, not what that run did.

    **Every target in the record is kept, including one whose ``tool`` is missing
    or blank**, mapped to ``None``. Dropping it would leave a paragraph naming the
    toolchain for *some* of the receptors while reading as though it covered them
    all, which is the shape of the defect this clause exists to fix.
    """
    prep = manifest.get("receptor_prep")
    if not isinstance(prep, dict) or not prep:
        return {"receptor_prep_tools": None}
    tools: dict[str, str | None] = {}
    for target, entry in prep.items():
        tool = entry.get("tool") if isinstance(entry, dict) else None
        tool = str(tool).strip().lower() if tool else ""
        tools[str(target)] = tool or None
    return {"receptor_prep_tools": tools or None}


def _prep_tier_availability_clause(env: dict[str, Any]) -> str:
    """What the run's own tier snapshot says about the primary tier.

    Only ever called once a fallback to a *recognised* lower tier is known to
    have happened, and it states only what the snapshot records: whether the
    primary binary resolved. It does not claim that explains the fallback --
    Meeko being present and failing is a different fact from Meeko being absent,
    and a reader who knows which one it was can act on it.
    """
    meeko = env.get(_MEEKO_TIER_KEY)
    if not meeko:
        return ""
    if meeko == PREP_TIER_MISSING:
        return " Meeko was not on this installation's prep PATH when the run was recorded."
    return (
        " Meeko was on this installation's prep PATH when the run was recorded, so its "
        "absence does not account for the fallback."
    )


def _join(items: list[str]) -> str:
    """Join target names for prose: "A", "A and B", "A, B and C"."""
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " and " + items[-1]


def _receptor_prep_clause(tools: dict[str, str | None] | None, env: dict[str, Any]) -> str:
    """Name the toolchain that prepared the receptors, or say it was not recorded.

    The ``Software:`` sentence lists versions for whatever is installed, so a run
    typed by OpenBabel after Meeko and ADFR were both absent reads exactly like a
    Meeko run -- in the paragraph this product builds to be pasted into a paper.
    Atom typing and partial charges are not a packaging detail: they are an input
    to every score in the table beside it.

    Three kinds of entry, kept apart on purpose. A **recognised** tool is named
    and, below Meeko, carries the fidelity consequence. An **unrecognised** value
    is reported verbatim and carries *no* consequence, because this function
    cannot know whether a tool it has never heard of types better or worse than
    Meeko -- asserting that it differs would be the same unearned claim one tool
    along. An entry with **no tool recorded** is reported as such.
    """
    if tools is None:
        return (
            "The receptor preparation toolchain was not recorded for this run, so this "
            "paragraph cannot say which tool typed the receptors."
        )
    recognised = {t for t in tools.values() if t in _PREP_TOOL_NAMES}
    unrecognised = sorted({t for t in tools.values() if t and t not in _PREP_TOOL_NAMES})
    unrecorded = sorted(target for target, tool in tools.items() if tool is None)
    downgraded = recognised - {"meeko"}

    if len(set(tools.values())) == 1 and not unrecorded:
        only = next(iter(set(tools.values())))
        named = _PREP_TOOL_NAMES.get(only) or f"an unrecognised toolchain recorded as {only!r}"
        text = f"Receptor PDBQT preparation used {named}."
    else:
        # Worst fidelity first among the tools this code can rank, so a reader
        # scanning one sentence meets the weakest receptor before the strongest.
        #
        # Unrecognised tools are NOT in this list. In a worst-first ordering a
        # position is a fidelity claim, so putting an unknown tool after
        # OpenBabel says it is better than OpenBabel -- the exact unearned
        # comparison the unrecognised branch exists to refuse. They get their own
        # clause below, where no neighbour implies a rank.
        #
        # This subscript cannot raise: _WORST_FIRST and _PREP_TOOL_NAMES are
        # derived from one declaration, so the filter's key set IS the rank's.
        known = sorted(
            ((t, tool) for t, tool in tools.items() if tool in _PREP_TOOL_NAMES),
            key=lambda kv: (_WORST_FIRST[kv[1]], kv[0]),
        )
        parts = [f"{_PREP_TOOL_NAMES[tool]} for {target}" for target, tool in known]
        if parts:
            text = "Receptor PDBQT preparation differed by target: " + "; ".join(parts) + "."
        elif unrecognised:
            text = "Receptor PDBQT preparation recorded only toolchains this report cannot rank."
        else:
            # Nothing recognised and nothing unrecognised: every entry is blank, so
            # the per-target clause below says the whole of it. A lead sentence here
            # would either repeat it or imply a tool was used and could not be named,
            # which is a different and unsupported claim.
            text = ""
        for value in unrecognised:
            targets = sorted(t for t, tool in tools.items() if tool == value)
            text += (
                f" For {_join(targets)} the recorded toolchain is {value!r}, which this report "
                "cannot rank against the others."
            )
        if unrecorded:
            text += f" No toolchain is recorded for {_join(unrecorded)}."

    if "openbabel" in downgraded:
        text += (
            " OpenBabel typing and charges are lower fidelity than the primary Meeko "
            "toolchain; treat affinities for those targets with extra caution."
        )
    elif downgraded:
        text += (
            " Atom typing and partial charges may therefore differ from the primary "
            "Meeko toolchain."
        )
    if unrecognised and len(set(tools.values())) == 1:
        # Sole tool, unrecognised: the "used X" sentence above named it with no
        # list to sit in, so the refusal to rank it has to be said outright.
        text += (
            " That toolchain is not one this report can characterise, so no comparison "
            "with the primary Meeko toolchain is stated here."
        )
    if downgraded:
        text += _prep_tier_availability_clause(env)
    return text.lstrip()


#: The recognised receptor-protonation engines, **best fidelity first**, as
#: (key, display name). The keys are the values
#: :attr:`~docking_pro.pipeline.prep_policy.ReceptorPrepRecord.protonation_engine`
#: can take: ``protein_prep.add_hydrogens_pdbfixer`` sets ``pdbfixer`` on its
#: normal path and ``openbabel`` in its ``ImportError`` fallback, and nothing
#: else writes that field.
#:
#: This is a **different axis** from :data:`_PREP_TOOLS`, which is the PDBQT
#: typing toolchain: one run can be typed by Meeko and protonated by OpenBabel,
#: and the paragraph used to name the first and not the second.
#:
#: Derived the same way as :data:`_PREP_TOOLS`, for the same reason: the display
#: names and the worst-first rank below come from this one declaration, because
#: two hand-maintained dicts over one key set is how the prep clause once
#: produced a ``KeyError`` inside an export a user triggers.
_PROTONATION_ENGINES: tuple[tuple[str, str], ...] = (
    ("pdbfixer", "PDBFixer"),
    ("openbabel", "OpenBabel"),
)

#: Display names. Derived -- never maintain in parallel with the rank below.
_PROTONATION_ENGINE_NAMES: dict[str, str] = dict(_PROTONATION_ENGINES)

#: Worst fidelity first, for the per-target list. A position in this list is a
#: fidelity claim, so an engine absent from it must never reach it.
_PROTONATION_WORST_FIRST: dict[str, int] = {
    key: index for index, (key, _) in enumerate(reversed(_PROTONATION_ENGINES))
}

#: What the OpenBabel fallback costs, in the words its own run warning uses.
#: Stated wherever that engine is named, because it is the whole reason the
#: engine is worth a sentence: PDBFixer rebuilds missing residues and
#: side-chain atoms before adding hydrogens and the fallback does not, so two
#: runs that differ only here are two different structures.
_OPENBABEL_PROTONATION_CONSEQUENCE = (
    "missing residues and side-chain atoms were not rebuilt; treat binding-site "
    "geometry, and the affinities computed from it, with extra caution"
)


def _receptor_protonation_record(manifest: dict[str, Any]) -> dict[str, Any]:
    """Which engine the run recorded as having added each receptor's hydrogens.

    ``manifest.receptor_prep.<target>.preparation`` is
    :meth:`~docking_pro.pipeline.prep_policy.ReceptorPrepRecord.as_dict`, built
    by ``orchestrator._prepare_receptor_conformer`` and carried to the manifest
    by ``_summarize_receptor_prep``; ``protonation_engine`` is the engine that
    ran. ``_receptor_prep_record`` beside this one reads ``entry["tool"]``, the
    PDBQT typing toolchain, and nothing else -- so the outcome was already in
    the manifest the paragraph is built from, one key away from the clause that
    ignored it.

    ``None`` when the manifest has no ``receptor_prep`` block at all. Per target
    ``None`` when that target recorded no ``preparation`` -- a run prepared
    without an explicit policy writes none (``ReceptorPrepResult.preparation``
    stays empty), and a receptor served from a prep cache written before the
    sidecar carried it cannot answer either. **The target is kept**, for the
    same reason ``_receptor_prep_record`` keeps one with no ``tool``: a sentence
    naming the engine for *some* of the receptors while reading as though it
    covered them all is the shape of the defect, not the fix.

    For an ensemble, ``_summarize_receptor_prep`` records the first member's
    ``preparation`` for the whole target, because members share one prep policy.
    That is the granularity available here, and the clause below says nothing
    per member.
    """
    prep = manifest.get("receptor_prep")
    if not isinstance(prep, dict) or not prep:
        return {"receptor_protonation_engines": None}
    engines: dict[str, str | None] = {}
    for target, entry in prep.items():
        preparation = entry.get("preparation") if isinstance(entry, dict) else None
        engine = preparation.get("protonation_engine") if isinstance(preparation, dict) else None
        engine = str(engine).strip().lower() if engine else ""
        engines[str(target)] = engine or None
    return {"receptor_protonation_engines": engines or None}


def _receptor_protonation_clause(engines: dict[str, str | None] | None) -> str:
    """Name the engine that protonated the receptors, or say it was not recorded.

    This sentence replaces *"Receptor structures were prepared with
    protonation"*, which was appended whenever ``workflow`` carried a truthy
    ``physiological_protonation``. That key gates **ligand** protonation and
    nothing else: it is read by ``LigandPrepPolicy.from_config`` and by the
    orchestrator's ligand expansion, ``ReceptorPrepPolicy`` has no protonation
    field, and ``_prepare_receptor_conformer`` calls ``add_hydrogens_pdbfixer``
    with no condition on it. So the old sentence was wrong twice over: it went
    silent, with the flag off, about receptors that were protonated anyway, and
    with the flag on it read **character for character the same** whether
    PDBFixer protonated them or the ``ImportError`` fallback did it with
    OpenBabel -- the case whose own run warning says missing residues and atoms
    were not rebuilt, in the paragraph this product builds to be pasted into a
    paper.

    Three kinds of entry, kept apart exactly as :func:`_receptor_prep_clause`
    keeps them. A **recognised** engine is named and, below PDBFixer, carries
    its consequence. An **unrecognised** value is reported verbatim and carries
    none, because this function cannot know what an engine it has never heard
    of rebuilds. An entry with **no engine recorded** is reported as such.

    The pH is deliberately not stated. The record carries one, but it is
    ``policy.ph`` -- the configured value -- and this clause exists because a
    configured value is not an outcome.
    """
    if engines is None:
        return (
            "The receptor protonation engine was not recorded for this run, so this "
            "paragraph cannot say which tool added the receptor hydrogens, nor whether "
            "missing residues and side-chain atoms were rebuilt."
        )
    recognised = {e for e in engines.values() if e in _PROTONATION_ENGINE_NAMES}
    unrecognised = sorted({e for e in engines.values() if e and e not in _PROTONATION_ENGINE_NAMES})
    unrecorded = sorted(target for target, engine in engines.items() if engine is None)
    openbabel_targets = sorted(t for t, engine in engines.items() if engine == "openbabel")

    if len(set(engines.values())) == 1 and not unrecorded:
        only = next(iter(set(engines.values())))
        named = _PROTONATION_ENGINE_NAMES.get(only)
        if named is None:
            return (
                f"The run records the receptor protonation engine as {only!r}, which this "
                "report cannot characterise, so nothing is stated here about whether "
                "missing residues and side-chain atoms were rebuilt."
            )
        if only == "openbabel":
            return (
                "Receptor hydrogens were added with OpenBabel rather than PDBFixer, so "
                f"{_OPENBABEL_PROTONATION_CONSEQUENCE}."
            )
        return f"Receptor hydrogens were added with {named}."

    # Worst fidelity first among the engines this code can rank, so a reader
    # scanning one sentence meets the weakest receptor first. Unrecognised
    # engines are NOT in this list: in a worst-first ordering a position is a
    # fidelity claim, and they get their own clause below where no neighbour
    # implies a rank. The subscript cannot raise -- both maps are derived from
    # one declaration, so the filter's key set IS the rank's.
    known = sorted(
        ((t, engine) for t, engine in engines.items() if engine in _PROTONATION_ENGINE_NAMES),
        key=lambda kv: (_PROTONATION_WORST_FIRST[kv[1]], kv[0]),
    )
    parts = [f"{_PROTONATION_ENGINE_NAMES[engine]} for {target}" for target, engine in known]
    text = (
        "Receptor protonation differed by target: " + "; ".join(parts) + "."
        if parts
        else ""
    )
    for value in unrecognised:
        targets = sorted(t for t, engine in engines.items() if engine == value)
        text += (
            f" For {_join(targets)} the recorded protonation engine is {value!r}, which "
            "this report cannot characterise."
        )
    if unrecorded:
        text += f" No protonation engine is recorded for {_join(unrecorded)}."
    if "openbabel" in recognised:
        text += (
            f" For {_join(openbabel_targets)} "
            f"{_OPENBABEL_PROTONATION_CONSEQUENCE}."
        )
    return text.lstrip()


def _tautomer_record(manifest: dict[str, Any]) -> dict[str, Any]:
    """What the run recorded about tautomer enumeration.

    ``None`` for every key when the manifest predates the record, which the
    clause reports as unrecorded rather than guessing either way.

    Before PR #112, ``policy.tautomers`` held the config *request*, not the
    outcome, under the same key -- an Academic run with ``tautomer_enum: true``
    wrote ``True`` there without enumerating anything. ``tautomers_requested``
    arrived in the same change, so its presence is what marks ``tautomers`` as
    an outcome; without it the key is treated as unrecorded.
    """
    policy = ((manifest.get("ligand_prep") or {}).get("policy")) or {}
    requested = policy.get("tautomers_requested")
    ran = policy.get("tautomers") if "tautomers_requested" in policy else None
    return {
        "tautomers_enumerated": None if ran is None else bool(ran),
        "tautomers_requested": None if requested is None else bool(requested),
        "tautomer_note": policy.get("tautomer_note"),
    }


def _protonation_record(manifest: dict[str, Any]) -> dict[str, Any]:
    """What the run recorded about ligand protonation.

    ``None`` for every key when the manifest predates the record, which the
    clause reports as unrecorded rather than guessing either way.

    ``manifest.ligand_prep.policy.protonation`` is NOT this: it mirrors
    ``workflow.physiological_protonation``, the request, and it was ``True``
    with ``protonation_engine: "dimorphite-dl"`` for runs in which
    ``expand_ligands_with_protonation`` skipped every ligand because
    dimorphite-dl was not installed. A skipped ligand comes back under its own
    name with its own input SMILES, so the ligand list cannot be used to
    reconstruct the outcome either; only the run can record it, and
    ``ligand_prep.protonation.applied`` is where it now does.
    """
    block = ((manifest.get("ligand_prep") or {}).get("protonation")) or {}
    if "applied" not in block:
        return {
            "protonation_applied": None,
            "protonation_requested_record": None,
            "protonation_n_skipped": None,
            "protonation_n_inputs": None,
        }
    return {
        "protonation_applied": bool(block.get("applied")),
        "protonation_requested_record": bool(block.get("requested")),
        "protonation_n_skipped": block.get("n_skipped"),
        "protonation_n_inputs": block.get("n_inputs"),
    }


def _context_from_config(config: dict[str, Any]) -> dict[str, Any]:
    """A configuration with no run behind it.

    ``has_run`` is False, and that is the whole point of this context: there is
    no manifest, so nothing has been docked, prepared or profiled, and every
    clause written in the past tense would be a claim about a run that never
    happened. Blanking ``hbond_enforced`` and the tautomer keys was not enough
    -- the ligand count, the receptor list, the covalent test, receptor
    protonation and PLIP all still read off the config, so a Pro install with
    ``docking_mode: covalent`` and zero runs produced "1 compound(s) were docked
    against KRAS_G12C. Covalent docking restraints were applied." The keys are
    still carried here, because the paragraph names the *configured* settings;
    ``has_run`` is what stops them being described as things that were done.
    """
    receptors = config.get("receptors") or {}
    return {
        "has_run": False,
        "docking_params": config.get("docking_params") or {},
        "receptors": receptors,
        "receptor_names": [name for name, info in receptors.items() if info.get("active", True)],
        "ligand_count": len(config.get("ligands") or {}),
        "workflow": config.get("workflow") or {},
        "environment": {},
        # No run, so no receptor was typed or protonated by anything, and no
        # scoring engine produced a row. The clauses must not read these as "a
        # run that did not record it" -- see _receptor_prep_clause.
        "receptor_prep_tools": None,
        "receptor_protonation_engines": None,
        "scoring_engines_used": None,
        "docking_modes_used": None,
        "run_id": None,
        "warning_count": 0,
        # No run, so nothing ran: a config alone can never evidence a filter.
        "hbond_enforced": None,
        "tautomers_enumerated": None,
        "tautomers_requested": None,
        "tautomer_note": None,
        "plip_profiled": None,
        "plip_requested": None,
        "protonation_applied": None,
        "protonation_requested_record": None,
        "protonation_n_skipped": None,
        "protonation_n_inputs": None,
    }


def _resolve_context(config: dict[str, Any] | None, run_id: str | None) -> dict[str, Any]:
    manifest, snapshot = _load_manifest_context(run_id)
    if manifest:
        return _context_from_manifest(manifest, snapshot)
    if config is not None:
        return _context_from_config(config)
    config_path = rel("config.yaml")
    if config_path.is_file():
        with open(config_path, encoding="utf-8") as handle:
            loaded = yaml.safe_load(handle) or {}
        return _context_from_config(loaded)
    return _context_from_config({})


#: GNINA CNN scoring modes that actually run the neural network over the poses.
#: ``none`` is the shipped "Vina only — classic scoring, no AI" mode: GNINA
#: runs, but the pose and the reported affinity are AutoDock Vina's and no
#: rescoring happens.  Kept in step with ``gnina_engine.CNN_SCORING_MODES`` by
#: a test, so a mode added there cannot silently stop being described.
CNN_RESCORING_MODES: frozenset[str] = frozenset(
    {"rescore", "refinement", "metrorescore", "metrorefine", "all"}
)


def _gnina_clause(cnn_scoring: Any) -> str:
    """The GNINA sentence, claiming CNN rescoring only where it actually ran.

    This paragraph is written to be pasted into a paper, and
    ``docs/VALIDATION.md`` records that every GNINA run this project has
    measured failed and that there is no GNINA accuracy number for this app.
    So the rescoring claim is made from the recorded mode and from nothing
    else: ``none`` says plainly that the numbers are Vina's, and a mode the
    run did not record is reported as unrecorded rather than assumed.  The
    pipeline's own default is ``rescore`` (``run_defaults.py``), but a default
    is not a record of what happened.
    """
    mode = "" if cnn_scoring is None else str(cnn_scoring).strip().lower()
    if mode in CNN_RESCORING_MODES:
        return (
            f"Molecular docking used GNINA with CNN scoring mode '{mode}' "
            f"(AI-augmented rescoring of Vina-generated poses)."
        )
    if mode == "none":
        return (
            "Molecular docking used GNINA with CNN scoring disabled "
            "(cnn_scoring: none): the poses and the reported affinity are "
            "AutoDock Vina's, and the CNN did not rescore them."
        )
    if mode:
        return f"Molecular docking used GNINA with CNN scoring mode '{mode}'."
    return (
        "Molecular docking used GNINA. The run did not record a cnn_scoring "
        "mode, so whether the CNN rescored the Vina-generated poses is not "
        "stated here."
    )


def _scoring_engine_record(manifest: dict[str, Any]) -> dict[str, Any]:
    """Which scoring engines actually produced this run's rows.

    ``outputs.scoring_engines_used`` is written by
    :func:`~docking_pro.workflow.run_manager.build_run_manifest` from the
    ``scoring_engine`` column of the run's own result rows -- the column
    ``docking_engine`` declares in its canonical screening schema and every
    engine stamps on what it produced (``gnina_engine`` writes ``gnina``,
    ``covalent_engine`` writes ``vina_covalent``, the Vina path writes the
    resolved ``sf_name``). That column is the per-pose record of what ran; it is
    not reachable from :func:`build_methods_paragraph`, whose inputs are a
    config and a run id, so it is aggregated into the manifest at the one place
    that holds both the rows and the manifest -- and read back here.

    ``None`` when the manifest carries no such record: every run that predates
    this key, and any run that produced no rows at all. The clause reports that
    as unrecorded rather than re-deriving an answer.

    ``outputs.ligand_score_column`` is deliberately **not** used as a second
    source. A CNN affinity column does prove GNINA rescored, but its absence
    proves nothing, so it could only ever confirm one engine -- and a sentence
    standing on two different kinds of evidence cannot be read as one claim.
    """
    outputs = manifest.get("outputs") or {}
    engines = outputs.get("scoring_engines_used")
    if not isinstance(engines, list):
        return {"scoring_engines_used": None}
    cleaned = sorted({str(value).strip().lower() for value in engines if str(value).strip()})
    return {"scoring_engines_used": cleaned or None}


#: The two values ``docking_engine.pose_mode_from_flex`` can write to a row's
#: ``docking_mode_used``. Anything else in a recorded list is not understood.
_KNOWN_DOCKING_MODES: frozenset[str] = frozenset({"FLEX", "RIGID"})


def _docking_mode_record(manifest: dict[str, Any]) -> dict[str, Any]:
    """What the receptor was while the run's poses were docked, as the run recorded it.

    ``outputs.docking_modes_used`` is written by
    :func:`~docking_pro.workflow.run_manager.build_run_manifest` from the
    ``docking_mode_used`` column of the run's own successful rows, the same way
    ``outputs.scoring_engines_used`` is written, and read back here.

    ``None`` -- unrecorded -- when the key is absent (every run that predates it,
    and any run with no successful row), when it is not a list, or when it holds
    anything but ``FLEX`` / ``RIGID`` after upper-casing: a record this code does
    not understand backs no claim, so it is treated as no record at all rather
    than partly believed.
    """
    outputs = manifest.get("outputs")
    modes = outputs.get("docking_modes_used") if isinstance(outputs, dict) else None
    if not isinstance(modes, list):
        return {"docking_modes_used": None}
    cleaned = sorted({str(value).strip().upper() for value in modes if str(value).strip()})
    if not cleaned or not set(cleaned) <= _KNOWN_DOCKING_MODES:
        return {"docking_modes_used": None}
    return {"docking_modes_used": cleaned}


def _receptor_flexibility_clause(modes: list[str] | None, dock_params: dict[str, Any]) -> str:
    """Say so when the run docked against flexible receptor side chains.

    ``modes`` is :func:`_docking_mode_record`'s list. Silent -- the paragraph is
    byte-for-byte what it was -- when nothing was recorded, when every pose was
    docked rigid, and for covalent docking: ``covalent_engine`` stamps every row
    ``FLEX`` because the covalent conjugate is its flexible layer, which is not the
    user's flexible-residue choice and is already described by the covalent
    sentence. The covalent test normalises ``docking_mode`` exactly as
    :func:`_ligand_prep_clause` does.

    No residues are named and no counts given: the manifest holds only the residues
    that were *requested*, and nothing counts poses per mode.
    """
    if str(dock_params.get("docking_mode", "")).lower().strip() == "covalent":
        return ""
    if not modes or "FLEX" not in modes:
        return ""
    if "RIGID" in modes:
        return (
            "Selected receptor side chains were treated as flexible for some dockings; "
            "the remaining dockings used a rigid receptor."
        )
    return "Selected receptor side chains were treated as flexible during docking."


def _configured_scoring_engine(dock_params: dict[str, Any]) -> str | None:
    """The engine this install would use for this configuration, or ``None``.

    The tier gate belongs **here and nowhere else**. This answers "what would
    happen if this configuration were run on this machine now", which is the
    question a configured-settings paragraph is asking, and it is exactly the
    wrong question to ask about a run that already happened: see
    :func:`_engine_clause`.
    """
    if "scoring_engine" not in dock_params:
        return None
    scoring_engine = str(dock_params["scoring_engine"]).lower()
    if scoring_engine == "gnina" and not get_tier_manager().is_feature_enabled(Feature.GNINA):
        return "vina"
    return scoring_engine


def _engine_clause(dock_params: dict[str, Any], engines_used: list[str] | None = None) -> str:
    """Name the engine that produced the scores, from what the run recorded.

    ``engines_used`` is ``manifest.outputs.scoring_engines_used``; ``None``
    means the run did not record it, and the clause then names the *configured*
    engine as a configuration and says the outcome is unrecorded.

    This clause used to read ``docking_params.scoring_engine`` -- the request --
    and resolve the licence **at export time** through
    ``get_tier_manager().is_feature_enabled(Feature.GNINA)``. One manifest
    therefore rendered two different methods paragraphs, and it does not take a
    lapsed key to flip it: ``DOCKING_PRO_FORCE_DOWNGRADE`` is checked before any
    key is read and returns Academic outright, and ``license_manager`` describes
    it as the variable support sets to pin an install to Academic. So a screen
    that really did run on GNINA, re-exported after support set that variable,
    printed "Molecular docking was performed with AutoDock Vina" into the
    paragraph this product builds to be pasted into a paper -- while
    ``report_export``, in this same package, prefers the row's own
    ``scoring_engine`` with no tier gate, so the table beside it said ``gnina``.

    This module's own ``_receptor_prep_record`` docstring already states the
    principle: reconstructing what a run did from what resolves *now* "would
    answer a different question -- what this machine could do today, not what
    that run did". Licence instead of PATH, same error.
    """
    engines = [engine for engine in (engines_used or []) if engine]
    if not engines:
        return _unrecorded_engine_clause(dock_params)
    if len(engines) > 1:
        joined = ", ".join(sorted(engines))
        return (
            f"Molecular docking was performed with more than one scoring function "
            f"({joined}); the Scoring_Engine column of the exported table records which "
            f"produced each reported score."
        )
    scoring_engine = engines[0]
    if scoring_engine == "gnina":
        return _gnina_clause(dock_params.get("cnn_scoring"))
    if scoring_engine == "vina":
        return "Molecular docking was performed with AutoDock Vina using the Arene Docking pipeline."
    return f"Molecular docking was performed with scoring engine '{scoring_engine}'."


def _unrecorded_engine_clause(dock_params: dict[str, Any]) -> str:
    """The engine sentence for a run whose manifest records no engine outcome.

    It names the configured engine as a *configuration* and says plainly that
    the outcome was not recorded, rather than going silent or re-deriving one
    from today's licence. The CNN-rescoring parenthetical is never attached
    here: with no record that GNINA ran at all, the mode it was configured with
    cannot evidence a rescoring that may not have happened.
    """
    if "scoring_engine" not in dock_params:
        return "Molecular docking was performed with the Arene Docking pipeline."
    configured = str(dock_params["scoring_engine"]).lower()
    named = {"vina": "AutoDock Vina", "gnina": "GNINA"}.get(configured, f"'{configured}'")
    return (
        f"{named} was the configured scoring engine; this run did not record which "
        f"engine produced the reported scores."
    )


def _search_clause(dock_params: dict[str, Any]) -> str:
    parts: list[str] = []
    if "exhaustiveness" in dock_params:
        parts.append(f"Search exhaustiveness was set to {dock_params['exhaustiveness']}")
    pose_bits: list[str] = []
    if "num_modes" in dock_params:
        pose_bits.append(f"up to {dock_params['num_modes']} poses retained per ligand")
    if "energy_range" in dock_params:
        pose_bits.append(f"within a {dock_params['energy_range']} kcal/mol energy window")
    if "min_rmsd" in dock_params:
        pose_bits.append(f"minimum inter-pose RMSD of {dock_params['min_rmsd']} Å")
    if pose_bits:
        joined_pose = ", ".join(pose_bits)
        if parts:
            parts[0] = f"{parts[0]}, with {joined_pose}"
        else:
            parts.append(f"Docking retained {joined_pose}")
    return ". ".join(parts) + "." if parts else ""


def _conformer_clause(dock_params: dict[str, Any]) -> str:
    if "random_seed" not in dock_params and "num_conformers" not in dock_params:
        return ""
    clause = "3D ligand conformers used RDKit ETKDGv3"
    if "random_seed" in dock_params:
        clause += f" with random seed {dock_params['random_seed']}"
    if "num_conformers" in dock_params:
        clause += f" ({dock_params['num_conformers']} conformers per ligand)"
    return clause + "."


def _receptor_clause(receptors: dict[str, Any]) -> str:
    """The grid-box half of the receptor description, from receptor config.

    It takes no ``workflow``, deliberately. The protonation half that used to
    live here read ``workflow.physiological_protonation`` -- a LIGAND key -- and
    is now :func:`_receptor_protonation_clause`, keyed to the run's own record.
    Leaving an unused ``workflow`` argument in this signature would leave the
    obvious place to put that read back.
    """
    parts: list[str] = []
    uses_native_box = any(
        info.get("native_ligand_resname")
        or info.get("box_center")
        or info.get("box_center_x") is not None
        for info in receptors.values()
        if isinstance(info, dict)
    )
    if uses_native_box:
        parts.append(
            "grid boxes were centered on co-crystal ligands unless manually overridden"
        )
    if not parts:
        return ""
    return ". ".join(parts) + "."


def _plip_clause(
    workflow: dict[str, Any],
    *,
    plip_profiled: bool | None = None,
    plip_requested: bool | None = None,
) -> str:
    """The interaction-profiling sentence, keyed to what the run recorded.

    ``plip_profiled`` is ``manifest.workflow.plip_profiled`` -- whether PLIP ran
    *after* the tier gate; ``None`` means the run did not record it.
    ``workflow.run_enable_plip`` is only the request, written into
    ``config_snapshot.yaml`` at run-folder creation, before any gate.

    This clause was the last one in the paragraph still keyed to the request.
    ``effective_enable_plip`` returns False on a tier without ``Feature.PLIP``
    and records a run warning, so an Academic run whose own manifest warns "No
    interaction profile was generated: no pose in this report has recorded
    protein-ligand contacts" still read "Interaction profiling used PLIP." in
    the paragraph this project builds to be pasted into a paper. Same class as
    D1 (the engine label), D7 (the pharmacophore filter) and the tautomer
    clause above it: key off what the run recorded, never off what it was
    asked for, and say plainly what did not happen rather than going silent.
    """
    # The run's own record of the request wins; the snapshot key is the
    # fallback for a manifest that predates it.
    requested = (
        bool(workflow.get("run_enable_plip"))
        if plip_requested is None
        else bool(plip_requested)
    )
    if plip_profiled is True:
        return "Interaction profiling used PLIP."
    if not requested:
        return ""
    if plip_profiled is False:
        return (
            "PLIP interaction profiling was requested but did not run, so no "
            "protein-ligand contacts were profiled for this run."
        )
    return (
        "PLIP interaction profiling was configured; whether it ran was not "
        "recorded for this run."
    )


def _ligand_prep_clause(
    workflow: dict[str, Any],
    dock_params: dict[str, Any],
    *,
    hbond_enforced: bool | None = None,
    tautomers_enumerated: bool | None = None,
    tautomers_requested: bool | None = None,
    tautomer_note: str | None = None,
    collapse_by_parent: bool | None = None,
    protonation_applied: bool | None = None,
    protonation_n_skipped: int | None = None,
    protonation_n_inputs: int | None = None,
) -> str:
    """Describe ligand enumeration / covalent / flex choices actually used.

    ``hbond_enforced`` is the run's own record of whether the post-dock
    pharmacophore filter ran (``manifest.workflow.post_dock_hbond_enforced``);
    ``None`` means the run did not record it. Defect D7 of the 2026-12-27
    verification audit: this clause claimed "poses were filtered for required
    hydrogen-bond residues" from ``required_hbond_residues`` being set in the
    config, which on an Academic run - where PLIP is not licensed and the filter
    is dropped - put a false claim in the paragraph this project builds to be
    pasted into a paper. Same class as D1, which was the engine label in this
    same file: key off what the run recorded, never off what it was asked for.

    ``tautomers_enumerated`` is the same thing for tautomer enumeration
    (``manifest.ligand_prep.policy.tautomers``), with ``tautomers_requested``
    and ``tautomer_note`` carrying the request and the reason the two differ.
    ``None`` means the run did not record it. This clause used to watch a
    config key the pipeline never writes (``enumerate_tautomers``; the real one
    is ``workflow.tautomer_enum``), so the paragraph silently omitted a step
    that had happened -- and, read from the config alone, would have claimed
    one that had not on an Academic run, where the feature is unlicensed and
    ``orchestrator`` drops the expansion.

    ``protonation_applied`` is the run's record of whether ligand protonation
    ran (``manifest.ligand_prep.protonation.applied``); ``None`` means the run
    did not record it. Until this clause read it, the protonation sentence was
    keyed to ``workflow.physiological_protonation`` -- the request -- and
    ``chemistry.protonation`` catches every per-ligand failure, warns and hands
    back the input SMILES. On an install without dimorphite-dl that is every
    ligand, so this paragraph asserted "ligands were protonated at pH 7.4" for a
    run that docked the neutral species of every ionisable compound, beside a
    manifest whose own warnings said protonation had been skipped for each of
    them. Same class as D1 (the engine label), D7 (the pharmacophore filter),
    the tautomer clause and the PLIP clause: key off what the run recorded,
    never off what it was asked for, and say plainly what did not happen.

    ``collapse_by_parent`` is not a run fact at all: collapsing enumerants to
    parent compound IDs is a property of the table the caller is exporting
    beside this paragraph, so it is passed in explicitly and claimed only when
    the caller says True. ``None`` -- including every caller that exports no
    table -- makes no claim either way.
    """
    bits: list[str] = []
    protonation_requested = bool(workflow.get("physiological_protonation"))
    ph = workflow.get("physiological_ph", 7.4)
    if protonation_applied is True:
        if protonation_n_skipped:
            # Partial: some structures were docked as supplied. Naming the count
            # is the point -- "ligands were protonated" over a run that skipped
            # a third of them is the same false claim in smaller print.
            #
            # Both counts are STRUCTURES offered to the protonation step, not
            # library compounds: the skip list is per-structure and a compound
            # with one stereoisomer skipped and another protonated is neither
            # skipped nor done. "input" scopes the denominator, because tautomer
            # expansion and canonical-SMILES dedupe run after protonation, so
            # ``n_docked_structures`` in the same manifest is a different number
            # and a reader comparing the two would see a contradiction that is
            # not one.
            total = (
                f" of {protonation_n_inputs}"
                if isinstance(protonation_n_inputs, int) and protonation_n_inputs
                else ""
            )
            bits.append(
                f"ligands were protonated at pH {ph}, except for "
                f"{protonation_n_skipped}{total} input structure(s) for which "
                "protonation did not run and which were docked as supplied"
            )
        else:
            bits.append(f"ligands were protonated at pH {ph}")
    elif protonation_applied is False:
        if protonation_requested:
            bits.append(
                f"protonation at pH {ph} was requested but did not run, so every "
                "compound was docked as supplied rather than as its "
                "physiologically dominant species"
            )
    elif protonation_requested:
        bits.append(
            f"protonation at pH {ph} was configured; whether it ran was not "
            "recorded for this run"
        )
    requested = bool(tautomers_requested) or bool(workflow.get("tautomer_enum"))
    if tautomers_enumerated is True:
        bits.append("tautomers were enumerated within configured limits")
    elif requested:
        if tautomers_enumerated is False:
            # The manifest keeps the validator's exact wording in
            # ``tautomer_note``; this paragraph is pasted into papers, so it
            # states the fact plainly instead of quoting a tier/env-var message.
            reason = " because it is not licensed on this tier" if tautomer_note else ""
            bits.append(f"tautomer enumeration was requested but not performed{reason}")
        else:
            bits.append(
                "tautomer enumeration was configured; whether it ran was not "
                "recorded for this run"
            )
    if collapse_by_parent:
        bits.append("enumerants were collapsed to parent compound IDs for ranking")
    # ``docking_params.docking_mode`` is the key the pipeline reads
    # (``orchestrator``, ``dry_run``); the run refuses covalent mode outright
    # on an unlicensed tier (``require_pro``), so a recorded run in this mode
    # did dock covalently. The old keys (``covalent_docking``, ``covalent``)
    # were never written, so the paragraph omitted covalent docking entirely.
    if str(dock_params.get("docking_mode", "")).lower().strip() == "covalent":
        bits.append("covalent docking restraints were applied")
    # ``pharmacophore_residues`` is read by no filter code, but is kept on
    # purpose (PR #111): a run configured with it alone is told plainly that no
    # pharmacophore filter was applied, rather than getting silence.
    pharm = workflow.get("required_hbond_residues") or workflow.get("pharmacophore_residues")
    if pharm:
        if hbond_enforced is True:
            bits.append("poses were filtered for required hydrogen-bond residues")
        elif hbond_enforced is False:
            bits.append(
                "required hydrogen-bond residues were configured but no "
                "pharmacophore filter was applied to the poses"
            )
        else:
            bits.append(
                "required hydrogen-bond residues were configured; whether the "
                "pharmacophore filter ran was not recorded for this run"
            )
    if not bits:
        return ""
    if len(bits) == 1:
        return bits[0][0].upper() + bits[0][1:] + "."
    return bits[0][0].upper() + bits[0][1:] + "; " + "; ".join(bits[1:]) + "."


#: Opens the paragraph when there is no run manifest to describe. A methods
#: paragraph is written to be pasted into a paper, so a context with nothing
#: behind it says so in its first sentence rather than reading like a record.
NO_RUN_PREFIX = (
    "No run manifest was found, so nothing below describes a run that happened: no "
    "compounds have been docked, no ligands or receptors have been prepared, and no "
    "interactions have been profiled. The settings listed are the ones currently "
    "configured."
)


def _configured_engine_text(dock_params: dict[str, Any]) -> str:
    """The engine as a *configured setting*, never as something that was done.

    Keeps the gate and the CNN-mode distinctions :func:`_engine_clause` makes --
    a GNINA request an unlicensed tier would refuse reads as Vina, and
    ``cnn_scoring: none`` is named for what it is -- but in the configured
    voice, because no run has happened.
    """
    scoring_engine = _configured_scoring_engine(dock_params)
    if scoring_engine is None:
        return ""
    if scoring_engine == "vina":
        return "Configured scoring engine: AutoDock Vina."
    if scoring_engine != "gnina":
        return f"Configured scoring engine: '{scoring_engine}'."
    mode = dock_params.get("cnn_scoring")
    mode = "" if mode is None else str(mode).strip().lower()
    if mode in CNN_RESCORING_MODES:
        return (
            f"Configured scoring engine: GNINA with CNN scoring mode '{mode}' "
            f"(AI-augmented rescoring of Vina-generated poses)."
        )
    if mode == "none":
        return (
            "Configured scoring engine: GNINA with CNN scoring disabled "
            "(cnn_scoring: none): the poses and the reported affinity would be "
            "AutoDock Vina's, and the CNN would not rescore them."
        )
    if mode:
        return f"Configured scoring engine: GNINA with CNN scoring mode '{mode}'."
    return (
        "Configured scoring engine: GNINA, with no cnn_scoring mode configured, "
        "so whether the CNN would rescore the Vina-generated poses is not stated here."
    )


def _configured_search_sentence(dock_params: dict[str, Any]) -> str:
    """The search settings as *settings*, for a context with no run.

    Shared with :func:`docking_pro.export.medchem_pack.build_medchem_methods_block`
    so the two paragraphs cannot drift into describing the same configuration in
    two different voices.
    """
    search_bits: list[str] = []
    if "exhaustiveness" in dock_params:
        search_bits.append(f"exhaustiveness {dock_params['exhaustiveness']}")
    if "num_modes" in dock_params:
        search_bits.append(f"up to {dock_params['num_modes']} poses retained per ligand")
    if "energy_range" in dock_params:
        search_bits.append(f"a {dock_params['energy_range']} kcal/mol energy window")
    if "min_rmsd" in dock_params:
        search_bits.append(f"a minimum inter-pose RMSD of {dock_params['min_rmsd']} Å")
    if not search_bits:
        return ""
    return "Configured search settings: " + ", ".join(search_bits) + "."


def _configured_settings_sentences(
    ctx: dict[str, Any], *, collapse_by_parent: bool | None
) -> list[str]:
    """The configured settings, as settings: no past tense, no run claims."""
    dock_params = ctx["docking_params"]
    workflow = ctx["workflow"]
    sentences: list[str] = [NO_RUN_PREFIX]

    engine_text = _configured_engine_text(dock_params)
    if engine_text:
        sentences.append(engine_text)

    search_sentence = _configured_search_sentence(dock_params)
    if search_sentence:
        sentences.append(search_sentence)

    if "random_seed" in dock_params or "num_conformers" in dock_params:
        conformer = "Configured 3D conformer generation: RDKit ETKDGv3"
        if "random_seed" in dock_params:
            conformer += f" with random seed {dock_params['random_seed']}"
        if "num_conformers" in dock_params:
            conformer += f" ({dock_params['num_conformers']} conformers per ligand)"
        sentences.append(conformer + ".")

    if ctx["receptor_names"]:
        sentences.append("Configured targets: " + ", ".join(ctx["receptor_names"]) + ".")
    if ctx["ligand_count"]:
        sentences.append(
            f"{ctx['ligand_count']} compound(s) are configured as ligands; none has been docked."
        )

    prep_bits: list[str] = []
    if workflow.get("physiological_protonation"):
        prep_bits.append(f"protonation at pH {workflow.get('physiological_ph', 7.4)}")
    if workflow.get("tautomer_enum"):
        prep_bits.append("tautomer enumeration")
    if str(dock_params.get("docking_mode", "")).lower().strip() == "covalent":
        prep_bits.append("covalent docking mode")
    # ``pharmacophore_residues`` is read by no filter code and is kept on purpose
    # (PR #111); listing it as configured, with no claim that it filtered
    # anything, is the same qualified disclosure in the configured voice.
    if workflow.get("required_hbond_residues") or workflow.get("pharmacophore_residues"):
        prep_bits.append("required hydrogen-bond residues")
    if prep_bits:
        sentences.append("Configured ligand preparation: " + "; ".join(prep_bits) + ".")

    # No "protonation" bit here either. Nothing in the configuration governs
    # receptor protonation -- ``physiological_protonation`` is a ligand key and
    # ``ReceptorPrepPolicy`` has no protonation field -- so listing it as a
    # configured receptor-prep choice told the reader that turning that switch
    # off would stop the receptors being protonated, which is not true of this
    # pipeline. The run voice names the engine the run recorded; the configured
    # voice has nothing to name.
    receptor_bits: list[str] = []
    if any(
        info.get("native_ligand_resname")
        or info.get("box_center")
        or info.get("box_center_x") is not None
        for info in ctx["receptors"].values()
        if isinstance(info, dict)
    ):
        receptor_bits.append(
            "grid boxes centered on co-crystal ligands unless manually overridden"
        )
    if receptor_bits:
        sentences.append("Configured receptor preparation: " + "; ".join(receptor_bits) + ".")
    if workflow.get("run_enable_plip"):
        sentences.append("Configured interaction profiling: PLIP.")

    # Not a run fact: it describes the table the caller is exporting beside this
    # paragraph, so it is claimed whenever the caller says True (see
    # ``_ligand_prep_clause``).
    if collapse_by_parent:
        sentences.append("Enumerants were collapsed to parent compound IDs for ranking.")
    return sentences


def _run_sentences(ctx: dict[str, Any], *, collapse_by_parent: bool | None) -> list[str]:
    """The methods clauses for a run that happened, in the past tense."""
    dock_params = ctx["docking_params"]
    receptor_names = ctx["receptor_names"]
    ligand_count = ctx["ligand_count"]
    workflow = ctx["workflow"]

    target_text = ", ".join(receptor_names) if receptor_names else "the selected target(s)"
    sentences = [_engine_clause(dock_params, ctx.get("scoring_engines_used"))]
    if ligand_count:
        sentences.append(f"{ligand_count} compound(s) were docked against {target_text}.")
    search_text = _search_clause(dock_params)
    if search_text:
        sentences.append(search_text)
    conformer_text = _conformer_clause(dock_params)
    if conformer_text:
        sentences.append(conformer_text)
    ligand_text = _ligand_prep_clause(
        workflow,
        dock_params,
        hbond_enforced=ctx.get("hbond_enforced"),
        tautomers_enumerated=ctx.get("tautomers_enumerated"),
        tautomers_requested=ctx.get("tautomers_requested"),
        tautomer_note=ctx.get("tautomer_note"),
        collapse_by_parent=collapse_by_parent,
        protonation_applied=ctx.get("protonation_applied"),
        protonation_n_skipped=ctx.get("protonation_n_skipped"),
        protonation_n_inputs=ctx.get("protonation_n_inputs"),
    )
    if ligand_text:
        sentences.append(ligand_text)
    receptor_text = _receptor_clause(ctx["receptors"])
    if receptor_text:
        sentences.append(receptor_text)
    flexibility_text = _receptor_flexibility_clause(ctx.get("docking_modes_used"), dock_params)
    if flexibility_text:
        sentences.append(flexibility_text)
    plip_text = _plip_clause(
        workflow,
        plip_profiled=ctx.get("plip_profiled"),
        plip_requested=ctx.get("plip_requested"),
    )
    if plip_text:
        sentences.append(plip_text)
    return sentences


def build_methods_paragraph(
    config: dict[str, Any] | None = None,
    *,
    run_id: str | None = None,
    collapse_by_parent: bool | None = None,
) -> str:
    """Return a manuscript-style methods blurb from the executed run manifest.

    ``collapse_by_parent`` describes the table the caller is exporting alongside
    this paragraph, not the run: pass the value handed to
    :func:`~docking_pro.export.report_export.build_export_dataframe`. ``None``
    (the default, and the right answer for any caller that exports no table)
    makes no claim about collapsing.

    With no run manifest to read -- an install that has never docked anything,
    or a run whose manifest is missing -- the paragraph switches to the
    configured voice (:data:`NO_RUN_PREFIX`) and describes settings as settings.
    It never reports a configuration as work that was done.
    """
    ctx = _resolve_context(config, run_id)
    if ctx.get("has_run"):
        sentences = _run_sentences(ctx, collapse_by_parent=collapse_by_parent)
    else:
        sentences = _configured_settings_sentences(
            ctx, collapse_by_parent=collapse_by_parent
        )

    env = ctx["environment"]
    python_ver = env.get("python") or sys.version.split()[0]
    platform_txt = env.get("platform") or platform.platform()
    tool_bits: list[str] = []
    for key, label in (
        ("rdkit", "RDKit"),
        ("meeko", "Meeko"),
        ("vina", "Vina"),
        ("gnina", "GNINA"),
        ("obabel", "OpenBabel"),
    ):
        value = env.get(key)
        if value:
            tool_bits.append(f"{label} {value}")
    # Before Software:, not after. The versions list is what a reader takes for
    # provenance, and it is the thing this clause qualifies: it names what is
    # installed, while this says what the run used.
    if ctx.get("has_run"):
        # Both receptor-provenance sentences sit here, before Software:, for the
        # reason stated above: the versions list names what is installed, and
        # these two name what the run used. Protonation first, because it is
        # upstream -- the typing toolchain reads a structure the protonation
        # step produced.
        sentences.append(
            _receptor_protonation_clause(ctx.get("receptor_protonation_engines"))
        )
        sentences.append(_receptor_prep_clause(ctx.get("receptor_prep_tools"), env))
    if tool_bits:
        sentences.append(
            f"Software: Python {python_ver} on {platform_txt} ({'; '.join(tool_bits)})."
        )
    else:
        sentences.append(f"Software: Python {python_ver} on {platform_txt}.")

    methods_paragraph = " ".join(sentences)
    if ctx.get("run_id"):
        methods_paragraph = f"Run {ctx['run_id']}: {methods_paragraph}"
    status = ctx.get("status")
    if status and status != "completed":
        # Same wording as the CSV/Excel/PDF caveats for this run.
        methods_paragraph += (
            f"\n\nRun status: {status} — this run did not complete, so results may be partial."
        )

    warning_count = ctx.get("warning_count") or 0
    if warning_count:
        plural = "s" if warning_count != 1 else ""
        methods_paragraph += (
            f"\n\nSee run caveats — {warning_count} warning{plural} recorded for this run "
            "(exported PDF/CSV/Excel reports for this run include the full list)."
        )
    # Derived ranking columns are reported in the methods text too: a manuscript
    # quoting a ligand efficiency from this app must carry the fact that it was
    # computed from a docking score.
    methods_paragraph += (
        "\n\nSize-normalised ranking metrics (ligand efficiency, LipE and BEI) were "
        "computed from the docking score, not from measured affinity; see the derived "
        "column definitions below."
    )
    return f"{methods_paragraph}\n\n{derived_columns_block()}\n\n{limitations_block()}"


def export_methods_bytes(
    config: dict[str, Any] | None = None,
    *,
    run_id: str | None = None,
    collapse_by_parent: bool | None = None,
) -> bytes:
    return build_methods_paragraph(
        config, run_id=run_id, collapse_by_parent=collapse_by_parent
    ).encode("utf-8")
