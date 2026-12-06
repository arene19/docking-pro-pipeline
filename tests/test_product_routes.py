"""Legal acceptance, update check and opt-in crash reporting (product basics)."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

HEADERS = {"X-API-Key": "test-workspace-key"}


@pytest.fixture()
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.setenv("DOCKING_PRO_API_REQUIRE_KEY", "0")
    monkeypatch.setenv("DOCKING_PRO_API_KEY", "test-workspace-key")
    for key in ("UPDATE_MANIFEST_URL", "CRASH_REPORT_URL", "HELP_URL", "SUPPORT_EMAIL", "SUPPORT_URL"):
        monkeypatch.delenv(f"DOCKING_PRO_{key}", raising=False)
    (tmp_path / "VERSION").write_text("1.0.2\n", encoding="utf-8")
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()
    from docking_pro.api.workspace_routes import create_workspace_router

    app = FastAPI()
    app.include_router(create_workspace_router())
    return TestClient(app)


class _Server:
    """Tiny local HTTP server: serves one GET body and records POSTs."""

    def __init__(self, get_body: bytes = b"{}", status: int = 200):
        self.posts: list[dict] = []
        self.gets: list[str] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                outer.gets.append(self.path)
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(get_body)

            def do_POST(self):  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                outer.posts.append(json.loads(self.rfile.read(length)))
                self.send_response(204)
                self.end_headers()

            def log_message(self, *args):
                pass

        self.httpd = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()


def test_legal_texts_are_drafts_and_acceptance_is_per_version(client) -> None:
    res = client.get("/ui/product/legal", headers=HEADERS)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["accepted_current"] is False
    docs = body["documents"]
    for kind in ("eula", "privacy"):
        assert docs[kind]["available"] is True
        assert docs[kind]["draft"] is True, "beta texts must be marked DRAFT"
        assert "needs lawyer review" in docs[kind]["text"]
        assert docs[kind]["source"] == "packaged"

    stale = client.post(
        "/ui/product/legal/accept",
        json={"eula_version": "old", "privacy_version": docs["privacy"]["version"]},
        headers=HEADERS,
    )
    assert stale.status_code == 409

    ok = client.post(
        "/ui/product/legal/accept",
        json={"eula_version": docs["eula"]["version"], "privacy_version": docs["privacy"]["version"]},
        headers=HEADERS,
    )
    assert ok.status_code == 200, ok.text
    again = client.get("/ui/product/legal", headers=HEADERS).json()
    assert again["accepted_current"] is True
    assert again["acceptance"]["eula_version"] == docs["eula"]["version"]


def test_config_legal_text_overrides_packaged_and_reasks(client, tmp_path) -> None:
    docs = client.get("/ui/product/legal", headers=HEADERS).json()["documents"]
    client.post(
        "/ui/product/legal/accept",
        json={"eula_version": docs["eula"]["version"], "privacy_version": docs["privacy"]["version"]},
        headers=HEADERS,
    )
    legal = tmp_path / "config" / "legal"
    legal.mkdir(parents=True)
    (legal / "eula.md").write_text("# EULA\n\nVersion: 2027-01-01\n\nFinal text.\n", encoding="utf-8")
    body = client.get("/ui/product/legal", headers=HEADERS).json()
    assert body["documents"]["eula"]["source"] == "config"
    assert body["documents"]["eula"]["draft"] is False
    assert body["accepted_current"] is False, "a new version must be accepted again"


def test_update_check_not_configured_sends_nothing(client) -> None:
    res = client.post("/ui/product/update-check", headers=HEADERS)
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "not_configured"
    assert body["update_available"] is False


def test_update_check_reads_manifest_only(client, monkeypatch) -> None:
    server = _Server(json.dumps({"latest_version": "1.1.0", "download_url": "https://x/dl", "notes_url": "javascript:alert(1)"}).encode())
    try:
        monkeypatch.setenv("DOCKING_PRO_UPDATE_MANIFEST_URL", f"{server.url}/latest.json")
        body = client.post("/ui/product/update-check", headers=HEADERS).json()
    finally:
        server.close()
    assert body["status"] == "ok"
    assert body["update_available"] is True
    assert body["latest_version"] == "1.1.0"
    assert body["download_url"] == "https://x/dl"
    assert body["notes_url"] is None, "non-http links from the manifest are dropped"
    assert server.gets == ["/latest.json"], "one plain GET, no query string"
    assert server.posts == []


def test_update_check_same_version_and_bad_manifest(client, monkeypatch) -> None:
    server = _Server(json.dumps({"latest_version": "1.0.2"}).encode())
    try:
        monkeypatch.setenv("DOCKING_PRO_UPDATE_MANIFEST_URL", server.url)
        assert client.post("/ui/product/update-check", headers=HEADERS).json()["update_available"] is False
    finally:
        server.close()
    bad = _Server(b"not json")
    try:
        monkeypatch.setenv("DOCKING_PRO_UPDATE_MANIFEST_URL", bad.url)
        body = client.post("/ui/product/update-check", headers=HEADERS).json()
    finally:
        bad.close()
    assert body["status"] == "error" and "not valid JSON" in body["message"]


def test_crash_reports_off_by_default_and_send_nothing(client, monkeypatch) -> None:
    server = _Server()
    try:
        monkeypatch.setenv("DOCKING_PRO_CRASH_REPORT_URL", server.url)
        info = client.get("/ui/product/info", headers=HEADERS).json()
        assert info["crash_reports_enabled"] is False
        res = client.post("/ui/product/crash-reports", json={"message": "boom"}, headers=HEADERS)
        assert res.json()["sent"] is False
    finally:
        server.close()
    assert server.posts == []


def test_crash_preview_matches_what_is_sent_and_is_scrubbed(client, monkeypatch) -> None:
    server = _Server()
    report = {
        "kind": "error",
        "message": "Failed for alice@lab.org with X-API-Key: sk-123 at C:\\Users\\Alice\\x.pdbqt from 10.1.2.3",
        "stack": "at f (/mnt/c/Users/Alice/app.js:1)\nat g (/home/bob/x.js:2)",
        "route": "/results?runId=run_1",
        "user_agent": "Mozilla/5.0",
        "occurred_at": "2026-12-06T10:00:00Z",
    }
    try:
        monkeypatch.setenv("DOCKING_PRO_CRASH_REPORT_URL", server.url)
        preview = client.post("/ui/product/crash-reports/preview", json=report, headers=HEADERS).json()
        payload = preview["payload"]
        text = json.dumps(payload)
        for secret in ("alice@lab.org", "sk-123", "Alice", "bob", "10.1.2.3", "runId"):
            assert secret not in text, secret
        assert payload["route"] == "/results"
        assert preview["crash_reports_enabled"] is False

        assert client.put("/ui/product/crash-reports", json={"enabled": True}, headers=HEADERS).json()[
            "crash_reports_enabled"
        ]
        sent = client.post("/ui/product/crash-reports", json=report, headers=HEADERS).json()
        assert sent["sent"] is True
    finally:
        server.close()
    assert server.posts == [payload], "what is sent must equal the preview"


def test_crash_reports_enabled_without_endpoint_send_nothing(client) -> None:
    client.put("/ui/product/crash-reports", json={"enabled": True}, headers=HEADERS)
    res = client.post("/ui/product/crash-reports", json={"message": "x"}, headers=HEADERS).json()
    assert res["sent"] is False and "No crash-report endpoint" in res["reason"]


def test_product_info_drops_bad_urls(client, monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_HELP_URL", "javascript:alert(1)")
    monkeypatch.setenv("DOCKING_PRO_SUPPORT_EMAIL", "support@example.com")
    info = client.get("/ui/product/info", headers=HEADERS).json()
    assert info["help_url"] is None
    assert info["support_email"] == "support@example.com"
    assert info["version"] == "1.0.2"
