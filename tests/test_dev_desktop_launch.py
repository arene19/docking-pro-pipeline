"""Developer desktop double-click stays open when the bundle hash differs."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from docking_pro.desktop_launch import health_url_for, pick_newest_ui_url

ROOT = Path(__file__).resolve().parents[1]

_VBS_PATHS = (
    ROOT / "start-desktop-dev.vbs",
    ROOT / "start-desktop-academic-dev.vbs",
    ROOT / "start-desktop-pro-dev.vbs",
    ROOT / "start-desktop-enterprise-dev.vbs",
    ROOT / "desktop" / "start-desktop-academic-dev.vbs",
    ROOT / "desktop" / "start-desktop-pro-dev.vbs",
    ROOT / "desktop" / "start-desktop-enterprise-dev.vbs",
)


def _vbs_heredoc(script: str) -> str:
    token = 'cat > "${ROOT}/start-desktop-${tier}-dev.vbs" <<EOF\n'
    start = script.find(token)
    assert start != -1
    body_start = start + len(token)
    end = script.find("\nEOF\n", body_start)
    assert end != -1
    return script[body_start:end] + "\n"


def _launcher_texts() -> list[tuple[str, str]]:
    items = [
        (str(path.relative_to(ROOT)).replace("\\", "/"), path.read_text(encoding="utf-8"))
        for path in _VBS_PATHS
    ]
    script = (ROOT / "scripts" / "generate-tier-launchers.sh").read_text(encoding="utf-8")
    items.append(("scripts/generate-tier-launchers.sh", _vbs_heredoc(script)))
    return items


# The launchers and scripts live at the repo root, which the image does not
# copy, so the tests that read them skip when CI runs pytest in the container.
HAS_REPO_ROOT_FILES = all(p.is_file() for p in _VBS_PATHS) and (ROOT / "scripts").is_dir()
needs_repo_files = pytest.mark.skipif(
    not HAS_REPO_ROOT_FILES, reason="repo root files not mounted in container"
)

_LAUNCHERS = _launcher_texts() if HAS_REPO_ROOT_FILES else []


def _mainline(text: str) -> str:
    return re.split(r"(?m)^(Function |Sub )", text, maxsplit=1)[0]


def _function(text: str, name: str) -> str:
    match = re.search(
        rf"^Function {re.escape(name)}\(.*?\nEnd Function\n",
        text,
        re.M | re.S,
    )
    assert match, name
    return match.group(0)


def _install_world(monkeypatch, *, stamped, current, healthy, bundles) -> None:
    healthy_tokens = tuple(healthy)

    monkeypatch.setattr(
        "docking_pro.desktop_launch.read_active_ui_url",
        lambda: stamped,
    )
    monkeypatch.setattr(
        "docking_pro.desktop_launch.current_spa_bundle_id",
        lambda dist=None: current,
    )
    monkeypatch.setattr(
        "docking_pro.desktop_launch.url_is_healthy",
        lambda url: any(token in url for token in healthy_tokens),
    )

    def bundle_for(url: str) -> str:
        for token, name in bundles.items():
            if token in url:
                return name
        return "index-OldLeftover.js"

    monkeypatch.setattr("docking_pro.desktop_launch.spa_bundle_for_url", bundle_for)
    monkeypatch.setattr(
        "docking_pro.desktop_launch.write_active_ui_url",
        lambda url, port=None: Path("."),
    )


def test_vite_health_probe_is_the_app_path() -> None:
    assert health_url_for("http://127.0.0.1:5173/app") == "http://127.0.0.1:5173/app/"
    assert health_url_for("http://127.0.0.1:5173/app/") == "http://127.0.0.1:5173/app/"


def test_http_probe_timeout_is_about_two_seconds() -> None:
    import inspect

    from docking_pro import desktop_launch

    default = inspect.signature(desktop_launch._http_text).parameters["timeout"].default
    assert default == 2.0


def test_pick_newest_returns_healthy_url_when_bundle_is_not_served(monkeypatch) -> None:
    _install_world(
        monkeypatch,
        stamped="http://127.0.0.1:8001/app",
        current="index-NewestBundle.js",
        healthy=("8000",),
        bundles={},
    )
    assert pick_newest_ui_url() == "http://127.0.0.1:8000/app"


def test_pick_newest_prefers_matching_bundle_when_old_and_new_are_up(monkeypatch) -> None:
    _install_world(
        monkeypatch,
        stamped="http://127.0.0.1:8000/app",
        current="index-NewestBundle.js",
        healthy=("8000", "8001"),
        bundles={"8001": "index-NewestBundle.js", "8000": "index-OldLeftover.js"},
    )
    assert pick_newest_ui_url() == "http://127.0.0.1:8001/app"


def test_pick_newest_prefers_matching_8000_over_healthy_old_8001(monkeypatch) -> None:
    _install_world(
        monkeypatch,
        stamped="http://127.0.0.1:8001/app",
        current="index-NewestBundle.js",
        healthy=("8000", "8001"),
        bundles={"8000": "index-NewestBundle.js", "8001": "index-OldLeftover.js"},
    )
    assert pick_newest_ui_url() == "http://127.0.0.1:8000/app"


def test_pick_newest_does_not_prefer_stale_8000_over_healthy_8001(monkeypatch) -> None:
    _install_world(
        monkeypatch,
        stamped="http://127.0.0.1:8000/app",
        current="index-NewestBundle.js",
        healthy=("8000", "8001"),
        bundles={},
    )
    assert pick_newest_ui_url() == "http://127.0.0.1:8001/app"


def test_pick_newest_prefers_vite_then_stamp_then_8000(monkeypatch) -> None:
    _install_world(
        monkeypatch,
        stamped="http://127.0.0.1:9000/app",
        current="index-NewestBundle.js",
        healthy=("5173", "9000", "8000"),
        bundles={},
    )
    assert pick_newest_ui_url() == "http://127.0.0.1:5173/app"

    _install_world(
        monkeypatch,
        stamped="http://127.0.0.1:9000/app",
        current="index-NewestBundle.js",
        healthy=("9000", "8000"),
        bundles={},
    )
    assert pick_newest_ui_url() == "http://127.0.0.1:9000/app"


def test_pick_newest_uses_8002_when_it_is_the_only_healthy_server(monkeypatch) -> None:
    _install_world(
        monkeypatch,
        stamped=None,
        current="index-NewestBundle.js",
        healthy=("8002",),
        bundles={},
    )
    assert pick_newest_ui_url() == "http://127.0.0.1:8002/app"


@needs_repo_files
def test_ensure_react_dev_does_not_sed_dotenv() -> None:
    text = (ROOT / "scripts" / "ensure-react-dev.sh").read_text(encoding="utf-8")
    code = "\n".join(
        line for line in text.splitlines() if not line.strip().startswith("#")
    )
    assert "sed -i" not in text
    assert ".env" not in code


@needs_repo_files
@pytest.mark.parametrize("name,text", _LAUNCHERS, ids=[name for name, _text in _LAUNCHERS])
def test_bundle_mismatch_does_not_quit_before_launch(name: str, text: str) -> None:
    del name
    assert "AppServesCurrent" not in text
    assert "switch-tier.sh" not in text
    assert "ensure-react-dev.sh" not in text
    main = _mainline(text)
    assert 'wslCmd = "./scripts/ensure-live-ui.sh"' in main
    assert "&&" not in main
    first_pick = main.find("attachUrl = NewestUiUrl()")
    ensure = main.find("ensure-live-ui.sh")
    launch = main.find("LaunchDesktopApp desktopExe")
    assert 0 <= first_pick < ensure < launch
    guarded = main[first_pick:ensure]
    assert 'attachUrl = ""' in guarded
    failure = main[ensure:launch]
    assert "failing step" in failure.lower()
    assert "./scripts/ensure-live-ui.sh" in failure
    assert "WScript.Quit 1" in failure
    assert "index-" not in main
    assert "CurrentBundleId" not in main
    local = _function(text, "LocalHealthyUi")
    assert 'HealthOk("http://127.0.0.1:8001/health")' in local
    assert 'LocalHealthyUi = "http://127.0.0.1:8001/app"' in local
    assert 'HealthOk("http://127.0.0.1:5173/app/")' in local
    assert 'LocalHealthyUi = "http://127.0.0.1:5173/app/"' in local
    assert 'HealthOk("http://127.0.0.1:8000/health")' in local
    assert 'LocalHealthyUi = "http://127.0.0.1:8000/app"' in local
    assert 'HealthOk("http://127.0.0.1:8002/health")' in local
    assert 'LocalHealthyUi = "http://127.0.0.1:8002/app"' in local
    assert local.find("ServingBundle") < local.find('HealthOk("http://127.0.0.1:8001/health")')
    assert "setTimeouts 2000, 2000, 2000, 2000" in text


@needs_repo_files
@pytest.mark.parametrize("name,text", _LAUNCHERS, ids=[name for name, _text in _LAUNCHERS])
def test_pick_newest_readall_only_after_exit(name: str, text: str) -> None:
    del name
    fn = _function(text, "PickNewestViaWsl")
    assert "Timer" not in fn
    assert fn.count("StdOut.ReadAll") == 1
    assert re.search(
        r"Do While proc\.Status = 0\s+"
        r"If waited >= 80 Then Exit Do\s+"
        r"WScript\.Sleep 100\s+"
        r"waited = waited \+ 1\s+"
        r"Loop",
        fn,
    )
    assert re.search(
        r"If proc\.Status = 0 Then\s+"
        r"On Error Resume Next\s+"
        r"proc\.Terminate\s+"
        r"On Error GoTo 0\s+"
        r"Exit Function\s+"
        r"End If\s+"
        r"On Error Resume Next\s+"
        r"line = Trim\(proc\.StdOut\.ReadAll\)",
        fn,
    )
    assert "2>/dev/null" in fn
    assert fn.find("2>/dev/null") < fn.find("StdOut.ReadAll")
    assert fn.find("Terminate") < fn.find("StdOut.ReadAll")


@needs_repo_files
def test_tier_launcher_copies_match_and_template() -> None:
    for tier in ("academic", "pro", "enterprise"):
        root_text = (ROOT / f"start-desktop-{tier}-dev.vbs").read_text(encoding="utf-8")
        desktop_text = (ROOT / "desktop" / f"start-desktop-{tier}-dev.vbs").read_text(encoding="utf-8")
        assert desktop_text == root_text
    script = (ROOT / "scripts" / "generate-tier-launchers.sh").read_text(encoding="utf-8")
    rendered = _vbs_heredoc(script).replace("${title}", "Pro")
    assert rendered == (ROOT / "start-desktop-pro-dev.vbs").read_text(encoding="utf-8")


# ── Install identity: never attach to a foreign or stale server ──────────────

def _identity_world(monkeypatch, *, local_id, answers):
    """answers: url-substring -> /health JSON dict (or None for no answer)."""
    from docking_pro import desktop_launch

    monkeypatch.setattr(desktop_launch, "local_install_id", lambda: local_id)

    def fake_identity(url):
        for token, body in answers.items():
            if token in url:
                return body
        return None

    monkeypatch.setattr(desktop_launch, "server_identity", fake_identity)
    monkeypatch.setattr(desktop_launch, "read_active_ui_url", lambda: None)
    monkeypatch.setattr(desktop_launch, "current_spa_bundle_id", lambda dist=None: None)
    monkeypatch.setattr(desktop_launch, "write_active_ui_url", lambda url, port=None: Path("."))
    return desktop_launch


def test_foreign_install_on_8000_is_never_picked(monkeypatch) -> None:
    dl = _identity_world(
        monkeypatch,
        local_id="ours-1234",
        answers={":8000": {"status": "ok", "app": "arene-docking", "install_id": "tmp-test-server"}},
    )
    assert dl.pick_newest_ui_url() is None
    [(url, why)] = dl.foreign_servers()
    assert ":8000" in url and "different install" in why


def test_old_server_without_install_id_is_not_ours(monkeypatch) -> None:
    dl = _identity_world(monkeypatch, local_id="ours-1234", answers={":8000": {"status": "ok"}})
    assert dl.url_is_healthy("http://127.0.0.1:8000/app") is False
    assert "does not report its install id" in dl.foreign_servers()[0][1]


def test_own_install_is_picked_over_foreign(monkeypatch) -> None:
    dl = _identity_world(
        monkeypatch,
        local_id="ours-1234",
        answers={
            ":8001": {"status": "ok", "app": "arene-docking", "install_id": "someone-else"},
            ":8000": {"status": "ok", "app": "arene-docking", "install_id": "ours-1234"},
        },
    )
    assert dl.pick_newest_ui_url() == "http://127.0.0.1:8000/app"


def test_no_local_install_id_means_nothing_is_trusted(monkeypatch) -> None:
    dl = _identity_world(
        monkeypatch,
        local_id=None,
        answers={":8000": {"status": "ok", "app": "arene-docking", "install_id": "x"}},
    )
    assert dl.pick_newest_ui_url() is None


def test_identity_url_uses_origin_health_even_for_vite() -> None:
    from docking_pro.desktop_launch import identity_url_for

    assert identity_url_for("http://127.0.0.1:5173/app/") == "http://127.0.0.1:5173/health"
    assert identity_url_for("http://127.0.0.1:8000/app") == "http://127.0.0.1:8000/health"


def test_health_reports_install_identity(monkeypatch, tmp_path) -> None:
    from fastapi.testclient import TestClient

    from docking_pro.api import server
    from docking_pro.paths import clear_paths_cache

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "secret-key")
    clear_paths_cache()
    try:
        server._reset_job_runtime()
        res = TestClient(server.create_app(), headers={"X-API-Key": "secret-key"}).get("/health")
        assert res.status_code == 200, res.text
        body = res.json()
        stored = (tmp_path / "config" / "install-id").read_text().strip()
        assert body["app"] == "arene-docking"
        assert body["install_id"] == stored
        # Stable across calls (created once).
        again = TestClient(server.create_app(), headers={"X-API-Key": "secret-key"}).get("/health")
        assert again.json()["install_id"] == stored
    finally:
        clear_paths_cache()


@needs_repo_files
@pytest.mark.parametrize("name,text", _LAUNCHERS, ids=[name for name, _text in _LAUNCHERS])
def test_launcher_requires_install_identity(name: str, text: str) -> None:
    del name
    health = _function(text, "HealthOk")
    assert "LocalInstallId()" in health
    assert '"app"":""arene-docking"' in health
    assert '"install_id"":"""' in health
    assert "http.Status >= 200 And http.Status < 500" not in health
    main = _mainline(text)
    fail = main[main.find('If attachUrl = "" Then\n  foreign'):]
    assert "ForeignServers()" in fail
    assert fail.find("ForeignServers()") < fail.find("WScript.Quit 1")
    assert r"config\install-id" in _function(text, "LocalInstallId")


@needs_repo_files
def test_ensure_live_ui_checks_identity_and_never_kills() -> None:
    text = (ROOT / "scripts" / "ensure-live-ui.sh").read_text(encoding="utf-8")
    assert '"install_id\\":\\"${INSTALL_ID}\\"' in text
    assert "docker rm" not in text.replace("remove it yourself:  docker rm -f", "")
    assert "compose -f docker-compose.yml down" not in text
    assert "kill " not in text
