"""What a run says when its own bookkeeping fails.

Why this file exists
--------------------
Branch coverage over ``pipeline/orchestrator.py`` (container run at ``168b905``,
3857 passed) puts the module at 77% and every one of these at **zero**:

* ``_upsert_run_status``'s retry and its "could not persist team run record"
  disclosure (lines 492-504);
* the three ``except Exception`` handlers that swallow a failing audit event, a
  failing webhook and a failing ELN push (523-524, 535-536, 545-546);
* both error paths of ``_append_manifest_warning`` (458-460, 467-468).

Those handlers are the difference between "one integration is down" and "the
run is lost", and the run-record one is a trust surface in its own right: the
warning it appends goes into ``manifest.json``, which
``report_export.build_run_caveats`` reads back into the Run Caveats of the PDF,
the CSV, the Excel workbook and the methods paragraph.  So a lab whose team
database was unreachable learns it from the report, not from a log line that
died with the process — which is the same mechanism, and the same reason, as
the D7 tier-downgrade disclosure.

The asymmetry between the two groups is deliberate and is recorded here rather
than argued: a failed run-record write reaches the artefact, while a failed
audit event, webhook or ELN push is logged and nothing else.  On an Enterprise
install the audit one is arguably the most consequential of the three.  These
tests pin the behaviour that exists; whether the audit failure should also be
disclosed is a question for whoever owns the compliance story.

``_manifest_status`` is not tested here — ``tests/test_orchestrator_manifest.py``
covers all four of its outcomes.  One note from the same measurement: its
fifth line, ``if pipeline_error: return "completed_with_errors"`` after the
``any_rows`` check, cannot be reached, because both earlier branches already
return on a truthy ``pipeline_error``.  Coverage reports it unentered because
it is dead, not because nothing exercises it.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from docking_pro.compliance import audit_events
from docking_pro.pipeline import orchestrator as orch

RUN_ID = "run_failure_disclosure"
PROJECT = "Failure Disclosure"


@pytest.fixture()
def run_dir(monkeypatch, tmp_path) -> Path:
    """A station with one finished run, isolated from the repo."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_STATION", "FailureDisclosure")
    monkeypatch.delenv("DOCKING_PRO_TIER", raising=False)
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("FailureDisclosure")
    directory = tmp_path / "workspaces" / "FailureDisclosure" / "runs" / RUN_ID
    directory.mkdir(parents=True)
    (directory / "manifest.json").write_text(
        json.dumps({"run_id": RUN_ID, "status": "completed", "warnings": []}),
        encoding="utf-8",
    )
    yield directory
    get_project_root.cache_clear()
    clear_paths_cache()


def _quiet_integrations(monkeypatch) -> None:
    """Silence the three fire-and-forget integrations so one test probes one thing."""
    # The audit seam moved: the orchestrator now calls
    # ``record_audit_event_best_effort``, which owns the swallow and honours
    # DOCKING_PRO_AUDIT_STRICT, instead of wrapping the primitive in a local
    # try/except. See tests/test_audit_strict_is_honoured.py.
    monkeypatch.setattr(orch, "record_audit_event_best_effort", lambda *a, **k: None)
    monkeypatch.setattr(orch, "maybe_notify_run_webhook", lambda **k: None)
    monkeypatch.setattr(orch, "maybe_push_eln_hits", lambda **k: None)


def _manifest(run_dir: Path) -> dict:
    return json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))


# ------------------------------------------- the run record, which is disclosed


def test_a_run_record_that_cannot_be_persisted_reaches_the_run_caveats(
    monkeypatch, run_dir
) -> None:
    """A team database that is down must be visible on the exported report.

    ``_upsert_run_status`` retries once and then writes the failure into the
    manifest's ``warnings``. This asserts the whole path, including that
    ``build_run_caveats`` reads it back — a warning in the manifest that no
    export surface picks up would be the same as no warning at all.
    """
    _quiet_integrations(monkeypatch)
    attempts: list[str] = []

    def unreachable(**kwargs):
        attempts.append(str(kwargs.get("status")))
        raise RuntimeError("database is locked")

    monkeypatch.setattr(orch, "upsert_run_record", unreachable)

    orch._upsert_run_status(
        run_id=RUN_ID,
        project_name=PROJECT,
        status="completed",
        manifest_path=str(run_dir / "manifest.json"),
    )

    assert attempts == ["completed", "completed"], "the upsert is meant to be retried once"
    warnings = _manifest(run_dir)["warnings"]
    assert any("Could not persist team run record (completed)" in w for w in warnings), warnings

    from docking_pro.export.report_export import build_run_caveats, run_caveats_lines

    lines = run_caveats_lines(build_run_caveats(RUN_ID))
    assert any("Could not persist team run record" in line for line in lines), lines


def test_the_disclosure_is_not_duplicated_when_the_same_failure_repeats(
    monkeypatch, run_dir
) -> None:
    """``_append_manifest_warning`` de-duplicates, so a retry storm is one line."""
    _quiet_integrations(monkeypatch)

    def unreachable(**kwargs):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(orch, "upsert_run_record", unreachable)
    for _ in range(3):
        orch._upsert_run_status(
            run_id=RUN_ID,
            project_name=PROJECT,
            status="completed",
            manifest_path=str(run_dir / "manifest.json"),
        )

    warnings = _manifest(run_dir)["warnings"]
    matching = [w for w in warnings if "Could not persist team run record" in w]
    assert len(matching) == 1, warnings


# --------------------------------- the three integrations, which are logged only


#: Where each integration is patched. The audit one is patched at the PRIMITIVE
#: in ``compliance.audit_events`` rather than on the orchestrator, because the
#: orchestrator no longer holds a try/except of its own: the swallow lives in
#: ``record_audit_event_best_effort``. Patching the helper itself would replace
#: the code under test with a raiser and prove nothing. Patching the primitive
#: drives the real helper, which is what the run actually depends on.
_INTEGRATION_SEAMS = {
    "record_audit_event": (audit_events, "record_audit_event"),
    "maybe_notify_run_webhook": (orch, "maybe_notify_run_webhook"),
    "maybe_push_eln_hits": (orch, "maybe_push_eln_hits"),
}


@pytest.mark.parametrize(
    "attribute",
    ["record_audit_event", "maybe_notify_run_webhook", "maybe_push_eln_hits"],
)
def test_a_broken_integration_does_not_take_the_run_down(
    monkeypatch, run_dir, attribute: str, caplog
) -> None:
    """One failing integration must not stop the others or raise at the caller.

    ``_upsert_run_status`` is called from the orchestrator's ``finally``-adjacent
    paths, including the ones that run while a cancelled or failed run is being
    written up. An exception escaping here would replace the real outcome of the
    run with a crash in its bookkeeping.
    """
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setattr(orch, "upsert_run_record", lambda **k: None)
    called: list[str] = []
    for name in ("record_audit_event", "maybe_notify_run_webhook", "maybe_push_eln_hits"):
        if name == attribute:
            continue

        def ok(*a, _name=name, **k):
            called.append(_name)

        target, attr = _INTEGRATION_SEAMS[name]
        monkeypatch.setattr(target, attr, ok)

    def broken(*a, **k):
        raise RuntimeError(f"{attribute} is unavailable")

    target, attr = _INTEGRATION_SEAMS[attribute]
    monkeypatch.setattr(target, attr, broken)

    with caplog.at_level("WARNING"):
        orch._upsert_run_status(
            run_id=RUN_ID,
            project_name=PROJECT,
            status="failed",
            manifest_path=str(run_dir / "manifest.json"),
        )

    expected = [
        n
        for n in ("record_audit_event", "maybe_notify_run_webhook", "maybe_push_eln_hits")
        if n != attribute
    ]
    assert called == expected, f"a failing {attribute} stopped the others: ran {called}"
    assert any(attribute.split("_")[-1] in record.message.lower() or "could not" in record.message.lower()
               for record in caplog.records), "the failure was swallowed without a log line"


# ------------------------------------------ appending a warning that cannot land


def test_a_manifest_that_is_not_json_does_not_break_the_warning_append(run_dir) -> None:
    (run_dir / "manifest.json").write_text("{not json", encoding="utf-8")

    orch._append_manifest_warning(str(run_dir / "manifest.json"), "something to say")

    assert (run_dir / "manifest.json").read_text(encoding="utf-8") == "{not json"


def test_a_manifest_that_cannot_be_written_does_not_break_the_warning_append(
    monkeypatch, run_dir
) -> None:
    def refuse(*a, **k):
        raise OSError(30, "Read-only file system")

    monkeypatch.setattr(orch, "write_run_manifest", refuse)

    orch._append_manifest_warning(str(run_dir / "manifest.json"), "something to say")

    assert _manifest(run_dir)["warnings"] == []


def test_a_missing_manifest_is_not_created_by_a_warning(run_dir) -> None:
    """A warning is a note on a run, never the thing that invents the run."""
    absent = run_dir.parent / "run_that_never_was" / "manifest.json"

    orch._append_manifest_warning(str(absent), "something to say")

    assert not absent.exists()


# ------------------------------------- strict mode, and the one place it yields
#
# This file's header left a question open: "whether the audit failure should
# also be disclosed is a question for whoever owns the compliance story." The
# answer is DOCKING_PRO_AUDIT_STRICT, and these two tests are where it meets the
# contract the file already pins. Strict exists so a lost audit record cannot
# pass as a recorded one, so it propagates -- except on the path this file's own
# test names: `_upsert_run_status` is called while a cancelled or failed run is
# being written up, and "an exception escaping here would replace the real
# outcome of the run with a crash in its bookkeeping". Measured on that handler:
# with the audit write raising under strict, the caller sees the audit error,
# the original survives only as __context__, and the pipeline outcome dict is
# EMPTY -- the run reports no status at all. Strict must not cost the failure
# record it was protecting, so the failure path logs instead, and says it did.


def test_strict_does_not_cost_a_failed_run_its_own_record(
    monkeypatch, run_dir, caplog
) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_AUDIT_STRICT", "1")
    monkeypatch.setattr(orch, "upsert_run_record", lambda **k: None)
    monkeypatch.setattr(orch, "maybe_notify_run_webhook", lambda **k: None)
    monkeypatch.setattr(orch, "maybe_push_eln_hits", lambda **k: None)

    def broken(*a, **k):
        raise RuntimeError("audit store unavailable")

    monkeypatch.setattr(audit_events, "record_audit_event", broken)

    with caplog.at_level("WARNING"):
        orch._upsert_run_status(  # must not raise
            run_id=RUN_ID,
            project_name=PROJECT,
            status="failed",
            manifest_path=str(run_dir / "manifest.json"),
        )

    assert "may_raise=False" in caplog.text, (
        "a strict failure suppressed here must say it was suppressed, or it is "
        "indistinguishable from strict not being set"
    )


def test_strict_still_propagates_when_the_run_is_not_already_failing(
    monkeypatch, run_dir
) -> None:
    """The exemption is the failure path, not strict mode in general."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_AUDIT_STRICT", "1")
    monkeypatch.setattr(orch, "upsert_run_record", lambda **k: None)
    monkeypatch.setattr(orch, "maybe_notify_run_webhook", lambda **k: None)
    monkeypatch.setattr(orch, "maybe_push_eln_hits", lambda **k: None)

    def broken(*a, **k):
        raise RuntimeError("audit store unavailable")

    monkeypatch.setattr(audit_events, "record_audit_event", broken)

    with pytest.raises(RuntimeError, match="audit store unavailable"):
        orch._upsert_run_status(
            run_id=RUN_ID,
            project_name=PROJECT,
            status="completed",
            manifest_path=str(run_dir / "manifest.json"),
        )
