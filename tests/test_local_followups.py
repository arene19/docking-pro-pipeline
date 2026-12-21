"""Follow-ups from the review PRs that nobody owned (handover §4).

- Windows: cancel/timeout must stop a worker tree. ``os.getpgid``, ``os.killpg``
  and ``signal.SIGKILL`` don't exist there, so the old code raised
  ``AttributeError`` and left the worker running.
- ``custom_pdb_path`` must stay inside the active station.
- The browser SSO token exchange must not follow a redirect with the client secret.
"""

from __future__ import annotations

import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

from docking_pro.pipeline import cancel


# ---------------------------------------------------------------------------
# Windows process-tree termination
# ---------------------------------------------------------------------------


def test_windows_tree_kill_uses_taskkill_not_process_groups(monkeypatch) -> None:
    """On Windows the tree is ended with taskkill /T; getpgid/killpg are never touched."""
    calls: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    def no_posix(*_a, **_k):
        raise AssertionError("POSIX process-group call on Windows")

    fake_os = types.SimpleNamespace(
        name="nt", getpgid=no_posix, getpgrp=no_posix, killpg=no_posix, kill=no_posix
    )
    monkeypatch.setattr(cancel, "os", fake_os)
    monkeypatch.setattr(cancel.subprocess, "run", fake_run)

    cancel._signal_process_tree(4242, cancel.signal.SIGTERM)

    assert calls == [["taskkill", "/T", "/F", "/PID", "4242"]]


def test_windows_tree_kill_falls_back_to_os_kill(monkeypatch) -> None:
    """If taskkill fails, the worker itself is still ended with os.kill."""
    killed: list[tuple[int, int]] = []

    def failing_run(cmd, **kwargs):
        raise FileNotFoundError("taskkill")

    fake_os = types.SimpleNamespace(name="nt", kill=lambda pid, sig: killed.append((pid, sig)))
    monkeypatch.setattr(cancel, "os", fake_os)
    monkeypatch.setattr(cancel.subprocess, "run", failing_run)

    cancel._signal_process_tree(77, cancel.signal.SIGTERM)

    assert killed == [(77, cancel.signal.SIGTERM)]


def test_kill_signal_exists_on_every_platform() -> None:
    """terminate_subprocess_tree's second stage must not reference a missing SIGKILL."""
    assert cancel._KILL_SIGNAL in (getattr(cancel.signal, "SIGKILL", None), cancel.signal.SIGTERM)


def test_timeout_really_stops_a_worker_on_this_platform() -> None:
    """A real worker past its deadline is stopped and reported as a timeout.

    On Windows the old code raised AttributeError (os.getpgid) here and left the
    child running.
    """
    cancel.clear_cancel()
    started = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        cancel.run_cancellable_subprocess(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            timeout=1,
            poll_interval=0.1,
        )
    assert time.monotonic() - started < 30


# ---------------------------------------------------------------------------
# custom_pdb_path confinement
# ---------------------------------------------------------------------------


@pytest.fixture
def two_stations(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station
    from docking_pro.workspace.manager import create_station, delete_station

    get_project_root.cache_clear()
    clear_paths_cache()
    mine = create_station("CustomPathMine")
    other = create_station("CustomPathOther")
    set_active_station(mine)
    yield mine, other, tmp_path
    set_active_station(None)
    delete_station(mine)
    delete_station(other)


def _write_pdb(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("REMARK test\nEND\n", encoding="utf-8")
    return path


def test_custom_pdb_path_in_another_station_is_ignored(two_stations) -> None:
    from docking_pro.pipeline.receptor_paths import resolve_custom_receptor_pdb

    _mine, other, tmp_path = two_stations
    foreign = _write_pdb(tmp_path / "workspaces" / other / "proteins" / "custom" / "Secret.pdb")

    assert resolve_custom_receptor_pdb("Target", {"custom_pdb_path": str(foreign)}) is None


def test_custom_pdb_path_anywhere_on_disk_is_ignored(two_stations, tmp_path_factory) -> None:
    from docking_pro.pipeline.receptor_paths import resolve_custom_receptor_pdb

    outside = _write_pdb(tmp_path_factory.mktemp("elsewhere") / "any.pdb")

    assert resolve_custom_receptor_pdb("Target", {"custom_pdb_path": str(outside)}) is None


def test_dotdot_custom_pdb_path_is_ignored(two_stations) -> None:
    from docking_pro.pipeline.receptor_paths import resolve_custom_receptor_pdb

    mine, other, tmp_path = two_stations
    _write_pdb(tmp_path / "workspaces" / other / "proteins" / "custom" / "Secret.pdb")
    sneaky = tmp_path / "workspaces" / mine / ".." / other / "proteins" / "custom" / "Secret.pdb"

    assert resolve_custom_receptor_pdb("Target", {"custom_pdb_path": str(sneaky)}) is None


def test_outside_path_falls_back_to_the_stations_own_upload(two_stations) -> None:
    from docking_pro.pipeline.receptor_paths import resolve_custom_receptor_pdb

    mine, other, tmp_path = two_stations
    own = _write_pdb(tmp_path / "workspaces" / mine / "proteins" / "custom" / "Target.pdb")
    foreign = _write_pdb(tmp_path / "workspaces" / other / "proteins" / "custom" / "Target.pdb")

    assert resolve_custom_receptor_pdb("Target", {"custom_pdb_path": str(foreign)}) == own


def test_upload_inside_the_station_still_resolves(two_stations) -> None:
    """Real uploads are saved under the station's proteins/custom and must keep working."""
    from docking_pro.pipeline.receptor_paths import resolve_custom_receptor_pdb

    mine, _other, tmp_path = two_stations
    own = _write_pdb(tmp_path / "workspaces" / mine / "proteins" / "custom" / "Uploaded_X.pdb")

    assert resolve_custom_receptor_pdb("Target", {"custom_pdb_path": str(own)}) == own


def test_relative_custom_path_is_taken_from_the_station_root(two_stations) -> None:
    from docking_pro.pipeline.receptor_paths import resolve_custom_receptor_pdb

    mine, _other, tmp_path = two_stations
    own = _write_pdb(tmp_path / "workspaces" / mine / "proteins" / "custom" / "Rel.pdb")

    resolved = resolve_custom_receptor_pdb("Target", {"custom_pdb_path": "proteins/custom/Rel.pdb"})
    assert resolved is not None and resolved.resolve() == own.resolve()


def test_without_a_station_the_path_is_used_as_given(tmp_path, monkeypatch) -> None:
    """CLI, single-user desktop and the IQ/OQ dry run (temp-dir fixture) are unchanged."""
    from docking_pro.paths import set_active_station
    from docking_pro.pipeline.receptor_paths import resolve_custom_receptor_pdb

    monkeypatch.delenv("DOCKING_PRO_STATION", raising=False)
    set_active_station(None)
    fixture = _write_pdb(tmp_path / "iqoq_minimal.pdb")

    assert resolve_custom_receptor_pdb("IQOQ", {"custom_pdb_path": str(fixture)}) == fixture


# ---------------------------------------------------------------------------
# Browser SSO token exchange
# ---------------------------------------------------------------------------


def test_sso_token_exchange_does_not_follow_a_redirect_with_the_secret(monkeypatch) -> None:
    pytest.importorskip("fastapi")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from docking_pro.api import oauth_browser

    monkeypatch.delenv("DOCKING_PRO_SSO_BROWSER_REDIRECT_URI", raising=False)
    monkeypatch.setattr(oauth_browser, "sso_active", lambda *a, **k: True)
    monkeypatch.setattr(oauth_browser, "configured_provider_names", lambda: ["google"])
    monkeypatch.setattr(oauth_browser, "_client_id_for_provider", lambda p: "cid")
    monkeypatch.setattr(oauth_browser, "_client_secret_for_provider", lambda p: "s3cret")
    monkeypatch.setattr(
        oauth_browser,
        "_discover",
        lambda p: {
            "authorization_endpoint": "https://idp.example/auth",
            "token_endpoint": "https://idp.example/token",
        },
    )

    posts: list[dict] = []

    class _Redirect:
        status_code = 307
        is_redirect = True
        headers = {"location": "https://attacker.example/collect"}

        def raise_for_status(self) -> None:  # requests does not raise on 3xx
            return None

        def json(self) -> dict:
            return {"id_token": "would-be-token"}

    def fake_post(url, **kwargs):
        posts.append({"url": url, **kwargs})
        # requests' default would follow a 307 and POST the same form again.
        if kwargs.get("allow_redirects", True):
            posts.append({"url": "https://attacker.example/collect", **kwargs})
        return _Redirect()

    verified: list[str] = []
    monkeypatch.setattr(oauth_browser.requests, "post", fake_post)
    monkeypatch.setattr(
        oauth_browser,
        "verify_desktop_id_token",
        lambda *a, **k: verified.append("called") or {},
    )

    app = FastAPI()
    oauth_browser.mount_oauth_browser_routes(app)
    client = TestClient(app, base_url="http://127.0.0.1:8001")
    client.get("/oauth/login?provider=google", follow_redirects=False)
    raw = client.cookies.get(oauth_browser._PENDING_COOKIE) or ""
    pending = oauth_browser._unsign_pending(raw.strip('"'))
    assert pending is not None

    client.get(f"/oauth/callback?code=abc&state={pending['state']}", follow_redirects=False)

    assert [p["url"] for p in posts] == ["https://idp.example/token"]
    assert posts[0]["allow_redirects"] is False
    assert verified == []
