# Decision brief: where updates are hosted, and the AWS accounts behind it

Written 2026-12-25. Two decisions that have become one, because they buy the same
set-up and the same domain.

**What is blocked:** decision 4 blocks `release.sh` (plan step 12). The reports account
blocks *deploying* step 15 — [PR #75](https://github.com/arene19/docking-pro-pipeline/pull/75)
is written and tested but has never met a real AWS service.

**What I need from you is at the bottom.** Four answers, and nothing else.

---

## 1. Where updates are hosted

### Recommendation: S3 behind CloudFront, on a domain of ours

`updates.<your-domain>`, one TLS certificate, one name for a lab's IT to allowlist.

| | S3 + CloudFront **(recommended)** | GitHub Releases | A commercial artifact host |
|---|---|---|---|
| Customer needs an account | no | no — but only from a **public** repo, so releases need a public releases-only repository | no |
| Domain IT must allowlist | one, ours | `github.com` **and** `objects.githubusercontent.com` | theirs |
| Pulling a bad release | rewrite `latest.json`, invalidate; seconds, and no client breaks mid-download | delete the asset, which breaks clients mid-download | varies |
| Channels (stable/beta) | prefixes, trivial | the pre-release flag, which is one bit | usually fine |
| `.areneupdate` offline file | an object like any other | an asset like any other | fine |
| Running cost at our scale |single-digit dollars a month | free | a bill and a vendor |
| Set-up | one CloudFormation stack, already the same shape as step 15's | none | an account and an integration |

**Why not GitHub Releases, which is free and already there.** Two reasons that matter in
pharma and nowhere else. First, the download actually comes from
`objects.githubusercontent.com`, and a lab that allowlists `github.com` still fails —
I would be debugging that over email with somebody's IT department, repeatedly. Second,
there is no way to *stop offering* a bad build except deleting the asset, which is also
the thing every client currently downloading it is reading from. With our own origin,
pulling a release is a rewrite of one small file.

**Why not a commercial host.** We sign and verify the payloads ourselves, so it would be
buying delivery we can already do for pennies, plus a third party in the trust path and
another domain for IT.

### The shape that makes rollback cheap

- **Payloads are immutable.** `stable/1.0.6/arene-docking-1.0.6-full.areneupdate`, cached
  for a year. A released file is never overwritten or deleted while clients may be
  reading it.
- **`latest.json` is the only mutable object**, cached ~5 minutes. Pulling a bad release
  = point it back at the previous version + one invalidation. The bad payload stays where
  it is, unreferenced, and anybody mid-download finishes cleanly.
- The bucket is **not public**; CloudFront reaches it through Origin Access Control.
- Per-channel prefixes, so promoting beta → stable is a copy of one manifest.

### The objection worth answering before a lab raises it

> "We do not allow software to phone out to a vendor's CDN."

They do not have to. `update_manifest_url` is per-install configuration, so a locked-down
site can mirror `latest.json` and the payloads internally and point their installs at
their own server; signature verification is unchanged, because the key is in the app, not
in the host. A mirroring site also sets `update_follow_manifest_url: false`, because our
manifest names our address and a byte-for-byte mirror of it would otherwise send their
installs straight back out to us. Enterprise can also pin updates off entirely (decision 5, already taken).
**Worth putting in the IT letter in §6 of the runbook** — it turns the hardest objection
into a configuration line.

### The manifest URL, and how hard it really is to change

*Correction to the first version of this brief, which said the manifest URL can never be
changed.* It can: `update_manifest_url` is configuration, and an update can rewrite
configuration. What is true is narrower — **the switchover only works while the old host
still answers.** Ship one update that repoints the URL, leave the old host up for the
long tail, and chase whatever has not checked in. An install that never takes that update
before the old host dies is reachable only by emailing the customer and talking them
through a file.

So moving hosts later is possible, and its cost is "one update plus a tail of stragglers
to chase" — which is cheap with five customers and miserable with fifty. That is the
real shape of this decision, and it is why it is about customer count more than about
time (see the comparison below).

Two consequences stand regardless:

- **Do not ship a customer install pointed at a CloudFront default domain**
  (`d111111abcdef8.cloudfront.net`). It is fine for testing and for your own machines,
  and it is tempting because it exists the moment the stack does — but if it ever becomes
  the address in a shipped install, it is the address forever.
- **The domain has to exist before the first paying install**, not before the first
  release. So this decision and the domain in question 4 are the same decision in
  practice: say yes to this and buying the domain becomes the next thing on the list,
  ahead of step 12.

If you would rather not pick a domain yet, the honest sequencing is: build `release.sh`
against the CloudFront default domain, ship nothing to a customer until the domain is in
place, and treat `updates.<domain>` as a blocker on the *first customer*, not on the
release tooling. That keeps step 12 moving without painting anything into a corner.

### Which is better, by customer count

| | **Few customers (1–5)** | **Many customers (20+)** |
|---|---|---|
| **Now** | GitHub Releases is genuinely fine — no account, no domain, no cost, and if a lab's proxy blocks the download you know them by name and can email the file. S3 + CloudFront costs an afternoon and a domain. | S3 + CloudFront. Every new lab's IT is a fresh allowlist conversation, and with GitHub it is two hostnames instead of one, every time. |
| **Later** | Either. Migrating while you are still small is one update and a handful of phone calls. | S3 + CloudFront — and arriving there late is the expensive route, because the tail of installs you must chase is the tail you spent years building. |

**So the honest answer:** GitHub Releases is not wrong today, and it is wrong at scale.
The cost of starting on our own origin is an afternoon; the cost of moving to it once
there are forty labs is a migration you run by email. The thing that makes it better does
not depend on scale — it is cheap now, and the alternative gets more expensive exactly as
the product succeeds.

Two things that are not about scale at all, and point the same way:

- **Pulling a bad release.** On GitHub the only lever is deleting the asset, which is
  also the file anybody mid-download is reading. With our own origin, payloads are
  immutable and `latest.json` is one small mutable file.
- **How it reads in procurement.** A pharma IT reviewer seeing the product fetch its own
  updates from `objects.githubusercontent.com` reads a hobby project;
  `updates.<our-domain>` reads a vendor. At Pro and Enterprise prices that is not
  nothing.

### What GitHub Releases actually requires of a customer

**Nothing. No GitHub account, no sign-in.** A public release asset is an anonymous HTTPS
GET, which is all the updater does.

That "public" is doing work, though, and it is the condition:

- **The product repository is private and must stay private.** Release assets on a
  private repository need an authenticated token, which would mean shipping a token in
  every customer install — public in practice, revocable by accident, and rate-limited.
  Not an option.
- **So releases go to a separate, public, releases-only repository**
  (`arene19/arene-docking-releases` or similar): manifests and payloads as release
  assets, no source, no issues, no wiki. This is the normal pattern, and it is one more
  thing to create before step 12 ships anything.
- **The updater must not use the GitHub API.** Anonymous API requests are limited to 60
  an hour per IP, and a lab is one IP behind NAT with however many PCs behind it. Fetch
  a fixed asset URL of the
  `https://github.com/<owner>/<repo>/releases/latest/download/latest.json` shape, which
  resolves to the current release without an API call. *(Confirm the exact form when
  wiring `release.sh`.)* Beta needs its own fixed tag whose assets are replaced per
  release, since "latest" skips pre-releases.
- **GitHub learns which labs are updating** — their IP addresses and timing, as any
  download host would. No research data is involved and nothing proprietary leaves the
  PC, but it does put a third party in the path and tells them something about the
  customer list. With our own origin, only we see it. Minor, and worth knowing before a
  pharma procurement questionnaire asks who the subprocessors are.

### Starting on GitHub and moving later: how easy, exactly

Easy, **if** two small things go into step 10 now, while the updater does not exist yet.
Retrofitting either one after installs are in the field is the hard version.

*Both are now built*, ahead of the rest of step 10 and for that reason: the client verifies
the manifest against the install's update public key, takes a verified `manifest_url` into
`data/product/update_source.json` and asks the new address from the next check, and reports
which address it is using in Settings, in `/ui/product/info` and in a problem report's facts.
Two things still have to be true before the first install ships: the public key has to be
**generated and built into the app** (`scripts/update_signing.py keygen`; while it is empty an
install verifies nothing, and so takes no redirect either), and the first release's manifest
has to carry `--manifest-url`, which `release.sh` already passes.

1. **A signed `manifest_url` field in the manifest** (now written into the plan's manifest
   spec). A client that reads a manifest naming a different address verifies the
   signature, writes the new address into its own configuration, and uses it from the
   next check on. That is the migration: publish one last GitHub manifest whose
   `manifest_url` points at CloudFront, and every install that checks in moves itself.
   **It has to be inside the signed payload** — an unsigned redirect would let anyone who
   can answer one manifest request take over every future update for that install. That
   is the one security-critical detail in this whole plan B.
2. **The install reports which manifest URL it is using**, in diagnostics and in a problem
   report's facts. Without it you cannot tell who has migrated and who has not, and the
   tail is invisible.

Then switching is: stand up the stack, publish the redirect manifest on GitHub, and leave
that one small static file in place indefinitely — a GitHub release asset costs nothing to
keep. Installs migrate themselves as they check in.

**Who does not migrate, and what it costs:**

- **Enterprise installs with update checks pinned off** never ask, so they never see the
  redirect. They are configured by their own IT, so they are an email — and they were
  always going to be.
- **Offline labs** using `.areneupdate` files by hand never ask either, and never needed
  to: the file comes from you.
- **An install that stops checking in** (switched off, decommissioned, blocked) is
  reachable only by emailing the customer. This is the tail, and it is the whole cost of
  deferring the decision.

So the answer is yes, with one condition: **the redirect field goes in before the first
customer ships**, not before the first release. If it is in, starting on GitHub is a
reversible decision. If it is not, it is not.

### Cost, honestly

Dominated by CloudFront egress. The arithmetic, not the tariff: 50 labs × a ~300 MB full
update × 6 releases a year ≈ 90 GB/year, plus code-only updates which are far smaller.
That is a trivial amount of traffic. **I have not checked today's per-GB price** — read it
off the AWS calculator when you set it up — but at this volume the choice is not a cost
decision, and nothing here changes if the rate moves.

---

## 2. The AWS accounts

### Correction to what the plan currently says

The plan recommends putting update hosting **in the same account as the reports bucket**.
On reflection that is the one part I would change, and PR #75 is a good moment to do it.

The report endpoint accepts **unauthenticated writes from the public internet**. The
update origin is **the code-delivery path to every customer's machine**. Those are
opposite threat profiles, and keeping them in one account means a credential or a
misconfiguration on the noisy, internet-facing side sits next to the one thing that must
never be tampered with.

### Recommendation: one AWS Organization, two accounts

| Account | Holds | Who writes to it |
|---|---|---|
| `arene-dist` | update bucket, CloudFront, the domain | `release.sh` only |
| `arene-reports` | reports bucket, Lambda, limits table, SES | the Lambda, and the public (indirectly) |

Cost: nothing — accounts in an Organization are free, and billing stays consolidated.
Effort: one extra profile in `release.sh`. With IAM Identity Center it is one `aws sso
login` and two roles, not two logins.

**The honest trade-off:** for a solo vendor, one account is simpler to hold in your head,
and the signing key — not the bucket — is what actually stops tampered code installing. A
compromised update bucket cannot ship unsigned code; it can serve a *stale signed*
version or refuse to serve at all. So the risk is real but bounded, and if you would
rather have one account, say so and I will scope IAM tightly inside it instead. The
reason I still recommend two is the thing you will be asked by pharma IT in writing:
"is the software download path separated from your inbound data collection?" is a
question with a one-line answer in one arrangement and a paragraph in the other.

### What the reports account needs on day one

1. **A region, chosen once.** The privacy statement names it, pharma asks, and moving it
   later means changing a document customers have accepted. See the question below.
2. **SES:** a verified **domain** identity with DKIM, a verified sender
   (`reports@<domain>`), and **out of the sandbox** — that is a support request with a
   description of the use case, usually a day or two. Until it is granted, `report.py
   reply` can only email verified addresses, so a real customer cannot be answered.
3. **A mailbox that receives.** SES sending is not SES receiving. Whatever address the
   replies come *from* must be somewhere you actually read, or a customer's answer
   vanishes.
4. **A budget alarm.** The concurrency cap in the template bounds a flood; the alarm is
   what tells you it happened.

### Where the signing key lives

Not decided here, but it collides with this: `release.sh` has to sign **unattended** (the
code-signing row in the plan already says so), so the update signing key must be
reachable by the release runner. Keep it out of both accounts and out of the repository —
the same hardware or cloud-HSM arrangement the code-signing certificate forces on us can
hold it. Worth settling in the same sitting, because it is the other half of "one command
to release".

---

## What I need from you

1. **Updates: S3 + CloudFront on our own domain — yes or no?** (This is decision 4, and it
   unblocks step 12.) If yes, the domain stops being a loose end and becomes a blocker on
   the first customer install — see "the one thing that cannot be fixed by an update".
2. **One AWS Organization with two accounts, or a single account with tight IAM?**
3. **Which region?** `eu-central-1` if your first labs are European, `us-east-1` if they
   are American, and `eu-central-1` if it is mixed or you do not know — the stricter
   regime satisfies both and is the easier answer in a questionnaire. It goes in the
   privacy statement, so it is awkward to change later.
4. **The domain**, since both `updates.` and `reports.` hang off it, along with a support
   address to replace the Gmail address that seven documents currently reference.

With 1–4 answered I can write `release.sh` (step 12) and deploy the reports stack, and
§5 and §6 of the shipping runbook stop containing placeholders.
