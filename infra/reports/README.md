# The report endpoint

Where **Report this problem** sends a report, and how you read and answer one.

Plan step 15 of `docs/INSTALL_ROUTE_B_PLAN.md`. The client side is step 14
(`src/docking_pro/api/report_routes.py`).

## What is here

| File | What it is |
|---|---|
| `template.yaml` | The whole stack: bucket, function, counter table, alarms |
| `handler.py` | The Lambda: validate, re-redact, ticket, store, notify |
| `redaction.py` | The second redaction pass, deliberately not a copy of the client's |
| `../../scripts/report.py` | Read and answer reports from your own machine |

## Deploying it

Once, into an account of its own. A bucket that a customer's PC can write to
indirectly has no business next to anything else we run.

```bash
sam deploy --guided --stack-name arene-reports \
  --parameter-overrides NotifyTo=support@example.com NotifyFrom=reports@example.com \
                        AlarmTo=oncall@example.com
```

Both notification addresses must be verified in SES in that account and
region, and the account must be out of the SES sandbox before it can email a
customer. Until then the stack works and reports land; only the emails do not.

The stack prints three outputs:

- `ReportUrl` — put it in `config/product.yaml` as `report_url`, which is what
  the app posts to.
- `BucketName` — `export ARENE_REPORTS_BUCKET=...` for `scripts/report.py`.
- `RetentionDays` — must match the number in `src/docking_pro/legal/privacy.md`.
  A test asserts they agree, so changing one fails the build until you change
  the other.

## Answering a report

```bash
export ARENE_REPORTS_BUCKET=arene-reports-xxxx
python3 scripts/report.py list                  # what has come in
python3 scripts/report.py show AR-1042          # the whole thing, readably
python3 scripts/report.py reply AR-1042 --fixed-in 1.0.6
```

`publish-fixes` is the one worth knowing about:

```bash
python3 scripts/report.py publish-fixes 1.0.6 E3002 E2104
```

After that, the **next** customer to hit `E3002` is told by their own app that
it is fixed in 1.0.6, before they write anything. `scripts/release.sh` (step
12) calls this with the manifest's `fixes` list, so it happens once per
release rather than once per customer.

## Why it is built this way

**No API Gateway.** One unauthenticated POST does not need a REST API in front
of it. A Function URL is the whole surface, which also means there is no
second place a misconfiguration could expose the bucket.

**Unauthenticated on purpose.** A report is most valuable exactly when the
install is too broken to authenticate. The protections are a size cap, a
concurrency cap and rate limits keyed on the licence fingerprint — not a
credential the customer would have to be well enough to send.

**The function cannot read the reports it writes.** `s3:PutObject` only, plus
`GetObject` confined to `index/`. A compromise of the endpoint does not become
a read of the archive. `scripts/report.py` reads with *your* credentials.

**Redaction runs again here, and it is not the client's code.** The client may
be an old version with weaker rules, or an edited one. Two passes written from
the same regexes fail the same way, so this one was written separately and is
stricter: it over-redacts, because nobody is reading this text to decide
whether to press Send. It is also blunter — no RDKit in a Lambda, so anything
SMILES-shaped goes, where the client can afford to ask.

**Nothing fails the customer.** A broken rate limiter takes the report. A
failed notification does not lose a stored one. The only 500 is a failed
write, because that is the only failure where we genuinely do not have it.

**Counters are hashed.** A rate-limit row is keyed on a hash of the licence
fingerprint, so the table does not become a list of which customers are having
trouble.

## What is not here yet

- **The app does not show the ticket.** The endpoint returns
  `{"accepted": true, "ticket": "AR-1042", "fixed_in": ...}` and the UI already
  has a place for both, but step 14's `send_report` reads only the HTTP status.
  Passing the body through is a few lines in `report_routes.py`, and it has to
  land after step 14 rather than beside it.
- **Nothing is deployed.** No AWS account has been touched. The stack has
  never been created, so none of this is verified against the real services —
  only against the template and fakes.
- **The attachment path.** `inputs_attached` is recorded, but a report that
  attaches input files still needs a presigned upload; the flag is what the
  endpoint will key that on.
