from __future__ import annotations

from pathlib import Path

from docking_pro.desktop_launch import (
    current_spa_bundle_id,
    health_url_for,
    pick_newest_ui_url,
    read_active_ui_url,
    url_is_healthy,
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


def test_pick_newest_refuses_stale_leftover_when_current_bundle_is_down(monkeypatch) -> None:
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
    assert pick_newest_ui_url() is None


def test_url_is_healthy_rejects_health_only_app_404(monkeypatch) -> None:
    def fake_http(url: str, timeout: float = 1.5):
        if url.rstrip("/").endswith("/health"):
            return 200, '{"status":"ok"}'
        if "/app" in url:
            return 404, '{"detail":"Not Found"}'
        return 500, ""

    monkeypatch.setattr("docking_pro.desktop_launch._http_text", fake_http)
    assert url_is_healthy("http://127.0.0.1:8001/app") is False


def test_url_is_healthy_accepts_spa_html(monkeypatch) -> None:
    def fake_http(url: str, timeout: float = 1.5):
        if "/app" in url:
            return 200, '<!doctype html><script src="/app/assets/index-Abcdef.js"></script>'
        return 200, '{"status":"ok"}'

    monkeypatch.setattr("docking_pro.desktop_launch._http_text", fake_http)
    assert url_is_healthy("http://127.0.0.1:8001/app") is True


def test_pick_newest_refuses_health_only_when_dist_missing(monkeypatch) -> None:
    monkeypatch.setattr(
        "docking_pro.desktop_launch.read_active_ui_url",
        lambda: "http://127.0.0.1:8001/app",
    )
    monkeypatch.setattr(
        "docking_pro.desktop_launch.current_spa_bundle_id",
        lambda dist=None: None,
    )
    monkeypatch.setattr(
        "docking_pro.desktop_launch.url_is_healthy",
        lambda url: False,
    )
    assert pick_newest_ui_url() is None
