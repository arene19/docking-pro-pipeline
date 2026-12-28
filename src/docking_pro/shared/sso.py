"""Pure SSO gate + identity persistence (no Streamlit).

Shared by FastAPI and the optional Streamlit UI. Streamlit-specific glue
(``st.login``, session_state, login screens) stays in ``docking_pro.ui.auth``.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from typing import Any

from docking_pro.db.workspace_db import get_user, upsert_user
from docking_pro.licensing.rbac import (
    Role,
    UserIdentity,
    parse_bootstrap_admin_emails,
    resolve_login_role,
)
from docking_pro.licensing.tier_manager import Feature, TierManager, get_tier_manager
from docking_pro.logging_config import get_logger

logger = get_logger(__name__)

SSO_ENABLED_ENV = "DOCKING_PRO_SSO_ENABLED"
SSO_REDIRECT_URI_ENV = "DOCKING_PRO_SSO_REDIRECT_URI"
SSO_COOKIE_SECRET_ENV = "DOCKING_PRO_SSO_COOKIE_SECRET"
SSO_PROVIDER_ENV = "DOCKING_PRO_SSO_PROVIDER"
SSO_PROVIDERS_ENV = "DOCKING_PRO_SSO_PROVIDERS"
SSO_BOOTSTRAP_ADMINS_ENV = "DOCKING_PRO_SSO_BOOTSTRAP_ADMINS"
SSO_ADMIN_CONTACT_ENV = "DOCKING_PRO_SSO_ADMIN_CONTACT"

_PROVIDER_SETTING_SUFFIXES = ("CLIENT_ID", "CLIENT_SECRET", "SERVER_METADATA_URL")
_TRUTHY = {"1", "true", "yes", "on"}


def sso_opt_in_enabled(env: Mapping[str, str] | None = None) -> bool:
    source = os.environ if env is None else env
    return source.get(SSO_ENABLED_ENV, "").strip().lower() in _TRUTHY


def sso_active(tier_manager: TierManager | None = None, env: Mapping[str, str] | None = None) -> bool:
    """Decision #1: SSO only ever activates when both the tier check *and*
    the opt-in flag pass. This must be the single choke point every other
    SSO path goes through — never check ``DOCKING_PRO_SSO_ENABLED`` alone."""
    manager = tier_manager or TierManager.from_env()
    return manager.is_enterprise_accessible() and sso_opt_in_enabled(env)


def _provider_names_from_env(source: Mapping[str, str]) -> list[str]:
    """Provider names to configure, in order. ``DOCKING_PRO_SSO_PROVIDERS``
    (plural, comma-separated) is the multi-provider path; the common
    single-provider case only needs ``DOCKING_PRO_SSO_PROVIDER``. Adding a
    second provider is: add its name to ``DOCKING_PRO_SSO_PROVIDERS`` and set
    its ``DOCKING_PRO_SSO_<NAME>_CLIENT_ID`` / ``_CLIENT_SECRET`` /
    ``_SERVER_METADATA_URL`` — no code changes."""
    plural = source.get(SSO_PROVIDERS_ENV, "").strip()
    if plural:
        raw_names = plural.split(",")
    else:
        singular = source.get(SSO_PROVIDER_ENV, "").strip()
        raw_names = [singular] if singular else []

    seen: set[str] = set()
    ordered: list[str] = []
    for raw in raw_names:
        name = raw.strip().lower()
        if name and name not in seen:
            seen.add(name)
            ordered.append(name)
    return ordered


def configured_provider_names(env: Mapping[str, str] | None = None) -> list[str]:
    return _provider_names_from_env(os.environ if env is None else env)


def sso_misconfiguration_error(
    tier_manager: TierManager | None = None,
    env: Mapping[str, str] | None = None,
) -> str | None:
    """Return an actionable error when Enterprise SSO is active but incomplete.

    Fail-closed for shared-lab installs: cookie secret must be ≥32 chars and
    every declared IdP must have CLIENT_ID / CLIENT_SECRET / SERVER_METADATA_URL.
    Returns ``None`` when SSO is inactive or fully configured.
    """
    if not sso_active(tier_manager, env):
        return None
    source = os.environ if env is None else env
    secret = source.get(SSO_COOKIE_SECRET_ENV, "").strip()
    if len(secret) < 32:
        return (
            f"{SSO_COOKIE_SECRET_ENV} must be at least 32 characters when "
            "Enterprise SSO is enabled. Generate with `openssl rand -hex 32`, "
            "add it to `.env`, and restart."
        )
    providers = _provider_names_from_env(source)
    if not providers:
        return (
            f"{SSO_ENABLED_ENV}=1 is set but no identity provider is configured. "
            f"Set {SSO_PROVIDER_ENV} (or {SSO_PROVIDERS_ENV}) plus that provider's "
            "CLIENT_ID / CLIENT_SECRET / SERVER_METADATA_URL. See docs/SSO_SETUP.md."
        )
    for name in providers:
        prefix = f"DOCKING_PRO_SSO_{name.upper()}_"
        missing = [
            suffix
            for suffix in _PROVIDER_SETTING_SUFFIXES
            if not source.get(f"{prefix}{suffix}", "").strip()
        ]
        if missing:
            joined = ", ".join(missing)
            return (
                f"SSO provider '{name}' is missing {joined}. "
                f"Set {prefix}CLIENT_ID, {prefix}CLIENT_SECRET, and "
                f"{prefix}SERVER_METADATA_URL."
            )
    return None


def build_auth_secrets_from_env(env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Pure translation of ``DOCKING_PRO_SSO_*`` env vars into the nested dict
    shape ``st.login()`` expects under ``st.secrets["auth"]``. Side-effect free
    (never touches ``st.secrets``).
    """
    source = os.environ if env is None else env
    auth: dict[str, Any] = {
        "redirect_uri": source.get(SSO_REDIRECT_URI_ENV, "").strip(),
        "cookie_secret": source.get(SSO_COOKIE_SECRET_ENV, "").strip(),
    }
    for provider in _provider_names_from_env(source):
        prefix = f"DOCKING_PRO_SSO_{provider.upper()}_"
        auth[provider] = {
            suffix.lower(): source.get(f"{prefix}{suffix}", "").strip()
            for suffix in _PROVIDER_SETTING_SUFFIXES
        }
    return {"auth": auth}


def _record_login_event(event_type: str, identity: UserIdentity) -> None:
    """Best-effort central audit event for a login (Task 2). Imported lazily
    to avoid importing the compliance package on every SSO module import."""
    if not get_tier_manager().is_feature_enabled(Feature.AUDIT_TRAIL):
        return
    from docking_pro.compliance.audit_events import record_audit_event_best_effort

    # Verified in this same path: identity is an SSO-resolved UserIdentity, not an
    # env hint, so the provenance is known here and must not be re-derived.
    # This site and ``user_management._record_admin_event`` were the only two that
    # consulted ``is_audit_strict()``; they now share the one implementation so
    # there is no second copy of the rule to fall out of step.
    record_audit_event_best_effort(
        event_type,
        identity.email,
        {"role": identity.role.value},
        user_source="authenticated",
        logger=logger,
    )


def _resolve_and_persist_identity(claims: Mapping[str, Any]) -> UserIdentity:
    email = str(claims.get("email") or "").strip()
    if not email:
        raise RuntimeError(
            "SSO identity token did not include an 'email' claim. Arene "
            "Docking requires the provider's OIDC scope to include email — "
            "check your provider app registration's requested scopes."
        )
    # Mirror desktop SSO: reject unverified emails unless explicitly allowed.
    from docking_pro.shared.desktop_sso import _email_verified_ok

    if not _email_verified_ok(dict(claims), require_claim=False):
        raise RuntimeError(
            "SSO identity email is not verified. Sign in with a verified email, "
            "or set DOCKING_PRO_SSO_ALLOW_UNVERIFIED_EMAIL=1 for non-production IdPs."
        )
    display_name = claims.get("name") or None

    existing = get_user(email)
    existing_role = Role(existing["role"]) if existing else None
    bootstrap_admins = parse_bootstrap_admin_emails(os.environ.get(SSO_BOOTSTRAP_ADMINS_ENV))
    role = resolve_login_role(email, existing_role=existing_role, bootstrap_admin_emails=bootstrap_admins)

    upsert_user(email=email, role=role.value, display_name=display_name, touch_login=True)
    identity = UserIdentity(email=email.strip().lower(), role=role, display_name=display_name)
    # One-shot login event (not pending-screen re-renders).
    _record_login_event("login_pending" if role == Role.PENDING else "login_success", identity)
    return identity


def resolve_identity_from_desktop_auth_code(code: str) -> UserIdentity:
    """Consume a one-use desktop_auth_code and return a persisted identity.

    Shared by Streamlit ``enforce_sso_gate`` and the React ``/ui/desktop-exchange``
    endpoint so both UIs use the same provisioning / bootstrap-admin rules.
    Raises ``ValueError`` when the code is missing, expired, or already used.
    """
    from docking_pro.db.workspace_db import consume_desktop_auth_code

    claims = consume_desktop_auth_code(code)
    if claims is None:
        raise ValueError(
            "Desktop login failed: the authentication code is invalid, expired, "
            "or has already been used."
        )
    return _resolve_and_persist_identity(claims)
