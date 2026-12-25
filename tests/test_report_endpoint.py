"""The report endpoint: what it refuses, what it destroys, what it keeps.

The endpoint exists because the client's redaction is a promise we make on a
machine we do not control, running a version we did not choose. So the first
group of tests is deliberately adversarial: they feed it reports that a *weak
or edited client* would have sent, and check that what reaches the bucket is
still clean.

No AWS is touched. The three clients are replaced by fakes, which is also how
the tests can assert what would have been written.
"""

from __future__ import annotations

import base64
import gzip
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

# The handler needs the Lambda's own dependency. Where it is absent the
# privacy tests still run: they live in tests/test_report_redaction.py.
pytest.importorskip("boto3", reason="the report endpoint's handler needs boto3")

INFRA = Path(__file__).resolve().parent.parent / "infra" / "reports"
sys.path.insert(0, str(INFRA))

import handler  # noqa: E402


# --------------------------------------------------------------- the fakes


class FakeS3:
    def __init__(self, objects: dict[str, bytes] | None = None):
        self.puts: list[dict] = []
        self.objects = objects or {}

    def put_object(self, **kwargs):
        self.puts.append(kwargs)
        self.objects[kwargs["Key"]] = kwargs["Body"]
        return {}

    def get_object(self, Bucket, Key):  # noqa: N803 - boto3's own spelling
        if Key not in self.objects:
            from botocore.exceptions import ClientError

            raise ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")

        class Body:
            def __init__(self, data):
                self._data = data

            def read(self):
                return self._data

        return {"Body": Body(self.objects[Key])}


class FakeDdb:
    def __init__(self):
        self.counters: dict[str, int] = {}

    def update_item(self, **kwargs):
        key = kwargs["Key"]["pk"]["S"]
        self.counters[key] = self.counters.get(key, 0) + 1
        return {"Attributes": {"n": {"N": str(self.counters[key])}}}


class FakeSes:
    def __init__(self):
        self.sent: list[dict] = []

    def send_email(self, **kwargs):
        self.sent.append(kwargs)
        return {}


@pytest.fixture
def aws(monkeypatch):
    s3, ddb, ses = FakeS3(), FakeDdb(), FakeSes()
    monkeypatch.setattr(handler, "_clients", lambda: (s3, ddb, ses))
    monkeypatch.setattr(handler, "BUCKET", "arene-reports-test")
    monkeypatch.setattr(handler, "TABLE", "arene-limits-test")
    monkeypatch.setattr(handler, "NOTIFY_TO", "support@example.com")
    monkeypatch.setattr(handler, "NOTIFY_FROM", "reports@example.com")
    return s3, ddb, ses


def event(body, method: str = "POST", ip: str = "198.51.100.7", b64: bool = False):
    if isinstance(body, (dict, list)):
        body = json.dumps(body)
    if isinstance(body, bytes) and not b64:
        body = body.decode("latin-1")
    return {
        "requestContext": {"http": {"method": method, "sourceIp": ip}},
        "headers": {"user-agent": "AreneDocking/1.0.5"},
        "body": base64.b64encode(body).decode() if b64 else body,
        "isBase64Encoded": b64,
    }


def good_report(**overrides):
    base = {
        "schema": "arene-report/1",
        "code": "E3002",
        "ref": "ABC-123",
        "app_version": "1.0.5",
        "channel": "stable",
        "tier": "pro",
        "licence_fingerprint": "a1b2c3d4e5f60718",
        "facts": {"machine": {"os": "Linux 6.6"}},
        "user_text": "it stopped",
        "reply_to": "chemist@lab.example",
        "log_tail": ["10:00:03 | ERROR | dock | E3002 ref ABC-123: no poses"],
        "inputs_attached": False,
        "created_at": "2026-12-25T10:00:00+00:00",
    }
    base.update(overrides)
    return base


def stored(s3: FakeS3) -> dict:
    assert s3.puts, "nothing was written"
    return json.loads(s3.puts[-1]["Body"].decode("utf-8"))["report"]


# ------------------------- what a weak or edited client fails to strip


def test_a_structure_from_an_old_client_does_not_reach_the_bucket(aws):
    s3, _, _ = aws
    handler.lambda_handler(event(good_report(user_text="it broke on CC(=O)Oc1ccccc1C(=O)O here")))
    assert "CC(=O)Oc1ccccc1C(=O)O" not in json.dumps(stored(s3))


def test_a_labelled_structure_in_a_log_line_does_not_reach_the_bucket(aws):
    s3, _, _ = aws
    handler.lambda_handler(
        event(good_report(log_tail=['10:00 | INFO | prep | smiles="CN1C=NC2=C1C(=O)N(C(=O)N2C)C"']))
    )
    assert "CN1C=NC2=C1C(=O)N" not in json.dumps(stored(s3))


def test_a_pasted_structure_file_is_removed_whole(aws):
    """Pasting half a PDB into "what were you doing" is the obvious move when
    the receptor is what broke."""
    s3, _, _ = aws
    pdb = "\n".join(
        [
            "ATOM      1  N   MET A   1      27.340  24.430   2.614",
            "ATOM      2  CA  MET A   1      26.266  25.413   2.842",
            "ATOM      3  C   MET A   1      26.913  26.639   3.531",
            "ATOM      4  O   MET A   1      27.886  26.463   4.263",
            "ATOM      5  CB  MET A   1      25.112  24.880   3.649",
            "ATOM      6  CG  MET A   1      25.353  24.860   5.134",
        ]
    )
    handler.lambda_handler(event(good_report(user_text=f"the receptor is\n{pdb}\nand it fails")))
    text = json.dumps(stored(s3))
    assert "27.340" not in text
    assert "ATOM" not in text


def test_a_field_name_we_never_want_loses_its_value_whatever_it_holds(aws):
    """An edited or future client could add one. The name is enough to refuse."""
    s3, _, _ = aws
    handler.lambda_handler(
        event(good_report(smiles="c1ccccc1", structure={"pdb": "ATOM..."}, license_key="ARENE-REAL-KEY"))
    )
    text = json.dumps(stored(s3))
    assert "c1ccccc1" not in text
    assert "ARENE-REAL-KEY" not in text


def test_credentials_user_names_and_addresses_are_stripped_again(aws):
    s3, _, _ = aws
    handler.lambda_handler(
        event(
            good_report(
                log_tail=[
                    "api_key=sk-live-9f8e7d6c5b4a3210",
                    r"opened C:\Users\jsmith\Desktop\run.log",
                    "callback from 10.1.2.3",
                    "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9",
                    "mailto someone@acme-therapeutics.com",
                ]
            )
        )
    )
    text = json.dumps(stored(s3))
    for secret in (
        "sk-live-9f8e7d6c5b4a3210",
        "jsmith",
        "10.1.2.3",
        "eyJhbGciOiJIUzI1NiJ9",
        "someone@acme-therapeutics.com",
    ):
        assert secret not in text, f"{secret} survived the second pass"


def test_the_reply_address_survives_because_we_need_it(aws):
    """Redaction that eats the address makes answering impossible.

    ``reply_to`` is the one address a report is *for*, so the rule that turns
    every email into <email> must not reach it.
    """
    s3, _, _ = aws
    handler.lambda_handler(event(good_report()))
    assert stored(s3)["reply_to"] == "chemist@lab.example"


@pytest.mark.parametrize(
    "value",
    [
        "not an address",
        "two@addresses.test, other@addresses.test",
        "chemist@lab.example\nBcc: everyone@lab.example",
        "a" * 300 + "@lab.example",
    ],
)
def test_only_one_well_formed_address_is_kept_as_the_reply_address(aws, value):
    """The exception for reply_to is a hole in the redaction; keep it narrow.

    Anything that is not exactly one address — a header injection attempt, a
    list, a sentence — becomes nothing rather than being passed through.
    """
    s3, _, _ = aws
    handler.lambda_handler(event(good_report(reply_to=value)))
    assert stored(s3)["reply_to"] == ""


def test_the_code_the_ref_and_the_version_survive(aws):
    s3, _, _ = aws
    handler.lambda_handler(event(good_report()))
    report = stored(s3)
    assert report["code"] == "E3002"
    assert report["ref"] == "ABC-123"
    assert report["app_version"] == "1.0.5"
    assert "E3002 ref ABC-123" in report["log_tail"][0]


def test_ordinary_log_lines_are_not_mangled(aws):
    s3, _, _ = aws
    line = "10:00:04 | INFO | dock | finished 20 poses in 41.2 s"
    handler.lambda_handler(event(good_report(log_tail=[line])))
    assert stored(s3)["log_tail"][0] == line


# ------------------------------------------------------------ what it refuses


def test_only_post(aws):
    assert handler.lambda_handler(event(good_report(), method="GET"))["statusCode"] == 405


@pytest.mark.parametrize(
    "report,reason",
    [
        ({"schema": "something-else/9"}, "schema"),
        (good_report(licence_fingerprint="not-a-fingerprint"), "fingerprint"),
        (good_report(code="E3002; DROP TABLE"), "code"),
    ],
)
def test_a_report_that_is_not_ours_is_refused(aws, report, reason):
    s3, _, _ = aws
    answer = handler.lambda_handler(event(report))
    assert answer["statusCode"] == 400
    assert reason in json.loads(answer["body"])["reason"]
    assert not s3.puts, "a refused report was stored anyway"


def test_a_body_that_is_not_json_is_refused_without_a_stack_trace(aws):
    answer = handler.lambda_handler(event("{not json"))
    assert answer["statusCode"] == 400
    assert "valid JSON" in json.loads(answer["body"])["reason"]


def test_an_oversized_body_is_refused_before_it_is_parsed(aws):
    s3, _, _ = aws
    answer = handler.lambda_handler(event("x" * (handler.MAX_BODY_BYTES + 1)))
    assert answer["statusCode"] == 400
    assert "larger than" in json.loads(answer["body"])["reason"]
    assert not s3.puts


def test_a_gzip_bomb_is_refused_on_its_decompressed_size(aws):
    """A 5 MB cap on compressed bytes is not a cap at all."""
    s3, _, _ = aws
    bomb = gzip.compress(b"a" * (handler.MAX_BODY_BYTES + 1000))
    assert len(bomb) < handler.MAX_BODY_BYTES
    answer = handler.lambda_handler(event(bomb, b64=True))
    assert answer["statusCode"] == 400
    assert "too large" in json.loads(answer["body"])["reason"]
    assert not s3.puts


# -------------------------------------------------------------- rate limits


def test_a_licence_filing_a_normal_number_of_reports_is_not_limited(aws):
    for _ in range(handler.LIMIT_PER_FINGERPRINT_HOUR):
        answer = handler.lambda_handler(event(good_report()))
        assert answer["statusCode"] == 200


def test_a_licence_in_a_loop_is_limited_and_told_to_save_the_file(aws):
    s3, _, _ = aws
    for _ in range(handler.LIMIT_PER_FINGERPRINT_HOUR + 1):
        handler.lambda_handler(event(good_report()))
    answer = handler.lambda_handler(event(good_report()))
    assert answer["statusCode"] == 429
    assert "Save the report to a file" in json.loads(answer["body"])["reason"]
    assert len(s3.puts) <= handler.LIMIT_PER_FINGERPRINT_HOUR + 1


def test_one_noisy_customer_does_not_limit_another(aws):
    for _ in range(handler.LIMIT_PER_FINGERPRINT_HOUR + 2):
        handler.lambda_handler(event(good_report(licence_fingerprint="1111111111111111")))
    answer = handler.lambda_handler(
        event(good_report(licence_fingerprint="2222222222222222"), ip="203.0.113.9")
    )
    assert answer["statusCode"] == 200


def test_the_counter_name_does_not_contain_the_licence_it_counts(aws):
    _, ddb, _ = aws
    handler.lambda_handler(event(good_report()))
    assert ddb.counters
    for key in ddb.counters:
        assert "a1b2c3d4e5f60718" not in key


def test_a_broken_limiter_takes_the_report_rather_than_losing_it(aws, monkeypatch):
    s3, _, _ = aws

    def broken(**_kwargs):
        from botocore.exceptions import ClientError

        raise ClientError({"Error": {"Code": "ResourceNotFoundException"}}, "UpdateItem")

    monkeypatch.setattr(handler._clients()[1], "update_item", broken)
    answer = handler.lambda_handler(event(good_report()))
    assert answer["statusCode"] == 200
    assert s3.puts


# ------------------------------------------------------- tickets and storage


def test_every_report_gets_its_own_ticket(aws):
    tickets = {json.loads(handler.lambda_handler(event(good_report()))["body"])["ticket"] for _ in range(5)}
    assert len(tickets) == 5
    assert all(t.startswith("AR-") for t in tickets)


def test_the_key_carries_the_date_the_ticket_and_the_code(aws):
    s3, _, _ = aws
    handler.lambda_handler(event(good_report()))
    key = s3.puts[-1]["Key"]
    assert key.endswith("-E3002.json")
    assert datetime.now(timezone.utc).strftime("%Y/%m/%d") in key


def test_a_report_with_no_code_still_gets_a_usable_key(aws):
    s3, _, _ = aws
    handler.lambda_handler(event(good_report(code="")))
    assert s3.puts[-1]["Key"].endswith("-none.json")


def test_what_is_written_is_encrypted_and_carries_its_metadata(aws):
    s3, _, _ = aws
    handler.lambda_handler(event(good_report()))
    put = s3.puts[-1]
    assert put["ServerSideEncryption"] == "AES256"
    record = json.loads(put["Body"].decode("utf-8"))
    assert record["ticket"].startswith("AR-")
    assert record["meta"]["schema"] == "arene-report/1"


def test_the_source_address_is_stored_only_as_a_hash(aws):
    s3, _, _ = aws
    handler.lambda_handler(event(good_report(), ip="198.51.100.7"))
    body = s3.puts[-1]["Body"].decode("utf-8")
    assert "198.51.100.7" not in body
    assert json.loads(body)["meta"]["source_ip_hash"]


# ------------------------------------------------------- notice and answer


def test_the_notice_names_the_ticket_and_the_code_but_not_their_words(aws):
    _, _, ses = aws
    handler.lambda_handler(event(good_report(user_text="our lead series keeps crashing it")))
    assert len(ses.sent) == 1
    whole = json.dumps(ses.sent[0])
    assert "E3002" in whole
    assert "our lead series" not in whole


def test_a_failed_notice_does_not_lose_a_stored_report(aws, monkeypatch):
    s3, _, ses = aws

    def broken(**_kwargs):
        from botocore.exceptions import ClientError

        raise ClientError({"Error": {"Code": "MessageRejected"}}, "SendEmail")

    monkeypatch.setattr(ses, "send_email", broken)
    answer = handler.lambda_handler(event(good_report()))
    assert answer["statusCode"] == 200
    assert s3.puts


def test_a_fixed_code_is_answered_with_the_version_that_fixes_it(aws):
    s3, _, _ = aws
    s3.objects["index/fixes.json"] = json.dumps({"E3002": "1.0.6"}).encode()
    body = json.loads(handler.lambda_handler(event(good_report()))["body"])
    assert body["fixed_in"] == "1.0.6"


def test_an_unfixed_code_says_nothing_rather_than_guessing(aws):
    s3, _, _ = aws
    s3.objects["index/fixes.json"] = json.dumps({"E2104": "1.0.6"}).encode()
    body = json.loads(handler.lambda_handler(event(good_report()))["body"])
    assert body["fixed_in"] is None


def test_a_missing_fixes_map_is_not_an_error(aws):
    body = json.loads(handler.lambda_handler(event(good_report()))["body"])
    assert body["accepted"] is True
    assert body["fixed_in"] is None
