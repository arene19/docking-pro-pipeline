"""Shipped documentation and the in-app tier table, checked against the code.

Why this file exists
--------------------
Of 130 merged pull requests on this repository, two merged with GitHub Actions
working. A claims audit of ``origin/main`` on 2026-12-28 found six statements in
customer-facing text that the code contradicts, and four of the six are the kind
a test can hold:

* ``README.md`` said GNINA runs on CPU. ``Dockerfile`` ships no GNINA binary in
  the CPU image and :func:`is_gnina_available` requires ``GNINA_GPU=1``.
* the in-app tier table offered Academic a Vinardo/consensus "Teaser" that has
  no teaser surface anywhere and that ``require_pro`` refuses outright, while
  ``docs/TIER_COMPARISON.md`` correctly showed ``-`` for the same row.
* ``README.md`` claimed LipE and BEI on all tiers. Both need MW and cLogP from
  the ADMET profile, which Academic does not export.
* ``docs/VALIDATION_FOR_LABS.md`` told a lab the Tanimoto cluster cutoff was a
  setting it could change. It is a module constant with no config key, no API
  parameter and no UI control.

The checks here are deliberately two-sided: each asserts the behaviour *and*
that the document still describes that behaviour, so the claim cannot drift back
by editing either one alone.

Two of the audit's six findings are not held here, and saying so is the point:
the stale-preparation caveat on 78.9 % is a document-to-document agreement
(:func:`test_labs_guide_carries_the_stale_preparation_caveat` pins only that the
caveat is present, not that it is right), and whether ``latest.json`` is
complete can only be pinned as "the two sections named as missing are still
missing" (:func:`test_latest_json_claim_matches_the_file`).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from docking_pro.export.derived_columns import (
    BEI_COLUMN,
    EFFICIENCY_BASIS_COLUMN,
    ENGINE_COLUMN,
    HEAVY_ATOM_COLUMN,
    LIGAND_EFFICIENCY_COLUMN,
    LIPE_COLUMN,
    SCORE_COLUMN,
    apply_derived_columns,
)
from docking_pro.licensing.tier_manager import Feature, TierManager
from docking_pro.pipeline.gnina_engine import is_gnina_available, is_gnina_gpu_mode
from docking_pro.shared.upgrade import TIER_COMPARISON_ROWS

ROOT = Path(__file__).resolve().parents[1]

#: Every Academic cell in the in-app table that says "Teaser". A closed set, so
#: that adding one is the deliberate step the consensus row skipped. Two of the
#: four were traced to a real Academic branch in the UI (below); the other two
#: were NOT traced to one by the audit that produced this file, and nothing here
#: claims they were.
ACADEMIC_TEASER_ROWS = {
    "Benchmark / enrichment pack",
    "Medchem / investor pack",
    "Library screening presets",
    "Guided first docking (first paid hour)",
}

#: Panels with an Academic branch that renders a teaser instead of the feature.
#: ``grep -rni teaser src/ web/src/`` finds no equivalent for consensus scoring,
#: which is why its Academic cell is "-" and not "Teaser".
TRACED_TEASER_PANELS = {
    Feature.BENCHMARK_PACK: "src/docking_pro/ui/components/benchmark_panel.py",
    Feature.LIBRARY_PRESETS: "src/docking_pro/ui/components/library_presets_panel.py",
}


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _academic_tier(monkeypatch: pytest.MonkeyPatch) -> TierManager:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    return TierManager.from_env()


# --------------------------------------------------------------------------
# Claim 2 - the in-app tier table offered Academic a feature the gate refuses
# --------------------------------------------------------------------------


def test_consensus_row_is_not_offered_to_academic() -> None:
    row = next(r for r in TIER_COMPARISON_ROWS if r[4] is Feature.CONSENSUS_SCORING)
    label, academic, pro, enterprise = row[0], row[1], row[2], row[3]
    assert label == "Vinardo scoring + consensus rank (CPU)"
    assert academic == "\u2014", (
        "the in-app tier table offers Academic something require_pro refuses; "
        "docs/TIER_COMPARISON.md has always said '-' for this row"
    )
    assert pro == "\u2713" and enterprise == "\u2713"


def test_consensus_is_refused_outright_on_academic(monkeypatch: pytest.MonkeyPatch) -> None:
    manager = _academic_tier(monkeypatch)
    assert manager.is_feature_enabled(Feature.CONSENSUS_SCORING) is False
    for feature_name in ("Vinardo scoring", "Consensus scoring"):
        with pytest.raises(PermissionError):
            manager.require_pro(feature_name)


def test_academic_teaser_rows_are_a_closed_set() -> None:
    claimed = {row[0] for row in TIER_COMPARISON_ROWS if row[1] == "Teaser"}
    assert claimed == ACADEMIC_TEASER_ROWS, (
        "a row's Academic cell changed to or from 'Teaser'. A 'Teaser' says the "
        "tier shows the user something; check a teaser exists before adding one "
        "here - the consensus row claimed one for months and had none"
    )
    assert "Vinardo scoring + consensus rank (CPU)" not in claimed


def test_traced_teaser_panels_still_gate_on_their_feature() -> None:
    for feature, surface in TRACED_TEASER_PANELS.items():
        source = _read(surface)
        assert f"Feature.{feature.name}" in source, (
            f"{surface} no longer gates on {feature}; its 'Teaser' row in "
            "TIER_COMPARISON_ROWS may now be claiming a panel that is gone"
        )
        assert "teaser" in source.lower()


def test_react_fallback_rows_agree_with_the_served_table() -> None:
    """``web/src/tierRows.ts`` is what the React UI shows until (and if)
    ``GET /ui/tier-comparison`` answers, and the endpoint serves
    ``TIER_COMPARISON_ROWS`` verbatim. A label in both must carry the same
    cells, or the same user sees two different tables depending on timing."""
    source = _read("web/src/tierRows.ts")
    pattern = re.compile(
        r'\{\s*feature:\s*"([^"]+)",\s*academic:\s*"([^"]+)",'
        r'\s*pro:\s*"([^"]+)",\s*enterprise:\s*"([^"]+)"\s*\}'
    )
    fallback = {m.group(1): m.group(2, 3, 4) for m in pattern.finditer(source)}
    assert fallback, "could not parse any row out of web/src/tierRows.ts"
    python_rows = {row[0]: (row[1], row[2], row[3]) for row in TIER_COMPARISON_ROWS}
    shared = set(fallback) & set(python_rows)
    assert "Vinardo scoring + consensus rank (CPU)" in shared
    for label in sorted(shared):
        assert fallback[label] == python_rows[label], (
            f"{label!r}: React fallback says {fallback[label]}, the served table "
            f"says {python_rows[label]}"
        )


def test_tier_comparison_doc_agrees_on_the_consensus_row() -> None:
    row = next(
        line
        for line in _read("docs/TIER_COMPARISON.md").splitlines()
        if line.startswith("| Vinardo scoring + consensus scoring")
    )
    cells = [cell.strip() for cell in row.strip("|").split("|")]
    assert cells[1] == "\u2014", f"docs/TIER_COMPARISON.md Academic cell is {cells[1]!r}"


# --------------------------------------------------------------------------
# Claim 1 - GNINA does not run on CPU
# --------------------------------------------------------------------------


def test_gnina_is_unavailable_outside_the_gpu_edition(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GNINA_GPU", "0")
    assert is_gnina_gpu_mode() is False
    assert is_gnina_available() is False, (
        "is_gnina_available() must be False whenever GNINA_GPU != 1, whatever "
        "is on PATH: the CPU image ships no GNINA binary (Dockerfile)"
    )
    monkeypatch.delenv("GNINA_GPU", raising=False)
    assert is_gnina_available() is False


def test_dockerfile_still_ships_no_gnina_in_the_cpu_image() -> None:
    """The README's claim rests on two facts about the images: the CPU one sets
    ``GNINA_GPU=0`` and never runs the installer, and the GPU one does run it."""
    cpu = _read("Dockerfile")
    gpu = _read("Dockerfile.gpu")
    assert "ENV GNINA_GPU=0" in cpu
    assert "install_gnina" not in cpu, (
        "the CPU image now installs GNINA; README says it carries no binary"
    )
    assert "install_gnina" in gpu and "GNINA_GPU=1" in gpu


def test_readme_does_not_claim_gnina_runs_on_cpu() -> None:
    readme = _read("README.md")
    assert "GNINA on CPU" not in readme
    assert "CNN affinity rescoring; CPU or GPU" not in readme
    assert "**GNINA does not run on CPU.**" in readme
    assert "GPU edition only" in readme


# --------------------------------------------------------------------------
# Claim 4 - LipE and BEI are not on all tiers
# --------------------------------------------------------------------------


def _row(**extra: object) -> dict[str, object]:
    """A minimal export row. ``SMILES`` is deliberately present on both tiers:
    it comes from the station ligand library, which is not tier-gated, and
    ``Heavy_Atom_Count`` is derived from it - so heavy atoms and ligand
    efficiency are available on Academic and only MW/cLogP are not."""
    record: dict[str, object] = {
        SCORE_COLUMN: -7.0,
        ENGINE_COLUMN: "vina",
        "SMILES": "Cc1ccccc1",
    }
    record.update(extra)
    return record


def test_lipe_and_bei_are_blank_without_the_admet_descriptors() -> None:
    """``report_export`` merges the ADMET profile only with
    ``Feature.ADMET_DASHBOARD``, so on Academic no MW or LogP reaches the row."""
    academic = apply_derived_columns(_row())
    assert academic[HEAVY_ATOM_COLUMN] == 7, "heavy atoms come from the SMILES"
    assert academic[LIGAND_EFFICIENCY_COLUMN] is not None, "LE is an every-tier column"
    assert academic[LIPE_COLUMN] is None
    assert academic[BEI_COLUMN] is None
    assert "no MW or LogP on this row" in str(academic[EFFICIENCY_BASIS_COLUMN])

    pro = apply_derived_columns(_row(MW=151.16, LogP=0.46))
    assert pro[LIGAND_EFFICIENCY_COLUMN] is not None
    assert pro[LIPE_COLUMN] is not None
    assert pro[BEI_COLUMN] is not None


def test_academic_export_drops_the_columns_lipe_and_bei_need(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from docking_pro.export.report_export import _active_export_columns

    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    academic_columns = set(_active_export_columns())
    assert "MW" not in academic_columns and "LogP" not in academic_columns

    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    pro_columns = set(_active_export_columns())
    assert "MW" in pro_columns and "LogP" in pro_columns


def test_readme_does_not_claim_lipe_and_bei_on_all_tiers() -> None:
    readme = _read("README.md")
    assert "ligand efficiency, LipE and BEI computed from the docking score" not in readme
    assert "**LipE and BEI are Pro and above:**" in readme
    limitations = _read("docs/SCIENTIFIC_LIMITATIONS.md")
    assert "Academic gets ligand efficiency, not LipE or BEI" in limitations


# --------------------------------------------------------------------------
# Claim 5 - the Tanimoto cluster cutoff is fixed, not a setting
# --------------------------------------------------------------------------


def test_tanimoto_cutoff_is_a_constant_with_no_user_surface() -> None:
    from docking_pro.chemistry.diversity import DEFAULT_TANIMOTO_CUTOFF

    assert DEFAULT_TANIMOTO_CUTOFF == 0.6
    assert "export const DEFAULT_TANIMOTO_CUTOFF = 0.6;" in _read("web/src/diversity.ts"), (
        "the TypeScript copy of the cutoff drifted from the Python constant"
    )
    settable = re.compile(r"tanimoto_cutoff|cluster_cutoff|similarity_cutoff|tanimotoCutoff")
    offenders = [
        f"{path.relative_to(ROOT)}"
        for path in (ROOT / "src").rglob("*.py")
        if settable.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == [], (
        "a config key or API parameter for the cluster cutoff appeared; "
        f"docs/VALIDATION_FOR_LABS.md says there is none: {offenders}"
    )


def test_labs_guide_says_the_cutoff_is_not_exposed() -> None:
    guide = _read("docs/VALIDATION_FOR_LABS.md")
    assert "The app exposes the\n  setting" not in guide
    assert "**The app\n  does not expose this setting.**" in guide
    assert "DEFAULT_TANIMOTO_CUTOFF" in guide


# --------------------------------------------------------------------------
# Claims 3 and 6 - held only as "the caveat is present" / "still missing"
# --------------------------------------------------------------------------


def test_labs_guide_carries_the_stale_preparation_caveat() -> None:
    """The lab-head guide is the first document a professor reads, and it quotes
    78.9 % twice. ``docs/VALIDATION.md`` attaches a caveat to that figure: it was
    measured on a weaker receptor-preparation path than the product now ships.
    This pins that the guide carries the caveat, not that the caveat is right."""
    guide = _read("docs/VALIDATION_FOR_LABS.md")
    assert "78.9" in guide
    assert "prepare_receptor" in guide
    assert "floor" in guide
    assert "has not been re-measured" in guide
    technical = _read("docs/VALIDATION.md")
    assert "treat 78.9 % as a\n  floor on this set" in technical


def test_latest_json_claim_matches_the_file() -> None:
    """``latest.json`` is generated by ``scripts/publish_validation_results.py``,
    which now builds five blocks. VALIDATION.md used to call it the
    machine-readable form of *every* number on the page, then named three blocks
    and what was absent; the generator was extended to carry the wall-clock
    baseline and the Vinardo/consensus probe, so this now pins the other
    direction: every key the sentence promises is in the file, and the sentence
    names each one. Both halves are checked, so dropping a block from the file,
    or adding one without naming it, fails here."""
    data = json.loads(_read("docs/validation/latest.json"))
    promised = (
        "docking_power", "screening_power", "reproducibility",
        "screening_wall_clock", "vinardo_consensus",
    )
    validation = _read("docs/VALIDATION.md")
    labs = _read("docs/VALIDATION_FOR_LABS.md")
    for key in promised:
        assert data.get(key), f"VALIDATION.md promises latest.json key {key!r}, which is empty"
        assert f"`{key}`" in validation, f"VALIDATION.md does not name latest.json key {key!r}"
    assert data["screening_wall_clock"]["median_seconds_per_compound"] == 9.049
    assert data["vinardo_consensus"]["raw_results_committed"] is False, (
        "the Vinardo/consensus block is transcribed, not derived; the file must say so"
    )
    assert "`vinardo_consensus`\n> is not derived" in validation.replace("\r\n", "\n")
    assert "The machine-readable form of every number on this page" not in validation
    assert "It does **not** hold every number on" not in validation
    assert "does **not** carry the 2026-12-28 wall-clock baseline" not in labs
