"""A Docker-free install has no PoseBusters, and IQ must say so without failing.

Product decision (master chat, 2026-12-28): a non-Docker install shipping with no
PoseBusters is acceptable -- route B's whole premise is a Docker-free Windows
install, and ``posebusters==0.6.5`` is pinned in ``requirements-docker.txt`` and
deliberately omitted from ``requirements.txt``. PoseBusters already behaves
correctly when absent: ``pose_validity`` records ``None`` ("not checked"), never
``True`` (``pose_validity.py:47``). So there is no false claim to fix.

What was not acceptable is that the gap was discoverable **only** by noticing an
absence in a results table. `iqoq` is what a customer's install script asks, so
the gap is named there.

These tests pin both halves: the gap is named, and naming it does not fail the
install.
"""

from __future__ import annotations

import pytest

from docking_pro.compliance.pack import iqoq


def _by_id(checks, check_id):
    matches = [c for c in checks if c.id == check_id]
    assert matches, f"no check with id {check_id!r}; got {[c.id for c in checks]}"
    return matches[0]


@pytest.fixture()
def no_posebusters(monkeypatch):
    monkeypatch.setattr(
        "docking_pro.pipeline.pose_validity.posebusters_available", lambda: False
    )


@pytest.fixture()
def with_posebusters(monkeypatch):
    monkeypatch.setattr(
        "docking_pro.pipeline.pose_validity.posebusters_available", lambda: True
    )


def test_the_gap_is_named_at_all(no_posebusters) -> None:
    check = _by_id(iqoq._iq_critical_packages(), "iq_posebusters")
    assert check.status == "skip"


def test_the_detail_says_what_is_not_checked(no_posebusters) -> None:
    """A lab must not have to infer the consequence from the package name."""
    detail = _by_id(iqoq._iq_critical_packages(), "iq_posebusters").detail
    assert "not checked" in detail, detail
    assert "never" in detail, "the detail must say a missing check is not a pass"
    assert "fallback" in detail, "the detail must say what still runs"


def test_the_detail_says_why_it_is_a_skip_not_a_failure(no_posebusters) -> None:
    """Otherwise the next reader 'fixes' it into a failure and breaks route B."""
    detail = _by_id(iqoq._iq_critical_packages(), "iq_posebusters").detail
    assert "requirements-docker.txt" in detail, detail
    assert "requirements.txt" in detail, detail


def test_naming_the_gap_does_not_fail_the_install(no_posebusters, monkeypatch) -> None:
    """The whole point: a Docker-free install is legitimate and must still pass.

    This is the test that would catch someone grading PoseBusters `fail` by
    analogy with RDKit -- which would refuse every honest route-B install.
    """
    monkeypatch.setattr(iqoq, "write_iqoq_report", lambda *a, **k: None)
    checks = iqoq._iq_critical_packages()
    counts = iqoq._status_counts(checks)
    assert counts["fail"] == 0, counts
    assert counts["skip"] >= 1, counts


def test_it_passes_when_posebusters_is_installed(with_posebusters) -> None:
    check = _by_id(iqoq._iq_critical_packages(), "iq_posebusters")
    assert check.status == "pass"
    assert "posebusters" in check.detail.lower()


def test_it_asks_pose_validity_rather_than_importing_its_own_copy() -> None:
    """Two availability checks is how a report comes to disagree with the pipeline.

    Structural, because the behavioural tests above would pass either way: they
    monkeypatch ``pose_validity.posebusters_available``, which only takes effect
    if that is in fact what `iqoq` calls.
    """
    import inspect
    import re

    src = inspect.getsource(iqoq._iq_posebusters)
    assert "posebusters_available" in src, src
    # A bare ``import posebusters`` statement, not the substring inside
    # ``from ... import posebusters_available`` -- the first needle this test
    # used matched its own correct implementation.
    bare_import = re.search(r"^\s*import\s+posebusters\s*(#.*)?$", src, re.M)
    assert bare_import is None, (
        f"iqoq grew its own posebusters import ({bare_import.group(0).strip()!r}); "
        "it must ask pose_validity instead"
    )
