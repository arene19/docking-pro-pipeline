# Installation options — assessment (no implementation)

Date: 2026-12-06. Question: the Windows install currently needs WSL2 + Docker
Desktop. Is there a lower-barrier way to ship Arene Docking to paying labs,
and what would it cost?

## Constraints that drive every option

- **Linux-only science tools.** GNINA ships only Linux binaries (every
  build links NVIDIA CUDA/cuDNN, so it runs only in the GPU edition);
  fpocket has no supported native Windows build. Vina, Open Babel,
  RDKit, Meeko, OpenMM/PDBFixer and P2Rank (Java) do exist for Windows
  (mostly via conda-forge), with different versions from the ones we validate.
- **Scientific parity.** Results must not change between install types. Today
  one image (`docking-pro:1.0.4`) is the single validated runtime.
- **GPL components** (see `THIRD_PARTY_LICENSES.md`): every option that
  *distributes* PLIP / Open Babel / GNINA carries the same obligations. Only
  a hosted service avoids distribution (GPL-2.0 is not triggered by network use).
- **Customer IT.** Pharma/biotech desktops are locked down: no admin rights,
  virtualization or WSL often disabled by policy, proxies, software
  allow-lists, and long security reviews for new installers.
- **Proprietary structures.** Many labs will not upload unpublished targets
  or compounds to a third-party cloud without a security review and contract.

## Options

### A. Current: WSL2 + Docker Desktop + 1.9 GB image (status quo)

- **Effort:** none.
- **Pros:** one validated runtime for every tier; GPU path exists; same image
  runs on Linux lab servers.
- **Cons / risk:**
  - **Docker Desktop licensing:** commercial use in organisations with more
    than 250 employees or more than $10M annual revenue requires a paid Docker
    subscription, which most pharma customers meet. That is an extra purchase
    and procurement step per seat, and a common reason IT says no.
  - Needs admin rights, BIOS virtualization, WSL2, about 4 GB RAM reserved,
    and a 1.9 GB `docker load`.
  - Fragile on the desktop: port clashes on :8000, stale containers, Docker
    Desktop updates and resets (this release added identity checks and
    `docker compose stop` instead of `down` for exactly these failures).
- **Verdict:** fine for technical early adopters, poor default for paying labs.

### B. Bundled WSL distro, no Docker Desktop

Ship the runtime as a ready-made WSL distribution: export the existing image's
filesystem (`docker export` → rootfs tarball), then `wsl --import
AreneDocking <dir> rootfs.tar` from a small signed Windows installer that also
installs the desktop `.exe`. The API runs inside that distro as a service; the
Tauri shell attaches to it as it does today (`LocalAttach`).

- **Effort:** medium, about 3–5 engineer-weeks: installer (MSIX/Inno Setup),
  rootfs build step in CI from the same Dockerfile, a service supervisor in
  the distro (systemd is available in WSL), upgrade/rollback by swapping the
  distro, uninstall, and moving `.env`/data handling into the installer.
- **Pros:** **no Docker Desktop and no Docker licence**; same validated
  binaries (built from the same Dockerfile), so parity is preserved; smaller
  moving-parts surface (no compose, no port proxy from Docker Desktop);
  per-user install possible once WSL is enabled.
- **Cons / risk:** WSL2 itself must be enabled (admin once, may be blocked by
  policy); GPU needs NVIDIA's WSL driver (the same as today); WSL networking
  quirks (localhost forwarding, VPN clients) remain; we own a small
  supervisor.
- **Verdict:** the biggest drop in install friction for the least risk to
  science.

### C. Native Windows installer with a single bundled backend

Package Python + the scientific stack natively for Windows (conda-forge
"constructor" or embedded Python plus wheels), run the FastAPI server as a
Windows process, no Linux at all.

- **Effort:** high, about 3–4 engineer-months, plus continuing cost: Windows
  builds or ports of GNINA (CUDA/libtorch) and fpocket, or dropping/replacing
  them; a second validated runtime (every science release tested twice);
  Windows path/locking/antivirus issues in the pipeline; code-signing.
- **Pros:** the lowest barrier on a managed PC (no WSL, no virtualization),
  and a familiar MSI that IT can deploy.
- **Cons / risk:** **high.** Loses or forks GNINA (a Pro headline feature) and
  fpocket; different library versions can change docking scores, which
  breaks "same result on every install" and complicates validation; doubles
  the QA matrix; antivirus false positives on bundled binaries.
- **Verdict:** not for the beta. Revisit only if B is blocked at many customers.

### D. Hosted (SaaS)

Run the API + workers in our cloud; customers use the browser or the desktop
shell in thin-client mode (`RemoteServer`, already supported).

- **Effort:** medium–high, about 2–3 months to beta quality: multi-tenant
  isolation (stations per tenant, storage encryption), SSO is already there,
  GPU worker autoscaling (the AWS Batch backend exists), billing/metering
  (partly exists), backups, monitoring, on-call, SOC 2-style controls.
- **Pros:** zero install; we control versions and GPUs; fastest support loop;
  GPL distribution obligations are not triggered.
- **Cons / risk:** **data confidentiality is the dealbreaker for many labs**
  (proprietary targets and compounds); security questionnaires and DPAs
  lengthen sales cycles; GxP customers must qualify a vendor-hosted system;
  we take on 24/7 operations and GPU cost.
- **Verdict:** a strong *additional* channel for academic and small-biotech
  users; not a replacement for on-prem at pharma.

### E. On-prem lab server + thin desktop clients (already supported)

The customer's IT runs the existing image on one Linux server (Docker or
Podman); scientists use the desktop `.exe` in `RemoteServer` mode or a browser.

- **Effort:** low, about 1–2 weeks: server install guide, TLS profile (exists),
  backup docs, sizing guide.
- **Pros:** no WSL/Docker on desktops; data stays in-house; one validated
  runtime; GPU on one machine; fits Enterprise SSO/RBAC.
- **Cons / risk:** needs a server and an IT contact; not a fit for a single
  scientist with a laptop.

## Comparison

| | Desktop prerequisites | Docker licence | Science parity | Effort | Risk |
|---|---|---|---|---|---|
| A. WSL + Docker Desktop | admin, virtualization, WSL2, Docker Desktop | **paid for most pharma** | yes | — | medium (fragile desktop stack) |
| B. Bundled WSL distro | admin once for WSL2 | none | yes (same Dockerfile) | 3–5 weeks | low–medium |
| C. Native Windows | none | none | **no** (GNINA/fpocket gap, version drift) | 3–4 months + ongoing | high |
| D. Hosted | browser | none | yes | 2–3 months + operations | medium–high (data, operations) |
| E. Lab server + thin client | none on desktops | none (Podman possible) | yes | 1–2 weeks | low |

## Recommendation

**Build option B (bundled WSL distro, no Docker Desktop) as the default
Windows install for the beta, and offer option E (lab server + thin clients)
to Enterprise and multi-user labs.** Keep A as the documented fallback for
Linux and power users, and treat D as a later, separate offering for academic
and small-biotech customers.

Why: B removes the two biggest blockers (the Docker Desktop licence and the
fragile Docker Desktop layer) while keeping the single validated runtime, so
no science revalidation is needed. E costs almost nothing because the product
already supports remote mode. C is the only option that removes WSL entirely,
but it forks the science stack and puts GNINA at risk, which is the wrong
trade before beta feedback.

Suggested next steps (not started): a spike that builds the rootfs from the
current Dockerfile and runs the smoke test inside `wsl --import` (about 3
days); and a check of how many beta customers block WSL by policy, since that
would push them to E.
