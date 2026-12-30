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
  downloads or installs anything. ``DOCKING_PRO_UPDATE_CHECK=0`` turns it off
  entirely, for labs that must approve each version before it reaches users.
* While this install knows an update public key, a manifest that is not
  signed by it is refused whole - no version, no notes, no download link.
  A manifest's signed ``manifest_url`` moves future checks to another address
  (see :mod:`docking_pro.updates.source`); an unverified one never does, and
  a site mirroring the manifest itself turns that off with
  ``update_follow_manifest_url: false``.
* Crash reporting is off by default. Nothing is sent unless an administrator
  turned it on; the preview endpoint returns byte-for-byte what would be sent.
* Legal texts ship in ``docking_pro/legal/``; a file of the same name in
  ``config/legal/`` replaces it without a code change; acceptance is re-asked whenever a text's version
  line changes.
"""

from __future__ import annotations

import http.client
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
from docking_pro.updates.signing import verify_manifest
from docking_pro.updates.source import (
    SHIPPED_MANIFEST_URL,
    SHIPPED_PUBLIC_KEY,
    manifest_fetch_url,
    record_redirect,
    redirect_in,
    resolve_manifest_url,
)

logger = get_logger(__name__)

# Where "Report a problem" and the error view send a lab when nothing is
# configured. Without it a report can only be saved to disk: the report
# endpoint (plan step 15) is not deployed, so an install with neither an
# endpoint nor an address has nowhere to send anything. A lab's own
# config/product.yaml support_email, or DOCKING_PRO_SUPPORT_EMAIL, still wins.
# Moves to an address on our own domain once there is one (plan, "Start now").
SHIPPED_SUPPORT_EMAIL = "arene.docking.support@gmail.com"

LEGAL_DOCS = {"eula": "eula.md", "privacy": "privacy.md"}
PACKAGED_LEGAL_DIR = Path(__file__).resolve().parent.parent / "legal"
MANIFEST_MAX_BYTES = 64 * 1024
CRASH_MAX_FIELD = 4000
_LOCK = threading.Lock()


# ------------------------------------------------------------------ config


def _config() -> dict[str, Any]:
    data = _configured()
    if not str(data.get("update_manifest_url") or "").strip():
        shipped = _shipped_manifest_url()
        if shipped:
            data["update_manifest_url"] = shipped
    if not str(data.get("support_email") or "").strip() and SHIPPED_SUPPORT_EMAIL:
        data["support_email"] = SHIPPED_SUPPORT_EMAIL
    return data


def _configured() -> dict[str, Any]:
    """``config/product.yaml`` and the environment, without any shipped default."""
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
        "update_public_key",
        "update_follow_manifest_url",
        "crash_report_url",
        "report_url",
    ):
        env = os.environ.get(f"DOCKING_PRO_{key.upper()}")
        if env is not None and env.strip():
            data[key] = env.strip()
    return data


def manifest_url_is_shipped_default(url: Any) -> bool:
    """True when ``url`` is only the build's default, not an address anybody configured.

    The shipped address is asked only when the user clicks "Check for updates"
    (:mod:`docking_pro.updates.source`); anything that would ask it on its own,
    such as the fixed-in lookup behind Report this problem, checks this first.
    An address set in ``config/product.yaml`` or the environment is never the
    shipped default, even when it is spelled the same.
    """
    text = str(url or "").strip()
    if not text or text != SHIPPED_MANIFEST_URL:
        return False
    return not str(_configured().get("update_manifest_url") or "").strip()


def _shipped_manifest_url() -> str:
    """The update address an install asks when nothing is configured.

    The build's stable-channel address for Academic and Pro, and nothing for
    Enterprise, whose labs approve each version and configure an address (or
    pin) themselves (decision 5 in docs/INSTALL_ROUTE_B_PLAN.md). Read at call
    time from this module, so a test can blank it.
    """
    if not SHIPPED_MANIFEST_URL:
        return ""
    try:
        from docking_pro.licensing.tier_manager import ProductTier, get_tier_manager

        if get_tier_manager().tier == ProductTier.ENTERPRISE:
            return ""
    except Exception as exc:  # the tier must not decide whether Settings loads
        logger.warning("Could not read the tier for the default update address: %s", exc)
        return ""
    return SHIPPED_MANIFEST_URL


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


def update_public_key(cfg: dict[str, Any] | None = None) -> str:
    """The key this install trusts to have signed a manifest.

    ``config/product.yaml``'s ``update_public_key`` (or
    ``DOCKING_PRO_UPDATE_PUBLIC_KEY``) first, then whatever the build shipped.
    Empty means this install cannot verify anything, and so also cannot be
    redirected to another update host.
    """
    cfg = _config() if cfg is None else cfg
    return str(cfg.get("update_public_key") or "").strip() or SHIPPED_PUBLIC_KEY


def update_redirect_allowed(cfg: dict[str, Any] | None = None) -> bool:
    """Whether a verified manifest may move this install to another address.

    On by default: it is how a change of update host reaches installs at all.
    A site that mirrors ``latest.json`` on its own server sets
    ``update_follow_manifest_url: false``, because our manifest names our
    address and a byte-for-byte mirror would otherwise send their installs
    straight back out to us - which is the thing they configured a mirror to
    avoid.
    """
    cfg = _config() if cfg is None else cfg
    raw = str(cfg.get("update_follow_manifest_url", "")).strip().lower()
    return raw not in {"0", "false", "off", "no"}


def update_checks_enabled() -> bool:
    """``DOCKING_PRO_UPDATE_CHECK=0`` turns update checking off.

    Regulated labs approve each version before it reaches users (GxP change
    control), so an install has to be able to stop asking at all.
    """
    raw = str(os.environ.get("DOCKING_PRO_UPDATE_CHECK") or "").strip().lower()
    return raw not in {"0", "false", "off", "no"}


def check_for_update(
    manifest_url: str | None,
    current: str,
    *,
    timeout_s: float = 6.0,
    public_key: str | None = None,
    follow_redirect: bool | None = None,
) -> dict[str, Any]:
    """Read the version manifest. Never downloads or installs a build.

    Expected manifest JSON: ``{"latest_version": "1.1.0", "released": "...",
    "notes_url": "https://...", "download_url": "https://...", "message": "...",
    "fixes": ["E2104", ...]}``.

    ``fixes`` names the error codes the release fixes, so an error view can say
    **Fixed in 1.0.6 · Update now** instead of inviting a report for something
    already repaired (see :mod:`docking_pro.api.report_routes`). It is optional;
    a manifest without it reads as "fixes nothing we can name".

    ``manifest_url`` is the configured address. The address actually asked may
    be one a previous, verified manifest redirected this install to; it is
    reported back as ``manifest_url``, with the configured one as
    ``configured_manifest_url``.
    """
    configured = manifest_url
    if not update_checks_enabled():
        return {
            "current_version": current,
            "manifest_url": configured,
            "configured_manifest_url": configured,
            "update_available": False,
            "verified": False,
            "status": "disabled",
            "message": "Update checks are turned off on this install (DOCKING_PRO_UPDATE_CHECK=0).",
        }
    asked, _recorded = resolve_manifest_url(configured)
    base = {
        "current_version": current,
        "manifest_url": asked,
        "configured_manifest_url": configured,
        "update_available": False,
        "verified": False,
        "manifest_url_moved_to": None,
    }
    if not asked:
        return {**base, "status": "not_configured", "message": "Update checks are not configured for this install."}
    if not manifest_fetch_url(asked):
        return {
            **base,
            "status": "error",
            "message": (
                "The update address must start with https:// (http:// is accepted only for "
                "an address on this computer), so it was not asked."
            ),
        }
    request = urllib.request.Request(
        asked,
        headers={"Accept": "application/json", "User-Agent": f"AreneDocking/{current}"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as resp:  # noqa: S310 - http(s) only, checked above
            raw = resp.read(MANIFEST_MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        return {**base, "status": "error", "message": f"The update server answered HTTP {exc.code}."}
    except http.client.IncompleteRead as exc:
        # A reply cut off mid-body, on the manifest or on a redirect's body inside
        # urlopen. Not an OSError, so left alone it reached the route as a 500.
        # Answered like a short Content-Length body, which lands on the same
        # sentence below, so the framing of a cut-off reply does not matter.
        logger.info("The update manifest from %s was cut short: %s", asked, exc)
        return {**base, "status": "error", "message": "The version manifest is not valid JSON."}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", exc)
        return {**base, "status": "error", "message": f"The update server could not be reached ({reason})."}
    if len(raw) > MANIFEST_MAX_BYTES:
        return {**base, "status": "error", "message": "The version manifest is larger than expected; it was ignored."}
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {**base, "status": "error", "message": "The version manifest is not valid JSON."}
    key = update_public_key() if public_key is None else public_key
    verified = False
    if key:
        ok, reason = verify_manifest(manifest, key)
        if not ok:
            # Refused whole, deliberately: a manifest we cannot place is not a
            # weaker manifest, it is one somebody else may have written.
            logger.warning("Refused the update manifest from %s: %s", asked, reason)
            return {
                **base,
                "status": "error",
                "message": f"The version manifest was refused: {reason}.",
            }
        verified = True
    elif isinstance(manifest, dict) and manifest.get("manifest_url"):
        logger.warning(
            "The manifest from %s asks future checks to move, but this install has no update "
            "public key, so the redirect was ignored.",
            asked,
        )
    base = {**base, "verified": verified}

    # Only a verified manifest may move this install to another update host:
    # an unsigned redirect would hand every future update for this install to
    # whoever answered this one request. See docking_pro.updates.source.
    if verified:
        target = redirect_in(manifest, asked=asked)
        if target and (update_redirect_allowed() if follow_redirect is None else follow_redirect):
            record_redirect(asked=asked, new_url=target, configured=configured)
            base = {**base, "manifest_url_moved_to": target}
        elif target:
            logger.info(
                "The manifest from %s names %s for future checks, but this install is "
                "configured not to follow that (update_follow_manifest_url).",
                asked,
                target,
            )

    if not isinstance(manifest, dict) or not str(manifest.get("latest_version") or "").strip():
        if base["manifest_url_moved_to"]:
            # A pointer-only manifest at the old host is a legitimate step of a
            # host migration: it carries the new address and nothing else.
            return {
                **base,
                "status": "moved",
                "message": f"Update checks now use {base['manifest_url_moved_to']}.",
            }
        return {**base, "status": "error", "message": "The version manifest has no latest_version."}
    latest = str(manifest["latest_version"]).strip()[:40]
    newer = _version_tuple(latest) > _version_tuple(current)
    # The licence's update period, checked against the release's signed build
    # date. Only a verified manifest's date is believed; an unverified one says
    # nothing about entitlement either way (``entitled`` is None).
    entitled: bool | None = None
    maintenance: dict[str, Any] | None = None
    if verified and newer:
        from docking_pro.updates.maintenance import evaluate

        # Read-only: a check never moves the clock mark. Only an install does,
        # so a clock that was briefly wrong at check time cannot ratchet it.
        verdict = evaluate(manifest, current_version=current, observe=False)
        entitled, maintenance = verdict.allowed, verdict.as_dict()
        if not verdict.allowed:
            logger.info("Release %s is outside this install's entitlement: %s", latest, verdict.reason)
    return {
        **base,
        "status": "ok",
        "entitled": entitled,
        "maintenance": maintenance,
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
    not JSON, not an object, too big, or cut short — so a caller never has to
    tell a malformed answer from an absent one.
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
        try:
            raw = resp.read(MAX_RESPONSE_BYTES + 1)
        except http.client.IncompleteRead:
            # The endpoint took the post and answered 2xx; only its body was cut
            # short. Same as a body we cannot parse: delivered, no answer. It is
            # not an OSError, so left alone it would reach the caller as a 500.
            return status, None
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
            # Which address this install actually asks, which is the configured
            # one unless a signed manifest moved it. Support needs to be able
            # to see that without reading files on a customer's PC.
            "update_manifest_url_in_use": resolve_manifest_url(_http_url(cfg.get("update_manifest_url")))[0],
            "update_checks_enabled": update_checks_enabled(),
            "update_signature_checked": bool(update_public_key(cfg)),
            "update_follows_manifest_url": update_redirect_allowed(cfg),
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
        cfg = _config()
        return check_for_update(
            _http_url(cfg.get("update_manifest_url")),
            product_version(),
            public_key=update_public_key(cfg),
            follow_redirect=update_redirect_allowed(cfg),
        )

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
