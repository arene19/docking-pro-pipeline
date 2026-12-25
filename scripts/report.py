#!/usr/bin/env python3
"""Read and answer customer problem reports.

This is the other half of the promise the shipping runbook makes: a customer
presses **Report this problem**, and answering it is one command here rather
than a hunt through a mailbox.

    python3 scripts/report.py list                      # what has come in
    python3 scripts/report.py list --code E3002         # just that failure
    python3 scripts/report.py list --group-by code      # what to fix next
    python3 scripts/report.py show AR-1042              # the whole report
    python3 scripts/report.py reply AR-1042 --fixed-in 1.0.6
    python3 scripts/report.py publish-fixes 1.0.6 E3002 E2104

``list`` and ``show`` read the reports bucket with your own AWS credentials.
``reply`` sends one email through SES to the address the customer left, and
refuses when they left none. ``publish-fixes`` writes the map the endpoint
reads, so the next person to hit a fixed code is told so by the app itself
instead of waiting for a human.

Environment:
  ARENE_REPORTS_BUCKET   the bucket (or pass --bucket)
  ARENE_REPLY_FROM       verified SES sender for ``reply``

Exit status: 0 fine, 1 nothing found or the action was refused, 2 usage error.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import textwrap
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator

FIXES_KEY = "index/fixes.json"


def _client(service: str):
    try:
        import boto3
    except ImportError:  # pragma: no cover - depends on the operator's machine
        sys.exit("boto3 is not installed here. pip install boto3")
    return boto3.client(service)


def _bucket(args: argparse.Namespace) -> str:
    name = args.bucket or os.environ.get("ARENE_REPORTS_BUCKET", "")
    if not name:
        sys.exit("No bucket. Pass --bucket or set ARENE_REPORTS_BUCKET.")
    return name


# --------------------------------------------------------------- reading


def iter_reports(bucket: str, since_days: int) -> Iterator[dict[str, Any]]:
    """Every report newer than ``since_days``, newest first.

    Walks the date prefixes backwards rather than listing the whole bucket, so
    this stays fast once there are years of reports in it.
    """
    s3 = _client("s3")
    today = datetime.now(timezone.utc).date()
    for offset in range(since_days + 1):
        day = today - timedelta(days=offset)
        prefix = f"{day:%Y/%m/%d}/"
        token = None
        while True:
            kwargs: dict[str, Any] = {"Bucket": bucket, "Prefix": prefix, "MaxKeys": 1000}
            if token:
                kwargs["ContinuationToken"] = token
            page = s3.list_objects_v2(**kwargs)
            for item in page.get("Contents", []):
                yield {"key": item["Key"], "size": item["Size"], "modified": item["LastModified"]}
            if not page.get("IsTruncated"):
                break
            token = page.get("NextContinuationToken")


def load_report(bucket: str, key: str) -> dict[str, Any]:
    s3 = _client("s3")
    raw = s3.get_object(Bucket=bucket, Key=key)["Body"].read()
    return json.loads(raw.decode("utf-8"))


def find_report(bucket: str, ticket: str, since_days: int = 400) -> dict[str, Any] | None:
    """One report by ticket. The ticket is in the key, so this is a scan of
    names, not of contents."""
    for item in iter_reports(bucket, since_days):
        if os.path.basename(item["key"]).startswith(f"{ticket}-"):
            record = load_report(bucket, item["key"])
            record["_key"] = item["key"]
            return record
    return None


# --------------------------------------------------------------- commands


def cmd_list(args: argparse.Namespace) -> int:
    bucket = _bucket(args)
    if args.group_by == "code":
        return _list_by_code(bucket, args)
    rows: list[tuple[str, str, str, str, str]] = []
    for item in iter_reports(bucket, args.days):
        name = os.path.basename(item["key"])
        match = re.match(r"(AR-[A-Z0-9]+)-([A-Za-z0-9]+)\.json$", name)
        if not match:
            continue
        ticket, code = match.group(1), match.group(2)
        if args.code and code != args.code:
            continue
        rows.append((ticket, code, f"{item['modified']:%Y-%m-%d %H:%M}", item["key"], ""))
        if len(rows) >= args.limit:
            break

    if not rows:
        print(f"No reports in the last {args.days} days" + (f" with code {args.code}." if args.code else "."))
        return 1

    # The detail worth paying a GET for: the version and whether they want an
    # answer. Without it, "list" cannot tell you which report to open first.
    if args.detail:
        for index, row in enumerate(rows):
            record = load_report(bucket, row[3])
            report = record.get("report", {})
            reply = "reply" if report.get("reply_to") else "-"
            rows[index] = (row[0], row[1], row[2], str(report.get("app_version") or "?"), reply)
    else:
        rows = [(r[0], r[1], r[2], "", "") for r in rows]

    width = max(len(r[0]) for r in rows)
    print(f"{'TICKET':<{width}}  {'CODE':<7}  {'RECEIVED':<16}  VERSION  WANTS")
    for ticket, code, when, version, reply in rows:
        print(f"{ticket:<{width}}  {code:<7}  {when:<16}  {version:<7}  {reply}")
    print(f"\n{len(rows)} report(s). python3 scripts/report.py show <ticket>")
    return 0


def _list_by_code(bucket: str, args: argparse.Namespace) -> int:
    """How many reports each code has, worst first.

    When several labs hit one code, that code is the next thing to fix
    whatever else is on the list — so this is the prioritisation, and it needs
    to be one command rather than a spreadsheet.
    """
    counts: dict[str, list[str]] = {}
    for item in iter_reports(bucket, args.days):
        match = re.match(r"(AR-[A-Z0-9]+)-([A-Za-z0-9]+)\.json$", os.path.basename(item["key"]))
        if match:
            counts.setdefault(match.group(2), []).append(match.group(1))
    if not counts:
        print(f"No reports in the last {args.days} days.")
        return 1
    print(f"{'CODE':<8}  {'N':>4}  TICKETS")
    for code, tickets in sorted(counts.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        shown = ", ".join(tickets[:6]) + (" …" if len(tickets) > 6 else "")
        print(f"{code:<8}  {len(tickets):>4}  {shown}")
    print(f"\n{sum(len(v) for v in counts.values())} report(s) across {len(counts)} code(s), "
          f"last {args.days} days.")
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    bucket = _bucket(args)
    record = find_report(bucket, args.ticket)
    if record is None:
        print(f"{args.ticket} is not in {bucket}.")
        return 1
    if args.json:
        print(json.dumps(record, indent=2, default=str))
        return 0

    report = record.get("report", {})
    facts = report.get("facts", {})
    machine = facts.get("machine", {})
    print(f"{record.get('ticket')}  {report.get('code') or 'no code'}  ref {report.get('ref') or '-'}")
    print(f"received  {record.get('received_at')}")
    print(f"version   {report.get('app_version')} ({report.get('channel')}), tier {report.get('tier')}")
    print(f"licence   {report.get('licence_fingerprint') or 'unlicensed'}")
    print(f"machine   {machine.get('os')}, {machine.get('cpus')} cpu, {machine.get('memory_gb')} GB, "
          f"{machine.get('data_free_gb')} GB free")
    wsl = facts.get("wsl", {})
    if wsl.get("is_wsl"):
        host = facts.get("host", {})
        print(f"wsl       kernel {wsl.get('kernel')}, windows {host.get('windows_build', '?')}")
    gpu = facts.get("gpu", {})
    print(f"gpu       cuda={gpu.get('wsl_libcuda')} nvidia={gpu.get('nvidia_dev')} GNINA_GPU={gpu.get('gnina_gpu_env')!r}")
    print(f"reply to  {report.get('reply_to') or '(they did not leave an address)'}")

    if report.get("user_text"):
        print("\nWhat they were doing:")
        print(textwrap.indent(textwrap.fill(report["user_text"], 90), "  "))

    tail = report.get("log_tail") or []
    if tail:
        shown = tail[-args.lines :]
        print(f"\nLog ({len(shown)} of {len(tail)} lines"
              + (", older lines were trimmed before sending" if report.get("log_truncated") else "")
              + "):")
        for line in shown:
            print(f"  {line}")

    if report.get("inputs_attached"):
        print("\nNote: they ticked 'attach my input files'.")
    print("\nNames like <ligand-1> are pseudonyms. The customer holds the key; ask them "
          "which compound <ligand-1> was if it matters.")
    return 0


def cmd_reply(args: argparse.Namespace) -> int:
    bucket = _bucket(args)
    record = find_report(bucket, args.ticket)
    if record is None:
        print(f"{args.ticket} is not in {bucket}.")
        return 1
    to = (record.get("report") or {}).get("reply_to") or ""
    if not to:
        print(f"{args.ticket} left no address, so there is nobody to answer. "
              f"The code was {(record.get('report') or {}).get('code')}; if this is fixed, "
              f"publish it instead:\n  python3 scripts/report.py publish-fixes <version> <code>")
        return 1

    sender = args.sender or os.environ.get("ARENE_REPLY_FROM", "")
    if not sender:
        sys.exit("No sender. Pass --sender or set ARENE_REPLY_FROM.")

    code = (record.get("report") or {}).get("code") or "the problem"
    if args.message:
        body = args.message
    elif args.fixed_in:
        body = (
            f"Thank you for the report.\n\n"
            f"{code} is fixed in version {args.fixed_in}. Open Arene Docking, go to "
            f"Settings and press Check for updates; if this PC has no internet access, "
            f"ask us for the offline update file and use Install update from file.\n\n"
            f"If it happens again after updating, reply to this email and we will look "
            f"again — your reference is {args.ticket}."
        )
    else:
        sys.exit("Nothing to say. Pass --fixed-in <version> or --message <text>.")

    subject = f"[{args.ticket}] {code}"
    print(f"To:      {to}\nFrom:    {sender}\nSubject: {subject}\n")
    print(textwrap.indent(body, "  "))
    if args.dry_run:
        print("\n--dry-run: nothing was sent.")
        return 0
    if input("\nSend this? [y/N] ").strip().lower() not in {"y", "yes"}:
        print("Nothing was sent.")
        return 1

    _client("ses").send_email(
        Source=sender,
        Destination={"ToAddresses": [to]},
        Message={"Subject": {"Data": subject}, "Body": {"Text": {"Data": body}}},
    )
    print(f"Sent to {to}.")
    return 0


def cmd_publish_fixes(args: argparse.Namespace) -> int:
    """Tell the endpoint which codes a release fixes.

    After this, the app tells the next person who hits one of these codes that
    it is already fixed, before they write anything. ``scripts/release.sh``
    (step 12) calls this with the manifest's ``fixes`` list, so it happens once
    per release rather than once per customer.
    """
    # Check the arguments before touching anything: this command writes the
    # map the endpoint answers from, and half-writing it is worse than not.
    bad = [c for c in args.codes if not re.fullmatch(r"[A-Za-z0-9]{1,10}", c)]
    if bad:
        sys.exit(f"Not error codes: {', '.join(bad)}")
    if not re.fullmatch(r"[0-9A-Za-z.\-+]{1,40}", args.version):
        sys.exit(f"Not a version: {args.version!r}")

    bucket = _bucket(args)
    s3 = _client("s3")
    try:
        raw = s3.get_object(Bucket=bucket, Key=FIXES_KEY)["Body"].read()
        mapping = json.loads(raw.decode("utf-8"))
        if not isinstance(mapping, dict):
            mapping = {}
    except Exception:
        mapping = {}

    for code in args.codes:
        mapping[code] = args.version
    s3.put_object(
        Bucket=bucket,
        Key=FIXES_KEY,
        Body=json.dumps(mapping, indent=2, sort_keys=True).encode("utf-8"),
        ContentType="application/json",
        ServerSideEncryption="AES256",
    )
    print(f"{len(args.codes)} code(s) now report as fixed in {args.version}: {', '.join(args.codes)}")
    print(f"The map holds {len(mapping)} code(s) in all.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read and answer customer problem reports.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent(__doc__ or "").split("Environment:")[0].strip(),
    )
    parser.add_argument("--bucket", default="", help="Reports bucket (or ARENE_REPORTS_BUCKET).")
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="What has come in.")
    p_list.add_argument("--days", type=int, default=14)
    p_list.add_argument("--code", default="", help="Only this error code.")
    p_list.add_argument("--limit", type=int, default=100)
    p_list.add_argument("--detail", action="store_true", help="Also read each report for its version.")
    p_list.add_argument(
        "--group-by",
        choices=["code"],
        default="",
        help="Count by error code, worst first — what to fix next.",
    )
    p_list.set_defaults(func=cmd_list)

    p_show = sub.add_parser("show", help="One report, readably.")
    p_show.add_argument("ticket")
    p_show.add_argument("--lines", type=int, default=60, help="How many log lines to print.")
    p_show.add_argument("--json", action="store_true", help="The stored record, verbatim.")
    p_show.set_defaults(func=cmd_show)

    p_reply = sub.add_parser("reply", help="Answer the customer by email.")
    p_reply.add_argument("ticket")
    p_reply.add_argument("--fixed-in", default="", help="Version that fixes it; writes the usual answer.")
    p_reply.add_argument("--message", default="", help="Your own text instead.")
    p_reply.add_argument("--sender", default="", help="Verified SES sender (or ARENE_REPLY_FROM).")
    p_reply.add_argument("--dry-run", action="store_true", help="Print it and stop.")
    p_reply.set_defaults(func=cmd_reply)

    p_fixes = sub.add_parser("publish-fixes", help="Tell the endpoint which codes a release fixes.")
    p_fixes.add_argument("version")
    p_fixes.add_argument("codes", nargs="+")
    p_fixes.set_defaults(func=cmd_publish_fixes)

    args = parser.parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    sys.exit(main())
