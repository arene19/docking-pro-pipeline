# Shipping runbook — Arene Docking on Windows

One page for the person doing the shipping. Written 2026-12-24 against
[INSTALL_ROUTE_B_PLAN.md](INSTALL_ROUTE_B_PLAN.md).

**Read this first.** Most of the commands below do not exist yet. Each one is marked
**[now]** (works today) or **[step N]** (waits on that row of the plan's *Plan of work*).
The runbook is written in its finished shape on purpose: it is the acceptance test for
the plan. If a step here needs more than one command or more than one person, the plan
is wrong, not the runbook.

Nothing in this file is customer-facing. `docs/CUSTOMER_INSTALL.md` is.

---

## The maintenance window: twelve months from issue

**The house standard is twelve months of updates from the day a key is issued.**
Pass `--maintenance-end=+12m` (or `+12m` as the second argument to
`generate-customer-license.sh`) and the date is computed for you, announced, and
then validated exactly as a typed date is.

Why twelve months, and why it is safe to standardise on it:

* It is what comparable lab software does -- a perpetual licence plus a year of
  included updates, renewable. A buyer recognises the shape without explanation.
* **The tier is perpetual and the window is not.** A key whose window has ended
  keeps running, at its licensed tier, for ever; it simply cannot install a
  release cut after that date. `resolve_tier()` grants a tier from a signature
  alone and the date governs the maintenance window only -- so a lapsed window
  can never take a lab's software away, which is what makes a one-year window
  fair to sell to a small lab with no budget for a renewal it forgot.
* Renewal costs one script run and no account, which keeps it cheap to support.

A longer window is a per-customer decision, not a new default: pass the date, or
`+2y`. There is deliberately **no default at all** -- see PR #189. A window that
nobody chose is what shipped 75-year keys.

**Not enforced on the pack-update route.** `update-from-pack.bat` and
`update-from-pack.sh` do not read the licence or the window, so a lab whose
window has ended can still install a newer pack by hand. The window is honest at
mint time and unenforced at that door; closing it is an open product decision,
not an oversight in these scripts.

## 1. Onboarding a customer

**What they get:** a download link and one file. Nothing else, no per-customer build.

1. Generate the licence key for their tier and maintenance window:

   ```bash
   ./scripts/generate-customer-license.sh pro +12m   # [now]
   ```

   **Two positional arguments, no flags.** This step read
   `--customer "Acme Therapeutics" --tier pro --expires 2028-01-31` until
   2026-12-29; none of those three flags exists. `--customer` landed in `$1`,
   failed the `pro|enterprise` case and exited 1 with the usage line, having
   minted nothing — so the one command this runbook gave for onboarding could
   never have onboarded anybody.

   **A key carries a tier and a window, and nothing else.**
   `generate_license_key(tier, expiry)` takes no licensee field, so there is no
   per-customer key and no name to trace a leaked key back to. Do not infer from
   the old `--customer` flag that there is one.

   The key is signed with the licence key in `vendor.env`. That file is **not** the
   update-signing key; keep the two apart (plan, *Signing*).

2. Wrap it as a licence file so the scientist never types it:

   ```bash
   ./scripts/make-license-file.sh AR-ACME-PRO.arenelicense   # [step 11]
   ```

3. Send them, in one mail:
   - the download link for the current **stable** installer (`AreneDocking-Setup.exe`);
   - the `.arenelicense` attachment;
   - the IT paragraph from section 6, if they have managed desktops.

4. What they do: run the installer (no admin unless WSL is off), then double-click the
   licence file at first launch. There is no licence step in the installer and no tier
   in the download — the same `.exe` serves Academic, Pro and Enterprise.

**Record:** customer, tier, expiry, and the key's SHA-256 **fingerprint**. Reports carry
the fingerprint, never the key, so the fingerprint is what turns a report into a customer
name. `scripts/report.py` reads the same list.

**Changing tier** is a new key, not a new install.

---

## 2. Cutting a release

```bash
./scripts/release.sh 1.0.6 --channel beta   # [step 12]
```

**Docker-pack releases, which is all that exists today:** no update payloads are
built yet, so cut an announce-only release instead. Its signed manifest names the
version and links the pack; installs show *1.0.6 is available* with that link and
apply nothing, and labs take it with `update-from-pack`:

```bash
./scripts/release.sh 1.0.6 --channel beta --download-url https://<where the pack is>/docking-pro-pro-v1.0.6.zip
```

Without `--download-url` and without payloads `release.sh` refuses, because a
manifest with neither announces a version nobody can get.

That is the whole release. It:

- builds the customer image, exports the `wsl` rootfs from it, and gzips it;
- runs `scripts/assert-customer-pack.sh` in WSL-pack mode — same image digest as
  `docking-pro-image.tar`, build marker `customer`, `THIRD_PARTY_NOTICES.txt` present,
  `/usr/share/doc/*/copyright` still in the rootfs, secret scan clean (plan, *Release
  gate*);
- **decides the update kind itself** from the base hash: only `src/`, `web/dist/`,
  `VERSION`, `pyproject.toml` changed → **code**; only the desktop exe → **desktop**;
  anything in the Dockerfile, `requirements*.txt` or apt packages → **full**. You never
  choose, and a code update can never land on tools it was not tested with;
- collects the release notes and the `fixes:` codes from the commit trailers since the
  previous tag, and refuses to release if a trailer names a code the catalogue does not
  define;
- signs every payload with the update key, uploads them and writes `latest.json` on the
  `beta` channel;
- writes the offline `AreneDocking-1.0.6.areneupdate` next to them;
- builds and signs the installer.

**Before the first release, three things must be true or this is not one command:**

| | Why |
|---|---|
| The signing certificate signs unattended (Azure Trusted Signing or a cloud-HSM OV cert) | A USB token means a person plugs it in mid-release |
| The self-hosted Windows runner exists (step 8) | A manual smoke test is the other thing that stops it being one command |
| Decision 4 is answered (where updates are hosted) | `release.sh` has nowhere to upload to |

**Check it landed:**

```bash
curl -s https://updates.<domain>/beta/latest.json | jq '{version,kind,fixes}'   # [step 10]
```

---

## 3. Promoting beta → stable

```bash
./scripts/release.sh 1.0.6 --promote stable   # [step 12]
```

Rewrites the `stable` manifest to point at the payloads already uploaded. No rebuild, so
the bytes a stable lab gets are the bytes the beta labs ran.

**Before promoting, ask only:** has a beta lab actually launched it, and did any report
come in against 1.0.6? `scripts/report.py list --version 1.0.6` answers the second.

Enterprise labs that pin a version (plan, *Lab control*) do not move on promotion. That
is deliberate — they approve each version themselves.

---

## 4. Pulling a bad release

```bash
./scripts/release.sh 1.0.6 --stop-offering --reason "E3xxx on GNINA GPU runs"   # [step 12]
```

Sets "stop offering" in both manifests. From then on:

- nobody is offered 1.0.6;
- installs **already on** 1.0.6 are not rolled back automatically — the app does not
  un-install itself. They are offered the next release as soon as it exists.

So pulling a release is two moves, not one: stop offering it, then ship the fix. If the
fault is bad enough to need the labs off it today, tell them to use
**Settings → Start previous version** (plan, *Upgrade*), which keeps the previous app
layer for exactly this.

Do not delete the payloads. An install mid-download gets a broken file rather than a
clean refusal, and you lose the ability to reproduce the bad build.

**Until step 12 lands, the command above does not exist — and the one that does takes
its argument the other way round.** `release.sh --pull VERSION` works today, and
`VERSION` is **the release to fall back TO**, not the bad one. The script says so in
its own refusal: `say which version to fall back to: release.sh --pull VERSION`. So
pulling 1.0.6 in favour of 1.0.5 is:

```bash
./scripts/release.sh 1.0.5 --pull   # [now]
```

Typing the bad version there is accepted and re-offers it. Two further differences from
the step-12 shape above: `--pull` acts on one channel per run (`--channel`, default
`stable`), not on both manifests, and it records no reason anywhere — put that in the
incident note.

---

## 5. Answering a report

A report arrives as an email: ticket, code, ref, version, channel, licence fingerprint,
and whether they left an address. **Not** the user's text — that is behind the same
credentials as the rest of the report, deliberately.

```bash
export ARENE_REPORTS_BUCKET=arene-reports-xxxx   # from the stack's BucketName output
python3 scripts/report.py show AR-1042           # the whole report, readably
python3 scripts/report.py list --code E2104      # everyone who hit this
python3 scripts/report.py list --group-by code   # what to fix next
```

*Corrected after step 15 was built: the command is `show`, not `get`; there is no
`--customer` flag, because nothing maps a licence fingerprint to a customer name yet —
that map belongs with licence issuance (§1), and until it exists you match the
fingerprint by hand against what you recorded when you onboarded them.*

**The loop, in order:**

1. `report.py show AR-1042`. The **ref** (`7KQ-4F2`) is a random id written into the log
   line that recorded the error, so you can find the failure in the tail rather than
   reading from the top.
2. Reproduce. The report has the OS, WSL and GPU facts and the redacted log — and
   **no structures, SMILES or result files**, unless the user ticked the attachment box.
   If you cannot reproduce without their input files, ask; do not assume they are there.
   Compound, receptor and project names appear as `<ligand-1>`, `<receptor-2>`: the
   customer holds the list that maps those back, so ask them which one `<ligand-1>` was
   if it matters.
3. Fix it. Put `Fixes: E2104` in the commit message trailer — that is what puts the code
   in the next manifest's `fixes` list and makes the error say **Fixed in 1.0.6 · Update
   now** on every other install that hits it.
4. `./scripts/release.sh 1.0.7 --channel beta`, then promote.
5. `python3 scripts/report.py reply AR-1042 --fixed-in 1.0.7`. One mail, through the
   same SES identity. It prints the message and asks before sending; `--dry-run` prints
   and stops. If they left no address it says so and tells you to publish the fix
   instead.
6. `python3 scripts/report.py publish-fixes 1.0.7 E2104`. **This is the step that scales.**
   After it, the next person to hit `E2104` is told by their own app that it is fixed in
   1.0.7, before they write anything. `release.sh` (step 12) should call it with the
   manifest's `fixes` list so it happens once per release.

**If the code is `E9000`** the error was not in the catalogue: an unexpected exception.
Give it a real code in the fix, or the next person gets the same bare traceback.

**If several reports share one code**, that code is the next thing to fix, whatever else
is on the list. `report.py list --group-by code` is the whole prioritisation method.
*(Built in step 15, after this line was written.)*

**Privacy, when a lab asks:** a report holds the code, ref, version, OS/WSL/GPU facts,
up to a few hundred redacted log lines and the user's own text. Credentials, paths, email
addresses and IP addresses are stripped; structures are removed; and their compound,
receptor and project names are replaced by tokens, with the list that maps them back
staying on their PC. The licence key is never sent — only a one-way fingerprint of it.
Stored encrypted, deleted automatically after **180 days**, with no archive and no second
copy; it can be deleted sooner by ticket on request. Nothing is attached unless the user
ticked the box, which is off every time.

Say this accurately: **automatic crash reports are a different thing.** They are off
unless an administrator turned them on, Enterprise can lock them off — and they do *not*
pseudonymise compound names, so a crash message can still carry one. Point a cautious lab
at **Report a problem** and tell them to leave crash reporting off.

*Corrected after step 15 was built: retention is 180 days, not 12 months (one number,
enforced by the bucket's lifecycle rule and checked against the privacy text by a test),
and the region is wherever the stack is deployed — the stack has not been deployed yet,
so pick it then and write it here.*

---

## 6. What to tell IT about WSL

Send this, not a conversation:

> **Arene Docking on Windows 11**
>
> - Installs **per user**. No admin rights, no service, no driver, no Docker, no Docker
>   subscription.
> - Needs **WSL 2**, which ships with Windows 11. Nothing else is installed into
>   Windows. If WSL is already on, the install needs no admin at all.
> - If WSL is off, one command turns it on, once, with a restart:
>   `wsl --install --no-distribution`. It installs **no Linux distribution** — ours is
>   imported per user afterwards and nothing is downloaded from Microsoft.
> - The app imports one WSL distribution named `AreneDocking-<version>`, living in
>   `%LOCALAPPDATA%\AreneDocking\distros\`. It touches no other distribution.
> - **Network:** the API listens on **127.0.0.1 only**, never on the LAN. If your WSL
>   configuration uses **mirrored networking**, please leave the Hyper-V firewall's
>   loopback allowance on (`Get-NetFirewallHyperVVMSetting` → `LoopbackEnabled : True`,
>   which is the Windows default). With it off, the application cannot reach its own
>   local service and will not open; it reports error **E1025**. Outbound, the
>   app reaches two hosts, both ours: `updates.<domain>` (version check, HTTPS, sends the
>   installed version and channel and nothing else) and `reports.<domain>` (only when a
>   user presses *Report this problem*). Both can be blocked; set
>   `DOCKING_PRO_UPDATE_CHECK=0` and updates are installed from a file instead. Fetching
>   public structures reaches `files.rcsb.org`, and only when a user asks for a PDB ID.
> - **Data** stays in `%LOCALAPPDATA%\AreneDocking\data` (or a folder you choose).
>   Structures, compounds and results never leave the PC by default — there is no cloud
>   component in the product unless Enterprise cloud batch is licensed and configured.
> - **Antivirus:** the distribution's disk is one large file,
>   `...\distros\<version>\ext4.vhdx`, a few GB, rewritten constantly while the app runs.
>   Real-time scanning of it costs performance and some products will quarantine it.
>   Please exclude that path. *(Tested with Microsoft Defender real-time protection on
>   and no exclusions: import, start and a 20-complex docking benchmark all pass, so an
>   exclusion is for speed, not for function — see the spike log. Not yet tested against
>   a managed EDR product.)*
> - **Uninstall** through Apps & features removes the app and every `AreneDocking-*`
>   distribution; the data folder is kept unless the user asks for it to go.

**If WSL is blocked by policy and they will not unblock it:** that lab goes to option E,
a Linux server in their own data centre with the desktop app in thin-client mode
([INSTALL_OPTIONS.md](INSTALL_OPTIONS.md), E). This is already supported — it is not a
new build. Do not spend a sales cycle arguing about WSL.

---

## Where things live

| | |
|---|---|
| Licence signing key | `vendor.env` (never in a pack, never in the repo) |
| Update signing key | with the release tooling; **not** the licence key |
| Manifests | `https://updates.<domain>/{stable,beta}/latest.json` |
| Reports | S3, `reports/<year>/<ticket>.json`, `eu-central-1`, 12-month lifecycle |
| Report endpoint source | `infra/reports/` — one command to rebuild or move |
| Error catalogue | `src/docking_pro/errors/catalogue.json`, read by Python, the desktop and the help page |
| Customer / fingerprint list | alongside `vendor.env`; `scripts/report.py` reads it |
