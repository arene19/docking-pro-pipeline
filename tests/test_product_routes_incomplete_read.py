"""A reply cut off after the 2xx is a delivered report, not a 500.

``_post_json`` reads the answer after the status line. A chunked reply that
stops mid-chunk makes ``http.client`` raise ``IncompleteRead``, which is an
``HTTPException`` and not an ``OSError``, so neither ``send_report`` nor
``send_crash`` caught it and the user got an HTTP 500 for a report the server
had already taken. The answer is only the ticket number, so a cut-short one is
treated like one we cannot parse: sent, with no ticket.

Every test that needs a cut-short reply has a twin that runs the same server
class with a complete reply, so a broken server cannot make all of them fail
alike. (A short ``Content-Length`` reply does not raise on the Python versions
checked, which is why these replies are chunked.)
"""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from docking_pro.api.product_routes import post_json, register_product_routes
from docking_pro.api.report_routes import register_report_routes

ANSWER = b'{"accepted": true, "ticket": "AR-1042"}'

# Environment a developer's .env could carry into a run; none of it may.
_CONFIG_ENV = (
    "REPORT_URL",
    "CRASH_REPORT_URL",
    "HELP_URL",
    "SUPPORT_EMAIL",
    "SUPPORT_URL",
    "UPDATE_MANIFEST_URL",
    "UPDATE_PUBLIC_KEY",
    "UPDATE_CHECK",
    "UPDATE_FOLLOW_MANIFEST_URL",
)


class _ChunkedServer:
    """One endpoint answering every POST with 200 and a chunked body.

    ``cut_short`` announces a 100-byte chunk, writes 10 bytes of it and closes,
    with no terminating chunk. The request is read in full first and the
    connection is closed deliberately: unread request bytes at close can turn
    into a TCP reset, and the client would then see ``ConnectionResetError``
    (an ``OSError``) instead of the ``IncompleteRead`` under test.
    """

    def __init__(self, *, cut_short: bool):
        self.received: list[bytes] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self):  # noqa: N802
                outer.received.append(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Transfer-Encoding", "chunked")
                self.send_header("Connection", "close")
                self.end_headers()
                if cut_short:
                    self.wfile.write(b"64\r\n" + ANSWER[:10])
                else:
                    self.wfile.write(b"%x\r\n" % len(ANSWER) + ANSWER + b"\r\n0\r\n\r\n")
                self.wfile.flush()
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
    started: list[_ChunkedServer] = []

    def start(*, cut_short: bool) -> _ChunkedServer:
        server = _ChunkedServer(cut_short=cut_short)
        started.append(server)
        return server

    yield start
    for server in started:
        server.close()


@pytest.fixture
def install(tmp_path, monkeypatch):
    from docking_pro.paths import clear_paths_cache, get_project_root

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    for key in _CONFIG_ENV:
        monkeypatch.delenv(f"DOCKING_PRO_{key}", raising=False)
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


def _client(register) -> TestClient:
    """The real route on a bare app. An escaping exception is a 500, as in production."""
    router = APIRouter()
    register(router, auth_fn=lambda key: None)
    app = FastAPI()
    app.include_router(router)
    return TestClient(app, raise_server_exceptions=False)


def _report(client: TestClient) -> Any:
    return client.post(
        "/ui/product/report", json={"code": "E3002", "ref": "ABC-123", "user_text": "no poses came back"}
    )


def _crash(client: TestClient) -> Any:
    assert client.put("/ui/product/crash-reports", json={"enabled": True}).status_code == 200
    return client.post("/ui/product/crash-reports", json={"message": "boom"})


# ------------------------------------------------------------- post_json


def test_post_json_reads_a_complete_chunked_reply(serve) -> None:
    """Control: the server class can pass, so the cut-short failures below are the reply's."""
    server = serve(cut_short=False)
    assert post_json(server.url, {"x": 1}) == (200, {"accepted": True, "ticket": "AR-1042"})


def test_post_json_treats_a_cut_short_chunked_reply_as_delivered_with_no_answer(serve) -> None:
    server = serve(cut_short=True)
    assert post_json(server.url, {"x": 1}) == (200, None)
    assert len(server.received) == 1, "the post reached the server"


# ------------------------------------------------------------ send_report


def test_report_route_reads_the_ticket_from_a_complete_chunked_reply(install, serve, monkeypatch) -> None:
    server = serve(cut_short=False)
    monkeypatch.setenv("DOCKING_PRO_REPORT_URL", server.url)
    res = _report(_client(register_report_routes))
    assert res.status_code == 200, res.text
    assert res.json() == {"sent": True, "status": 200, "ticket": "AR-1042"}


def test_report_route_says_sent_when_the_reply_is_cut_short(install, serve, monkeypatch) -> None:
    server = serve(cut_short=True)
    monkeypatch.setenv("DOCKING_PRO_REPORT_URL", server.url)
    res = _report(_client(register_report_routes))
    assert res.status_code == 200, res.text  # not the 500 it was
    body = res.json()
    assert body["sent"] is True and body["status"] == 200
    assert "ticket" not in body  # the answer was cut off, so there is none to show
    assert "reason" not in body  # not "could not be reached": the report was delivered
    assert len(server.received) == 1


# ------------------------------------------------------------- send_crash


def test_crash_route_sends_to_a_complete_chunked_reply(install, serve, monkeypatch) -> None:
    server = serve(cut_short=False)
    monkeypatch.setenv("DOCKING_PRO_CRASH_REPORT_URL", server.url)
    res = _crash(_client(register_product_routes))
    assert res.status_code == 200, res.text
    assert res.json() == {"sent": True, "status": 200}


def test_crash_route_says_sent_when_the_reply_is_cut_short(install, serve, monkeypatch) -> None:
    server = serve(cut_short=True)
    monkeypatch.setenv("DOCKING_PRO_CRASH_REPORT_URL", server.url)
    res = _crash(_client(register_product_routes))
    assert res.status_code == 200, res.text  # not the 500 it was
    assert res.json() == {"sent": True, "status": 200}
    assert len(server.received) == 1
