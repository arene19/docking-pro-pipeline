"""Group D of the review's findings: 06#13, 11#5, 11#7, 11#10, 15#7, 03#7.

Six ways a correct-looking success left the user with the wrong data: a lost
config edit, an ELN record under the wrong run, an archive in the wrong station,
an ensemble deleted by a bad upload, a run that docked stale settings, and a
report that 500s on a Greek letter.
"""

from __future__ import annotations

import io
import threading
import time
import zipfile
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

APP_PY = Path(__file__).resolve().parents[1] / "src" / "docking_pro" / "ui" / "app.py"


def _isolate(monkeypatch, tmp_path, station: str | None = None) -> None:
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    if station:
        monkeypatch.setenv("DOCKING_PRO_STATION", station)
    else:
        monkeypatch.delenv("DOCKING_PRO_STATION", raising=False)
    set_active_station(station)
    get_project_root.cache_clear()
    clear_paths_cache()


# ──────────────────────────────────────────────────────────────────────────
# 06#13 — two config edits at once used to lose one of them
# ──────────────────────────────────────────────────────────────────────────


def _station_with_config(tmp_path, station_id: str, config: dict) -> Path:
    from docking_pro.pipeline.config_utils import save_config

    root = tmp_path / "workspaces" / station_id
    root.mkdir(parents=True, exist_ok=True)
    save_config(root / "config_master.yaml", config)
    return root


def test_a_ligand_import_and_a_receptor_upload_no_longer_lose_each_other(
    monkeypatch, tmp_path
) -> None:
    """06#13: both edits load the whole document, change one section and write it
    all back. Whoever wrote second used to replace the other's work while both
    requests reported success."""
    _isolate(monkeypatch, tmp_path, "Race")
    from docking_pro.pipeline.config_utils import load_master_config, save_master_config

    _station_with_config(
        tmp_path, "Race", {"ligands": {"aspirin": "CC(=O)Oc1ccccc1C(=O)O"}, "receptors": {}}
    )

    ready = threading.Barrier(2)
    errors: list[BaseException] = []

    def edit(section: str, name: str, value) -> None:
        try:
            master = dict(load_master_config("Race"))
            ready.wait(timeout=20)
            time.sleep(0.05)  # both hold a stale copy before either writes
            entries = dict(master.get(section) or {})
            entries[name] = value
            master[section] = entries
            save_master_config(master, "Race")
        except BaseException as exc:  # noqa: BLE001 - reported below
            errors.append(exc)

    threads = [
        threading.Thread(target=edit, args=("ligands", "ibuprofen", "CC(C)Cc1ccc(cc1)C(C)C(=O)O")),
        threading.Thread(target=edit, args=("receptors", "EGFR", {"pdb_id": "1M17", "active": True})),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)

    assert not errors, f"an edit raised: {errors!r}"
    final = load_master_config("Race")
    assert "ibuprofen" in (final.get("ligands") or {}), "the ligand import was lost"
    assert "EGFR" in (final.get("receptors") or {}), "the receptor upload was lost"
    assert "aspirin" in (final.get("ligands") or {}), "the pre-existing ligand was lost"


def test_the_merge_does_not_resurrect_an_entry_the_caller_deleted(monkeypatch, tmp_path) -> None:
    """A merge that only unions keys would undo deletions. Intent comes from the
    snapshot taken at load: present then, absent now, means the caller removed
    it — so it must stay removed even though it is still on disk."""
    _isolate(monkeypatch, tmp_path, "Delete")
    from docking_pro.pipeline.config_utils import load_master_config, save_master_config

    _station_with_config(tmp_path, "Delete", {"ligands": {"keep": "C", "drop": "CC"}, "receptors": {}})

    master = dict(load_master_config("Delete"))
    ligands = dict(master["ligands"])
    del ligands["drop"]
    master["ligands"] = ligands

    # Another request adds a receptor in between.
    other = dict(load_master_config("Delete"))
    other["receptors"] = {"EGFR": {"active": True}}
    save_master_config(other, "Delete")

    save_master_config(master, "Delete")

    final = load_master_config("Delete")
    assert "drop" not in (final.get("ligands") or {}), "a deleted ligand came back"
    assert "keep" in (final.get("ligands") or {})
    assert "EGFR" in (final.get("receptors") or {}), "the other request's receptor was lost"


def test_neither_config_file_changes_when_the_second_one_cannot_be_written(
    monkeypatch, tmp_path
) -> None:
    """06#13's second half: config.yaml is the file a run loads. Writing it after
    config_master.yaml meant a failure in between left the run reading a
    different library from the master. Both temps are staged before either is
    replaced, so an anticipatable failure happens before anything is swapped."""
    _isolate(monkeypatch, tmp_path, "Staged")
    from docking_pro.pipeline import config_utils

    root = _station_with_config(
        tmp_path, "Staged", {"ligands": {"aspirin": "CC"}, "receptors": {}}
    )
    config_utils.save_master_config(
        dict(config_utils.load_master_config("Staged")), "Staged"
    )
    before_master = (root / "config_master.yaml").read_text(encoding="utf-8")
    before_active = (root / "config.yaml").read_text(encoding="utf-8")

    master = dict(config_utils.load_master_config("Staged"))
    master["ligands"] = {"aspirin": "CC", "ibuprofen": "CCC"}

    real_dump = config_utils.yaml.dump
    calls = {"n": 0}

    def flaky_dump(*args, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:  # the active config, written second
            raise OSError("no space left on device")
        return real_dump(*args, **kwargs)

    monkeypatch.setattr(config_utils.yaml, "dump", flaky_dump)
    with pytest.raises(OSError):
        config_utils.save_master_config(master, "Staged")

    assert (root / "config_master.yaml").read_text(encoding="utf-8") == before_master, (
        "the master was replaced even though the active config could not be written"
    )
    assert (root / "config.yaml").read_text(encoding="utf-8") == before_active
    leftovers = [p.name for p in root.glob(".config*.tmp")]
    assert not leftovers, f"temp files left behind: {leftovers}"


# ──────────────────────────────────────────────────────────────────────────
# 11#5 — an ELN push must not label live results with this run's id
# ──────────────────────────────────────────────────────────────────────────


_CSV = "ligand_name,target,best_affinity\nlive_hit,OTHER,-9.9\n"
_RUN_CSV = "ligand_name,target,best_affinity\nrun_hit,EGFR,-8.1\n"


def test_an_eln_push_for_a_run_with_no_csvs_sends_nothing(monkeypatch, tmp_path) -> None:
    """11#5: the fallback to results/docked_poses and results/ pushed the
    station's shared, cumulative hits to Benchling, CDD or Dotmatics under this
    run_id. A wrong record in a system of record is worse than an empty one."""
    _isolate(monkeypatch, tmp_path, "Eln")
    station = tmp_path / "workspaces" / "Eln"
    live = station / "results" / "docked_poses" / "OTHER"
    live.mkdir(parents=True, exist_ok=True)
    (live / "OTHER_screening_results.csv").write_text(_CSV, encoding="utf-8")

    run_dir = station / "runs" / "run_empty"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "manifest.json").write_text('{"run_id": "run_empty"}', encoding="utf-8")

    from docking_pro.integrations.eln.payload import HitExportPayload

    payload = HitExportPayload.from_run_artifacts(
        "Eln", "run_empty", manifest_path=run_dir / "manifest.json"
    )
    names = [lig.ligand_name for lig in payload.ligands]
    assert "live_hit" not in names, f"live results were pushed under run_empty: {names}"
    assert payload.ligands == []


def test_an_eln_push_still_sends_the_run_s_own_hits(monkeypatch, tmp_path) -> None:
    """The guard must not throw out the legitimate case."""
    _isolate(monkeypatch, tmp_path, "Eln2")
    station = tmp_path / "workspaces" / "Eln2"
    run_dir = station / "runs" / "run_full" / "docked_poses" / "EGFR"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "EGFR_screening_results.csv").write_text(_RUN_CSV, encoding="utf-8")
    manifest = station / "runs" / "run_full" / "manifest.json"
    manifest.write_text('{"run_id": "run_full"}', encoding="utf-8")

    from docking_pro.integrations.eln.payload import HitExportPayload

    payload = HitExportPayload.from_run_artifacts("Eln2", "run_full", manifest_path=manifest)
    assert [lig.ligand_name for lig in payload.ligands] == ["run_hit"]


# ──────────────────────────────────────────────────────────────────────────
# 11#7 — the archive root was fixed at import time
# ──────────────────────────────────────────────────────────────────────────


def test_a_fresh_start_archives_into_the_station_it_ran_in(monkeypatch, tmp_path) -> None:
    """11#7: ARCHIVE_ROOT was a module-level rel() evaluated at import, before any
    station was selected, while find_archivable_results() resolves rel() live. A
    fresh start inside a station therefore collected that station's CSVs and
    moved them to the project-root archive, out of reach of its history view."""
    _isolate(monkeypatch, tmp_path, None)
    from docking_pro.workflow import cache_manager  # imported with no station active

    _isolate(monkeypatch, tmp_path, "Archiver")
    station = tmp_path / "workspaces" / "Archiver"
    results = station / "results" / "docked_poses" / "EGFR"
    results.mkdir(parents=True, exist_ok=True)
    (results / "EGFR_screening_results.csv").write_text(_RUN_CSV, encoding="utf-8")

    archive_name, archive_dir, manifest = cache_manager.archive_previous_results()

    assert manifest, "nothing was archived"
    assert station in archive_dir.parents or archive_dir.is_relative_to(station), (
        f"archive landed outside the station: {archive_dir}"
    )
    for entry in manifest:
        assert Path(entry["archived_to"]).is_relative_to(station), (
            f"a file left the station: {entry['archived_to']}"
        )
    assert not (tmp_path / "results" / "archive").exists(), (
        "files were moved into the project-root archive"
    )


# ──────────────────────────────────────────────────────────────────────────
# 11#10 — a bad ensemble upload used to delete the good frames first
# ──────────────────────────────────────────────────────────────────────────


def _zip_of(members: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, text in members.items():
            archive.writestr(name, text)
    return buf.getvalue()


@pytest.fixture()
def ensemble_station(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path, "Ensemble")
    from docking_pro.workflow.ensemble_io import ensemble_dir

    dest = ensemble_dir("EGFR")
    dest.mkdir(parents=True, exist_ok=True)
    for index in range(10):
        (dest / f"frame_{index:03d}.pdb").write_text(f"ATOM {index}\nEND\n", encoding="utf-8")
    return dest


def test_a_corrupt_zip_leaves_the_existing_ensemble_alone(ensemble_station) -> None:
    """11#10: shutil.rmtree(dest) ran before the archive was even opened, so a
    corrupt upload left the target with no frames while the config still listed
    ensemble_members — the next run died in resolve_ensemble_member_path instead
    of running on the frames the user still had."""
    from docking_pro.workflow.ensemble_io import extract_ensemble_zip

    before = sorted(p.name for p in ensemble_station.iterdir())
    with pytest.raises(Exception):
        extract_ensemble_zip(b"this is not a zip file at all", "EGFR")
    assert sorted(p.name for p in ensemble_station.iterdir()) == before, (
        "the existing ensemble was destroyed by a corrupt upload"
    )


def test_a_zip_with_too_few_frames_leaves_the_existing_ensemble_alone(ensemble_station) -> None:
    from docking_pro.workflow.ensemble_io import extract_ensemble_zip

    before = sorted(p.name for p in ensemble_station.iterdir())
    with pytest.raises(ValueError):
        extract_ensemble_zip(_zip_of({"only_one.pdb": "ATOM\nEND\n"}), "EGFR")
    assert sorted(p.name for p in ensemble_station.iterdir()) == before, (
        "a member-count rejection still wiped the ensemble"
    )
    assert not list(ensemble_station.parent.glob(".EGFR.incoming-*")), "staging dir left behind"


def test_a_good_zip_still_replaces_the_ensemble(ensemble_station) -> None:
    """The swap must still happen on the happy path, with no leftovers."""
    from docking_pro.workflow.ensemble_io import extract_ensemble_zip

    members = {f"new_{i:02d}.pdb": f"ATOM {i}\nEND\n" for i in range(10)}
    written = extract_ensemble_zip(_zip_of(members), "EGFR")
    assert len(written) == 10
    names = sorted(p.name for p in ensemble_station.iterdir())
    assert names == sorted(members), f"the new frames are not in place: {names}"
    assert not list(ensemble_station.parent.glob(".EGFR.incoming-*"))
    assert not list(ensemble_station.parent.glob(".EGFR.replaced-*"))


# ──────────────────────────────────────────────────────────────────────────
# 15#7 — Start Docking ran even when the settings save was refused
# ──────────────────────────────────────────────────────────────────────────


def test_save_master_safe_reports_a_blocked_save(monkeypatch, tmp_path) -> None:
    """15#7: it returned None whether the config reached disk or not, so no
    caller could tell. It now returns False, which is what the run gate needs."""
    _isolate(monkeypatch, tmp_path, "Blocked")
    from docking_pro.pipeline.config_utils import set_station_load_failed
    from docking_pro.ui import app

    with patch.object(app.st, "error"):
        set_station_load_failed("Blocked", True)
        try:
            blocked = app._save_master_safe("Blocked", {"ligands": {}, "receptors": {}})
        finally:
            set_station_load_failed("Blocked", False)
        assert blocked is False, "a blocked save must report failure"

        (tmp_path / "workspaces" / "Blocked").mkdir(parents=True, exist_ok=True)
        with patch.object(app, "st") as fake_st:
            fake_st.session_state = {}
            ok = app._save_master_safe("Blocked", {"ligands": {}, "receptors": {}})
        assert ok is True, "a successful save must report success"


def _run_block() -> str:
    source = APP_PY.read_text(encoding="utf-8")
    start = source.index("if run_clicked and st.session_state.get(")
    return source[start : start + 6000]


def test_start_docking_aborts_when_the_settings_could_not_be_saved() -> None:
    """The Start Docking handler is inline in a large Streamlit render function,
    so this is a source-level assertion — the same approach, for the same
    reason, as tests/test_dry_run_persist_ordering.py."""
    block = _run_block()
    persist_idx = block.index("config_path = _persist_run_config()")
    guard_idx = block.index("if config_path is None:", persist_idx)
    subprocess_idx = block.index("_start_pipeline_subprocess(")
    assert persist_idx < guard_idx < subprocess_idx, (
        "Start Docking must check that the settings were saved before launching the run"
    )
    assert "st.stop()" in block[guard_idx:subprocess_idx], (
        "the blocked-save branch must stop, not fall through to the subprocess"
    )


def test_a_dry_run_whose_save_was_refused_is_not_recorded_as_passed() -> None:
    source = APP_PY.read_text(encoding="utf-8")
    start = source.index("if dry_clicked and st.session_state.get(")
    end = source.index("if run_clicked and st.session_state.get(", start)
    block = source[start:end]
    save_idx = block.index("if _save_master_safe(")
    assert block.index("write_dry_run_passed(active_station, True)") > save_idx, (
        "the dry run must only be marked passed when the validated config reached disk"
    )


# ──────────────────────────────────────────────────────────────────────────
# 03#7 — the report 500s on a project name outside Latin-1
# ──────────────────────────────────────────────────────────────────────────


@patch("docking_pro.export.pdf_export.build_export_dataframe")
@patch("docking_pro.export.pdf_export.rel")
def test_the_pdf_report_survives_a_greek_letter_in_the_project_name(
    mock_rel, mock_export_df, monkeypatch, tmp_path
) -> None:
    """03#7: the project line was the one user string in this file that skipped
    _pdf_safe, and fpdf2's core Helvetica is Latin-1 only. "PI3Kα screen" raised
    FPDFUnicodeEncodingException and report.pdf came back a 500."""
    _isolate(monkeypatch, tmp_path, "PdfUnicode")
    results = tmp_path / "workspaces" / "PdfUnicode" / "results"
    results.mkdir(parents=True, exist_ok=True)
    (results / "summary_report.txt").write_text("SUMMARY\nline one.\n", encoding="utf-8")
    mock_rel.side_effect = lambda *parts: tmp_path / "workspaces" / "PdfUnicode" / Path(*parts)
    mock_export_df.return_value = pd.DataFrame(
        [
            {
                "Ligand_ID": "aspirin",
                "Target": "EGFR",
                "Docking_Score_kcal_mol": -8.1,
                "Heuristic_Binder_Band": "Medium",
                "Key_Interactions_PLIP": "SER160",
            }
        ]
    )
    from docking_pro.export.pdf_export import build_pdf_report

    with patch("docking_pro.export.pdf_export.get_tier_manager") as mock_tier:
        mock_tier.return_value.is_feature_enabled.return_value = False
        pdf_bytes = build_pdf_report("PI3K\u03b1 screen / \u03b2-lactamase")
    assert pdf_bytes.startswith(b"%PDF")
