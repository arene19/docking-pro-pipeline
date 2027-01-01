#!/usr/bin/env bash
# Vendor release helper: bump VERSION, publish image, assemble customer bundle folder(s).
#
# One Docker image contains fixes for all tiers — tier is selected via .env
# (DOCKING_PRO_TIER + license key). Use --all-tiers to ship academic, pro, and
# enterprise folders from the same image build.
set -euo pipefail
# Resolved BEFORE the cd: a relative $0 no longer points at this folder after it,
# which made the +12m helper unfindable unless run from the repo root (#219).
_HERE="$(cd "$(dirname "$0")" && pwd)"
cd "${_HERE}/.."

VERSION=""
CUSTOMER_TIER="academic"
BROWSER_ONLY=0
ALL_TIERS=0
SKIP_IMAGE_BUILD=0
WITH_GPU=0
MAINTENANCE_END=""

for arg in "$@"; do
  case "$arg" in
    --tier=*) CUSTOMER_TIER="${arg#--tier=}" ;;
    --browser-only) BROWSER_ONLY=1 ;;
    --all-tiers) ALL_TIERS=1 ;;
    --skip-image) SKIP_IMAGE_BUILD=1 ;;
    --with-gpu) WITH_GPU=1 ;;
    --maintenance-end=*) MAINTENANCE_END="${arg#--maintenance-end=}" ;;
    --help|-h)
      echo "Usage: $0 [VERSION] [--tier=academic|pro|enterprise] [--all-tiers] [--browser-only] [--skip-image] [--with-gpu] [--maintenance-end=YYYY-MM-DD|+12m]"
      echo ""
      echo "  --maintenance-end=DATE  Last date these customers may install a NEW release."
      echo "                A relative window is resolved for you: +12m (the house"
      echo "                standard), +2y, +90d."
      echo "                Required whenever a Pro or Enterprise pack is cut. Their tier"
      echo "                never expires -- it comes from the signature -- so this governs"
      echo "                paid updates only. There is deliberately no default."
      echo "  --all-tiers   Build release/docking-pro-{academic,pro,enterprise}-vVERSION/"
      echo "  --skip-image  Assemble bundles only (image tar must already exist)"
      echo "  --with-gpu    Also build/ship docking-pro-gpu-image.tar + customer GPU compose"
      echo ""
      echo "  SKIP_IMAGE_FORCE=1  Allow --skip-image when license_manager.py is newer than the tar"
      exit 0
      ;;
    *)
      if [[ -z "${VERSION}" ]]; then
        VERSION="${arg}"
      fi
      ;;
  esac
done

if [[ -z "${VERSION}" ]]; then
  VERSION="$(tr -d ' \n\r' < VERSION 2>/dev/null || echo "1.0.0")"
fi

# Checked HERE, before VERSION is rewritten and before any launcher is generated,
# so a refusal leaves the tree exactly as it found it. A check placed after the
# first side effect would stop the build having already bumped VERSION.
if [[ "${ALL_TIERS}" -eq 1 || "${CUSTOMER_TIER}" != "academic" ]]; then
  if [[ -z "${MAINTENANCE_END}" ]]; then
    echo "[update-customer] ERROR: --maintenance-end=YYYY-MM-DD is required when a Pro or" >&2
    echo "  Enterprise pack is cut. It is the last date these customers may install a NEW" >&2
    echo "  release; their tier itself never expires. Every pack cut before this check" >&2
    echo "  carried a window ending 2099-12-31, because the mint inherited a default that" >&2
    echo "  no operator had chosen and no flag could override." >&2
    echo "  Nothing has been changed. Re-run with, for example, --maintenance-end=+12m" >&2
    exit 2
  fi
  # A relative window (+12m) is resolved by the shared helper when this script
  # sits in a checkout. It is sourced CONDITIONALLY because the script is also
  # copied out on its own -- an unconditional source made a missing sibling kill
  # it with exit 1 before any of its own validation ran. A literal date therefore
  # behaves identically with or without the helper, and a relative one says so
  # rather than being reported as a malformed date.
  if [[ -r "${_HERE}/lib/maintenance_window.sh" ]]; then
    source "${_HERE}/lib/maintenance_window.sh"
    MAINTENANCE_END="$(resolve_maintenance_end "${MAINTENANCE_END}")" || exit 2
  elif [[ "${MAINTENANCE_END}" == +* ]]; then
    echo "[update-customer] ERROR: '${MAINTENANCE_END}' is a relative window, and" >&2
    echo "  scripts/lib/maintenance_window.sh is not beside this script." >&2
    echo "  Pass a literal YYYY-MM-DD, or run it from a full checkout." >&2
    exit 2
  fi

  if [[ ! "${MAINTENANCE_END}" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]]; then
    echo "[update-customer] ERROR: --maintenance-end must be YYYY-MM-DD, got '${MAINTENANCE_END}'" >&2
    echo "  A relative window such as +12m is accepted too and is resolved for you." >&2
    echo "  Nothing has been changed." >&2
    exit 2
  fi
  # The shape is not the date. 2028-02-31 matches the pattern above, and
  # datetime.fromisoformat refuses it -- which makes the signed key grant NO tier,
  # so the pack assembles, passes assert-customer-pack, and the install then
  # refuses to start. Ask the calendar, not the regex.
  normalised="$(date -d "${MAINTENANCE_END}" +%Y-%m-%d 2>/dev/null || true)"
  if [[ "${normalised}" != "${MAINTENANCE_END}" ]]; then
    echo "[update-customer] ERROR: --maintenance-end '${MAINTENANCE_END}' is not a real" >&2
    echo "  calendar date. A key signed with it verifies as no tier at all, so the pack" >&2
    echo "  would assemble and then refuse to start. Nothing has been changed." >&2
    exit 2
  fi
  today="$(date -u +%Y-%m-%d)"
  if [[ "${MAINTENANCE_END}" < "${today}" ]]; then
    echo "[update-customer] ERROR: --maintenance-end '${MAINTENANCE_END}' is already past" >&2
    echo "  (today is ${today} UTC). A pack whose update window closed before it was cut" >&2
    echo "  contradicts itself. Nothing has been changed." >&2
    exit 2
  fi
fi

IMAGE="${DOCKING_PRO_IMAGE:-docking-pro:${VERSION}}"
export DOCKING_PRO_IMAGE="${IMAGE}"

info() { echo "[update-customer] $*"; }

echo "${VERSION}" > VERSION

# Keep dev + release launcher names in sync with VERSION.
./scripts/generate-tier-launchers.sh

if [[ "${SKIP_IMAGE_BUILD}" -eq 0 ]]; then
  info "Publishing Docker image ${IMAGE}..."
  DOCKING_PRO_IMAGE="${IMAGE}" ./scripts/publish-image.sh
  if [[ "${WITH_GPU}" -eq 1 ]]; then
    info "Publishing GPU Docker image docking-pro-gpu:${VERSION}..."
    DOCKING_PRO_IMAGE="docking-pro-gpu:${VERSION}" ./scripts/publish-image.sh --gpu
  fi
elif [[ ! -f "docking-pro-image.tar" ]]; then
  echo "[update-customer] ERROR: --skip-image set but docking-pro-image.tar is missing" >&2
  exit 1
else
  # Refuse stale image when license code is newer (BETA-SHIP-002).
  # Override only with SKIP_IMAGE_FORCE=1 (loud warn).
  _lm="src/docking_pro/licensing/license_manager.py"
  if [[ -f "${_lm}" && "${_lm}" -nt "docking-pro-image.tar" ]]; then
    if [[ "${SKIP_IMAGE_FORCE:-}" == "1" ]]; then
      echo "[update-customer] WARN: ${_lm} is newer than docking-pro-image.tar — shipping stale image (SKIP_IMAGE_FORCE=1)" >&2
    else
      echo "[update-customer] ERROR: ${_lm} is newer than docking-pro-image.tar" >&2
      echo "  Rebuild the image (omit --skip-image) so packs embed Ed25519 licensing." >&2
      echo "  To override (not recommended): SKIP_IMAGE_FORCE=1 $0 $*" >&2
      exit 1
    fi
  fi
fi
if [[ "${WITH_GPU}" -eq 1 && ! -f "docking-pro-gpu-image.tar" ]]; then
  echo "[update-customer] ERROR: --with-gpu set but docking-pro-gpu-image.tar is missing" >&2
  echo "  Build it with: DOCKING_PRO_IMAGE=docking-pro-gpu:${VERSION} ./scripts/publish-image.sh --gpu" >&2
  exit 1
fi
if [[ "${WITH_GPU}" -eq 1 && ! -f "docker-compose.customer.gpu.yml" ]]; then
  echo "[update-customer] ERROR: --with-gpu set but docker-compose.customer.gpu.yml is missing" >&2
  exit 1
fi

_write_scrubbed_env_template() {
  local tier="$1"
  local dest="$2"
  local src=".env.customer.${tier}"
  if [[ ! -f "${src}" ]]; then
    return 0
  fi
  # Keep comments/structure; replace secret values with placeholders.
  # Never leave live LICENSE_SECRET in customer templates (KEY-only).
  sed -E \
    -e 's/^(DOCKING_PRO_LICENSE_KEY)=.*/\1=REPLACE_WITH_VENDOR_LICENSE_KEY/' \
    -e 's/^(DOCKING_PRO_API_KEY)=.*/\1=REPLACE_WITH_CUSTOMER_API_KEY/' \
    -e 's/^(DOCKING_PRO_AUDIT_HMAC_KEY)=.*/\1=REPLACE_WITH_AUDIT_HMAC_KEY/' \
    -e 's/^(DOCKING_PRO_SSO_COOKIE_SECRET)=.*/\1=REPLACE_WITH_SSO_COOKIE_SECRET/' \
    -e 's/^(DOCKING_PRO_WEBHOOK_SECRET)=.*/\1=REPLACE_WITH_WEBHOOK_SECRET/' \
    -e 's/^(.*_(SECRET|TOKEN|PASSWORD|PRIVATE_KEY))=.*/\1=REPLACE_WITH_VENDOR_SCRUBBED/' \
    -e 's/^([[:space:]]*#[[:space:]]*[A-Z][A-Z0-9_]*)=.+/\1=/' \
    "${src}" | grep -v '^DOCKING_PRO_LICENSE_SECRET=' > "${dest}" || true
}

assemble_release() {
  local tier="$1"

  case "${tier}" in
    academic|pro|enterprise) ;;
    *)
      echo "Invalid tier=${tier} (use academic, pro, or enterprise)" >&2
      return 1
      ;;
  esac

  echo ""
  echo "=== Assembling ${tier} bundle ==="

  local release_dir="release/docking-pro-${tier}-v${VERSION}"
  rm -rf "${release_dir}"
  mkdir -p "${release_dir}/bin" "${release_dir}/docs" "${release_dir}/scripts"

  cp docking-pro-image.tar "${release_dir}/"
  cp docker-compose.customer.yml "${release_dir}/"
  cp VERSION "${release_dir}/VERSION"
  # GPU compose YAML from root: Pro/Enterprise only — Academic is CPU/Vina (BETA-OPS-002).
  # Always ship the compose file for paid tiers when present; required when --with-gpu.
  if [[ "${tier}" != "academic" ]]; then
    if [[ "${WITH_GPU}" -eq 1 || -f docker-compose.customer.gpu.yml ]]; then
      [[ -f docker-compose.customer.gpu.yml ]] \
        || { echo "[update-customer] ERROR: docker-compose.customer.gpu.yml missing" >&2; return 1; }
      cp docker-compose.customer.gpu.yml "${release_dir}/"
    fi
  fi
  # GPU tar: Pro/Enterprise only — Academic is Vina CPU-only (BETA-OPS-002).
  if [[ "${WITH_GPU}" -eq 1 && "${tier}" != "academic" && -f docking-pro-gpu-image.tar ]]; then
    cp docking-pro-gpu-image.tar "${release_dir}/"
  fi
  # Sanitized template with placeholders — never copy live .env.customer.${tier} secrets.
  _write_scrubbed_env_template "${tier}" "${release_dir}/.env.customer.template"

  local api_key audit_hmac license_key_line="" audit_line=""
  api_key="$(python3 -c 'import secrets; print(secrets.token_hex(24))' 2>/dev/null || openssl rand -hex 24)"
  audit_hmac="$(python3 -c 'import secrets; print(secrets.token_hex(32))' 2>/dev/null || openssl rand -hex 32)"

  # Load vendor private key for Ed25519 signing (never write it into the pack).
  if [[ -f vendor.env ]]; then
    # shellcheck disable=SC1091
    set -a
    # shellcheck source=/dev/null
    source vendor.env
    set +a
  fi

  if [[ "${tier}" == "academic" ]]; then
    # Academic: no license key, but React UI mounts jobs/workspace APIs — ship a
    # generated API key so packs are safe-by-default (BETA-API-002).
    cat > "${release_dir}/.env" <<EOF
DOCKING_PRO_USE_PREBUILT=true
DOCKING_PRO_IMAGE=${IMAGE}
DOCKING_PRO_DEPLOY=customer
DOCKING_PRO_TIER=academic
DOCKING_PRO_UI=react
DOCKING_PRO_REACT_URL=http://127.0.0.1:8000/app
DOCKING_PRO_API_REQUIRE_KEY=1
DOCKING_PRO_API_KEY=${api_key}
EOF
    chmod 600 "${release_dir}/.env"
  else
    local license_key
    if [[ -z "${DOCKING_PRO_LICENSE_PRIVATE_KEY:-}" ]]; then
      echo "[update-customer] ERROR: set DOCKING_PRO_LICENSE_PRIVATE_KEY in vendor.env to sign ${tier} keys" >&2
      return 1
    fi
    license_key="$(
      DOCKING_PRO_LICENSE_PRIVATE_KEY="${DOCKING_PRO_LICENSE_PRIVATE_KEY:-}" \
      PYTHONPATH=src python3 -c "
from docking_pro.licensing.license_manager import generate_license_key
from docking_pro.licensing.tier_manager import ProductTier
print(generate_license_key(ProductTier('${tier}'), expiry='${MAINTENANCE_END}'))
"
    )"
    if [[ -z "${license_key}" ]]; then
      echo "[update-customer] ERROR: minting a ${tier} key produced nothing" >&2
      return 1
    fi
    # Verify what was just minted, with the product's own verifier. The mint
    # refusing is loud; a key that signs and then grants nothing is not, and that
    # is the failure this pack would carry to a customer.
    DOCKING_PRO_LICENSE_KEY="${license_key}" PYTHONPATH=src python3 -c "
import sys
from docking_pro.licensing.license_manager import diagnose_license_key
import os
tier, code, expiry = diagnose_license_key(os.environ['DOCKING_PRO_LICENSE_KEY'])
if tier is None or code != 'valid':
    sys.exit(f'minted key does not verify: code={code!r} expiry={expiry!r}')
print(f'[update-customer] minted key verifies: {tier.value}, window ends {expiry}', file=sys.stderr)
" || { echo "[update-customer] ERROR: refusing to ship an unverifiable key" >&2; return 1; }
    license_key_line="DOCKING_PRO_LICENSE_KEY=${license_key}"
    if [[ "${tier}" == "enterprise" ]]; then
      audit_line="DOCKING_PRO_AUDIT_HMAC_KEY=${audit_hmac}
DOCKING_PRO_AUDIT_STRICT=1
DOCKING_PRO_API_REDACT_JOBS=1"
    elif [[ "${tier}" == "pro" ]]; then
      # Strip SMILES from REST job payloads by default for Pro beta packs.
      audit_line="DOCKING_PRO_API_REDACT_JOBS=1"
    fi
    # Customer .env: LICENSE_KEY only — no signing secret / private key (BETA-SEC-001).
    cat > "${release_dir}/.env" <<EOF
DOCKING_PRO_USE_PREBUILT=true
DOCKING_PRO_IMAGE=${IMAGE}
DOCKING_PRO_DEPLOY=customer
DOCKING_PRO_TIER=${tier}
DOCKING_PRO_UI=react
DOCKING_PRO_REACT_URL=http://127.0.0.1:8000/app
DOCKING_PRO_API_REQUIRE_KEY=1
DOCKING_PRO_API_KEY=${api_key}
${license_key_line}
${audit_line}
EOF
    chmod 600 "${release_dir}/.env"
  fi

  cp .env.example "${release_dir}/.env.example"
  cp CUSTOMER_INSTALL.md "${release_dir}/"
  # Third-party license notices (optional until the file lands in the repo root).
  if [[ -f THIRD_PARTY_NOTICES.txt ]]; then
    cp THIRD_PARTY_NOTICES.txt "${release_dir}/"
  fi
  # Pack entry point (customer-facing), one per tier. The build's closing note
  # tells the customer to open pack-root START_HERE.md, so a tier that ships no
  # such file sends them to a file that is not there -- Academic did, through the
  # whole 2026-12-30 first-hour walk. (BETA_SUPPORT.md said the same and no longer
  # ships at all; see the docs=() note below.) Enterprise still ships no
  # START_HERE.md: the closing note is gated on the file, so it stays quiet for
  # that tier, and CUSTOMER_INSTALL.md -- which every pack has -- is what the
  # shipped pages name instead. Give Enterprise its own entry point here rather
  # than copying Pro's, which is titled and badged for Pro.
  if [[ "${tier}" == "pro" && -f docs/START_HERE_PRO.md ]]; then
    cp docs/START_HERE_PRO.md "${release_dir}/START_HERE.md"
  elif [[ "${tier}" == "academic" && -f docs/START_HERE_ACADEMIC.md ]]; then
    cp docs/START_HERE_ACADEMIC.md "${release_dir}/START_HERE.md"
  fi
  # Linux launchers (start.sh includes fail-closed "DOCKING PRO FAILED TO START").
  cp start-desktop.sh start.sh stop-desktop.sh "${release_dir}/"
  # Windows has one customer-facing path: open.bat. Keep start-windows.bat only
  # as a thin compatibility alias for old shortcuts; do not copy the Python-
  # resolver start.bat/start-desktop.bat developer flow into new customer packs.
  [[ -f open.bat ]] || { echo "[update-customer] ERROR: open.bat missing" >&2; return 1; }
  cp open.bat "${release_dir}/"
  if [[ -f start-windows.bat ]]; then
    cp start-windows.bat "${release_dir}/"
  fi
  # One-step upgrade: update-from-pack.{bat,sh} load the new image, copy the
  # pack over an install (keeping .env), and run set-env-image so .env names
  # the new image. The launchers run set-env-image too (manual upgrades).
  cp update-from-pack.bat update-from-pack.sh "${release_dir}/"
  chmod +x "${release_dir}/update-from-pack.sh"
  cp scripts/set-env-image.ps1 scripts/set-env-image.sh "${release_dir}/scripts/"
  chmod +x "${release_dir}/scripts/set-env-image.sh"
  if [[ -f backup-projects.bat ]]; then
    cp backup-projects.bat "${release_dir}/"
  fi
  if [[ -f backup-projects.sh ]]; then
    cp backup-projects.sh "${release_dir}/"
    chmod +x "${release_dir}/backup-projects.sh"
  fi
  chmod +x "${release_dir}/start-desktop.sh" "${release_dir}/start.sh" "${release_dir}/stop-desktop.sh"

  # Customer compose bind-mounts ./config and ./data over the image. Ship the
  # demo template + sample pack so cold install "Load demo" does not 500.
  mkdir -p "${release_dir}/config" "${release_dir}/data/examples"
  if [[ -f config/default.yaml ]]; then
    cp config/default.yaml "${release_dir}/config/"
  fi
  if [[ -d data/examples/sample_report_pack ]]; then
    cp -a data/examples/sample_report_pack "${release_dir}/data/examples/"
  fi
  if [[ -d data/ccd_cache ]]; then
    mkdir -p "${release_dir}/data/ccd_cache"
    cp -a data/ccd_cache/. "${release_dir}/data/ccd_cache/"
  fi

  mkdir -p "${release_dir}/scripts/lib"
  # Vendor-only: do NOT ship generate-customer-license.sh (BETA-SEC-001).
  cp scripts/resolve-compose-file.py "${release_dir}/scripts/"
  cp scripts/install-docker-wsl.sh "${release_dir}/scripts/"
  cp scripts/link-desktop-to-wsl.ps1 "${release_dir}/scripts/"
  cp scripts/lib/compose-file.sh "${release_dir}/scripts/lib/"
  cp scripts/verify-release.sh scripts/unblock-desktop-exe.ps1 "${release_dir}/scripts/"
  if [[ -f scripts/docking-pro-run.sh ]]; then
    cp scripts/docking-pro-run.sh "${release_dir}/scripts/"
    chmod +x "${release_dir}/scripts/docking-pro-run.sh"
  fi
  # docs/CLI_QUICKSTART.md tells a Windows reader to run scripts\docking-pro-run.bat.
  # It used to ship only the .sh, so that instruction named a file no pack held.
  if [[ -f scripts/docking-pro-run.bat ]]; then
    cp scripts/docking-pro-run.bat "${release_dir}/scripts/"
  fi
  if [[ -f scripts/assert-customer-pack.sh ]]; then
    cp scripts/assert-customer-pack.sh "${release_dir}/scripts/"
    chmod +x "${release_dir}/scripts/assert-customer-pack.sh"
  fi
  # Copy BEFORE chmod. This cp used to sit one line *below* the chmod that named
  # it, so the mode change ran against a path that did not exist yet, failed into
  # 2>/dev/null, and the file then landed from a mode-644 source at 644. Nothing
  # reported it: verify-release.sh runs it as ./scripts/verify-release-offline.sh
  # and, under set -e, a non-executable script exits 126 with only bash's
  # "Permission denied" -- no [verify-release] FAIL line to read.
  cp scripts/verify-release-offline.sh "${release_dir}/scripts/" 2>/dev/null || true
  chmod +x "${release_dir}/scripts/resolve-compose-file.py" "${release_dir}/scripts/verify-release.sh" \
    "${release_dir}/scripts/lib/compose-file.sh" \
    "${release_dir}/scripts/install-docker-wsl.sh"
  # That cp is allowed to no-op, so this one is conditional -- as an `if`, not a
  # `[[ ]] && chmod`, which would return 1 on the else branch and abort set -e.
  if [[ -f "${release_dir}/scripts/verify-release-offline.sh" ]]; then
    chmod +x "${release_dir}/scripts/verify-release-offline.sh"
  fi

  # Tier-scoped docs: Academic stays teaching/install-focused; Pro adds API /
  # science packs; Enterprise adds IT/compliance. Avoid shipping SSO/ELN/IQOQ
  # into Academic/Pro bundles where those features are locked.
  #
  # Two rules govern this list, both checked by scripts/assert-customer-pack.sh:
  #
  #   1. A page here may not link, or name as a pack path, a file the pack does
  #      not hold. That is why BETA_SUPPORT.md is NOT here: it is the vendor's
  #      rollout and triage playbook (which labs to ship to, in what order, what
  #      to ask a customer for), it linked four vendor-only pages including
  #      VENDOR_LICENSE_KEYS.md, and its own closing line tells the reader not
  #      to ship a vendor doc in a customer pack. Its customer-facing half --
  #      support address, SLA, diagnostics bundle -- is already in pack-root
  #      CUSTOMER_INSTALL.md under "Support", which every tier ships.
  #      docs/VENDOR_RELEASE.md holds the release checklist and the build-mode
  #      section that used to ship inside UPDATES.md and DUAL_TRACK.md.
  #
  #   2. A page a shipped page tells the reader to read must itself ship. That
  #      is why VALIDATION.md IS here: VALIDATION_CHECKLIST.md sends a reader
  #      asking whether to trust a score to it for "measured redocking accuracy
  #      ... and the command that reproduces it", and SCIENTIFIC_LIMITATIONS.md
  #      says to read its per-target numbers "before quoting an enrichment
  #      figure for this app". Both shipped; it did not.
  local docs=(
    DUAL_TRACK.md
    CLI_QUICKSTART.md
    UPDATES.md
    SCIENTIFIC_LIMITATIONS.md
    VALIDATION.md
    VALIDATION_CHECKLIST.md
    TIER_COMPARISON.md
  )
  # Academic's first-hour guide is pack-root START_HERE.md, copied above.
  # FIRST_PAID_HOUR.md is NOT it: that file is titled "First paid hour - Pro guided
  # docking" and its own opening says Academic gets a different route and "not this
  # Pro guided wizard", so shipping it here handed Academic a guide that tells the
  # reader it does not apply to them, and sent them to a Pro badge they cannot have.
  if [[ "${tier}" == "pro" || "${tier}" == "enterprise" ]]; then
    docs+=(
      DESKTOP_TEST_MATRIX.md
      API_QUICKSTART.md
      SDK_QUICKSTART.md
      BENCHMARK_PACK.md
      MEDCHEM_PACK.md
      LIBRARY_PRESETS.md
      FIRST_PAID_HOUR.md
    )
  fi
  if [[ "${tier}" == "enterprise" ]]; then
    docs+=(
      ELN_CONNECTORS.md
      BENCHLING_LIVE_DEMO.md
      COMPLIANCE_PACK.md
      IQOQ_RUNBOOK.md
      IDENTITY_METERING.md
      SCIM_SETUP.md
      SAML_SSO_OPTIONS.md
      SAML_BRIDGES.md
      SSO_SETUP.md
      DEV_DESKTOP.md
    )
  fi
  for doc in "${docs[@]}"; do
    if [[ -f "docs/${doc}" ]]; then
      cp "docs/${doc}" "${release_dir}/docs/"
    fi
  done

  # Ship the Python SDK sources with Pro/Enterprise so SDK_QUICKSTART install works.
  if [[ "${tier}" == "pro" || "${tier}" == "enterprise" ]]; then
    if [[ -d sdk/python ]]; then
      mkdir -p "${release_dir}/sdk"
      if command -v rsync >/dev/null 2>&1; then
        rsync -a --delete \
          --exclude '__pycache__' \
          --exclude '*.pyc' \
          --exclude '.pytest_cache' \
          --exclude '.venv' \
          --exclude 'dist' \
          --exclude '*.egg-info' \
          sdk/python/ "${release_dir}/sdk/python/"
      else
        rm -rf "${release_dir}/sdk/python"
        cp -a sdk/python "${release_dir}/sdk/python"
        find "${release_dir}/sdk/python" \( -name '__pycache__' -o -name '*.pyc' -o -name '.pytest_cache' \) -exec rm -rf {} + 2>/dev/null || true
      fi
    fi
  fi

  local desktop_copied=0
  mkdir -p "${release_dir}/bin"
  # Drop stale versioned desktop artifacts so packs don't ship both 1.0.1 and 1.0.2.
  rm -f "${release_dir}/bin/"*.deb "${release_dir}/bin/"*.AppImage \
    "${release_dir}/bin/"*.rpm "${release_dir}/bin/docking-pro-desktop" \
    "${release_dir}/bin/docking-pro-desktop.exe" 2>/dev/null || true
  # Linux builds from WSL (scripts/build-desktop-linux.sh) land in a separate
  # cargo target dir on the WSL filesystem; the Windows build uses the in-tree one.
  local linux_target="${DESKTOP_LINUX_TARGET_DIR:-${HOME}/.cache/docking-pro/desktop-target}"
  local release_dirs=("desktop/src-tauri/target/release" "${linux_target}/release")
  local rd
  for rd in "${release_dirs[@]}"; do
    if [[ -f "${rd}/docking-pro-desktop" ]]; then
      cp "${rd}/docking-pro-desktop" "${release_dir}/bin/"
      desktop_copied=1
      break
    fi
  done
  if [[ -f "desktop/src-tauri/target/release/docking-pro-desktop.exe" ]]; then
    cp "desktop/src-tauri/target/release/docking-pro-desktop.exe" "${release_dir}/bin/"
    cp "desktop/src-tauri/target/release/docking-pro-desktop.exe" "${release_dir}/bin/Arene Docking.exe"
    desktop_copied=1
  fi
  if [[ -f "bin/Arene Docking.exe" ]]; then
    cp "bin/Arene Docking.exe" "${release_dir}/bin/"
    desktop_copied=1
  fi
  # .deb / AppImage: prefer a VERSION-matched build from any release dir, else the
  # newest one across them (one copy only, so packs don't ship stale versions).
  local kind ext pick
  for kind in deb appimage; do
    [[ "${kind}" == deb ]] && ext=deb || ext=AppImage
    pick=""
    for rd in "${release_dirs[@]}"; do
      if compgen -G "${rd}/bundle/${kind}/*_${VERSION}_*.${ext}" >/dev/null 2>&1; then
        pick="$(ls -t "${rd}/bundle/${kind}/"*_"${VERSION}"_*."${ext}" | head -1)"
        break
      fi
    done
    if [[ -z "${pick}" ]]; then
      local cands=()
      for rd in "${release_dirs[@]}"; do
        compgen -G "${rd}/bundle/${kind}/*.${ext}" >/dev/null 2>&1 \
          && cands+=("${rd}/bundle/${kind}/"*."${ext}")
      done
      [[ ${#cands[@]} -gt 0 ]] && pick="$(ls -t "${cands[@]}" | head -1)"
    fi
    if [[ -n "${pick}" ]]; then
      cp "${pick}" "${release_dir}/bin/"
      info "Linux ${ext}: ${pick}"
      desktop_copied=1
    fi
  done

  if [[ "${BROWSER_ONLY}" -eq 0 && "${desktop_copied}" -eq 0 ]]; then
    echo "[update-customer] ERROR: No desktop binary found for ${tier} bundle. Build Tauri first or pass --browser-only." >&2
    return 1
  fi

  # launch-silent.vbs and the shortcut script go in only if the Windows exe
  # landed above: a pack with the launcher and no exe is refused by
  # scripts/assert-customer-pack.sh, which is why a clean checkout could not
  # build a gateable pack at all. See scripts/pack-windows-launcher.sh.
  bash scripts/pack-windows-launcher.sh "${release_dir}" . || return 1

  local license_note=""
  if [[ -n "${license_key_line}" ]]; then
    license_note="
Pro/Enterprise license key is pre-filled in .env (DOCKING_PRO_LICENSE_KEY).
Request a replacement key from your vendor — do not attempt to mint keys locally."
  fi

  local gpu_note=""
  if [[ "${WITH_GPU}" -eq 1 && -f "${release_dir}/docking-pro-gpu-image.tar" ]]; then
    gpu_note="
GPU offline tar: docking-pro-gpu-image.tar is included (built with --with-gpu).
Load it and use docker-compose.customer.gpu.yml / start.sh --gpu — see CUSTOMER_INSTALL.md."
  fi

  # Only name START_HERE.md for a tier that ships one, or the note is a dead pointer.
  local start_here_note=""
  if [[ -f "${release_dir}/START_HERE.md" ]]; then
    start_here_note="
Start here: open START_HERE.md in this folder.
Windows: install Docker Desktop, then double-click open.bat. It loads the
bundled CPU image on first use, starts the customer stack, and opens the app.
Prefer CPU for beta unless NVIDIA toolkit was confirmed. Do not overwrite .env on upgrade."
  fi

  cat > "${release_dir}/RELEASE_NOTES.txt" <<EOF
Arene Docking ${VERSION} (${tier})
==================================

Image: ${IMAGE}
Tier bundle: ${tier}
${license_note}
${gpu_note}
${start_here_note}

This image is shared across Academic, Pro, and Enterprise — tier features are
unlocked by DOCKING_PRO_TIER and (for paid tiers) DOCKING_PRO_LICENSE_KEY.

Mac DMG is deferred for this release — on Mac use Docker Desktop + ./start.sh
then open http://127.0.0.1:8000/app. Do not use start-desktop.sh on Mac
(shipped desktop binaries are Windows/Linux only).

Linux desktop packages in bin/ are version ${VERSION} (.deb / AppImage /
docking-pro-desktop). Windows ships bin/Arene Docking.exe (and
docking-pro-desktop.exe) at the same ${VERSION}. The Docker image tag remains
the source of truth for pipeline/API fixes.

GPU: ./start.sh --gpu forces docking-pro-gpu:${VERSION} even if .env still
lists the CPU image. The professor-facing Windows open.bat path stays CPU-first.

Customer upgrade (keeps your .env: API key, license key, settings):
  0. BEFORE upgrading — snapshot your working install:
     cp .env .env.pre-upgrade.\$(date +%Y%m%d)
     grep DOCKING_PRO_IMAGE .env   # note current image tag for rollback
     (The update script also writes .env.pre-upgrade.<old tag>.<time>.)

  1. Run the update from your EXISTING install folder, pointing it at this
     new pack folder:
     Windows: drag this folder onto update-from-pack.bat in your install, or
              update-from-pack.bat "C:\path\to\docking-pro-${tier}-v${VERSION}"
     Linux:   ./update-from-pack.sh /path/to/docking-pro-${tier}-v${VERSION}
              (installs older than 1.0.4 have no ./update-from-pack.sh yet:
              cd into your install, then run
              /path/to/docking-pro-${tier}-v${VERSION}/update-from-pack.sh /path/to/docking-pro-${tier}-v${VERSION})
     It loads ${IMAGE}, copies the new files (never your .env, workspaces,
     runs, results or backups), and sets DOCKING_PRO_IMAGE=${IMAGE} in .env.
     It ends with: Updated <old> -> ${VERSION}. Image: ${IMAGE}.
     If the image fails to load, nothing is changed and the old version keeps
     running.

  2. Open the app:
     Windows: double-click open.bat
     Linux: ./start-desktop.sh   (Mac / browser only: ./start.sh)
     The launcher replaces a still-running older version automatically.

  3. Verify health before considering the upgrade complete:
     curl -sf http://localhost:8000/health
     (must return {"status":"ok"}; if not, roll back below)
     docker ps --format '{{.Image}}' should list ${IMAGE}.
     If DOCKING_PRO_UI=streamlit, also check:
     curl -sf http://localhost:8501/_stcore/health

  Manual upgrade (fallback): docker compose -f docker-compose.customer.yml down,
  docker load -i docking-pro-image.tar (GPU installs: also
  docker load -i docking-pro-gpu-image.tar), copy the new pack files over your
  install EXCEPT .env, config/ and data/ (DO NOT copy this bundle's .env over
  yours — that replaces your DOCKING_PRO_API_KEY and DOCKING_PRO_LICENSE_KEY
  with new random values and breaks Pro tier / REST API access; config/ and
  data/ may hold your own edits: add only files you do not have), then start
  the launcher; it updates DOCKING_PRO_IMAGE for you.

Rollback (if the new version fails):
  1. Restore the .env backup: cp .env.pre-upgrade.<old tag>.<time> .env
  2. Pin it, or the launcher upgrades it again: add this line to .env
     DOCKING_PRO_IMAGE_PIN=1
  3. docker compose -f docker-compose.customer.yml down
  4. docker load -i <previous docking-pro-image.tar>  (if image was removed)
  5. Windows: double-click open.bat
     Linux: ./start-desktop.sh
  6. curl -sf http://localhost:8000/health
     (Streamlit rollback: also curl -sf http://localhost:8501/_stcore/health)
  Undo the rollback later by deleting the DOCKING_PRO_IMAGE_PIN=1 line.

See docs/UPDATES.md for additional rollback notes.
EOF

  info "Release folder: ${release_dir}/"
  if [[ "${tier}" != "academic" ]]; then
    info "License key written to ${release_dir}/.env"
  fi

  if [[ -f scripts/assert-customer-pack.sh ]]; then
    info "Asserting ${release_dir} ..."
    ARENE_PACK_BROWSER_ONLY="${BROWSER_ONLY}" bash scripts/assert-customer-pack.sh "${release_dir}"
  fi

  # Vendor-side gate (BETA-SEC-001): no dev/vendor .env, backups, signing key or
  # dev secret values anywhere in the pack, including the image tar and binaries.
  info "Scanning ${release_dir} for vendor/dev secrets ..."
  python3 scripts/check_release_secrets.py --pack "${release_dir}" \
    || { echo "[update-customer] ERROR: secret check failed for ${release_dir}" >&2; return 1; }
}

if [[ "${ALL_TIERS}" -eq 1 ]]; then
  for tier in academic pro enterprise; do
    assemble_release "${tier}"
  done
else
  case "${CUSTOMER_TIER}" in
    academic|pro|enterprise) ;;
    *)
      echo "Invalid --tier=${CUSTOMER_TIER} (use academic, pro, or enterprise)" >&2
      exit 1
      ;;
  esac
  assemble_release "${CUSTOMER_TIER}"
fi

echo ""
info "Done. Windows customers use open.bat; Linux customers use start-desktop.sh."
