"""/app must not look ready when web/dist/index.html is missing."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


def test_missing_dist_answers_503_with_reason(monkeypatch) -> None:
    from docking_pro.api import react_static

    monkeypatch.setattr(react_static, "react_dist_dir", lambda: None)
    app = FastAPI()

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    react_static.mount_react_static(app)
    client = TestClient(app)
    assert client.get("/health").status_code == 200
    for path in ("/app", "/app/", "/app/runs"):
        resp = client.get(path)
        assert resp.status_code == 503, path
        assert "web/dist/index.html" in resp.json()["detail"]


def test_built_dist_serves_index(monkeypatch, tmp_path) -> None:
    from docking_pro.api import react_static

    (tmp_path / "index.html").write_text("<!doctype html><title>Arene</title>", encoding="utf-8")
    monkeypatch.setattr(react_static, "react_dist_dir", lambda: tmp_path)
    app = FastAPI()
    react_static.mount_react_static(app)
    resp = TestClient(app).get("/app/")
    assert resp.status_code == 200
    assert "Arene" in resp.text


def test_missing_api_key_503_detail_on_health_and_app(monkeypatch) -> None:
    """The startup guard's 503 carries the reason the desktop/start.sh now show."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.setenv("DOCKING_PRO_UI", "react")
    monkeypatch.delenv("DOCKING_PRO_API_KEY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_SSO_ENABLED", raising=False)
    from docking_pro.api import server

    server._reset_job_runtime()
    client = TestClient(server.create_app())
    for path in ("/health", "/app/"):
        resp = client.get(path)
        assert resp.status_code == 503
        assert "DOCKING_PRO_API_KEY is not configured" in resp.json()["detail"]


# ---------------------------------------------------------------- /openapi.json ----
def test_built_dist_does_not_break_openapi_json(monkeypatch, tmp_path) -> None:
    """Tier test 2.25: ``/openapi.json`` answered 500 E9000 on every customer pack.

    ``react_static`` imports ``FileResponse`` inside ``mount_react_static()``, and the
    module uses ``from __future__ import annotations``, so the ``-> FileResponse``
    annotations on the nested SPA routes could not be resolved when FastAPI built the
    schema: "TypeAdapter[...ForwardRef('FileResponse')...] is not fully defined".
    The schema has to load whenever the built SPA is mounted, and the SPA shell is
    not part of the REST API, so it must not be listed in it.
    """
    from docking_pro.api import react_static

    (tmp_path / "index.html").write_text("<!doctype html><title>Arene</title>", encoding="utf-8")
    monkeypatch.setattr(react_static, "react_dist_dir", lambda: tmp_path)
    app = FastAPI()

    @app.get("/ping")
    def ping() -> dict[str, str]:  # control: a normal route stays in the schema
        return {"ok": "yes"}

    react_static.mount_react_static(app)
    client = TestClient(app, raise_server_exceptions=False)
    assert client.get("/app/").status_code == 200  # the SPA is still served
    resp = client.get("/openapi.json")
    assert resp.status_code == 200, resp.text[:300]
    paths = resp.json()["paths"]
    assert "/ping" in paths
    assert not [p for p in paths if p == "/app" or p.startswith("/app/")], sorted(paths)
