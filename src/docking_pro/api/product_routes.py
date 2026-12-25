"""Product basics for the React UI: legal texts, support link, update check, crash reports.

Configuration lives in ``config/product.yaml`` (all keys optional)::

    help_url: https://example.com/docs
    support_email: support@example.com
    support_url: https://example.com/support
    update_manifest_url: https://example.com/arene/latest.json
    crash_report_url: https://example.com/arene/crash
    report_url: https://example.com/arene/v1/reports

Environment overrides: ``DOCKING_PRO_HELP_URL``, ``DOCKING_PRO_SUPPORT_EMAIL``,
``DOCKING_PRO_SUPPORT_URL``, ``DOCKING_PRO_UPDATE_MANIFEST_URL``,
``DOCKING_PRO_CRASH_REPORT_URL``, ``DOCKING_PRO_REPORT_URL``.

``report_url`` is where **Report this problem** posts (see
:mod:`docking_pro.api.report_routes`); ``crash_report_url`` is the separate,
opt-in, off-by-default automatic one, and is used as a fallback when only it is
set.

Rules this module keeps:

* The update check runs only when the user asks. It sends one plain GET to the
  configured manifest URL (no query string, no identifiers) and never
  downloads or installs anything.
* Crash reporting is off by default. Nothing is sent unless an administrator
  turned it on; the preview endpoint returns byte-for-byte what would be sent.
* Legal texts ship in ``docking_pro/legal/``; a file of the same name in
  ``config/legal/`` replaces it without a code change; acceptance is re-asked whenever a text's version
  line changes.
"""

from __future__ import annotations

import json
import os
import re
import threading
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from docking_pro.logging_config import get_logger
from docking_pro.paths import get_project_root

logger = get_logger(__name__)

LEGAL_DOCS = {"eula": "eula.md", "privacy": "privacy.md"}
PACKAGED_LEGAL_DIR = Path(__file__).resolve().parent.parent / "legal"
MANIFEST_MAX_BYTES = 64 * 1024
CRASH_MAX_FIELD = 4000
_LOCK = threading.Lock()


# ------------------------------------------------------------------ config


def _config() -> dict[str, Any]:
    path = get_project_root() / "config" / "product.yaml"
    data: dict[str, Any] = {}
    if path.is_file():
        try:
            import yaml

            loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            if isinstance(loaded, dict):
                data = loaded
        except Exception as exc:  # malformed file must not break the app
            logger.warning("config/product.yaml could not be read: %s", exc)
    for key in (
        "help_url",
        "support_email",
        "support_url",
        "update_manifest_url",
        "crash_report_url",
        "report_url",
    ):
        env = os.environ.get(f"DOCKING_PRO_{key.upper()}")
        if env is not None and env.strip():
            data[key] = env.strip()
    return data


def _http_url(value: Any) -> str | None:
    text = str(value or "").strip()
    return text if re.match(r"^https?://[^\s]+$", text, re.IGNORECASE) else None


def product_version() -> str:
    path = get_project_root() / "VERSION"
    try:
        return path.read_text(encoding="utf-8").strip() or "0.0.0"
    except OSError:
        return "0.0.0"


def _data_dir() -> Path:
    path = get_project_root() / "data" / "product"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return default


def _write_json(path: Path, payload: Any) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


# ------------------------------------------------------------------ legal


def legal_doc(kind: str) -> dict[str, Any]:
    """Text, version and draft flag of one legal document."""
    filename = LEGAL_DOCS[kind]
    # config/legal/ (customer-editable) overrides the texts shipped in the package.
    text = ""
    source = None
    for path in (get_project_root() / "config" / "legal" / filename, PACKAGED_LEGAL_DIR / filename):
        try:
            text = path.read_text(encoding="utf-8")
            source = "config" if "config" in path.parts else "packaged"
            break
        except OSError:
            continue
    match = re.search(r"^Version:\s*(.+)$", text, re.MULTILINE)
    version = match.group(1).strip() if match else ("missing" if not text else "unversioned")
    return {
        "kind": kind,
        "version": version,
        "draft": "DRAFT" in text[:600].upper(),
        "text": text,
        "available": bool(text.strip()),
        "source": source,
    }


def _who(caller: Any) -> str:
    email = getattr(caller, "email", None)
    return str(email) if email else "local"


def acceptance_for(who: str) -> dict[str, Any]:
    records = _read_json(_data_dir() / "legal_acceptance.json", {})
    return records.get(who, {}) if isinstance(records, dict) else {}


def record_acceptance(who: str, versions: dict[str, str]) -> dict[str, Any]:
    with _LOCK:
        path = _data_dir() / "legal_acceptance.json"
        records = _read_json(path, {})
        if not isinstance(records, dict):
            records = {}
        entry = {
            **{f"{kind}_version": ver for kind, ver in versions.items()},
            "accepted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "app_version": product_version(),
        }
        records[who] = entry
        _write_json(path, records)
        return entry


# ------------------------------------------------------------------ updates


def _version_tuple(text: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", str(text or ""))
    return tuple(int(n) for n in nums[:4]) or (0,)


def check_for_update(manifest_url: str | None, current: str, *, timeout_s: float = 6.0) -> dict[str, Any]:
    """Read the version manifest. Never downloads or installs a build.

    Expected manifest JSON: ``{"latest_version": "1.1.0", "released": "...",
    "notes_url": "https://...", "download_url": "https://...", "message": "...",
    "fixes": ["E2104", ...]}``.

    ``fixes`` names the error codes the release fixes, so an error view can say
    **Fixed in 1.0.6 · Update now** instead of inviting a report for something
    already repaired (see :mod:`docking_pro.api.report_routes`). It is optional;
    a manifest without it reads as "fixes nothing we can name".
    """
    base = {"current_version": current, "manifest_url": manifest_url, "update_available": False}
    if not manifest_url:
        return {**base, "status": "not_configured", "message": "Update checks are not configured for this install."}
    request = urllib.request.Request(
        manifest_url,
        headers={"Accept": "application/json", "User-Agent": f"AreneDocking/{current}"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as resp:  # noqa: S310 - http(s) only, checked above
            raw = resp.read(MANIFEST_MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        return {**base, "status": "error", "message": f"The update server answered HTTP {exc.code}."}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        return {**base, "status": "error", "message": f"The update server could not be reached ({reason})."}
    if len(raw) > MANIFEST_MAX_BYTES:
        return {**base, "status": "error", "message": "The version manifest is larger than expected; it was ignored."}
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {**base, "status": "error", "message": "The version manifest is not valid JSON."}
    if not isinstance(manifest, dict) or not str(manifest.get("latest_version") or "").strip():
        return {**base, "status": "error", "message": "The version manifest has no latest_version."}
    latest = str(manifest["latest_version"]).strip()[:40]
    newer = _version_tuple(latest) > _version_tuple(current)
    return {
        **base,
        "status": "ok",
        "latest_version": latest,
        "released": str(manifest.get("released") or "")[:40] or None,
        "notes_url": _http_url(manifest.get("notes_url")),
        "download_url": _http_url(manifest.get("download_url")),
        "update_available": newer,
        "message": str(manifest.get("message") or "")[:500] or None,
        # Error codes this release fixes. Capped, and each one normalised, so a
        # hostile or broken manifest cannot push arbitrary text into an error view.
        "fixes": [
            re.sub(r"[^A-Za-z0-9]", "", str(code))[:10]
            for code in (manifest.get("fixes") or [])[:200]
            if re.sub(r"[^A-Za-z0-9]", "", str(code))
        ]
        if isinstance(manifest.get("fixes"), list)
        else [],
    }


# ------------------------------------------------------------------ crash reports

_SCRUBBERS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "<email>"),
    (re.compile(r"(?i)(x-api-key|api[_-]?key|token|secret|password|authorization)([\"'\s:=]+)([^\s\"',;]+)"), r"\1\2<redacted>"),
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/-]+=*"), r"\1 <redacted>"),
    (re.compile(r"(?i)([A-Z]:\\Users\\)[^\\\s\"']+"), r"\1<user>"),
    (re.compile(r"(/mnt/[a-z]/Users/)[^/\s\"']+"), r"\1<user>"),
    (re.compile(r"(/home/|/Users/)[^/\s\"']+"), r"\1<user>"),
    (re.compile(r"(?i)\b(?:\d{1,3}\.){3}\d{1,3}\b"), "<ip>"),
    (re.compile(r"[?&](?:[^=&\s]+)=[^&\s\"']*"), "?<query>"),
]


def scrub(text: Any, limit: int = CRASH_MAX_FIELD) -> str:
    out = str(text or "")
    for pattern, repl in _SCRUBBERS:
        out = pattern.sub(repl, out)
    return out[:limit]


class CrashReportIn(BaseModel):
    kind: str = Field(default="error", max_length=40)
    message: str = Field(default="", max_length=20000)
    stack: str = Field(default="", max_length=40000)
    route: str = Field(default="", max_length=400)
    user_agent: str = Field(default="", max_length=600)
    occurred_at: str = Field(default="", max_length=60)


def build_crash_payload(report: CrashReportIn, *, tier: str) -> dict[str, Any]:
    """The exact JSON a crash report sends. Preview and send both use this."""
    route = scrub(report.route, 200).split("?")[0]
    return {
        "schema": "arene-crash/1",
        "app_version": product_version(),
        "tier": tier,
        "kind": scrub(report.kind, 40),
        "message": scrub(report.message, 1000),
        "stack": scrub(report.stack, CRASH_MAX_FIELD),
        "route": route,
        "user_agent": scrub(report.user_agent, 300),
        "occurred_at": scrub(report.occurred_at, 40),
    }


def crash_settings() -> dict[str, Any]:
    data = _read_json(_data_dir() / "settings.json", {})
    enabled = bool(data.get("crash_reports_enabled")) if isinstance(data, dict) else False
    return {"crash_reports_enabled": enabled, "changed_at": (data or {}).get("crash_reports_changed_at")}


def set_crash_reports(enabled: bool, who: str) -> dict[str, Any]:
    with _LOCK:
        path = _data_dir() / "settings.json"
        data = _read_json(path, {})
        if not isinstance(data, dict):
            data = {}
        data["crash_reports_enabled"] = bool(enabled)
        data["crash_reports_changed_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        data["crash_reports_changed_by"] = who
        _write_json(path, data)
    return crash_settings()


#: Most of an answer we will read back from a post. The report endpoint replies
#: with a few hundred bytes; anything larger is not an answer we can use, and
#: reading it unbounded would let a hostile endpoint sit on our memory.
MAX_RESPONSE_BYTES = 64 * 1024


def _post_json(
    url: str, payload: dict[str, Any], timeout_s: float = 8.0
) -> tuple[int, dict[str, Any] | None]:
    """POST ``payload`` as JSON; return the status and the answer's JSON object.

    The answer matters because the report endpoint allocates the customer's
    ticket number and returns it. It is ``None`` whenever we cannot trust it —
    not JSON, not an object, or too big — so a caller never has to tell a
    malformed answer from an absent one.
    """
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": f"AreneDocking/{product_version()}"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout_s) as resp:  # noqa: S310 - http(s) only
        status = int(resp.status)
        raw = resp.read(MAX_RESPONSE_BYTES + 1)
    if len(raw) > MAX_RESPONSE_BYTES:
        return status, None
    try:
        parsed = json.loads(raw.decode("utf-8", "replace"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return status, None
    return status, parsed if isinstance(parsed, dict) else None


# ---------------------------------------------- shared with report_routes.py
# Thin public names so the user-initiated bug report (report_routes.py) reuses
# exactly this module's configuration, URL validation, tier lookup and HTTP
# post, rather than growing a second copy of each.


def product_config() -> dict[str, Any]:
    """``config/product.yaml`` with the environment overrides applied."""
    return _config()


def http_url(value: Any) -> str | None:
    """``value`` if it is an http(s) URL, else None."""
    return _http_url(value)


def post_json(
    url: str, payload: dict[str, Any], timeout_s: float = 8.0
) -> tuple[int, dict[str, Any] | None]:
    """POST ``payload`` as JSON; return ``(status, answer)``.

    ``answer`` is the endpoint's JSON object, or ``None`` when it did not send
    one we can use. See :func:`_post_json`.
    """
    return _post_json(url, payload, timeout_s)


def current_tier_name() -> str:
    """The tier name, or ``unknown`` when it cannot be resolved."""
    return _tier()


# ------------------------------------------------------------------ routes


class AcceptBody(BaseModel):
    eula_version: str
    privacy_version: str


class CrashSettingsBody(BaseModel):
    enabled: bool


def _require_admin_if_rbac(caller: Any) -> None:
    if caller is None or not getattr(caller, "rbac_enforced", False):
        return
    from docking_pro.licensing.rbac import Role

    if getattr(caller, "role", None) != Role.ADMIN:
        raise HTTPException(status_code=403, detail="Only an administrator can change crash reporting.")


def _tier() -> str:
    try:
        from docking_pro.licensing.tier_manager import get_tier_manager

        return get_tier_manager().tier.value
    except Exception:
        return "unknown"


def register_product_routes(router: APIRouter, *, auth_fn) -> None:
    @router.get("/ui/product/info")
    def product_info(x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> dict[str, Any]:
        auth_fn(x_api_key)
        cfg = _config()
        email = str(cfg.get("support_email") or "").strip()
        return {
            "version": product_version(),
            "help_url": _http_url(cfg.get("help_url")),
            "support_url": _http_url(cfg.get("support_url")),
            "support_email": email if re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email) else None,
            "update_manifest_url": _http_url(cfg.get("update_manifest_url")),
            "crash_report_url": _http_url(cfg.get("crash_report_url")),
            "report_url": _http_url(cfg.get("report_url")),
            **crash_settings(),
        }

    @router.get("/ui/product/legal")
    def legal(x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> dict[str, Any]:
        caller = auth_fn(x_api_key)
        docs = {kind: legal_doc(kind) for kind in LEGAL_DOCS}
        accepted = acceptance_for(_who(caller))
        current = all(
            docs[kind]["available"] and accepted.get(f"{kind}_version") == docs[kind]["version"] for kind in docs
        )
        return {"documents": docs, "acceptance": accepted or None, "accepted_current": current}

    @router.post("/ui/product/legal/accept")
    def accept_legal(body: AcceptBody, x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> dict[str, Any]:
        caller = auth_fn(x_api_key)
        docs = {kind: legal_doc(kind) for kind in LEGAL_DOCS}
        sent = {"eula": body.eula_version, "privacy": body.privacy_version}
        for kind, doc in docs.items():
            if not doc["available"]:
                raise HTTPException(status_code=409, detail=f"The {kind} text is missing on this install.")
            if sent[kind] != doc["version"]:
                raise HTTPException(
                    status_code=409, detail=f"The {kind} text changed while it was open. Reload and read it again."
                )
        entry = record_acceptance(_who(caller), sent)
        return {"accepted_current": True, "acceptance": entry}

    @router.post("/ui/product/update-check")
    def update_check(x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> dict[str, Any]:
        auth_fn(x_api_key)
        return check_for_update(_http_url(_config().get("update_manifest_url")), product_version())

    @router.put("/ui/product/crash-reports")
    def put_crash_settings(
        body: CrashSettingsBody, x_api_key: str | None = Header(default=None, alias="X-API-Key")
    ) -> dict[str, Any]:
        caller = auth_fn(x_api_key)
        _require_admin_if_rbac(caller)
        return set_crash_reports(body.enabled, _who(caller))

    @router.post("/ui/product/crash-reports/preview")
    def preview_crash(body: CrashReportIn, x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> dict[str, Any]:
        auth_fn(x_api_key)
        return {
            "payload": build_crash_payload(body, tier=_tier()),
            "endpoint": _http_url(_config().get("crash_report_url")),
            **crash_settings(),
        }

    @router.post("/ui/product/crash-reports")
    def send_crash(body: CrashReportIn, x_api_key: str | None = Header(default=None, alias="X-API-Key")) -> dict[str, Any]:
        auth_fn(x_api_key)
        if not crash_settings()["crash_reports_enabled"]:
            # Defense in depth: the UI never calls this while off, and the server refuses too.
            return {"sent": False, "reason": "Crash reporting is off. Nothing was sent."}
        endpoint = _http_url(_config().get("crash_report_url"))
        if not endpoint:
            return {"sent": False, "reason": "No crash-report endpoint is configured. Nothing was sent."}
        payload = build_crash_payload(body, tier=_tier())
        try:
            status, _answer = _post_json(endpoint, payload)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            logger.info("Crash report not delivered: %s", exc)
            return {"sent": False, "reason": "The crash-report server could not be reached. Nothing was sent."}
        return {"sent": 200 <= status < 300, "status": status}
