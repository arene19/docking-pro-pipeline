"""Review 10#9 follow-up: the log's order, length and tail are signed, not just each line.

PR #49 made every line of ``audit.jsonl`` verify instead of only the last one,
and its own docstring recorded what that still left open: "Lines removed from
the end of the log are not detected." Because each record's HMAC covers only
that record, deletion from the middle and reordering were undetected too --
the file said nothing about which line came first or how many there were.

Each case below edits a log that every line-level check still passes, so each
test fails without the chain and the head pointer.

Imports stay on the ``compliance.audit_trail`` / ``docking_pro.paths`` side:
anything reaching ``docking_pro.api.job_store`` needs ``fcntl`` and would error
at collection on Windows, where a collection error cannot report a regression.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from docking_pro.compliance.audit_trail import (
    AuditIntegrityError,
    _audit_head_path,
    export_audit_certificate_pdf_bytes,
    load_audit_trail,
    load_audit_trail_verified,
    write_audit_trail,
)
from docking_pro.paths import clear_paths_cache, get_project_root

_RUN_ID = "run_chain"


@pytest.fixture
def run_dir(tmp_path, monkeypatch) -> Path:
    """A project root with one run folder, no station active."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.delenv("DOCKING_PRO_STATION", raising=False)
    get_project_root.cache_clear()
    clear_paths_cache()
    path = tmp_path / "runs" / _RUN_ID
    path.mkdir(parents=True)
    yield path
    get_project_root.cache_clear()
    clear_paths_cache()


def _config(name: str) -> dict[str, object]:
    return {
        "project_name": name,
        "ligands": {"ethanol": {"smiles": "CCO"}},
        "receptors": {},
        "docking_params": {"exhaustiveness": 8},
    }


def _append(run_dir: Path, name: str) -> Path:
    return write_audit_trail(run_dir, _config(name))


def _lines(log: Path) -> list[str]:
    return log.read_text(encoding="utf-8").splitlines()


def _rewrite(log: Path, lines: list[str]) -> None:
    log.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")


def _project_name(record: dict) -> str:
    return (record.get("inputs") or {}).get("project_name")


def _assert_every_line_still_verifies(log: Path) -> None:
    """The damage under test must not be catchable by PR #49's per-line check."""
    from docking_pro.compliance.audit_trail import _verify_record

    for line in _lines(log):
        envelope = json.loads(line)
        _verify_record(envelope["record"], envelope["hmac"])


def _assert_refused(match: str) -> None:
    with pytest.raises(AuditIntegrityError, match=match):
        load_audit_trail_verified(_RUN_ID)
    assert load_audit_trail(_RUN_ID) is None
    assert export_audit_certificate_pdf_bytes(_RUN_ID) == b""


def test_three_appends_verify_and_the_newest_record_wins(run_dir) -> None:
    _append(run_dir, "first")
    _append(run_dir, "second")
    log = _append(run_dir, "third")

    assert len(_lines(log)) == 3
    assert _project_name(load_audit_trail_verified(_RUN_ID)) == "third"
    assert export_audit_certificate_pdf_bytes(_RUN_ID).startswith(b"%PDF")


def test_tail_truncation_is_refused(run_dir) -> None:
    """Case 1: drop the newest lines, leaving an older record as the latest."""
    _append(run_dir, "first")
    _append(run_dir, "second")
    log = _append(run_dir, "third")

    _rewrite(log, _lines(log)[:1])

    _assert_every_line_still_verifies(log)
    _assert_refused("removed from the end")


def test_middle_deletion_is_refused(run_dir) -> None:
    """Case 2: drop a record from the middle and keep the newest one."""
    _append(run_dir, "first")
    _append(run_dir, "second")
    log = _append(run_dir, "third")
    first, _second, third = _lines(log)

    _rewrite(log, [first, third])

    _assert_every_line_still_verifies(log)
    _assert_refused("out of sequence|does not chain")


def test_reordering_is_refused(run_dir) -> None:
    """Case 3: swap two records so a different one reads as the latest."""
    _append(run_dir, "first")
    log = _append(run_dir, "second")
    first, second = _lines(log)

    _rewrite(log, [second, first])

    _assert_every_line_still_verifies(log)
    assert _project_name(json.loads(_lines(log)[-1])["record"]) == "first"
    _assert_refused("out of sequence|does not chain")


def test_duplicating_the_newest_line_is_refused(run_dir) -> None:
    """A replayed line is a reorder with extra steps: two lines claim one position."""
    log = _append(run_dir, "first")
    only = _lines(log)[0]

    _rewrite(log, [only, only])

    _assert_every_line_still_verifies(log)
    _assert_refused("out of sequence")


def test_deleting_the_head_pointer_is_refused(run_dir) -> None:
    """The pointer is what catches truncation, so losing it fails the log."""
    log = _append(run_dir, "first")
    _audit_head_path(log).unlink()

    _assert_every_line_still_verifies(log)
    _assert_refused("head pointer is missing")


def test_head_pointer_cannot_be_rewritten_to_match_a_shortened_log(run_dir) -> None:
    """Forging a shorter count needs the HMAC key, which the tamperer does not have."""
    _append(run_dir, "first")
    log = _append(run_dir, "second")
    head_path = _audit_head_path(log)
    head = json.loads(head_path.read_text(encoding="utf-8"))

    first = _lines(log)[0]
    head["record"]["count"] = 1
    head["record"]["last_hmac"] = json.loads(first)["hmac"]
    head_path.write_text(json.dumps(head), encoding="utf-8")
    _rewrite(log, [first])

    _assert_refused("head pointer failed integrity verification")


def test_head_pointer_from_another_run_is_refused(run_dir, tmp_path) -> None:
    """A correctly signed pointer still only counts for the run it was written for."""
    other = tmp_path / "runs" / "run_other"
    other.mkdir(parents=True)
    _append(other, "other")
    log = _append(run_dir, "first")

    _audit_head_path(log).write_text(
        _audit_head_path(other / "audit.jsonl").read_text(encoding="utf-8"), encoding="utf-8"
    )

    _assert_refused("head pointer was written for a different run")


def test_a_log_written_before_the_chain_existed_still_loads(run_dir) -> None:
    """Back-compat: an unchained log from an earlier version keeps verifying.

    Rejecting it would make ``load_audit_trail`` return None on every existing
    install, which reads as "this run has no audit trail at all".
    """
    log = _append(run_dir, "legacy")
    legacy = _strip_chain(log)

    assert _project_name(load_audit_trail_verified(_RUN_ID)) == "legacy"
    assert load_audit_trail(_RUN_ID) is not None
    assert "chain" not in json.loads(legacy[0])["record"]


def test_a_new_record_chains_onto_an_unchained_tail(run_dir) -> None:
    """Append path: the first chained line binds the legacy line before it."""
    log = _append(run_dir, "legacy")
    legacy = _strip_chain(log)
    _append(run_dir, "after_upgrade")

    first, second = _lines(log)
    assert "chain" not in json.loads(first)["record"]
    chain = json.loads(second)["record"]["chain"]
    assert chain == {"seq": 2, "prev_hmac": json.loads(legacy[0])["hmac"]}
    assert _project_name(load_audit_trail_verified(_RUN_ID)) == "after_upgrade"

    # ...and the legacy prefix is now covered: dropping it breaks the chain.
    _rewrite(log, [second])
    _assert_refused("out of sequence|does not chain")


def test_an_unchained_line_appended_after_a_chained_one_is_refused(run_dir) -> None:
    """Chaining cannot be switched back off part-way through a log."""
    log = _append(run_dir, "chained")
    chained = _lines(log)[0]
    legacy = _unchained_line("downgrade")

    _rewrite(log, [chained, legacy])

    _assert_every_line_still_verifies(log)
    _assert_refused("unchained but follows a chained line")


def _strip_chain(log: Path) -> list[str]:
    """Rewrite ``log`` as the pre-chain format: no chain block, no head pointer.

    Re-signs each record so the result is exactly what an earlier version
    wrote, not a tampered file.

    That includes the ``_team.db`` anchor row: an earlier version wrote no
    anchor either, and a run folder that predates the anchor table has none.
    Leaving the row behind would make this a *tampered* file rather than a
    legacy one -- re-signing changes each record's HMAC, so the row would name
    a tail the rewritten log no longer has, which is exactly the edit the
    anchor exists to refuse.
    """
    from docking_pro.compliance.audit_trail import _canonical_json, _sign_record

    rewritten = []
    for line in _lines(log):
        record = json.loads(line)["record"]
        record.pop("chain", None)
        rewritten.append(_canonical_json({"record": record, "hmac": _sign_record(record)}))
    _rewrite(log, rewritten)
    _audit_head_path(log).unlink(missing_ok=True)
    _forget_anchor_row(log)
    return rewritten


def _forget_anchor_row(log: Path) -> None:
    """Drop the anchor row for ``log``'s run, as a pre-anchor install would have."""
    import sqlite3

    from docking_pro.db.workspace_db import team_db_path

    if not team_db_path().is_file():
        return
    with sqlite3.connect(team_db_path()) as conn:
        conn.execute("DELETE FROM audit_trail_heads WHERE run_id = ?", (log.parent.name,))


def _unchained_line(name: str) -> str:
    """A validly signed record that carries no chain block."""
    from docking_pro.compliance.audit_trail import _canonical_json, _sign_record

    record = {
        "generated_at": "2026-12-22T00:00:00+00:00",
        "run_id": _RUN_ID,
        "station_id": None,
        "inputs": {"project_name": name},
        "hashes": {},
    }
    return _canonical_json({"record": record, "hmac": _sign_record(record)})
