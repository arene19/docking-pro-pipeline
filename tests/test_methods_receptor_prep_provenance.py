"""The methods paragraph must name the toolchain that typed the receptors.

``Software:`` lists a version for everything installed, so a run whose receptors
were typed by OpenBabel -- because Meeko and ADFR were both absent -- produced a
paragraph *identical* to a Meeko run's. Atom typing and partial charges are an
input to every affinity in the table beside that paragraph, and this is the
paragraph the product builds to be pasted into a paper.

``docs/VALIDATION.md`` records the case that makes this concrete: on 2026-12-06
ADFR was absent, ``prepare_receptor`` exited 127 on every attempt, and five of
nineteen receptors fell through to OpenBabel typing. Prose beside a published
number is not a record; two runs whose figures disagree should be able to show
that difference from their own artefacts.

Every test here drives ``build_methods_paragraph`` against a manifest written to
disk, the way a real export reads one -- not a patched clause function. A test
that stubbed the clause would have passed before the fix as happily as after.
"""

from __future__ import annotations

import json

import pytest
import yaml

from docking_pro.export.methods_export import build_methods_paragraph
from docking_pro.workflow.run_manager import PREP_TIER_MISSING

#: The primary tier's key in the run's own tool snapshot.
MEEKO_KEY = "meeko_mk_prepare_receptor"
MEEKO_PATH = "/opt/meeko/bin/mk_prepare_receptor.py"


def _station(monkeypatch, tmp_path, name: str):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", name)
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station(name)
    return tmp_path / "workspaces" / name


def _write_run(station_root, run_id: str, *, receptor_prep=None, environment=None):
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
            "active_receptors": ["T1"],
            "docking_params": {"scoring_engine": "vina", "exhaustiveness": 8},
        },
    }
    if receptor_prep is not None:
        manifest["receptor_prep"] = receptor_prep
    if environment is not None:
        manifest["environment"] = environment
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (run_dir / "config_snapshot.yaml").write_text(
        yaml.safe_dump({"receptors": {"T1": {"active": True}}, "workflow": {}}),
        encoding="utf-8",
    )


def _methods(text: str) -> str:
    """The paragraph alone, without the boilerplate that follows it."""
    return text.split("Size-normalised ranking metrics")[0]


def _paragraph(monkeypatch, tmp_path, name, run_id, **kwargs) -> str:
    root = _station(monkeypatch, tmp_path, name)
    _write_run(root, run_id, **kwargs)
    return _methods(build_methods_paragraph(None, run_id=run_id))


# --------------------------------------------------------------------------
# Naming the tool the run actually used
# --------------------------------------------------------------------------


def test_meeko_run_names_meeko(monkeypatch, tmp_path) -> None:
    text = _paragraph(
        monkeypatch, tmp_path, "PrepMeeko", "run_meeko",
        receptor_prep={"T1": {"tool": "meeko", "heterogens_stripped": []}},
    )
    assert "Receptor PDBQT preparation used Meeko (mk_prepare_receptor)." in text
    # A Meeko run is the good case and must not be hedged.
    assert "lower fidelity" not in text
    assert "may therefore differ" not in text


def test_adfr_fallback_is_named_and_its_consequence_stated(monkeypatch, tmp_path) -> None:
    text = _paragraph(
        monkeypatch, tmp_path, "PrepAdfr", "run_adfr",
        receptor_prep={"T1": {"tool": "adfr"}},
    )
    assert "ADFR prepare_receptor" in text
    assert "Atom typing and partial charges may therefore differ" in text
    # The run did not use Meeko, so the paragraph must not say it did.
    assert "used Meeko" not in text


def test_openbabel_fallback_carries_the_stronger_caution(monkeypatch, tmp_path) -> None:
    text = _paragraph(
        monkeypatch, tmp_path, "PrepObabel", "run_obabel",
        receptor_prep={"T1": {"tool": "openbabel"}},
    )
    assert "OpenBabel" in text
    assert "lower fidelity than the primary Meeko toolchain" in text
    assert "extra caution" in text
    assert "used Meeko" not in text


def test_an_openbabel_run_does_not_read_like_a_meeko_run(monkeypatch, tmp_path) -> None:
    """The defect itself, stated as a comparison.

    Both paragraphs come from manifests identical but for the recorded tool. On
    ``dcd9670`` they were byte-identical once the run id was removed, because
    nothing downstream of ``receptor_prep`` was read at all.

    **The run id has to come out before comparing.** Written without that, this
    test passed on the unfixed baseline: two runs have two ids, the paragraph
    opens with ``Run <id>:``, and ``!=`` was satisfied by the id alone while the
    provenance it exists to check was identical. An assertion that two texts
    *differ* is as weak as one that they *agree* if anything irrelevant differs.
    """
    env = {"python": "3.12.0", "platform": "linux", "obabel": "3.1.1"}
    meeko = _paragraph(
        monkeypatch, tmp_path, "PrepCmpMeeko", "run_cmp_meeko",
        receptor_prep={"T1": {"tool": "meeko"}}, environment=env,
    ).replace("Run run_cmp_meeko: ", "")
    obabel = _paragraph(
        monkeypatch, tmp_path, "PrepCmpObabel", "run_cmp_obabel",
        receptor_prep={"T1": {"tool": "openbabel"}}, environment=env,
    ).replace("Run run_cmp_obabel: ", "")
    assert "run_cmp" not in meeko and "run_cmp" not in obabel, (
        "the run id must be gone, or this comparison measures the id"
    )
    assert meeko != obabel, (
        "a receptor typed by OpenBabel and one typed by Meeko produced the same "
        "methods paragraph"
    )


# --------------------------------------------------------------------------
# What the record cannot answer
# --------------------------------------------------------------------------


def test_a_run_with_no_record_says_it_was_not_recorded(monkeypatch, tmp_path) -> None:
    """"Not recorded" is a real answer, and the only honest one here.

    Reconstructing the tier from what resolves on PATH now would describe this
    machine today, not that run.
    """
    text = _paragraph(
        monkeypatch, tmp_path, "PrepUnrecorded", "run_unrecorded",
        receptor_prep=None,
        environment={MEEKO_KEY: MEEKO_PATH},
    )
    assert "The receptor preparation toolchain was not recorded for this run" in text
    # Meeko resolving on PATH must not be read as Meeko having been used.
    assert "used Meeko" not in text


def test_a_target_with_no_tool_is_named_rather_than_dropped(monkeypatch, tmp_path) -> None:
    """A partial record must not read as a complete one.

    Dropping the unrecorded target would leave a paragraph naming the toolchain
    for some receptors while appearing to cover them all.
    """
    text = _paragraph(
        monkeypatch, tmp_path, "PrepPartial", "run_partial",
        receptor_prep={"T1": {"tool": "meeko"}, "T2": {"heterogens_stripped": []}},
    )
    assert "No toolchain is recorded for T2." in text
    assert "Meeko (mk_prepare_receptor) for T1" in text


def test_an_unrecognised_tool_is_reported_with_no_fidelity_claim(monkeypatch, tmp_path) -> None:
    """A tool this code has never heard of gets named, not ranked.

    Asserting that an unknown tool "may differ from Meeko" would be the same
    unearned claim as the one being fixed, one tool along.
    """
    text = _paragraph(
        monkeypatch, tmp_path, "PrepFuture", "run_future",
        receptor_prep={"T1": {"tool": "futuretool"}},
    )
    assert "futuretool" in text
    assert "not one this report can characterise" in text
    assert "may therefore differ" not in text
    assert "lower fidelity" not in text


def test_the_rank_and_the_display_names_cannot_drift_apart() -> None:
    """The two maps must stay one declaration, not two that happen to agree.

    They were two hand-written dicts over the same three keys. The ordered list
    filters on the display-name map and then subscripts the rank map, so a tier
    added to the names map alone passes the filter and raises ``KeyError`` --
    inside an export a user triggers. Reproduced before the fix: injecting
    ``gnina_prep`` into ``_PREP_TOOL_NAMES`` raised ``KeyError('gnina_prep')``
    from the clause. ``_WORST_FIRST`` appeared in no test at all at the time.

    Both are now derived from ``_PREP_TOOLS``, so this asserts the derivation is
    still in place rather than that two editors stayed in step. Adding a fourth
    prep tier is exactly the change this project keeps finding reasons for.
    """
    from docking_pro.export.methods_export import (
        _PREP_TOOL_NAMES,
        _PREP_TOOLS,
        _WORST_FIRST,
    )

    assert _WORST_FIRST.keys() == _PREP_TOOL_NAMES.keys(), (
        "the rank map and the display-name map have drifted apart; the ordered "
        "list filters on one and subscripts the other, so this is a KeyError in "
        "a user-triggered export"
    )
    assert _PREP_TOOL_NAMES.keys() == {key for key, _ in _PREP_TOOLS}

    # Polarity. Reordering _PREP_TOOLS for cosmetic reasons silently inverts the
    # ranking, and this codebase already has two *_TOOL_RANK tables of opposite
    # polarity in scope in one module -- so the direction gets asserted, not assumed.
    assert _WORST_FIRST["openbabel"] < _WORST_FIRST["adfr"] < _WORST_FIRST["meeko"], (
        f"worst-first order is inverted or scrambled: {_WORST_FIRST}"
    )


def test_an_unrecognised_tool_is_not_placed_in_the_worst_first_list(monkeypatch, tmp_path) -> None:
    """Position is a fidelity claim, so an unknown tool must not take one.

    The list is ordered worst-first, so a tool sitting after OpenBabel reads as
    better than OpenBabel. An unrecognised tool has no such standing, and this
    is how the defect showed: ``order.get(tool, 3)`` put it past Meeko, the best
    position in the list, while the sentence said nothing.

    That default was also the hazard `local_c2683702` named -- this codebase
    then held two ``*_TOOL_RANK`` tables over these names with opposite
    polarity, so a copied ``.get(tool, 3)`` meant "worst" in one and "best" in
    the other. Those two were collapsed into one best-first scale in
    ``protein_prep`` on 2026-12-29; this clause's own table still takes no
    default at all, which is what this test pins.
    """
    text = _paragraph(
        monkeypatch, tmp_path, "PrepUnrankedList", "run_unranked_list",
        receptor_prep={"T1": {"tool": "openbabel"}, "T2": {"tool": "futuretool"}},
    )
    listed = text.split("differed by target:", 1)[1].split(".", 1)[0]
    assert "futuretool" not in listed, (
        f"the unrecognised tool is inside the worst-first list, which ranks it: {listed!r}"
    )
    assert "OpenBabel" in listed


def test_the_refusal_to_rank_survives_a_known_downgrade(monkeypatch, tmp_path) -> None:
    """The refusal must not be suppressed by a recognised fallback beside it.

    It used to be: the note was emitted only when nothing recognised had been
    downgraded, so a run with both OpenBabel and an unknown tool named the
    unknown one and said nothing about it -- the reader ranking it by position.
    """
    for label, other in (("obabel", "openbabel"), ("adfr", "adfr")):
        text = _paragraph(
            monkeypatch, tmp_path, f"PrepRefusal{label}", f"run_refusal_{label}",
            receptor_prep={"T1": {"tool": other}, "T2": {"tool": "futuretool"}},
        )
        assert "cannot rank against the others" in text, (
            f"the refusal to rank was suppressed by a {other} fallback"
        )
        assert "futuretool" in text


def test_mixed_targets_are_named_worst_first(monkeypatch, tmp_path) -> None:
    text = _paragraph(
        monkeypatch, tmp_path, "PrepMixed", "run_mixed",
        receptor_prep={"KRAS": {"tool": "meeko"}, "HIV": {"tool": "openbabel"}},
    )
    assert "differed by target" in text
    assert text.index("for HIV") < text.index("for KRAS"), (
        "the weakest receptor should be met first"
    )
    assert "lower fidelity" in text


# --------------------------------------------------------------------------
# The tier snapshot: absent is not the same fact as present-and-failed
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "station, meeko_entry, expected, forbidden",
    [
        ("PrepSnapAbsent", PREP_TIER_MISSING, "was not on this installation's prep PATH",
         "absence does not account"),
        ("PrepSnapPresent", MEEKO_PATH, "absence does not account for the fallback",
         "was not on this installation"),
    ],
    ids=["primary-absent", "primary-present"],
)
def test_the_snapshot_distinguishes_absent_from_present(
    monkeypatch, tmp_path, station, meeko_entry, expected, forbidden
) -> None:
    """Meeko missing and Meeko failing are different facts about a fallback.

    ``PREP_TIER_MISSING`` is imported, never spelled out: the sentinel's wording
    is being changed in another branch, and a test that pinned its text would
    pass against a stale string while the code compared a live one.
    """
    text = _paragraph(
        monkeypatch, tmp_path, station, "run_snapshot",
        receptor_prep={"T1": {"tool": "adfr"}},
        environment={"python": "3.12.0", MEEKO_KEY: meeko_entry},
    )
    assert expected in text
    assert forbidden not in text


def test_the_module_compares_the_sentinel_rather_than_quoting_it() -> None:
    """A guard against re-coupling to the sentinel's wording, read as code.

    ``PREP_TIER_MISSING`` was reworded by #183 while this branch was open --
    "not found on PATH" became "not on the prep PATH", because the first was
    accurate about ``clean_subprocess_env``'s PATH and read as "not installed"
    to everyone but its author. The clause survived that rename untouched,
    which is the property guarded here.

    **Parsed, not grepped.** An earlier version matched the text
    ``"== PREP_TIER_MISSING"`` in the source, which a comment or docstring
    satisfies just as well as a comparison -- so deleting the real comparison
    and leaving prose describing it would have kept this test green. A peer
    chat hit the mirror image the same afternoon: its guard asserted
    ``"shutil.which" not in text`` and failed on its own docstring, which named
    the old mechanism on purpose. Same root in both -- **a guard that compares
    text instead of the thing the text refers to.**

    So: the comparison is located as a ``Compare`` node against the imported
    name, and the forbidden literal is looked for only among string constants
    that are not docstrings. Prose may discuss either freely; code may not.
    Comments are stronger still: they are not in the AST at all, so
    ``run_manager``'s ``#:`` block explaining why the wording changed -- which
    quotes the old one, wrapped across lines and interrupted by the comment
    marker, where no text search finds it -- is invisible here by construction.

    That block is ``#:``, Sphinx's attribute-documentation syntax, not an
    ordinary comment: **it renders as the constant's documentation while
    remaining a comment in the grammar.** So it reads as a docstring to a human,
    is invisible to this walk permanently, and *would* be visible to a guard
    built on documentation extraction rather than parsing. If this check is ever
    reimplemented over rendered docs, that block is the first thing it will
    flag, and flagging it would be wrong -- explaining a wording is not copying
    it. Verified on ``origin/main``: 19 ``#:`` lines above the assignment, the
    old wording spanning two of them, and ``grep`` over the neighbouring
    function's docstring finds it nowhere (control: the same extraction does
    find ``PREP_TIER_MISSING`` there, so the zero is absence, not a dead probe).

    **Never point this at the module that defines the constant.** There the
    assignment ``PREP_TIER_MISSING = "..."`` is itself a non-docstring string
    constant, so the definition site fails by necessity. Checked: pointed at
    ``run_manager.py`` this logic flags line 141, which is the definition. The
    guard is for consumers, and a copy of it aimed at a producer reports a
    defect that cannot be fixed.
    """
    import ast
    from pathlib import Path

    import docking_pro.export.methods_export as module

    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))

    compares = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Compare)
        and any(
            isinstance(c, ast.Name) and c.id == "PREP_TIER_MISSING" for c in node.comparators
        )
    ]
    assert compares, (
        "no Compare node tests the imported PREP_TIER_MISSING -- the clause either "
        "stopped comparing it or now compares a copy of its text"
    )

    # Docstrings are prose and may quote anything; every other string constant is code.
    docstrings = {
        ast.get_docstring(node, clean=False)
        for node in ast.walk(tree)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
    }
    literals = [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and node.value not in docstrings
    ]
    assert PREP_TIER_MISSING not in literals, (
        f"the sentinel's wording {PREP_TIER_MISSING!r} appears as a string literal in the "
        "module, so a reword would leave the comparison dead"
    )


def test_a_config_without_a_run_makes_no_prep_claim(monkeypatch, tmp_path) -> None:
    """No run, so no receptor was typed by anything.

    A guard rather than a branch-point test: it passes on main too, where the
    clause does not exist. It is here so that the clause cannot later start
    describing a config as though it were a run.
    """
    _station(monkeypatch, tmp_path, "PrepNoRun")
    monkeypatch.setattr("docking_pro.export.methods_export.latest_run_id", lambda: None)
    text = _methods(
        build_methods_paragraph(
            {
                "ligands": {"a": {"smiles": "CCO"}},
                "receptors": {"T1": {"active": True}},
                "docking_params": {"exhaustiveness": 8},
            }
        )
    )
    assert "Receptor PDBQT preparation" not in text
    assert "was not recorded for this run" not in text
