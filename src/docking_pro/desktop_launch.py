"""Point Desktop shortcuts at a live API.

Only servers that prove they are *this* install count: ``/health`` must report
``app == "arene-docking"`` and the id in this repo's ``config/install-id``
(see :mod:`docking_pro.install_identity`). A foreign or stale server on one of
the probed ports (another folder, a leftover ``/tmp`` test server) is never
picked; ``foreign_servers()`` describes it so launchers can say so.

Among this install's servers, prefer the one whose ``/app`` HTML contains this
repo's ``web/dist`` bundle; otherwise still return one so a double-click opens
the window. A bundle mismatch is not "API unreachable".
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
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


def identity_url_for(app_url: str) -> str:
    """``scheme://host:port/health`` (Vite on :5173 proxies /health to its API)."""
    parts = urlsplit((app_url or "").strip())
    if not parts.scheme or not parts.netloc:
        return ""
    return f"{parts.scheme}://{parts.netloc}/health"


def local_install_id() -> str | None:
    try:
        from docking_pro.install_identity import read_install_id

        return read_install_id()
    except Exception:
        return None


def server_identity(app_url: str) -> dict | None:
    """Parsed ``/health`` JSON for ``app_url``, or None if it does not answer JSON."""
    probe = identity_url_for(app_url)
    if not probe:
        return None
    try:
        status, body = _http_text(probe)
    except (URLError, TimeoutError, OSError, ValueError):
        return None
    if not 200 <= status < 300:
        return None
    try:
        data = json.loads(body)
    except ValueError:
        return {"_non_json": True}
    return data if isinstance(data, dict) else {"_non_json": True}


def url_is_healthy(app_url: str) -> bool:
    """True only when ``app_url`` is a live Arene Docking API of THIS install."""
    expected = local_install_id()
    if not expected:
        return False
    ident = server_identity(app_url)
    return bool(
        ident
        and ident.get("app") == "arene-docking"
        and ident.get("install_id") == expected
    )


def foreign_servers(stamped: str | None = None) -> list[tuple[str, str]]:
    """``(url, why)`` for probed servers that answer but are not this install."""
    expected = local_install_id()
    out: list[tuple[str, str]] = []
    for url in _preference_urls(stamped):
        ident = server_identity(url)
        if ident is None:
            continue
        if ident.get("app") == "arene-docking" and ident.get("install_id") == expected and expected:
            continue
        if ident.get("app") == "arene-docking":
            why = "Arene Docking server from a different install, folder or test run"
        elif ident.get("status") == "ok":
            why = "older Arene Docking server that does not report its install id"
        else:
            why = "not an Arene Docking server"
        out.append((url, why))
    return out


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
    """Return this install's live UI, preferring the server with the current bundle.

    Servers that are not this install (``url_is_healthy`` is False) are never
    returned. A missing or mismatched ``web/dist`` hash is not a reason to
    return None when this install's server is answering.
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
        for bad_url, why in foreign_servers(read_active_ui_url()):
            print(f"[desktop_launch] not this install: {bad_url} ({why})", file=sys.stderr)
        return 1
    print(url)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
