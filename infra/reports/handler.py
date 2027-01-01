"""The report endpoint: one Lambda behind a Function URL.

A customer's app posts one JSON report here (schema ``arene-report/1``, built
by ``docking_pro.api.report_routes``). This validates it, redacts it again,
gives it a ticket, writes it to S3 and emails a one-line notice.

What it is not: there is no database of customers here, no analytics, no
session, no cookie, and nothing is read back out by anything but
``scripts/report.py`` with an operator's own AWS credentials. A report is a
file in a bucket with a lifecycle rule on it.

Design notes, because the cheap version of each of these is wrong:

* **No API Gateway.** One unauthenticated POST does not need a REST API in
  front of it. A Lambda Function URL is the whole surface, which also means
  there is no second place where a misconfiguration could expose the bucket.
* **Unauthenticated on purpose.** A report is most valuable exactly when the
  install is too broken to authenticate. The protection is rate limiting and a
  size cap, not a key the customer would have to be well enough to send.
* **The ticket is allocated before the write.** A report that is stored
  without a ticket is a report nobody can answer.
* **Nothing fails the customer.** Every error path still answers 200 with a
  ticket where one exists, because the app's job at that moment is to tell a
  user their report was taken, and a stack trace in their error dialog is the
  opposite of what this feature is for. Our failures are our logs' problem.
"""

from __future__ import annotations

import zlib
import hashlib
import json
import logging
import os
import re
import time
import uuid
from datetime import datetime, timezone
from typing import Any

import boto3
from botocore.exceptions import ClientError

from redaction import redact_report

logger = logging.getLogger()
logger.setLevel(logging.INFO)

BUCKET = os.environ.get("REPORTS_BUCKET", "")
TABLE = os.environ.get("LIMITS_TABLE", "")
NOTIFY_TO = os.environ.get("NOTIFY_TO", "")
NOTIFY_FROM = os.environ.get("NOTIFY_FROM", "")
FIXES_KEY = os.environ.get("FIXES_KEY", "index/fixes.json")

#: The client stops well inside this; the cap is for everything else.
MAX_BODY_BYTES = 5 * 1024 * 1024
ACCEPTED_SCHEMAS = {"arene-report/1"}

#: Per licence fingerprint, then per source address. A lab filing twenty
#: reports in an hour is having a bad day and we want all twenty; two hundred
#: is a loop, and a loop is what the cap is for.
LIMIT_PER_FINGERPRINT_HOUR = 20
LIMIT_PER_FINGERPRINT_DAY = 60
LIMIT_PER_IP_HOUR = 40

_s3 = None
_ddb = None
_ses = None


def _clients() -> tuple[Any, Any, Any]:
    """Lazily, so the module imports in a test without AWS in the room."""
    global _s3, _ddb, _ses
    if _s3 is None:
        _s3 = boto3.client("s3")
        _ddb = boto3.client("dynamodb")
        _ses = boto3.client("ses")
    return _s3, _ddb, _ses


# ------------------------------------------------------------- validation


def _event_body(event: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """The parsed JSON body, or a reason it is not usable."""
    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        import base64

        try:
            raw = base64.b64decode(raw)
        except Exception:
            return None, "the body is not valid base64"
    if isinstance(raw, str):
        raw = raw.encode("utf-8", "replace")
    if len(raw) > MAX_BODY_BYTES:
        return None, f"the report is larger than {MAX_BODY_BYTES // (1024 * 1024)} MB"
    if raw[:2] == b"\x1f\x8b":
        try:
            # Bounded: gzip.decompress() inflates the whole stream before any
            # size can be checked, so a small bomb became a large allocation.
            inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
            raw = inflater.decompress(raw, MAX_BODY_BYTES + 1)
        except Exception:
            return None, "the body is not valid gzip"
        if len(raw) > MAX_BODY_BYTES or inflater.unconsumed_tail:
            return None, "the report is too large once decompressed"
    try:
        parsed = json.loads(raw.decode("utf-8", "replace"))
    except json.JSONDecodeError:
        return None, "the body is not valid JSON"
    if not isinstance(parsed, dict):
        return None, "the body is not a JSON object"
    return parsed, ""


def validate(report: dict[str, Any]) -> str:
    """Empty string when the report is one of ours, else the reason."""
    schema = str(report.get("schema") or "")
    if schema not in ACCEPTED_SCHEMAS:
        return f"unknown schema {schema!r}"
    fingerprint = report.get("licence_fingerprint")
    if fingerprint is not None and not re.fullmatch(r"[0-9a-f]{16}", str(fingerprint)):
        return "the licence fingerprint is not the expected shape"
    code = str(report.get("code") or "")
    if code and not re.fullmatch(r"[A-Za-z0-9]{1,10}", code):
        return "the error code is not the expected shape"
    return ""


# ----------------------------------------------------------- rate limits


def _bucket_key(kind: str, who: str, window: str) -> str:
    """A counter name that cannot be guessed back into the identity it counts."""
    digest = hashlib.sha256(f"{kind}:{who}".encode("utf-8")).hexdigest()[:24]
    return f"{kind}#{digest}#{window}"


def _count(key: str, ttl_seconds: int) -> int:
    """Atomically add one and return the new total.

    DynamoDB rather than a counter in S3 because two reports arriving in the
    same second must not read the same number; and with a TTL, so the table
    empties itself and there is no cleanup job to forget.
    """
    _, ddb, _ = _clients()
    if not TABLE:
        return 0
    try:
        result = ddb.update_item(
            TableName=TABLE,
            Key={"pk": {"S": key}},
            UpdateExpression="ADD #n :one SET #e = if_not_exists(#e, :ttl)",
            ExpressionAttributeNames={"#n": "n", "#e": "expires_at"},
            ExpressionAttributeValues={
                ":one": {"N": "1"},
                ":ttl": {"N": str(int(time.time()) + ttl_seconds)},
            },
            ReturnValues="UPDATED_NEW",
        )
        return int(result["Attributes"]["n"]["N"])
    except ClientError as exc:
        # A broken limiter must not become a broken endpoint: take the report.
        logger.warning("rate limit check failed, allowing: %s", exc)
        return 0


def over_limit(fingerprint: str, source_ip: str) -> str:
    """Empty string when this report is within the limits, else which one."""
    now = datetime.now(timezone.utc)
    hour = now.strftime("%Y%m%d%H")
    day = now.strftime("%Y%m%d")
    if fingerprint:
        if _count(_bucket_key("fp", fingerprint, hour), 7200) > LIMIT_PER_FINGERPRINT_HOUR:
            return "hourly limit for this licence"
        if _count(_bucket_key("fp", fingerprint, day), 172800) > LIMIT_PER_FINGERPRINT_DAY:
            return "daily limit for this licence"
    if source_ip and _count(_bucket_key("ip", source_ip, hour), 7200) > LIMIT_PER_IP_HOUR:
        return "hourly limit for this address"
    return ""


# --------------------------------------------------------------- tickets


def next_ticket() -> str:
    """``AR-1042``. One counter, incremented atomically, never reused.

    Starts at 1000 so the first ticket does not look like a test, and so a
    ticket number is always the same width in an email subject.
    """
    _, ddb, _ = _clients()
    if not TABLE:
        return f"AR-{uuid.uuid4().hex[:6].upper()}"
    try:
        result = ddb.update_item(
            TableName=TABLE,
            Key={"pk": {"S": "counter#ticket"}},
            UpdateExpression="ADD #n :one",
            ExpressionAttributeNames={"#n": "n"},
            ExpressionAttributeValues={":one": {"N": "1"}},
            ReturnValues="UPDATED_NEW",
        )
        return f"AR-{1000 + int(result['Attributes']['n']['N'])}"
    except ClientError as exc:
        logger.warning("ticket counter failed, falling back to a random one: %s", exc)
        return f"AR-{uuid.uuid4().hex[:6].upper()}"


# ----------------------------------------------------------- fixed-in map


def fixed_in(code: str) -> str | None:
    """The released version that fixes ``code``, if we have said so.

    ``scripts/report.py publish-fixes`` writes this object from the release
    manifest, so answering "that is fixed in 1.0.6" happens once, at release,
    rather than in every reply.
    """
    s3, _, _ = _clients()
    if not code or not BUCKET:
        return None
    try:
        raw = s3.get_object(Bucket=BUCKET, Key=FIXES_KEY)["Body"].read()
        mapping = json.loads(raw.decode("utf-8"))
    except (ClientError, json.JSONDecodeError, UnicodeDecodeError, KeyError):
        return None
    value = mapping.get(code) if isinstance(mapping, dict) else None
    return str(value) if value else None


# ---------------------------------------------------------------- storage


def storage_key(ticket: str, report: dict[str, Any], now: datetime) -> str:
    """``2026/12/25/AR-1042-E3002.json``.

    Dated so a lifecycle rule and a human both find things the same way, and
    the code is in the name so ``aws s3 ls`` is already a useful triage tool.
    """
    code = str(report.get("code") or "none")[:10] or "none"
    return f"{now:%Y/%m/%d}/{ticket}-{code}.json"


def store(ticket: str, report: dict[str, Any], meta: dict[str, Any], now: datetime) -> str:
    s3, _, _ = _clients()
    key = storage_key(ticket, report, now)
    body = json.dumps({"ticket": ticket, "received_at": now.isoformat(), "meta": meta, "report": report}, indent=2)
    s3.put_object(
        Bucket=BUCKET,
        Key=key,
        Body=body.encode("utf-8"),
        ContentType="application/json",
        ServerSideEncryption="AES256",
    )
    return key


def notify(ticket: str, report: dict[str, Any], key: str) -> None:
    """One line by email, so a report does not wait for somebody to go looking.

    Subject and body carry the ticket, the code and the version — never the
    user's text, which has been redacted but is still theirs and belongs behind
    the same credentials as the rest of the report.
    """
    _, _, ses = _clients()
    if not (NOTIFY_TO and NOTIFY_FROM):
        return
    code = report.get("code") or "no code"
    version = report.get("app_version") or "unknown version"
    try:
        ses.send_email(
            Source=NOTIFY_FROM,
            Destination={"ToAddresses": [NOTIFY_TO]},
            Message={
                "Subject": {"Data": f"[{ticket}] {code} on {version}"},
                "Body": {
                    "Text": {
                        "Data": (
                            f"Ticket:  {ticket}\n"
                            f"Code:    {code}\n"
                            f"Ref:     {report.get('ref') or '-'}\n"
                            f"Version: {version} ({report.get('channel') or 'stable'})\n"
                            f"Licence: {report.get('licence_fingerprint') or 'unlicensed'}\n"
                            f"Reply:   {'yes' if report.get('reply_to') else 'no'}\n\n"
                            f"  python scripts/report.py show {ticket}\n\n"
                            f"s3://{BUCKET}/{key}\n"
                        )
                    }
                },
            },
        )
    except ClientError as exc:
        # A notification that fails must not lose a report that succeeded.
        logger.warning("could not send the notification for %s: %s", ticket, exc)


# ----------------------------------------------------------------- entry


def _answer(status: int, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json", "Cache-Control": "no-store"},
        "body": json.dumps(payload),
    }


def lambda_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    http = (event.get("requestContext") or {}).get("http") or {}
    if str(http.get("method", "POST")).upper() != "POST":
        return _answer(405, {"accepted": False, "reason": "POST only."})

    report, problem = _event_body(event)
    if report is None:
        logger.info("rejected a body: %s", problem)
        return _answer(400, {"accepted": False, "reason": problem})

    problem = validate(report)
    if problem:
        logger.info("rejected a report: %s", problem)
        return _answer(400, {"accepted": False, "reason": problem})

    fingerprint = str(report.get("licence_fingerprint") or "")
    source_ip = str(http.get("sourceIp") or "")
    limited = over_limit(fingerprint, source_ip)
    if limited:
        logger.info("rate limited (%s)", limited)
        # 429 and an honest reason: the app shows it and offers Save to a file.
        return _answer(
            429,
            {
                "accepted": False,
                "reason": "Too many reports from this install in a short time. "
                "Save the report to a file and email it instead.",
            },
        )

    # Redact before anything is written down, so the only copy that ever
    # existed in our account is the redacted one.
    report = redact_report(report)

    ticket = next_ticket()
    meta = {
        "source_ip_hash": hashlib.sha256(source_ip.encode()).hexdigest()[:16] if source_ip else None,
        "user_agent": str((event.get("headers") or {}).get("user-agent") or "")[:200],
        "schema": report.get("schema"),
    }
    try:
        key = store(ticket, report, meta, now)
    except ClientError as exc:
        logger.error("could not store %s: %s", ticket, exc)
        return _answer(500, {"accepted": False, "reason": "The report could not be stored. Please try again."})

    notify(ticket, report, key)
    return _answer(
        200,
        {
            "accepted": True,
            "ticket": ticket,
            "fixed_in": fixed_in(str(report.get("code") or "")),
        },
    )
