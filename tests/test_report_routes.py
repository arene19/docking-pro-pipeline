"""The routes behind Report this problem.

The one that matters most is the first: the preview has to be what is actually
posted, or asking the user to check it is theatre.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from docking_pro.api import report_routes
from docking_pro.api.report_routes import ReportIn, register_report_routes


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

    def fake_post(url: str, payload: dict[str, Any], timeout_s: float = 8.0) -> int:
        posted["url"] = url
        posted["payload"] = payload
        return 200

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
    monkeypatch.setattr(report_routes, "post_json", lambda *a, **k: 503)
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

    facts = report_routes.collect_facts()["updates"]
    assert facts["manifest_url"] == configured
    assert facts["configured_manifest_url"] == configured
    assert facts["checks_enabled"] is True

    source.record_redirect(asked=configured, new_url="https://updates.example.com/latest.json", configured=configured)
    moved = report_routes.collect_facts()["updates"]
    assert moved["manifest_url"] == "https://updates.example.com/latest.json"
    assert moved["configured_manifest_url"] == configured, "and where it was told to ask from"

    monkeypatch.setenv("DOCKING_PRO_UPDATE_CHECK", "0")
    assert report_routes.collect_facts()["updates"]["checks_enabled"] is False
