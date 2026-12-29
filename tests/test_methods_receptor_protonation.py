"""The methods paragraph must name the engine that protonated the receptors.

A3/F1. ``_receptor_clause`` appended *"Receptor structures were prepared with
protonation"* whenever ``workflow.physiological_protonation`` was truthy. That
key gates **ligand** protonation and nothing else: it is read by
``LigandPrepPolicy.from_config`` and by the orchestrator's ligand expansion,
``ReceptorPrepPolicy`` carries no protonation field at all, and
``_prepare_receptor_conformer`` calls ``add_hydrogens_pdbfixer`` with no
condition on it. So receptors are protonated either way, and the sentence was
wrong in both directions:

* with the flag off it went **silent** about receptors that were protonated;
* with it on, the whole paragraph was **character for character identical**
  whether PDBFixer ran or its ``ImportError`` fallback protonated with
  OpenBabel -- the case whose own run warning says "missing residues/atoms will
  not be rebuilt, which can affect binding-site accuracy", and whose record
  ends "missing residues and side-chain atoms were NOT rebuilt".

The outcome was already in the manifest the paragraph is built from:
``receptor_prep.<target>.preparation.protonation_engine``, one key away from
``_receptor_prep_record``, which read ``entry["tool"]`` -- the PDBQT typing
toolchain, a different axis -- and nothing else.

Every test here drives ``build_methods_paragraph`` against a manifest written
to disk, the way a real export reads one. A test that stubbed the clause would
have passed before the fix as happily as after.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import yaml

from docking_pro.export.methods_export import build_methods_paragraph

#: The sentence this fix removed. Pinned as a literal so it cannot come back
#: under a different key, and asserted absent everywhere below.
OLD_SENTENCE = "Receptor structures were prepared with protonation"

UNREBUILT = "missing residues and side-chain atoms were not rebuilt"


def _station(monkeypatch, tmp_path, name: str):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", name)
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station(name)
    return tmp_path / "workspaces" / name


def _write_run(
    station_root,
    run_id: str,
    *,
    receptor_prep=None,
    physiological_protonation: bool = True,
    targets=("T1",),
):
    """A run manifest with just enough for a methods paragraph.

    ``receptor_prep`` is passed through exactly as given, including ``None`` --
    which is the pre-record manifest, not an empty one.
    """
    run_dir = station_root / "runs" / run_id
    run_dir.mkdir(parents=True)
    manifest = {
        "run_id": run_id,
        "inputs": {
            "active_ligands": ["lig1"],
            "active_receptors": list(targets),
            "docking_params": {"scoring_engine": "vina", "exhaustiveness": 8},
        },
        "outputs": {"scoring_engines_used": ["vina"]},
        "environment": {},
    }
    if receptor_prep is not None:
        manifest["receptor_prep"] = receptor_prep
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (run_dir / "config_snapshot.yaml").write_text(
        yaml.safe_dump(
            {
                "receptors": {name: {"active": True} for name in targets},
                "workflow": {
                    "physiological_protonation": physiological_protonation,
                    "physiological_ph": 7.4,
                },
                "ligands": {"lig1": {}},
            }
        ),
        encoding="utf-8",
    )


def _methods(text: str) -> str:
    """The paragraph alone, without the boilerplate that follows it."""
    return text.split("Size-normalised ranking metrics")[0]


def _paragraph(monkeypatch, tmp_path, name, run_id, **kwargs) -> str:
    root = _station(monkeypatch, tmp_path, name)
    _write_run(root, run_id, **kwargs)
    return _methods(build_methods_paragraph(None, run_id=run_id))


def _strip_run_prefix(run_id: str, text: str) -> str:
    """Drop the ``Run <id>: `` prefix, which differs by construction.

    Comparing raw paragraphs answers "do two different run ids print different
    text", which is not the question and prints a reassuring difference.
    """
    prefix = f"Run {run_id}: "
    return text[len(prefix):] if text.startswith(prefix) else text


#: Exactly what ``orchestrator._prepare_receptor_conformer`` stores: the
#: serialised ``ReceptorPrepRecord``, carried to the manifest by
#: ``_summarize_receptor_prep`` under ``preparation``.
def _prep(engine: str, *, tool: str = "meeko") -> dict:
    notes = {
        "pdbfixer": ["hydrogens added by PDBFixer at pH 7.40 (deterministic, seed 20251021)"],
        "openbabel": [
            "PDBFixer unavailable - hydrogens added by OpenBabel at pH 7.40 (obabel -p); "
            "missing residues and side-chain atoms were NOT rebuilt"
        ],
    }.get(engine, [])
    return {
        "tool": tool,
        "heterogens_stripped": [],
        "preparation": {"protonation_engine": engine, "notes": notes},
    }


# ---------------------------------------------------------------------------
# Naming the engine the run actually used
# ---------------------------------------------------------------------------


def test_a_pdbfixer_run_names_pdbfixer(monkeypatch, tmp_path) -> None:
    text = _paragraph(
        monkeypatch, tmp_path, "ProtonPdbfixer", "run_pdbfixer",
        receptor_prep={"T1": _prep("pdbfixer")},
    )
    assert "Receptor hydrogens were added with PDBFixer." in text
    # The good case must not be hedged, and must not carry the fallback's caution.
    assert "OpenBabel" not in text
    assert UNREBUILT not in text
    assert OLD_SENTENCE not in text


def test_an_openbabel_run_says_what_was_not_rebuilt(monkeypatch, tmp_path) -> None:
    """The case the old sentence could not distinguish, and the reason it matters."""
    text = _paragraph(
        monkeypatch, tmp_path, "ProtonObabel", "run_obabel",
        receptor_prep={"T1": _prep("openbabel")},
    )
    assert "Receptor hydrogens were added with OpenBabel rather than PDBFixer" in text
    assert UNREBUILT in text
    assert "extra caution" in text
    assert OLD_SENTENCE not in text


def test_two_engines_no_longer_print_the_same_paragraph(monkeypatch, tmp_path) -> None:
    """A3/F1's reproduction, inverted into an assertion.

    The committed probe showed these two paragraphs identical character for
    character once the run id was removed. The control below shows the
    comparison can still report equality, so the difference asserted here is a
    difference and not a comparison that cannot fail.
    """
    root = _station(monkeypatch, tmp_path, "ProtonBoth")
    _write_run(root, "run_a", receptor_prep={"T1": _prep("pdbfixer")})
    _write_run(root, "run_b", receptor_prep={"T1": _prep("openbabel")})
    _write_run(root, "run_c", receptor_prep={"T1": _prep("pdbfixer")})

    a = _strip_run_prefix("run_a", _methods(build_methods_paragraph(None, run_id="run_a")))
    b = _strip_run_prefix("run_b", _methods(build_methods_paragraph(None, run_id="run_b")))
    c = _strip_run_prefix("run_c", _methods(build_methods_paragraph(None, run_id="run_c")))

    assert a != b, "PDBFixer and OpenBabel still render one paragraph"
    # Control: two runs that differ in nothing but their id DO compare equal,
    # so the inequality above is about the engine and not about the comparison.
    assert a == c


def test_the_ligand_flag_no_longer_decides_the_receptor_sentence(monkeypatch, tmp_path) -> None:
    """Consequence (a): silence over receptors that were protonated anyway.

    ``physiological_protonation`` is false here, so the old clause printed
    nothing about the receptors -- for a run whose own manifest records the
    engine that protonated them.
    """
    text = _paragraph(
        monkeypatch, tmp_path, "ProtonFlagOff", "run_flag_off",
        receptor_prep={"T1": _prep("openbabel")},
        physiological_protonation=False,
    )
    assert "Receptor hydrogens were added with OpenBabel rather than PDBFixer" in text
    assert UNREBUILT in text
    # And the ligand half of that flag is untouched: no ligand protonation was
    # requested, so no ligand protonation sentence.
    assert "ligands were protonated" not in text.lower()


def test_the_flag_changes_nothing_about_the_receptor_sentence(monkeypatch, tmp_path) -> None:
    """The same record, both flag values: the receptor sentence is identical."""
    root = _station(monkeypatch, tmp_path, "ProtonFlagBoth")
    _write_run(root, "run_on", receptor_prep={"T1": _prep("pdbfixer")})
    _write_run(
        root, "run_off", receptor_prep={"T1": _prep("pdbfixer")},
        physiological_protonation=False,
    )
    sentence = "Receptor hydrogens were added with PDBFixer."
    on = _methods(build_methods_paragraph(None, run_id="run_on"))
    off = _methods(build_methods_paragraph(None, run_id="run_off"))
    assert sentence in on and sentence in off
    # Control: the flag still does something -- it is the LIGAND key -- so these
    # two paragraphs are not trivially identical.
    assert on != off


# ---------------------------------------------------------------------------
# Saying so when the run did not record it
# ---------------------------------------------------------------------------


def test_a_manifest_with_no_receptor_prep_says_it_is_unrecorded(monkeypatch, tmp_path) -> None:
    text = _paragraph(monkeypatch, tmp_path, "ProtonNone", "run_none", receptor_prep=None)
    assert "The receptor protonation engine was not recorded for this run" in text
    # Unrecorded is not an engine: neither may be named, and the consequence of
    # the fallback may not be asserted or denied.
    assert "PDBFixer" not in text.split("Software:")[0]
    assert "Receptor hydrogens were added" not in text


def test_a_target_with_no_preparation_block_is_kept_and_named(monkeypatch, tmp_path) -> None:
    """A run prepared without an explicit policy writes no ``preparation``.

    The target is reported as unrecorded rather than dropped: a sentence naming
    the engine for some receptors while reading as though it covered them all
    is the defect this clause exists to fix, one target along.
    """
    text = _paragraph(
        monkeypatch, tmp_path, "ProtonPartial", "run_partial",
        receptor_prep={"T1": _prep("pdbfixer"), "T2": {"tool": "meeko"}},
        targets=("T1", "T2"),
    )
    assert "Receptor protonation differed by target: PDBFixer for T1." in text
    assert "No protonation engine is recorded for T2." in text


def test_an_unrecognised_engine_is_reported_verbatim_without_a_consequence(
    monkeypatch, tmp_path
) -> None:
    """This module cannot know what an engine it has never heard of rebuilds."""
    text = _paragraph(
        monkeypatch, tmp_path, "ProtonUnknown", "run_unknown",
        receptor_prep={"T1": _prep("reduce")},
    )
    assert "'reduce'" in text
    assert "cannot characterise" in text
    assert UNREBUILT not in text
    assert "extra caution" not in text


def test_mixed_targets_put_the_weakest_first_and_scope_the_consequence(
    monkeypatch, tmp_path
) -> None:
    text = _paragraph(
        monkeypatch, tmp_path, "ProtonMixed", "run_mixed",
        receptor_prep={"T1": _prep("pdbfixer"), "T2": _prep("openbabel")},
        targets=("T1", "T2"),
    )
    assert "Receptor protonation differed by target: OpenBabel for T2; PDBFixer for T1." in text
    # The caution names the target it applies to, not the run as a whole.
    assert f"For T2 {UNREBUILT}" in text


def test_a_config_without_a_run_makes_no_protonation_claim(monkeypatch, tmp_path) -> None:
    """No run, so nothing protonated anything -- and nothing configures it.

    ``physiological_protonation`` is a ligand key, so the configured voice lists
    it under ligand preparation and must not list it as a configured *receptor*
    preparation step: turning that switch off does not stop a receptor being
    protonated, and saying otherwise told the reader it would.
    """
    _station(monkeypatch, tmp_path, "ProtonNoRun")
    monkeypatch.setattr("docking_pro.export.methods_export.latest_run_id", lambda: None)
    text = _methods(
        build_methods_paragraph(
            {
                "ligands": {"a": {"smiles": "CCO"}},
                "receptors": {"T1": {"active": True, "native_ligand_resname": "SWF"}},
                "docking_params": {"exhaustiveness": 8},
                "workflow": {"physiological_protonation": True},
            }
        )
    )
    assert OLD_SENTENCE not in text
    assert "Receptor hydrogens were added" not in text
    assert "was not recorded for this run" not in text
    assert "Configured receptor preparation: protonation" not in text
    # The ligand half of the same flag is still reported, as a configuration.
    assert "Configured ligand preparation: protonation at pH 7.4" in text


# ---------------------------------------------------------------------------
# Pinning the record's shape, so a rename fails loudly instead of going silent
# ---------------------------------------------------------------------------


def test_the_record_carries_the_field_this_clause_reads() -> None:
    """``ReceptorPrepRecord.as_dict()`` is the manifest's ``preparation`` block.

    Renaming ``protonation_engine`` there would empty this clause silently --
    every target would read "no protonation engine is recorded" and nothing
    would fail. This is the assertion that makes that rename loud.
    """
    from docking_pro.pipeline.prep_policy import ReceptorPrepRecord

    payload = ReceptorPrepRecord().as_dict()
    assert "protonation_engine" in payload, (
        "the manifest's preparation block no longer carries protonation_engine; "
        "methods_export._receptor_protonation_record reads that key and would "
        "report every receptor as unrecorded"
    )
    # The default is the normal path's engine, and it is a key this clause can name.
    from docking_pro.export.methods_export import _PROTONATION_ENGINE_NAMES

    assert payload["protonation_engine"] == "pdbfixer"
    assert payload["protonation_engine"] in _PROTONATION_ENGINE_NAMES


def test_every_engine_the_pipeline_writes_is_one_this_report_can_name() -> None:
    """The engines assigned in ``protein_prep`` are exactly the recognised set.

    A third engine added there would otherwise reach the paragraph as an
    unrecognised value -- reported verbatim and carrying no consequence, which
    is right for a tool this module has never heard of and wrong for one this
    pipeline ships.

    Read with AST rather than by grep: ``record.protonation_engine = "..."`` is
    an assignment, and a string search would also match the docstrings that
    quote it. The non-empty assertion is the control -- an extraction that found
    nothing would pass the set comparison against an empty set otherwise.
    """
    import docking_pro.pipeline.protein_prep as protein_prep
    from docking_pro.export.methods_export import _PROTONATION_ENGINE_NAMES

    tree = ast.parse(Path(protein_prep.__file__).read_text(encoding="utf-8"))
    assigned = {
        node.value.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
        for target in node.targets
        if isinstance(target, ast.Attribute) and target.attr == "protonation_engine"
    }
    assert assigned, (
        "found no `record.protonation_engine = \"...\"` assignment in protein_prep; "
        "the probe is broken or the field moved"
    )
    assert assigned == set(_PROTONATION_ENGINE_NAMES), (
        f"protein_prep writes {sorted(assigned)}, methods_export can name "
        f"{sorted(_PROTONATION_ENGINE_NAMES)}"
    )


def test_the_names_and_the_rank_cannot_drift_apart() -> None:
    """Both maps come from one declaration, and the polarity is asserted.

    The prep-tool pair of maps beside these were two hand-written dicts over one
    key set, and a tier added to one alone raised ``KeyError`` inside an export
    a user triggers. These are derived the same way, so this asserts the
    derivation is still in place -- and that reordering ``_PROTONATION_ENGINES``
    for cosmetic reasons has not silently inverted the worst-first ordering.
    """
    from docking_pro.export.methods_export import (
        _PROTONATION_ENGINE_NAMES,
        _PROTONATION_ENGINES,
        _PROTONATION_WORST_FIRST,
    )

    assert _PROTONATION_WORST_FIRST.keys() == _PROTONATION_ENGINE_NAMES.keys()
    assert _PROTONATION_ENGINE_NAMES.keys() == {key for key, _ in _PROTONATION_ENGINES}
    assert _PROTONATION_WORST_FIRST["openbabel"] < _PROTONATION_WORST_FIRST["pdbfixer"], (
        f"worst-first order is inverted: {_PROTONATION_WORST_FIRST}"
    )


def test_the_receptor_clause_no_longer_reads_the_ligand_flag() -> None:
    """``_receptor_clause`` must not read ``physiological_protonation`` again.

    A module-wide grep cannot say this: ``_ligand_prep_clause`` reads that key
    legitimately, and the configured voice lists it under ligand preparation. So
    the question is scoped to one function's own subtree -- and the control is
    the same probe pointed at ``_ligand_prep_clause``, where it must find the
    key. Without that control an empty result would be indistinguishable from a
    probe aimed at a function that no longer exists.
    """
    import docking_pro.export.methods_export as module

    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    functions = {
        node.name: node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
    }
    assert {"_receptor_clause", "_ligand_prep_clause"} <= functions.keys()

    def reads_the_flag(node: ast.FunctionDef) -> bool:
        """True when the key appears as a value this function uses.

        Exact equality, so a docstring that *discusses* the key -- as
        ``_receptor_clause``'s now does, to say why it must not read it -- is
        not a hit: explaining a wording is not using it.
        """
        docstring = ast.get_docstring(node, clean=False)
        return any(
            isinstance(child, ast.Constant)
            and isinstance(child.value, str)
            and child.value == "physiological_protonation"
            and child.value != docstring
            for child in ast.walk(node)
        )

    assert not reads_the_flag(functions["_receptor_clause"]), (
        "_receptor_clause reads physiological_protonation again -- that key gates "
        "ligand protonation and says nothing about the receptors"
    )
    # Control: the probe can find the key where it genuinely belongs.
    assert reads_the_flag(functions["_ligand_prep_clause"])
