"""Point Desktop shortcuts at a live API.

Prefer the server whose ``/app`` HTML contains this repo's ``web/dist`` bundle.
If none of the healthy servers do, still return a healthy URL so a double-click
opens the window. A bundle mismatch is not "API unreachable".
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

_BUNDLE_RE = re.compile(r"index-[A-Za-z0-9_-]+\.js")


def docking_pro_build_dir() -> Path:
    env = (os.environ.get("LOCALAPPDATA") or "").strip()
    if env:
        return Path(env) / "DockingProBuild"
    user = (os.environ.get("USER") or os.environ.get("USERNAME") or "").strip()
    for name in (user, "Admin"):
        if not name:
            continue
        windows = Path(f"/mnt/c/Users/{name}/AppData/Local/DockingProBuild")
        if windows.parent.is_dir():
            return windows
    return Path.home() / ".cache" / "docking-pro"


def active_ui_path() -> Path:
    return docking_pro_build_dir() / "active-ui.txt"


def active_ui_meta_path() -> Path:
    return docking_pro_build_dir() / "active-ui.json"


def current_spa_bundle_id(dist: Path | None = None) -> str | None:
    if dist is None:
        try:
            from docking_pro.api.react_static import react_dist_dir

            dist = react_dist_dir()
        except Exception:
            dist = None
    if dist is None:
        return None
    index = dist / "index.html"
    if not index.is_file():
        return None
    match = _BUNDLE_RE.search(index.read_text(encoding="utf-8", errors="replace"))
    return match.group(0) if match else None


def app_url_from_port(port: int) -> str:
    return f"http://127.0.0.1:{int(port)}/app"


def health_url_for(app_url: str) -> str:
    raw = (app_url or "").strip().rstrip("/")
    if ":5173" in raw:
        if raw.endswith("/app"):
            return raw + "/"
        if raw.endswith(":5173"):
            return raw + "/app/"
        return raw + "/"
    if raw.endswith("/app"):
        return raw[: -len("/app")] + "/health"
    return raw + "/health"


def write_active_ui_url(app_url: str, *, port: int | None = None) -> Path:
    url = (app_url or "").strip().rstrip("/")
    if url.endswith(":5173"):
        url = url + "/app"
    if not url:
        raise ValueError("app_url is required")
    folder = docking_pro_build_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = active_ui_path()
    path.write_text(url + "\n", encoding="utf-8")
    legacy = folder / "dev-url.txt"
    try:
        legacy.write_text(url + "\n", encoding="utf-8")
    except OSError:
        pass
    meta = {
        "url": url,
        "port": port,
        "spa_bundle": current_spa_bundle_id(),
    }
    try:
        active_ui_meta_path().write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass
    return path


def read_active_ui_url() -> str | None:
    for path in (active_ui_path(), docking_pro_build_dir() / "dev-url.txt"):
        try:
            text = path.read_text(encoding="utf-8").strip().splitlines()[0].strip()
        except (OSError, IndexError):
            continue
        if text.startswith("http://") or text.startswith("https://"):
            return text.rstrip("/")
    return None


def _http_text(url: str, timeout: float = 2.0) -> tuple[int, str]:
    req = Request(url, headers={"Cache-Control": "no-cache"})
    with urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8", errors="replace")
        return int(getattr(resp, "status", 200) or 200), body


def url_is_healthy(app_url: str) -> bool:
    url = (app_url or "").strip()
    if not url:
        return False
    for probe in (health_url_for(url), url if url.rstrip("/").endswith("app") else f"{url.rstrip('/')}/app"):
        try:
            status, _ = _http_text(probe)
            if 200 <= status < 500:
                return True
        except (URLError, TimeoutError, OSError, ValueError):
            continue
    return False


def spa_bundle_for_url(app_url: str) -> str | None:
    url = (app_url or "").rstrip("/")
    if not url.endswith("/app"):
        url = url + "/app"
    try:
        status, body = _http_text(url + "/")
    except (URLError, TimeoutError, OSError, ValueError):
        try:
            status, body = _http_text(url)
        except (URLError, TimeoutError, OSError, ValueError):
            return None
    if status >= 500:
        return None
    match = _BUNDLE_RE.search(body)
    return match.group(0) if match else None


def _normalize_app_url(url: str) -> str:
    return (url or "").strip().rstrip("/")


def _preference_urls(stamped: str | None) -> list[str]:
    """`:8001`, `:5173`, stamped active-ui/dev-url, `:8000`, then `:8002`."""
    ordered = [
        "http://127.0.0.1:8001/app",
        "http://127.0.0.1:5173/app",
    ]
    if stamped:
        ordered.append(_normalize_app_url(stamped))
    ordered.append("http://127.0.0.1:8000/app")
    ordered.append("http://127.0.0.1:8002/app")
    result: list[str] = []
    seen: set[str] = set()
    for url in ordered:
        normalized = _normalize_app_url(url)
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        result.append(normalized)
    return result


def pick_newest_ui_url() -> str | None:
    """Return a healthy UI, preferring the server that has the current bundle.

    A missing or mismatched ``web/dist`` hash is not a reason to return None.
    Launchers open whichever listed server is already answering.
    """
    stamped = read_active_ui_url()
    current = current_spa_bundle_id()
    healthy = [url for url in _preference_urls(stamped) if url_is_healthy(url)]
    if current:
        for url in healthy:
            if spa_bundle_for_url(url) == current:
                write_active_ui_url(url)
                return url
    if healthy:
        return healthy[0]
    return None


def remember_running_api() -> Path | None:
    """Stamp the URL for this process's ``DOCKING_PRO_API_PORT``."""
    try:
        port = int(os.environ.get("DOCKING_PRO_API_PORT", "8000"))
    except ValueError:
        port = 8000
    try:
        return write_active_ui_url(app_url_from_port(port), port=port)
    except OSError:
        return None


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    command = (args[0] if args else "pick").strip().lower()
    if command == "write":
        url = args[1] if len(args) > 1 else app_url_from_port(int(os.environ.get("DOCKING_PRO_API_PORT", "8000")))
        write_active_ui_url(url)
        print(url)
        return 0
    if command == "read":
        url = read_active_ui_url()
        if not url:
            return 1
        print(url)
        return 0
    url = pick_newest_ui_url()
    if not url:
        return 1
    print(url)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
