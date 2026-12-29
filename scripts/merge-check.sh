#!/usr/bin/env bash
# ONE COMMAND IN FRONT OF EVERY MERGE. Pass or fail, no reading required.
#
#   bash scripts/merge-check.sh --session <local_…>   # everything, about an hour
#   bash scripts/merge-check.sh --quick               # rules + suite, no image build
#   bash scripts/merge-check.sh --only "<step>"       # one step, never a pass
#   bash scripts/merge-check.sh --minutes <n>         # correct the lock file's estimate
#   bash scripts/merge-check.sh --list                # what it would run
#
# Why this exists: on 2026-12-28 #172 merged and broke the release gate for 15
# hours and 72 merges. Every piece below already existed; nothing ran them
# together. The steps are the four the first review named, plus the walk a
# professor takes, which is the only step that has ever caught a beta blocker.
#
# RULES THIS FILE OBEYS, because the project has been bitten by each:
#   * A step that cannot run is a FAILURE, never a skip. A green run must mean
#     every step ran. `--only` is the one way to run less, and it says so.
#   * The exit status is captured on its own line, before anything else runs:
#     a pipe or a $(date) in the same line replaces it.
#   * The lock is released by a trap, guarded by a flag set only on our own
#     successful mkdir, so a dying run never clears somebody else's lock.
#   * MERGE_CHECK_FAKE=1 replaces every step with a stub, so the script's own
#     control (tests/test_merge_check.py) can prove it fails when a step fails
#     without a container. It prints a banner and always exits non-zero at the
#     end, so a fake run can never be mistaken for a pass.
set -u
cd "$(dirname "${BASH_SOURCE[0]}")/.."
REPO="$(pwd)"

LOCK="${MERGE_CHECK_LOCK:-C:/Users/Admin/AppData/Local/DockingProBuild/suite.lock}"
HELPER="${MERGE_CHECK_LOCK_HELPER:-C:/Users/Admin/AppData/Local/DockingProBuild/write-lock-owner.sh}"
IMAGE_DEV="${MERGE_CHECK_DEV_IMAGE:-docking-pro:1.0.4}"
IMAGE_CUSTOMER="${MERGE_CHECK_CUSTOMER_IMAGE:-docking-pro:merge-check}"
SESSION="${MERGE_CHECK_SESSION:-unknown}"
TAG="${SESSION:6:8}"; [ -n "$TAG" ] || TAG="nosess"
QUICK=0; LIST=0; ONLY=""; USE_LOCK=1; MINUTES=""

# An option that takes a value must get one. `--only` as the last argument used to
# set ONLY to nothing, which reads downstream as "no --only": all five steps ran and
# printed PASS. A following flag is a missing value too, not a step called --session.
need_value() {
  case "${2:-}" in
    -*) ;;
    *[![:space:]]*) return 0 ;;
  esac
  echo "merge-check: $1 needs a value" >&2
  exit 64
}

while [ $# -gt 0 ]; do
  case "$1" in
    --quick) QUICK=1 ;;
    --list) LIST=1 ;;
    --only) need_value "$1" "${2:-}"; ONLY="$2"; shift ;;
    --minutes) need_value "$1" "${2:-}"; MINUTES="$2"; shift
      case "$MINUTES" in *[!0-9]*|0*) echo "merge-check: --minutes needs a whole number above 0, not $MINUTES" >&2; exit 64 ;; esac ;;
    --no-lock) USE_LOCK=0 ;;
    --session) need_value "$1" "${2:-}"; SESSION="$2"; TAG="${SESSION:6:8}"; [ -n "$TAG" ] || TAG="nosess"; shift ;;
    -h|--help) sed -n '2,8p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) echo "merge-check: unknown argument $1" >&2; exit 64 ;;
  esac
  shift
done

STEPS=(rules suite web image first-hour)
[ "$QUICK" = 1 ] && STEPS=(rules suite)
[ -n "$ONLY" ] && STEPS=($ONLY)

describe() {
  case "$1" in
    rules) echo "the git guard, the rulebook size limit and the host-safe tests" ;;
    suite) echo "the whole pytest suite in the container, tree mounted at /app" ;;
    web)   echo "the React tests and the production build" ;;
    image) echo "build the customer image and run the release gate on it" ;;
    first-hour) echo "install-free walk: demo project, dock on Run-tab defaults, read the verdict" ;;
    *) echo "unknown step" ;;
  esac
}

# How long each step holds the machine, in minutes, rounded up. The owner file quotes
# the sum and other chats judge a dead hold by it, so one constant for every run is a
# false claim in either direction. From the full gates of 2026-12-29: the suite took 37
# and 51 minutes, and the slower whole gate 59. Correct these from the "took" column the
# summary prints; use --minutes for one unusual run.
step_minutes() {
  case "$1" in
    rules) echo 1 ;;
    suite) echo 52 ;;
    web) echo 2 ;;
    image) echo 3 ;;
    first-hour) echo 4 ;;
    *) echo 1 ;;
  esac
}
if [ -z "$MINUTES" ]; then
  MINUTES=0
  for s in "${STEPS[@]}"; do MINUTES=$((MINUTES + $(step_minutes "$s"))); done
fi

if [ "$LIST" = 1 ]; then
  for s in "${STEPS[@]}"; do printf '%-11s %s\n' "$s" "$(describe "$s")"; done
  exit 0
fi

# ---------------------------------------------------------------- the lock ---
HELD=0
release() { if [ "$HELD" = 1 ]; then rm -rf "$LOCK"; HELD=0; echo "[merge-check] lock released"; fi; }
# A handler that returns RESUMES the script: `trap release TERM` gave up the lock and then
# ran the remaining steps without it, and could still print PASS. So a signal must exit.
trap release EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

needs_machine=0
for s in "${STEPS[@]}"; do case "$s" in suite|image|first-hour) needs_machine=1 ;; esac; done

if [ "$needs_machine" = 1 ] && [ "$USE_LOCK" = 1 ] && [ "${MERGE_CHECK_FAKE:-0}" != 1 ]; then
  if mkdir "$LOCK" 2>/dev/null; then
    HELD=1
    LOCK_DIR="$LOCK" bash "$HELPER" "merge-check $TAG" "$SESSION" "$MINUTES" "mc-${TAG}-" $$ >/dev/null
    rc=$?
    if [ "$rc" != 0 ]; then
      echo "[merge-check] the lock owner file was not written (exit $rc). Fix the call or release the lock." >&2
      exit 70
    fi
    echo "[merge-check] lock taken, containers named mc-${TAG}-*"
  else
    echo "[merge-check] the machine is busy. Whoever holds it:" >&2
    cat "$LOCK/owner" 2>/dev/null >&2
    echo "[merge-check] NOT RUN. Wait for them, or pass --no-lock only if you know the box is yours." >&2
    exit 75
  fi
fi

# ---------------------------------------------------------------- the steps ---
run_rules() {
  python -I .claude/hooks/test_git_guard.py || return 1
  docker_or_host_pytest tests/test_rulebook_stays_small.py tests/test_documented_flags_exist.py
}
docker_or_host_pytest() {
  python -m pytest -q -p no:cacheprovider --no-header "$@"
}
run_suite() {
  local tree; tree="$(cygpath -w "$REPO" 2>/dev/null || echo "$REPO")"
  MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*' docker run --rm --name "mc-${TAG}-suite" \
    -v "${tree}:/app" -w /app -e HOME=/tmp "$IMAGE_DEV" \
    sh -c 'python -m pytest tests/ -q -p no:cacheprovider --no-header --tb=line'
}
run_web() {
  ( cd web && npm ci --silent && npm test -- --run && npm run build )
}
run_image() {
  ( cd web && npm ci --silent && npm run build ) || return 1
  docker build --build-arg DOCKING_PRO_BUILD_MODE=customer -t "$IMAGE_CUSTOMER" . || return 1
  bash scripts/smoke-test-image.sh "$IMAGE_CUSTOMER" "mc-${TAG}-smoke"
}
run_first_hour() {
  docker image inspect "$IMAGE_CUSTOMER" >/dev/null 2>&1 || {
    echo "[merge-check] first-hour needs the customer image; run the image step first" >&2; return 1; }
  bash scripts/first-hour-check.sh "$IMAGE_CUSTOMER" "mc-${TAG}-firsthour"
}

declare -a RESULTS
FAILED=0
for s in "${STEPS[@]}"; do
  echo; echo "======== ${s}: $(describe "$s") ========"
  started="$(date -u +%H:%M:%S)"; t0=$SECONDS
  if [ "${MERGE_CHECK_FAKE:-0}" = 1 ]; then
    case ",${MERGE_CHECK_FAKE_FAIL:-}," in *",${s},"*) false ;; *) true ;; esac
  else
    case "$s" in
      rules) run_rules ;;
      suite) run_suite ;;
      web) run_web ;;
      image) run_image ;;
      first-hour) run_first_hour ;;
      *) echo "merge-check: no such step: $s" >&2; false ;;
    esac
  fi
  rc=$?
  took="$(( (SECONDS - t0) / 60 ))m$(( (SECONDS - t0) % 60 ))s"
  if [ "$rc" = 0 ]; then RESULTS+=("PASS $s (from $started, took $took)")
  else RESULTS+=("FAIL $s (from $started, took $took, exit $rc)"); FAILED=1; fi
done

echo; echo "======== merge-check ========"
printf '%s\n' "${RESULTS[@]}"
if [ "${MERGE_CHECK_FAKE:-0}" = 1 ]; then
  echo "THIS WAS A FAKE RUN (MERGE_CHECK_FAKE=1). Nothing was tested."
  exit 3
fi
if [ -n "$ONLY" ] || [ "$QUICK" = 1 ]; then
  echo "PARTIAL RUN: $(printf '%s ' "${STEPS[@]}")-- this is not a merge-check pass."
  [ "$FAILED" = 0 ] && exit 2
fi
if [ "$FAILED" = 0 ]; then echo "PASS: every step ran and passed. Safe to merge."; exit 0; fi
echo "FAIL: do not merge. Fix the step above, or say in the PR why it does not apply."
exit 1
