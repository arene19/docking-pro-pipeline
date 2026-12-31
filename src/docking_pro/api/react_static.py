"""Serve the built React SPA from ``web/dist`` at ``/app`` when present."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from docking_pro.logging_config import get_logger
from docking_pro.paths import get_project_root

logger = get_logger(__name__)


def react_dist_dir() -> Path | None:
    root = get_project_root()
    candidates = [
        root / "web" / "dist",
        Path("/app/web/dist"),
    ]
    for path in candidates:
        if (path / "index.html").is_file():
            return path
    return None


MISSING_DIST_DETAIL = (
    "React UI build not found: web/dist/index.html is missing. "
    "Run `npm run build` in web/ (or reinstall the release pack), then restart the API."
)


def _mount_missing_dist_notice(app: Any) -> None:
    """Answer /app with a clear 503 instead of the generic unmatched-route 404."""
    try:
        from fastapi import APIRouter
        from fastapi.responses import JSONResponse
    except Exception:
        return

    router = APIRouter()

    @router.get("/app", include_in_schema=False)
    @router.get("/app/{full_path:path}", include_in_schema=False)
    def spa_missing(full_path: str = "") -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": MISSING_DIST_DETAIL})

    app.include_router(router)


def mount_react_static(app: Any) -> None:
    dist = react_dist_dir()
    if dist is None:
        logger.warning(
            "React UI build not found (web/dist/index.html) — /app answers 503 until it is built"
        )
        _mount_missing_dist_notice(app)
        return
    try:
        from fastapi import APIRouter
        from fastapi.responses import FileResponse
        from fastapi.staticfiles import StaticFiles
    except Exception:
        return

    assets_dir = dist / "assets"
    if assets_dir.is_dir():
        # Fingerprinted JS/CSS — long cache is fine.
        app.mount(
            "/app/assets",
            StaticFiles(directory=str(assets_dir)),
            name="react_assets",
        )

    router = APIRouter()

    def _index() -> FileResponse:
        # Desktop webviews cache /app/ aggressively; never cache the HTML shell
        # so new hashed bundles are picked up after npm run build.
        return FileResponse(
            dist / "index.html",
            media_type="text/html",
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                "Pragma": "no-cache",
                "Expires": "0",
            },
        )

    # The SPA shell is not part of the REST API: ``include_in_schema=False`` keeps it
    # out of /openapi.json, and ``response_model=None`` stops FastAPI from reading the
    # ``-> FileResponse`` annotation as a response model. ``FileResponse`` is imported
    # inside this function and this module uses ``from __future__ import annotations``,
    # so that annotation cannot be resolved from module scope; without these two
    # arguments building the schema raised "TypeAdapter[...ForwardRef('FileResponse')...]
    # is not fully defined" and /openapi.json answered 500 on every customer pack.
    spa_route = {"include_in_schema": False, "response_model": None}

    @router.get("/app", **spa_route)
    @router.get("/app/", **spa_route)
    @router.get("/app/index.html", **spa_route)
    def spa_index() -> FileResponse:
        return _index()

    @router.get("/app/{full_path:path}", **spa_route)
    def spa_fallback(full_path: str) -> FileResponse:
        # SPA client routes (e.g. /app/results) — never serve stale HTML.
        # On POSIX, Path(dist) / "/etc/passwd" is /etc/passwd; reject absolutes.
        if Path(full_path).is_absolute():
            return _index()
        candidate = dist / full_path
        try:
            resolved = candidate.resolve()
            if resolved.is_file() and resolved.is_relative_to(dist.resolve()):
                return FileResponse(resolved)
        except (OSError, ValueError):
            pass
        return _index()

    app.include_router(router)
    logger.info("Mounted React UI at /app from %s (HTML no-cache)", dist)
