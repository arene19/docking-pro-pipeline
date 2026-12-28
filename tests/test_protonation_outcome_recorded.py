"""Ligand protonation must be reported from what the run did, not from the switch.

``chemistry.protonation.expand_ligands_with_protonation`` catches every
per-ligand failure, emits a run warning and hands the **input SMILES** back.
With ``dimorphite-dl`` absent -- which is every non-Docker install that did not
get the pin, and this repository's own Windows dev box -- that is every ligand
in the library: the run docks the neutral species of every ionisable compound.

Nothing recorded it. ``manifest.ligand_prep.policy.protonation`` mirrored
``workflow.physiological_protonation`` (the request) and
``policy.protonation_engine`` read ``"dimorphite-dl"`` from the same flag, so the
methods paragraph -- the one this product exists to have pasted into a
manuscript -- asserted "Ligands were protonated at pH 7.4." beside a manifest
whose own warnings said protonation had been skipped for each ligand.

The skip is invisible in the ligand list by construction: a skipped ligand comes
back under its own name with its own SMILES, byte-identical to a successful run
that found one dominant state. So these tests pin the two halves that make the
claim checkable at all -- the run reporting what it skipped, and the paragraph
keying off that record.

Same class as PR #142 (the PLIP clause), PR #112 (the tautomer clause), D1 (the
engine label) and D7 (the pharmacophore filter), all in this same paragraph.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml


# --------------------------------------------------------------------------
# 1. the producer: the expansion reports what it skipped
# --------------------------------------------------------------------------


def test_expansion_reports_every_ligand_it_skipped(monkeypatch) -> None:
    """dimorphite-dl missing: the library comes back untouched AND is reported."""
    from docking_pro.chemistry import protonation

    def _no_dimorphite(*_args, **_kwargs):
        raise ImportError("dimorphite-dl is not installed.")

    monkeypatch.setattr(protonation, "apply_dimorphite", _no_dimorphite)
    monkeypatch.setattr(protonation, "_emit_run_warning", lambda _m: None)

    ligands = {"aspirin": "CC(=O)Oc1ccccc1C(=O)O", "ibuprofen": "CC(C)Cc1ccc(cc1)C(C)C(=O)O"}
    expanded, skipped = protonation.expand_ligands_with_protonation_detailed(
        ligands, pH=7.4, max_states=2
    )

    assert expanded == ligands, (
        "a skipped ligand is handed back unchanged, so the expanded dict alone "
        "cannot evidence that protonation ran"
    )
    assert sorted(skipped) == ["aspirin", "ibuprofen"], (
        "every ligand whose protonation was skipped must be named; this list is "
        "the only record the run can make of it"
    )


def test_expansion_reports_an_empty_skip_list_when_it_worked(monkeypatch) -> None:
    """The reverse: a working engine must not report phantom skips."""
    from docking_pro.chemistry import protonation

    monkeypatch.setattr(
        protonation, "apply_dimorphite", lambda smiles, **_kw: [f"{smiles}.[Na+]"]
    )
    monkeypatch.setattr(protonation, "_emit_run_warning", lambda _m: None)

    expanded, skipped = protonation.expand_ligands_with_protonation_detailed(
        {"aspirin": "CC(=O)Oc1ccccc1C(=O)O"}, pH=7.4, max_states=2
    )
    assert skipped == []
    assert expanded == {"aspirin": "CC(=O)Oc1ccccc1C(=O)O.[Na+]"}


def test_the_undetailed_wrapper_still_works_for_preview_callers() -> None:
    """``dry_run`` previews the expansion and wants no skip list; keep it working."""
    from docking_pro.chemistry.protonation import expand_ligands_with_protonation

    out = expand_ligands_with_protonation({}, pH=7.4, max_states=2)
    assert out == {}


# --------------------------------------------------------------------------
# 2. the manifest: the run records the outcome beside the request
# --------------------------------------------------------------------------


def test_summary_records_a_run_that_protonated_nothing() -> None:
    from docking_pro.pipeline.orchestrator import _build_ligand_prep_summary
    from docking_pro.pipeline.prep_policy import LigandPrepPolicy

    policy = LigandPrepPolicy.from_config(
        workflow={"physiological_protonation": True, "physiological_ph": 7.4}
    )
    summary = _build_ligand_prep_summary(
        policy=policy,
        docked_ligands={"aspirin": "CC(=O)Oc1ccccc1C(=O)O"},
        parent_smiles={"aspirin": "CC(=O)Oc1ccccc1C(=O)O"},
        stereo_base_map={},
        tautomer_base_map={},
        embed_records={},
        pdbqt_dir=Path("."),
        protonation_requested=True,
        protonation_skipped=["aspirin"],
    )

    assert summary["policy"]["protonation"] is True, "the request is still recorded"
    record = summary["protonation"]
    assert record["requested"] is True
    assert record["applied"] is False, "nothing was protonated, so nothing is claimed"
    assert record["engine"] is None, (
        "naming dimorphite-dl for a run it never touched is the defect; the "
        "engine key must be empty when nothing was protonated"
    )
    assert record["skipped"] == ["aspirin"]
    assert record["n_skipped"] == 1 and record["n_inputs"] == 1


def test_summary_records_a_run_that_did_protonate() -> None:
    from docking_pro.pipeline.orchestrator import _build_ligand_prep_summary
    from docking_pro.pipeline.prep_policy import LigandPrepPolicy

    policy = LigandPrepPolicy.from_config(
        workflow={"physiological_protonation": True, "physiological_ph": 7.4}
    )
    summary = _build_ligand_prep_summary(
        policy=policy,
        docked_ligands={"aspirin_prot_1": "CC(=O)Oc1ccccc1C(=O)[O-]"},
        parent_smiles={"aspirin": "CC(=O)Oc1ccccc1C(=O)O"},
        stereo_base_map={},
        tautomer_base_map={},
        embed_records={},
        pdbqt_dir=Path("."),
        protonation_requested=True,
        protonation_skipped=[],
    )
    record = summary["protonation"]
    assert record["applied"] is True
    assert record["engine"] == "dimorphite-dl"
    assert record["n_skipped"] == 0


# --------------------------------------------------------------------------
# 3. the paragraph: the claim follows the record
# --------------------------------------------------------------------------

#: The sentence the old clause emitted from the config switch alone. Spelled out
#: rather than imported, because the point of the check is the delivered text.
PROTONATION_CLAIM = "ligands were protonated at ph 7.4"


@pytest.fixture()
def station(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_STATION", raising=False)
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    set_active_station(None)
    get_project_root.cache_clear()
    clear_paths_cache()
    run_dir = tmp_path / "runs" / "run_protonation"
    run_dir.mkdir(parents=True)
    yield run_dir
    set_active_station(None)
    get_project_root.cache_clear()
    clear_paths_cache()


def write_run(run_dir: Path, *, protonation_block: dict | None, warnings: list[str]) -> None:
    """A finished run. ``config_snapshot.yaml`` holds the request, which nothing
    corrects afterwards; ``manifest.ligand_prep`` holds what the run did. A
    fixture writing one value into both could not tell the two readings apart,
    and so could not fail."""
    ligand_prep: dict = {
        "policy": {
            "ph": 7.4,
            # The request, mirrored from the config exactly as prep_policy does.
            "protonation": True,
            "protonation_engine": "dimorphite-dl",
            "tautomers": False,
            "tautomers_requested": False,
        }
    }
    if protonation_block is not None:
        ligand_prep["protonation"] = protonation_block
    (run_dir / "manifest.json").write_text(
        json.dumps(
            {
                "run_id": run_dir.name,
                "status": "completed",
                "inputs": {
                    "active_ligands": ["aspirin"],
                    "active_receptors": ["TARGET_1"],
                    "docking_params": {"scoring_engine": "vina"},
                },
                "warnings": warnings,
                "workflow": {"plip_profiled": False, "plip_requested": False},
                "ligand_prep": ligand_prep,
            }
        ),
        encoding="utf-8",
    )
    (run_dir / "config_snapshot.yaml").write_text(
        yaml.safe_dump(
            {
                "receptors": {"TARGET_1": {"active": True}},
                "workflow": {"physiological_protonation": True, "physiological_ph": 7.4},
            }
        ),
        encoding="utf-8",
    )


def test_paragraph_does_not_claim_a_protonation_the_run_skipped(station) -> None:
    """The original defect, end to end."""
    from docking_pro.export.methods_export import build_methods_paragraph

    write_run(
        station,
        protonation_block={
            "requested": True,
            "applied": False,
            "engine": None,
            "n_inputs": 1,
            "n_skipped": 1,
            "skipped": ["aspirin"],
        },
        warnings=[
            "Physiological protonation skipped for aspirin: dimorphite-dl is not installed."
        ],
    )
    text = build_methods_paragraph(run_id=station.name)

    assert PROTONATION_CLAIM not in text.lower(), (
        "the methods paragraph claims ligands were protonated at pH 7.4 for a run "
        "whose own warnings say protonation was skipped for every ligand. The "
        "paragraph is built to be pasted into a manuscript, and the neutral and "
        "pH-7.4 species of an ionisable compound dock differently, so the scores "
        "are for molecules other than the ones the methods section names.\n"
        f"paragraph: {text.splitlines()[0]}"
    )
    assert "did not run" in text.lower() and "as supplied" in text.lower(), (
        "going silent is not enough: a reader must be told the compounds were "
        "docked as supplied.\n"
        f"paragraph: {text.splitlines()[0]}"
    )


def test_paragraph_still_claims_a_protonation_that_ran(station) -> None:
    from docking_pro.export.methods_export import build_methods_paragraph

    write_run(
        station,
        protonation_block={
            "requested": True,
            "applied": True,
            "engine": "dimorphite-dl",
            "n_inputs": 1,
            "n_skipped": 0,
            "skipped": [],
        },
        warnings=[],
    )
    text = build_methods_paragraph(run_id=station.name)
    assert PROTONATION_CLAIM in text.lower()
    assert "did not run" not in text.lower()


def test_paragraph_names_the_count_on_a_partial_protonation(station) -> None:
    """"Ligands were protonated" over a run that skipped a third of them is the
    same false claim in smaller print."""
    from docking_pro.export.methods_export import build_methods_paragraph

    write_run(
        station,
        protonation_block={
            "requested": True,
            "applied": True,
            "engine": "dimorphite-dl",
            "n_inputs": 9,
            "n_skipped": 3,
            "skipped": ["a", "b", "c"],
        },
        warnings=["Physiological protonation skipped for a: ..."],
    )
    text = build_methods_paragraph(run_id=station.name)
    assert "3 of 9 compound(s)" in text, f"paragraph: {text.splitlines()[0]}"
    assert "as supplied" in text.lower()


def test_paragraph_says_unrecorded_for_a_manifest_without_the_record(station) -> None:
    """A run from before this record exists must not be read either way: it may
    well have protonated, and ``false`` would be as wrong as ``true``."""
    from docking_pro.export.methods_export import build_methods_paragraph

    write_run(station, protonation_block=None, warnings=[])
    text = build_methods_paragraph(run_id=station.name)
    assert PROTONATION_CLAIM not in text.lower()
    assert "was not\nrecorded" in text or "was not recorded" in text, (
        f"paragraph: {text.splitlines()[0]}"
    )


def test_the_outcome_arguments_are_required_not_defaulted() -> None:
    """The outcome must not be omittable.

    Two tests already on main called ``_build_ligand_prep_summary`` without the
    outcome and broke with a TypeError when it was added. The cheap repair is a
    default, and it is the wrong one: this function builds the manifest's
    ``ligand_prep`` block, and the manifest is the record of what the run DID.
    An optional outcome is an outcome that can go missing, and a caller that
    says nothing would be recorded as having run no protonation -- a positive
    claim assembled from an absent argument, which is the defect this whole
    change exists to remove.

    Required is loud: a caller that has not decided gets a TypeError at the
    call, not a wrong sentence in a manuscript. This test exists so that a
    future TypeError is not silenced by adding ``= False`` here.
    """
    import inspect

    from docking_pro.pipeline.orchestrator import _build_ligand_prep_summary

    params = inspect.signature(_build_ligand_prep_summary).parameters
    for name in ("protonation_requested", "protonation_skipped"):
        assert name in params, f"{name} is gone from the signature"
        assert params[name].default is inspect.Parameter.empty, (
            f"{name} has acquired a default. If an older call site is failing, "
            "pass the outcome it actually had -- do not let it be omitted."
        )
        assert params[name].kind is inspect.Parameter.KEYWORD_ONLY, name
