#!/usr/bin/env bash
# One command from a version number to a published, signed release.
#
#   ./scripts/release.sh 1.0.6 --channel beta
#   ./scripts/release.sh --promote 1.0.6        # beta -> stable, same bytes
#   ./scripts/release.sh --pull --channel stable  # stop offering the current one
#
# This orchestrates the scripts that already exist rather than replacing them:
# verify-release.sh gates it, update-customer.sh assembles the packs,
# check_release_secrets.py and assert-customer-pack.sh refuse a pack that
# should not ship, build_update_manifest.py signs the manifest, and gh
# publishes it. If one of those changes, this keeps working.
#
# Nothing is published until every local check has passed. The upload is the
# last thing that happens, and --dry-run stops immediately before it.
set -euo pipefail
# Resolved BEFORE the cd: a relative $0 no longer points at this folder after it,
# which made the +12m helper unfindable unless run from the repo root (#219).
_HERE="$(cd "$(dirname "$0")" && pwd)"
cd "${_HERE}/.."

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; NC='\033[0m'
pass() { echo -e "${GREEN}[release] PASS${NC} $*"; }
fail() { echo -e "${RED}[release] FAIL${NC} $*" >&2; exit 1; }
warn() { echo -e "${YELLOW}[release] WARN${NC} $*"; }
info() { echo -e "${GREEN}[release]${NC} $*"; }
step() { echo ""; echo -e "${GREEN}[release] ── $* ──${NC}"; }

RELEASES_REPO="${ARENE_RELEASES_REPO:-arene19/arene-docking-releases}"
RELEASE_DIR="release"

VERSION=""
CHANNEL="stable"
DRY_RUN=0
PROMOTE=""
PULL=0
SKIP_VERIFY=0
NOTES_URL=""
DOWNLOAD_URL=""
MAINTENANCE_EXEMPT=0
MAINTENANCE_END=""
MESSAGE=""

usage() {
  cat <<'USAGE'
Usage:
  release.sh VERSION [--channel stable|beta] [--dry-run] [--skip-verify]
             [--notes-url URL] [--message TEXT] [--download-url URL]
             [--maintenance-exempt] [--maintenance-end YYYY-MM-DD|+12m]
  release.sh --promote VERSION [--dry-run]
  release.sh --pull [--channel stable|beta] [--dry-run]

  --channel      which channel this release is for (default: stable)
  --dry-run      do everything except publish; print what would be uploaded
  --skip-verify  skip verify-release.sh (for a re-run after it has passed)
  --promote      publish an existing beta release to stable, unchanged
  --pull         stop offering the current release on a channel
  --download-url https:// address of the customer pack. With no update
                 payloads built, this cuts an announce-only release: the
                 manifest tells installs the version exists and links the
                 pack, which labs apply with update-from-pack.
  --maintenance-exempt
                 this patch release is fixes-only: also offer it to installs
                 whose maintenance has lapsed. Refused unless it is a patch
                 over the previous tag and some fix since then is marked
                 security or data-loss in the error catalogue.
  --maintenance-end
                 last date the Pro/Enterprise packs cut by this release may
                 install a NEW version. Required, because update-customer.sh
                 refuses to mint a paid key without one. Not the tier's expiry:
                 the tier comes from the signature and never lapses.

Environment:
  DOCKING_PRO_UPDATE_PRIVATE_KEY   signing key, from vendor.env
  ARENE_RELEASES_REPO              default arene19/arene-docking-releases
USAGE
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --channel) CHANNEL="${2:-}"; shift 2 ;;
    --channel=*) CHANNEL="${1#*=}"; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    --skip-verify) SKIP_VERIFY=1; shift ;;
    --promote) PROMOTE="${2:-}"; shift 2 ;;
    --pull) PULL=1; shift ;;
    --notes-url) NOTES_URL="${2:-}"; shift 2 ;;
    --message) MESSAGE="${2:-}"; shift 2 ;;
    --download-url) DOWNLOAD_URL="${2:-}"; shift 2 ;;
    --maintenance-exempt) MAINTENANCE_EXEMPT=1; shift ;;
    --maintenance-end) MAINTENANCE_END="${2:-}"; shift 2 ;;
    --maintenance-end=*) MAINTENANCE_END="${1#*=}"; shift ;;
    -h|--help) usage; exit 0 ;;
    -*) fail "unknown option: $1" ;;
    *) [[ -z "${VERSION}" ]] && VERSION="$1" || fail "unexpected argument: $1"; shift ;;
  esac
done

[[ "${CHANNEL}" == "stable" || "${CHANNEL}" == "beta" ]] || fail "--channel must be stable or beta"

# The tag a channel's manifest lives under. "latest" on GitHub skips
# pre-releases, so beta cannot ride on it and gets a tag of its own whose
# assets are replaced each time.
if [[ "${CHANNEL}" == "stable" ]]; then
  CHANNEL_TAG="stable"
else
  CHANNEL_TAG="beta"
fi
MANIFEST_URL="https://github.com/${RELEASES_REPO}/releases/download/${CHANNEL_TAG}/latest.json"

# ── preflight ───────────────────────────────────────────────────────────────

step "Preflight"

command -v gh >/dev/null 2>&1 || fail "gh is not installed; it is how this publishes"
gh auth status >/dev/null 2>&1 || fail "gh is not logged in (gh auth login)"
command -v python3 >/dev/null 2>&1 || fail "python3 is not on PATH"

# --promote and --pull re-sign or withdraw an existing release and cut no key, so
# they need no window (#72): requiring one made their own "[now]" commands fail.
if [[ -z "${PROMOTE}" && "${PULL}" -ne 1 ]]; then
# The window is checked HERE rather than where it is used. update-customer.sh owns
# the refusal, but it runs after verify-release.sh -- so without this an operator
# cutting a paid release with no window waits through the whole verify step to be
# told something that was knowable before anything started.
if [[ -z "${MAINTENANCE_END}" ]]; then
  fail "--maintenance-end=YYYY-MM-DD is required (a relative window such as +12m is accepted): every paid key this cuts needs an update window"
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
  echo "[release] ERROR: '${MAINTENANCE_END}' is a relative window, and" >&2
  echo "  scripts/lib/maintenance_window.sh is not beside this script." >&2
  echo "  Pass a literal YYYY-MM-DD, or run it from a full checkout." >&2
  exit 2
fi

if [[ ! "${MAINTENANCE_END}" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] \
   || [[ "$(date -d "${MAINTENANCE_END}" +%Y-%m-%d 2>/dev/null || true)" != "${MAINTENANCE_END}" ]]; then
  fail "--maintenance-end '${MAINTENANCE_END}' is not a real calendar date (YYYY-MM-DD)"
fi
if [[ "${MAINTENANCE_END}" < "$(date -u +%Y-%m-%d)" ]]; then
  fail "--maintenance-end '${MAINTENANCE_END}' is already past; the pack would be born outside its own window"
fi
fi

if [[ -f vendor.env ]]; then
  # shellcheck disable=SC1091
  set -a; source vendor.env; set +a
fi
if [[ -z "${DOCKING_PRO_UPDATE_PRIVATE_KEY:-}" ]]; then
  fail "No DOCKING_PRO_UPDATE_PRIVATE_KEY in vendor.env.
         Make one:  python3 scripts/update_signing.py keygen
         It is NOT the licence key; do not reuse that one."
fi
pass "signing key present"

gh repo view "${RELEASES_REPO}" >/dev/null 2>&1 \
  || fail "cannot see ${RELEASES_REPO}. Create it, or set ARENE_RELEASES_REPO."
pass "releases repo ${RELEASES_REPO}"

# ── --pull ──────────────────────────────────────────────────────────────────

if [[ "${PULL}" -eq 1 ]]; then
  step "Pulling the current ${CHANNEL} release"
  warn "This stops NEW installs from being offered it. Installs that already"
  warn "downloaded it are not affected — they have the file."
  tmp="$(mktemp -d)"; trap 'rm -rf "${tmp}"' EXIT
  gh release download "${CHANNEL_TAG}" --repo "${RELEASES_REPO}" --pattern latest.json --dir "${tmp}" \
    || fail "no ${CHANNEL_TAG} manifest to pull"
  current="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["latest_version"])' "${tmp}/latest.json")"
  previous="${VERSION:-}"
  [[ -n "${previous}" ]] || fail "say which version to fall back to: release.sh --pull VERSION"
  info "${CHANNEL}: ${current} -> ${previous}"
  gh release download "v${previous}" --repo "${RELEASES_REPO}" --pattern latest.json --dir "${tmp}/prev" \
    || fail "v${previous} has no manifest, so there is nothing to fall back to"
  if [[ "${DRY_RUN}" -eq 1 ]]; then
    info "--dry-run: would replace ${CHANNEL_TAG}/latest.json with v${previous}'s"
    exit 0
  fi
  gh release upload "${CHANNEL_TAG}" "${tmp}/prev/latest.json" --repo "${RELEASES_REPO}" --clobber
  pass "${CHANNEL} now offers ${previous}. The bad payload is still there, unreferenced;"
  pass "leave it, so anybody mid-download finishes cleanly."
  exit 0
fi

# ── --promote ───────────────────────────────────────────────────────────────

if [[ -n "${PROMOTE}" ]]; then
  step "Promoting ${PROMOTE} from beta to stable"
  tmp="$(mktemp -d)"; trap 'rm -rf "${tmp}"' EXIT
  gh release download "v${PROMOTE}" --repo "${RELEASES_REPO}" --pattern latest.json --dir "${tmp}" \
    || fail "v${PROMOTE} is not published, so there is nothing to promote"

  # Re-sign rather than re-build: the payloads are the bytes customers already
  # tested on beta, and rebuilding would produce different ones.
  python3 - "${tmp}/latest.json" "https://github.com/${RELEASES_REPO}/releases/download/stable/latest.json" <<'PY'
import json, sys
path = sys.argv[1]
manifest = json.load(open(path, encoding="utf-8"))
manifest["channel"] = "stable"
# The signed manifest_url redirect must follow the channel, or stable installs
# would be sent back to the beta manifest (#76).
manifest["manifest_url"] = sys.argv[2]
manifest.pop("signature", None)
json.dump(manifest, open(path, "w", encoding="utf-8"), indent=2, sort_keys=True)
PY
  python3 scripts/update_signing.py sign "${tmp}/latest.json" \
    || fail "could not sign the promoted manifest"

  if [[ "${DRY_RUN}" -eq 1 ]]; then
    info "--dry-run: would upload this to the stable tag:"
    cat "${tmp}/latest.json"
    exit 0
  fi
  gh release upload stable "${tmp}/latest.json" --repo "${RELEASES_REPO}" --clobber
  pass "${PROMOTE} is now the stable release. Same payloads, re-signed for the channel."
  exit 0
fi

# ── a release ───────────────────────────────────────────────────────────────

[[ -n "${VERSION}" ]] || { usage; fail "no version given"; }
[[ "${VERSION}" =~ ^[0-9]+\.[0-9]+\.[0-9]+([-+][0-9A-Za-z.-]+)?$ ]] || fail "not a version: ${VERSION}"

step "Releasing ${VERSION} to ${CHANNEL}"

if [[ -n "$(git status --porcelain)" ]]; then
  fail "the working tree is dirty. A release has to be reproducible from a commit."
fi
PREVIOUS_TAG="$(git describe --tags --abbrev=0 --match 'v*' 2>/dev/null || true)"
if [[ -n "${PREVIOUS_TAG}" ]]; then
  info "previous tag: ${PREVIOUS_TAG}"
else
  warn "no previous tag; the Fixes: list will be empty"
fi

if [[ "${SKIP_VERIFY}" -eq 0 ]]; then
  step "Verification"
  ./scripts/verify-release.sh || fail "verify-release.sh said no"
else
  warn "skipping verify-release.sh because --skip-verify was given"
fi

step "Assembling the customer packs"
./scripts/update-customer.sh "${VERSION}" --all-tiers \
  ${MAINTENANCE_END:+--maintenance-end="${MAINTENANCE_END}"} \
  || fail "update-customer.sh failed"

step "Refusing to ship secrets"
shopt -s nullglob
packs=("${RELEASE_DIR}"/docking-pro-*-v"${VERSION}")
shopt -u nullglob
[[ ${#packs[@]} -gt 0 ]] || fail "no packs in ${RELEASE_DIR}/ for ${VERSION}"
for pack in "${packs[@]}"; do
  python3 scripts/check_release_secrets.py --pack "${pack}" || fail "secrets found in ${pack}"
  ./scripts/assert-customer-pack.sh "${pack}" || fail "${pack} is not a shippable pack"
  pass "$(basename "${pack}")"
done

step "Update payloads"
payload_args=()
for kind in code desktop full; do
  candidate="${RELEASE_DIR}/arene-docking-${VERSION}-${kind}.areneupdate"
  if [[ -f "${candidate}" ]]; then
    payload_args+=(--payload "${kind}:${candidate}")
    pass "${kind}: $(basename "${candidate}")"
  else
    warn "${kind}: ${candidate} is not there"
  fi
done
if [[ -n "${DOWNLOAD_URL}" && ! "${DOWNLOAD_URL}" =~ ^https:// ]]; then
  fail "--download-url must be an https:// address: ${DOWNLOAD_URL}"
fi
if [[ ${#payload_args[@]} -eq 0 && -n "${DOWNLOAD_URL}" ]]; then
  pass "announce-only: no payloads; the manifest links ${DOWNLOAD_URL}"
  info "  Installs will show ${VERSION} as available with that link and apply nothing;"
  info "  labs take it with update-from-pack."
elif [[ ${#payload_args[@]} -eq 0 ]]; then
  fail "No update payloads were built, and no --download-url was given.

  A Docker-pack release is announced, not applied: pass --download-url with
  the https:// address of the pack, and installs will show the new version
  with that link (labs then run update-from-pack).

  Payloads an install applies itself are plan steps 2-10 (the WSL rootfs, the
  serve script, the desktop shell and the installer), and none of those exist
  yet. Run with --dry-run to exercise everything up to the upload."
fi

step "Manifest"
# The public half of the update key, as the app being released carries it. An
# install with no key verifies no manifest, and therefore also never takes the
# signed manifest_url redirect - which is the one thing that cannot be fixed
# after installs are in the field (docs/decisions/UPDATE_HOSTING_AND_AWS_ACCOUNTS.md).
SHIPPED_KEY="$(python3 -c 'import sys; sys.path.insert(0, "src"); from docking_pro.updates.source import SHIPPED_PUBLIC_KEY; print(SHIPPED_PUBLIC_KEY.strip())')"
if [[ -z "${SHIPPED_KEY}" ]]; then
  fail "This build carries no update public key, so no install it produces could ever
  verify an update or follow a change of update host.

  Make the key once:    python3 scripts/update_signing.py keygen
  Private half:         DOCKING_PRO_UPDATE_PRIVATE_KEY in vendor.env (never shipped)
  Public half:          SHIPPED_PUBLIC_KEY in src/docking_pro/updates/source.py"
fi
pass "update public key: ${SHIPPED_KEY:0:12}..."
BASE_URL="https://github.com/${RELEASES_REPO}/releases/download/v${VERSION}"
manifest_args=(--channel "${CHANNEL}" --base-url "${BASE_URL}" --output "${RELEASE_DIR}/latest.json")
manifest_args+=(--manifest-url "${MANIFEST_URL}")
[[ -n "${PREVIOUS_TAG}" ]] && manifest_args+=(--since "${PREVIOUS_TAG}")
[[ -n "${NOTES_URL}" ]] && manifest_args+=(--notes-url "${NOTES_URL}")
[[ -n "${DOWNLOAD_URL}" ]] && manifest_args+=(--download-url "${DOWNLOAD_URL}")
[[ "${MAINTENANCE_EXEMPT}" == 1 ]] && manifest_args+=(--maintenance-exempt)
[[ -n "${MESSAGE}" ]] && manifest_args+=(--message "${MESSAGE}")
if [[ -f "${RELEASE_DIR}/arene-docking-${VERSION}-code.areneupdate" ]]; then
  base_sha="$(python3 -c 'import hashlib,sys;print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' VERSION)"
  manifest_args+=(--base-sha256 "${base_sha}")
fi
python3 scripts/build_update_manifest.py "${VERSION}" ${payload_args[@]+"${payload_args[@]}"} "${manifest_args[@]}" \
  || fail "could not build the manifest"
# Signed with the key the app will check it against, not merely signed: a
# mismatch here is a release every install refuses.
python3 scripts/update_signing.py verify "${RELEASE_DIR}/latest.json" --public-key "${SHIPPED_KEY}" \
  || fail "the manifest was signed with a key this build's installs will not accept.
  DOCKING_PRO_UPDATE_PRIVATE_KEY in vendor.env and SHIPPED_PUBLIC_KEY in
  src/docking_pro/updates/source.py are not halves of the same key."
pass "the manifest verifies with the key this build ships"

if [[ -n "${DOCKING_PRO_UPDATE_PUBLIC_KEY:-}" ]]; then
  python3 scripts/update_signing.py verify "${RELEASE_DIR}/latest.json" \
    || fail "the manifest we just signed does not verify against the public key the app ships"
  pass "manifest verifies against the app's public key"
else
  warn "DOCKING_PRO_UPDATE_PUBLIC_KEY is not set, so the signature was not checked
       against the key the app actually ships. Set it in vendor.env."
fi

if [[ "${DRY_RUN}" -eq 1 ]]; then
  step "--dry-run: nothing was published"
  info "would create ${RELEASES_REPO} release v${VERSION} (${CHANNEL}) with:"
  for arg in ${payload_args[@]+"${payload_args[@]}"}; do [[ "${arg}" == *.areneupdate ]] && info "  ${arg#*:}"; done
  info "  ${RELEASE_DIR}/latest.json"
  info "and would point the ${CHANNEL_TAG} tag at that manifest."
  exit 0
fi

# ── publish ─────────────────────────────────────────────────────────────────

step "Publishing"
prerelease=()
[[ "${CHANNEL}" == "beta" ]] && prerelease=(--prerelease)

assets=("${RELEASE_DIR}/latest.json")
for kind in code desktop full; do
  candidate="${RELEASE_DIR}/arene-docking-${VERSION}-${kind}.areneupdate"
  [[ -f "${candidate}" ]] && assets+=("${candidate}")
done

if gh release view "v${VERSION}" --repo "${RELEASES_REPO}" >/dev/null 2>&1; then
  # Payloads are immutable once published: re-releasing the same version with
  # different bytes is how a customer ends up with a file whose hash does not
  # match the manifest that sent them.
  fail "v${VERSION} is already published. Bump the version instead of replacing it."
fi
gh release create "v${VERSION}" "${assets[@]}" \
  --repo "${RELEASES_REPO}" \
  --title "Arene Docking ${VERSION}" \
  --notes "${MESSAGE:-Arene Docking ${VERSION}}" \
  "${prerelease[@]}" || fail "gh release create failed"
pass "published v${VERSION}"

# The channel tag is what installs actually read. Pointing it at this release
# is the moment the update goes live, and it is deliberately the last step.
if ! gh release view "${CHANNEL_TAG}" --repo "${RELEASES_REPO}" >/dev/null 2>&1; then
  gh release create "${CHANNEL_TAG}" "${RELEASE_DIR}/latest.json" \
    --repo "${RELEASES_REPO}" \
    --title "${CHANNEL} channel" \
    --notes "The manifest installs on the ${CHANNEL} channel read. Replaced every release." \
    "${prerelease[@]}" || fail "could not create the ${CHANNEL_TAG} tag"
else
  gh release upload "${CHANNEL_TAG}" "${RELEASE_DIR}/latest.json" --repo "${RELEASES_REPO}" --clobber \
    || fail "could not update the ${CHANNEL_TAG} manifest"
fi
pass "${CHANNEL} now offers ${VERSION}"

step "Done"
info "Installs on ${CHANNEL} will see ${VERSION} at their next check."
info "Manifest: ${MANIFEST_URL}"
if [[ "${CHANNEL}" == "beta" ]]; then
  info "When it has held up:  ./scripts/release.sh --promote ${VERSION}"
fi
info "If it turns out bad:  ./scripts/release.sh --pull ${PREVIOUS_TAG#v} --channel ${CHANNEL}"
