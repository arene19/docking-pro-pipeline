"""Covalent docking is refused in this build, and says why.

AutoDock Vina 1.2.7 refuses every search entry point when the Meeko conjugate is
the only flexible layer and no ligand is set, and AutoDock-GPU -- the engine Meeko
documents for tethered docking -- is not in this image. The measurements are in
``docs/reviews/COVALENT-VINA-PROTOCOL-2027-01-01.md``; the owner's decision of
2027-01-01 was to refuse covalent runs with the reason rather than return a number
from a protocol that cannot form the bond.

``tests/test_covalent_engine.py`` still holds the engine-level proof of *why*
(including the real-Vina leg). This file is about the refusal a lab actually meets:
the dry run, the run, and what the two UIs say.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from docking_pro.paths import clear_paths_cache
from docking_pro.pipeline.covalent_engine import (
    COVALENT_UNAVAILABLE_MESSAGE,
    covalent_unavailable_reason,
)
from docking_pro.pipeline.dry_run import validate_pipeline_config

REPO_ROOT = Path(__file__).resolve().parent.parent


def _read(rel_path: str) -> str:
    return (REPO_ROOT / rel_path).read_text(encoding="utf-8")


# --------------------------------------------------------------------------
# the one place that decides
# --------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["covalent", "Covalent", " COVALENT ", "CoVaLeNt"])
def test_a_covalent_mode_gets_the_reason_however_it_is_spelled(mode: str) -> None:
    """The orchestrator lower-cases and strips before comparing; so does this.

    A config carrying ``"Covalent "`` must be refused, not quietly run as
    standard, which is what a bare ``== "covalent"`` would have done.
    """
    assert covalent_unavailable_reason(mode) == COVALENT_UNAVAILABLE_MESSAGE


@pytest.mark.parametrize("mode", ["standard", "Standard", "", "   ", None, 0])
def test_a_non_covalent_mode_gets_no_reason(mode: object) -> None:
    """The control: this function has to be able to return "" as well."""
    assert covalent_unavailable_reason(mode) == ""


def test_the_reason_says_what_is_wrong_and_what_still_works() -> None:
    """A refusal a lab cannot act on is half a refusal."""
    text = COVALENT_UNAVAILABLE_MESSAGE
    assert "not available in this build" in text
    assert "AutoDock-GPU" in text, "the message must name the engine the protocol needs"
    assert "Standard (non-covalent) docking still runs" in text
    assert "does not model the covalent bond" in text, (
        "without this clause the message reads as an invitation to run standard "
        "mode and call the result covalent"
    )


# --------------------------------------------------------------------------
# the dry run, which is the button a lab presses first
# --------------------------------------------------------------------------


def _covalent_config() -> dict:
    return {
        "project_name": "Covalent refusal",
        "docking_params": {"docking_mode": "covalent", "scoring_engine": "vina"},
        "ligands": {
            "inhibitor": {
                "active": True,
                "smiles": "C=CC(=O)Nc1ccccc1",
                "warhead": "acrylamide",
            },
        },
        "receptors": {
            "EGFR": {
                "active": True,
                "pdb_id": "6WV3",
                "chain": "A",
                "native_ligand_resname": "SWF",
                "padding": 6.0,
                "covalent_residue": "A:1",
                "covalent_residue_type": "ALA",
            },
        },
    }


def _seed_pdb(tmp_path: Path) -> None:
    fixture = REPO_ROOT / "tests" / "fixtures" / "minimal_receptor.pdb"
    raw = tmp_path / "proteins" / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    (raw / "6WV3.pdb").write_text(fixture.read_text(encoding="utf-8"), encoding="utf-8")


@pytest.mark.parametrize("tier", ["academic", "pro", "enterprise"])
def test_the_dry_run_refuses_a_covalent_config_on_every_tier(
    monkeypatch, tmp_path, tier: str
) -> None:
    """Including the tiers that paid for it: no tier can run this protocol.

    Pro and Enterprise are the point of this test. The tier gate was the only
    thing standing in front of covalent docking before, so on those two tiers a
    covalent config used to validate clean and go on to return ``inf``.
    """
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    clear_paths_cache()
    monkeypatch.setenv("DOCKING_PRO_TIER", tier)
    _seed_pdb(tmp_path)

    result = validate_pipeline_config(_covalent_config(), download_missing_pdb=False)

    assert not result.ok
    assert COVALENT_UNAVAILABLE_MESSAGE in result.errors
    assert result.errors[0] == COVALENT_UNAVAILABLE_MESSAGE, (
        "the refusal that applies whatever else is misconfigured has to be the "
        f"first error read, got: {result.errors[0]!r}"
    )


def test_the_dry_run_still_passes_a_standard_config(monkeypatch, tmp_path) -> None:
    """The control: this dry run has to be able to not carry the refusal."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    clear_paths_cache()
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    _seed_pdb(tmp_path)
    config = _covalent_config()
    config["docking_params"]["docking_mode"] = "standard"

    result = validate_pipeline_config(config, download_missing_pdb=False)

    assert COVALENT_UNAVAILABLE_MESSAGE not in result.errors
    assert not any("covalent" in err.lower() for err in result.errors), (
        f"a standard run was told something about covalent docking: {result.errors}"
    )


# --------------------------------------------------------------------------
# the run itself, and the two UIs
# --------------------------------------------------------------------------


def test_the_run_consults_the_same_function_as_the_dry_run() -> None:
    """Both call sites, by symbol, so neither can keep its own copy of the rule.

    ``git grep -n '\\bcovalent_unavailable_reason\\b'`` is the check this pins.
    A second spelling of the refusal is how the dry run and the run came to
    disagree about the warhead in the first place (row 2.09 of the tier test).
    """
    for module in ("orchestrator", "dry_run"):
        source = _read(f"src/docking_pro/pipeline/{module}.py")
        assert "covalent_unavailable_reason" in source, (
            f"{module}.py no longer consults covalent_unavailable_reason"
        )
    orchestrator = _read("src/docking_pro/pipeline/orchestrator.py")
    assert "raise ValueError(covalent_unavailable_reason(docking_mode))" in orchestrator
    # Ahead of the tier gate: an Academic lab must not be told to buy Pro for a
    # mode that would refuse the moment they had it.
    assert 'tier_manager.require_pro("Covalent docking")' not in orchestrator, (
        "the Pro upsell for covalent docking is back in front of the refusal"
    )


def _ts_string_literal(source: str, name: str) -> str:
    """The value of a ``export const NAME = "a" + "b";`` declaration, joined."""
    match = re.search(rf"export const {name} =(.*?);\n", source, re.S)
    assert match, f"{name} is not declared"
    parts = re.findall(r'"((?:[^"\\]|\\.)*)"', match.group(1))
    assert parts, f"{name} has no string parts"
    return "".join(parts)


def test_the_web_ui_says_the_same_sentence_as_the_server() -> None:
    """Character for character: two wordings of one refusal is one wrong wording."""
    web = _ts_string_literal(_read("web/src/runConfig.ts"), "COVALENT_UNAVAILABLE_MESSAGE")
    assert web == COVALENT_UNAVAILABLE_MESSAGE, (
        "web/src/runConfig.ts and covalent_engine.py no longer agree:\n"
        f"  web:    {web!r}\n  server: {COVALENT_UNAVAILABLE_MESSAGE!r}"
    )


def test_the_run_page_refuses_before_submitting_and_says_so_on_the_control() -> None:
    """Shown next to the mode, and refused on submit: the dry run can be skipped.

    ``run_validation: false`` posts a job without a dry run, which is how row
    2.09 of the tier test reached the engine at all.
    """
    page = _read("web/src/pages/RunPage.tsx")
    assert "COVALENT_UNAVAILABLE_MESSAGE" in page
    assert 'const covalentSelected = runForms.docking.docking_mode === "covalent";' in page
    assert "if (covalentSelected) {\n      setError(COVALENT_UNAVAILABLE_MESSAGE);" in page, (
        "the Run page no longer refuses a covalent submit"
    )
    assert '<option value="covalent">Covalent (not in this build)</option>' in page


def test_the_streamlit_ui_says_it_too() -> None:
    app = _read("src/docking_pro/ui/app.py")
    assert "st.error(COVALENT_UNAVAILABLE_MESSAGE)" in app
    assert "Covalent mode uses Meeko tethered prep + Vina flexres." not in app, (
        "the old copy promising a working flexres protocol is back"
    )


def test_neither_tier_table_promises_covalent_docking_any_more() -> None:
    """A table that sells what the code refuses is the defect this closes."""
    from docking_pro.shared.upgrade import TIER_COMPARISON_ROWS

    row = next(r for r in TIER_COMPARISON_ROWS if r[0] == "Covalent docking")
    assert row[1:4] == ("\u2014", "\u2014", "\u2014"), (
        f"the in-app table still offers covalent docking: {row!r}"
    )
    doc = _read("docs/TIER_COMPARISON.md")
    assert "| Covalent docking | \u2014 | \u2014 (not in this build) | \u2014 (not in this build) |" in doc
    assert "Standard, covalent" not in doc, (
        "the docking-modes row still lists covalent as a mode a tier runs"
    )
