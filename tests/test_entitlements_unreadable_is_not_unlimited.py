"""A quota that could not be read is not an unlimited quota.

``identity_gov/entitlements.py`` documents the sentinel twice -- the module
docstring says "``0`` / empty / unset -> unlimited for that dimension" and the
dataclass says "``None`` means unlimited for that dimension" -- and then used
``None``/``{}`` as the default for every way reading a CONFIGURED quota can
fail: a path typo, an unmounted volume, a trailing comma, a JSON array where an
object was meant, a seat count spelt in words.

The result, measured by running it on ``origin/main`` 34f5ac9:

    case                                        seats      jobs  metering  enforcing
    the licence as sold (file present, valid)      25       500      True       True
    path typo / wrong mount (file absent)   unlimited unlimited     False      False
    file present, one trailing comma        unlimited unlimited     False      False
    inline JSON, one trailing comma         unlimited unlimited     False      False
    inline JSON that is a list, not object  unlimited unlimited     False      False

    DOCKING_PRO_LICENSE_SEATS=twenty-five -> seats=unlimited, metering_enabled=False
    DOCKING_PRO_LICENSE_SEATS=-5          -> seats=unlimited, metering_enabled=False

    assert_can_add_seat()   -> returned, with 9999 seats in use
    assert_can_start_job()  -> returned, with 9999 jobs in use
    Admin tab              -> "No seat or job quotas configured — unlimited for
                              both dimensions."

Nothing was logged. A 25-seat licence became an unlimited one on a typo, and
nobody could find out. This is the shape PR #159 found in the validation
publisher: a default colliding with a documented sentinel, so that absence of an
input is published as a claim about the world.
"""

from __future__ import annotations

import json

import pytest


@pytest.fixture(autouse=True)
def clean_entitlement_env(monkeypatch):
    for name in (
        "DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON",
        "DOCKING_PRO_LICENSE_SEATS",
        "DOCKING_PRO_LICENSE_JOBS_PER_MONTH",
    ):
        monkeypatch.delenv(name, raising=False)


# --------------------------------------------------------------------------
# the record: unreadable is its own state
# --------------------------------------------------------------------------


def test_nothing_configured_really_is_unlimited(monkeypatch) -> None:
    """The documented case, which must keep working: an old licence key with no
    companion env is genuinely unlimited."""
    from docking_pro.identity_gov.entitlements import load_entitlements

    ent = load_entitlements()
    assert ent.seats is None and ent.jobs_per_month is None
    assert ent.error is None
    assert ent.limits_unknown is False
    assert ent.metering_enabled is False


def test_a_valid_entitlements_file_is_read(monkeypatch, tmp_path) -> None:
    from docking_pro.identity_gov.entitlements import load_entitlements

    path = tmp_path / "entitlements.json"
    path.write_text(
        json.dumps({"seats": 25, "jobs_per_month": 500, "metering": True}),
        encoding="utf-8",
    )
    monkeypatch.setenv("DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON", str(path))

    ent = load_entitlements()
    assert (ent.seats, ent.jobs_per_month) == (25, 500)
    assert ent.limits_unknown is False


#: ``(label, builder)``. The builder takes ``tmp_path`` and returns the value of
#: ``DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON``. A builder rather than a literal
#: because two of these values are JSON with braces in it, which ``str.format``
#: would try to read as replacement fields.
UNREADABLE_CASES = [
    ("path typo / unmounted volume", lambda tmp: str(tmp / "entitlments.json")),
    ("file present, one trailing comma", lambda tmp: str(_write_bad_file(tmp))),
    ("inline JSON, one trailing comma", lambda _tmp: '{"seats": 25,}'),
    ("inline JSON is a list, not an object", lambda _tmp: '[{"seats": 25}]'),
]


def _write_bad_file(tmp):
    path = tmp / "typo.json"
    path.write_text('{"seats": 25, "jobs_per_month": 500,}', encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("label", "builder"), UNREADABLE_CASES, ids=[c[0] for c in UNREADABLE_CASES]
)
def test_an_unreadable_quota_is_unknown_not_unlimited(
    monkeypatch, tmp_path, label, builder
) -> None:
    from docking_pro.identity_gov.entitlements import load_entitlements

    monkeypatch.setenv("DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON", builder(tmp_path))

    ent = load_entitlements()
    assert ent.limits_unknown, (
        f"{label}: a configured quota that could not be read is reported as "
        "unlimited, which is the documented meaning of a null limit. "
        f"error={ent.error!r}"
    )
    assert ent.error
    assert ent.metering_enabled, (
        f"{label}: metering switched itself off, so neither enforcement point "
        "refuses anything"
    )


@pytest.mark.parametrize("raw", ["twenty-five", "-5", "2 5", "25.0"])
def test_a_scalar_quota_that_is_not_a_number_is_unknown(monkeypatch, raw) -> None:
    from docking_pro.identity_gov.entitlements import load_entitlements

    monkeypatch.setenv("DOCKING_PRO_LICENSE_SEATS", raw)
    ent = load_entitlements()
    assert ent.limits_unknown, f"DOCKING_PRO_LICENSE_SEATS={raw!r} handed out unlimited seats"
    assert ent.seats is None


def test_zero_is_still_unlimited(monkeypatch) -> None:
    """The one sentinel that is deliberate and documented, and must not move."""
    from docking_pro.identity_gov.entitlements import load_entitlements

    monkeypatch.setenv("DOCKING_PRO_LICENSE_SEATS", "0")
    ent = load_entitlements()
    assert ent.seats is None
    assert ent.limits_unknown is False
    assert ent.error is None


def test_the_reason_is_logged(monkeypatch, tmp_path, caplog) -> None:
    """A silent fallback is how this survived; the log line is part of the fix."""
    from docking_pro.identity_gov.entitlements import load_entitlements

    monkeypatch.setenv(
        "DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON", str(tmp_path / "absent.json")
    )
    with caplog.at_level("WARNING"):
        load_entitlements()
    assert "UNKNOWN, not unlimited" in caplog.text


# --------------------------------------------------------------------------
# the consumers
# --------------------------------------------------------------------------


@pytest.fixture()
def enterprise_metering(monkeypatch):
    from docking_pro.identity_gov import metering

    monkeypatch.setattr(metering, "_metering_feature_on", lambda: True)
    monkeypatch.setattr(metering, "count_billable_seats", lambda: 9999)
    monkeypatch.setattr(metering, "count_jobs_this_utc_month", lambda: 9999)
    return metering


def test_enforcement_stays_active_when_the_quota_cannot_be_read(
    monkeypatch, tmp_path, enterprise_metering
) -> None:
    monkeypatch.setenv(
        "DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON", str(tmp_path / "absent.json")
    )
    assert enterprise_metering.metering_enforcement_active() is True, (
        "a path typo disabled licence metering outright"
    )


def test_adding_a_billable_seat_is_refused(monkeypatch, tmp_path, enterprise_metering) -> None:
    monkeypatch.setenv(
        "DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON", str(tmp_path / "absent.json")
    )
    with pytest.raises(PermissionError, match="cannot be determined"):
        enterprise_metering.assert_can_add_seat()


def test_starting_a_job_is_allowed_but_loud(
    monkeypatch, tmp_path, enterprise_metering, caplog
) -> None:
    """Deliberately not a refusal: this runs on every pipeline start, and an
    outage is the wrong price for a typo. The asymmetry with the seat gate is
    intentional and is stated in metering.py."""
    monkeypatch.setenv(
        "DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON", str(tmp_path / "absent.json")
    )
    with caplog.at_level("WARNING"):
        enterprise_metering.assert_can_start_job()  # must not raise
    assert "cannot be determined" in caplog.text


def test_the_summary_does_not_present_unknown_as_unlimited(
    monkeypatch, tmp_path, enterprise_metering
) -> None:
    monkeypatch.setenv(
        "DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON", str(tmp_path / "absent.json")
    )
    summary = enterprise_metering.metering_summary()
    assert summary["limits_unknown"] is True
    assert summary["limits_error"]
    assert summary["seats_limit"] is None  # unchanged shape for existing readers


def test_real_limits_still_refuse_at_the_limit(monkeypatch, tmp_path, enterprise_metering) -> None:
    """The fix must not have turned enforcement into a no-op the other way."""
    path = tmp_path / "entitlements.json"
    path.write_text(json.dumps({"seats": 3, "jobs_per_month": 10}), encoding="utf-8")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON", str(path))
    with pytest.raises(PermissionError, match="seat limit reached"):
        enterprise_metering.assert_can_add_seat()
    with pytest.raises(PermissionError, match="job limit reached"):
        enterprise_metering.assert_can_start_job()


# --------------------------------------------------------------------------
# what the admin sees
# --------------------------------------------------------------------------


def test_the_metric_tile_says_unknown_not_unlimited() -> None:
    from docking_pro.ui.components.admin_tab import _format_quota

    assert _format_quota(9, None, unknown=True) == "9 / unknown"
    assert _format_quota(9, None) == "9 / unlimited"
    assert _format_quota(9, 25) == "9 / 25"


# --------------------------------------------------------------------------
# the run record: an unmetered run must be distinguishable afterwards
#
# MASTER 2's condition on approving the seat/job asymmetry: a run that proceeded
# under an unreadable quota must not be indistinguishable afterwards from one
# that proceeded under a satisfied quota. A log line is read by nobody and
# rotates; the run record is what anyone asks later.
#
# These exercise the real channel in the real order orchestrator.py uses it:
#   clear_run_warnings()    orchestrator.py:609
#   assert_can_start_job()  orchestrator.py:617
#   consume_run_warnings()  orchestrator.py:1656, passed to the manifest writer
# The final hop -- a run warning reaching manifest.json on disk and the Run
# Caveats every export surface reads -- is covered by the pre-existing
# tests/test_tier_downgrade_disclosure_real_callers.py, which drives the real
# orchestrator through every shipped caller. Not duplicated here.
# --------------------------------------------------------------------------


@pytest.fixture()
def run_warning_channel():
    from docking_pro.pipeline.docking_engine import clear_run_warnings, consume_run_warnings

    clear_run_warnings()
    yield consume_run_warnings
    clear_run_warnings()


def _marked(warnings) -> list[str]:
    from docking_pro.identity_gov.metering import UNMETERED_RUN_MARKER

    return [w for w in (warnings or []) if UNMETERED_RUN_MARKER in w]


def test_an_unmetered_run_is_marked_in_the_run_record(
    monkeypatch, tmp_path, enterprise_metering, run_warning_channel
) -> None:
    monkeypatch.setenv(
        "DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON", str(tmp_path / "absent.json")
    )
    monkeypatch.setattr(enterprise_metering, "count_jobs_this_utc_month", lambda: 1)

    enterprise_metering.assert_can_start_job()

    marked = _marked(run_warning_channel())
    assert marked, "the run record says nothing about having skipped the job quota"
    assert "not counted against any monthly job quota" in marked[0]


def test_a_satisfied_quota_marks_nothing(
    monkeypatch, tmp_path, enterprise_metering, run_warning_channel
) -> None:
    """The negative control. A marker on every run answers no question at all."""
    path = tmp_path / "entitlements.json"
    path.write_text(json.dumps({"seats": 25, "jobs_per_month": 500}), encoding="utf-8")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON", str(path))
    monkeypatch.setattr(enterprise_metering, "count_billable_seats", lambda: 1)
    monkeypatch.setattr(enterprise_metering, "count_jobs_this_utc_month", lambda: 1)

    enterprise_metering.assert_can_start_job()

    assert not _marked(run_warning_channel())


def test_an_unconfigured_licence_marks_nothing(
    monkeypatch, enterprise_metering, run_warning_channel
) -> None:
    """The other negative control: genuinely unlimited is not 'unreadable'."""
    monkeypatch.delenv("DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON", raising=False)
    enterprise_metering.assert_can_start_job()
    assert not _marked(run_warning_channel())


def test_the_marker_prefix_is_stable() -> None:
    """It is the grep that answers "which runs were unmetered?" across manifests.

    Pinned as a literal on purpose: if someone reworded it, every saved manifest
    would stop matching the query and nothing else would fail.
    """
    from docking_pro.identity_gov.metering import UNMETERED_RUN_MARKER

    assert UNMETERED_RUN_MARKER == "Licence quota unreadable:"


def test_marking_cannot_stop_a_run(
    monkeypatch, tmp_path, enterprise_metering, caplog
) -> None:
    """The fallback exists so a blipped mount does not become an outage; the
    marking must not reintroduce one."""
    import docking_pro.pipeline.docking_engine as docking_engine

    def _boom(_message):
        raise RuntimeError("run-warning channel unavailable")

    monkeypatch.setattr(docking_engine, "add_run_warning", _boom)
    monkeypatch.setenv(
        "DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON", str(tmp_path / "absent.json")
    )
    monkeypatch.setattr(enterprise_metering, "count_jobs_this_utc_month", lambda: 1)

    with caplog.at_level("WARNING"):
        enterprise_metering.assert_can_start_job()  # must not raise
    assert "Could not mark this run as unmetered" in caplog.text
