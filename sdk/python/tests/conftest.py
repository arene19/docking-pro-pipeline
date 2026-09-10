from __future__ import annotations

import pytest
import requests_mock as requests_mock_lib

import arene

BASE_URL = "http://testserver"


@pytest.fixture
def mock_api():
    """A ``requests_mock.Mocker`` pre-registered for ``BASE_URL``.

    Individual tests register the specific routes/status codes they need on
    top of this. No live server, no Docker, no real network is involved —
    ``requests_mock`` patches the ``requests`` transport adapter directly.
    """
    with requests_mock_lib.Mocker() as mocker:
        yield mocker


@pytest.fixture
def client(mock_api):
    with arene.Client(BASE_URL, api_key="secret-key", timeout=5) as c:
        yield c
