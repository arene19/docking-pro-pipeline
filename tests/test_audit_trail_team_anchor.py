"""The audit trail's head pointer is mirrored into ``_team.db``, outside the run folder.

``#51`` chains each log line onto the one before it and signs a head pointer
naming the log's length and tail, which is what catches lines cut from the end.
That pointer lives *next to* ``audit.jsonl``: delete the whole run folder and
the log, the pointer and every trace that the run existed go together. The
anchor row in ``_team.db`` is the one record that survives, because it is not
in the folder being deleted.

Module scope imports nothing that reaches ``fcntl``: on Windows a module-scope
API import errors at collection, and a test that errors at collection -- like
one that is skipped -- reports nothing in either direction.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from docking_pro.compliance.audit_trail import (
    AuditIntegrityError,
    audit_runs_missing_their_log,
    load_audit_trail,
    load_audit_trail_verified,
    requires_audit_anchor,
    write_audit_trail,
)
from docking_pro.db.workspace_db import (
    get_audit_trail_head,
    list_audit_trail_heads,
    team_db_path,
    upsert_audit_trail_head,
)
from docking_pro.paths import active_station_context, clear_paths_cache, get_project_root

_CONFIG = {"project_name": "Anchor", "ligands": {}, "receptors": {}, "docking_params": {}}
_REQUIRE_ENV = "DOCKING_PRO_REQUIRE_AUDIT_ANCHOR"


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_STATION", raising=False)
    monkeypatch.delenv(_REQUIRE_ENV, raising=False)
    get_project_root.cache_clear()
    clear_paths_cache()
    yield tmp_path
    get_project_root.cache_clear()
    clear_paths_cache()


def _station(root: Path, station_id: str) -> None:
    station = root / "workspaces" / station_id
    station.mkdir(parents=True, exist_ok=True)
    (station / "station.yaml").write_text(f"station_id: {station_id}\n", encoding="utf-8")


def _write(root: Path, station_id: str, run_id: str) -> Path:
    run_dir = root / "workspaces" / station_id / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    with active_station_context(station_id):
        clear_paths_cache()
        return write_audit_trail(run_dir, _CONFIG)


def _drop_last_line(log: Path) -> None:
    """Cut the newest record *and* its head pointer, as a folder-level edit would."""
    lines = [line for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]
    log.write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")
    log.with_name("audit.head.json").unlink(missing_ok=True)


def _delete_anchor_row(station_id: str, run_id: str) -> None:
    """Remove the anchor row the way someone with database access would.

    The file itself is not deleted: on Windows the module's own connections hold
    ``_team.db`` open (``_connect`` commits through ``with`` but never closes),
    so unlinking it raises. Deleting the row is also the truer case -- it is
    what a restored run, or an attacker with database access, actually leaves.
    """
    with sqlite3.connect(team_db_path()) as conn:
        conn.execute(
            "DELETE FROM audit_trail_heads WHERE station_id = ? AND run_id = ?",
            (station_id, run_id),
        )


# --- the anchor is written ----------------------------------------------------


def test_writing_a_trail_records_an_anchor_outside_the_run_folder(root) -> None:
    _station(root, "St1")
    log = _write(root, "St1", "run_a")

    anchor = get_audit_trail_head(station_id="St1", run_id="run_a")
    assert anchor is not None
    assert anchor["line_count"] == 1
    assert (root / "workspaces" / "_team.db").is_file()
    # The row is outside the folder it describes, which is the entire point.
    assert (root / "workspaces" / "_team.db") not in log.parent.iterdir()


def test_the_anchor_follows_the_log_as_it_grows(root) -> None:
    _station(root, "St1")
    _write(root, "St1", "run_a")
    _write(root, "St1", "run_a")
    _write(root, "St1", "run_a")

    anchor = get_audit_trail_head(station_id="St1", run_id="run_a")
    assert anchor is not None and anchor["line_count"] == 3
    assert load_audit_trail_verified("run_a", station_id="St1")["run_id"] == "run_a"


def test_a_log_that_matches_its_anchor_verifies(root) -> None:
    _station(root, "St1")
    _write(root, "St1", "run_a")
    _write(root, "St1", "run_a")

    assert load_audit_trail("run_a", station_id="St1") is not None


# --- what the anchor catches that the in-folder pointer cannot -----------------


def test_rolling_the_run_folder_back_to_an_older_copy_is_caught_by_the_anchor(root) -> None:
    """The case the in-folder pointer cannot see, because the older copy is self-consistent.

    Restoring an earlier snapshot of the folder brings back a log *and* the head
    pointer that matched it, so every check inside the folder agrees. Only a
    record kept outside the folder knows the log had gone further.
    """
    _station(root, "St1")
    log = _write(root, "St1", "run_a")
    _write(root, "St1", "run_a")
    snapshot = {
        "log": log.read_text(encoding="utf-8"),
        "head": log.with_name("audit.head.json").read_text(encoding="utf-8"),
    }
    _write(root, "St1", "run_a")
    assert get_audit_trail_head(station_id="St1", run_id="run_a")["line_count"] == 3

    log.write_text(snapshot["log"], encoding="utf-8")
    log.with_name("audit.head.json").write_text(snapshot["head"], encoding="utf-8")

    with pytest.raises(AuditIntegrityError, match="anchor records"):
        load_audit_trail_verified("run_a", station_id="St1")
    assert load_audit_trail("run_a", station_id="St1") is None


def test_cutting_lines_and_the_pointer_together_is_still_refused(root) -> None:
    """Already caught by #51's pointer rule; kept so a regression there is visible here."""
    _station(root, "St1")
    log = _write(root, "St1", "run_a")
    _write(root, "St1", "run_a")

    _drop_last_line(log)

    with pytest.raises(AuditIntegrityError):
        load_audit_trail_verified("run_a", station_id="St1")
    assert load_audit_trail("run_a", station_id="St1") is None


def test_deleting_the_run_folder_still_leaves_a_record_that_the_run_existed(root) -> None:
    _station(root, "St1")
    log = _write(root, "St1", "run_a")
    run_dir = log.parent

    for child in run_dir.iterdir():
        child.unlink()
    run_dir.rmdir()

    assert not run_dir.exists()
    rows = list_audit_trail_heads(station_id="St1")
    assert [row["run_id"] for row in rows] == ["run_a"]
    assert [row["run_id"] for row in audit_runs_missing_their_log()] == ["run_a"]


def test_a_run_whose_log_is_present_is_not_reported_as_missing(root) -> None:
    _station(root, "St1")
    _write(root, "St1", "run_a")
    assert audit_runs_missing_their_log() == []


def test_the_anchor_is_not_moved_down_onto_a_shortened_log(root) -> None:
    """Appending after a truncation must not launder it by lowering the anchor."""
    _station(root, "St1")
    log = _write(root, "St1", "run_a")
    _write(root, "St1", "run_a")
    _write(root, "St1", "run_a")

    _drop_last_line(log)
    _drop_last_line(log)
    assert len([line for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]) == 1

    # A later append tries to re-anchor at a lower count; the anchor holds at 3.
    _write(root, "St1", "run_a")
    assert get_audit_trail_head(station_id="St1", run_id="run_a")["line_count"] == 3
    with pytest.raises(AuditIntegrityError, match="anchor records"):
        load_audit_trail_verified("run_a", station_id="St1")


def test_a_forged_anchor_row_is_refused(root) -> None:
    _station(root, "St1")
    _write(root, "St1", "run_a")

    upsert_audit_trail_head(
        station_id="St1",
        run_id="run_a",
        line_count=9,
        head_hmac="deadbeef",
        signature="not-a-real-signature",
        updated_at="2026-01-01T00:00:00+00:00",
    )

    with pytest.raises(AuditIntegrityError, match="anchor failed integrity verification"):
        load_audit_trail_verified("run_a", station_id="St1")


def test_rewriting_the_log_as_an_unchained_legacy_one_is_refused(root) -> None:
    """Closes the one escape route #51 names in its own docstring.

    ``_load_signed_envelope`` records that "the only way back to a passing
    unchained log is to delete every chained line and the pointer with them".
    Re-signing a single record without its chain block, and deleting the head
    pointer, does exactly that and passes every check inside the folder. The
    anchor still remembers how far the log reached, so it no longer passes.
    """
    from docking_pro.compliance.audit_trail import _canonical_json, _sign_record

    _station(root, "St1")
    log = _write(root, "St1", "run_a")
    _write(root, "St1", "run_a")
    _write(root, "St1", "run_a")
    assert get_audit_trail_head(station_id="St1", run_id="run_a")["line_count"] == 3

    first = json.loads(log.read_text(encoding="utf-8").splitlines()[0])["record"]
    first.pop("chain", None)
    log.write_text(
        _canonical_json({"record": first, "hmac": _sign_record(first)}) + "\n",
        encoding="utf-8",
    )
    log.with_name("audit.head.json").unlink(missing_ok=True)

    with pytest.raises(AuditIntegrityError, match="anchor records"):
        load_audit_trail_verified("run_a", station_id="St1")
    assert load_audit_trail("run_a", station_id="St1") is None


# --- a missing anchor: reported, not refused, unless the site opts in ----------


def test_a_run_with_no_anchor_row_still_verifies_by_default(root) -> None:
    """A restored or imported run has no anchor through no fault of its own."""
    _station(root, "St1")
    _write(root, "St1", "run_a")
    _write(root, "St1", "run_a")
    _delete_anchor_row("St1", "run_a")

    assert requires_audit_anchor() is False
    assert get_audit_trail_head(station_id="St1", run_id="run_a") is None
    assert load_audit_trail_verified("run_a", station_id="St1")["run_id"] == "run_a"
    assert load_audit_trail("run_a", station_id="St1") is not None


def test_a_missing_anchor_is_refused_when_the_site_asks_for_that(root, monkeypatch) -> None:
    _station(root, "St1")
    _write(root, "St1", "run_a")
    _delete_anchor_row("St1", "run_a")

    monkeypatch.setenv(_REQUIRE_ENV, "1")
    assert requires_audit_anchor() is True
    with pytest.raises(AuditIntegrityError, match="No audit trail anchor"):
        load_audit_trail_verified("run_a", station_id="St1")


def test_an_install_with_no_team_db_is_not_given_one_by_a_read(root) -> None:
    """Reading the anchor must not create ``_team.db`` on a single-station install."""
    _station(root, "St1")
    assert get_audit_trail_head(station_id="St1", run_id="never_written") is None
    assert list_audit_trail_heads() == []
    assert audit_runs_missing_their_log() == []
    assert not (root / "workspaces" / "_team.db").exists()


# --- scope: copies outside the run tree are not anchored ----------------------


def test_a_log_outside_the_run_tree_is_neither_anchored_nor_judged(root, tmp_path) -> None:
    """A temp or exported copy carries the same run_id; anchoring it would poison the run."""
    _station(root, "St1")
    _write(root, "St1", "run_a")
    before = get_audit_trail_head(station_id="St1", run_id="run_a")

    copy_dir = tmp_path / "elsewhere" / "run_a"
    copy_dir.mkdir(parents=True)
    with active_station_context("St1"):
        clear_paths_cache()
        write_audit_trail(copy_dir, _CONFIG)

    after = get_audit_trail_head(station_id="St1", run_id="run_a")
    assert after == before
    # and the copy's own log is self-consistent
    assert json.loads((copy_dir / "audit.jsonl").read_text(encoding="utf-8").splitlines()[0])
