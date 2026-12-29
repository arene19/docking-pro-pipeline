"""Tests for methods export with GNINA settings."""

from __future__ import annotations

import json

import yaml

from docking_pro.export.limitations import LIMITATIONS_BULLETS
from docking_pro.export.methods_export import build_methods_paragraph


def test_methods_paragraph_mentions_gnina_when_configured(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setattr(
        "docking_pro.export.methods_export.latest_run_id",
        lambda: None,
    )
    text = build_methods_paragraph(
        {
            "ligands": {"a": {"smiles": "CCO"}},
            "receptors": {"T1": {"active": True}},
            "docking_params": {
                "scoring_engine": "gnina",
                "cnn_scoring": "rescore",
                "exhaustiveness": 16,
                "num_modes": 9,
                "energy_range": 3.0,
                "min_rmsd": 1.0,
            },
        }
    )
    assert "GNINA" in text
    assert "rescore" in text


def test_methods_paragraph_includes_random_seed(monkeypatch) -> None:
    monkeypatch.setattr(
        "docking_pro.export.methods_export.latest_run_id",
        lambda: None,
    )
    text = build_methods_paragraph(
        {
            "ligands": {"a": {"smiles": "CCO"}},
            "receptors": {"T1": {"active": True}},
            "docking_params": {
                "random_seed": 123,
                "exhaustiveness": 8,
                "num_modes": 5,
                "energy_range": 3.0,
                "min_rmsd": 1.0,
            },
        }
    )
    assert "random seed 123" in text


def test_methods_paragraph_hides_gnina_text_when_tier_disallows(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_FORCE_DOWNGRADE", "1")
    monkeypatch.setattr(
        "docking_pro.export.methods_export.latest_run_id",
        lambda: None,
    )
    text = build_methods_paragraph(
        {
            "ligands": {"a": {"smiles": "CCO"}},
            "receptors": {"T1": {"active": True}},
            "docking_params": {"scoring_engine": "gnina", "cnn_scoring": "rescore"},
        }
    )
    methods_only = text.split("Scientific limitations")[0]
    assert "Molecular docking used GNINA" not in methods_only
    assert "AutoDock Vina" in methods_only


def test_methods_paragraph_prefers_manifest_over_live_config(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "MethodsManifest")
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("MethodsManifest")

    station_root = tmp_path / "workspaces" / "MethodsManifest"
    run_dir = station_root / "runs" / "run_manifest_test"
    run_dir.mkdir(parents=True)
    manifest = {
        "run_id": "run_manifest_test",
        "inputs": {
            "active_ligands": ["warfarin_S"],
            "active_receptors": ["VKORC1_Human"],
            "docking_params": {
                "scoring_engine": "vina",
                "exhaustiveness": 32,
                "num_modes": 3,
                "random_seed": 99,
            },
        },
        "random_seed": 99,
        # The run's own record that PLIP ran. Before this key the clause read
        # ``run_enable_plip`` out of the snapshot below -- the config the run was
        # *given* -- so an Academic run that profiled nothing still claimed PLIP.
        "workflow": {"plip_profiled": True},
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (run_dir / "config_snapshot.yaml").write_text(
        yaml.safe_dump(
            {
                "receptors": {"VKORC1_Human": {"active": True, "native_ligand_resname": "SWF"}},
                "workflow": {"physiological_protonation": True, "run_enable_plip": True},
            }
        ),
        encoding="utf-8",
    )

    live_config = {
        "ligands": {"aspirin": {"smiles": "CC"}},
        "receptors": {"OtherTarget": {"active": True}},
        "docking_params": {
            "scoring_engine": "gnina",
            "cnn_scoring": "rescore",
            "exhaustiveness": 8,
            "random_seed": 1,
        },
    }
    text = build_methods_paragraph(live_config, run_id="run_manifest_test")

    assert "Run run_manifest_test:" in text
    assert "exhaustiveness was set to 32" in text
    assert "random seed 99" in text
    assert "VKORC1_Human" in text
    assert "Molecular docking used GNINA" not in text
    assert "aspirin" not in text
    # Earned by ``manifest.workflow.plip_profiled``, not by the snapshot's request.
    assert "Interaction profiling used PLIP." in text


def test_methods_paragraph_omits_invented_defaults_without_manifest(monkeypatch) -> None:
    monkeypatch.setattr(
        "docking_pro.export.methods_export.latest_run_id",
        lambda: None,
    )
    text = build_methods_paragraph(
        {
            "ligands": {"a": {"smiles": "CCO"}},
            "receptors": {"T1": {"active": True}},
            "docking_params": {"scoring_engine": "vina"},
        }
    )
    assert "exhaustiveness was set to 16" not in text
    assert "random seed 42" not in text
    assert "RDKit ETKDGv3" not in text


def test_methods_paragraph_includes_caveat_pointer_when_manifest_has_warnings(monkeypatch, tmp_path) -> None:
    """Batch 14: a customer reading the methods text 6 months later must be
    pointed at the run's warnings, not just silently miss them."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "MethodsCaveats")
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("MethodsCaveats")

    station_root = tmp_path / "workspaces" / "MethodsCaveats"
    run_dir = station_root / "runs" / "run_caveat_methods"
    run_dir.mkdir(parents=True)
    manifest = {
        "run_id": "run_caveat_methods",
        "inputs": {"active_ligands": ["lig1"], "active_receptors": ["TargetA"], "docking_params": {}},
        "warnings": ["Meeko fallback used for lig1", "Desalted lig2"],
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    text = build_methods_paragraph(run_id="run_caveat_methods")
    assert "See run caveats — 2 warnings recorded for this run" in text

    set_active_station(None)


def test_methods_paragraph_omits_caveat_pointer_when_no_warnings(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "MethodsCleanRun")
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("MethodsCleanRun")

    station_root = tmp_path / "workspaces" / "MethodsCleanRun"
    run_dir = station_root / "runs" / "run_clean_methods"
    run_dir.mkdir(parents=True)
    manifest = {
        "run_id": "run_clean_methods",
        "inputs": {"active_ligands": ["lig1"], "active_receptors": ["TargetA"], "docking_params": {}},
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    text = build_methods_paragraph(run_id="run_clean_methods")
    assert "See run caveats" not in text

    set_active_station(None)


def test_methods_paragraph_includes_limitations_block(monkeypatch) -> None:
    monkeypatch.setattr(
        "docking_pro.export.methods_export.latest_run_id",
        lambda: None,
    )
    text = build_methods_paragraph(
        {
            "ligands": {"a": {"smiles": "CCO"}},
            "receptors": {"T1": {"active": True}},
            "docking_params": {"scoring_engine": "vina", "exhaustiveness": 8},
        }
    )
    assert "Scientific limitations" in text
    snippet = " ".join(LIMITATIONS_BULLETS[0].split()[:6])
    assert snippet in text.replace("\n", " ")


# ---------------------------------------------------------------------------
# The PLIP clause: keyed to the run's record, never to the config request
#
# ``_plip_clause`` was the last clause in the paragraph still reading the config
# snapshot. ``effective_enable_plip`` returns False on a tier without
# ``Feature.PLIP``, so an Academic run whose own manifest warns "No interaction
# profile was generated" read "Interaction profiling used PLIP." in the text
# this project builds to be pasted into a paper.
# ---------------------------------------------------------------------------

PLIP_CLAIM = "Interaction profiling used PLIP."
PLIP_DID_NOT_RUN = "PLIP interaction profiling was requested but did not run"
PLIP_UNRECORDED = "PLIP interaction profiling was configured; whether it ran was not recorded"


def _plip_run(monkeypatch, tmp_path, station: str, *, requested: bool, recorded) -> str:
    """Build the methods text for a run with a given PLIP request/record pair.

    ``recorded`` is what ``manifest.workflow`` holds: ``True``/``False`` for a
    run that recorded the outcome, or ``None`` for a manifest that predates the
    key (every run merged before this change).
    """
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", station)
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station(station)

    run_dir = tmp_path / "workspaces" / station / "runs" / f"run_{station}"
    run_dir.mkdir(parents=True)
    workflow_meta: dict[str, object] = {"post_dock_hbond_enforced": False}
    if recorded is not None:
        workflow_meta["plip_profiled"] = recorded
    (run_dir / "manifest.json").write_text(
        json.dumps(
            {
                "run_id": f"run_{station}",
                "status": "completed",
                "inputs": {
                    "active_ligands": ["lig1"],
                    "active_receptors": ["CA2_Human"],
                    "docking_params": {"scoring_engine": "vina", "exhaustiveness": 16},
                },
                "workflow": workflow_meta,
            }
        ),
        encoding="utf-8",
    )
    (run_dir / "config_snapshot.yaml").write_text(
        yaml.safe_dump(
            {
                "receptors": {"CA2_Human": {"active": True}},
                "workflow": {"run_enable_plip": requested},
            }
        ),
        encoding="utf-8",
    )
    text = build_methods_paragraph(None, run_id=f"run_{station}")
    set_active_station(None)
    return text


def test_plip_claimed_only_when_the_run_recorded_it(monkeypatch, tmp_path) -> None:
    text = _plip_run(monkeypatch, tmp_path, "PlipRan", requested=True, recorded=True)
    assert PLIP_CLAIM in text
    assert PLIP_DID_NOT_RUN not in text
    assert PLIP_UNRECORDED not in text


def test_plip_requested_but_gated_says_so_instead_of_claiming_it(monkeypatch, tmp_path) -> None:
    """The Academic case: requested, refused by the tier gate, nothing profiled."""
    text = _plip_run(monkeypatch, tmp_path, "PlipGated", requested=True, recorded=False)
    assert PLIP_CLAIM not in text
    assert PLIP_DID_NOT_RUN in text
    assert "no protein-ligand contacts were profiled for this run" in text


def test_plip_unrecorded_is_reported_as_unrecorded(monkeypatch, tmp_path) -> None:
    """A manifest predating ``plip_profiled`` claims nothing either way."""
    text = _plip_run(monkeypatch, tmp_path, "PlipOld", requested=True, recorded=None)
    assert PLIP_CLAIM not in text
    assert PLIP_UNRECORDED in text


def test_plip_not_requested_makes_no_plip_statement(monkeypatch, tmp_path) -> None:
    text = _plip_run(monkeypatch, tmp_path, "PlipOff", requested=False, recorded=False)
    assert "PLIP" not in text.split("Size-normalised ranking metrics")[0]


def test_plip_recorded_true_outranks_a_snapshot_that_never_asked(monkeypatch, tmp_path) -> None:
    """Post-dock H-bond enforcement enables PLIP implicitly (``orchestrator``),
    so a run can profile without ``run_enable_plip`` in its snapshot. The record
    is what the clause follows."""
    text = _plip_run(monkeypatch, tmp_path, "PlipImplicit", requested=False, recorded=True)
    assert PLIP_CLAIM in text


# ---------------------------------------------------------------------------
# A context with no run must not describe one
#
# ``_context_from_config`` blanked ``hbond_enforced`` and the tautomer keys but
# left the ligand count, the receptor list, the covalent test, receptor
# protonation and PLIP on the config, so a Pro install with
# ``docking_mode: covalent`` and ZERO runs produced "1 compound(s) were docked
# against KRAS_G12C. Covalent docking restraints were applied."
# ---------------------------------------------------------------------------

_NO_RUN_CONFIG = {
    "ligands": {"covalent_warhead": {"smiles": "C=CC(=O)N"}},
    "receptors": {"KRAS_G12C": {"active": True}},
    "docking_params": {
        "scoring_engine": "vina",
        "docking_mode": "covalent",
        "exhaustiveness": 16,
    },
    "workflow": {
        "physiological_protonation": True,
        "run_enable_plip": True,
        "tautomer_enum": True,
        "required_hbond_residues": ["LYS16"],
    },
}


def _no_run_methods(monkeypatch) -> str:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setattr(
        "docking_pro.export.methods_export.latest_run_id",
        lambda: None,
    )
    return build_methods_paragraph(_NO_RUN_CONFIG).split("Size-normalised ranking metrics")[0]


def test_no_run_context_claims_nothing_in_the_past_tense(monkeypatch) -> None:
    methods = _no_run_methods(monkeypatch)
    for claim in (
        "compound(s) were docked against",
        "covalent docking restraints were applied",
        "ligands were protonated at pH",
        "Ligands were protonated at pH",
        "Receptor structures were prepared with protonation",
        # The sentence that replaced it (A3/F1) is a run claim too, and the
        # configured voice must not reach for it either.
        "Receptor hydrogens were added with",
        "Interaction profiling used PLIP.",
        "Molecular docking was performed",
        "Search exhaustiveness was set to",
    ):
        assert claim not in methods, claim


#: Pinned here as a literal, not imported, so this module still collects against
#: a tree without the constant -- which is how the before/after run is shown.
NO_RUN_FIRST_SENTENCE = (
    "No run manifest was found, so nothing below describes a run that happened: no "
    "compounds have been docked, no ligands or receptors have been prepared, and no "
    "interactions have been profiled."
)


def test_no_run_context_says_so_in_its_first_sentence(monkeypatch) -> None:
    methods = _no_run_methods(monkeypatch)
    assert methods.startswith(NO_RUN_FIRST_SENTENCE)
    from docking_pro.export.methods_export import NO_RUN_PREFIX

    assert NO_RUN_PREFIX.startswith(NO_RUN_FIRST_SENTENCE)


def test_no_run_context_still_reports_the_configured_settings(monkeypatch) -> None:
    """Honest, not silent: the settings are named as settings."""
    methods = _no_run_methods(monkeypatch)
    assert "Configured scoring engine: AutoDock Vina." in methods
    assert "Configured search settings: exhaustiveness 16." in methods
    assert "Configured targets: KRAS_G12C." in methods
    assert "1 compound(s) are configured as ligands; none has been docked." in methods
    assert "covalent docking mode" in methods
    assert "protonation at pH 7.4" in methods
    assert "tautomer enumeration" in methods
    assert "required hydrogen-bond residues" in methods
    assert "Configured interaction profiling: PLIP." in methods


def test_no_run_context_keeps_the_gnina_tier_gate(monkeypatch) -> None:
    """A GNINA request an unlicensed tier would refuse reads as Vina here too."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_FORCE_DOWNGRADE", "1")
    monkeypatch.setattr(
        "docking_pro.export.methods_export.latest_run_id",
        lambda: None,
    )
    methods = build_methods_paragraph(
        {
            "ligands": {"a": {"smiles": "CCO"}},
            "receptors": {"T1": {"active": True}},
            "docking_params": {"scoring_engine": "gnina", "cnn_scoring": "rescore"},
        }
    ).split("Size-normalised ranking metrics")[0]
    assert "GNINA" not in methods
    assert "Configured scoring engine: AutoDock Vina." in methods


def test_no_run_context_names_the_configured_box_policy(monkeypatch) -> None:
    """The run path reports the co-crystal box; the configured voice must too."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setattr(
        "docking_pro.export.methods_export.latest_run_id",
        lambda: None,
    )
    methods = build_methods_paragraph(
        {
            "ligands": {"a": {"smiles": "CCO"}},
            "receptors": {"T1": {"active": True, "native_ligand_resname": "SWF"}},
            "docking_params": {"scoring_engine": "vina"},
            "workflow": {"physiological_protonation": True},
        }
    ).split("Size-normalised ranking metrics")[0]
    # No "protonation" in this list any more (A3/F1): nothing in the
    # configuration governs receptor protonation -- ``physiological_protonation``
    # is a ligand key and ``ReceptorPrepPolicy`` has no protonation field -- so
    # listing it here told the reader that turning that switch off would stop
    # the receptors being protonated. The box policy, which the configuration
    # genuinely determines, is unchanged.
    assert (
        "Configured receptor preparation: grid boxes centered on "
        "co-crystal ligands unless manually overridden." in methods
    )
    assert "Configured receptor preparation: protonation" not in methods
    assert "were centered" not in methods


def test_the_manifest_request_record_beats_the_snapshot_key(monkeypatch, tmp_path) -> None:
    """``run_pipeline(enable_plip=True)`` and the API leave no ``run_enable_plip``
    in the snapshot, so the request has to come off the manifest or the clause
    goes silent on a run the tier refused."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "PlipArgReq")
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("PlipArgReq")

    run_dir = tmp_path / "workspaces" / "PlipArgReq" / "runs" / "run_arg_req"
    run_dir.mkdir(parents=True)
    (run_dir / "manifest.json").write_text(
        json.dumps(
            {
                "run_id": "run_arg_req",
                "status": "completed",
                "inputs": {
                    "active_ligands": ["lig1"],
                    "active_receptors": ["CA2_Human"],
                    "docking_params": {"scoring_engine": "vina"},
                },
                "workflow": {"plip_profiled": False, "plip_requested": True},
            }
        ),
        encoding="utf-8",
    )
    (run_dir / "config_snapshot.yaml").write_text(
        yaml.safe_dump({"receptors": {"CA2_Human": {"active": True}}, "workflow": {}}),
        encoding="utf-8",
    )

    text = build_methods_paragraph(None, run_id="run_arg_req")
    set_active_station(None)

    assert PLIP_CLAIM not in text
    assert PLIP_DID_NOT_RUN in text


def test_a_recorded_non_request_keeps_the_paragraph_quiet(monkeypatch, tmp_path) -> None:
    """Nobody asked, nothing ran: no PLIP sentence, not a "did not run" one."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "PlipNoReq")
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("PlipNoReq")

    run_dir = tmp_path / "workspaces" / "PlipNoReq" / "runs" / "run_no_req"
    run_dir.mkdir(parents=True)
    (run_dir / "manifest.json").write_text(
        json.dumps(
            {
                "run_id": "run_no_req",
                "status": "completed",
                "inputs": {
                    "active_ligands": ["lig1"],
                    "active_receptors": ["CA2_Human"],
                    "docking_params": {"scoring_engine": "vina"},
                },
                # The snapshot asked, the recorded request says otherwise: the
                # record wins, because a hand-edited config is not the request
                # the run resolved.
                "workflow": {"plip_profiled": False, "plip_requested": False},
            }
        ),
        encoding="utf-8",
    )
    (run_dir / "config_snapshot.yaml").write_text(
        yaml.safe_dump(
            {"receptors": {"CA2_Human": {"active": True}}, "workflow": {"run_enable_plip": True}}
        ),
        encoding="utf-8",
    )

    methods = build_methods_paragraph(None, run_id="run_no_req").split(
        "Size-normalised ranking metrics"
    )[0]
    set_active_station(None)
    assert "PLIP" not in methods
