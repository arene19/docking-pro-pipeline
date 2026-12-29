"""The medchem pack's methods block must not describe a run that never happened.

Same class of defect as the manuscript methods paragraph, in a different file:
``build_medchem_methods_block`` took the engine, the search settings and the
docking mode straight from the live config, so a Pro install with covalent
docking configured and **zero runs** produced "Molecular docking was performed
with AutoDock Vina ... Docking mode: covalent." in a deck handed to medicinal
chemists and investors.

Reproduced before fixing, on an install with an empty ``runs/`` directory.
"""

from __future__ import annotations

import json

import yaml

from docking_pro.export.medchem_pack import build_medchem_methods_block

# Pinned as a literal, not imported, so this module still collects against a tree
# where ``NO_RUN_PREFIX`` does not exist yet and every test here can be shown
# failing rather than erroring on import.
NO_RUN_PREFIX_LITERAL = (
    "No run manifest was found, so nothing below describes a run that happened: no "
    "compounds have been docked, no ligands or receptors have been prepared, and no "
    "interactions have been profiled. The settings listed are the ones currently "
    "configured."
)

PAST_TENSE_RUN_CLAIMS = (
    "Molecular docking was performed",
    "Search exhaustiveness was set",
    "were docked",
    "Covalent docking restraints were applied",
)


def _isolate(monkeypatch, tmp_path, station: str) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", station)
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station(station)


def _no_run(monkeypatch) -> None:
    monkeypatch.setattr(
        "docking_pro.export.methods_export.latest_run_id",
        lambda: None,
    )


COVALENT_CONFIG = {
    "ligands": {"covalent_warhead": {"smiles": "C=CC(=O)N"}},
    "receptors": {"KRAS_G12C": {"active": True}},
    "docking_params": {
        "scoring_engine": "vina",
        "docking_mode": "covalent",
        "exhaustiveness": 16,
        "num_modes": 9,
    },
    "workflow": {"physiological_protonation": True},
}


def test_no_run_medchem_block_opens_by_saying_no_run_happened(monkeypatch, tmp_path) -> None:
    _isolate(monkeypatch, tmp_path, "MedchemNoRun1")
    _no_run(monkeypatch)

    text = build_medchem_methods_block(COVALENT_CONFIG, target_names=["KRAS_G12C"])

    assert text.startswith(NO_RUN_PREFIX_LITERAL)


def test_no_run_medchem_block_makes_no_past_tense_run_claim(monkeypatch, tmp_path) -> None:
    _isolate(monkeypatch, tmp_path, "MedchemNoRun2")
    _no_run(monkeypatch)

    text = build_medchem_methods_block(COVALENT_CONFIG, target_names=["KRAS_G12C"])

    for claim in PAST_TENSE_RUN_CLAIMS:
        assert claim not in text, f"no-run block still claims: {claim!r}"


def test_no_run_medchem_block_does_not_report_a_covalent_run(monkeypatch, tmp_path) -> None:
    """The exact deck sentence: covalent configured, nothing docked."""
    _isolate(monkeypatch, tmp_path, "MedchemNoRun3")
    _no_run(monkeypatch)

    text = build_medchem_methods_block(COVALENT_CONFIG, target_names=["KRAS_G12C"])

    assert "Configured docking mode: covalent." in text
    assert "Docking mode: covalent" not in text.replace("Configured docking mode: covalent", "")


def test_no_run_medchem_block_names_the_engine_as_configured(monkeypatch, tmp_path) -> None:
    _isolate(monkeypatch, tmp_path, "MedchemNoRun4")
    _no_run(monkeypatch)

    text = build_medchem_methods_block(COVALENT_CONFIG, target_names=["KRAS_G12C"])

    assert "Configured scoring engine: AutoDock Vina." in text
    assert "Configured search settings: exhaustiveness 16" in text


def test_no_run_grid_box_fallback_does_not_invent_a_run(monkeypatch, tmp_path) -> None:
    """``not recorded in this run's config`` presumes a run; there is none."""
    _isolate(monkeypatch, tmp_path, "MedchemNoRun5")
    _no_run(monkeypatch)

    text = build_medchem_methods_block(COVALENT_CONFIG, target_names=["KRAS_G12C"])

    assert "this run's config" not in text
    assert "Grid box: none configured for these targets" in text


def test_no_run_block_keeps_the_gnina_cnn_distinction(monkeypatch, tmp_path) -> None:
    """The configured voice must not lose what the run voice distinguishes."""
    _isolate(monkeypatch, tmp_path, "MedchemNoRun6")
    _no_run(monkeypatch)
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")

    config = dict(COVALENT_CONFIG)
    config["docking_params"] = {
        "scoring_engine": "gnina",
        "cnn_scoring": "none",
        "exhaustiveness": 8,
    }
    text = build_medchem_methods_block(config, target_names=["KRAS_G12C"])

    assert "GNINA with CNN scoring disabled" in text
    assert "would be" in text  # conditional, because no poses exist to have been scored


def test_no_run_block_still_carries_the_score_disclaimer(monkeypatch, tmp_path) -> None:
    _isolate(monkeypatch, tmp_path, "MedchemNoRun7")
    _no_run(monkeypatch)

    text = build_medchem_methods_block(COVALENT_CONFIG, target_names=["KRAS_G12C"])

    assert "communication aid" in text.lower()
    assert "approximate ranking proxies" in text


def test_no_run_block_still_reports_redock_validation_that_did_happen(
    monkeypatch, tmp_path
) -> None:
    """Receptor redocking is evidence, and it is not evidence of a docking run.

    The sidecar is written by receptor validation, which runs independently of
    any screening run, so a record in it describes work that genuinely happened
    and must survive into the no-run block. Suppressing it would be the opposite
    error to the one this file fixes: going silent about something real.
    """
    _isolate(monkeypatch, tmp_path, "MedchemNoRunRedock")
    _no_run(monkeypatch)

    results = tmp_path / "workspaces" / "MedchemNoRunRedock" / "results"
    results.mkdir(parents=True, exist_ok=True)
    (results / "redocking_validation.json").write_text(
        '{"KRAS_G12C": {"target_name": "KRAS_G12C", "status": "pass", '
        '"rmsd_angstrom": 1.25}}',
        encoding="utf-8",
    )

    text = build_medchem_methods_block(COVALENT_CONFIG, target_names=["KRAS_G12C"])

    assert "Redock RMSD (KRAS_G12C): 1.25 A (pass)" in text
    assert text.startswith(NO_RUN_PREFIX_LITERAL)


def test_a_real_run_still_reads_in_the_past_tense(monkeypatch, tmp_path) -> None:
    """The fix must not strip the past tense from a run that did happen."""
    _isolate(monkeypatch, tmp_path, "MedchemRan")

    run_dir = tmp_path / "workspaces" / "MedchemRan" / "runs" / "run_medchem_ran"
    run_dir.mkdir(parents=True)
    manifest = {
        "run_id": "run_medchem_ran",
        "inputs": {
            "active_ligands": ["covalent_warhead"],
            "active_receptors": ["KRAS_G12C"],
            "docking_params": {
                "scoring_engine": "vina",
                "docking_mode": "covalent",
                "exhaustiveness": 16,
                "num_modes": 9,
            },
        },
        "workflow": {"plip_profiled": False},
        # The run's own record of which engine produced the rows (A3/F2). The
        # past-tense engine sentence is earned by this, not by the request plus
        # whatever licence is installed when the pack is built; a manifest
        # without it is reported as unrecorded, which is what every run merged
        # before that change gets.
        "outputs": {"scoring_engines_used": ["vina"]},
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (run_dir / "config_snapshot.yaml").write_text(
        yaml.safe_dump({"receptors": {"KRAS_G12C": {"active": True}}}),
        encoding="utf-8",
    )

    text = build_medchem_methods_block(
        COVALENT_CONFIG, run_id="run_medchem_ran", target_names=["KRAS_G12C"]
    )

    assert NO_RUN_PREFIX_LITERAL not in text
    assert "Molecular docking was performed with AutoDock Vina" in text
    assert "Docking mode: covalent" in text
    assert "Configured docking mode" not in text


def test_a_real_run_keeps_the_run_wording_on_the_grid_box_fallback(monkeypatch, tmp_path) -> None:
    _isolate(monkeypatch, tmp_path, "MedchemRanBox")

    run_dir = tmp_path / "workspaces" / "MedchemRanBox" / "runs" / "run_box"
    run_dir.mkdir(parents=True)
    (run_dir / "manifest.json").write_text(
        json.dumps(
            {
                "run_id": "run_box",
                "inputs": {
                    "active_receptors": ["KRAS_G12C"],
                    "docking_params": {"scoring_engine": "vina"},
                },
            }
        ),
        encoding="utf-8",
    )
    (run_dir / "config_snapshot.yaml").write_text(
        yaml.safe_dump({"receptors": {"KRAS_G12C": {"active": True}}}),
        encoding="utf-8",
    )

    text = build_medchem_methods_block(
        COVALENT_CONFIG, run_id="run_box", target_names=["KRAS_G12C"]
    )

    assert "Grid box: not recorded in this run's config" in text
    assert "none configured for these targets" not in text


def test_the_pinned_prefix_matches_the_module_constant() -> None:
    """Keeps the literal above honest if the real constant is ever reworded."""
    from docking_pro.export.methods_export import NO_RUN_PREFIX

    assert NO_RUN_PREFIX == NO_RUN_PREFIX_LITERAL


def test_the_configured_search_sentence_is_shared_not_duplicated(monkeypatch, tmp_path) -> None:
    """Both no-run paragraphs must describe one configuration in one voice."""
    _isolate(monkeypatch, tmp_path, "MedchemShared")
    _no_run(monkeypatch)

    from docking_pro.export.methods_export import _configured_search_sentence

    dock_params = {"exhaustiveness": 16, "num_modes": 9}
    sentence = _configured_search_sentence(dock_params)

    assert sentence == (
        "Configured search settings: exhaustiveness 16, up to 9 poses retained per ligand."
    )

    config = dict(COVALENT_CONFIG)
    config["docking_params"] = {"scoring_engine": "vina", **dock_params}
    assert sentence in build_medchem_methods_block(config, target_names=["KRAS_G12C"])


def test_an_empty_search_configuration_adds_no_sentence(monkeypatch, tmp_path) -> None:
    _isolate(monkeypatch, tmp_path, "MedchemNoSearch")
    _no_run(monkeypatch)

    config = dict(COVALENT_CONFIG)
    config["docking_params"] = {"scoring_engine": "vina"}
    text = build_medchem_methods_block(config, target_names=["KRAS_G12C"])

    assert "Configured search settings" not in text
    assert text.startswith(NO_RUN_PREFIX_LITERAL)
