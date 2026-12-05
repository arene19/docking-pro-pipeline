from __future__ import annotations

from pathlib import Path

from docking_pro.desktop_launch import (
    current_spa_bundle_id,
    health_url_for,
    pick_newest_ui_url,
    read_active_ui_url,
    write_active_ui_url,
)


def test_health_url_for_app_paths() -> None:
    assert health_url_for("http://127.0.0.1:8001/app") == "http://127.0.0.1:8001/health"
    assert health_url_for("http://127.0.0.1:8000/app/") == "http://127.0.0.1:8000/health"


def test_write_and_read_active_ui_url(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    path = write_active_ui_url("http://127.0.0.1:8001/app", port=8001)
    assert path.is_file()
    assert read_active_ui_url() == "http://127.0.0.1:8001/app"
    assert (tmp_path / "DockingProBuild" / "dev-url.txt").is_file()


def test_current_spa_bundle_id_reads_dist(tmp_path: Path, monkeypatch) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text(
        '<script src="/app/assets/index-NewestBundle.js"></script>',
        encoding="utf-8",
    )
    monkeypatch.setattr(
        "docking_pro.desktop_launch.react_dist_dir",
        lambda: dist,
        raising=False,
    )
    monkeypatch.setattr(
        "docking_pro.api.react_static.react_dist_dir",
        lambda: dist,
    )
    assert current_spa_bundle_id(dist) == "index-NewestBundle.js"


def test_pick_newest_prefers_current_bundle_over_stale_port(monkeypatch) -> None:
    monkeypatch.setattr(
        "docking_pro.desktop_launch.read_active_ui_url",
        lambda: "http://127.0.0.1:8000/app",
    )
    monkeypatch.setattr(
        "docking_pro.desktop_launch.current_spa_bundle_id",
        lambda dist=None: "index-NewestBundle.js",
    )
    monkeypatch.setattr(
        "docking_pro.desktop_launch.url_is_healthy",
        lambda url: True,
    )
    monkeypatch.setattr(
        "docking_pro.desktop_launch.spa_bundle_for_url",
        lambda url: (
            "index-NewestBundle.js"
            if "8001" in url
            else "index-OldLeftover.js"
        ),
    )
    monkeypatch.setattr("docking_pro.desktop_launch.write_active_ui_url", lambda url, port=None: Path("."))
    assert pick_newest_ui_url() == "http://127.0.0.1:8001/app"


def test_pick_newest_uses_healthy_fallback_when_current_bundle_is_down(monkeypatch) -> None:
    monkeypatch.setattr(
        "docking_pro.desktop_launch.read_active_ui_url",
        lambda: "http://127.0.0.1:8001/app",
    )
    monkeypatch.setattr(
        "docking_pro.desktop_launch.current_spa_bundle_id",
        lambda dist=None: "index-NewestBundle.js",
    )
    monkeypatch.setattr(
        "docking_pro.desktop_launch.url_is_healthy",
        lambda url: "8000" in url,
    )
    monkeypatch.setattr(
        "docking_pro.desktop_launch.spa_bundle_for_url",
        lambda url: "index-OldLeftover.js",
    )

    def _no_write(*_args, **_kwargs):
        raise AssertionError("healthy fallback must not rewrite active-ui.txt")

    monkeypatch.setattr("docking_pro.desktop_launch.write_active_ui_url", _no_write)
    assert pick_newest_ui_url() == "http://127.0.0.1:8000/app"
