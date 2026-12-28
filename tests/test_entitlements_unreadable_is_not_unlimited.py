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
