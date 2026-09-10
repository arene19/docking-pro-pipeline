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
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LicenseEntitlements:
    """Seat / job quotas. ``None`` means unlimited for that dimension."""

    seats: int | None = None
    jobs_per_month: int | None = None
    metering_enabled: bool = False


def _parse_nonneg_int(raw: str | None) -> int | None:
    if raw is None or not str(raw).strip():
        return None
    try:
        value = int(str(raw).strip())
    except ValueError:
        return None
    if value < 0:
        return None
    # 0 = unlimited (same convention as Chat 3 contract).
    return None if value == 0 else value


def _load_entitlements_dict(raw: str) -> dict:
    """Parse inline JSON or, if ``raw`` is a readable file path, load that file."""
    text = raw.strip()
    if not text:
        return {}
    if text.startswith("{") or text.startswith("["):
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    path = Path(text).expanduser()
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            return {}
        return data if isinstance(data, dict) else {}
    return {}


def _entitlements_from_dict(data: dict) -> LicenseEntitlements:
    seats = _parse_nonneg_int(
        None if data.get("seats") is None else str(data.get("seats"))
    )
    jobs = _parse_nonneg_int(
        None
        if data.get("jobs_per_month") is None
        else str(data.get("jobs_per_month"))
    )
    metering = bool(data.get("metering", seats is not None or jobs is not None))
    return LicenseEntitlements(
        seats=seats,
        jobs_per_month=jobs,
        metering_enabled=metering,
    )


def load_entitlements() -> LicenseEntitlements:
    """Parse seats/jobs from companion env (JSON file/blob or scalar envs).

    Does **not** read HMAC license keys — older keys without companion env remain
    unlimited. Quotas only enforce when ``Feature.IDENTITY_METERING`` is on
    (Enterprise) and a limit is set.
    """
    json_raw = os.environ.get("DOCKING_PRO_LICENSE_ENTITLEMENTS_JSON", "").strip()
    if json_raw:
        data = _load_entitlements_dict(json_raw)
        if data:
            return _entitlements_from_dict(data)

    seats = _parse_nonneg_int(os.environ.get("DOCKING_PRO_LICENSE_SEATS"))
    jobs = _parse_nonneg_int(os.environ.get("DOCKING_PRO_LICENSE_JOBS_PER_MONTH"))
    metering = seats is not None or jobs is not None
    return LicenseEntitlements(
        seats=seats,
        jobs_per_month=jobs,
        metering_enabled=metering,
    )
