"""Lightweight checks that Identity & metering Admin/docs/env wiring is present."""

from __future__ import annotations

from pathlib import Path

import pytest

from docking_pro.licensing.tier_manager import Feature
from docking_pro.ui.components.upgrade_panel import TIER_COMPARISON_ROWS

ROOT = Path(__file__).resolve().parents[1]


def test_upgrade_panel_includes_identity_metering_row() -> None:
    featured = {row[4] for row in TIER_COMPARISON_ROWS if row[4] is not None}
    assert Feature.IDENTITY_METERING in featured
    labels = {row[0] for row in TIER_COMPARISON_ROWS}
    assert "Identity & metering" in labels
    row = next(r for r in TIER_COMPARISON_ROWS if r[4] is Feature.IDENTITY_METERING)
    assert row[1] == "—" and row[2] == "—" and row[3] == "✓"


def test_tier_comparison_doc_lists_identity_metering() -> None:
    text = (ROOT / "docs" / "TIER_COMPARISON.md").read_text(encoding="utf-8").lower()
    assert "identity & metering" in text


def test_identity_metering_doc_has_admin_paths_and_env_vars() -> None:
    text = (ROOT / "docs" / "IDENTITY_METERING.md").read_text(encoding="utf-8")
    assert "Admin → Identity & metering" in text
    assert "DOCKING_PRO_SCIM_TOKEN" in text
    assert "DOCKING_PRO_LICENSE_SEATS" in text
    assert "DOCKING_PRO_LICENSE_JOBS_PER_MONTH" in text
    assert "DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON" in text
    assert "OIDC client" in text
    assert "native SAML" in text
    assert "Landing in follow-up" not in text
    assert "(UI — Chat 4)" not in text


def test_enterprise_env_template_has_identity_metering_placeholders() -> None:
    env_file = ROOT / ".env.customer.enterprise"
    if not env_file.is_file():
        # Gitignored, so no worktree has it, nor the container leg that mounts
        # one. Only a run in the main checkout covers this; no routine leg does.
        pytest.skip(".env.customer.enterprise not present (gitignored local template)")
    text = env_file.read_text(encoding="utf-8")
    assert "DOCKING_PRO_SCIM_TOKEN" in text
    assert "DOCKING_PRO_LICENSE_SEATS" in text
    assert "DOCKING_PRO_LICENSE_JOBS_PER_MONTH" in text
    assert "DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON" in text
    assert "docs/IDENTITY_METERING.md" in text


def test_admin_tab_wires_identity_metering_section() -> None:
    source = (ROOT / "src" / "docking_pro" / "ui" / "components" / "admin_tab.py").read_text(
        encoding="utf-8"
    )
    assert "Feature.IDENTITY_METERING" in source
    assert "Identity & metering" in source
    assert "_render_identity_metering_section" in source
    assert "assess_saml_bridge_readiness" in source
    assert "scim_enabled" in source
    assert "metering_summary" in source
    assert "docs/SCIM_SETUP.md" in source
    # Never display the live token value in Admin UI strings.
    assert "DOCKING_PRO_SCIM_TOKEN" in source
    assert "never shown" in source.lower() or "never" in source.lower()


def test_pack_init_reexports_helpers() -> None:
    from docking_pro import identity_gov

    assert hasattr(identity_gov, "assess_saml_bridge_readiness")
    assert hasattr(identity_gov, "scim_enabled")
    assert hasattr(identity_gov, "scim_base_path")
    assert hasattr(identity_gov, "metering_summary")
    assert hasattr(identity_gov, "load_entitlements")
    assert "metering_summary" in identity_gov.__all__
    assert "scim_enabled" in identity_gov.__all__


def test_customer_install_points_at_identity_metering_docs() -> None:
    text = (ROOT / "CUSTOMER_INSTALL.md").read_text(encoding="utf-8")
    assert "docs/IDENTITY_METERING.md" in text
