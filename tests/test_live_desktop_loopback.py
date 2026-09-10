from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_ensure_live_ui_script_keeps_8001_and_stops_8000() -> None:
    text = (ROOT / "scripts" / "ensure-live-ui.sh").read_text(encoding="utf-8")
    assert "DOCKING_PRO_API_PORT=8001" in text
    assert "--rebind" in text
    assert "publish=8000" in text
    assert "pro-docking-pro-api-1" in text
    assert "desktop_launch write" in text
    assert "pkill -f" not in text
    assert "app_html_up" in text
    assert "web/dist/index.html" in text
    assert "not stamping /app as ready" in text


def test_ensure_windows_loopback_repairs_stale_cursor_forward() -> None:
    text = (ROOT / "scripts" / "ensure-windows-loopback.ps1").read_text(encoding="utf-8")
    assert "127.0.0.1:8001/health" in text
    assert "node.mojom.NodeService" in text
    assert "ensure-live-ui.sh --rebind" in text
    assert "not killing it" in text
    assert "8002/health" in text
    assert "com.dockingpro.desktop" in text
    assert "active-ui.txt" in text
    assert "publish=8000" in text


def test_dev_up_does_not_restart_leftover_8000_by_default() -> None:
    text = (ROOT / "scripts" / "dev-up.sh").read_text(encoding="utf-8")
    assert "DOCKING_PRO_DEV_UP_DOCKER" in text
    assert "Using local API on :8001" in text
    assert ':8000 is free — starting Docker bind-mount stack.' not in text


def test_live_desktop_incident_is_logged() -> None:
    doc = (ROOT / "docs" / "LIVE_DESKTOP.md").read_text(encoding="utf-8")
    assert "Cannot reach the local API" in doc
    assert "ensure-windows-loopback.ps1" in doc
    assert "/app" in doc
    assert "web/dist" in doc
    assert "//B" in doc
    log = (ROOT / "Arene-Docking-AUDIT-FIX-LOG.md").read_text(encoding="utf-8")
    assert "LIVE_DESKTOP.md" in log
