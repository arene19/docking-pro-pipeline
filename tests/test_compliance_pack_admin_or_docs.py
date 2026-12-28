"""Lightweight checks that Compliance pack Admin/docs/env wiring is present."""

from __future__ import annotations

from pathlib import Path

import pytest

from docking_pro.licensing.tier_manager import Feature
from docking_pro.ui.components.upgrade_panel import TIER_COMPARISON_ROWS

ROOT = Path(__file__).resolve().parents[1]


def test_upgrade_panel_includes_compliance_pack_row() -> None:
    featured = {row[4] for row in TIER_COMPARISON_ROWS if row[4] is not None}
    assert Feature.COMPLIANCE_PACK in featured
    labels = {row[0] for row in TIER_COMPARISON_ROWS}
    assert "Compliance & validation pack" in labels
    row = next(r for r in TIER_COMPARISON_ROWS if r[4] is Feature.COMPLIANCE_PACK)
    assert row[1] == "—" and row[2] == "—" and row[3] == "✓"


def test_tier_comparison_doc_lists_compliance_pack() -> None:
    text = (ROOT / "docs" / "TIER_COMPARISON.md").read_text(encoding="utf-8").lower()
    assert "compliance & validation pack" in text


def test_compliance_pack_doc_has_admin_paths_and_env_vars() -> None:
    text = (ROOT / "docs" / "COMPLIANCE_PACK.md").read_text(encoding="utf-8")
    assert "Admin → Compliance & validation pack" in text
    assert "DOCKING_PRO_RETENTION_DAYS" in text
    assert "DOCKING_PRO_AUDIT_EVENT_RETENTION_DAYS" in text
    assert "DOCKING_PRO_AUDIT_HMAC_KEY" in text
    assert "DOCKING_PRO_ESIGN_REAUTH_SECRET" in text
    assert "Landing in follow-up" not in text


def test_enterprise_env_template_has_retention_placeholders() -> None:
    env_file = ROOT / ".env.customer.enterprise"
    if not env_file.is_file():
        # Gitignored, so no worktree has it, nor the container leg that mounts
        # one. Only a run in the main checkout covers this; no routine leg does.
        pytest.skip(".env.customer.enterprise not present (gitignored local template)")
    text = env_file.read_text(encoding="utf-8")
    assert "DOCKING_PRO_AUDIT_HMAC_KEY" in text
    assert "DOCKING_PRO_ESIGN_REAUTH_SECRET" in text
    assert "DOCKING_PRO_RETENTION_DAYS" in text
    assert "DOCKING_PRO_AUDIT_EVENT_RETENTION_DAYS" in text


def test_admin_tab_wires_compliance_pack_section() -> None:
    source = (ROOT / "src" / "docking_pro" / "ui" / "components" / "admin_tab.py").read_text(
        encoding="utf-8"
    )
    assert "Feature.COMPLIANCE_PACK" in source
    assert "Compliance & validation pack" in source
    assert "_render_compliance_pack_section" in source
    assert "Sign audit certificate" in source
    assert "Signing PIN" in source
    assert "ESIGN_REAUTH_SECRET" in source
    assert "Run IQ checks" in source
    assert "Download evidence zip" in source


def test_pack_init_reexports_helpers() -> None:
    from docking_pro.compliance import pack

    assert hasattr(pack, "sign_audit_certificate")
    assert hasattr(pack, "set_legal_hold")
    assert hasattr(pack, "run_iq_checks")
    assert hasattr(pack, "build_evidence_bundle")
    assert hasattr(pack, "ESIGN_REAUTH_SECRET_ENV")
    assert "sign_audit_certificate" in pack.__all__


def test_customer_install_points_at_compliance_docs() -> None:
    text = (ROOT / "CUSTOMER_INSTALL.md").read_text(encoding="utf-8")
    assert "docs/COMPLIANCE_PACK.md" in text
    assert "docs/IQOQ_RUNBOOK.md" in text
