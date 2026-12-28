"""One polarity for the receptor-prep-tool fidelity scale.

Until 2026-12-29 two rank tables over the same four tool names were in scope in
``pipeline/orchestrator.py`` at once, with **opposite** polarity:

* ``protein_prep._RECEPTOR_PREP_TOOL_RANK`` — ``{"meeko": 3, "adfr": 2,
  "openbabel": 1, "unknown": 0}``, higher = *preferred*, imported by the
  orchestrator for the prep-cache gate; and
* ``orchestrator._PREP_TOOL_RANK`` — ``{"meeko": 0, "adfr": 1, "openbabel": 2,
  "unknown": 3}``, higher = *worse*, defined seven lines below that import and
  feeding the ``max`` that picks an ensemble's reported fidelity.

Both were read through a bare ``.get(name, N)`` and the two call sites were
visually identical, so the integer ``3`` meant "the best tool there is" in one
scale and "the worst tool there is" in the other.

**This was not a live defect.** Each default happened to fail safe in its own
scale: an unrecognised tool became the worst ensemble member (so the manifest
under-reported fidelity, the cautious direction), and an unknown cached tool
ranked below every real one (so a prep of unknown provenance was re-prepared
rather than reused). The tests below that pin those two behaviours pass against
the old module as well as the new one, and say so; they are regression guards,
not reproductions. What the old module *does* fail is the polarity and
no-default group — those tests are the fix.

The collision had already produced a real defect in a third table copied from
these two, in ``export/methods_export.py`` (fixed separately).
"""

from __future__ import annotations

import pytest

#: The names ``ReceptorPrepResult.tool`` can carry: the three real toolchains
#: plus the ``"unknown"`` sentinel ``_read_prep_result_cache`` injects.
TOOL_NAMES = frozenset({"meeko", "adfr", "openbabel", "unknown"})


def _numeric_tool_tables(module) -> dict[str, dict]:
    """Every module-level dict that scores receptor-prep tool names numerically.

    Keyed by attribute name. A dict qualifies when it names at least two of
    :data:`TOOL_NAMES` and every value is a non-boolean number — which is what a
    rank scale over these tools looks like, whatever it is called. The label
    maps elsewhere in the codebase (tool name -> badge text) carry tuples, not
    numbers, and so are correctly not collected here.
    """
    tables: dict[str, dict] = {}
    for attr, value in vars(module).items():
        if not isinstance(value, dict) or not value:
            continue
        if len({str(key).strip().lower() for key in value} & TOOL_NAMES) < 2:
            continue
        if not all(
            isinstance(entry, (int, float)) and not isinstance(entry, bool)
            for entry in value.values()
        ):
            continue
        tables[attr] = value
    return tables


# --------------------------------------------------------------------------
# The fix: one scale, one polarity, no default.
# Every test in this group FAILS against the pre-2026-12-29 module.
# --------------------------------------------------------------------------


def test_every_prep_tool_rank_scale_in_the_pipeline_shares_one_polarity() -> None:
    """No two rank scales over these names may disagree about which way is up.

    Fails against the old module on ``orchestrator._PREP_TOOL_RANK``, which
    ranks ``meeko`` *below* ``openbabel``.
    """
    from docking_pro.pipeline import orchestrator, protein_prep

    tables = {
        f"{module.__name__}.{attr}": table
        for module in (protein_prep, orchestrator)
        for attr, table in _numeric_tool_tables(module).items()
    }

    # Control: the probe is built from attribute shapes, not guessed names, so
    # prove it can find a table at all before trusting what it reports about
    # the ones it found. An empty result here means a broken probe, not a
    # codebase free of rank scales.
    assert tables, "probe found no numeric prep-tool rank table in either module"

    for name, table in tables.items():
        meeko = table.get("meeko")
        openbabel = table.get("openbabel")
        if meeko is None or openbabel is None:
            continue
        assert meeko > openbabel, (
            f"{name} ranks meeko ({meeko}) at or below openbabel ({openbabel}): "
            "this scale runs worst-first while the documented one runs best-first"
        )


def test_receptor_prep_tool_rank_has_no_default() -> None:
    """An unranked name must not silently acquire a rank.

    Fails against the old module, whose ``.get(name, 0)`` handed every
    unrecognised tool the same rank as ``"unknown"``.
    """
    from docking_pro.pipeline.protein_prep import receptor_prep_tool_rank

    assert receptor_prep_tool_rank("gnina_prep") is None
    assert receptor_prep_tool_rank("") is None
    assert receptor_prep_tool_rank("obabel") is None


def test_unknown_is_not_a_ranked_toolchain() -> None:
    """``"unknown"`` is the absence of a record, so the scale must not rank it.

    Fails against the old module, which ranked it ``0``.
    """
    from docking_pro.pipeline.protein_prep import (
        _RECEPTOR_PREP_TOOL_RANK,
        receptor_prep_tool_rank,
    )

    assert receptor_prep_tool_rank("unknown") is None
    assert "unknown" not in _RECEPTOR_PREP_TOOL_RANK
    # The surviving integers are the documented best-first scale, unchanged.
    assert _RECEPTOR_PREP_TOOL_RANK == {"meeko": 3, "adfr": 2, "openbabel": 1}


def test_rank_is_derived_from_the_declared_fidelity_order() -> None:
    """The order is declared once; the rank map is derived, never maintained.

    Fails against the old module, which has no declaration tuple at all.
    """
    from docking_pro.pipeline.protein_prep import (
        _RECEPTOR_PREP_TOOL_RANK,
        _RECEPTOR_PREP_TOOLS,
    )

    assert _RECEPTOR_PREP_TOOLS == ("meeko", "adfr", "openbabel")
    best_first = sorted(
        _RECEPTOR_PREP_TOOL_RANK, key=_RECEPTOR_PREP_TOOL_RANK.__getitem__, reverse=True
    )
    assert tuple(best_first) == _RECEPTOR_PREP_TOOLS


def test_rank_normalizes_case_and_whitespace_the_same_way_for_both_callers() -> None:
    """One scale means one normalization.

    The old cache gate lowercased and stripped its lookup
    (``receptor_prep_tool_rank``) while the old manifest table did not
    (``_PREP_TOOL_RANK.get(r.tool, 3)``), so a sidecar reading ``"Meeko"`` was
    meeko to the gate and worst-of-all to the manifest. Fails against the old
    module on the ``"Unknown"`` line, which returned ``0`` rather than ``None``.
    """
    from docking_pro.pipeline.protein_prep import receptor_prep_tool_rank

    assert receptor_prep_tool_rank("  MEEKO ") == receptor_prep_tool_rank("meeko")
    assert receptor_prep_tool_rank("AdFR") == receptor_prep_tool_rank("adfr")
    assert receptor_prep_tool_rank(" Unknown ") is None


# --------------------------------------------------------------------------
# The prep-cache gate. ``receptor_prep_tool_is_at_least`` does not exist in the
# old module, so these fail there on the import; the behaviour they pin is the
# behaviour the old gate had.
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("cached", "preferred", "reusable"),
    [
        ("meeko", "meeko", True),
        ("meeko", "openbabel", True),
        ("adfr", "openbabel", True),
        ("openbabel", "openbabel", True),
        ("openbabel", "meeko", False),
        ("adfr", "meeko", False),
        # Unknown provenance is never good enough to reuse.
        ("unknown", "openbabel", False),
        ("unknown", "meeko", False),
        ("gnina_prep", "openbabel", False),
    ],
)
def test_cache_gate_reuses_a_prep_only_when_it_is_at_least_as_good(
    cached: str, preferred: str, reusable: bool
) -> None:
    from docking_pro.pipeline.protein_prep import receptor_prep_tool_is_at_least

    assert receptor_prep_tool_is_at_least(cached, preferred) is reusable


def test_cache_gate_refuses_when_the_preferred_tool_is_itself_unranked() -> None:
    """An unranked bar is not a bar anything clears.

    Behaviour *change*, in the cautious direction, and unreachable today:
    ``preferred_receptor_prep_tool()`` returns a closed set of three ranked
    names. Under the old ``.get(name, 0)`` an unranked *required* tool ranked
    ``0``, which everything — ``"unknown"`` included — cleared, so the gate
    would have reused any cached prep at all.
    """
    from docking_pro.pipeline.protein_prep import receptor_prep_tool_is_at_least

    assert receptor_prep_tool_is_at_least("meeko", "gnina_prep") is False
    assert receptor_prep_tool_is_at_least("unknown", "gnina_prep") is False


# --------------------------------------------------------------------------
# Regression guards. These pass against the old module too — the old defaults
# failed safe — and exist so the collapse cannot quietly change what the
# manifest reports.
# --------------------------------------------------------------------------


def test_manifest_reports_the_worst_ensemble_member() -> None:
    from docking_pro.pipeline.orchestrator import _summarize_receptor_prep
    from docking_pro.pipeline.protein_prep import ReceptorPrepResult

    summary = _summarize_receptor_prep(
        [
            ReceptorPrepResult("frame_0.pdbqt", "meeko", ["CRO"]),
            ReceptorPrepResult("frame_1.pdbqt", "adfr", []),
            ReceptorPrepResult("frame_2.pdbqt", "openbabel", ["OLC"]),
        ]
    )
    assert summary["tool"] == "openbabel"
    assert summary["heterogens_stripped"] == ["CRO", "OLC"]


def test_manifest_reports_unknown_provenance_over_a_good_member() -> None:
    """A target one of whose members has no recorded tool is reported unknown."""
    from docking_pro.pipeline.orchestrator import _summarize_receptor_prep
    from docking_pro.pipeline.protein_prep import ReceptorPrepResult

    summary = _summarize_receptor_prep(
        [
            ReceptorPrepResult("frame_0.pdbqt", "meeko", []),
            ReceptorPrepResult("frame_1.pdbqt", "unknown", []),
        ]
    )
    assert summary["tool"] == "unknown"


def test_manifest_reports_an_unranked_tool_over_a_good_member() -> None:
    """Reachable: ``tool`` is read verbatim out of a workspace JSON sidecar.

    ``_read_prep_result_cache`` does ``str(data.get("tool", "unknown"))`` on
    ``<receptor>.prep_tool.json``, so any string in a lab's workspace reaches
    here. It must be reported as the target's fidelity, not ignored.
    """
    from docking_pro.pipeline.orchestrator import _summarize_receptor_prep
    from docking_pro.pipeline.protein_prep import ReceptorPrepResult

    summary = _summarize_receptor_prep(
        [
            ReceptorPrepResult("frame_0.pdbqt", "meeko", []),
            ReceptorPrepResult("frame_1.pdbqt", "gnina_prep", []),
        ]
    )
    assert summary["tool"] == "gnina_prep"


def test_manifest_normalizes_a_mixed_case_sidecar_tool() -> None:
    """The one intentional behaviour change, recorded so it is reversible.

    A sidecar reading ``"Meeko"`` is meeko. The old manifest table was
    case-sensitive, so ``.get("Meeko", 3)`` fell to the default, the member was
    picked as the ensemble's worst, and the manifest reported the target's
    fidelity as the string ``"Meeko"``. The old prep-cache gate, reading the
    other table through the normalizing accessor, already called the same
    sidecar meeko — the two disagreed. Collapsing the scales settles that
    disagreement on the gate's reading, which is also the true one.

    Fails against the old module, which reports ``"Meeko"`` here.
    """
    from docking_pro.pipeline.orchestrator import _summarize_receptor_prep
    from docking_pro.pipeline.protein_prep import ReceptorPrepResult

    summary = _summarize_receptor_prep(
        [
            ReceptorPrepResult("frame_0.pdbqt", "Meeko", []),
            ReceptorPrepResult("frame_1.pdbqt", "openbabel", []),
        ]
    )
    assert summary["tool"] == "openbabel"


def test_manifest_keeps_the_first_member_on_a_tie() -> None:
    from docking_pro.pipeline.orchestrator import _summarize_receptor_prep
    from docking_pro.pipeline.protein_prep import ReceptorPrepResult

    summary = _summarize_receptor_prep(
        [
            ReceptorPrepResult("frame_0.pdbqt", "unknown", []),
            ReceptorPrepResult("frame_1.pdbqt", "gnina_prep", []),
        ]
    )
    assert summary["tool"] == "unknown"

    summary = _summarize_receptor_prep(
        [
            ReceptorPrepResult("frame_0.pdbqt", "gnina_prep", []),
            ReceptorPrepResult("frame_1.pdbqt", "unknown", []),
        ]
    )
    assert summary["tool"] == "gnina_prep"


def test_manifest_on_no_results_raises_value_error() -> None:
    """``max([])`` raised ``ValueError``; the replacement must too."""
    from docking_pro.pipeline.orchestrator import _summarize_receptor_prep

    with pytest.raises(ValueError):
        _summarize_receptor_prep([])
