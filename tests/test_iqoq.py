"""Tests for Compliance pack IQ/OQ kit and evidence bundle."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from docking_pro.compliance.pack.evidence import build_evidence_bundle
from docking_pro.compliance.pack.iqoq import (
    IqCheck,
    OqCheck,
    render_iqoq_markdown,
    run_iq_checks,
    run_oq_checks,
    write_iqoq_report,
)
from docking_pro.paths import get_project_root


@pytest.fixture
def enterprise_tier(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")


@pytest.fixture
def iqoq_workspace(tmp_path, monkeypatch, enterprise_tier):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    yield tmp_path
    get_project_root.cache_clear()


def test_iq_checks_return_structured_results(iqoq_workspace) -> None:
    results = run_iq_checks()
    assert results
    assert all(isinstance(item, IqCheck) for item in results)
    assert all(item.status in {"pass", "fail", "skip"} for item in results)
    ids = {item.id for item in results}
    assert "iq_version" in ids
    assert "iq_audit_round_trip" in ids
    assert "iq_retention_feature" in ids
    version = next(item for item in results if item.id == "iq_version")
    assert version.status == "pass"
    assert version.detail


def test_oq_checks_return_structured_results(iqoq_workspace) -> None:
    results = run_oq_checks()
    assert results
    assert all(isinstance(item, OqCheck) for item in results)
    ids = {item.id for item in results}
    assert "oq_audit_certificate" in ids
    assert "oq_dry_run" in ids
    cert = next(item for item in results if item.id == "oq_audit_certificate")
    assert cert.status == "pass"


def test_render_iqoq_markdown_contains_sections() -> None:
    iq = [
        IqCheck(id="iq_version", title="Version", status="pass", detail="1.0.1"),
    ]
    oq = [
        OqCheck(id="oq_dry_run", title="Dry-run", status="skip", detail="n/a"),
    ]
    md = render_iqoq_markdown(iq, oq)
    assert "Installation Qualification" in md
    assert "Operational Qualification" in md
    assert "iq_version" in md
    assert "Disclaimer" in md or "disclaimer" in md.lower()


def test_write_iqoq_report(iqoq_workspace) -> None:
    report = write_iqoq_report()
    assert report.is_file()
    latest = iqoq_workspace / "workspaces" / "_compliance" / "iqoq" / "iqoq_report_latest.md"
    assert latest.is_file()
    text = latest.read_text(encoding="utf-8")
    assert "Installation Qualification" in text


def test_evidence_zip_contains_expected_members(iqoq_workspace, tmp_path) -> None:
    out = tmp_path / "evidence.zip"
    path = build_evidence_bundle(out)
    assert path.is_file()
    with zipfile.ZipFile(path) as zf:
        names = set(zf.namelist())
    assert "iqoq/iqoq_report.md" in names
    assert "VERSION" in names
    assert "tier.json" in names
    assert "docs/COMPLIANCE_PACK.md" in names
    assert "docs/SCIENTIFIC_LIMITATIONS.md" in names
    assert "sample_audit_certificate.txt" in names
    assert "MANIFEST.json" in names
    # No secrets
    with zipfile.ZipFile(path) as zf:
        tier = zf.read("tier.json").decode("utf-8")
        assert "LICENSE_KEY" not in tier
        assert "HMAC" not in tier.upper() or "secrets_included" in tier


@pytest.mark.parametrize("tier", ["academic", "pro"])
def test_evidence_bundle_feature_gate(monkeypatch, tmp_path, tier: str) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", tier)
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    get_project_root.cache_clear()
    try:
        with pytest.raises(PermissionError, match="COMPLIANCE_PACK"):
            build_evidence_bundle(tmp_path / "denied.zip")
    finally:
        get_project_root.cache_clear()


def test_iq_hmac_fail_in_customer_deploy_without_key(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    monkeypatch.setenv("DOCKING_PRO_DEPLOY", "customer")
    monkeypatch.delenv("DOCKING_PRO_AUDIT_HMAC_KEY", raising=False)
    get_project_root.cache_clear()
    try:
        results = run_iq_checks()
        hmac_check = next(item for item in results if item.id == "iq_audit_hmac_key")
        assert hmac_check.status == "fail"
    finally:
        get_project_root.cache_clear()
