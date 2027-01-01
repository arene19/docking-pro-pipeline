"""KNOWN-PROBLEMS #75: the report Lambda must not inflate a gzip body past its cap."""

from __future__ import annotations

import base64
import gzip
import importlib.util
import json
import sys
import types
from pathlib import Path

HANDLER = Path(__file__).resolve().parents[1] / "infra" / "reports" / "handler.py"


def _load(monkeypatch):
    # The Lambda's AWS dependencies are not installed here and are not exercised.
    boto3 = types.ModuleType("boto3")
    botocore = types.ModuleType("botocore")
    exceptions = types.ModuleType("botocore.exceptions")
    exceptions.ClientError = type("ClientError", (Exception,), {})
    botocore.exceptions = exceptions
    monkeypatch.setitem(sys.modules, "boto3", boto3)
    monkeypatch.setitem(sys.modules, "botocore", botocore)
    monkeypatch.setitem(sys.modules, "botocore.exceptions", exceptions)
    monkeypatch.syspath_prepend(str(HANDLER.parent))
    spec = importlib.util.spec_from_file_location("report_lambda_handler", HANDLER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _event(raw: bytes) -> dict:
    return {"isBase64Encoded": True, "body": base64.b64encode(raw).decode()}


def test_a_small_gzip_report_is_accepted(monkeypatch) -> None:
    handler = _load(monkeypatch)
    parsed, err = handler._event_body(_event(gzip.compress(json.dumps({"a": 1}).encode())))
    assert (parsed, err) == ({"a": 1}, "")


def test_a_gzip_bomb_is_refused_without_inflating_it(monkeypatch) -> None:
    handler = _load(monkeypatch)
    bomb = gzip.compress(b"0" * (handler.MAX_BODY_BYTES * 8))
    assert len(bomb) < handler.MAX_BODY_BYTES

    def unbounded(_data):
        raise AssertionError("gzip.decompress inflates the whole stream before any size check")

    monkeypatch.setattr(gzip, "decompress", unbounded)
    parsed, err = handler._event_body(_event(bomb))
    assert parsed is None and "too large once decompressed" in err
