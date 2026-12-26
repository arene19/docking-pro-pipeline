# The four owner-only things, step by step (signing as an individual)

Written 2026-12-25, after PRs #87 and #88. These are the four items no amount of
code closes. Prices are from vendor and comparison pages dated 2026 and they
contradict each other in places — treat them as the right order of magnitude and
confirm on the vendor's own page before paying.

## Your situation, and what it changes

Kosovo national, currently in Saudi Arabia (KAUST), master's next either there or
in an EU country but not Kosovo. Three consequences:

- **Azure Artifact Signing is closed to you.** Individuals are eligible in the
  USA and Canada only; the organization route needs the USA, Canada, the EU or
  the UK *and* three years of filings. Kosovo is not in the EU and Saudi Arabia
  is not on the list. Route A below is struck out - do not spend time on it.
- **Your certificate would carry your personal name, from a country a pharma
  procurement reviewer will not expect.** Not a technical problem; a sales one.
- **You are moving within about a year.** A certificate is validated against
  where you are now and is good for roughly a year, so buying one in Saudi
  Arabia means re-validating in the EU at renewal anyway.

So the order is **not** the generic one. It is:

1. **Now, cheap and irreversible-if-wrong:** the domain, the AWS accounts, and
   the update signing key (free - and it has to be in the build before the first
   install ships).
2. **Before the first paying customer, not before:** the code-signing
   certificate, decided together with the entity question, because incorporating
   changes which certificate you buy.

The certificate is only needed when an installer actually ships, and the
installer (plan steps 2-9) does not exist yet. The "start early for SmartScreen
reputation" argument is real, but reputation only accrues once you are signing
real releases - which you are not, yet.

---

## Step 1 — The domain and the mailboxes

~30 minutes, ~$15/year plus mail hosting.

1. Pick a registrar: Cloudflare Registrar (sells at wholesale, no markup),
   Porkbun, or Namecheap. Register `<name>.com`. All three take ordinary
   international cards; if a country dropdown has no Kosovo entry, use your
   current Saudi address rather than fighting the form.
2. **Turn on WHOIS privacy.** As an individual registrant your name and home
   address would otherwise be in the public WHOIS record. Every registrar above
   includes privacy free; confirm it is on before you finish.
3. Set up mail on the domain — Google Workspace (~$7/user/month), Fastmail, or
   Zoho Mail. Create two addresses:
   - `support@<domain>` — replaces `arene.docking.support@gmail.com`, which
     seven documents in this repo reference.
   - `reports@<domain>` — the sender SES will use, and it must be a mailbox you
     actually read, because a customer's reply comes back to it. SES sending is
     not SES receiving.
4. Leave DNS alone for now. The CloudFront and SES records come in steps 3 and 4.

**What this unblocks:** SES cannot be verified without a domain, the privacy
statement names the region and the domain, and `updates.<domain>` is the address
that goes into shipped installs. Nothing else should be bought before this.

---

## Step 2 — The code-signing certificate (defer, but know the shape)

Days to weeks when you do it. Not now: see "Your situation" above.

### ~~Route A — United States or Canada: Azure Artifact Signing~~ (closed to you)

Formerly called Trusted Signing. ~$9.99/month on the Basic tier (5,000
signatures), and it is built to sign from CI with no key on the build machine.
Individual developers are eligible **only in the USA and Canada**.

1. Create an Azure subscription with a billing account of type **Individual**,
   pay-as-you-go. Free, trial and sponsored subscriptions are not accepted.
   The legal name and address on the billing account must match your
   government-issued ID.
2. Create an Artifact Signing account in the region you intend to sign from.
   Note the region — the signing endpoint must match it, and a mismatch is one
   of the two usual setup failures.
3. Give your own user the **Artifact Signing Identity Verifier** role on that
   account, then run identity validation: choose **Individual**, then
   **New identity → Public**. The form is prefilled from the billing account.
4. After validation, create a certificate profile of type **Public Trust**.
   Profile names are 5–100 characters, letters, digits and single hyphens,
   starting with a letter.
5. Give the signing identity the **Artifact Signing Certificate Profile Signer**
   role — your own user for signing by hand, a service principal for CI. The
   other usual setup failure is this role being missing.
6. Install SignTool and the Artifact Signing dlib package, and write the JSON
   metadata file holding the endpoint, account name and profile name. Stock
   SignTool from the Windows SDK cannot reach the service on its own.

Kept only so you can recognise it if someone recommends it. Individual
eligibility is USA and Canada; organizations need USA/Canada/EU/UK plus three
years of filings.

### Route B — yours: an Individual Validated certificate plus cloud signing

SSL.com's **IV (Individual Validated)** code signing certificate needs no
business entity. Budget roughly $130–220/year for the certificate and a cloud
signing tier on top (~$180/year at the low tier) — confirm both on their page.

0. **Ask before you pay.** No CA publishes a country list for individual
   validation, and most restrict code signing to registered businesses. Email
   SSL.com support and ask, in writing, whether they issue an IV code signing
   certificate to a **Kosovo passport holder resident in Saudi Arabia**, and
   which address they will validate against. Kosovo's partial recognition means
   it is sometimes simply missing from a vendor's country dropdown, and you want
   that discovered in an email rather than after payment. Ask Sectigo the same
   question; two answers cost nothing.
1. Order the IV certificate. Have a passport or national ID card ready: the name
   on the certificate must match the ID **exactly**, middle names and initials
   included. Expect a video identity session against that ID.
2. Complete identity validation. SSL.com says IV certificates are typically
   issued within minutes once validation passes.
3. Choose cloud key storage, not a token. CA/Browser Forum rules require the
   private key to live in hardware — either a FIPS USB token or a cloud signing
   service. **Take the cloud service (eSigner).** A token in a drawer means a
   person plugs it in for every release, which is exactly what breaks
   `release.sh` being one command.
4. Enrol in eSigner after issuance, and wire its API into the release pipeline.

Do not buy an EV certificate on a USB token, however cheap it looks.

### Two things true of both routes, and worth knowing before you pay

- **The publisher Windows shows will be your legal name.** The certificate
  subject comes from the identity validation, not from you; you cannot put
  "Arene Docking" there as an individual. Customers will see your personal name
  in the installer's publisher field and in its properties.
- **If you incorporate later, the publisher string changes**, and SmartScreen
  reputation starts again from zero on the new name. If a company is likely
  within a year, it is worth weighing whether to incorporate first rather than
  build reputation twice. A company also reopens Route A outside the US and
  Canada — but only after three years of filings, so it is not a shortcut.

### The entity question, which is really the same question

An EU company would put *the company* in the publisher field instead of your
personal name, and give procurement a legal entity to contract with. For a
non-EU founder who is moving countries, the usual route is Estonian
**e-Residency** plus an OÜ, registered remotely:

| | Roughly |
|---|---|
| e-Residency state fee | €150 (€165 from 1 January 2027) |
| Online OÜ registration | €265 |
| Legal address + contact person, yearly | €100–600 |
| All-in yearly, with accounting | €700–2,000 |

Figures are from 2026 vendor and guide pages that disagree with each other;
check the official e-Residency and e-Business Register fee pages. The
requirement for a contact person is tied to where the **board members** live,
not to founder nationality, which is why it applies to you.

Two things I cannot answer and you should not guess at:

- **Tax.** Owning an Estonian company while resident in Saudi Arabia, then in an
  EU country, raises permanent-establishment and tax-residency questions that
  depend on both jurisdictions. This needs an accountant who handles
  cross-border cases, not a search result and not me.
- **Whether it is worth it yet.** It is a yearly cost against a product with no
  paying customers. The honest trigger is the first customer who asks to
  contract with a company, or the first one who balks at a personal name in the
  publisher field.

Unlike Azure's three-year rule, a code-signing certificate for a newly
registered company is feasible — the CA verifies the registry entry, the address
and a phone number, not years of history. So incorporating does not mean waiting
three years for a certificate.

If you end up resident in an EU country for the master's, both get easier: an
individual certificate validated against an EU address, and in several countries
a company without e-Residency at all. That option value is another reason not to
buy a certificate from Saudi Arabia this month.

---

## Step 3 — The AWS accounts, the region, and SES

An afternoon. Accounts inside an Organization are free.

1. Create the AWS account with `support@<domain>`, **not** a Gmail address — the
   root email is the recovery path for everything.
2. Turn on MFA for the root user immediately, then stop using root.
3. Create an Organization and two member accounts:
   - `arene-dist` — the update bucket, CloudFront, the domain. Only
     `release.sh` writes to it.
   - `arene-reports` — the reports bucket, Lambda, limits table, SES. The public
     writes to it indirectly.
   One account with tight IAM is a defensible alternative; two exists because
   pharma IT asks in writing whether the software download path is separated
   from inbound data collection.
4. Set up IAM Identity Center so it is one `aws sso login` and two roles rather
   than two logins.
5. **Choose the region once:** `eu-central-1` if your first labs are European,
   `us-east-1` if American, `eu-central-1` if mixed or unknown — the stricter
   regime satisfies both. It goes in the privacy statement, which customers
   accept, so changing it later means changing a document they have signed.
6. In `arene-reports`, set up SES: verify the **domain** identity with DKIM,
   verify `reports@<domain>` as a sender, then request production access to leave
   the sandbox. Describe the use case honestly (transactional replies to customer
   problem reports, with the opt-in and redaction behaviour). Usually a day or
   two. Until it is granted, `scripts/report.py reply` can only mail verified
   addresses, so a real customer cannot be answered.
7. Set a budget alarm. The concurrency cap in the template bounds a flood; the
   alarm is what tells you it happened.

---

## Step 4 — Say yes (or no) to S3 + CloudFront

An afternoon of work, single-digit dollars a month. This is an answer, not a
purchase: see `docs/decisions/UPDATE_HOSTING_AND_AWS_ACCOUNTS.md` for the case.

If yes, the shape is already decided in that brief:

- a **private** S3 bucket, reached by CloudFront through Origin Access Control;
- payloads immutable, cached a year:
  `stable/1.0.6/arene-docking-1.0.6-full.areneupdate`;
- `latest.json` the only mutable object, cached ~5 minutes, so pulling a bad
  release is one rewrite plus an invalidation and nothing breaks mid-download;
- per-channel prefixes, so promoting beta → stable is a copy of one manifest;
- an ACM certificate for `updates.<domain>` **in us-east-1** (CloudFront only
  reads certificates from that region, whatever region the bucket is in);
- a DNS record for `updates.<domain>` pointing at the distribution.

**Never ship a customer install pointed at a CloudFront default domain**
(`d111111abcdef8.cloudfront.net`). It works, it exists the moment the stack does,
and if it ever reaches a shipped install it is that install's address for ever.

Deferring this is now genuinely reversible: the signed `manifest_url` redirect
(#79) and the client that acts on it (#87) both shipped before any customer
install exists, which was the brief's one condition. Starting on GitHub Releases
costs one migration update plus chasing the installs that never check in.

---

## What changes in the repo once each lands

| When you have | What gets updated |
|---|---|
| The domain and support address | `config/product.yaml`, and the seven documents naming the Gmail address |
| The update key (`scripts/update_signing.py keygen`) | `SHIPPED_PUBLIC_KEY` in `src/docking_pro/updates/source.py`; the private half goes in `vendor.env`, never in a commit |
| The hosting decision | `update_manifest_url` in `config/product.yaml`, and `release.sh`'s upload path |
| The region | The privacy statement, and `infra/reports/` |
| The certificate | `release.sh`'s signing step, and §5–6 of the shipping runbook |

The update signing key is a separate question from the certificate and it has the
same constraint: `release.sh` signs unattended, so the key must be reachable by
whatever runs the release, and it belongs outside both AWS accounts and outside
the repository. Settle it in the same sitting as the certificate.
