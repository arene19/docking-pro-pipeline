"""License entitlements — seats / jobs (parse + load).

Optional claims from companion env (JSON blob, JSON file path, or scalars).
Fallback when unset: unlimited (``None``). Enforcement is gated on
``Feature.IDENTITY_METERING`` + Enterprise (see ``metering.py``).

Shape::

    {"seats": 25, "jobs_per_month": 500, "metering": true}

Env (preferred — license keys stay ``tier:expiry:sig``; old keys = unlimited)::

    DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON   # inline JSON *or* path to a .json file
    DOCKING_PRO_LICENSE_SEATS
    DOCKING_PRO_LICENSE_JOBS_PER_MONTH

``0`` / empty / unset → unlimited for that dimension. Entitlements are **not**
embedded in HMAC license keys (avoids breaking existing keys and verify_license
callers). Use companion env or the JSON file beside the license.

**"Unlimited" is a claim, and a failure to read the quota is not evidence for
it.** Every way of failing to read a configured quota -- a path typo, an
unmounted volume, a trailing comma, a JSON array where an object was meant, a
seat count spelt in words -- used to produce exactly the record that documents
"unlimited for that dimension", with ``metering_enabled`` False on top, so
enforcement switched itself off and the Admin tab rendered no limit. Nothing was
logged. A 25-seat licence became an unlimited one on a typo, undetectably.

So ``unlimited`` and ``could not be read`` are now different states:
:attr:`LicenseEntitlements.error` carries the second, and callers that would
otherwise treat ``None`` as "no limit applies" must consult it.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from docking_pro.logging_config import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class LicenseEntitlements:
    """Seat / job quotas.

    ``None`` means unlimited for that dimension -- but ONLY when :attr:`error`
    is None. With ``error`` set, ``seats`` and ``jobs_per_month`` are not
    "unlimited"; they are unknown, because the configured quota could not be
    read. The two were the same value until this field existed.
    """

    seats: int | None = None
    jobs_per_month: int | None = None
    metering_enabled: bool = False
    #: Why the configured quota could not be read, or ``None`` when there was
    #: nothing to read (unset, which really is unlimited) or it read cleanly.
    error: str | None = None

    @property
    def limits_unknown(self) -> bool:
        """True when a quota was configured and could not be read."""
        return self.error is not None


def _parse_nonneg_int(raw: str | None) -> tuple[int | None, str | None]:
    """``(limit, error)``. ``(None, None)`` is a genuine "unlimited".

    A value that is not a non-negative integer is an ``error``, not an
    "unlimited": ``DOCKING_PRO_LICENSE_SEATS=twenty-five`` and
    ``DOCKING_PRO_LICENSE_SEATS=-5`` both used to hand out unlimited seats.
    ``0`` stays unlimited -- that is the documented convention, deliberately set.
    """
    if raw is None or not str(raw).strip():
        return None, None
    text = str(raw).strip()
    try:
        value = int(text)
    except ValueError:
        return None, f"{text!r} is not a whole number"
    if value < 0:
        return None, f"{text!r} is negative"
    # 0 = unlimited (same convention as Chat 3 contract).
    return (None if value == 0 else value), None


def _load_entitlements_dict(raw: str) -> tuple[dict, str | None]:
    """``(data, error)`` from inline JSON or a readable file path.

    ``({}, None)`` only for a blank value -- nothing was configured. Every other
    empty result carries the reason it is empty, because "no entitlements
    configured" and "the entitlements I configured did not load" are different
    facts and the caller publishes one of them as a licence term.
    """
    text = raw.strip()
    if not text:
        return {}, None
    if text.startswith("{") or text.startswith("["):
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            return {}, f"DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON is not valid JSON: {exc}"
        if not isinstance(data, dict):
            return {}, (
                "DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON parsed as "
                f"{type(data).__name__}, not an object"
            )
        return data, None

    path = Path(text).expanduser()
    if not path.is_file():
        return {}, f"entitlements file not found: {path}"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        return {}, f"entitlements file {path} could not be read: {exc}"
    if not isinstance(data, dict):
        return {}, f"entitlements file {path} holds {type(data).__name__}, not an object"
    return data, None


def _entitlements_from_dict(data: dict) -> LicenseEntitlements:
    seats, seats_error = _parse_nonneg_int(
        None if data.get("seats") is None else str(data.get("seats"))
    )
    jobs, jobs_error = _parse_nonneg_int(
        None
        if data.get("jobs_per_month") is None
        else str(data.get("jobs_per_month"))
    )
    errors = [
        f"seats: {seats_error}" if seats_error else "",
        f"jobs_per_month: {jobs_error}" if jobs_error else "",
    ]
    error = "; ".join(part for part in errors if part) or None
    # With a limit unreadable, metering must stay ON: switching it off is how an
    # unreadable quota became an unenforced one.
    metering = bool(data.get("metering", seats is not None or jobs is not None)) or (
        error is not None
    )
    return LicenseEntitlements(
        seats=seats,
        jobs_per_month=jobs,
        metering_enabled=metering,
        error=error,
    )


def load_entitlements() -> LicenseEntitlements:
    """Parse seats/jobs from companion env (JSON file/blob or scalar envs).

    Does **not** read HMAC license keys — older keys without companion env remain
    unlimited. Quotas only enforce when ``Feature.IDENTITY_METERING`` is on
    (Enterprise) and a limit is set.

    A quota that was configured and could not be read comes back with
    :attr:`LicenseEntitlements.error` set and ``metering_enabled`` True, and is
    logged at WARNING every time it is loaded. It is **not** reported as
    unlimited.
    """
    json_raw = os.environ.get("DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON", "").strip()
    if json_raw:
        data, load_error = _load_entitlements_dict(json_raw)
        if data:
            resolved = _entitlements_from_dict(data)
            if resolved.error:
                logger.warning(
                    "Licence entitlements could not be read in full (%s); seat/job "
                    "limits are UNKNOWN, not unlimited.",
                    resolved.error,
                )
            return resolved
        if load_error:
            logger.warning(
                "Licence entitlements could not be read (%s); seat/job limits are "
                "UNKNOWN, not unlimited.",
                load_error,
            )
            return LicenseEntitlements(metering_enabled=True, error=load_error)
        # Configured, parsed, and empty: an explicit "{}" really does mean
        # nothing is limited, so fall through to the scalar envs as before.

    seats, seats_error = _parse_nonneg_int(os.environ.get("DOCKING_PRO_LICENSE_SEATS"))
    jobs, jobs_error = _parse_nonneg_int(
        os.environ.get("DOCKING_PRO_LICENSE_JOBS_PER_MONTH")
    )
    errors = [
        f"DOCKING_PRO_LICENSE_SEATS: {seats_error}" if seats_error else "",
        f"DOCKING_PRO_LICENSE_JOBS_PER_MONTH: {jobs_error}" if jobs_error else "",
    ]
    error = "; ".join(part for part in errors if part) or None
    if error:
        logger.warning(
            "Licence entitlements could not be read (%s); seat/job limits are "
            "UNKNOWN, not unlimited.",
            error,
        )
    metering = seats is not None or jobs is not None or error is not None
    return LicenseEntitlements(
        seats=seats,
        jobs_per_month=jobs,
        metering_enabled=metering,
        error=error,
    )
