"""Integration tests for post-dock H-bond pharmacophore enforcement in run_pipeline."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

from docking_pro.paths import clear_paths_cache, set_active_station
from docking_pro.pipeline.orchestrator import run_pipeline
from docking_pro.workspace.manager import create_station, delete_station, save_station_config


def _hbond_test_config() -> dict:
    return {
        "project_name": "Hbond Integration Test",
        "workflow": {
            "post_dock_enforce_hbond": True,
            "required_hbond_residues": ["ASP217"],
            "physiological_protonation": False,
            "pre_dock_filter_pains": False,
            "results_policy": "additive",
        },
        "docking_params": {
            "exhaustiveness": 8,
            "num_modes": 3,
            "energy_range": 3.0,
            "num_conformers": 1,
            "min_rmsd": 1.0,
            "dock_timeout_s": 60,
            "scoring_engine": "vina",
        },
        "ligands": {
            "pass_lig": {"active": True, "smiles": "CCO"},
            "fail_lig": {"active": True, "smiles": "CC"},
        },
        "receptors": {
            "TargetA": {
                "active": True,
                "pdb_id": "6WV3",
                "chain": "A",
                "native_ligand_resname": "SWF",
                "padding": 6.0,
            },
        },
    }


def _hbond_test_config_empty_residues() -> dict:
    config = _hbond_test_config()
    config["workflow"]["required_hbond_residues"] = []
    return config


def _station_on_tier(tmp_path, monkeypatch, tier: str, name: str):
    """Build a throwaway station rooted at ``tmp_path`` on the given product tier."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", tier)
    clear_paths_cache()
    template = Path(__file__).resolve().parents[1] / "config" / "default.yaml"
    (tmp_path / "config").mkdir(parents=True)
    (tmp_path / "config" / "default.yaml").write_text(template.read_text(encoding="utf-8"))
    station_id = create_station(name)
    set_active_station(station_id)
    try:
        yield station_id, tmp_path
    finally:
        set_active_station(None)
        delete_station(station_id)


@pytest.fixture
def hbond_station(tmp_path, monkeypatch):
    yield from _station_on_tier(tmp_path, monkeypatch, "pro", "HbondTest")


@pytest.fixture
def academic_hbond_station(tmp_path, monkeypatch):
    """A station on Academic, where ``Feature.PLIP`` is not licensed (D7)."""
    yield from _station_on_tier(tmp_path, monkeypatch, "academic", "HbondAcademic")


def _seed_station_artifacts(station_id: str, tmp_path: Path) -> Path:
    fixture_pdb = Path(__file__).resolve().parent / "fixtures" / "minimal_receptor.pdb"
    station_root = tmp_path / "workspaces" / station_id
    raw_pdb = station_root / "proteins" / "raw" / "6WV3.pdb"
    raw_pdb.parent.mkdir(parents=True, exist_ok=True)
    raw_pdb.write_text(fixture_pdb.read_text(encoding="utf-8"))

    receptor_base = "TargetA_A_protonated"
    pdbqt_dir = station_root / "pdbqt_receptors"
    pdbqt_dir.mkdir(parents=True, exist_ok=True)
    (pdbqt_dir / f"{receptor_base}.pdbqt").write_text("REMARK fixture\n", encoding="utf-8")

    lig_dir = station_root / "pdbqt_ligands"
    lig_dir.mkdir(parents=True, exist_ok=True)
    pose_dir = station_root / "results" / "poses"
    pose_dir.mkdir(parents=True, exist_ok=True)
    for name in ("pass_lig", "fail_lig"):
        (lig_dir / f"{name}.pdbqt").write_text(f"REMARK {name}\n", encoding="utf-8")
        (station_root / "results" / "ligands").mkdir(parents=True, exist_ok=True)
        (station_root / "results" / "ligands" / f"{name}.sdf").write_text("", encoding="utf-8")
        # run_pipeline only profiles a row whose docked pose is on disk.
        (pose_dir / f"{name}_TargetA.pdbqt").write_text(f"REMARK docked {name}\n", encoding="utf-8")

    # An EARLIER run's profile rows, which under the additive results policy are
    # still in the cumulative CSV and carry no run_id (11#9: that is what any
    # profile predating the run-scoping fix, or one plip_backfill wrote, looks
    # like). They deliberately contradict what this run finds, so that a filter
    # which trusted them would invert the expected outcome instead of matching it.
    plip_csv = station_root / "results" / "interaction_profile.csv"
    plip_csv.parent.mkdir(parents=True, exist_ok=True)
    plip_df = pd.DataFrame(
        [
            {
                "Ligand": "pass_lig",
                "Receptor": "TargetA",
                "H_Bond_Residues": "None",
                "Key_Interactions": "None",
            },
            {
                "Ligand": "fail_lig",
                "Receptor": "TargetA",
                "H_Bond_Residues": "ASP217(2.8A)",
                "Key_Interactions": "H-bond ASP217",
            },
        ]
    )
    plip_df.to_csv(plip_csv, index=False)
    return station_root / "config.yaml"


def _mock_screening_df(station_root: Path) -> pd.DataFrame:
    pose_dir = station_root / "results" / "poses"
    return pd.DataFrame(
        [
            {
                "ligand_name": "pass_lig",
                "best_affinity": -8.0,
                "docked_pdbqt": str(pose_dir / "pass_lig_TargetA.pdbqt"),
            },
            {
                "ligand_name": "fail_lig",
                "best_affinity": -7.0,
                "docked_pdbqt": str(pose_dir / "fail_lig_TargetA.pdbqt"),
            },
        ]
    )


# What this run's PLIP pass finds, keyed by ligand: H_Bond_Residues and
# Key_Interactions, the two cells the post-dock filter reads.
_THIS_RUN_CONTACTS = {
    "pass_lig": ("ASP217(2.8A)", "H-bond ASP217"),
    "fail_lig": ("None", "None"),
}


def _stamping_plip_stub(plip_csv: Path):
    """Stand in for ``run_plip_analysis``, writing rows the way the real one does.

    The real function appends to ``results/interaction_profile.csv`` with each
    row stamped with the ``run_id`` it was handed, and the post-dock filter only
    trusts rows it can attribute to the current run (11#9). A stub that writes
    unstamped rows is a profile from before that fix, which the filter correctly
    refuses to read, so the stub has to stamp them too.
    """

    def _write(*_args, **kwargs) -> None:
        ligand = str(kwargs["ligand_display_name"])
        hbonds, key_interactions = _THIS_RUN_CONTACTS.get(ligand, ("None", "None"))
        row = pd.DataFrame(
            [
                {
                    "Ligand": ligand,
                    "Receptor": str(kwargs["target_display_name"]),
                    "H_Bond_Residues": hbonds,
                    "Key_Interactions": key_interactions,
                    "run_id": str(kwargs["run_id"]),
                }
            ]
        )
        existing = pd.read_csv(plip_csv) if plip_csv.exists() else pd.DataFrame()
        pd.concat([existing, row], ignore_index=True).to_csv(plip_csv, index=False)

    return _write


def _run_with_mocks(
    config_path: Path,
    station_root: Path,
    *,
    enable_plip: bool = True,
) -> dict[str, pd.DataFrame]:
    screening_df = _mock_screening_df(station_root)
    plip_csv = station_root / "results" / "interaction_profile.csv"
    patches = [
        patch(
            "docking_pro.pipeline.orchestrator.virtual_screening",
            return_value=screening_df.copy(),
        ),
        patch(
            "docking_pro.pipeline.orchestrator.resolve_docking_box",
            return_value={"center": [11.0, 10.0, 10.0], "size": [20.0, 20.0, 20.0]},
        ),
        patch(
            "docking_pro.pipeline.orchestrator.run_plip_analysis",
            side_effect=_stamping_plip_stub(plip_csv),
        ),
        patch("docking_pro.pipeline.orchestrator.compute_admet_profile", return_value=pd.DataFrame()),
        patch("docking_pro.pipeline.orchestrator.plot_binding_affinities"),
        patch("docking_pro.pipeline.orchestrator.generate_interaction_heatmap"),
    ]
    for item in patches:
        item.start()
    try:
        return run_pipeline(
            config_path=config_path,
            enable_plip=enable_plip,
            enable_flexible=False,
        )
    finally:
        for item in patches:
            item.stop()


def test_run_pipeline_enforces_hbond_and_records_manifest_skips(hbond_station) -> None:
    station_id, tmp_path = hbond_station
    config = _hbond_test_config()
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, config)

    station_root = tmp_path / "workspaces" / station_id
    results = _run_with_mocks(config_path, station_root, enable_plip=True)

    assert "TargetA" in results
    assert list(results["TargetA"]["ligand_name"]) == ["pass_lig"]

    run_dirs = sorted((tmp_path / "workspaces" / station_id / "runs").glob("run_*"))
    assert run_dirs, "expected run folder"
    manifest = json.loads((run_dirs[-1] / "manifest.json").read_text(encoding="utf-8"))
    skips = manifest.get("workflow", {}).get("post_dock_hbond_skips", [])
    fail_entries = [entry for entry in skips if "fail_lig" in entry and "TargetA" in entry]
    assert fail_entries
    # Dropped for want of the contact, not for want of PLIP data: the filter
    # reports those two as different reasons (11#9) and only the first means
    # the pharmacophore was actually evaluated against this run's poses.
    assert "missing required H-bond to ASP217" in fail_entries[0]
    assert not any("pass_lig" in entry for entry in skips)


def test_run_pipeline_auto_enables_plip(hbond_station, tmp_path) -> None:
    station_id, root = hbond_station
    config = _hbond_test_config()
    config_path = _seed_station_artifacts(station_id, root)
    save_station_config(station_id, config)

    fake_pass = tmp_path / "pass.pdbqt"
    fake_fail = tmp_path / "fail.pdbqt"
    fake_pass.write_text("REMARK\n", encoding="utf-8")
    fake_fail.write_text("REMARK\n", encoding="utf-8")

    screening_df = pd.DataFrame(
        [
            {"ligand_name": "pass_lig", "best_affinity": -8.0, "docked_pdbqt": str(fake_pass)},
            {"ligand_name": "fail_lig", "best_affinity": -7.0, "docked_pdbqt": str(fake_fail)},
        ]
    )

    with patch(
        "docking_pro.pipeline.orchestrator.virtual_screening",
        return_value=screening_df,
    ), patch(
        "docking_pro.pipeline.orchestrator.resolve_docking_box",
        return_value={"center": [11.0, 10.0, 10.0], "size": [20.0, 20.0, 20.0]},
    ), patch("docking_pro.pipeline.orchestrator.run_plip_analysis") as mock_plip, patch(
        "docking_pro.pipeline.orchestrator.compute_admet_profile",
        return_value=pd.DataFrame(),
    ), patch("docking_pro.pipeline.orchestrator.plot_binding_affinities"), patch(
        "docking_pro.pipeline.orchestrator.generate_interaction_heatmap"
    ):
        run_pipeline(
            config_path=config_path,
            enable_plip=False,
            enable_flexible=False,
        )

    assert mock_plip.called


def test_enforcement_noop_when_residues_empty(hbond_station) -> None:
    station_id, tmp_path = hbond_station
    config = _hbond_test_config_empty_residues()
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, config)

    station_root = tmp_path / "workspaces" / station_id
    results = _run_with_mocks(config_path, station_root, enable_plip=False)

    assert set(results["TargetA"]["ligand_name"]) == {"pass_lig", "fail_lig"}

    run_dirs = sorted((tmp_path / "workspaces" / station_id / "runs").glob("run_*"))
    manifest = json.loads((run_dirs[-1] / "manifest.json").read_text(encoding="utf-8"))
    assert manifest.get("workflow", {}).get("post_dock_hbond_skips", []) == []


# --- D7: a tier downgrade of the H-bond filter must reach the artefact ---------
#
# Academic does not license ``Feature.PLIP``, so a run that asked for post-dock
# H-bond enforcement silently gets none. Before this record existed the run
# exited 0 with the filter never applied and the only trace a ``logger.warning``
# on stderr, which does not survive the process. A customer reading the exported
# report months later had no way to know the pharmacophore they specified was
# never evaluated. The audit's reproduction (D7, VERIFICATION-2026-12-27.md)
# used ``ASP25,ASP29``; these tests use the same residues.


def _hbond_test_config_two_residues() -> dict:
    config = _hbond_test_config()
    config["workflow"]["required_hbond_residues"] = "ASP25,ASP29"
    return config


#: The sentence ``methods_export._ligand_prep_clause`` appends when it believes
#: the pharmacophore filter ran. Asserted on in both directions below.
FILTER_CLAIM = "poses were filtered for required hydrogen-bond residues"


def _downgrade_warnings(texts) -> list[str]:
    """Entries that disclose the PLIP/H-bond tier downgrade, by content.

    Keyed on what the line says, not on where it came from: it has to name the
    residues the user asked for, name PLIP as the missing capability, and say
    the filter did not run. A line missing any of the three is not a disclosure.
    """
    found = []
    for text in texts:
        blob = str(text)
        low = blob.lower()
        if (
            "ASP25" in blob
            and "ASP29" in blob
            and "plip" in low
            and "did not run" in low
        ):
            found.append(blob)
    return found


def test_academic_run_records_the_plip_hbond_downgrade_on_the_artefact(
    academic_hbond_station,
) -> None:
    """D7: manifest warnings, run caveats and the PDF all carry the downgrade."""
    station_id, tmp_path = academic_hbond_station
    config = _hbond_test_config_two_residues()
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, config)

    station_root = tmp_path / "workspaces" / station_id
    _run_with_mocks(config_path, station_root, enable_plip=False)

    run_dirs = sorted((station_root / "runs").glob("run_*"))
    assert run_dirs, "expected run folder"
    run_id = run_dirs[-1].name
    manifest = json.loads((run_dirs[-1] / "manifest.json").read_text(encoding="utf-8"))

    # The filter really did not run, so there is something to disclose: no pose
    # was excluded by it. (If this ever fails, Academic gained PLIP and D7's
    # premise is gone — the disclosure below would then be the false claim.)
    assert manifest.get("workflow", {}).get("post_dock_hbond_skips", []) == []

    manifest_hits = _downgrade_warnings(manifest.get("warnings") or [])
    assert manifest_hits, (
        "manifest.json records no PLIP/H-bond tier downgrade; warnings were "
        f"{manifest.get('warnings') or []!r}"
    )

    from docking_pro.export.report_export import build_run_caveats, run_caveats_lines

    caveat_lines = run_caveats_lines(build_run_caveats(run_id))
    assert _downgrade_warnings(caveat_lines), (
        f"the downgrade is not in the export Run Caveats; lines were {caveat_lines!r}"
    )

    # A caveat the customer cannot see in the report they are handed is not a
    # fix, so assert on the rendered PDF, not on the helper that feeds it.
    from io import BytesIO

    from pypdf import PdfReader

    from docking_pro.export.pdf_export import build_pdf_report

    with patch("docking_pro.export.pdf_export.build_export_dataframe") as mock_df, patch(
        "docking_pro.export.pdf_export.get_tier_manager"
    ) as mock_tier:
        mock_tier.return_value.is_feature_enabled.return_value = False
        mock_df.return_value = pd.DataFrame(
            [
                {
                    "Ligand_ID": "pass_lig",
                    "Target": "TargetA",
                    "Docking_Score_kcal_mol": -8.0,
                    "Heuristic_Binder_Band": "Medium",
                    "Key_Interactions_PLIP": "",
                    "run_id": run_id,
                }
            ]
        )
        pdf_bytes = build_pdf_report(
            station_id, view_scope="selected", selected_run_id=run_id
        )

    pdf_text = "\n".join(
        page.extract_text() or "" for page in PdfReader(BytesIO(pdf_bytes)).pages
    )
    assert "ASP25" in pdf_text and "ASP29" in pdf_text, (
        "the delivered PDF does not name the residues whose enforcement was dropped"
    )
    assert "did not run" in pdf_text.lower()

    # Third surface: the methods paragraph, the text built to be pasted into a
    # paper. It is keyed off the run's own config snapshot, which still carries
    # required_hbond_residues, so before this fix it asserted the filtering
    # happened on exactly this run.
    from docking_pro.export.methods_export import build_methods_paragraph

    paragraph = build_methods_paragraph(run_id=run_id)
    assert FILTER_CLAIM not in paragraph.lower(), (
        "the methods paragraph still claims poses were filtered on a run where "
        "the pharmacophore filter never ran"
    )
    assert "no pharmacophore filter was applied" in paragraph.lower()


def test_pro_run_gains_no_tier_downgrade_caveat(hbond_station) -> None:
    """The regression this fix could cause: Pro licenses PLIP, the filter runs,
    and the report must not claim anything was dropped.

    Uses ASP217, the residue ``_THIS_RUN_CONTACTS`` actually profiles, so the
    filter runs *and* passes a ligand. A run that filtered everything out would
    also prove the filter ran, but it would end "failed", and that is not what a
    customer's Pro report looks like.
    """
    station_id, tmp_path = hbond_station
    config = _hbond_test_config()
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, config)

    station_root = tmp_path / "workspaces" / station_id
    _run_with_mocks(config_path, station_root, enable_plip=True)

    run_dirs = sorted((station_root / "runs").glob("run_*"))
    run_id = run_dirs[-1].name
    manifest = json.loads((run_dirs[-1] / "manifest.json").read_text(encoding="utf-8"))

    from docking_pro.export.report_export import build_run_caveats, run_caveats_lines

    assert not _downgrade_warnings(manifest.get("warnings") or [])
    assert not _downgrade_warnings(run_caveats_lines(build_run_caveats(run_id)))
    # No warning mentioning the tier gate at all, however worded.
    joined = " ".join(str(w) for w in (manifest.get("warnings") or [])).lower()
    assert "not included in the" not in joined
    assert "pharmacophore enforcement" not in joined

    # And the methods paragraph must still make the claim, because on Pro it is
    # true. Muting a true claim would be the other half of this regression.
    from docking_pro.export.methods_export import build_methods_paragraph

    paragraph = build_methods_paragraph(run_id=run_id)
    assert FILTER_CLAIM in paragraph.lower(), (
        "a Pro run did apply the filter; the methods paragraph must say so"
    )
    assert manifest.get("workflow", {}).get("post_dock_hbond_enforced") is True


def test_methods_paragraph_reports_an_unrecorded_filter_as_unrecorded(
    tmp_path, monkeypatch
) -> None:
    """A run predating this record must not have the claim assumed for it.

    Follows ``_gnina_clause``: a thing the run did not record is reported as
    unrecorded rather than assumed, because the paragraph is written to be
    pasted into a paper.
    """
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "MethodsNoRecord")
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("MethodsNoRecord")
    try:
        run_dir = tmp_path / "workspaces" / "MethodsNoRecord" / "runs" / "run_old"
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "manifest.json").write_text(
            json.dumps(
                {
                    "run_id": "run_old",
                    "status": "completed",
                    # No post_dock_hbond_enforced key: written before the record
                    # existed. The skips list being empty cannot distinguish
                    # "ran and excluded nothing" from "never ran".
                    "workflow": {"post_dock_hbond_skips": []},
                    "inputs": {"docking_params": {"scoring_engine": "vina"}},
                }
            ),
            encoding="utf-8",
        )
        (run_dir / "config_snapshot.yaml").write_text(
            "workflow:\n  post_dock_enforce_hbond: true\n"
            "  required_hbond_residues: ASP25,ASP29\n",
            encoding="utf-8",
        )

        from docking_pro.export.methods_export import build_methods_paragraph

        paragraph = build_methods_paragraph(run_id="run_old")
        assert FILTER_CLAIM not in paragraph.lower()
        assert "was not recorded" in paragraph.lower()
    finally:
        set_active_station(None)


# --- the clause's OTHER config key -------------------------------------------
#
# methods_export.py:248 is
#     pharm = workflow.get("required_hbond_residues") or workflow.get("pharmacophore_residues")
# so the claim fires on either key. The fix gates the claim on the run's own
# record and therefore on neither key, but nothing structural stops a later edit
# from moving the gate inside one key's branch, so both keys are pinned here.
#
# workflow.pharmacophore_residues has exactly one reader in the codebase: this
# clause. pocket_detection.py:491 reads `pharmacophore_residues` off a RECEPTOR
# dict for pocket ranking, not off the workflow, and no filter code reads the
# workflow key at all. So a run configured with it alone applies no pharmacophore
# filter on ANY tier, Pro and Enterprise included - the claim was false there too,
# independently of D7's tier downgrade.


def _hbond_test_config_other_key() -> dict:
    """The audit's residues, on ``pharmacophore_residues`` instead."""
    config = _hbond_test_config()
    config["workflow"].pop("required_hbond_residues", None)
    config["workflow"]["post_dock_enforce_hbond"] = True
    config["workflow"]["pharmacophore_residues"] = "ASP25,ASP29"
    return config


def _assert_other_key_claims_nothing(station_id, tmp_path, *, enable_plip: bool):
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _hbond_test_config_other_key())
    station_root = tmp_path / "workspaces" / station_id
    _run_with_mocks(config_path, station_root, enable_plip=enable_plip)

    run_dirs = sorted((station_root / "runs").glob("run_*"))
    run_id = run_dirs[-1].name
    manifest = json.loads((run_dirs[-1] / "manifest.json").read_text(encoding="utf-8"))
    workflow_meta = manifest.get("workflow", {})

    # No filter ran: nothing reads this key, so there is nothing to disclose
    # beyond the fact that it was configured and did nothing.
    assert workflow_meta.get("post_dock_hbond_enforced") is False
    assert workflow_meta.get("post_dock_hbond_skips", []) == []

    from docking_pro.export.methods_export import build_methods_paragraph

    paragraph = build_methods_paragraph(run_id=run_id)
    assert FILTER_CLAIM not in paragraph.lower(), (
        "the methods paragraph claims poses were filtered on the strength of "
        "workflow.pharmacophore_residues, a key no filter code reads"
    )
    assert "no pharmacophore filter was applied" in paragraph.lower()
    return paragraph


def test_other_pharmacophore_key_claims_nothing_on_academic(
    academic_hbond_station,
) -> None:
    station_id, tmp_path = academic_hbond_station
    _assert_other_key_claims_nothing(station_id, tmp_path, enable_plip=False)


def test_other_pharmacophore_key_claims_nothing_on_pro(hbond_station) -> None:
    """Pro licenses PLIP and still applies no filter from this key.

    The sharper of the pair: it fails for a reason that has nothing to do with
    the tier gate, so a fix keyed on "was PLIP downgraded" rather than on "did
    the filter run" would leave it lying.
    """
    station_id, tmp_path = hbond_station
    _assert_other_key_claims_nothing(station_id, tmp_path, enable_plip=True)
