"""SAML bridge readiness helpers (Chat 1).

Procurement-facing status for IdP **SAML→OIDC bridge** configuration.
Arene Docking remains an OIDC client — there is no native SAML SP here.
See ``docs/SAML_SSO_OPTIONS.md`` Option B and ``docs/SSO_SETUP.md``
§ SAML federation via OIDC bridge.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field

from docking_pro.licensing.tier_manager import Feature, TierManager

# Mirror ``ui/auth.py`` env names (do not import Streamlit auth here).
_SSO_ENABLED = "DOCKING_PRO_SSO_ENABLED"
_SSO_REDIRECT_URI = "DOCKING_PRO_SSO_REDIRECT_URI"
_SSO_COOKIE_SECRET = "DOCKING_PRO_SSO_COOKIE_SECRET"
_SSO_PROVIDER = "DOCKING_PRO_SSO_PROVIDER"
_SSO_PROVIDERS = "DOCKING_PRO_SSO_PROVIDERS"
_SSO_BOOTSTRAP_ADMINS = "DOCKING_PRO_SSO_BOOTSTRAP_ADMINS"

_PROVIDER_SUFFIXES = ("CLIENT_ID", "CLIENT_SECRET", "SERVER_METADATA_URL")
_MIN_COOKIE_SECRET_LEN = 32
_TRUTHY = {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class SamlBridgeStatus:
    """Readiness signals for IdP-side SAML→OIDC bridge (no network calls)."""

    oidc_configured: bool = False
    provider: str | None = None
    redirect_uri_ok: bool = False
    cookie_secret_ok: bool = False
    bootstrap_admins_ok: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        """True when all OIDC bridge env checks pass."""
        return (
            self.oidc_configured
            and self.redirect_uri_ok
            and self.cookie_secret_ok
            and self.bootstrap_admins_ok
        )


def _provider_names(source: Mapping[str, str]) -> list[str]:
    plural = source.get(_SSO_PROVIDERS, "").strip()
    if plural:
        raw_names = plural.split(",")
    else:
        singular = source.get(_SSO_PROVIDER, "").strip()
        raw_names = [singular] if singular else []

    seen: set[str] = set()
    ordered: list[str] = []
    for raw in raw_names:
        name = raw.strip().lower()
        if name and name not in seen:
            seen.add(name)
            ordered.append(name)
    return ordered


def _provider_oidc_ok(source: Mapping[str, str], provider: str) -> tuple[bool, list[str]]:
    prefix = f"DOCKING_PRO_SSO_{provider.upper()}_"
    missing: list[str] = []
    for suffix in _PROVIDER_SUFFIXES:
        key = f"{prefix}{suffix}"
        if not source.get(key, "").strip():
            missing.append(key)
    return (not missing, missing)


def _identity_metering_enabled(tier_manager: TierManager | None = None) -> bool:
    manager = tier_manager or TierManager.from_env()
    return manager.is_feature_enabled(Feature.IDENTITY_METERING)


def assess_saml_bridge_readiness(
    env: Mapping[str, str] | None = None,
    *,
    tier_manager: TierManager | None = None,
) -> SamlBridgeStatus:
    """Return SAML-bridge readiness from existing ``DOCKING_PRO_SSO_*`` env.

    Inspects local env only (no network). Arene Docking stays an OIDC client;
    this checklist is for IdP-side SAML→OIDC bridge readiness (Option B).
    """
    source = os.environ if env is None else env
    notes: list[str] = [
        "Arene Docking remains an OIDC client; SAML terminates at the IdP "
        "(see docs/SAML_SSO_OPTIONS.md Option B).",
    ]

    if not _identity_metering_enabled(tier_manager):
        notes.append(
            "Feature.IDENTITY_METERING is not enabled — detailed Admin export "
            "requires the Identity & metering pack (Enterprise)."
        )

    providers = _provider_names(source)
    if not providers:
        notes.append(
            f"No SSO provider set — configure `{_SSO_PROVIDER}` "
            f"(or `{_SSO_PROVIDERS}`) plus OIDC client credentials."
        )
        return SamlBridgeStatus(notes=notes)

    primary = providers[0]
    oidc_ok, missing = _provider_oidc_ok(source, primary)
    if not oidc_ok:
        for key in missing:
            notes.append(f"Missing `{key}`.")
        if f"DOCKING_PRO_SSO_{primary.upper()}_SERVER_METADATA_URL" in missing:
            notes.append(
                "OIDC discovery / metadata URL is required "
                "(SAML ACS URLs are not used — bridge terminates SAML at the IdP)."
            )
    else:
        notes.append(f"OIDC client credentials present for provider `{primary}`.")

    redirect = source.get(_SSO_REDIRECT_URI, "").strip()
    redirect_ok = bool(redirect) and "/oauth2callback" in redirect
    if not redirect:
        notes.append(f"Missing `{_SSO_REDIRECT_URI}`.")
    elif "/oauth2callback" not in redirect:
        notes.append(
            f"`{_SSO_REDIRECT_URI}` should end with `/oauth2callback` "
            "(Streamlit OIDC callback — not a SAML ACS URL)."
        )
    else:
        notes.append(f"Redirect URI looks valid (`{_SSO_REDIRECT_URI}`).")

    secret = source.get(_SSO_COOKIE_SECRET, "").strip()
    cookie_ok = len(secret) >= _MIN_COOKIE_SECRET_LEN
    if not cookie_ok:
        notes.append(
            f"`{_SSO_COOKIE_SECRET}` must be a random string of at least "
            f"{_MIN_COOKIE_SECRET_LEN} characters (`openssl rand -hex 32`)."
        )
    else:
        notes.append("Cookie secret length meets minimum.")

    bootstrap_raw = source.get(_SSO_BOOTSTRAP_ADMINS, "").strip()
    bootstrap_ok = bool(
        [p.strip() for p in bootstrap_raw.split(",") if p.strip()]
    )
    if not bootstrap_ok:
        notes.append(
            f"Set `{_SSO_BOOTSTRAP_ADMINS}` to at least one admin email "
            "before first SSO login."
        )
    else:
        notes.append("Bootstrap admin list is non-empty.")

    sso_flag = source.get(_SSO_ENABLED, "").strip().lower() in _TRUTHY
    if not sso_flag:
        notes.append(
            f"`{_SSO_ENABLED}` is not set — bridge env may be ready, but SSO "
            "will not activate until enabled on Enterprise."
        )

    return SamlBridgeStatus(
        oidc_configured=oidc_ok,
        provider=primary,
        redirect_uri_ok=redirect_ok,
        cookie_secret_ok=cookie_ok,
        bootstrap_admins_ok=bootstrap_ok,
        notes=notes,
    )


def checklist_markdown(
    env: Mapping[str, str] | None = None,
    *,
    tier_manager: TierManager | None = None,
) -> str:
    """Markdown checklist for Admin / docs export.

    Detailed export is gated on ``Feature.IDENTITY_METERING``.
    """
    if not _identity_metering_enabled(tier_manager):
        return (
            "# SAML bridge readiness\n\n"
            "Requires **Identity & metering** (`Feature.IDENTITY_METERING`, "
            "Enterprise). See `docs/IDENTITY_METERING.md` and "
            "`docs/SAML_BRIDGES.md`.\n"
        )

    status = assess_saml_bridge_readiness(env, tier_manager=tier_manager)

    def _box(ok: bool) -> str:
        return "[x]" if ok else "[ ]"

    lines = [
        "# SAML bridge readiness checklist",
        "",
        "Arene Docking is an **OIDC client**. SAML (if used) terminates at "
        "the customer IdP via a SAML→OIDC bridge — there is **no** native "
        "SAML SP / ACS in this product.",
        "",
        f"- {_box(status.oidc_configured)} OIDC provider configured"
        + (f" (`{status.provider}`)" if status.provider else ""),
        f"- {_box(status.redirect_uri_ok)} Redirect URI set "
        f"(`{_SSO_REDIRECT_URI}` → `/oauth2callback`)",
        f"- {_box(status.cookie_secret_ok)} Cookie secret ≥ "
        f"{_MIN_COOKIE_SECRET_LEN} chars (`{_SSO_COOKIE_SECRET}`)",
        f"- {_box(status.bootstrap_admins_ok)} Bootstrap admins listed "
        f"(`{_SSO_BOOTSTRAP_ADMINS}`)",
        "",
        f"**Ready:** {'yes' if status.ready else 'no'}",
        "",
        "## Notes",
        "",
    ]
    for note in status.notes:
        lines.append(f"- {note}")
    lines.extend(
        [
            "",
            "## Docs",
            "",
            "- `docs/SAML_BRIDGES.md` — procurement FAQ",
            "- `docs/SAML_SSO_OPTIONS.md` — Option B decision matrix",
            "- `docs/SSO_SETUP.md` — § SAML federation via OIDC bridge",
            "",
        ]
    )
    return "\n".join(lines)
