"""Benchling ELN connector — Assay Results API.

Stores docking hit rows as Benchling Assay Results via the stable public
endpoint ``POST {base}/assay-results`` (API v2). Each ligand becomes one
result under a customer-configured result schema
(``DOCKING_PRO_BENCHLING_SCHEMA_ID`` or ``DOCKING_PRO_BENCHLING_ASSAY_ID``).

Field names follow Arene Docking conventions (``ligand_name``, ``smiles``,
``best_affinity``, ``best_cnn_affinity``, ``target``, ``interactions_summary``,
plus run metadata). Tenants must map these names on their Benchling schema
(or add text/JSON fields with the same internal names).

Auth uses HTTP Basic with the API key as username and an empty password
(Benchling's documented pattern). No vendor SDK — ``requests`` only.
"""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import urljoin

from docking_pro.integrations.eln.base import ElnConnector, ElnPushResult
from docking_pro.integrations.eln.dispatch import register_connector
from docking_pro.integrations.eln.payload import HitExportPayload, HitLigand
from docking_pro.integrations.safe_http import safe_get, safe_post
from docking_pro.logging_config import get_logger

logger = get_logger(__name__)

BENCHLING_BASE_URL_ENV = "DOCKING_PRO_BENCHLING_BASE_URL"
BENCHLING_API_KEY_ENV = "DOCKING_PRO_BENCHLING_API_KEY"
BENCHLING_PROJECT_ID_ENV = "DOCKING_PRO_BENCHLING_PROJECT_ID"
BENCHLING_SCHEMA_ID_ENV = "DOCKING_PRO_BENCHLING_SCHEMA_ID"
BENCHLING_ASSAY_ID_ENV = "DOCKING_PRO_BENCHLING_ASSAY_ID"

_PLACEHOLDER_HOST = "YOUR.benchling.com"
_POST_TIMEOUT_S = 10
_GET_TIMEOUT_S = 10
_ASSAY_RESULTS_PATH = "assay-results"
_ASSAY_RESULT_SCHEMAS_PATH = "assay-result-schemas"


def _env(name: str) -> str:
    return os.environ.get(name, "").strip()


def _resolve_schema_id() -> str:
    return _env(BENCHLING_SCHEMA_ID_ENV) or _env(BENCHLING_ASSAY_ID_ENV)


def _normalize_base_url(raw: str) -> str:
    from docking_pro.integrations.url_safety import normalize_and_validate_eln_base_url

    normalized = raw.rstrip("/") + "/"
    if _is_placeholder_base_url(normalized):
        return normalized
    return normalize_and_validate_eln_base_url(raw)


def _is_placeholder_base_url(base_url: str) -> bool:
    return _PLACEHOLDER_HOST.lower() in base_url.lower()


def _field_value(value: Any) -> dict[str, Any]:
    return {"value": value}


def _ligand_fields(ligand: HitLigand, payload: HitExportPayload) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "ligand_name": _field_value(ligand.ligand_name),
        "run_id": _field_value(payload.run_id),
        "station_id": _field_value(payload.station_id),
        "source": _field_value(payload.source),
    }
    if ligand.smiles is not None:
        fields["smiles"] = _field_value(ligand.smiles)
    if ligand.best_affinity is not None:
        fields["best_affinity"] = _field_value(ligand.best_affinity)
    if ligand.best_cnn_affinity is not None:
        fields["best_cnn_affinity"] = _field_value(ligand.best_cnn_affinity)
    if ligand.target is not None:
        fields["target"] = _field_value(ligand.target)
    if ligand.interactions_summary is not None:
        fields["interactions_summary"] = _field_value(ligand.interactions_summary)
    if payload.project_name:
        fields["project_name"] = _field_value(payload.project_name)
    if payload.completed_at:
        fields["completed_at"] = _field_value(payload.completed_at)
    return fields


def _run_metadata_fields(payload: HitExportPayload) -> dict[str, Any]:
    fields: dict[str, Any] = {
        "run_id": _field_value(payload.run_id),
        "station_id": _field_value(payload.station_id),
        "source": _field_value(payload.source),
        "ligand_count": _field_value(len(payload.ligands)),
    }
    if payload.project_name:
        fields["project_name"] = _field_value(payload.project_name)
    if payload.completed_at:
        fields["completed_at"] = _field_value(payload.completed_at)
    return fields


def _extract_external_id(response_json: Any) -> str | None:
    if not isinstance(response_json, dict):
        return None
    results = response_json.get("assayResults")
    if isinstance(results, list) and results:
        ids: list[str] = []
        for item in results:
            if isinstance(item, dict):
                rid = str(item.get("id") or "").strip()
                if rid:
                    ids.append(rid)
        if ids:
            return ids[0] if len(ids) == 1 else ",".join(ids)
    for key in ("id", "resultId", "assayResultId"):
        value = str(response_json.get(key) or "").strip()
        if value:
            return value
    return None


class BenchlingConnector(ElnConnector):
    """Push hit rows to Benchling Assay Results (API v2)."""

    name = "benchling"

    def is_configured(self) -> bool:
        base_url = _env(BENCHLING_BASE_URL_ENV)
        api_key = _env(BENCHLING_API_KEY_ENV)
        schema_id = _resolve_schema_id()
        if not base_url or not api_key or not schema_id:
            return False
        if _is_placeholder_base_url(base_url):
            return False
        return True

    def ping(self) -> tuple[bool, str]:
        """Safe GET against the configured assay-result schema (no writes).

        Used by Admin ``Test connection`` / dry-run readiness via
        ``probe_connector_connection``. Never returns secret values.
        """
        try:
            if not self.is_configured():
                return False, "benchling connector not configured"
            base_url = _normalize_base_url(_env(BENCHLING_BASE_URL_ENV))
            api_key = _env(BENCHLING_API_KEY_ENV)
            schema_id = _resolve_schema_id()
            url = urljoin(base_url, f"{_ASSAY_RESULT_SCHEMAS_PATH}/{schema_id}")
            response = safe_get(
                url,
                auth=(api_key, ""),
                headers={"Accept": "application/json"},
                timeout=_GET_TIMEOUT_S,
                allow_localhost_http=True,
            )
            if response.status_code >= 400:
                detail = (response.text or "").strip()[:500]
                return (
                    False,
                    f"HTTP {response.status_code}: {detail or response.reason}",
                )
            schema_name = ""
            try:
                body = response.json()
                if isinstance(body, dict):
                    schema_name = str(body.get("name") or body.get("id") or "").strip()
            except ValueError:
                schema_name = ""
            if schema_name:
                return True, f"Ping OK — schema reachable ({schema_name})."
            return True, "Ping OK — schema reachable."
        except Exception as exc:
            return False, f"ping failed: {exc}"

    def push_hits(self, payload: HitExportPayload) -> ElnPushResult:
        """POST assay results for each ligand; never raises to callers."""
        try:
            if not self.is_configured():
                return ElnPushResult(ok=False, error="benchling connector not configured")

            base_url = _normalize_base_url(_env(BENCHLING_BASE_URL_ENV))
            api_key = _env(BENCHLING_API_KEY_ENV)
            schema_id = _resolve_schema_id()
            project_id = _env(BENCHLING_PROJECT_ID_ENV) or None

            assay_results: list[dict[str, Any]] = []
            if payload.ligands:
                for ligand in payload.ligands:
                    entry: dict[str, Any] = {
                        "schemaId": schema_id,
                        "fields": _ligand_fields(ligand, payload),
                    }
                    if project_id:
                        entry["projectId"] = project_id
                    assay_results.append(entry)
            else:
                entry = {
                    "schemaId": schema_id,
                    "fields": _run_metadata_fields(payload),
                }
                if project_id:
                    entry["projectId"] = project_id
                assay_results.append(entry)

            url = urljoin(base_url, _ASSAY_RESULTS_PATH)
            # safe_post: every redirect hop re-checked, IP pinned, Basic auth
            # dropped on a cross-host hop (11#2).
            response = safe_post(
                url,
                json={"assayResults": assay_results},
                auth=(api_key, ""),
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                timeout=_POST_TIMEOUT_S,
                allow_localhost_http=True,
            )
            if response.status_code >= 400:
                detail = (response.text or "").strip()[:500]
                logger.warning(
                    "Benchling assay-results push failed for run %s: HTTP %s %s",
                    payload.run_id,
                    response.status_code,
                    detail,
                )
                # Callers show this string. Keep the status, not the vendor body.
                return ElnPushResult(
                    ok=False,
                    error=f"HTTP {response.status_code}",
                )

            external_id: str | None = None
            try:
                external_id = _extract_external_id(response.json())
            except ValueError:
                external_id = None

            return ElnPushResult(ok=True, external_id=external_id)
        except Exception as exc:
            logger.warning(
                "Benchling assay-results push failed for run %s: %s",
                getattr(payload, "run_id", None),
                exc,
            )
            return ElnPushResult(ok=False, error=str(exc))


register_connector("benchling", BenchlingConnector())
