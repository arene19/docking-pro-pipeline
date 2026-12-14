# Review 16: Release, upgrade, launchers, Docker, CI

Status: COMPLETE. All 31 files were reviewed by 3 subagents. Every finding was re-checked against the cited lines before being listed.

Notes:
- Context: `docs/UPGRADE_IMAGE_PIN_PROMPT.md` (the image-pin rule table). AUDIT_BACKLOG items P10-01..15, P11-009/010/013/015 and P12-008/009 were checked; no regressions were found.
- P10-08 (upgrade procedure) and P10-09 (keys regenerated per pack) still hold for CPU installs. The pack `.env` is never copied over the customer's, and `set-env-image.sh`/`.ps1` follow the rule table, including the backup, the temp-file-then-rename write, CRLF line endings and the pin.
- Cross-cutting P3-019 (`paths.py`, `DOCKING_PRO_STATION`) is already reported and not repeated here.
- Nothing major was found in `open.sh`, `upgrade.py`, `generate-customer-license.sh`, `check_release_secrets.py`, `verify-release-offline.sh`, `.env.example`, `.dockerignore`, the Dockerfiles or `build-image/action.yml`. No secret is baked into an image, and the customer compose files do not publish the API on 0.0.0.0.

## Progress

- [x] update-from-pack.bat (201)
- [x] update-from-pack.sh (136)
- [x] open.bat (273)
- [x] open.sh (51)
- [x] start.bat (138)
- [x] start.sh (480)
- [x] start-windows.bat (4)
- [x] backup-projects.bat (32)
- [x] backup-projects.sh (24)
- [x] Dockerfile (202)
- [x] Dockerfile.gpu (101)
- [x] docker-compose.yml (137)
- [x] docker-compose.gpu.yml (105)
- [x] docker-compose.customer.yml (154)
- [x] docker-compose.customer.gpu.yml (159)
- [x] docker-compose.dev-host.yml (9)
- [x] .dockerignore (31)
- [x] .env.example (126)
- [x] src/docking_pro/shared/upgrade.py (46)
- [x] scripts/update-customer.sh (555)
- [x] scripts/publish-image.sh (97)
- [x] scripts/set-env-image.sh (209)
- [x] scripts/set-env-image.ps1 (217)
- [x] scripts/resolve-compose-file.py (171)
- [x] scripts/check_release_secrets.py (226)
- [x] scripts/assert-customer-pack.sh (308)
- [x] scripts/verify-release.sh (132)
- [x] scripts/verify-release-offline.sh (17)
- [x] scripts/generate-customer-license.sh (59)
- [x] .github/workflows/ci.yml (311)
- [x] .github/actions/build-image/action.yml (51)

## Findings

### 1. The one-step upgrade overwrites the customer's live `config/default.yaml` and pack files under `data/`, with no backup first
- Where: update-from-pack.bat:98; update-from-pack.sh:80-99; scripts/update-customer.sh:261-269; docker-compose.customer.yml:26-27; backup-projects.bat:20
- Severity: high
- Trigger: A customer edits `config/default.yaml`, which is bind-mounted as `/app/config`, then runs update-from-pack. The copy excludes only `.env workspaces runs results backups .git`, so robocopy `/E` (Windows) and `rsync -a --ignore-times` (Linux) replace `config/default.yaml` and any same-named files under `data/ccd_cache` and `data/examples`. Neither script takes or checks a backup first. backup-projects zips only workspaces/runs/results. The script then reports that customer files were kept.
- Evidence:
  - `robocopy "!SRC!" "%CD%" /E /XD workspaces runs results backups .git /XF .env ...`
  - `local excludes=(.env workspaces runs results backups .git)` / `local rs=(-a --ignore-times)`
  - pack builder: `cp config/default.yaml "${release_dir}/config/"`
  - compose: `- ./config:/app/config` / `- ./data:/app/data`
- Confidence: confirmed that the files are overwritten. Plausible that customers edit `default.yaml` (not shown).
- Fix idea: Exclude `config` and `data` from the copy, or copy them without overwriting (robocopy `/XC /XN /XO`, rsync `--ignore-existing`). Snapshot `config`, `data` and `.env` into `backups/` before copying.

### 2. GPU installs stop starting after the upgrade: only the CPU tar is loaded, but `.env` is bumped to `docking-pro-gpu:<VERSION>`
- Where: update-from-pack.sh:59,69-74,128; update-from-pack.bat:55,75,152; scripts/set-env-image.sh:9; scripts/set-env-image.ps1:137,153; start.sh:113,141-147
- Severity: high
- Trigger: `.env` has `DOCKING_PRO_IMAGE=docking-pro-gpu:1.0.3`, or the customer starts with `./start.sh --gpu`. The update loads only `docking-pro-image.tar` and checks only `docking-pro:<VERSION>`. set-env-image then rewrites the GPU tag to `docking-pro-gpu:<VERSION>`, which was never loaded. The success check accepts that tag and prints "Updated". The next launch fails with "Image ... not found locally" (start.sh) or IMAGE_TAG_MISMATCH (open.bat). The pack's `docking-pro-gpu-image.tar` (update-customer.sh --with-gpu) is ignored.
- Evidence:
  - `if ! docker load -i "${src}/docking-pro-image.tar"; then`
  - set-env-image: `docking-pro-gpu:<X>, X < VERSION    -> docking-pro-gpu:<VERSION>`
  - `if [[ "${cur_image}" != "${new_image}" && "${cur_image}" != "docking-pro-gpu:${new_version}" ]]; then` (no warning)
  - start.sh: `DEFAULT_GPU_IMAGE="docking-pro-gpu:${APP_VERSION}"`
- Confidence: confirmed by code trace on both platforms. Whether a GPU customer exists today is not shown; the 1.0.4 enterprise pack ships no GPU tar.
- Fix idea: When the current image is `docking-pro-gpu:*` (or a GPU compose file is used), load and check `docking-pro-gpu-image.tar` before stopping services. If the pack has none, leave `.env` unchanged and warn.

### 3. The image shipped to customers is never the image that was tested
- Where: scripts/publish-image.sh:32,40-45,84-87; .github/workflows/ci.yml (test job `-v "$PWD:/app"`; other jobs use the `docking-pro` service, which mounts `./src`)
- Severity: high
- Trigger: `publish-image.sh` builds fresh with `DOCKING_PRO_BUILD_MODE=customer`, then runs `docker save` and an optional `docker push`. No pytest runs against that image before the save or push. CI builds a separate dev-mode image and runs its tests with the source tree mounted over `/app`. A broken `COPY`, a stale `web/dist`, or a bug that only shows in customer mode therefore ships unseen.
- Evidence:
  - `docker build --build-arg DOCKING_PRO_BUILD_MODE=customer -t "${IMAGE}" .`
  - `docker save "${IMAGE}" -o "${TAR_NAME}"`
  - `docker push "${REMOTE}"`
- Confidence: confirmed. No other publish path exists in the files reviewed.
- Fix idea: Before save/push, run a pytest smoke suite inside `${IMAGE}` with no source mounts and the customer env. Or build once in CI, test that digest, and publish only that digest.

### 4. `verify-release.sh` checks a container that does not run by default, then passes on a 4-file test subset
- Where: scripts/verify-release.sh:54,65,79,88-90,97-99; docker-compose.yml:9,73-74
- Severity: high
- Trigger: A normal stack is up (`docking-pro-api` only). The script looks up service `docking-pro`, which is behind `profiles: ["streamlit"]`, so it finds no container. With no local RDKit it runs `verify-release-offline.sh` and reports `pass "offline unit subset"`. The release check succeeds without the full suite.
- Evidence:
  - `local service="${2:-docking-pro}"`
  - `cid="$(_compose_service_cid "${compose_file}" "docking-pro")"`
  - `warn "Docker stack not running — running offline unit subset"` / `pass "offline unit subset"`
  - docker-compose.yml: `docking-pro:` / `profiles: ["streamlit"]`
- Confidence: confirmed.
- Fix idea: Target `docking-pro-api`, and make the subset fallback a hard failure for releases unless an explicit `--allow-subset` flag is given.

### 5. A pinned rollback still runs the new image when started with `--gpu`
- Where: start.sh:141-147 (the subagent reports the same logic in start-desktop.sh:45-56; not re-opened)
- Severity: medium
- Trigger: The documented rollback (update-customer.sh:507-517) restores `.env.pre-upgrade.*` (`docking-pro:1.0.3`) and adds `DOCKING_PRO_IMAGE_PIN=1`. A GPU customer then runs `./start.sh --gpu`. That branch forces `docking-pro-gpu:${APP_VERSION}`, the new version that failed. It never checks the pin.
- Evidence:
  - `# Force GPU image even when .env already sets a CPU DOCKING_PRO_IMAGE.`
  - `if [[ "${DOCKING_PRO_IMAGE:-}" != docking-pro-gpu:* ]]; then`
  - `  export DOCKING_PRO_IMAGE="${DEFAULT_GPU_IMAGE}"`
- Confidence: confirmed for the `--gpu` path.
- Fix idea: Under `--gpu`, map `docking-pro:<X>` to `docking-pro-gpu:<X>`, and never override when `DOCKING_PRO_IMAGE_PIN=1`.

### 6. The pack's React UI check in `assert-customer-pack.sh` passes on a string from app source, so an image with no `web/dist` passes
- Where: scripts/assert-customer-pack.sh:172,194; src/docking_pro/api/react_static.py:27
- Severity: medium
- Trigger: A GPU image whose `web/dist` is missing or empty. The member-name check fails, but the fallback raw byte search over the whole layer finds `web/dist/index.html` inside `react_static.py`'s error message. That file is in the `/app/src` layer, so the script exits 0.
- Evidence:
  - `needles = (b"web/dist/index.html", b"web/dist/assets/")`
  - `if any(n in data for n in needles):` / `sys.exit(0)`
  - react_static.py: `"React UI build not found: web/dist/index.html is missing. "`
- Confidence: confirmed.
- Fix idea: Keep only the member-name test (a real `app/web/dist/index.html` entry) and remove the raw byte search.

### 7. Tag-triggered `desktop-build` uploads release artifacts without waiting for tests
- Where: .github/workflows/ci.yml:181-226
- Severity: medium
- Trigger: A `v*` tag is pushed on a commit whose `test` job fails. `desktop-build` has no `needs:`, so it runs in parallel and uploads the `.deb`, AppImage and binary as artifacts anyway. Every other job has `needs: test`.
- Evidence:
  - `desktop-build:` / `runs-on: ubuntu-latest` / `timeout-minutes: 45`
  - `if: github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v')`
- Confidence: confirmed.
- Fix idea: Add `needs: [test, customer-deploy, api-smoke, e2e, desktop-launch-smoke, gpu-image-smoke]`.

### 8. start.sh runs `.env` as shell code under `set -euo pipefail`, so secrets containing `$`, spaces or backticks abort the launcher or reach the container mangled
- Where: start.sh:3, 94-98
- Severity: medium
- Trigger: A `.env` value with shell syntax breaks the launcher in one of three ways:
  - An SSO client secret like `abc$Xy1` makes `set -u` abort with "unbound variable".
  - `DOCKING_PRO_SSO_BOOTSTRAP_ADMINS=a@x.org b@y.org` runs `b@y.org` as a command.
  - If the source survives, `set -a` exports the expanded value, which overrides compose's own `.env` parsing.
- Evidence:
  - `set -euo pipefail`
  - `set -a`
  - `source <(sed 's/\r$//' .env)`
- Confidence: confirmed as bash behaviour. That real secrets contain these characters is plausible.
- Fix idea: Read only the keys the launcher needs with awk (as set-env-image.sh does), and let compose read `.env` itself.

### 9. `publish-image.sh` retags whatever image `.env` names with the new customer build
- Where: scripts/publish-image.sh:34,40-41; docker-compose.yml:13
- Severity: medium
- Trigger: The repo `.env` has `DOCKING_PRO_IMAGE=docking-pro:1.0.2` while VERSION is 1.0.4. The script tags `docking-pro:1.0.4` from the shell variable, but `docker compose build` reads `.env` and tags the 1.0.4 customer-mode build as `docking-pro:1.0.2`. A later 1.0.2 rollback or re-save on this machine then ships 1.0.4 code.
- Evidence:
  - `IMAGE="${DOCKING_PRO_IMAGE:-docking-pro:${VERSION}}"`
  - `docker compose build --build-arg DOCKING_PRO_BUILD_MODE=customer`
  - compose: `image: ${DOCKING_PRO_IMAGE:-docking-pro:1.0.4}`; `.env`: `DOCKING_PRO_IMAGE=docking-pro:1.0.2`
- Confidence: confirmed by trace (happens on the next CPU publish from this tree; not run).
- Fix idea: Drop the `compose build` line, or run it with `DOCKING_PRO_IMAGE="${IMAGE}"` exported.

### 10. With GPU on, the compose resolver picks the customer GPU file even in the dev tree
- Where: scripts/resolve-compose-file.py:117-122; scripts/verify-release.sh:29-31; .github/workflows/ci.yml:264
- Severity: medium
- Trigger: In the repo, where both GPU compose files exist, `DOCKING_PRO_GPU=1` or `--gpu` always returns `docker-compose.customer.gpu.yml`. A dev `--gpu` launch therefore gets the customer stack (pinned image, `DOCKING_PRO_DEPLOY=customer`, no source mounts). `verify-release.sh` fails its GPU step. CI misses this because it only greps the output for "gpu".
- Evidence:
  - `if (root / CUSTOMER_GPU).is_file():` / `return CUSTOMER_GPU` (before any `is_dev_mode` check)
  - `[[ "${gpu_cf}" == "docker-compose.gpu.yml" ]] || fail "GPU resolver returned ${gpu_cf}"`
- Confidence: confirmed.
- Fix idea: In GPU mode, return `docker-compose.gpu.yml` first when `is_dev_mode(root)` is true, and make CI assert the exact file name.

### Below the cut (verified as far as reading goes, but less severe or not run)
- open.bat:264-272: `:fail` expands `%~2` inside an `if (...)` block. Port-conflict messages contain `)` (`(!PORT_CONTAINER!)`, `(PID ...)`), which closes the block early, so the window can close without showing the error. Plausible.
- open.bat:82-83: the 5 GB disk guard compares byte counts above 2^31 with cmd `IF ... LSS`. cmd's numeric IF is 32-bit, so the guard is unreliable. Plausible.
- start.bat:122-123: `set DOCKING_PRO_ROOT=%CD%` inside an `if (...)` block breaks on install paths containing `)`. Plausible.
- backup-projects.bat:14,20: `%DEST%` sits inside a single-quoted PowerShell string, so the backup always fails when the install path has an apostrophe (`O'Brien`). Plausible.
- assert-customer-pack.sh:125: the Ed25519 needle `Ed25519PublicKey` also matches the `cryptography` package, so the stale-HMAC-image check can pass on any image. Plausible (unproven: whether old images also contained `cryptography`).
- docker-compose.dev-host.yml:5-8: the dev fallback sets host networking with `DOCKING_PRO_API_BIND=0.0.0.0`, which exposes the dev API on the LAN. Dev only.

Dropped during verification: 1 (update-from-pack.sh:77, where `docker compose down ... || true` was said to leave the Streamlit container running; that was not shown).
