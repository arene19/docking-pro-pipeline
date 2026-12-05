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


_LAUNCHERS = _launcher_texts()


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


def test_ensure_react_dev_does_not_sed_dotenv() -> None:
    text = (ROOT / "scripts" / "ensure-react-dev.sh").read_text(encoding="utf-8")
    code = "\n".join(
        line for line in text.splitlines() if not line.strip().startswith("#")
    )
    assert "sed -i" not in text
    assert ".env" not in code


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


def test_tier_launcher_copies_match_and_template() -> None:
    for tier in ("academic", "pro", "enterprise"):
        root_text = (ROOT / f"start-desktop-{tier}-dev.vbs").read_text(encoding="utf-8")
        desktop_text = (ROOT / "desktop" / f"start-desktop-{tier}-dev.vbs").read_text(encoding="utf-8")
        assert desktop_text == root_text
    script = (ROOT / "scripts" / "generate-tier-launchers.sh").read_text(encoding="utf-8")
    rendered = _vbs_heredoc(script).replace("${title}", "Pro")
    assert rendered == (ROOT / "start-desktop-pro-dev.vbs").read_text(encoding="utf-8")
