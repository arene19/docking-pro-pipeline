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
    for key in (
        "UPDATE_MANIFEST_URL",
        "UPDATE_PUBLIC_KEY",
        "UPDATE_CHECK",
        "UPDATE_FOLLOW_MANIFEST_URL",
        "CRASH_REPORT_URL",
        "HELP_URL",
        "SUPPORT_EMAIL",
        "SUPPORT_URL",
    ):
        monkeypatch.delenv(f"DOCKING_PRO_{key}", raising=False)
    # A build ships a real update key and a GitHub Releases address. These tests
    # are about an install that has neither unless the test configures one, and
    # must never reach the network; the shipped values have tests of their own.
    from docking_pro.api import product_routes

    monkeypatch.setattr(product_routes, "SHIPPED_MANIFEST_URL", "")
    monkeypatch.setattr(product_routes, "SHIPPED_PUBLIC_KEY", "")
    monkeypatch.setattr(product_routes, "SHIPPED_SUPPORT_EMAIL", "")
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


# --------------------------------------------- the signed manifest address

# Updates ship from GitHub Releases first. Moving them to a host of our own
# later only works if installs take the new address when a *signed* manifest
# gives them one, and only if they refuse one that is not signed.

MOVED_TO = "https://127.0.0.1:1/latest.json"  # https, and nothing listens there


@pytest.fixture()
def update_key():
    pytest.importorskip("cryptography")
    import base64

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519

    private = ed25519.Ed25519PrivateKey.generate()
    priv = base64.b64encode(
        private.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )
    ).decode()
    pub = base64.b64encode(
        private.public_key().public_bytes(
            encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw
        )
    ).decode()
    return priv, pub


def _signed(body: dict, private_b64: str) -> bytes:
    from docking_pro.updates.signing import sign_manifest

    return json.dumps(sign_manifest(body, private_b64)).encode()


def test_an_http_manifest_address_off_this_computer_is_never_asked(client, monkeypatch) -> None:
    """Over plain http an attacker on the path can replay an old signed manifest for ever."""
    from docking_pro.api import product_routes

    calls: list[object] = []
    monkeypatch.setattr(product_routes.urllib.request, "urlopen", lambda *a, **k: calls.append(a) or None)
    monkeypatch.setenv("DOCKING_PRO_UPDATE_MANIFEST_URL", "http://updates.example.test/latest.json")
    body = client.post("/ui/product/update-check", headers=HEADERS).json()
    assert body["status"] == "error"
    assert "https://" in body["message"]
    assert body["update_available"] is False
    assert calls == [], "nothing was fetched"


def test_an_announce_only_manifest_offers_the_pack_link(client, monkeypatch, update_key, tmp_path) -> None:
    """The Docker-pack release: no payloads, a link to the pack, verified like any other."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import build_update_manifest as bum

    priv, pub = update_key
    out = tmp_path / "latest.json"
    assert bum.main(
        ["1.1.0", "--download-url", "https://example.test/docking-pro-pro-v1.1.0.zip", "--private-key", priv, "--output", str(out)]
    ) == 0
    server = _Server(out.read_bytes())
    try:
        monkeypatch.setenv("DOCKING_PRO_UPDATE_MANIFEST_URL", f"{server.url}/latest.json")
        monkeypatch.setenv("DOCKING_PRO_UPDATE_PUBLIC_KEY", pub)
        body = client.post("/ui/product/update-check", headers=HEADERS).json()
    finally:
        server.close()
    assert body["status"] == "ok" and body["verified"] is True
    assert body["update_available"] is True and body["latest_version"] == "1.1.0"
    assert body["download_url"] == "https://example.test/docking-pro-pro-v1.1.0.zip"


def test_update_checks_can_be_turned_off_entirely(client, monkeypatch) -> None:
    server = _Server(json.dumps({"latest_version": "9.9.9"}).encode())
    try:
        monkeypatch.setenv("DOCKING_PRO_UPDATE_MANIFEST_URL", f"{server.url}/latest.json")
        monkeypatch.setenv("DOCKING_PRO_UPDATE_CHECK", "0")
        body = client.post("/ui/product/update-check", headers=HEADERS).json()
        info = client.get("/ui/product/info", headers=HEADERS).json()
    finally:
        server.close()
    assert body["status"] == "disabled"
    assert body["update_available"] is False
    assert server.gets == [], "a lab that turned checking off is not asked anything"
    assert info["update_checks_enabled"] is False


def test_a_manifest_not_signed_by_us_is_refused_whole(client, monkeypatch, update_key) -> None:
    _, pub = update_key
    unsigned = json.dumps({"latest_version": "9.9.9", "download_url": "https://attacker/dl"}).encode()
    server = _Server(unsigned)
    try:
        monkeypatch.setenv("DOCKING_PRO_UPDATE_MANIFEST_URL", f"{server.url}/latest.json")
        monkeypatch.setenv("DOCKING_PRO_UPDATE_PUBLIC_KEY", pub)
        body = client.post("/ui/product/update-check", headers=HEADERS).json()
    finally:
        server.close()
    assert body["status"] == "error"
    assert "not signed" in body["message"]
    assert body["update_available"] is False
    assert body["verified"] is False
    assert "download_url" not in body, "nothing from an unverified manifest reaches the UI"


def test_a_manifest_signed_by_another_key_is_refused(client, monkeypatch, update_key) -> None:
    priv, _ = update_key
    import base64

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519

    stranger = base64.b64encode(
        ed25519.Ed25519PrivateKey.generate()
        .public_key()
        .public_bytes(encoding=serialization.Encoding.Raw, format=serialization.PublicFormat.Raw)
    ).decode()
    server = _Server(_signed({"latest_version": "9.9.9"}, priv))
    try:
        monkeypatch.setenv("DOCKING_PRO_UPDATE_MANIFEST_URL", f"{server.url}/latest.json")
        monkeypatch.setenv("DOCKING_PRO_UPDATE_PUBLIC_KEY", stranger)
        body = client.post("/ui/product/update-check", headers=HEADERS).json()
    finally:
        server.close()
    assert body["status"] == "error" and "does not match" in body["message"]


def test_a_signed_manifest_moves_future_checks_to_its_address(client, monkeypatch, update_key) -> None:
    priv, pub = update_key
    payload = _signed({"latest_version": "1.0.6", "manifest_url": MOVED_TO}, priv)
    server = _Server(payload)
    try:
        monkeypatch.setenv("DOCKING_PRO_UPDATE_MANIFEST_URL", f"{server.url}/latest.json")
        monkeypatch.setenv("DOCKING_PRO_UPDATE_PUBLIC_KEY", pub)
        first = client.post("/ui/product/update-check", headers=HEADERS).json()
        info = client.get("/ui/product/info", headers=HEADERS).json()
        second = client.post("/ui/product/update-check", headers=HEADERS).json()
    finally:
        server.close()

    assert first["status"] == "ok" and first["verified"] is True
    assert first["latest_version"] == "1.0.6", "the version it carried is still read"
    assert first["manifest_url_moved_to"] == MOVED_TO
    assert info["update_manifest_url_in_use"] == MOVED_TO
    assert info["update_manifest_url"] == f"{server.url}/latest.json", "the configured address is unchanged"
    assert info["update_signature_checked"] is True

    assert server.gets == ["/latest.json"], "the move takes effect from the next check, not this one"
    assert second["manifest_url"] == MOVED_TO, "and the next check asks the new address"
    assert second["configured_manifest_url"] == f"{server.url}/latest.json"
    assert second["status"] == "error", "nothing answers there in this test"


def test_a_site_that_mirrors_the_manifest_is_not_sent_back_to_us(client, monkeypatch, update_key) -> None:
    """A locked-down lab mirrors latest.json on its own server.

    Our manifest names our address, so a byte-for-byte mirror would redirect
    their installs straight back out to us - exactly what they configured a
    mirror to avoid. ``update_follow_manifest_url: false`` is their switch.
    """
    priv, pub = update_key
    server = _Server(_signed({"latest_version": "1.0.6", "manifest_url": MOVED_TO}, priv))
    try:
        monkeypatch.setenv("DOCKING_PRO_UPDATE_MANIFEST_URL", f"{server.url}/latest.json")
        monkeypatch.setenv("DOCKING_PRO_UPDATE_PUBLIC_KEY", pub)
        monkeypatch.setenv("DOCKING_PRO_UPDATE_FOLLOW_MANIFEST_URL", "false")
        body = client.post("/ui/product/update-check", headers=HEADERS).json()
        info = client.get("/ui/product/info", headers=HEADERS).json()
    finally:
        server.close()
    assert body["status"] == "ok" and body["verified"] is True
    assert body["latest_version"] == "1.0.6", "their mirror still tells them about the version"
    assert body["manifest_url_moved_to"] is None
    assert info["update_manifest_url_in_use"] == f"{server.url}/latest.json"
    assert info["update_follows_manifest_url"] is False


def test_a_pointer_only_manifest_is_a_host_move_not_an_error(client, monkeypatch, update_key) -> None:
    priv, pub = update_key
    server = _Server(_signed({"manifest_url": MOVED_TO}, priv))
    try:
        monkeypatch.setenv("DOCKING_PRO_UPDATE_MANIFEST_URL", f"{server.url}/latest.json")
        monkeypatch.setenv("DOCKING_PRO_UPDATE_PUBLIC_KEY", pub)
        body = client.post("/ui/product/update-check", headers=HEADERS).json()
        info = client.get("/ui/product/info", headers=HEADERS).json()
    finally:
        server.close()
    assert body["status"] == "moved"
    assert MOVED_TO in body["message"]
    assert info["update_manifest_url_in_use"] == MOVED_TO


def test_an_install_that_cannot_verify_cannot_be_moved(client, monkeypatch) -> None:
    """No public key: the check still reads a version, but no redirect is taken."""
    server = _Server(json.dumps({"latest_version": "1.0.6", "manifest_url": MOVED_TO}).encode())
    try:
        monkeypatch.setenv("DOCKING_PRO_UPDATE_MANIFEST_URL", f"{server.url}/latest.json")
        body = client.post("/ui/product/update-check", headers=HEADERS).json()
        info = client.get("/ui/product/info", headers=HEADERS).json()
    finally:
        server.close()
    assert body["status"] == "ok"
    assert body["verified"] is False
    assert body["manifest_url_moved_to"] is None
    assert info["update_manifest_url_in_use"] == f"{server.url}/latest.json"
    assert info["update_signature_checked"] is False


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


# ----------------------------------------------------- what a build ships with


def test_the_build_ships_a_usable_update_public_key() -> None:
    """An install without a key can never be updated or moved to another host.

    Nothing can add the key to an install after it is in the field, so a build
    that blanks or garbles it strands every lab that installs it.
    """
    import base64

    from docking_pro.updates import signing, source

    raw = base64.b64decode(source.SHIPPED_PUBLIC_KEY, validate=True)
    assert len(raw) == 32, "an Ed25519 public key is 32 bytes"
    ok, reason = signing.verify_manifest({"latest_version": "1.0.0"}, source.SHIPPED_PUBLIC_KEY)
    assert not ok and "no update public key" not in reason, "the key is present and loads"


def test_the_shipped_address_is_the_one_release_sh_publishes() -> None:
    from pathlib import Path

    from docking_pro.updates import source

    release_sh = (Path(__file__).resolve().parents[1] / "scripts" / "release.sh").read_text(encoding="utf-8")
    assert 'RELEASES_REPO="${ARENE_RELEASES_REPO:-arene19/arene-docking-releases}"' in release_sh
    assert 'MANIFEST_URL="https://github.com/${RELEASES_REPO}/releases/download/${CHANNEL_TAG}/latest.json"' in release_sh
    assert source.SHIPPED_MANIFEST_URL == (
        "https://github.com/arene19/arene-docking-releases/releases/download/stable/latest.json"
    )
    assert source.SHIPPED_MANIFEST_URL.startswith("https://"), "a redirect target must be HTTPS"


def test_an_unconfigured_install_asks_the_shipped_address(client, monkeypatch) -> None:
    from docking_pro.api import product_routes

    server = _Server(json.dumps({"latest_version": "1.0.2"}).encode())
    try:
        monkeypatch.setattr(product_routes, "SHIPPED_MANIFEST_URL", f"{server.url}/latest.json")
        body = client.post("/ui/product/update-check", headers=HEADERS).json()
        info = client.get("/ui/product/info", headers=HEADERS).json()
    finally:
        server.close()
    assert server.gets == ["/latest.json"], "one GET, to the shipped address"
    assert body["status"] == "ok"
    assert info["update_manifest_url"] == f"{server.url}/latest.json"


def test_a_configured_address_wins_over_the_shipped_one(client, monkeypatch) -> None:
    from docking_pro.api import product_routes

    monkeypatch.setattr(product_routes, "SHIPPED_MANIFEST_URL", "https://shipped.example/latest.json")
    monkeypatch.setenv("DOCKING_PRO_UPDATE_MANIFEST_URL", "https://mirror.example/latest.json")
    info = client.get("/ui/product/info", headers=HEADERS).json()
    assert info["update_manifest_url"] == "https://mirror.example/latest.json"


def test_an_enterprise_install_gets_no_default_address(client, monkeypatch) -> None:
    """Decision 5: Enterprise labs approve each version, so nothing is asked unless they configure it."""
    from docking_pro.api import product_routes
    from docking_pro.licensing.tier_manager import ProductTier, get_tier_manager

    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    assert get_tier_manager().tier == ProductTier.ENTERPRISE, "precondition: the test runs as Enterprise"
    monkeypatch.setattr(product_routes, "SHIPPED_MANIFEST_URL", "https://shipped.example/latest.json")
    body = client.post("/ui/product/update-check", headers=HEADERS).json()
    assert body["status"] == "not_configured"


def test_an_unconfigured_install_names_the_shipped_support_address(client, monkeypatch) -> None:
    """With no report endpoint deployed, the address is the only way a report reaches us."""
    from docking_pro.api import product_routes

    monkeypatch.setattr(product_routes, "SHIPPED_SUPPORT_EMAIL", "help@shipped.example")
    assert client.get("/ui/product/info", headers=HEADERS).json()["support_email"] == "help@shipped.example"
    monkeypatch.setenv("DOCKING_PRO_SUPPORT_EMAIL", "it@lab.example")
    assert client.get("/ui/product/info", headers=HEADERS).json()["support_email"] == "it@lab.example", (
        "a lab's own address wins"
    )


def test_the_build_ships_a_valid_support_address() -> None:
    import re

    from docking_pro.api import product_routes

    assert re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", product_routes.SHIPPED_SUPPORT_EMAIL), (
        "an install with no endpoint and no address can only save a report, never send it"
    )


# ------------------- the tier decides the default address, not the redirect


def _record_shipped_redirect(monkeypatch):
    from docking_pro.api import product_routes
    from docking_pro.updates import source

    monkeypatch.setattr(product_routes, "SHIPPED_MANIFEST_URL", "https://shipped.example/latest.json")
    source.record_redirect(
        asked="https://shipped.example/latest.json",
        new_url="https://updates.ours.example/latest.json",
        configured="https://shipped.example/latest.json",
    )
    return source


def test_a_failed_tier_read_does_not_clear_a_recorded_redirect(client, monkeypatch) -> None:
    """One bad tier read on a Settings load must not strand an install after a host move."""
    source = _record_shipped_redirect(monkeypatch)
    info = client.get("/ui/product/info", headers=HEADERS).json()
    assert info["update_manifest_url_in_use"] == "https://updates.ours.example/latest.json", "precondition"

    def broken():
        raise RuntimeError("licence file briefly unreadable")

    with monkeypatch.context() as m:
        m.setattr("docking_pro.licensing.tier_manager.get_tier_manager", broken)
        client.get("/ui/product/info", headers=HEADERS)
    assert source.store_path().is_file(), "the redirect record survived the failed tier read"
    info = client.get("/ui/product/info", headers=HEADERS).json()
    assert info["update_manifest_url_in_use"] == "https://updates.ours.example/latest.json"


def test_a_spell_as_enterprise_does_not_clear_a_recorded_redirect(client, monkeypatch) -> None:
    source = _record_shipped_redirect(monkeypatch)
    with monkeypatch.context() as m:
        m.setenv("DOCKING_PRO_TIER", "enterprise")
        info = client.get("/ui/product/info", headers=HEADERS).json()
        # Decision 5 still holds: an Enterprise install with no address asks nothing.
        assert info["update_manifest_url_in_use"] is None
        assert client.post("/ui/product/update-check", headers=HEADERS).json()["status"] == "not_configured"
    assert source.store_path().is_file()
    info = client.get("/ui/product/info", headers=HEADERS).json()
    assert info["update_manifest_url_in_use"] == "https://updates.ours.example/latest.json"


def test_a_deliberately_edited_address_still_drops_the_redirect(client, monkeypatch) -> None:
    source = _record_shipped_redirect(monkeypatch)
    monkeypatch.setenv("DOCKING_PRO_UPDATE_MANIFEST_URL", "https://mirror.example/latest.json")
    info = client.get("/ui/product/info", headers=HEADERS).json()
    assert info["update_manifest_url_in_use"] == "https://mirror.example/latest.json"
    assert not source.store_path().is_file()
