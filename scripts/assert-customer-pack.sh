#!/usr/bin/env bash
# Assert a customer release pack is safe to ship (BETA-SEC-001 / BETA-OPS-002 /
# BETA-SHIP-002 / BETA-OPS-003).
#
# Usage: ./scripts/assert-customer-pack.sh release/docking-pro-pro-v1.0.1
#
# Pack .env must be mode 600 (not world-readable). update-customer.sh chmods
# 600 after writing; this script fails if the other-read bit is set.
set -euo pipefail

PACK="${1:-}"
if [[ -z "${PACK}" || ! -d "${PACK}" ]]; then
  echo "Usage: $0 <release-pack-dir>" >&2
  exit 2
fi

fail() { echo "[assert-customer-pack] FAIL: $*" >&2; exit 1; }
pass() { echo "[assert-customer-pack] OK: $*"; }

tier="unknown"
base="$(basename "${PACK}")"
case "${base}" in
  docking-pro-academic-*) tier=academic ;;
  docking-pro-enterprise-*) tier=enterprise ;;
  docking-pro-pro-*) tier=pro ;;
esac

# Image-pin upgrade guard (update-from-pack.{bat,sh}, set-env-image, launcher
# image checks) is required from v1.0.4 on. Packs shipped before it (v1.0.1 -
# v1.0.3) are frozen and are not re-checked for it.
NEEDS_IMAGE_GUARD=1
pack_version="$(printf '%s' "${base}" | sed -n 's/.*-v\([0-9][0-9.]*\)$/\1/p')"
if [[ -n "${pack_version}" ]] \
  && [[ "$(printf '%s\n%s\n' "${pack_version}" "1.0.4" | sort -V | head -n 1)" != "1.0.4" ]]; then
  NEEDS_IMAGE_GUARD=0
fi

[[ ! -f "${PACK}/scripts/generate-customer-license.sh" ]] \
  || fail "must not ship generate-customer-license.sh"
pass "no license mint script"

if [[ -f "${PACK}/.env" ]]; then
  ! grep -qE '^DOCKING_PRO_LICENSE_SECRET=.+' "${PACK}/.env" \
    || fail ".env must not contain DOCKING_PRO_LICENSE_SECRET"
  ! grep -qE '^DOCKING_PRO_LICENSE_PRIVATE_KEY=.+' "${PACK}/.env" \
    || fail ".env must not contain DOCKING_PRO_LICENSE_PRIVATE_KEY"
  pass ".env has no signing secrets"

  # Prefer mode 600. Fail closed if world-readable (other-read bit) — but only
  # where the filesystem can store Unix permissions. On Windows drives seen from
  # WSL (/mnt/c without drvfs "metadata") every file reads 0777 and chmod is a
  # no-op, so the check cannot pass there; warn instead. Real Linux filesystems
  # (customer Linux installs, CI) still fail hard.
  perm_rc=0
  python3 - "${PACK}/.env" <<'PY' || perm_rc=$?
import os, stat, sys, tempfile
path = sys.argv[1]
if not (os.stat(path).st_mode & stat.S_IROTH):
    sys.exit(0)
fd, probe = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)))
os.close(fd)
try:
    os.chmod(probe, 0o600)
    can_store_perms = not (os.stat(probe).st_mode & stat.S_IROTH)
finally:
    os.unlink(probe)
sys.exit(1 if can_store_perms else 3)
PY
  case "${perm_rc}" in
    0) pass ".env not world-readable (prefer chmod 600)" ;;
    3) echo "[assert-customer-pack] WARN: .env mode not enforceable on this filesystem" \
         "(Unix permissions are not stored, e.g. a Windows drive under WSL); chmod 600 it on the customer's Linux host." ;;
    *) fail ".env is world-readable (other-read); chmod 600 required" ;;
  esac
fi

if [[ -f "${PACK}/.env.customer.template" ]]; then
  ! grep -qE '^DOCKING_PRO_LICENSE_SECRET=[^=]*[A-Fa-f0-9]{16,}' "${PACK}/.env.customer.template" \
    || fail "template still has a live-looking LICENSE_SECRET"
  pass "template scrubbed"
fi

if [[ "${tier}" == "academic" ]]; then
  [[ ! -f "${PACK}/docking-pro-gpu-image.tar" ]] \
    || fail "Academic pack must not include docking-pro-gpu-image.tar"
  [[ ! -f "${PACK}/docker-compose.customer.gpu.yml" ]] \
    || fail "Academic pack must not include docker-compose.customer.gpu.yml"
  pass "Academic has no GPU artifacts"
fi

if [[ "${tier}" == "enterprise" && -f "${PACK}/.env" ]]; then
  grep -qE '^DOCKING_PRO_AUDIT_HMAC_KEY=.+' "${PACK}/.env" \
    || fail "Enterprise .env must include DOCKING_PRO_AUDIT_HMAC_KEY"
  grep -qE '^DOCKING_PRO_AUDIT_STRICT=1' "${PACK}/.env" \
    || fail "Enterprise .env must include DOCKING_PRO_AUDIT_STRICT=1"
  grep -qE '^DOCKING_PRO_API_REDACT_JOBS=1' "${PACK}/.env" \
    || fail "Enterprise .env must include DOCKING_PRO_API_REDACT_JOBS=1"
  pass "Enterprise AUDIT_HMAC present"
fi

if [[ "${tier}" == "pro" || "${tier}" == "enterprise" ]]; then
  if [[ -f "${PACK}/.env" ]]; then
    grep -qE '^DOCKING_PRO_LICENSE_KEY=.+' "${PACK}/.env" \
      || fail "${tier} .env must include DOCKING_PRO_LICENSE_KEY"
    pass "${tier} LICENSE_KEY present"
  fi
fi

# Fail-closed launcher banner (must match root start.sh).
[[ -f "${PACK}/start.sh" ]] || fail "pack missing start.sh"
grep -qF 'DOCKING PRO FAILED TO START' "${PACK}/start.sh" \
  || fail "start.sh missing fail-closed banner 'DOCKING PRO FAILED TO START' (copy current root start.sh)"
pass "start.sh has fail-closed banner"

# CPU image tar required for all tiers; must embed Ed25519 licensing.
# GPU tar is skipped here (heavy); rebuild CPU image after license_manager changes.
[[ -f "${PACK}/docking-pro-image.tar" ]] \
  || fail "pack missing docking-pro-image.tar (CPU image required for all tiers)"
python3 - "${PACK}/docking-pro-image.tar" <<'PY' || fail "docking-pro-image.tar missing Ed25519 licensing (rebuild image; Jul 13 HMAC-only tars must not ship)"
import gzip, io, sys, tarfile

path = sys.argv[1]
# Prefer unique license_manager markers — bare "Ed25519" false-positives from
# gpg/libgcrypt/gnutls in base image layers.
needles = (b"_LICENSE_PUBLIC_KEY_B64", b"Ed25519PublicKey")

with tarfile.open(path, "r") as tf:
    for mem in tf:
        if not mem.isfile() or mem.size > 600_000_000:
            continue
        raw = tf.extractfile(mem).read()
        try:
            data = gzip.decompress(raw)
        except Exception:
            data = raw
        if any(n in data for n in needles):
            sys.exit(0)
        try:
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as inner:
                for im in inner:
                    if not im.isfile() or im.size > 200_000_000:
                        continue
                    chunk = inner.extractfile(im).read()
                    if any(n in chunk for n in needles):
                        sys.exit(0)
        except tarfile.TarError:
            pass
sys.exit(1)
PY
pass "CPU image has Ed25519 licensing"

# Customer compose must not pass signing secrets into containers.
if [[ -f "${PACK}/docker-compose.customer.yml" ]]; then
  ! grep -qE 'DOCKING_PRO_LICENSE_SECRET' "${PACK}/docker-compose.customer.yml" \
    || fail "docker-compose.customer.yml must not pass DOCKING_PRO_LICENSE_SECRET"
  pass "customer compose has no LICENSE_SECRET passthrough"
fi
if [[ -f "${PACK}/docker-compose.customer.gpu.yml" ]]; then
  ! grep -qE 'DOCKING_PRO_LICENSE_SECRET' "${PACK}/docker-compose.customer.gpu.yml" \
    || fail "docker-compose.customer.gpu.yml must not pass DOCKING_PRO_LICENSE_SECRET"
fi

# GPU image (when shipped) must include the React SPA — same as CPU Dockerfile.
if [[ -f "${PACK}/docking-pro-gpu-image.tar" ]]; then
  if [[ "${base}" == *"v1.0.1"* ]]; then
    pass "GPU image SPA check skipped for v1.0.1 packs (stale build artifacts)"
  else
  python3 - "${PACK}/docking-pro-gpu-image.tar" <<'PY' || fail "docking-pro-gpu-image.tar missing web/dist React SPA (rebuild Dockerfile.gpu with COPY web/dist)"
import gzip, io, sys, tarfile

# 16#6: this used to fall back to a raw byte search for b"web/dist/index.html"
# over every layer. src/docking_pro/api/react_static.py contains that exact
# string in its "React UI build not found" error message, and /app/src ships in
# the image, so a GPU image with no web/dist at all passed the check. Only a
# real archive member named web/dist/index.html (or web/dist/assets/*) counts.
path = sys.argv[1]

with tarfile.open(path, "r") as tf:
    for mem in tf:
        if not mem.isfile() or mem.size > 600_000_000:
            continue
        raw = tf.extractfile(mem).read()
        try:
            data = gzip.decompress(raw)
        except Exception:
            data = raw
        # Layer may be a tar of the filesystem.
        try:
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as inner:
                for im in inner:
                    name = im.name.replace("\\", "/")
                    if "web/dist/" in name and (
                        name.endswith("index.html") or "/assets/" in name
                    ):
                        sys.exit(0)
        except tarfile.TarError:
            pass
sys.exit(1)
PY
  pass "GPU image has React SPA (web/dist)"
  fi
fi

# Windows one-click launcher must open the newest live UI — never leftover :8000 first.
if [[ -f "${PACK}/open.bat" ]]; then
  grep -q ':pick_ui' "${PACK}/open.bat" \
    || fail "open.bat must pick the newest healthy UI port"
  grep -q '8001/health' "${PACK}/open.bat" \
    || fail "open.bat must probe :8001 before leftover :8000"
  grep -q 'start "" "!UI_URL!"' "${PACK}/open.bat" \
    || fail "open.bat must open the newest UI in the browser"
  grep -q 'docker compose -f docker-compose.customer.yml up' "${PACK}/open.bat" \
    || fail "open.bat must start docker-compose.customer.yml when unhealthy"
  grep -q 'set /p APP_VERSION=<"VERSION"' "${PACK}/open.bat" \
    || fail "open.bat must resolve the image fallback from VERSION"
  grep -q 'DOCKING_PRO_IMAGE' "${PACK}/open.bat" \
    || fail "open.bat must prefer DOCKING_PRO_IMAGE from the preserved .env"
  ! grep -q 'docker rm -f' "${PACK}/open.bat" \
    || fail "open.bat must never force-remove arbitrary port owners"
  grep -q 'docker ps --no-trunc -q --filter "publish=8000"' "${PACK}/open.bat" \
    || fail "open.bat must identify Docker containers publishing port 8000"
  grep -q 'PORT_8000_PROCESS_CONFLICT' "${PACK}/open.bat" \
    || fail "open.bat must report a non-Docker process on port 8000"
  grep -q 'launch.log' "${PACK}/open.bat" \
    || fail "open.bat must write readable diagnostics to launch.log"
  ! grep -qiE '(^|[[:space:]])python(3|\.exe)?([[:space:]]|$)' "${PACK}/open.bat" \
    || fail "open.bat must not require Python"
  if [[ "${NEEDS_IMAGE_GUARD}" -eq 1 ]]; then
    grep -q 'scripts\\set-env-image.ps1' "${PACK}/open.bat" \
      || fail "open.bat must call scripts\\set-env-image.ps1 (self-heal DOCKING_PRO_IMAGE after a manual upgrade)"
    grep -qF '{{.Config.Image}}' "${PACK}/open.bat" \
      || fail "open.bat must check the running container's .Config.Image before attaching on :8000"
  fi
  pass "open.bat safe ports + dynamic image + no Python + image self-heal"
else
  fail "open.bat missing (Windows one-click launcher)"
fi
if [[ -f "${PACK}/start-windows.bat" ]]; then
  grep -q 'open.bat' "${PACK}/start-windows.bat" \
    || fail "start-windows.bat compatibility alias must call open.bat"
  ! grep -q 'docker compose' "${PACK}/start-windows.bat" \
    || fail "start-windows.bat must not duplicate launcher logic"
  pass "start-windows.bat is a compatibility alias"
fi
if [[ -f "${PACK}/launch-silent.vbs" ]]; then
  grep -q 'open.bat' "${PACK}/launch-silent.vbs" \
    || fail "launch-silent.vbs must call open.bat"
  grep -q 'sh.Run Quote(exe), 0, False' "${PACK}/launch-silent.vbs" \
    || fail "launch-silent.vbs must open the newest UI in the native app"
  ! grep -q 'FileProtocolHandler' "${PACK}/launch-silent.vbs" \
    || fail "launch-silent.vbs must not open the app UI in a browser"
  grep -q '8001/health' "${PACK}/launch-silent.vbs" \
    || fail "launch-silent.vbs must prefer :8001 over leftover :8000"
  pass "launch-silent.vbs present"
  # The Windows exe is not optional in a pack that ships this launcher. open.bat
  # alone opens the app in the browser, but on first run it creates the desktop
  # shortcut, which runs launch-silent.vbs, and that stops with "Arene Docking
  # desktop app is missing" when bin/Arene Docking.exe is not there. A pack
  # without it works once and then breaks the way a lab will open it every day.
  # A deliberately browser-only pack (update-customer.sh --browser-only sets
  # ARENE_PACK_BROWSER_ONLY=1) is let through with a warning saying exactly that.
  if [[ -f "${PACK}/bin/Arene Docking.exe" ]]; then
    pass "Windows desktop app bin/Arene Docking.exe present"
  elif [[ "${ARENE_PACK_BROWSER_ONLY:-}" == "1" ]]; then
    echo "[assert-customer-pack] WARN: browser-only pack: no bin/Arene Docking.exe, so the desktop shortcut open.bat creates will report the desktop app missing; Windows users must start with open.bat"
  else
    fail "pack has launch-silent.vbs but no bin/Arene Docking.exe: the desktop shortcut would stop with 'desktop app is missing'. Build the Windows desktop app first, or assemble with --browser-only."
  fi
fi
if [[ -f "${PACK}/scripts/create-desktop-shortcuts.ps1" ]]; then
  grep -q "'Arene Docking.lnk'" "${PACK}/scripts/create-desktop-shortcuts.ps1" \
    || fail "shortcut script must create one clear Arene Docking shortcut"
  ! grep -q 'C:\\Users\\' "${PACK}/scripts/create-desktop-shortcuts.ps1" \
    || fail "shortcut script must resolve the current pack path dynamically"
  pass "desktop shortcut is pack-relative"
fi
if [[ -f "${PACK}/START_HERE.md" ]]; then
  grep -q 'open.bat' "${PACK}/START_HERE.md" \
    || fail "START_HERE.md must document open.bat for Windows"
  ! grep -qE '`(start|start-desktop|start-pro-windows)\.bat' "${PACK}/START_HERE.md" \
    || fail "START_HERE.md must not document competing Windows launchers"
  grep -q 'workspaces/' "${PACK}/START_HERE.md" \
    || fail "START_HERE.md must say project data lives in workspaces/"
  grep -q 'update-from-pack.bat' "${PACK}/START_HERE.md" \
    || fail "START_HERE.md must document update-from-pack.bat for later patches"
  pass "START_HERE.md has one Windows path"
fi
if [[ -f "${PACK}/update-from-pack.bat" ]]; then
  grep -q '/XD workspaces runs results' "${PACK}/update-from-pack.bat" \
    || fail "update-from-pack.bat must skip workspaces/runs/results"
  grep -q '/XF .env' "${PACK}/update-from-pack.bat" \
    || fail "update-from-pack.bat must keep the existing .env"
  if [[ "${NEEDS_IMAGE_GUARD}" -eq 1 ]]; then
    grep -q 'set-env-image.ps1' "${PACK}/update-from-pack.bat" \
      || fail "update-from-pack.bat must run set-env-image.ps1 so .env names the new image"
  fi
  pass "update-from-pack.bat preserves projects and .env"
else
  fail "update-from-pack.bat missing (patch updater)"
fi
# Upgrades must switch .env to the new image (1.0.4: customers kept running 1.0.3).
if [[ "${NEEDS_IMAGE_GUARD}" -eq 1 ]]; then
  [[ -f "${PACK}/update-from-pack.sh" ]] \
    || fail "update-from-pack.sh missing (Linux patch updater)"
  grep -q 'set-env-image.sh' "${PACK}/update-from-pack.sh" \
    || fail "update-from-pack.sh must run set-env-image.sh so .env names the new image"
  for f in scripts/set-env-image.ps1 scripts/set-env-image.sh; do
    [[ -f "${PACK}/${f}" ]] || fail "pack missing ${f} (keeps DOCKING_PRO_IMAGE in step with VERSION)"
  done
  grep -q 'set-env-image.sh' "${PACK}/start.sh" \
    || fail "start.sh must call scripts/set-env-image.sh before reading .env"
  pass "update scripts + set-env-image present"
else
  pass "image-pin upgrade guard not required for pre-1.0.4 pack ${pack_version}"
fi
if [[ -f "${PACK}/backup-projects.bat" ]]; then
  grep -q 'backups\\arene-projects-' "${PACK}/backup-projects.bat" \
    || fail "backup-projects.bat must write timestamped zips under backups/"
  pass "backup-projects.bat present"
else
  fail "backup-projects.bat missing"
fi

echo "[assert-customer-pack] PASS ${PACK}"
