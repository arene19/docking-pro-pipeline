"""The routes behind Report this problem.

The one that matters most is the first: the preview has to be what is actually
posted, or asking the user to check it is theatre.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from docking_pro.api import report_routes
from docking_pro.api.report_routes import ReportIn, register_report_routes


class _Server:
    """A real endpoint for one POST: answers 200 with exactly ``body``."""

    def __init__(self, body: bytes):
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                self.rfile.read(int(self.headers.get("Content-Length", "0")))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.httpd = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()



@pytest.fixture
def install(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    (tmp_path / "logs").mkdir(parents=True, exist_ok=True)
    (tmp_path / "logs" / "docking_pro.log").write_text(
        "2026-12-24 10:00:03 | ERROR | dock | E3002 ref ABC-123: no poses\n", encoding="utf-8"
    )
    (tmp_path / "VERSION").write_text("1.0.5\n", encoding="utf-8")
    yield tmp_path
    get_project_root.cache_clear()
    clear_paths_cache()


@pytest.fixture
def client(install):
    router = APIRouter()
    register_report_routes(router, auth_fn=lambda key: None)
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


def _body(**kwargs: Any) -> dict[str, Any]:
    return {"code": "E3002", "ref": "ABC-123", "user_text": "no poses came back", **kwargs}


def test_the_preview_is_byte_for_byte_what_send_would_post(client, monkeypatch):
    """The whole point of showing a preview."""
    posted: dict[str, Any] = {}

    def fake_post(url: str, payload: dict[str, Any], timeout_s: float = 8.0):
        posted["url"] = url
        posted["payload"] = payload
        return 200, {"accepted": True, "ticket": "AR-1042"}

    monkeypatch.setattr(report_routes, "post_json", fake_post)
    monkeypatch.setattr(report_routes, "report_endpoint", lambda: "https://reports.example.com/v1/reports")

    preview = client.post("/ui/product/report/preview", json=_body()).json()["payload"]
    assert client.post("/ui/product/report", json=_body()).json()["sent"] is True

    # created_at is the only field that moves between two calls a moment apart.
    sent = dict(posted["payload"])
    assert sent.pop("created_at")
    expected = dict(preview)
    assert expected.pop("created_at")
    assert sent == expected


def test_the_preview_posts_nothing(client, monkeypatch):
    def explode(*_a, **_k):
        raise AssertionError("the preview sent something")

    monkeypatch.setattr(report_routes, "post_json", explode)
    monkeypatch.setattr(report_routes, "report_endpoint", lambda: "https://reports.example.com/v1/reports")
    assert client.post("/ui/product/report/preview", json=_body()).status_code == 200


def test_the_preview_shows_the_size_and_the_local_name_map(client):
    body = client.post("/ui/product/report/preview", json=_body()).json()
    assert body["size_bytes"] == len(json.dumps(body["payload"]).encode("utf-8"))
    assert isinstance(body["name_map"], dict)


def test_nothing_is_sent_when_no_endpoint_is_configured(client, monkeypatch):
    """An install with no report address says so, rather than failing silently."""
    monkeypatch.setattr(report_routes, "report_endpoint", lambda: None)
    monkeypatch.setattr(report_routes, "post_json", lambda *a, **k: (_ for _ in ()).throw(AssertionError("posted")))
    body = client.post("/ui/product/report", json=_body()).json()
    assert body["sent"] is False
    assert "Save the report instead" in body["reason"]


def test_an_unreachable_endpoint_points_the_user_at_saving_it(client, monkeypatch):
    """The offline and proxy-blocked case, which is most of pharma."""
    monkeypatch.setattr(report_routes, "report_endpoint", lambda: "https://reports.example.com/v1/reports")

    def refuse(*_a, **_k):
        raise OSError("no route to host")

    monkeypatch.setattr(report_routes, "post_json", refuse)
    body = client.post("/ui/product/report", json=_body()).json()
    assert body["sent"] is False
    assert "could not be reached" in body["reason"]
    assert "Save the report instead" in body["reason"]


def test_a_refusing_endpoint_is_reported_as_not_sent(client, monkeypatch):
    monkeypatch.setattr(report_routes, "report_endpoint", lambda: "https://reports.example.com/v1/reports")
    monkeypatch.setattr(report_routes, "post_json", lambda *a, **k: (503, None))
    body = client.post("/ui/product/report", json=_body()).json()
    assert body["sent"] is False
    assert "503" in body["reason"]


def test_the_file_route_gives_the_same_report_to_attach_to_an_email(client):
    body = client.post("/ui/product/report/file", json=_body()).json()
    assert body["filename"].startswith("arene-report-E3002-")
    assert body["filename"].endswith(".json")
    payload = json.loads(body["content"])
    assert payload["code"] == "E3002"
    assert payload["ref"] == "ABC-123"


def test_fixed_in_says_nothing_while_no_manifest_is_configured(client, monkeypatch):
    monkeypatch.setattr(report_routes, "product_config", lambda: {})
    body = client.get("/ui/product/report/fixed/E3002").json()
    assert body == {"code": "E3002", "fixed_in": None}


def test_fixed_in_reports_the_release_that_fixes_the_code(client, monkeypatch):
    monkeypatch.setattr(
        report_routes,
        "product_config",
        lambda: {"update_manifest_url": "https://updates.example.com/stable/latest.json"},
    )
    monkeypatch.setattr(
        "docking_pro.api.product_routes.check_for_update",
        lambda url, current, **k: {
            "latest_version": "1.0.6",
            "update_available": True,
            "fixes": ["E3002", "E2104"],
        },
    )
    body = client.get("/ui/product/report/fixed/E3002").json()
    assert body["fixed_in"] == "1.0.6"
    assert body["update_available"] is True
    assert client.get("/ui/product/report/fixed/E9999").json()["fixed_in"] is None


def test_a_broken_manifest_cannot_break_an_error_view(client, monkeypatch):
    """This runs while the app is already showing a failure. It must not add one."""
    monkeypatch.setattr(
        report_routes,
        "product_config",
        lambda: {"update_manifest_url": "https://updates.example.com/stable/latest.json"},
    )

    def explode(*_a, **_k):
        raise RuntimeError("manifest server on fire")

    monkeypatch.setattr("docking_pro.api.product_routes.check_for_update", explode)
    assert client.get("/ui/product/report/fixed/E3002").json()["fixed_in"] is None


# ------------------------------------------- the ticket the customer quotes


def test_a_sent_report_tells_the_user_their_ticket_number(client, monkeypatch):
    """Without this the user has nothing to quote back when they follow up."""
    monkeypatch.setattr(report_routes, "report_endpoint", lambda: "https://reports.example.com/v1/reports")
    monkeypatch.setattr(
        report_routes,
        "post_json",
        lambda *a, **k: (200, {"accepted": True, "ticket": "AR-1042", "fixed_in": "1.0.6"}),
    )
    body = client.post("/ui/product/report", json=_body()).json()
    assert body["sent"] is True
    assert body["ticket"] == "AR-1042"
    assert body["fixed_in"] == "1.0.6"


def test_an_answer_without_a_ticket_is_still_a_sent_report(client, monkeypatch):
    """An older endpoint, or one whose ticket counter failed: it still arrived."""
    monkeypatch.setattr(report_routes, "report_endpoint", lambda: "https://reports.example.com/v1/reports")
    monkeypatch.setattr(report_routes, "post_json", lambda *a, **k: (200, {"accepted": True}))
    body = client.post("/ui/product/report", json=_body()).json()
    assert body["sent"] is True
    assert "ticket" not in body and "fixed_in" not in body


def test_a_body_that_is_not_json_is_still_a_sent_report(client, monkeypatch):
    """A proxy's HTML interstitial in front of a 200 must not look like a failure."""
    monkeypatch.setattr(report_routes, "report_endpoint", lambda: "https://reports.example.com/v1/reports")
    monkeypatch.setattr(report_routes, "post_json", lambda *a, **k: (200, None))
    body = client.post("/ui/product/report", json=_body()).json()
    assert body["sent"] is True
    assert "ticket" not in body


def test_a_hostile_answer_cannot_put_anything_in_the_dialog(client, monkeypatch):
    """The answer lands in a dialog the user is already reading. Cap and normalise."""
    monkeypatch.setattr(report_routes, "report_endpoint", lambda: "https://reports.example.com/v1/reports")
    monkeypatch.setattr(
        report_routes,
        "post_json",
        lambda *a, **k: (
            200,
            {
                "accepted": True,
                "ticket": "<script>alert(1)</script>" + "A" * 500,
                "fixed_in": {"nested": "object"},
                "reason": "ignored, and so is every other field",
                "support_email": "attacker@example.com",
            },
        ),
    )
    body = client.post("/ui/product/report", json=_body()).json()
    assert body["sent"] is True
    assert "<" not in body["ticket"] and ">" not in body["ticket"] and "(" not in body["ticket"]
    assert len(body["ticket"]) <= report_routes.MAX_TICKET
    # Not a scalar, so not a version: dropped rather than stringified.
    assert "fixed_in" not in body
    # Nothing else the endpoint said is carried across.
    assert "reason" not in body and "support_email" not in body


def test_post_json_reads_back_the_ticket_the_endpoint_allocated():
    """The parsing itself, against a real socket rather than a stand-in."""
    from docking_pro.api.product_routes import post_json

    server = _Server(b'{"accepted": true, "ticket": "AR-1042"}')
    try:
        status, answer = post_json(server.url, {"schema": report_routes.REPORT_SCHEMA})
    finally:
        server.close()
    assert status == 200
    assert answer == {"accepted": True, "ticket": "AR-1042"}


def test_post_json_treats_an_answer_it_cannot_parse_as_no_answer():
    """Non-JSON, a JSON array, and an answer too large to be one of ours."""
    from docking_pro.api.product_routes import MAX_RESPONSE_BYTES, post_json

    for body in (b"<html>service unavailable</html>", b"[1, 2, 3]", b'{"ticket": "' + b"A" * (MAX_RESPONSE_BYTES + 10) + b'"}'):
        server = _Server(body)
        try:
            status, answer = post_json(server.url, {"schema": report_routes.REPORT_SCHEMA})
        finally:
            server.close()
        assert status == 200
        assert answer is None, body[:40]


# --------------------------------------- which update host this install uses


def test_a_report_names_the_update_host_the_install_uses(client, monkeypatch):
    """The channel does not say *where* an install updates from; this does.

    Without it, the installs that have not moved off GitHub Releases are
    invisible to us, and that migration is the reason the field exists.
    """
    monkeypatch.setattr(
        report_routes,
        "product_config",
        lambda: {"update_manifest_url": "https://github.com/arene19/arene-docking-releases/releases/latest.json"},
    )
    payload = client.post("/ui/product/report/preview", json=_body()).json()["payload"]
    assert payload["update_manifest_url"] == (
        "https://github.com/arene19/arene-docking-releases/releases/latest.json"
    )
    assert payload["channel"] == "stable"


def test_an_install_with_no_or_unusable_manifest_url_says_so(client, monkeypatch):
    """A mistyped or non-http value is absent, not a URL we would believe."""
    for cfg in ({}, {"update_manifest_url": ""}, {"update_manifest_url": "javascript:alert(1)"}):
        monkeypatch.setattr(report_routes, "product_config", lambda cfg=cfg: cfg)
        payload = client.post("/ui/product/report/preview", json=_body()).json()["payload"]
        assert payload["update_manifest_url"] is None, cfg


def test_the_manifest_url_is_scrubbed_like_every_other_fact(client, monkeypatch):
    """A query string on an update URL would be the last thing to send us."""
    monkeypatch.setattr(
        report_routes,
        "product_config",
        lambda: {"update_manifest_url": "https://updates.example.com/stable/latest.json?token=sk-secret-123"},
    )
    payload = client.post("/ui/product/report/preview", json=_body()).json()["payload"]
    assert "sk-secret-123" not in json.dumps(payload)
    assert payload["update_manifest_url"].startswith("https://updates.example.com/stable/latest.json")


def test_every_report_route_goes_through_auth():
    seen: list[str | None] = []
    router = APIRouter()
    register_report_routes(router, auth_fn=lambda key: seen.append(key))
    app = FastAPI()
    app.include_router(router)
    client = TestClient(app)
    client.post("/ui/product/report/preview", json=_body(), headers={"X-API-Key": "k1"})
    client.post("/ui/product/report/file", json=_body(), headers={"X-API-Key": "k2"})
    client.get("/ui/product/report/fixed/E3002", headers={"X-API-Key": "k3"})
    assert seen == ["k1", "k2", "k3"]


def test_a_report_says_which_update_address_this_install_asks(install, monkeypatch):
    """Otherwise a host migration has an invisible tail.

    See ``docs/decisions/UPDATE_HOSTING_AND_AWS_ACCOUNTS.md``: the configured
    address and the one in use are different things once a signed manifest has
    moved an install.
    """
    from docking_pro.updates import source

    configured = "https://github.com/arene19/arene-docking-releases/releases/latest/download/latest.json"
    monkeypatch.setenv("DOCKING_PRO_UPDATE_MANIFEST_URL", configured)
    monkeypatch.delenv("DOCKING_PRO_UPDATE_CHECK", raising=False)
    monkeypatch.delenv("DOCKING_PRO_UPDATE_PUBLIC_KEY", raising=False)

    assert report_routes.update_manifest_url() == configured
    facts = report_routes.collect_facts()["updates"]
    assert facts["configured_manifest_url"] == configured
    assert facts["checks_enabled"] is True
    assert facts["follows_manifest_url"] is True

    moved_to = "https://updates.example.com/latest.json"
    source.record_redirect(asked=configured, new_url=moved_to, configured=configured)
    assert report_routes.update_manifest_url() == moved_to, "the address it asks, not the one it was given"
    assert report_routes.collect_facts()["updates"]["configured_manifest_url"] == configured

    monkeypatch.setenv("DOCKING_PRO_UPDATE_CHECK", "0")
    assert report_routes.collect_facts()["updates"]["checks_enabled"] is False


# ------------------------- the fixed-in lookup and the documented update rule


class _NoNetwork:
    """Stands in for ``urllib.request.urlopen`` and records every attempt."""

    def __init__(self):
        self.asked: list[str] = []

    def __call__(self, request, *args, **kwargs):
        self.asked.append(getattr(request, "full_url", str(request)))
        raise OSError("no network in this test")


@pytest.fixture
def unconfigured(install, monkeypatch):
    """An Academic install with no update address of its own: only the shipped default."""
    for key in ("UPDATE_MANIFEST_URL", "UPDATE_CHECK", "LICENSE_KEY", "TIER"):
        monkeypatch.delenv(f"DOCKING_PRO_{key}", raising=False)
    from docking_pro.updates import source

    spy = _NoNetwork()
    monkeypatch.setattr("urllib.request.urlopen", spy)
    assert report_routes.product_config().get("update_manifest_url") == source.SHIPPED_MANIFEST_URL, (
        "precondition: the install falls back to the shipped address"
    )
    return spy


def test_opening_report_this_problem_asks_no_server_on_an_unconfigured_install(client, unconfigured):
    """The shipped address is asked only when the user clicks Check for updates (updates/source.py)."""
    body = client.get("/ui/product/report/fixed/E3002").json()
    assert body == {"code": "E3002", "fixed_in": None}
    assert unconfigured.asked == [], "no outbound request may be attempted"


def test_an_explicitly_configured_address_is_still_asked_for_fixed_in(client, unconfigured, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_UPDATE_MANIFEST_URL", "https://mirror.example/stable/latest.json")
    client.get("/ui/product/report/fixed/E3002")
    assert unconfigured.asked == ["https://mirror.example/stable/latest.json"]


def test_update_check_off_stops_the_fixed_in_lookup(client, unconfigured, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_UPDATE_MANIFEST_URL", "https://mirror.example/stable/latest.json")
    monkeypatch.setenv("DOCKING_PRO_UPDATE_CHECK", "0")
    assert client.get("/ui/product/report/fixed/E3002").json()["fixed_in"] is None
    assert unconfigured.asked == []
