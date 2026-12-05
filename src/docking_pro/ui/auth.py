"""Streamlit-specific SSO/RBAC glue.

This is the *only* module that should call ``st.login()``/``st.logout()``/
``st.user`` or touch ``st.secrets`` for identity purposes. Pure gate /
identity helpers live in ``docking_pro.shared.sso`` (API imports those);
this module re-exports them for Streamlit and wires them to ``st.login``.

Decision #1 / #2: see ``docking_pro.shared.sso.sso_active`` and
``_resolve_and_persist_identity``.
"""

from __future__ import annotations

import os

import streamlit as st

from docking_pro.db.workspace_db import get_user, list_granted_station_ids
from docking_pro.licensing.rbac import (
    Permission,
    Role,
    UserIdentity,
)
from docking_pro.licensing.rbac import can_access_station as _rbac_can_access_station
from docking_pro.licensing.rbac import filter_accessible_stations as _rbac_filter_accessible_stations
from docking_pro.licensing.tier_manager import TierManager
from docking_pro.logging_config import get_logger
from docking_pro.shared.sso import (  # noqa: F401 — re-export for Streamlit / tests
    SSO_ADMIN_CONTACT_ENV,
    SSO_BOOTSTRAP_ADMINS_ENV,
    SSO_COOKIE_SECRET_ENV,
    SSO_ENABLED_ENV,
    SSO_PROVIDER_ENV,
    SSO_PROVIDERS_ENV,
    SSO_REDIRECT_URI_ENV,
    _provider_names_from_env,
    _record_login_event,
    _resolve_and_persist_identity,
    build_auth_secrets_from_env,
    configured_provider_names,
    resolve_identity_from_desktop_auth_code,
    sso_active,
    sso_opt_in_enabled,
)

logger = get_logger(__name__)

# Desktop OAuth query param names (Model C, ADR-001).
_DESKTOP_AUTH_CODE_PARAM = "desktop_auth_code"
_DESKTOP_SSO_PARAM = "arene_desktop_sso"
_DESKTOP_REMEMBER_PARAM = "remember_login"
_DESKTOP_LOGOUT_PARAM = "arene_desktop_logout"

# Marker injected into the Tauri WebView User-Agent (tauri.conf.json → userAgent).
# Used to distinguish desktop WebView requests from ordinary browser requests.
_DESKTOP_UA_MARKER = "AreneDesktop"

_SESSION_IDENTITY_KEY = "_docking_pro_identity"


def apply_auth_secrets_from_env() -> None:
    """Populate ``st.secrets["auth"]`` from ``DOCKING_PRO_SSO_*`` env vars,
    before any ``st.login()`` call, as required by Streamlit's native OIDC
    support.

    ``st.login()`` only reads ``st.secrets``, and this product is configured
    entirely through Docker/env vars (see ``.env.example``) — it does not use
    ``.streamlit/secrets.toml`` anywhere else, so we don't start here either.
    Streamlit added ``Secrets.merge_programmatic_secrets()`` (a public,
    non-underscore, documented-by-docstring method — see
    ``streamlit.runtime.secrets.Secrets``) specifically to support
    programmatic/env-var-driven secrets without a TOML file; that's what this
    calls. This intentionally avoids the older, undocumented
    ``secrets_singleton._secrets = {...}`` workaround that predates that API.
    """
    st.secrets.merge_programmatic_secrets(build_auth_secrets_from_env())


def refresh_identity_from_db(identity: UserIdentity | None = None) -> UserIdentity | None:
    """Re-read the persisted role from ``users`` and sync session permissions.

    Called on every :func:`enforce_sso_gate` rerun so admin role changes in
    ``_team.db`` take effect immediately without requiring logout/reload.
    """
    if identity is None:
        identity = current_identity()
    if identity is None:
        return None

    row = get_user(identity.email)
    if row is None:
        refreshed = UserIdentity(
            email=identity.email,
            role=Role.PENDING,
            display_name=identity.display_name,
        )
    else:
        refreshed = UserIdentity(
            email=identity.email,
            role=Role(row["role"]),
            display_name=row.get("display_name") or identity.display_name,
        )

    if refreshed.role != identity.role or refreshed.display_name != identity.display_name:
        st.session_state[_SESSION_IDENTITY_KEY] = refreshed
        logger.info(
            "Refreshed session identity for %s: role %s -> %s",
            identity.email,
            identity.role.value,
            refreshed.role.value,
        )
        return refreshed
    return identity


def current_identity() -> UserIdentity | None:
    """The resolved identity for the current Streamlit session, or ``None``
    if SSO/RBAC is not active this session (non-Enterprise tier, opt-in flag
    unset, or login not yet completed).

    ``None`` is a meaningful, intentional value throughout this codebase: it
    means "RBAC isn't gating anything right now" — see :func:`can`.
    """
    identity = st.session_state.get(_SESSION_IDENTITY_KEY)
    return identity if isinstance(identity, UserIdentity) else None


def can(permission: Permission) -> bool:
    """Permission check for UI call sites, e.g.
    ``if docking_pro.ui.auth.can(Permission.MANAGE_USERS): ...``.

    When SSO/RBAC isn't active for this session, every permission is
    implicitly granted: RBAC only ever *restricts* access on installs that
    have actually turned Enterprise SSO on, it never blocks the pre-SSO,
    single-user experience that Academic/Pro/Enterprise-without-SSO still
    get today.
    """
    identity = current_identity()
    if identity is None:
        return True
    return identity.has_permission(permission)


def accessible_station_ids(all_station_ids: list[str]) -> list[str]:
    """Filter a full station id list down to what the current identity may
    see (Task 1: per-station RBAC).

    Mirrors :func:`can`'s contract exactly: when SSO/RBAC isn't active for
    this session (``current_identity()`` is ``None`` — non-Enterprise tier,
    opt-in flag unset, or a single-user/no-SSO install), every station is
    visible, unchanged from pre-Task-1 behavior. Otherwise, delegates to the
    pure :func:`docking_pro.licensing.rbac.filter_accessible_stations`
    (Admin unrestricted; Manager/Chemist scoped to their explicit
    ``station_access`` grants).
    """
    identity = current_identity()
    if identity is None:
        return list(all_station_ids)
    granted = list_granted_station_ids(identity.email)
    return _rbac_filter_accessible_stations(
        identity.role, all_station_ids, granted, install_has_grants=_install_has_grants()
    )


def can_access_station(station_id: str) -> bool:
    """Per-station permission check for UI call sites that load/render a
    single station by id — the defense-in-depth counterpart to
    :func:`accessible_station_ids`'s list filtering, used wherever a station
    is actually entered (not just listed) so a guessed/known station id
    can't be navigated to directly without a grant."""
    identity = current_identity()
    if identity is None:
        return True
    granted = list_granted_station_ids(identity.email)
    return _rbac_can_access_station(
        identity.role, station_id, granted, install_has_grants=_install_has_grants()
    )


def _install_has_grants() -> bool:
    """True once any ``station_access`` row exists (same input the REST list uses)."""
    from docking_pro.db.workspace_db import list_station_grants

    return bool(list_station_grants())


def _is_desktop_webview() -> bool:
    """True when the current request originates from the Arene Desktop WebView.

    Detected via the custom ``AreneDesktop`` marker in the User-Agent header
    that the Tauri shell sets in ``tauri.conf.json`` (``userAgent`` field).
    Falls back to ``False`` in any environment where ``st.context`` is not yet
    available (e.g. unit tests that mock ``st`` without a real HTTP context).
    """
    try:
        ua = st.context.headers.get("user-agent", "")
    except Exception:
        return False
    return _DESKTOP_UA_MARKER in ua


def _render_pending_screen(identity: UserIdentity) -> None:
    admin_contact = os.environ.get(SSO_ADMIN_CONTACT_ENV, "").strip() or "your Arene Docking administrator"
    st.title("Access pending admin approval")
    st.info(
        f"You're signed in as **{identity.email}**, but your account hasn't been "
        "approved yet. An Arene Docking administrator needs to assign you a role "
        f"before you can use the app. If you believe this is unexpected, contact "
        f"{admin_contact}."
    )
    st.caption(
        "This screen can't be bypassed from the browser — approval happens in "
        "**User Management** (Admin-only), not here."
    )
    if st.button("Check approval status"):
        refresh_identity_from_db(identity)
        st.rerun()
    if st.button("Log out"):
        st.logout()
    st.stop()


def _desktop_sso_redirect_url(provider: str, *, remember_login: bool = False) -> str:
    """URL that triggers the Tauri navigation interceptor (not Streamlit OIDC)."""
    import streamlit.config as config
    from streamlit.url_util import make_url_path

    base_path = config.get_option("server.baseUrlPath")
    root = make_url_path(base_path, "") or "/"
    if not root.endswith("/"):
        root = f"{root}/"
    query = f"{_DESKTOP_SSO_PARAM}={provider}"
    if remember_login:
        query = f"{query}&{_DESKTOP_REMEMBER_PARAM}=1"
    return f"{root}?{query}"


def _desktop_logout_redirect_url() -> str:
    import streamlit.config as config
    from streamlit.url_util import make_url_path

    base_path = config.get_option("server.baseUrlPath")
    root = make_url_path(base_path, "") or "/"
    if not root.endswith("/"):
        root = f"{root}/"
    return f"{root}?{_DESKTOP_LOGOUT_PARAM}=1"


def _trigger_desktop_logout() -> None:
    """Clear saved session via Tauri navigation interceptor, then allow Streamlit logout."""
    from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
    from streamlit.runtime.scriptrunner_utils.script_run_context import get_script_run_ctx

    ctx = get_script_run_ctx()
    if ctx is None:
        return
    fwd_msg = ForwardMsg()
    fwd_msg.auth_redirect.url = _desktop_logout_redirect_url()
    ctx.enqueue(fwd_msg)


def _trigger_desktop_sso_login(provider: str, *, remember_login: bool = False) -> None:
    """Ask the Streamlit frontend to navigate, same mechanism as ``st.login()``.

    ``st.link_button`` is handled by Streamlit's SPA router and does not
    reliably emit a top-level WebView navigation that Tauri can intercept.
    """
    from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
    from streamlit.runtime.scriptrunner_utils.script_run_context import get_script_run_ctx

    ctx = get_script_run_ctx()
    if ctx is None:
        return
    fwd_msg = ForwardMsg()
    fwd_msg.auth_redirect.url = _desktop_sso_redirect_url(provider, remember_login=remember_login)
    ctx.enqueue(fwd_msg)


def _render_login_screen(provider_names: list[str]) -> None:
    st.title("Sign in to Arene Docking")
    is_desktop = _is_desktop_webview()
    if is_desktop:
        st.caption(
            "Click a button below — your system browser will open for sign-in. "
            "Complete the sign-in there, then this window updates automatically."
        )
    else:
        st.caption(
            "Enterprise SSO is enabled for this install. Sign in with your "
            "organization identity provider to continue."
        )
    if not provider_names:
        st.error(
            f"`{SSO_ENABLED_ENV}=1` is set but no identity provider is configured. "
            f"Set `{SSO_PROVIDER_ENV}` plus its `CLIENT_ID` / `CLIENT_SECRET` / "
            "`SERVER_METADATA_URL` env vars. See `docs/SSO_SETUP.md`."
        )
        st.stop()
    if is_desktop:
        st.checkbox(
            "Save login for next time",
            value=True,
            help=(
                "Keeps you signed in on this device for up to 30 days. "
                "Your session token is stored in the OS credential vault and can be "
                "revoked any time via Log out."
            ),
            key="_desktop_remember_login",
        )
    for provider in provider_names:
        label = provider.replace("_", " ").replace("-", " ").title()
        if st.button(f"Log in with {label}", use_container_width=True, key=f"_sso_login_{provider}"):
            if is_desktop:
                remember = bool(st.session_state.get("_desktop_remember_login", False))
                _trigger_desktop_sso_login(provider, remember_login=remember)
            else:
                st.login(provider)
    st.stop()


def enforce_sso_cookie_secret(tier_manager: TierManager | None = None) -> bool:
    """Fail closed when SSO would be active without a strong cookie secret (N-007).

    Streamlit signs auth cookies with ``cookie_secret``; an empty value makes
    session forgery trivial. Require a non-empty secret of at least 32 chars
    whenever Enterprise + ``DOCKING_PRO_SSO_ENABLED`` would activate SSO.

    Returns ``True`` when the secret is acceptable (or SSO is inactive).
    Returns ``False`` after rendering an error and calling ``st.stop()`` when
    the secret is missing/too short.
    """
    if not sso_active(tier_manager):
        return True
    secret = os.environ.get(SSO_COOKIE_SECRET_ENV, "").strip()
    if len(secret) >= 32:
        return True
    st.error(
        f"`{SSO_COOKIE_SECRET_ENV}` must be set to a random string of at least "
        "32 characters when Enterprise SSO is enabled. Generate one with "
        "`openssl rand -hex 32`, add it to `.env`, and restart."
    )
    st.stop()
    return False


def enforce_sso_gate(tier_manager: TierManager | None = None) -> UserIdentity | None:
    """Call once near the top of ``ui/app.py``, after
    ``enforce_production_deploy()``.

    Returns the resolved, non-pending identity when SSO is active and the
    user is past the login/pending gates — i.e. it's safe for the caller to
    render the main app. Returns ``None`` when SSO isn't active for this
    install (non-Enterprise tier or opt-in flag unset); in that case the
    caller proceeds exactly as it did before SSO existed — no login prompt,
    no behavior change (decision #1).

    When a login or pending screen is the right thing to show, this function
    renders it and calls ``st.stop()`` itself, so callers never need to
    wrap the rest of their script in an ``if`` for those cases.

    Desktop OAuth (ADR-001 Model C): if the query string contains
    ``desktop_auth_code=<uuid>``, this path verifies the code against the
    short-lived store in ``desktop_sso`` and establishes the session directly
    without going through ``st.login()``.  The query param is consumed
    (one-use) and the page is redirected to a clean URL.
    """
    if not sso_active(tier_manager):
        st.session_state.pop(_SESSION_IDENTITY_KEY, None)
        return None

    if not enforce_sso_cookie_secret(tier_manager):
        return None  # pragma: no cover - unreachable after st.stop() in production

    # ── Desktop OAuth path (Model C) ──────────────────────────────────────
    _raw_code = st.query_params.get(_DESKTOP_AUTH_CODE_PARAM, "")
    desktop_auth_code = _raw_code.strip() if isinstance(_raw_code, str) else ""
    if desktop_auth_code:
        # Scrub the one-use code from the URL immediately so it does not linger
        # in browser/WebView history, proxy logs, or referrer headers (N-021).
        try:
            del st.query_params[_DESKTOP_AUTH_CODE_PARAM]
        except Exception:
            st.query_params.clear()
        # N-002: reject consume outside the Arene Desktop WebView so a leaked
        # query-param code cannot establish a session in a normal browser.
        if not _is_desktop_webview():
            st.error(
                "Desktop login failed: this authentication code can only be "
                "used inside the Arene Desktop app."
            )
            if st.button("Try again"):
                st.query_params.clear()
                st.rerun()
            st.stop()
            return None  # pragma: no cover
        return _handle_desktop_auth_code(desktop_auth_code)

    apply_auth_secrets_from_env()
    provider_names = configured_provider_names()

    logged_in = bool(getattr(st.user, "is_logged_in", False))
    if not logged_in:
        identity = current_identity()
        if _is_desktop_webview() and identity is not None:
            identity = refresh_identity_from_db(identity)
            if identity is not None and identity.role == Role.PENDING:
                _render_pending_screen(identity)
            return identity
        st.session_state.pop(_SESSION_IDENTITY_KEY, None)
        _render_login_screen(provider_names)
        return None  # pragma: no cover - unreachable after st.stop() above

    identity = current_identity()
    session_email = str(getattr(st.user, "email", "") or "").strip().lower()
    if identity is None or identity.email != session_email:
        identity = _resolve_and_persist_identity(st.user.to_dict())
        st.session_state[_SESSION_IDENTITY_KEY] = identity
    else:
        identity = refresh_identity_from_db(identity)

    if identity is not None and identity.role == Role.PENDING:
        _render_pending_screen(identity)
        return None  # pragma: no cover - unreachable after st.stop() above

    return identity


def _handle_desktop_auth_code(code: str) -> UserIdentity | None:
    """Process a desktop_auth_code from the WebView query string.

    Consumes the one-use code, resolves and persists the identity, strips the
    query param, and returns the identity.  Shows an error and stops on failure.
    """
    try:
        identity = resolve_identity_from_desktop_auth_code(code)
    except ValueError as exc:
        st.error(str(exc) + " Please try logging in again.")
        if st.button("Try again"):
            # Remove the stale query param and reload.
            st.query_params.clear()
            st.rerun()
        st.stop()
        return None  # pragma: no cover

    st.session_state[_SESSION_IDENTITY_KEY] = identity

    # Redirect to a clean URL without the desktop_auth_code param.
    st.query_params.clear()

    if identity.role == Role.PENDING:
        _render_pending_screen(identity)
        return None  # pragma: no cover

    return identity


def render_identity_sidebar(identity: UserIdentity) -> None:
    """Sidebar user/role badge + logout button, placed the same way as the
    tier badge in ``ui/app.py`` (a small caption-style line right below it)."""
    from docking_pro.licensing.rbac import display_name as role_display_name

    st.caption(f"Signed in as **{identity.email}** · {role_display_name(identity.role)}")
    if st.button("Log out", key="_sso_logout_button"):
        if _is_desktop_webview():
            _trigger_desktop_logout()
        st.session_state.pop(_SESSION_IDENTITY_KEY, None)
        st.logout()
