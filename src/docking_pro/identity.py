"""Cross-process identity transport for the SSO-authenticated user.

The Streamlit UI process resolves an SSO identity in-session (see
``docking_pro.ui.auth``), but the actual docking pipeline often runs in a
*separate* OS process: ``ui/app.py`` launches it via
``subprocess.Popen([sys.executable, "-m", "docking_pro.pipeline.orchestrator"], ...)``
so a running job survives page reloads and can be cancelled independently.
That subprocess has no access to ``st.session_state`` — only to the
environment it was launched with.

``DOCKING_PRO_SSO_AUTHENTICATED_USER`` is the transport for that boundary. It
is set *only* in the per-invocation ``env`` dict passed to that specific
``subprocess.Popen`` call (never on the parent process's global
``os.environ``, which is shared by every concurrent Streamlit session and
would leak one user's identity into another's request if mutated globally).
It is intentionally undocumented as an end-user-facing setting — it exists
purely as plumbing for an identity that has already been verified elsewhere.

Contrast with ``DOCKING_PRO_USER``, which remains exactly what it always was:
a user-editable, unauthenticated hint that is still the fallback everywhere
below (see ``compliance/audit_trail.py::_resolve_audit_user`` for the
"authenticated" vs. "env_fallback" distinction this preserves).
"""

from __future__ import annotations

import os

AUTHENTICATED_USER_ENV = "DOCKING_PRO_SSO_AUTHENTICATED_USER"
LEGACY_USER_ENV = "DOCKING_PRO_USER"

_TRUTHY = {"1", "true", "yes", "on"}


def authenticated_user_from_env() -> str | None:
    """The SSO-verified identity for the current process, if any.

    Returns ``None`` when SSO is disabled/inactive for this run (the default
    case) so callers fall back to their own pre-SSO behavior unchanged.
    """
    value = os.environ.get(AUTHENTICATED_USER_ENV, "").strip()
    return value or None


def resolve_run_user() -> str:
    """Best-effort identity for run manifests/records: the SSO-authenticated
    user when available, else the legacy ``DOCKING_PRO_USER`` fallback."""
    authenticated = authenticated_user_from_env()
    if authenticated:
        return authenticated
    return os.environ.get(LEGACY_USER_ENV, "local").strip() or "local"


def enterprise_unauthenticated_attribution_warnings() -> list[str]:
    """Startup warnings when Enterprise runs without SSO enabled.

    ``DOCKING_PRO_USER`` is a user-editable env var with no cryptographic
    binding — fine for dev/single-user installs, but misleading on Enterprise
    deployments that expect authenticated audit attribution.
    """
    from docking_pro.licensing.tier_manager import TierManager

    manager = TierManager.from_env()
    if not manager.is_enterprise_accessible():
        return []
    if os.environ.get("DOCKING_PRO_SSO_ENABLED", "").strip().lower() in _TRUTHY:
        return []
    return [
        "Enterprise tier with SSO disabled: DOCKING_PRO_USER is an unauthenticated "
        "env fallback — audit trail and run manifests are not attributed to a "
        "verified identity. Enable DOCKING_PRO_SSO_ENABLED=1 for authenticated "
        "attribution."
    ]
