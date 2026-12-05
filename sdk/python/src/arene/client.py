"""``Client`` — the main entry point for the Arene Docking SDK."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ._http import HttpClient
from .job import Job


@dataclass
class ValidationResult:
    """Result of ``Client.validate()`` (``POST /jobs/dry-run``).

    Mirrors ``docking_pro.pipeline.dry_run.DryRunResult`` exactly as it's
    serialized by ``_validate_job_payload`` in ``server.py``:
    ``{"ok": bool, "messages": [...], "errors": [...]}``. There is no
    separate "warnings" field server-side — informational and
    non-fatal notices are all in ``messages`` — so this SDK does not invent
    one either.
    """

    ok: bool
    errors: list[str] = field(default_factory=list)
    messages: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return self.ok


def _job_payload(
    *,
    ligands: dict[str, str],
    receptor_name: str,
    receptor_info: dict[str, Any],
    station_id: str | None = None,
    workflow: dict[str, Any] | None = None,
    docking_params: dict[str, Any] | None = None,
    enable_plip: bool = False,
    enable_flexible: bool = True,
    force_reprotonation: bool = False,
    report_current_only: bool = True,
    project_name: str = "API docking job",
    run_validation: bool = True,
    receptors: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the JSON body for ``POST /jobs`` / ``POST /jobs/dry-run``.

    Field names and defaults match ``DockJobRequestModel`` in
    ``src/docking_pro/api/server.py`` exactly, including using the current
    field name ``run_validation`` rather than the deprecated ``validate``
    alias that model still accepts for backward compatibility.
    """
    payload = {
        "ligands": ligands,
        "receptor_name": receptor_name,
        "receptor_info": receptor_info,
        "station_id": station_id,
        "workflow": workflow,
        "docking_params": docking_params,
        "enable_plip": enable_plip,
        "enable_flexible": enable_flexible,
        "force_reprotonation": force_reprotonation,
        "report_current_only": report_current_only,
        "project_name": project_name,
        "run_validation": run_validation,
    }
    if receptors:
        payload["receptors"] = receptors
    return payload


class Client:
    """Synchronous client for the Arene Docking REST API.

    Thread-safety: a ``Client`` wraps a single ``requests.Session``, which is
    NOT guaranteed thread-safe for concurrent requests (the underlying
    connection pool is, but request/response state and retry bookkeeping are
    best kept single-threaded per ``requests`` documentation). It's safe to
    reuse one ``Client`` instance for *sequential* calls to ``dock()``,
    ``get_job()``, etc. from a single thread (e.g. a notebook cell run
    top-to-bottom, or a loop submitting many jobs one after another). If you
    need concurrent submissions from multiple threads, construct one
    ``Client`` per thread rather than sharing one.

    Example:
        >>> with arene.Client("http://localhost:8000", api_key=os.environ.get("DOCKING_PRO_API_KEY")) as client:
        ...     job = client.dock(
        ...         ligands={"aspirin": "CC(=C)OC(=O)C1=CC=CC=C1C(=O)O"},
        ...         receptor_name="VKORC1",
        ...         receptor_info={"pdb_id": "6WV3", "chain": "A", "active": True},
        ...     )
        ...     job.wait()
        ...     df = job.screening_results()
    """

    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        timeout: float = 30,
        max_retries: int = 3,
    ) -> None:
        self._http = HttpClient(base_url, api_key=api_key, timeout=timeout, max_retries=max_retries)

    def __enter__(self) -> "Client":
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying ``requests.Session``."""
        self._http.close()

    def health(self) -> dict[str, Any]:
        """``GET /health`` -> ``{"status": "ok"}``, plus ``"tier"`` if the
        server has ``DOCKING_PRO_HEALTH_SHOW_TIER`` enabled."""
        return self._http.get("/health")

    def validate(
        self,
        *,
        ligands: dict[str, str],
        receptor_name: str,
        receptor_info: dict[str, Any],
        station_id: str | None = None,
        workflow: dict[str, Any] | None = None,
        docking_params: dict[str, Any] | None = None,
        enable_plip: bool = False,
        enable_flexible: bool = True,
        force_reprotonation: bool = False,
        report_current_only: bool = True,
        project_name: str = "API docking job",
        run_validation: bool = True,
        receptors: dict[str, Any] | None = None,
    ) -> ValidationResult:
        """``POST /jobs/dry-run`` — validate a job config without queueing it.

        A failed validation (``result.ok is False``) is a normal return
        value, not an exception — this matches how ``POST /jobs`` itself
        treats a failing dry-run (it returns HTTP 400 with the same
        ``{ok, messages, errors}`` body as its error detail, rather than a
        distinct error shape), and how the API docs describe this endpoint.
        """
        body = _job_payload(
            ligands=ligands,
            receptor_name=receptor_name,
            receptor_info=receptor_info,
            station_id=station_id,
            workflow=workflow,
            docking_params=docking_params,
            enable_plip=enable_plip,
            enable_flexible=enable_flexible,
            force_reprotonation=force_reprotonation,
            report_current_only=report_current_only,
            project_name=project_name,
            run_validation=run_validation,
            receptors=receptors,
        )
        data = self._http.post("/jobs/dry-run", json=body)
        return ValidationResult(
            ok=bool(data.get("ok", False)),
            errors=list(data.get("errors") or []),
            messages=list(data.get("messages") or []),
        )

    def dock(
        self,
        *,
        ligands: dict[str, str],
        receptor_name: str,
        receptor_info: dict[str, Any],
        station_id: str | None = None,
        workflow: dict[str, Any] | None = None,
        docking_params: dict[str, Any] | None = None,
        enable_plip: bool = False,
        enable_flexible: bool = True,
        force_reprotonation: bool = False,
        report_current_only: bool = True,
        project_name: str = "API docking job",
        run_validation: bool = True,
        receptors: dict[str, Any] | None = None,
    ) -> Job:
        """``POST /jobs`` — submit a docking job, returning a ``Job`` handle.

        Defaults mirror ``DockJobRequestModel`` in ``server.py`` exactly
        (``enable_plip=False``, ``enable_flexible=True``,
        ``force_reprotonation=False``, ``report_current_only=True``,
        ``project_name="API docking job"``, ``run_validation=True``).

        With the default ``run_validation=True``, the server runs the same
        dry-run check as ``validate()`` before queueing and raises
        ``AreneValidationError`` (400) if it fails, rather than queueing a
        job that's guaranteed to fail.
        """
        body = _job_payload(
            ligands=ligands,
            receptor_name=receptor_name,
            receptor_info=receptor_info,
            station_id=station_id,
            workflow=workflow,
            docking_params=docking_params,
            enable_plip=enable_plip,
            enable_flexible=enable_flexible,
            force_reprotonation=force_reprotonation,
            report_current_only=report_current_only,
            project_name=project_name,
            run_validation=run_validation,
            receptors=receptors,
        )
        data = self._http.post("/jobs", json=body)
        return Job(self, data["job_id"], data=data)

    def get_job(self, job_id: str) -> Job:
        """``GET /jobs/{job_id}`` — fetch current state as a ``Job`` handle."""
        data = self._http.get(f"/jobs/{job_id}")
        return Job(self, job_id, data=data)
