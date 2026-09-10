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


def mount_react_static(app: Any) -> None:
    dist = react_dist_dir()
    if dist is None:
        logger.debug("React dist not found — skipping /app static mount")
        return
    try:
        from fastapi import APIRouter
        from fastapi.responses import FileResponse
        from fastapi.staticfiles import StaticFiles
    except Exception:
        return

    class NoCacheStaticFiles(StaticFiles):
        async def get_response(self, path: str, scope):  # type: ignore[override]
            response = await super().get_response(path, scope)
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
            return response

    assets_dir = dist / "assets"
    if assets_dir.is_dir():
        # Customer JS/CSS patches reuse hashed names; never let the desktop webview keep a stale bundle.
        app.mount(
            "/app/assets",
            NoCacheStaticFiles(directory=str(assets_dir)),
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

    @router.get("/app")
    @router.get("/app/")
    @router.get("/app/index.html")
    def spa_index() -> FileResponse:
        return _index()

    @router.get("/app/{full_path:path}")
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
