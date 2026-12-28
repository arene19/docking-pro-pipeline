"""REST API authentication and Enterprise station-access enforcement.

Design (Option A — per-user API keys)
-------------------------------------
The Streamlit UI binds identity to SSO email + role + ``station_access`` grants.
The REST API previously used a single shared ``DOCKING_PRO_API_KEY``, which let
any key holder bypass per-station RBAC. This module connects the two models:

* **Pro tier and Enterprise with SSO disabled:** shared ``DOCKING_PRO_API_KEY``
  continues to work unchanged. ``resolve_api_caller`` returns ``None`` (RBAC
  inactive) and job reads remain key-scoped via ``assert_job_readable``.
* **Enterprise + SSO enabled:** callers must use a **per-user API key** minted in
  User Management. The shared env key is **rejected with 403** so automation
  cannot bypass station grants. Each per-user key inherits the user's global
  role and ``station_access`` grants.
* **Enterprise + SSO enabled, license lapsed:** identity stays enforced
  (:func:`api_identity_enforced`). Paid features lapse with the tier; who may do
  what does not. Expiry must never make an install less restricted than it was
  while licensed, and must never lock out the per-user keys already minted.
* **Job read semantics (Enterprise RBAC active):** a caller may read a job when
  they have station access to the job's ``station_id`` **and** either they
  submitted it (``submitted_by_email``) **or** they hold Admin/Manager role.
  Chemists on the same station do **not** see each other's jobs (404, not 403,
  to avoid leaking job existence). Managers/Admins may read any job on stations
  they can access — team workspace semantics for oversight roles.
* **Station submit/dry-run:** ``assert_station_access`` returns 403 when the
  caller lacks a grant; skipped when RBAC is inactive or when ``station_id`` is
  omitted (``assert_station_id_required`` rejects that case under RBAC).

This module mirrors SSO/RBAC for the REST layer — pure gate checks use
``docking_pro.shared.sso``; permission decisions delegate to
``docking_pro.licensing.rbac``. Streamlit is not imported.
"""

from __future__ import annotations

import hmac
import os
from dataclasses import dataclass

from docking_pro.db.workspace_db import (
    get_user,
    list_granted_station_ids,
    lookup_revoked_user_api_key_owner,
    lookup_user_api_key,
)
from docking_pro.licensing.rbac import (
    Permission,
    Role,
    can_access_station,
    filter_accessible_stations,
    has_permission,
)
from docking_pro.licensing.tier_manager import ProductTier, get_tier_manager
from docking_pro.logging_config import get_logger
from docking_pro.shared.sso import sso_active, sso_opt_in_enabled

logger = get_logger(__name__)

_SHARED_KEY_ENTERPRISE_SSO_MSG = (
    "Enterprise SSO is enabled. Use a per-user API key from Admin → User Management "
    "instead of the shared DOCKING_PRO_API_KEY."
)

# The SPA keys off this prefix to keep a demoted account on the pending screen.
PENDING_APPROVAL_KEY_MSG = (
    "Account pending approval — an administrator must assign you a role before you can sign in."
)


@dataclass(frozen=True)
class ApiCaller:
    """Resolved REST API identity for Enterprise multi-user installs."""

    email: str
    role: Role
    granted_station_ids: frozenset[str]
    api_key: str | None
    rbac_enforced: bool = True


_SHARED_KEY_LICENSE_LAPSED_MSG = (
    "This install authenticates per user and its license has lapsed. The shared "
    "DOCKING_PRO_API_KEY is still not accepted; keep using your per-user API key, and "
    "renew the license to re-enable paid features."
)

_UNIDENTIFIED_CALLER_MSG = (
    "API identity is enforced on this install and this request has no resolved user. "
    "Use a per-user API key from Admin → User Management."
)


def api_rbac_active() -> bool:
    """True when per-station RBAC should gate REST API calls."""
    return sso_active(get_tier_manager())


def api_identity_enforced() -> bool:
    """True when per-user identity must be proved, whatever the license says.

    :func:`api_rbac_active` follows the *tier*, so a license that expires used to
    switch per-user RBAC off: the shared ``DOCKING_PRO_API_KEY`` started being
    accepted, per-user keys started being refused with 401, and every gate that
    reads ``caller is None`` as "unrestricted" opened. An expired Enterprise
    install was therefore *less* restricted than a licensed one, and its users
    were locked out at the same moment.

    Expiry must never loosen access control. Identity enforcement follows the
    admin's own opt-in (``DOCKING_PRO_SSO_ENABLED``) and survives the lapse;
    only paid *features* lapse. The lapse is required — not the bare opt-in — so
    an install that never had a license, and so could never mint per-user keys,
    is not locked out of its own shared key.

    **A downgrade is not a lapse, and used to reach the same inversion.** An
    install that was Enterprise, minted per-user keys, kept the opt-in set and
    now holds a *current* Pro key has lapsed nothing: ``api_rbac_active()`` is
    False because it follows the tier, and ``license_lapsed()`` is False
    because the key verifies. Enforcement therefore switched off while the
    per-user keys it protects still existed — the shared key was accepted,
    those keys were refused with 401, and every ``caller is None`` gate opened.
    The paragraph above does not reach that install, because it *did* hold a
    license and *did* mint keys.

    So the discriminating fact is not the license at all: it is whether
    per-user keys exist. An install that has them provably minted them, which
    required Enterprise, whatever its licence says today. Enforcement survives
    for as long as they do, and this touches no tier logic. It still engages
    only under the admin's own ``DOCKING_PRO_SSO_ENABLED`` opt-in, so the
    never-licensed install above keeps its shared key.

    Not cached, though this runs on every request. An install with no keys
    answers from ``is_file()`` without opening anything, and an install that
    has them was about to open the same database in
    :func:`lookup_user_api_key` regardless — which calls ``init_team_db()``,
    so the marginal cost is one connection on a path that already makes one.
    A cache here would have to be stale in the loosening direction to be worth
    anything, and a process-global one leaks between tests.
    """
    if api_rbac_active():
        return True
    if not sso_opt_in_enabled():
        return False
    from docking_pro.licensing.license_manager import license_lapsed

    if license_lapsed():
        return True
    from docking_pro.db.workspace_db import has_live_user_api_keys

    return has_live_user_api_keys()


def _identity_gate_bypassed(caller: "ApiCaller | None") -> bool:
    """Whether a gate may pass without an identity.

    ``None`` means "RBAC inactive, nothing to check" on a Pro / SSO-off install,
    which is why every gate below starts with ``caller is None``. Where identity
    *is* enforced, an unresolved caller is a missing authorization decision, not
    permission to proceed: fail closed instead. Reaching this means an endpoint
    skipped :func:`verify_and_resolve_api_caller`, which never returns ``None``
    under enforcement.
    """
    if caller is not None and caller.rbac_enforced:
        return False
    if api_identity_enforced():
        from fastapi import HTTPException

        raise HTTPException(status_code=403, detail=_UNIDENTIFIED_CALLER_MSG)
    return True


def _api_key_required() -> bool:
    """Whether job/workspace APIs must present ``X-API-Key``.

    Pro/Enterprise always require a key. Academic requires one when the React UI
    is the primary path (default — mounts full jobs/workspace APIs) or when
    ``DOCKING_PRO_API_REQUIRE_KEY`` is set. Streamlit-only Academic may remain
    keyless unless REQUIRE_KEY is enabled.
    """
    from docking_pro.ui_mode import resolve_ui_mode

    manager = get_tier_manager()
    if manager.tier in {ProductTier.PRO, ProductTier.ENTERPRISE}:
        return True
    if resolve_ui_mode() == "react":
        return True
    return os.environ.get("DOCKING_PRO_API_REQUIRE_KEY", "").strip().lower() in {
        "1",
        "true",
        "yes",
    }


def _env_api_key() -> str:
    return os.environ.get("DOCKING_PRO_API_KEY", "").strip()


def _caller_from_row(*, email: str, api_key: str | None) -> ApiCaller:
    user = get_user(email)
    if user is None:
        raise ValueError(f"No user row for API key owner {email!r}")
    role = Role(user["role"])
    granted = list_granted_station_ids(email)
    return ApiCaller(
        email=email,
        role=role,
        granted_station_ids=granted,
        api_key=api_key,
        rbac_enforced=True,
    )


def resolve_api_caller(x_api_key: str | None) -> ApiCaller | None:
    """Resolve ``X-API-Key`` to a user identity, or ``None`` when RBAC is inactive.

    Does not validate the key — call :func:`verify_and_resolve_api_caller` at
    endpoint boundaries.
    """
    if not api_identity_enforced():
        return None
    if not x_api_key:
        return None
    row = lookup_user_api_key(x_api_key)
    if row is None:
        return None
    return _caller_from_row(email=row["email"], api_key=x_api_key)


def verify_and_resolve_api_caller(x_api_key: str | None) -> ApiCaller | None:
    """Validate ``X-API-Key`` and return the caller, or ``None`` when RBAC is off.

    Raises ``HTTPException`` (401/403/503) on invalid or disallowed keys.
    """
    from fastapi import HTTPException

    require_key = _api_key_required()
    expected_env = _env_api_key()
    rbac = api_identity_enforced()

    if rbac:
        if not x_api_key:
            raise HTTPException(status_code=401, detail="API key required")
        row = lookup_user_api_key(x_api_key)
        if row is not None:
            return _caller_from_row(email=row["email"], api_key=x_api_key)
        if expected_env and hmac.compare_digest(x_api_key, expected_env):
            detail = (
                _SHARED_KEY_ENTERPRISE_SSO_MSG
                if api_rbac_active()
                else _SHARED_KEY_LICENSE_LAPSED_MSG
            )
            raise HTTPException(status_code=403, detail=detail)
        revoked_owner = lookup_revoked_user_api_key_owner(x_api_key)
        if revoked_owner:
            owner = get_user(revoked_owner)
            if owner is not None and str(owner.get("role") or "").strip().lower() == Role.PENDING.value:
                raise HTTPException(status_code=401, detail=PENDING_APPROVAL_KEY_MSG)
        raise HTTPException(status_code=401, detail="Invalid API key")

    if require_key and not expected_env:
        raise HTTPException(
            status_code=503,
            detail="API key required but DOCKING_PRO_API_KEY is not configured",
        )
    if expected_env and not hmac.compare_digest(x_api_key or "", expected_env):
        raise HTTPException(status_code=401, detail="Invalid API key")
    return None


def startup_api_security_error() -> str | None:
    """Return a startup-blocking message when API auth is misconfigured.

    Enterprise SSO (when active) fail-closes on missing cookie secret / IdP
    credentials before any shared-key checks — shared-lab must not boot half
    configured. When SSO/RBAC is active, per-user keys are used and a missing
    shared ``DOCKING_PRO_API_KEY`` is not an error.
    """
    from docking_pro.shared.sso import sso_misconfiguration_error

    sso_err = sso_misconfiguration_error(get_tier_manager())
    if sso_err:
        return sso_err
    if not _api_key_required():
        return None
    if api_identity_enforced():
        # Per-user keys are the credential here; a missing shared key is not an
        # error, and a license lapse must not turn that into a refusal to boot.
        return None
    if _env_api_key():
        return None
    return "API key required but DOCKING_PRO_API_KEY is not configured"


def _sanitize_desktop_client_id(raw: str | None) -> str | None:
    """Return a short safe desktop client id, or None when absent/invalid."""
    if not raw:
        return None
    cleaned = "".join(ch for ch in str(raw).strip() if ch.isalnum() or ch in "-_.:")
    if not cleaned:
        return None
    return cleaned[:64]


def caller_request_identity(
    caller: ApiCaller | None,
    *,
    client_host: str | None,
    api_key: str | None,
    desktop_client_id: str | None = None,
) -> str:
    """Rate-limit / audit identity string for the current API request.

    Identity key precedence (first match wins):
    1. ``user:{email}`` when an Enterprise API caller is resolved
    2. ``api_key:{sha256[:16]}`` when an API key is present (never raw key)
    3. ``ip:{host}|desktop:{id}`` when ``X-Arene-Desktop`` (or equivalent) is set —
       so distinct desktop clients behind the same NAT do not share one bucket
    4. ``ip:{host}`` otherwise
    """
    if caller is not None and caller.email:
        return f"user:{caller.email}"
    if api_key:
        # Never embed raw key material — hash so logs/memory dumps stay safe.
        import hashlib

        digest = hashlib.sha256(api_key.encode("utf-8")).hexdigest()[:16]
        return f"api_key:{digest}"
    host = client_host or "unknown"
    desktop_id = _sanitize_desktop_client_id(desktop_client_id)
    if desktop_id:
        # Bucket desktop ids under the IP so spoofed X-Arene-Desktop values
        # cannot create unbounded rate-limit map entries (BETA-SEC-001).
        import hashlib

        bucket = int(hashlib.sha256(desktop_id.encode("utf-8")).hexdigest()[:4], 16) % 64
        return f"ip:{host}|desktop_bucket:{bucket}"
    return f"ip:{host}"


def _record_station_access_denied(caller: ApiCaller, station_id: str, *, context: str) -> None:
    from docking_pro.compliance.audit_events import record_audit_event
    from docking_pro.licensing.tier_manager import Feature

    if not get_tier_manager().is_feature_enabled(Feature.AUDIT_TRAIL):
        return
    try:
        record_audit_event(
            "api_station_access_denied",
            caller.email,
            {"station_id": station_id, "context": context},
            # caller came from a validated API key, so this email is verified.
            user_source="authenticated",
        )
    except Exception as exc:
        logger.warning("Could not record api_station_access_denied for %s: %s", caller.email, exc)


def assert_station_id_required(caller: ApiCaller | None, station_id: str | None) -> None:
    """Raise HTTP 400 when Enterprise RBAC is active but ``station_id`` is missing."""
    if _identity_gate_bypassed(caller):
        return
    from fastapi import HTTPException

    if (station_id or "").strip():
        return
    raise HTTPException(
        status_code=400,
        detail="station_id is required when Enterprise SSO and API RBAC are enabled",
    )


def assert_api_caller_can_run(caller: ApiCaller | None) -> None:
    """Raise HTTP 403 when the caller cannot submit or poll jobs (pending / no RUN_JOBS)."""
    if _identity_gate_bypassed(caller):
        return
    from fastapi import HTTPException

    if caller.role == Role.PENDING:
        raise HTTPException(
            status_code=403,
            detail="Account pending approval — job API access is not permitted",
        )
    if not has_permission(caller.role, Permission.RUN_JOBS):
        raise HTTPException(
            status_code=403,
            detail="Insufficient permissions to access job endpoints",
        )


def assert_api_caller_can_export(caller: ApiCaller | None) -> None:
    """Raise HTTP 403 when the caller cannot export results (pending / no EXPORT_DATA)."""
    if _identity_gate_bypassed(caller):
        return
    from fastapi import HTTPException

    if caller.role == Role.PENDING:
        raise HTTPException(
            status_code=403,
            detail="Account pending approval — export access is not permitted",
        )
    if not has_permission(caller.role, Permission.EXPORT_DATA):
        raise HTTPException(
            status_code=403,
            detail="export_data permission required",
        )


def visible_station_ids(caller: ApiCaller | None, station_ids: list[str]) -> list[str]:
    """Station ids this caller may see in Projects and open.

    Delegates to :func:`docking_pro.licensing.rbac.filter_accessible_stations`
    (the same rule station ZIP export and Streamlit use): Admins see every
    station; Managers and Chemists see only their grants (deny by default,
    including on an install with no grant rows at all).
    """
    ids = [sid for sid in station_ids if sid]
    if _identity_gate_bypassed(caller):
        return ids
    return filter_accessible_stations(caller.role, ids, caller.granted_station_ids)


def assert_station_access(caller: ApiCaller | None, station_id: str | None) -> None:
    """Raise HTTP 403 if the caller lacks access to ``station_id``."""
    if not station_id:
        return
    if _identity_gate_bypassed(caller):
        return
    from fastapi import HTTPException

    if station_id in set(visible_station_ids(caller, [station_id])):
        return
    _record_station_access_denied(caller, station_id, context="submit")
    raise HTTPException(
        status_code=403,
        detail=f"Access denied for station_id: {station_id}",
    )


def assert_job_owner_legacy(job: dict, *, api_key: str | None) -> None:
    """Key-scoped job ownership for Pro / SSO-off installs (H-07 safe).

    Jobs persist only a SHA-256 of the submitter key (N-001). Ownership
    compares the presented key's hash. Legacy rows that still store plaintext
    are tolerated until they age out of the job TTL.
    """
    from fastapi import HTTPException

    from docking_pro.db.workspace_db import hash_user_api_key

    owner = str(job.get("submitted_api_key") or "")
    presented = api_key or ""
    if not owner and not presented:
        return
    presented_hash = hash_user_api_key(presented) if presented else ""
    if hmac.compare_digest(presented_hash, owner) or hmac.compare_digest(presented, owner):
        return
    raise HTTPException(status_code=404, detail="Job not found")


def assert_job_readable(caller: ApiCaller | None, job: dict, *, api_key: str | None) -> None:
    """Authorize read/cancel/SSE access to a job."""
    from fastapi import HTTPException

    if _identity_gate_bypassed(caller):
        assert_job_owner_legacy(job, api_key=api_key)
        return

    station_id = job.get("station_id")
    if station_id and not can_access_station(caller.role, station_id, caller.granted_station_ids):
        _record_station_access_denied(caller, str(station_id), context="read")
        raise HTTPException(status_code=404, detail="Job not found")

    if caller.role in {Role.ADMIN, Role.MANAGER}:
        return

    submitter = str(job.get("submitted_by_email") or "").strip().lower()
    if submitter and submitter == caller.email:
        return

    assert_job_owner_legacy(job, api_key=api_key)
