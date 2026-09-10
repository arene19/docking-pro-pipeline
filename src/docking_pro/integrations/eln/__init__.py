"""Enterprise ELN/LIMS connector framework (shared payload + dispatch).

Vendor clients (Benchling, Dotmatics, CDD) register via
:func:`docking_pro.integrations.eln.dispatch.register_connector` at import
time. Auto-discover imports those modules when dispatch runs; missing modules
are ignored until Chats 1–3 land.
"""

from __future__ import annotations

from docking_pro.integrations.eln.base import ElnConnector, ElnPushResult
from docking_pro.integrations.eln.config import (
    list_connector_statuses,
    parse_enabled_connectors,
    probe_connector_connection,
    resolve_enabled_connectors,
)
from docking_pro.integrations.eln.dispatch import (
    get_registered_connectors,
    maybe_push_eln_hits,
    register_connector,
)
from docking_pro.integrations.eln.payload import (
    HitExportPayload,
    HitLigand,
    build_eln_dry_run_payload,
)

__all__ = [
    "ElnConnector",
    "ElnPushResult",
    "HitExportPayload",
    "HitLigand",
    "build_eln_dry_run_payload",
    "get_registered_connectors",
    "list_connector_statuses",
    "maybe_push_eln_hits",
    "parse_enabled_connectors",
    "register_connector",
    "probe_connector_connection",
    "resolve_enabled_connectors",
]
