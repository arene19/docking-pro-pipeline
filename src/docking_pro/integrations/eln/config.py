"""Resolve which ELN connectors are enabled from environment.

Expected per-connector secrets (implemented in Chats 1–3; documented here only):

  Benchling (key ``benchling``):
    DOCKING_PRO_BENCHLING_BASE_URL
    DOCKING_PRO_BENCHLING_API_KEY
    DOCKING_PRO_BENCHLING_PROJECT_ID          (optional)
    DOCKING_PRO_BENCHLING_SCHEMA_ID / ASSAY_ID

  Dotmatics (key ``dotmatics``):
    DOCKING_PRO_DOTMATICS_BASE_URL
    DOCKING_PRO_DOTMATICS_API_TOKEN           (or USER + PASSWORD)
    DOCKING_PRO_DOTMATICS_STUDY_ID / PROJECT_ID
    DOCKING_PRO_DOTMATICS_ENDPOINT_PATH       (optional)

  CDD Vault (key ``cdd``):
    DOCKING_PRO_CDD_BASE_URL
    DOCKING_PRO_CDD_API_KEY
    DOCKING_PRO_CDD_VAULT_ID
    DOCKING_PRO_CDD_PROTOCOL_ID / READOUT_DEFINITION
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

ELN_ENABLED_ENV = "DOCKING_PRO_ELN_ENABLED"

# Canonical connector keys Chats 1–3 register under.
KNOWN_CONNECTOR_KEYS = frozenset({"benchling", "dotmatics", "cdd"})

# Display labels and required env vars for Admin / docs (never include secret values).
CONNECTOR_DISPLAY_NAMES: dict[str, str] = {
    "benchling": "Benchling",
    "dotmatics": "Dotmatics",
    "cdd": "CDD Vault",
}

CONNECTOR_REQUIRED_ENV_VARS: dict[str, tuple[str, ...]] = {
    "benchling": (
        "DOCKING_PRO_BENCHLING_BASE_URL",
        "DOCKING_PRO_BENCHLING_API_KEY",
        "DOCKING_PRO_BENCHLING_SCHEMA_ID (or DOCKING_PRO_BENCHLING_ASSAY_ID)",
    ),
    "dotmatics": (
        "DOCKING_PRO_DOTMATICS_BASE_URL",
        "DOCKING_PRO_DOTMATICS_API_TOKEN (or USER + PASSWORD)",
        "DOCKING_PRO_DOTMATICS_STUDY_ID (or PROJECT_ID)",
    ),
    "cdd": (
        "DOCKING_PRO_CDD_API_KEY",
        "DOCKING_PRO_CDD_VAULT_ID",
        "DOCKING_PRO_CDD_PROTOCOL_ID",
        "DOCKING_PRO_CDD_READOUT_DEFINITION",
    ),
}

CONNECTOR_OPTIONAL_ENV_VARS: dict[str, tuple[str, ...]] = {
    "benchling": ("DOCKING_PRO_BENCHLING_PROJECT_ID",),
    "dotmatics": (
        "DOCKING_PRO_DOTMATICS_ENDPOINT_PATH",
        "DOCKING_PRO_DOTMATICS_FIELD_MAP",
    ),
    "cdd": ("DOCKING_PRO_CDD_BASE_URL",),
}


@dataclass(frozen=True)
class ElnConnectorStatus:
    """Admin-safe status for one connector (no secret values)."""

    key: str
    display_name: str
    enabled: bool
    registered: bool
    configured: bool
    required_env_vars: tuple[str, ...]
    optional_env_vars: tuple[str, ...]


@dataclass(frozen=True)
class ElnConnectionTestResult:
    """Outcome of an Admin "Test connection" action (config validate ± dry ping)."""

    ok: bool
    message: str
    pinged: bool = False


def parse_enabled_connectors(raw: str | None = None) -> list[str]:
    """Parse ``DOCKING_PRO_ELN_ENABLED`` comma list into ordered unique keys.

    Empty / unset → no connectors. Unknown names are kept (forward-compatible)
    but stripped of whitespace and lowercased.
    """
    value = raw if raw is not None else os.environ.get(ELN_ENABLED_ENV, "")
    seen: set[str] = set()
    ordered: list[str] = []
    for part in str(value or "").split(","):
        key = part.strip().lower()
        if not key or key in seen:
            continue
        seen.add(key)
        ordered.append(key)
    return ordered


def resolve_enabled_connectors() -> list[str]:
    """Return enabled connector keys from the current environment."""
    return parse_enabled_connectors()


def setup_caption_for(key: str) -> str:
    """Short setup caption listing required (and optional) env vars for a connector."""
    normalized = str(key or "").strip().lower()
    required = CONNECTOR_REQUIRED_ENV_VARS.get(normalized)
    if required is None:
        return f"Unknown connector `{normalized}` — set vendor env vars, then add it to `{ELN_ENABLED_ENV}`."
    lines = [
        f"**Required:** {', '.join(required)}",
    ]
    optional = CONNECTOR_OPTIONAL_ENV_VARS.get(normalized) or ()
    if optional:
        lines.append(f"**Optional:** {', '.join(optional)}")
    return " ".join(lines)


def list_connector_statuses() -> list[ElnConnectorStatus]:
    """Return Admin-safe status rows for known + currently enabled connectors.

    Never includes secret values — only booleans and env var *names*.
    """
    from docking_pro.integrations.eln.dispatch import get_registered_connectors

    enabled = set(resolve_enabled_connectors())
    registry = get_registered_connectors()
    keys = sorted(KNOWN_CONNECTOR_KEYS | enabled | set(registry.keys()))
    rows: list[ElnConnectorStatus] = []
    for key in keys:
        connector = registry.get(key)
        configured = False
        if connector is not None:
            try:
                configured = bool(connector.is_configured())
            except Exception:
                configured = False
        rows.append(
            ElnConnectorStatus(
                key=key,
                display_name=CONNECTOR_DISPLAY_NAMES.get(key, key),
                enabled=key in enabled,
                registered=connector is not None,
                configured=configured,
                required_env_vars=CONNECTOR_REQUIRED_ENV_VARS.get(key, ()),
                optional_env_vars=CONNECTOR_OPTIONAL_ENV_VARS.get(key, ()),
            )
        )
    return rows


def _call_optional_ping(connector: Any) -> tuple[bool, str] | None:
    """If the connector exposes ``health`` / ``ping`` / ``test_connection``, call it.

    Returns ``(ok, message)`` when a dry ping ran, or ``None`` when none exists.
    """
    for method_name in ("health", "ping", "test_connection"):
        method = getattr(connector, method_name, None)
        if not callable(method):
            continue
        try:
            outcome = method()
        except Exception as exc:
            return False, f"{method_name}() failed: {exc}"
        if isinstance(outcome, bool):
            return outcome, ("Ping OK." if outcome else f"{method_name}() returned False.")
        if isinstance(outcome, tuple) and len(outcome) >= 2:
            return bool(outcome[0]), str(outcome[1])
        if outcome is None:
            return True, f"{method_name}() completed."
        return True, str(outcome)
    return None


def probe_connector_connection(key: str) -> ElnConnectionTestResult:
    """Validate config (``is_configured``) and optionally dry-ping the connector.

    Does not push hits. Safe for Admin UI — never returns secret values.
    Named ``probe_*`` (not ``test_*``) so pytest does not collect it as a test.
    """
    from docking_pro.integrations.eln.dispatch import get_registered_connectors

    normalized = str(key or "").strip().lower()
    if not normalized:
        return ElnConnectionTestResult(ok=False, message="Connector key is empty.")

    enabled = set(resolve_enabled_connectors())
    registry = get_registered_connectors()
    connector = registry.get(normalized)
    if connector is None:
        return ElnConnectionTestResult(
            ok=False,
            message=f"`{normalized}` is not registered (module missing or failed to import).",
        )
    if normalized not in enabled:
        return ElnConnectionTestResult(
            ok=False,
            message=(
                f"`{normalized}` is registered but not listed in `{ELN_ENABLED_ENV}`. "
                "Add it to the comma-separated enable list, then restart."
            ),
        )
    try:
        configured = bool(connector.is_configured())
    except Exception as exc:
        return ElnConnectionTestResult(ok=False, message=f"is_configured() failed: {exc}")
    if not configured:
        caption = setup_caption_for(normalized)
        return ElnConnectionTestResult(
            ok=False,
            message=f"`{normalized}` is enabled but not fully configured. {caption}",
        )

    ping = _call_optional_ping(connector)
    if ping is None:
        return ElnConnectionTestResult(
            ok=True,
            message=f"`{normalized}` config looks valid (no health/ping method — config check only).",
            pinged=False,
        )
    ok, detail = ping
    return ElnConnectionTestResult(
        ok=ok,
        message=f"`{normalized}`: {detail}",
        pinged=True,
    )
