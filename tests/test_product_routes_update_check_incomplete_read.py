"""A manifest reply cut off mid-body is a failed update check, not a 500.

``check_for_update`` reads the manifest after the status line. A chunked reply
that stops mid-chunk makes ``http.client`` raise ``IncompleteRead``, an
``HTTPException`` and not an ``OSError``, so the handlers for ``HTTPError`` and
``(URLError, TimeoutError, OSError)`` missed it and ``POST /ui/product/update-check``
answered HTTP 500 instead of its usual ``{"status": "error", "message": ...}``.
It also raises inside ``urlopen`` itself, when the body of a redirect reply is
cut short (the redirect handler reads and discards it), so the guard sits on the
whole ``try`` and not only around ``resp.read``.

A cut-short manifest is answered with the sentence a short ``Content-Length``
body already gets (the bounded read returns the partial bytes and the JSON parse
fails), so the framing of a cut-off reply does not change what the user reads.
That is pinned against the ``short_content_length`` answer, not only a literal.

Every test that needs a cut-short reply has a control that runs the same server
class with a complete reply, so a broken server cannot make all of them fail
alike. Each server reads the request, answers, and closes the connection, so the
route never waits out its 6 s timeout.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from docking_pro.api import product_routes
from docking_pro.api.product_routes import MANIFEST_MAX_BYTES, register_product_routes

MANIFEST = json.dumps({"latest_version": "1.1.0", "download_url": "https://x/dl"}).encode()

# Environment a developer's .env could carry into a run; none of it may.
_CONFIG_ENV = (
    "HELP_URL",
    "SUPPORT_EMAIL",
    "SUPPORT_URL",
    "UPDATE_MANIFEST_URL",
    "UPDATE_PUBLIC_KEY",
    "UPDATE_CHECK",
    "UPDATE_FOLLOW_MANIFEST_URL",
)

_JSON = b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"


def _chunk(data: bytes) -> bytes:
    return b"%x\r\n" % len(data) + data + b"\r\n"


def _reply(mode: str, path: str, port: int) -> bytes:
    """The whole raw HTTP reply for ``mode``; every one closes the connection."""
    chunked = _JSON + b"Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
    if mode == "complete":
        return chunked + _chunk(MANIFEST) + b"0\r\n\r\n"
    if mode == "cut_short":
        # Announces a 4096-byte chunk, sends 20 bytes, closes: no terminating chunk.
        return chunked + b"1000\r\n" + MANIFEST[:20]
    if mode == "no_final_chunk":
        # Every data byte arrives; only the closing 0-length chunk never does.
        return chunked + _chunk(MANIFEST)
    if mode == "redirect_cut_short":
        if path == "/real":
            return chunked + _chunk(MANIFEST) + b"0\r\n\r\n"
        location = f"Location: http://127.0.0.1:{port}/real\r\n".encode()
        return (
            b"HTTP/1.1 302 Found\r\n"
            + location
            + b"Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
            + b"1000\r\nabc"
        )
    if mode == "short_content_length":
        # Content-Length promises 500 bytes, 20 arrive: the bounded read does not raise.
        return _JSON + b"Content-Length: 500\r\nConnection: close\r\n\r\n" + MANIFEST[:20]
    if mode == "not_json":
        body = b"not json at all"
        return _JSON + b"Content-Length: %d\r\nConnection: close\r\n\r\n" % len(body) + body
    if mode == "oversized":
        body = b'{"latest_version": "1.1.0", "pad": "' + b"a" * (MANIFEST_MAX_BYTES + 100)
        return _JSON + b"Content-Length: %d\r\nConnection: close\r\n\r\n" % len(body) + body
    raise AssertionError(f"unknown mode {mode!r}")


class _ManifestServer:
    """One endpoint answering every GET the way ``mode`` says, and recording the paths asked."""

    def __init__(self, mode: str):
        self.gets: list[str] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self):  # noqa: N802
                outer.gets.append(self.path)
                try:
                    self.wfile.write(_reply(mode, self.path, outer.httpd.server_port))
                    self.wfile.flush()
                except OSError:
                    # The client stops reading at the size cap (and, after a cut
                    # redirect, never fetches the next address), so a big reply
                    # can meet a reset or broken pipe. That is not a failure here.
                    pass
                self.close_connection = True

            def log_message(self, *args):
                pass

        self.httpd = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_port}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def serve():
    started: list[_ManifestServer] = []

    def start(mode: str) -> _ManifestServer:
        server = _ManifestServer(mode)
        started.append(server)
        return server

    yield start
    for server in started:
        server.close()


@pytest.fixture(autouse=True)
def install(tmp_path, monkeypatch):
    from docking_pro.paths import clear_paths_cache, get_project_root

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    for key in _CONFIG_ENV:
        monkeypatch.delenv(f"DOCKING_PRO_{key}", raising=False)
    # A build ships a real update key and a GitHub Releases address. These tests
    # ask a local server only, and read its manifest unsigned.
    monkeypatch.setattr(product_routes, "SHIPPED_MANIFEST_URL", "")
    monkeypatch.setattr(product_routes, "SHIPPED_PUBLIC_KEY", "")
    monkeypatch.setattr(product_routes, "SHIPPED_SUPPORT_EMAIL", "")
    get_project_root.cache_clear()
    clear_paths_cache()
    (tmp_path / "VERSION").write_text("1.0.5\n", encoding="utf-8")
    yield tmp_path
    get_project_root.cache_clear()
    clear_paths_cache()


def _client() -> TestClient:
    """The real route on a bare app. An escaping exception is a 500, as in production."""
    router = APIRouter()
    register_product_routes(router, auth_fn=lambda key: None)
    app = FastAPI()
    app.include_router(router)
    return TestClient(app, raise_server_exceptions=False)


def _update_check(serve, monkeypatch, mode: str) -> tuple[Any, _ManifestServer]:
    server = serve(mode)
    monkeypatch.setenv("DOCKING_PRO_UPDATE_MANIFEST_URL", f"{server.url}/latest.json")
    return _client().post("/ui/product/update-check"), server


def test_update_check_reads_a_complete_chunked_manifest(serve, monkeypatch) -> None:
    """Control: the server class can pass, so the cut-short failures below are the reply's."""
    res, server = _update_check(serve, monkeypatch, "complete")
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "ok"
    assert body["latest_version"] == "1.1.0"
    assert body["update_available"] is True
    assert server.gets == ["/latest.json"]


def test_update_check_reports_a_cut_short_chunked_manifest_as_a_failed_check(serve, monkeypatch) -> None:
    reference, _ = _update_check(serve, monkeypatch, "short_content_length")
    assert reference.status_code == 200, reference.text
    expected = reference.json()["message"]
    assert reference.json()["status"] == "error" and "not valid JSON" in expected, "the existing answer"

    res, server = _update_check(serve, monkeypatch, "cut_short")
    assert res.status_code == 200, res.text  # not the 500 it was
    body = res.json()
    assert body["status"] == "error"
    assert body["message"] == expected
    assert body["update_available"] is False
    assert body["verified"] is False
    assert "latest_version" not in body
    assert server.gets == ["/latest.json"]


def test_update_check_does_not_accept_a_manifest_whose_last_chunk_never_came(serve, monkeypatch) -> None:
    """Every data byte arrived and only the closing chunk is missing: still a failed check.

    ``IncompleteRead.partial`` holds the whole manifest here, so parsing it would
    answer ``ok`` for a reply the server never finished.
    """
    res, server = _update_check(serve, monkeypatch, "no_final_chunk")
    assert res.status_code == 200, res.text  # not the 500 it was
    body = res.json()
    assert body["status"] == "error"
    assert body["update_available"] is False
    assert "latest_version" not in body
    assert server.gets == ["/latest.json"]


def test_update_check_reports_a_cut_short_redirect_reply_as_a_failed_check(serve, monkeypatch) -> None:
    """The cut-off body is the redirect's, read inside urlopen before any ``resp`` exists."""
    res, server = _update_check(serve, monkeypatch, "redirect_cut_short")
    assert res.status_code == 200, res.text  # not the 500 it was
    body = res.json()
    assert body["status"] == "error"
    assert body["update_available"] is False
    assert "latest_version" not in body
    assert server.gets == ["/latest.json"], "the failure is the redirect body; /real was never fetched"


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("short_content_length", "not valid JSON"),
        ("not_json", "not valid JSON"),
        ("oversized", "larger than expected"),
    ],
)
def test_update_check_guards_on_an_unusable_manifest_are_unchanged(serve, monkeypatch, mode, expected) -> None:
    res, server = _update_check(serve, monkeypatch, mode)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "error"
    assert expected in body["message"]
    assert body["update_available"] is False
    assert server.gets == ["/latest.json"]
