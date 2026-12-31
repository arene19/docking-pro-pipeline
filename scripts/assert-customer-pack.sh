#!/usr/bin/env bash
# Assert a customer release pack is safe to ship (BETA-SEC-001 / BETA-OPS-002 /
# BETA-SHIP-002 / BETA-OPS-003).
#
# Usage: ./scripts/assert-customer-pack.sh release/docking-pro-pro-v1.0.1
#        ./scripts/assert-customer-pack.sh release/<wsl pack> --wsl
#        ./scripts/assert-customer-pack.sh some-renamed-dir --tier enterprise
#
# The tier comes from the pack directory name. A name this script cannot place
# is a usage error (exit 2), not a pass: every tier-specific check is guarded by
# the tier, so an unplaceable name would skip that whole half of the gate.
# --tier checks a deliberately renamed pack.
#
# Pack .env must be mode 600 (not world-readable). update-customer.sh chmods
# 600 after writing; this script fails if the other-read bit is set.
#
# Two kinds of pack (docs/INSTALL_ROUTE_B_PLAN.md, step 2):
#
#   docker  what we ship today: an image tar, the compose files and the .bat
#           launchers the customer runs.
#   wsl     the Docker-free Windows route: an exported rootfs the installer
#           imports as a WSL distro, and no Docker anywhere. It is checked as
#           strictly, not less: the rootfs is a whole Linux filesystem, so the
#           build marker, the launcher, the image ENV that `docker export`
#           drops, /etc/wsl.conf, the data symlinks, the Debian copyright files
#           and the secret-file scan are all checked inside it
#           (scripts/wsl/check_rootfs.py), and it must come from the same image
#           digest as the Docker route's tar.
#
# The mode is detected from the pack (a rootfs makes it a WSL pack) and can be
# forced with --wsl or --docker.
set -euo pipefail

PACK=""
PACK_MODE=""
IMAGE_TAR_FOR_ROOTFS=""
TIER_OVERRIDE=""
while [[ "$#" -gt 0 ]]; do
  case "$1" in
    --wsl) PACK_MODE=wsl ;;
    --docker) PACK_MODE=docker ;;
    --image-tar) shift; IMAGE_TAR_FOR_ROOTFS="${1:-}" ;;
    --tier) shift; TIER_OVERRIDE="${1:-}" ;;
    -*) echo "Usage: $0 <release-pack-dir> [--wsl|--docker] [--tier academic|pro|enterprise] [--image-tar PATH]" >&2; exit 2 ;;
    *) PACK="$1" ;;
  esac
  shift
done
if [[ -z "${PACK}" || ! -d "${PACK}" ]]; then
  echo "Usage: $0 <release-pack-dir> [--wsl|--docker] [--tier academic|pro|enterprise] [--image-tar PATH]" >&2
  exit 2
fi
if [[ -n "${TIER_OVERRIDE}" ]]; then
  case "${TIER_OVERRIDE}" in
    academic|pro|enterprise) ;;
    *) echo "Usage: --tier takes academic, pro or enterprise (got '${TIER_OVERRIDE}')" >&2; exit 2 ;;
  esac
fi

shopt -s nullglob
ROOTFS_FILES=("${PACK}"/arene-rootfs-*.tar.gz "${PACK}"/arene-rootfs-*.tar)
shopt -u nullglob
if [[ -z "${PACK_MODE}" ]]; then
  if [[ "${#ROOTFS_FILES[@]}" -gt 0 ]]; then PACK_MODE=wsl; else PACK_MODE=docker; fi
fi

fail() { echo "[assert-customer-pack] FAIL: $*" >&2; exit 1; }
pass() { echo "[assert-customer-pack] OK: $*"; }

echo "[assert-customer-pack] ${PACK} (${PACK_MODE} pack)"

# Git Bash on Windows ships `python` and no `python3`. The checks below are
# written as `python3 - "${PACK}/..."` and tests/test_release_tooling_pr23.py
# reads those exact call sites out of this file to run the embedded program on
# its own fixtures, so bridge the name instead of renaming the calls.
#
# The bridge accepts `python` only if it really is Python 3. An unvalidated one
# trades a Windows failure for a worse failure elsewhere: the probes below use
# Python 3 syntax (600_000_000), so Python 2 dies with a SyntaxError and exits
# 1 -- and exit 1 at the image call sites means "this tar is missing Ed25519
# licensing". That is the same false verdict c62220e removed, reached by a
# different route. Where `python` is not Python 3, python3 stays unresolved and
# the 127 arms below say so honestly.
if ! command -v python3 >/dev/null 2>&1 && command -v python >/dev/null 2>&1; then
  if [[ "$(python -c 'import sys; print(sys.version_info[0])' 2>/dev/null)" == "3" ]]; then
    python3() { python "$@"; }
  fi
fi

check_doc_refs() {
  # ── Every page the pack ships must resolve inside the pack ───────────────────
  # A pack is read offline with no repository beside it, and Markdown has no 404:
  # a page that links or names a file the pack does not hold is a dead end the
  # reader discovers and the vendor never does. The professor's first hour found
  # both halves of that (docs/reviews/A5-FIRST-HOUR-2026-12-29.md, F5 and F6): 19
  # links in shipped docs did not resolve, four pointing outside the pack
  # altogether, and three shipped pages carried vendor-only sections whose own
  # links named scripts no pack contains -- one of them deliberately vendor-only
  # (BETA-SEC-001).
  #
  # Checked, over every *.md in the pack root and ${PACK}/docs, enumerated from
  # the pack so a newly shipped page is in scope without touching this gate:
  #   link   every relative Markdown link target exists inside the pack
  #   name   every backticked token ending in .md resolves to a page in the pack
  #
  # NOT checked, so the verdict means only what it says:
  #   - http(s)/mailto targets, and bare #anchors: no file to resolve. Whether an
  #     anchor names a real heading is a different question this does not answer.
  #   - backticked paths that do not end in .md. `workspaces/my_station/config.yaml`,
  #     `results/docked_poses/<target>/...` and `/app/.docking_pro_build_mode` are
  #     container paths or files the customer creates, so checking them would be
  #     almost entirely false positives.
  #   - a bare lowercase .md name with no path. A run writes `summary.md` and
  #     `screening_summary.md` into its own results directory, and VALIDATION.md
  #     names both as outputs; those are artefacts of a run, not pages of this
  #     documentation. Every documentation page in this repo is UPPER_SNAKE_CASE,
  #     so the rule is: a backticked .md counts as a page reference when it
  #     carries a '/' (an explicit pack path, whatever its case) or its stem is
  #     UPPER_SNAKE_CASE. THE GAP THIS LEAVES is a dead reference to a lowercase
  #     page name written without a path -- `getting-started.md`. Add such a
  #     page and this check will not see bare references to it; name it
  #     UPPER_SNAKE_CASE, or write the reference as a link, and it will.
  #   - a *.md shipped anywhere else in the pack. Only the pack root and
  #     ${PACK}/docs are enumerated, so sdk/python/README.md -- which Pro and
  #     Enterprise packs do ship -- is never scanned. "A newly shipped page is
  #     in scope" above means a page added to a tier's docs=() array, not one
  #     copied in under a directory of its own.
  # So this does not certify that every path in every page resolves. It certifies
  # that every PAGE a shipped page points the reader at is in the pack.
  doc_refs_rc=0
  python3 - "${PACK}" <<'PY' || doc_refs_rc=$?
import os, re, sys

pack = sys.argv[1]
LINK = re.compile(r'\[[^\]]*\]\(([^)\s]+?)(?:\s+"[^"]*")?\)')
TICK = re.compile(r'`([^`\n]+)`')
# A documentation page in this repo is UPPER_SNAKE_CASE.md; a run's own
# `summary.md` is not a page. See the note above for the gap this leaves.
PAGE_NAME = re.compile(r'^[A-Z0-9][A-Z0-9_]*\.md$')
# Directories the install creates at run time. IQOQ_RUNBOOK.md names the report
# a run writes at workspaces/_compliance/iqoq/iqoq_report_latest.md; that path
# is correct and will never be in a pack.
RUNTIME_DIRS = ("workspaces/", "runs/", "results/", "backups/")
SKIP = ("http://", "https://", "mailto:", "tel:", "//")
# A page that ships only to a HIGHER tier may still be named by an all-tier
# page, provided the sentence says so. "the benchmark guide
# docs/BENCHMARK_PACK.md, included with the Pro and Enterprise packs" is not a
# dead end: it tells an Academic reader the page exists and is not theirs.
# CUSTOMER_INSTALL.md already used that convention for
# ENTERPRISE_SHARED_LAB_CHECKLIST.md before this gate existed, and five tests
# (test_benchmark_pack_docs_or_upgrade.py and friends) require those pointers.
# The exemption is deliberately narrow, in two ways:
#   - only the names below, listed rather than inferred, so a reference to a
#     page in NO tier's docs=() array -- BETA_SUPPORT.md, VENDOR_RELEASE.md --
#     still fails;
#   - and only when the reference's own line, or the one after it, says which
#     pack carries it. A bare "see docs/BENCHMARK_PACK.md" still fails, since
#     that is the dead end this gate exists to catch.
# WHAT THIS GIVES UP: the gate checks that a tier is NAMED near the reference,
# not that the named tier is the right one. "included with the Academic pack"
# beside a Pro-only page would pass here and is wrong; nothing checks that.
TIER_SCOPED = {
    "BENCHMARK_PACK.md", "MEDCHEM_PACK.md", "LIBRARY_PRESETS.md",
    "API_QUICKSTART.md", "SDK_QUICKSTART.md", "DESKTOP_TEST_MATRIX.md",
    "FIRST_PAID_HOUR.md", "SSO_SETUP.md", "SAML_SSO_OPTIONS.md",
    "SAML_BRIDGES.md", "SCIM_SETUP.md", "COMPLIANCE_PACK.md",
    "IQOQ_RUNBOOK.md", "IDENTITY_METERING.md", "ELN_CONNECTORS.md",
    "BENCHLING_LIVE_DEMO.md", "DEV_DESKTOP.md",
    "ENTERPRISE_SHARED_LAB_CHECKLIST.md",
}
# Records that ship to no pack: the decision log and the dated validation
# bundles. VALIDATION.md and SCIENTIFIC_LIMITATIONS.md cite these as the
# vendor's own records, which is attribution, not navigation.
VENDOR_RECORD = ("docs/decisions/", "docs/validation/")
TIER_WORDS = ("Pro", "Enterprise", "vendor", "not shipped", "not included")


def pages(root):
    out = []
    for d in (root, os.path.join(root, "docs")):
        if not os.path.isdir(d):
            continue
        for n in sorted(os.listdir(d)):
            if n.endswith(".md") and os.path.isfile(os.path.join(d, n)):
                out.append(os.path.join(d, n))
    return out


def inside(root, p):
    r, q = os.path.realpath(root), os.path.realpath(p)
    return q == r or q.startswith(r + os.sep)


def excused(text, at, tok):
    """A higher-tier page or vendor record, named with the pack that holds it."""
    if not (os.path.basename(tok) in TIER_SCOPED or tok.startswith(VENDOR_RECORD)):
        return False
    start = text.rfind("\n", 0, at) + 1
    stop = text.find("\n", at)
    stop = len(text) if stop == -1 else text.find("\n", stop + 1)
    window = text[start:len(text) if stop == -1 else stop]
    return any(w in window for w in TIER_WORDS)


found = pages(pack)
# A pack with no pages at all would pass this check vacuously, which is the one
# way a reference gate can be worse than none: it would read as "all references
# resolve" when nothing was read. Every tier copies CUSTOMER_INSTALL.md.
if not found:
    print("[assert-customer-pack]   pack holds no .md page at all (expected at "
          "least CUSTOMER_INSTALL.md)", file=sys.stderr)
    sys.exit(1)

bad = []
for page in found:
    rel = os.path.relpath(page, pack).replace("\\", "/")
    text = open(page, "rb").read().decode("utf-8", "replace")
    here = os.path.dirname(page)
    seen = set()
    for m in LINK.finditer(text):
        raw = m.group(1)
        if raw.startswith(SKIP) or raw.startswith("#"):
            continue
        target = raw.split("#", 1)[0]
        if not target:
            continue
        cand = os.path.join(here, target)
        if excused(text, m.start(), target):
            continue
        if not (inside(pack, cand) and os.path.exists(cand)) and ("link", raw) not in seen:
            seen.add(("link", raw))
            bad.append((rel, "link", raw))
    for m in TICK.finditer(text):
        tok = m.group(1).strip()
        if not tok.endswith(".md") or " " in tok or tok.startswith(SKIP):
            continue
        if "/" not in tok and not PAGE_NAME.match(tok):
            continue
        if tok.startswith(RUNTIME_DIRS):
            continue
        if excused(text, m.start(), tok):
            continue
        cands = (os.path.join(here, tok), os.path.join(pack, tok),
                 os.path.join(pack, "docs", tok))
        if not any(inside(pack, c) and os.path.exists(c) for c in cands) \
                and ("name", tok) not in seen:
            seen.add(("name", tok))
            bad.append((rel, "name", tok))

for rel, kind, tok in bad:
    print(f"[assert-customer-pack]   {rel}: {kind} -> {tok}", file=sys.stderr)
print(f"[assert-customer-pack]   scanned {len(found)} pages, "
      f"{len(bad)} unresolved reference(s)", file=sys.stderr)
sys.exit(1 if bad else 0)
PY
  if [[ "${doc_refs_rc}" -eq 127 ]]; then
    echo "[assert-customer-pack] WARN: python3 unavailable -- shipped-page references NOT checked" >&2
  elif [[ "${doc_refs_rc}" -ne 0 ]]; then
    fail "shipped pages reference pages this pack does not hold (listed above). Either ship the page (scripts/update-customer.sh docs=()), or name it in prose without a pack path -- see docs/VENDOR_RELEASE.md for the vendor half that came out of these pages."
  else
    pass "every shipped page's links and named pages resolve inside the pack"
  fi
}

# The tier comes from the pack directory name, and every tier-specific check
# below is guarded by it: the Academic no-GPU checks, the three Enterprise .env
# settings (AUDIT_HMAC_KEY, AUDIT_STRICT=1, API_REDACT_JOBS=1) and the
# Pro/Enterprise LICENSE_KEY check.
#
# "unknown" used to be the default for "the name matched nothing" AND the value
# for which no tier-specific check applies, so a pack whose directory had been
# renamed or copied -- "pack/", "docking-pro-pro-v1.0.4 (1)", a dir extracted
# from a zip, or a future fourth pack kind that release.sh's
# docking-pro-*-v${VERSION} glob still picks up -- skipped that whole half of
# the gate and printed PASS. Measured: one fixture Enterprise pack with no
# DOCKING_PRO_AUDIT_STRICT=1 failed as itself and PASSED renamed, same bytes.
#
# This script's own rule, from the no-arguments branch above: "a gate that
# checks nothing must not pass". An unrecognised name is now a usage error, and
# --tier says it explicitly for a pack that is deliberately named something
# else. Both kinds of pack reach this, because the WSL branch is further down.
base="$(basename "${PACK}")"
if [[ -n "${TIER_OVERRIDE}" ]]; then
  tier="${TIER_OVERRIDE}"
else
  tier=""
  case "${base}" in
    docking-pro-academic-*) tier=academic ;;
    docking-pro-enterprise-*) tier=enterprise ;;
    docking-pro-pro-*) tier=pro ;;
  esac
  if [[ -z "${tier}" ]]; then
    echo "[assert-customer-pack] FAIL: cannot tell which tier '${base}' is, so the" \
      "Academic GPU checks, the Enterprise .env checks (AUDIT_HMAC_KEY," \
      "AUDIT_STRICT, API_REDACT_JOBS) and the Pro/Enterprise LICENSE_KEY check" \
      "would all be skipped silently. Name the pack" \
      "docking-pro-{academic,pro,enterprise}-v<version> as update-customer.sh does," \
      "or pass --tier <academic|pro|enterprise> to check it deliberately." >&2
    exit 2
  fi
fi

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
# Exit 4 is "could not determine". A probe that cannot stat the file, or
# cannot create a temp file beside it, has learned nothing about the mode;
# reporting a mode it never read is how "cannot check" became "world-readable".
try:
    if not (os.stat(path).st_mode & stat.S_IROTH):
        sys.exit(0)
    fd, probe = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(path)))
    os.close(fd)
    try:
        os.chmod(probe, 0o600)
        can_store_perms = not (os.stat(probe).st_mode & stat.S_IROTH)
    finally:
        os.unlink(probe)
except OSError as exc:
    print("cannot determine .env mode: %s" % (exc,), file=sys.stderr)
    sys.exit(4)
sys.exit(1 if can_store_perms else 3)
PY
  # 0 not world-readable, 1 world-readable on a filesystem that stores
  # permissions, 3 world-readable where it cannot be fixed (chmod is a no-op).
  # Anything else means the probe did not run, which is not a verdict: with no
  # python3 on PATH the shell returns 127 and this used to read as
  # "world-readable", so the gate rejected a good pack for a reason that was
  # not true and said nothing about the missing interpreter. A check that
  # cannot run still fails the gate -- it is a release gate -- but it has to
  # say what actually happened.
  case "${perm_rc}" in
    0) pass ".env not world-readable (prefer chmod 600)" ;;
    1) fail ".env is world-readable (other-read); chmod 600 required" ;;
    3) echo "[assert-customer-pack] WARN: .env mode not enforceable on this filesystem" \
         "(Unix permissions are not stored, e.g. a Windows drive under WSL); chmod 600 it on the customer's Linux host." ;;
    127) fail "the .env mode check could not run: no python3 (or python) on PATH. This is not a verdict on the pack; install Python and run the gate again" ;;
    4) fail "the .env mode check could not run: the probe could not read .env or write beside it (reason above). This is not a verdict on the pack" ;;
    *) fail "the .env mode check could not run (exit ${perm_rc}); this is not a verdict on the pack" ;;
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
  shopt -s nullglob
  gpu_rootfs=("${PACK}"/arene-rootfs-gpu-*)
  shopt -u nullglob
  [[ "${#gpu_rootfs[@]}" -eq 0 ]] \
    || fail "Academic pack must not include a GPU rootfs (${gpu_rootfs[0]##*/})"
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

# --------------------------------------------------------------- WSL pack --
# Everything below this block is the Docker route's plumbing: compose files,
# the image tar, open.bat and the pack updaters. A WSL pack has none of them --
# the installer imports a rootfs and the desktop app starts it -- so it is
# checked here instead, and just as hard.
if [[ "${PACK_MODE}" == "wsl" ]]; then
  [[ "${#ROOTFS_FILES[@]}" -eq 1 ]] \
    || fail "a WSL pack must hold exactly one arene-rootfs-*.tar[.gz] (found ${#ROOTFS_FILES[@]})"
  rootfs="${ROOTFS_FILES[0]}"
  pass "rootfs ${rootfs##*/}"

  pack_version_file=""
  [[ -f "${PACK}/VERSION" ]] && pack_version_file="$(tr -d ' \r\n' < "${PACK}/VERSION")"
  if [[ -n "${pack_version_file}" ]]; then
    [[ "${rootfs##*/}" == "arene-rootfs-${pack_version_file}.tar"* ]] \
      || fail "${rootfs##*/} is not arene-rootfs-${pack_version_file}.tar.gz; the installer imports the rootfs the pack's VERSION names"
    pass "rootfs name matches VERSION ${pack_version_file}"
  fi

  # Same build as the Docker route, or the two ship different binaries and so
  # different scores. The digest can only be compared against a saved image, so
  # one has to be reachable: in the pack, or named with --image-tar.
  image_tar="${IMAGE_TAR_FOR_ROOTFS}"
  if [[ -z "${image_tar}" && -f "${PACK}/docking-pro-image.tar" ]]; then
    image_tar="${PACK}/docking-pro-image.tar"
  fi
  [[ -n "${image_tar}" ]] \
    || fail "no image tar to compare the rootfs against: pass --image-tar <docking-pro-image.tar> (release.sh builds both from one image)"
  [[ -f "${image_tar}" ]] || fail "--image-tar ${image_tar} does not exist"

  checker="$(cd "$(dirname "$0")" && pwd)/wsl/check_rootfs.py"
  [[ -f "${checker}" ]] || fail "scripts/wsl/check_rootfs.py is missing"
  # Git Bash on Windows has `python` and no `python3`; the rest of this script
  # calls python3 directly and three tests read those exact call sites out of
  # the file, so the fallback lives here rather than everywhere.
  rootfs_python="python3"
  command -v python3 >/dev/null 2>&1 || rootfs_python="python"
  command -v "${rootfs_python}" >/dev/null 2>&1 \
    || fail "no python3 (or python) on PATH to run check_rootfs.py with"
  "${rootfs_python}" -I "${checker}" "${rootfs}" --image-tar "${image_tar}" \
    ${pack_version_file:+--version "${pack_version_file}"} \
    || fail "the rootfs did not pass scripts/wsl/check_rootfs.py (see above)"
  pass "rootfs contents, build marker, image ENV, wsl.conf, data symlinks, licences"

  # We distribute the Debian packages themselves on this route, not an image of
  # them, so the notices file is not optional.
  [[ -f "${PACK}/THIRD_PARTY_NOTICES.txt" ]] \
    || fail "WSL pack missing THIRD_PARTY_NOTICES.txt (scripts/generate_third_party_notices.py)"
  pass "THIRD_PARTY_NOTICES.txt present"

  # The installer itself arrives with plan step 5; check its name when it is
  # there so a pack cannot ship a differently named exe the docs never mention.
  shopt -s nullglob
  installers=("${PACK}"/*.exe)
  shopt -u nullglob
  for exe in "${installers[@]}"; do
    [[ "${exe##*/}" == AreneDocking-Setup*.exe ]] \
      || fail "unexpected executable in the pack: ${exe##*/}"
  done
  [[ "${#installers[@]}" -eq 0 ]] \
    && echo "[assert-customer-pack] WARN: no AreneDocking-Setup.exe in the pack (plan step 5 builds it)" \
    || pass "installer named AreneDocking-Setup*.exe"

  check_doc_refs
  echo "[assert-customer-pack] PASS ${PACK}"
  exit 0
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
# Exit codes, not merely non-zero: 1 is the probe's verdict that the licensing
# is absent; anything else means the probe reached no verdict. Until 2026-12-28
# both read as "missing Ed25519 licensing", so a missing interpreter told the
# operator to rebuild a sound image. c62220e fixed that for the .env check and
# left these two call sites mapping every non-zero exit onto a specific factual
# claim about the tar.
cpu_licensing_rc=0
python3 - "${PACK}/docking-pro-image.tar" <<'PY' || cpu_licensing_rc=$?
import gzip, io, sys, tarfile

path = sys.argv[1]
# Prefer unique license_manager markers — bare "Ed25519" false-positives from
# gpg/libgcrypt/gnutls in base image layers.
needles = (b"_LICENSE_PUBLIC_KEY_B64", b"Ed25519PublicKey")

# Exit 4 is "could not determine", and it is never "absent". A tar this probe
# cannot read is not a tar without the thing being looked for, and the caller
# must not report it as one. Until 2026-12-28 an unopenable archive raised, the
# traceback exited 1, and 1 is the verdict "not present" -- the same conflation
# the call sites had, one layer down.
try:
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
except (OSError, tarfile.TarError) as exc:
    print("cannot read %s: %s" % (path, exc), file=sys.stderr)
    sys.exit(4)
# Read end to end with nothing matching: that is a verdict, and it is 1.
sys.exit(1)
PY
case "${cpu_licensing_rc}" in
  0) pass "CPU image has Ed25519 licensing" ;;
  1) fail "docking-pro-image.tar missing Ed25519 licensing (rebuild image; Jul 13 HMAC-only tars must not ship)" ;;
  127) fail "the Ed25519 licensing check could not run: no python3, and no python that is Python 3, on PATH. This is not a verdict on the pack; install Python 3 and run the gate again" ;;
  4) fail "the Ed25519 licensing check could not run: docking-pro-image.tar could not be read as an archive (reason above). This is not a verdict on the pack; a tar the probe cannot open is not a tar without licensing" ;;
  *) fail "the Ed25519 licensing check could not run (exit ${cpu_licensing_rc}); this is not a verdict on the pack" ;;
esac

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
  gpu_spa_rc=0
  python3 - "${PACK}/docking-pro-gpu-image.tar" <<'PY' || gpu_spa_rc=$?
import gzip, io, sys, tarfile

# 16#6: this used to fall back to a raw byte search for b"web/dist/index.html"
# over every layer. src/docking_pro/api/react_static.py contains that exact
# string in its "React UI build not found" error message, and /app/src ships in
# the image, so a GPU image with no web/dist at all passed the check. Only a
# real archive member named web/dist/index.html (or web/dist/assets/*) counts.
path = sys.argv[1]

# Exit 4 is "could not determine", and it is never "absent". A tar this probe
# cannot read is not a tar without the thing being looked for, and the caller
# must not report it as one. Until 2026-12-28 an unopenable archive raised, the
# traceback exited 1, and 1 is the verdict "not present" -- the same conflation
# the call sites had, one layer down.
try:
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
except (OSError, tarfile.TarError) as exc:
    print("cannot read %s: %s" % (path, exc), file=sys.stderr)
    sys.exit(4)
# Read end to end with nothing matching: that is a verdict, and it is 1.
sys.exit(1)
PY
  case "${gpu_spa_rc}" in
    0) pass "GPU image has React SPA (web/dist)" ;;
    1) fail "docking-pro-gpu-image.tar missing web/dist React SPA (rebuild Dockerfile.gpu with COPY web/dist)" ;;
    127) fail "the GPU SPA check could not run: no python3, and no python that is Python 3, on PATH. This is not a verdict on the pack; install Python 3 and run the gate again" ;;
    4) fail "the GPU SPA check could not run: docking-pro-gpu-image.tar could not be read as an archive (reason above). This is not a verdict on the pack" ;;
    *) fail "the GPU SPA check could not run (exit ${gpu_spa_rc}); this is not a verdict on the pack" ;;
  esac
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

check_doc_refs
echo "[assert-customer-pack] PASS ${PACK}"
