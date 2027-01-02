"""An Installation Qualification must not return success for an install that
cannot run.

``_iq_critical_packages`` graded a missing RDKit as ``skip``, so an IQ run on an
install with no RDKit produced ``IQ summary: pass=1 fail=0 skip=1`` and
``python -m docking_pro.compliance.pack.iqoq --fail-on-fail`` **exited 0**. That
exit code is the machine-readable verdict a customer's install script gates on,
and RDKit is pinned in ``requirements.txt`` and ``requirements-docker.txt``:
every ligand in the product goes through it, so an install without it cannot
prepare a ligand, let alone dock one.

FastAPI is a different case and is deliberately still a ``skip``: the REST API
is a Pro add-on and the desktop/UI install does without it. The two tests below
pin the difference, because grading them the same way is what made the report
wrong.
"""

from __future__ import annotations

import builtins
import sys

import pytest


@pytest.fixture()
def no_rdkit(monkeypatch):
    """RDKit unimportable, exactly as an install that never got the pin is."""
    real_import = builtins.__import__

    def _blocked(name, *args, **kwargs):
        if name == "rdkit" or name.startswith("rdkit."):
            raise ImportError("No module named 'rdkit'")
        return real_import(name, *args, **kwargs)

    for mod in [m for m in list(sys.modules) if m == "rdkit" or m.startswith("rdkit.")]:
        monkeypatch.delitem(sys.modules, mod, raising=False)
    monkeypatch.setattr(builtins, "__import__", _blocked)
    yield


def _by_id(checks, check_id):
    return next(c for c in checks if c.id == check_id)


#: The two packages an install may lack and still qualify (see
#: ``_iq_critical_packages``). How many of them a host has is a fact about the
#: host, not about the grading: a container has both (0 skips), the Docker-free
#: venv has neither (2 skips). A bound like ``skip <= 1`` passed on one and
#: failed on the other while grading identically.
OPTIONAL_PACKAGE_CHECKS = {"iq_fastapi", "iq_posebusters"}


def _assert_only_optional_packages_are_skipped(checks, counts) -> None:
    """What ``skip <= 1`` was standing in for: a missing RDKit must not be
    folded into the skips, and nothing but the optional packages may be one."""
    skipped = {c.id for c in checks if c.status == "skip"}
    assert "iq_rdkit" not in skipped, "a missing RDKit was graded as a skip"
    assert skipped <= OPTIONAL_PACKAGE_CHECKS, (
        f"{sorted(skipped - OPTIONAL_PACKAGE_CHECKS)} graded skip: only "
        f"{sorted(OPTIONAL_PACKAGE_CHECKS)} may be, whichever of them the host lacks"
    )
    assert counts["skip"] == len(skipped)


def test_missing_rdkit_is_a_failure_not_a_skip(no_rdkit) -> None:
    from docking_pro.compliance.pack.iqoq import _iq_critical_packages

    checks = _iq_critical_packages()
    rdkit_check = _by_id(checks, "iq_rdkit")

    assert rdkit_check.status == "fail", (
        "an IQ run on an install with no RDKit reported no failure. RDKit is "
        "pinned in requirements.txt and every ligand goes through it, so the "
        "install cannot dock anything -- and `iqoq --fail-on-fail` exited 0, "
        "which is the verdict a customer's install script reads.\n"
        f"status={rdkit_check.status!r} detail={rdkit_check.detail!r}"
    )
    assert "required" in rdkit_check.detail.lower(), (
        "the detail must say RDKit is required, not merely absent: 'not "
        "available in this environment' reads like an optional extra"
    )


def test_fail_on_fail_exits_nonzero_without_rdkit(no_rdkit, tmp_path) -> None:
    """The exit code, which is the whole point: a script gating on it was told
    the installation qualified."""
    from docking_pro.compliance.pack import iqoq

    code = iqoq.main(["--output-dir", str(tmp_path), "--fail-on-fail"])
    assert code == 1, (
        "`iqoq --fail-on-fail` returned success for an installation with no "
        "RDKit"
    )


def test_the_report_shows_the_failure_in_its_summary(no_rdkit) -> None:
    from docking_pro.compliance.pack.iqoq import (
        _iq_critical_packages,
        _status_counts,
        render_iqoq_markdown,
    )

    checks = _iq_critical_packages()
    counts = _status_counts(checks)
    assert counts["fail"] >= 1
    _assert_only_optional_packages_are_skipped(checks, counts)

    markdown = render_iqoq_markdown(checks, [])
    assert "fail=1" in markdown, markdown.splitlines()[:8]
    assert "`iq_rdkit` | RDKit importable | **fail**" in markdown


def test_missing_fastapi_is_still_a_skip(monkeypatch) -> None:
    """The contrast, and the reason this is not a blanket 'treat absence as
    failure' change: the REST API is a Pro add-on."""
    real_import = builtins.__import__

    def _blocked(name, *args, **kwargs):
        if name == "fastapi" or name.startswith("fastapi."):
            raise ImportError("No module named 'fastapi'")
        return real_import(name, *args, **kwargs)

    for mod in [m for m in list(sys.modules) if m == "fastapi" or m.startswith("fastapi.")]:
        monkeypatch.delitem(sys.modules, mod, raising=False)
    monkeypatch.setattr(builtins, "__import__", _blocked)

    from docking_pro.compliance.pack.iqoq import _iq_critical_packages

    fastapi_check = _by_id(_iq_critical_packages(), "iq_fastapi")
    assert fastapi_check.status == "skip"
    assert "optional" in fastapi_check.detail.lower(), (
        "a skip beside a fail must say why it is a skip"
    )


def test_the_summary_holds_on_a_bare_venv(monkeypatch) -> None:
    """The Docker-free install: no RDKit, no FastAPI, no PoseBusters.

    The summary test above asserted ``skip <= 1``, true wherever at least one of
    the two optional packages is installed and false on a venv with neither,
    where the report is ``pass=0 fail=1 skip=2``. Nothing about the grading
    changed between the two hosts; the bound was a count of the host.
    """
    real_import = builtins.__import__
    absent = ("rdkit", "fastapi", "posebusters")

    def _blocked(name, *args, **kwargs):
        if name in absent or name.startswith(tuple(a + "." for a in absent)):
            raise ImportError(f"No module named {name.split('.')[0]!r}")
        return real_import(name, *args, **kwargs)

    for mod in [m for m in list(sys.modules) if m in absent or m.startswith(tuple(a + "." for a in absent))]:
        monkeypatch.delitem(sys.modules, mod, raising=False)
    monkeypatch.setattr(builtins, "__import__", _blocked)

    from docking_pro.compliance.pack.iqoq import (
        _iq_critical_packages,
        _status_counts,
        render_iqoq_markdown,
    )

    checks = _iq_critical_packages()
    counts = _status_counts(checks)

    assert counts["fail"] == 1 and counts["pass"] == 0
    assert {c.id for c in checks if c.status == "skip"} == OPTIONAL_PACKAGE_CHECKS
    _assert_only_optional_packages_are_skipped(checks, counts)
    assert counts["skip"] == 2

    markdown = render_iqoq_markdown(checks, [])
    assert "pass=0 fail=1 skip=2" in markdown, markdown.splitlines()[:8]


def test_present_rdkit_still_passes() -> None:
    from docking_pro.compliance.pack.iqoq import _iq_critical_packages

    pytest.importorskip("rdkit")
    assert _by_id(_iq_critical_packages(), "iq_rdkit").status == "pass"
