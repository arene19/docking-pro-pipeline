# Install and update, end to end — 2026-12-28

**Question:** can a lab install the Pro pack cleanly, and can that install safely take the next version?

**Answer, short:**
- **Install:** yes.
- **Update:** yes, by the pack-to-pack route (`update-from-pack.bat`).
- **In the app:** the app finds and checks a new version and refuses forged ones, but it cannot install the update itself.
- **The gap:** today's release tooling cannot announce a new pack-based version at all (finding 1).

Run on the owner's Windows 11 box, Docker Desktop, from main `744f48d` (tested from a Windows checkout of it, not a fresh clone). CI is off until 2027-01-01, so everything here was run locally and nothing was uploaded. The private update key was read from `vendor.env` where it sits; it was never copied. No manifest went to the public update address.

## What was run

| Step | How | Result |
|---|---|---|
| Clean install | Copied `release/docking-pro-pro-v1.0.4` (the 28-Dec rebuild) into a fresh folder, minus the GPU tar. Removed the `docking-pro:1.0.4` image tag. Ran the pack's `open.bat` (`ARENE_SILENT=1`). | `open.bat` loaded the image from the pack's tar. The loaded image ID `6fb55366…` matched the build. Health was OK after **78 s**. |
| Docking on 1.0.4 | `POST /jobs`: aspirin into 6WV3 (VKORC1), Vina, rigid, with the pack's API key. | `completed` in 21 s, best score **−6.89 kcal/mol**. |
| Second pack | `update-customer.sh 1.0.5 --tier=pro` on WSL, from a worktree of `744f48d`. CPU image only. | Image smoke **PASS**, `assert-customer-pack` **PASS**. The first attempt failed after the image was saved: `check_release_secrets.py` got `FileNotFoundError` from `getcwd`. That was most likely my own WSL process writing `scripts/__pycache__` in the same tree. The rerun passed, so this is not a product finding. |
| Signed manifest | `build_update_manifest.py 1.0.5` with a code payload (the app layer of the 1.0.5 tree) and the vendor key. Verified with `update_signing.py verify --public-key SHIPPED_PUBLIC_KEY`. | Signature good against the key 1.0.4 ships. |
| Serving | A local HTTPS server (`python:3.11-slim`, port 8443) at `https://host.docker.internal:8443/`, with a throwaway test CA. The CA was added to the install container's trust store. That edit is the one change to the install made only for the test. `update_manifest_url` was set in the install's `config/product.yaml`. | — |
| Upgrade | The install's own `update-from-pack.bat <1.0.5 pack>`, then `open.bat`. | 1.0.4 → 1.0.5 in **56 s**. The container now runs `docking-pro:1.0.5`, and `/app/VERSION` is 1.0.5. Same install ID. `.env` changed in `DOCKING_PRO_IMAGE` only, with a backup kept. Runs and results were kept. |
| Docking on 1.0.5 | The same job. | `completed` in 21 s, **−6.89 kcal/mol** (identical). The run from before the upgrade is still listed. |

### Discovery and verification through the app's own route (`POST /ui/product/update-check`)

| Manifest served | 1.0.4 install said |
|---|---|
| Signed by the vendor key, 1.0.5 | `ok`, verified, **update available 1.0.4 → 1.0.5** |
| Signed by a throwaway key | refused: *the signature does not match this manifest* |
| Unsigned | refused: *the manifest is not signed* |
| Signed, then `latest_version` changed | refused: *the signature does not match this manifest* |
| Good manifest, server cert from an untrusted CA | refused: *CERTIFICATE_VERIFY_FAILED* |
| Nothing at the address | error: *HTTP 404* |
| (after the upgrade) the good manifest | `ok`, verified, `update_available: false`, current 1.0.5 |
| (after the upgrade) throwaway-key manifest | refused |

### The in-app apply path (`updates.client.update_from_manifest`), run inside the installed 1.0.4 container

A Docker install has neither `/opt/arene` nor the `/app` symlinks this code swaps. So that layout was built under `/tmp/e2e` from the running install's own `/app`. Real in this test: the manifests, HTTPS and certificate checking, the download, the size and SHA-256 checks, the base gate, unpacking, the symlink swap and rollback. Simulated: restart was a no-op, and the health check was "the new layer's `docking_pro.api.server` imports and `VERSION` is 1.0.5". The applied-update note was redirected to `/tmp`.

| Case | Result | Layout after |
|---|---|---|
| Docker install as shipped (no base hash recorded) | refused: *records no base hash* | untouched |
| Throwaway-key / unsigned / tampered manifest | refused before any download | untouched |
| Payload one byte longer than signed | refused: *larger than the … bytes the manifest promised* | untouched |
| Payload same size, one byte flipped | refused: *its SHA-256 is b4447718…, not 457ee64f…* | untouched |
| Signed manifest with an `http://` payload URL | refused: *not an HTTPS address* | untouched |
| Base hash mismatch | refused: *built for a different base* | untouched |
| New layer fails its health check | refused, **rolled back to 1.0.4** | `src → 1.0.4` |
| Good | **applied** | `src → 1.0.5`, 1.0.4 kept for rollback |
| Same manifest again | `up_to_date` | unchanged |

## Findings

1. **A pack-based (Docker) release cannot be announced to installed labs.** `build_update_manifest.py` refuses a manifest with no payloads (*"No payloads. A manifest with nothing to download is not a release."*, run). `release.sh` stops at "Update payloads" when no `.areneupdate` exists (read). Payloads are only `code`, `desktop` and `full`, and all three need the route-B no-Docker install to exist. So with today's tooling, the owner cannot tell a lab running the beta pack "1.0.5 is out". The app side is ready, and the release side is the gap. One way to close it, which is a decision and not done here: a manifest with no payloads but with a `download_url` to the pack, made by its own release step.
2. **The update banner has no download link.** The app shows `download_url`, but `build_update_manifest.py` never writes one. Verified: every check above returned `download_url: null`. Even once finding 1 is closed, a lab would be told a version exists without being told where to get it, unless the notes page says so.
3. **The app cannot install an update on a Docker install.** There is no apply route, and the code applier refuses an install that records no base hash. That is correct behaviour, not a bug. But it means "update in place" does not exist for the beta: updating is the lab running `update-from-pack.bat`, which works.
4. **A pack built from a Windows git checkout ships CRLF YAML.** `core.autocrlf=true` turned `config/default.yaml` into CRLF in the 1.0.5 pack. The 1.0.4 copy in the install was LF and had never been edited, yet `update-from-pack.bat` reported *"The new pack changes config\default.yaml: your copy was kept"* and wrote a `.pack-1.0.5` copy. The two are identical apart from line endings. Harmless in practice, but every upgrade will tell labs their config conflicts. Two possible fixes: add `*.yaml text eol=lf` to `.gitattributes`, or build only from a WSL-native clone. The same message names the copy as the literal `FILE.pack-1.0.5` (`update-from-pack.bat:222`) rather than `default.yaml.pack-1.0.5`.
5. **Every version bump reinstalls all Python dependencies.** The Dockerfile copies `VERSION` into the `python-deps` stage (`Dockerfile:98`), so the `pip install` layer cache is lost on every release. Observed: the 1.0.5 build reran the whole `pip install` step. Builds are slower than they need to be. For route B it also matters that pip output is not byte-reproducible. A base hash taken over a rootfs that includes that layer would then change every release, and code updates would always fall back to `full`. That route-B consequence is inferred, not tested.
6. **The update check accepts an `http://` manifest address.** `_http_url` passes `http://…` (run). The signature still protects the content. But over plain http, someone on the path could keep serving an older signed manifest, or none, without being detected. Payload downloads are already HTTPS-only. Restricting the manifest address to HTTPS too would be consistent.
7. **Small items:**
   - **Quickstart example fails on a fresh install:** `docs/API_QUICKSTART.md`'s example `station_id: "Protein_A"` fails with E3023 on a fresh install. It works without `station_id`.
   - **Update-check log lines carry an old run ID:** they are tagged `[run_20261228_092630]`, the ID of the last docking run. The run context is not cleared after a run.
   - **ADMET LogP for aspirin reads −0.03,** where neutral aspirin's Crippen LogP is about 1.3. This is probably computed on the ionised pH 7.4 form while labelled LogP. Not investigated.
   - **The test-built 1.0.5 pack has no Windows exe,** because the fresh worktree had no desktop build, and its Linux bins are named 1.0.4. `assert-customer-pack` passed anyway. It does not check that the Windows exe is there or that bin names match the version.

## Not covered

- **GPU:** the GPU image and GPU upgrade were not tested; only the CPU tar went into the test install.
- **The Windows exe:** the desktop exe and SmartScreen were not exercised. `open.bat` was run with `ARENE_SILENT=1` from a non-interactive shell, so no browser opened. Its `timeout` wait printed "Input redirection is not supported", which happens only in this kind of shell, not when a lab double-clicks.
- **The real update host:** nothing was published, so `SHIPPED_MANIFEST_URL` (GitHub Releases) and its TLS chain were not reached.
- **The in-app apply test was not a real install:** it used a hand-built layout, not a real route-B distro.

The test install, server, certificates, 1.0.5 image, pack and worktree were removed afterwards. `docking-pro:1.0.4` was left re-loaded from the pack tar, with the same image ID as before.
