"""Identify *this* install so launchers never attach to a foreign/stale server.

``<root>/config/install-id`` holds a random id. The API reports it in
``/health`` together with ``app`` and the served React bundle id; the Windows
shortcuts and ``scripts/ensure-live-ui.sh`` read the same file from disk and
refuse a server whose id differs (e.g. a leftover test server on :8000 with a
``/tmp`` data root, or another install's container).

``config/`` is bind-mounted into the container in both dev and customer
compose files, so host and container see the same file.
"""

from __future__ import annotations

import os
import re
import uuid
from pathlib import Path

APP_NAME = "arene-docking"
INSTALL_ID_RELPATH = Path("config") / "install-id"
_ID_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")


def install_id_path(root: Path | None = None) -> Path:
    if root is None:
        from docking_pro.paths import get_project_root

        root = get_project_root()
    return root / INSTALL_ID_RELPATH


def read_install_id(root: Path | None = None) -> str | None:
    try:
        raw = install_id_path(root).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return raw if _ID_RE.match(raw) else None


def ensure_install_id(root: Path | None = None) -> str | None:
    """Return the install id, creating it once if missing. None if not writable."""
    existing = read_install_id(root)
    if existing:
        return existing
    path = install_id_path(root)
    new_id = str(uuid.uuid4())
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # O_EXCL: if two processes race, the first writer wins and both read it back.
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(new_id + "\n")
    except FileExistsError:
        pass
    except OSError:
        return None
    return read_install_id(root)


def served_bundle_id() -> str | None:
    try:
        from docking_pro.desktop_launch import current_spa_bundle_id

        return current_spa_bundle_id()
    except Exception:
        return None


def identity_payload() -> dict[str, str]:
    """Fields merged into ``/health``. No paths, secrets or tier."""
    payload = {"app": APP_NAME}
    iid = ensure_install_id()
    if iid:
        payload["install_id"] = iid
    bundle = served_bundle_id()
    if bundle:
        payload["ui_bundle"] = bundle
    return payload
