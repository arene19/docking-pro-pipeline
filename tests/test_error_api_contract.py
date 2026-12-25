"""What a coded error looks like coming out of the API, and what it must not carry.

Two things are being held here. One: an ``AreneError`` raised anywhere in a
request becomes a body the React client can render, with the code and the ref
the user will quote. Two: an unexpected exception becomes ``E9000`` with a ref
rather than a bare traceback, and in neither case does the response carry the
detail we wrote for ourselves — which may name a path, a target or a compound.
"""

from __future__ import annotations

import logging
import re

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from docking_pro.errors import UNEXPECTED_CODE, AreneError, all_codes, log_error

logger = logging.getLogger("test_error_api_contract")


def _app() -> FastAPI:
    """The same two handlers server.py registers, on a throwaway app.

    Registering them here rather than importing the real app keeps this test a
    test of the contract: it fails when the shape changes, not when an unrelated
    route does.
    """
    app = FastAPI()

    @app.exception_handler(AreneError)
    async def arene_error_handler(_request, exc: AreneError):
        log_error(logger, exc)
        return JSONResponse(status_code=exc.status_code, content=exc.to_payload())

    @app.exception_handler(Exception)
    async def unexpected_error_handler(_request, exc: Exception):
        wrapped = log_error(logger, exc)
        return JSONResponse(status_code=wrapped.status_code, content=wrapped.to_payload())

    @app.get("/coded")
    def coded():
        raise AreneError("E3002", detail="no poses in /data/acme/secret_target box")

    @app.get("/boom")
    def boom():
        raise RuntimeError("an unexpected thing involving secret_target")

    return app


@pytest.fixture
def client():
    return TestClient(_app(), raise_server_exceptions=False)


def test_a_coded_error_answers_with_its_own_status_and_body(client):
    res = client.get("/coded")
    assert res.status_code == all_codes()["E3002"]["status"]
    body = res.json()
    assert body["code"] == "E3002"
    assert body["title"] == all_codes()["E3002"]["title"]
    assert body["hint"] == all_codes()["E3002"]["hint"]
    assert re.fullmatch(r"[23456789A-HJKMNP-Z]{3}-[23456789A-HJKMNP-Z]{3}", body["ref"])


def test_the_response_never_carries_the_detail_we_wrote_for_ourselves(client):
    """The detail can name a target or a path; the ref is how we get it instead."""
    assert "secret_target" not in client.get("/coded").text
    assert "detail" not in client.get("/coded").json()


def test_an_unexpected_exception_becomes_e9000_not_a_traceback(client):
    res = client.get("/boom")
    body = res.json()
    assert body["code"] == UNEXPECTED_CODE
    assert body["ref"]
    assert "RuntimeError" not in res.text
    assert "secret_target" not in res.text
    assert "Traceback" not in res.text


def test_the_ref_in_the_response_is_the_ref_in_the_log(client, caplog):
    """This is the whole mechanism: the user quotes the ref, the log has it."""
    with caplog.at_level(logging.ERROR, logger="test_error_api_contract"):
        body = client.get("/coded").json()
    assert body["ref"] in caplog.text
    assert "E3002" in caplog.text
    # The detail belongs in the log even though it is withheld from the response.
    assert "secret_target" in caplog.text


def test_each_request_gets_its_own_ref(client):
    refs = {client.get("/coded").json()["ref"] for _ in range(5)}
    assert len(refs) == 5
