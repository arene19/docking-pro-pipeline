"""Enterprise Identity & metering pack (feature-gated).

Gate pack capabilities with ``Feature.IDENTITY_METERING``. Existing OIDC SSO,
RBAC, and Admin usage dashboard remain under current Enterprise / SSO env
gating and are not reimplemented here.

Preferred Chat imports::

    from docking_pro.identity_gov.saml_bridge import assess_saml_bridge_readiness
    from docking_pro.identity_gov.scim import scim_base_path, scim_enabled
    from docking_pro.identity_gov.entitlements import load_entitlements
    from docking_pro.identity_gov.metering import metering_summary
"""

from __future__ import annotations

from docking_pro.identity_gov.entitlements import LicenseEntitlements, load_entitlements
from docking_pro.identity_gov.metering import (
    assert_can_add_seat,
    assert_can_start_job,
    metering_summary,
)
from docking_pro.identity_gov.saml_bridge import (
    SamlBridgeStatus,
    assess_saml_bridge_readiness,
    checklist_markdown,
)
from docking_pro.identity_gov.scim import (
    assert_scim_can_add_seat,
    scim_base_path,
    scim_enabled,
)

__all__ = [
    "LicenseEntitlements",
    "SamlBridgeStatus",
    "assess_saml_bridge_readiness",
    "assert_can_add_seat",
    "assert_can_start_job",
    "assert_scim_can_add_seat",
    "checklist_markdown",
    "load_entitlements",
    "metering_summary",
    "scim_base_path",
    "scim_enabled",
]
