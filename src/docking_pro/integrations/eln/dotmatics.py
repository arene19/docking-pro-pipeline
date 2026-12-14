"""Dotmatics ELN connector — configurable REST adapter.

Dotmatics deployments typically expose customer-specific REST or Browser API
routes rather than one public Studies API. This module is a pragmatic
**configurable REST adapter for Dotmatics-compatible endpoints**, not a full
Studies API client.

Customers set ``DOCKING_PRO_DOTMATICS_BASE_URL`` and optionally
``DOCKING_PRO_DOTMATICS_ENDPOINT_PATH`` (default ``/api/v1/results``) so the
POST target matches their tenant without code changes. Auth is either a bearer
token (``DOCKING_PRO_DOTMATICS_API_TOKEN``) or HTTP Basic
(``DOCKING_PRO_DOTMATICS_USER`` + ``DOCKING_PRO_DOTMATICS_PASSWORD``). A study or
project id is required (``STUDY_ID`` or ``PROJECT_ID``).

``push_hits`` POSTs the serialized ``HitExportPayload`` (plus study/project
context and an optional field rename map from
``DOCKING_PRO_DOTMATICS_FIELD_MAP``). No vendor SDK — ``requests`` only.
"""

from __future__ import annotations

import json
import os
from typing import Any
from urllib.parse import urljoin

from docking_pro.integrations.eln.base import ElnConnector, ElnPushResult
from docking_pro.integrations.eln.dispatch import register_connector
from docking_pro.integrations.eln.payload import HitExportPayload
from docking_pro.integrations.safe_http import safe_post
from docking_pro.logging_config import get_logger

logger = get_logger(__name__)

DOTMATICS_BASE_URL_ENV = "DOCKING_PRO_DOTMATICS_BASE_URL"
DOTMATICS_API_TOKEN_ENV = "DOCKING_PRO_DOTMATICS_API_TOKEN"
DOTMATICS_USER_ENV = "DOCKING_PRO_DOTMATICS_USER"
DOTMATICS_PASSWORD_ENV = "DOCKING_PRO_DOTMATICS_PASSWORD"
DOTMATICS_STUDY_ID_ENV = "DOCKING_PRO_DOTMATICS_STUDY_ID"
DOTMATICS_PROJECT_ID_ENV = "DOCKING_PRO_DOTMATICS_PROJECT_ID"
DOTMATICS_ENDPOINT_PATH_ENV = "DOCKING_PRO_DOTMATICS_ENDPOINT_PATH"
DOTMATICS_FIELD_MAP_ENV = "DOCKING_PRO_DOTMATICS_FIELD_MAP"

_DEFAULT_ENDPOINT_PATH = "/api/v1/results"
_PLACEHOLDER_HOST = "YOUR.dotmatics.com"
_POST_TIMEOUT_S = 10


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def _resolve_study_or_project_id() -> str:
    return _env(DOTMATICS_STUDY_ID_ENV) or _env(DOTMATICS_PROJECT_ID_ENV)


def _has_auth() -> bool:
    if _env(DOTMATICS_API_TOKEN_ENV):
        return True
    return bool(_env(DOTMATICS_USER_ENV) and _env(DOTMATICS_PASSWORD_ENV))


def _normalize_base_url(raw: str) -> str:
    from docking_pro.integrations.url_safety import normalize_and_validate_eln_base_url

    normalized = raw.rstrip("/") + "/"
    if _is_placeholder_base_url(normalized):
        return normalized
    return normalize_and_validate_eln_base_url(raw)


def _is_placeholder_base_url(base_url: str) -> bool:
    return _PLACEHOLDER_HOST.lower() in base_url.lower()


def _resolve_endpoint_path() -> str:
    raw = _env(DOTMATICS_ENDPOINT_PATH_ENV) or _DEFAULT_ENDPOINT_PATH
    return raw.lstrip("/")


def _load_field_map() -> dict[str, str]:
    """Optional JSON object mapping payload keys → tenant field names."""
    raw = _env(DOTMATICS_FIELD_MAP_ENV)
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("Invalid %s JSON — ignoring field map", DOTMATICS_FIELD_MAP_ENV)
        return {}
    if not isinstance(parsed, dict):
        logger.warning("%s must be a JSON object — ignoring field map", DOTMATICS_FIELD_MAP_ENV)
        return {}
    out: dict[str, str] = {}
    for key, value in parsed.items():
        if isinstance(key, str) and isinstance(value, str) and key and value:
            out[key] = value
    return out


def _apply_field_map(data: Any, field_map: dict[str, str]) -> Any:
    if not field_map:
        return data
    if isinstance(data, dict):
        remapped: dict[str, Any] = {}
        for key, value in data.items():
            dest = field_map.get(key, key)
            remapped[dest] = _apply_field_map(value, field_map)
        return remapped
    if isinstance(data, list):
        return [_apply_field_map(item, field_map) for item in data]
    return data


def _build_request_body(payload: HitExportPayload) -> dict[str, Any]:
    body: dict[str, Any] = dict(payload.to_dict())
    study_id = _env(DOTMATICS_STUDY_ID_ENV)
    project_id = _env(DOTMATICS_PROJECT_ID_ENV)
    if study_id:
        body["study_id"] = study_id
    if project_id:
        body["project_id"] = project_id
    return _apply_field_map(body, _load_field_map())


def _auth_headers_and_tuple() -> tuple[dict[str, str], tuple[str, str] | None]:
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    token = _env(DOTMATICS_API_TOKEN_ENV)
    if token:
        headers["Authorization"] = f"Bearer {token}"
        return headers, None
    user = _env(DOTMATICS_USER_ENV)
    password = _env(DOTMATICS_PASSWORD_ENV)
    return headers, (user, password)


def _extract_external_id(response_json: Any) -> str | None:
    if not isinstance(response_json, dict):
        return None
    for key in ("id", "resultId", "result_id", "externalId", "external_id"):
        value = str(response_json.get(key) or "").strip()
        if value:
            return value
    results = response_json.get("results")
    if isinstance(results, list) and results:
        ids: list[str] = []
        for item in results:
            if isinstance(item, dict):
                rid = str(item.get("id") or "").strip()
                if rid:
                    ids.append(rid)
        if ids:
            return ids[0] if len(ids) == 1 else ",".join(ids)
    return None


class DotmaticsConnector(ElnConnector):
    """Push hit rows to a customer-configured Dotmatics-compatible REST endpoint."""

    name = "dotmatics"

    def is_configured(self) -> bool:
        base_url = _env(DOTMATICS_BASE_URL_ENV)
        study_or_project = _resolve_study_or_project_id()
        if not base_url or not study_or_project or not _has_auth():
            return False
        if _is_placeholder_base_url(base_url):
            return False
        return True

    def push_hits(self, payload: HitExportPayload) -> ElnPushResult:
        """POST serialized hit payload to the configured endpoint; never raises."""
        try:
            if not self.is_configured():
                return ElnPushResult(ok=False, error="dotmatics connector not configured")

            base_url = _normalize_base_url(_env(DOTMATICS_BASE_URL_ENV))
            path = _resolve_endpoint_path()
            url = urljoin(base_url, path)
            headers, auth = _auth_headers_and_tuple()
            body = _build_request_body(payload)

            # safe_post: every redirect hop re-checked, IP pinned, bearer or
            # Basic auth dropped on a cross-host hop (11#2).
            response = safe_post(
                url,
                json=body,
                headers=headers,
                auth=auth,
                timeout=_POST_TIMEOUT_S,
                allow_localhost_http=True,
            )
            if response.status_code >= 400:
                detail = (response.text or "").strip()[:500]
                logger.warning(
                    "Dotmatics results push failed for run %s: HTTP %s %s",
                    payload.run_id,
                    response.status_code,
                    detail,
                )
                return ElnPushResult(
                    ok=False,
                    error=f"HTTP {response.status_code}: {detail or response.reason}",
                )

            external_id: str | None = None
            try:
                external_id = _extract_external_id(response.json())
            except ValueError:
                external_id = None

            return ElnPushResult(ok=True, external_id=external_id)
        except Exception as exc:
            logger.warning(
                "Dotmatics results push failed for run %s: %s",
                getattr(payload, "run_id", None),
                exc,
            )
            return ElnPushResult(ok=False, error=str(exc))


register_connector("dotmatics", DotmaticsConnector())
