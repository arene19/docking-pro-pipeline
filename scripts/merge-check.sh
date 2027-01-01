#!/usr/bin/env bash
# ONE COMMAND IN FRONT OF EVERY MERGE. Pass or fail, no reading required.
#
#   bash scripts/merge-check.sh --session <local_…>   # everything: the suite at all three tiers, about 40 minutes
#   bash scripts/merge-check.sh --ci --session <…>    # a full gate; GitHub CI on this commit is the suite
#   bash scripts/merge-check.sh --quick               # rules + the academic suite, no image build
#   bash scripts/merge-check.sh --only "<step>"       # one step, never a pass
#   bash scripts/merge-check.sh --minutes <n>         # correct the lock file's estimate
#   bash scripts/merge-check.sh --list                # what it would run
#   --allow-behind / --allow-dirty   run a full gate on a stale / dirty tree anyway (the verdict says so)
# Exits: 0 pass, 1 fail, 2 green partial run, 3 stub run, 64 bad flag, 70 owner file not
#   written, 75 machine busy (NOT RUN), 76 REFUSED stale tree, 77 REFUSED dirty tree,
#   78 REFUSED --ci without a green CI run on this commit (nothing was run).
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
#   * A PASS is about a commit someone can name. Before the lock, docker or any step, the
#     tree's own scripts/tree-stamp.sh stamps the tree this run will test, and a FULL run on
#     a tree that is behind origin/main (or cannot say), or has uncommitted changes, is
#     REFUSED ("nothing was run", exit 76 / 77), so no lock is taken for it. The decision is
#     made from the stamp line itself, not from the stamp's exit code. Partial runs print the
#     stamp and a NOTE. The verdict names the commit at the START; if HEAD moved while the
#     gate ran, the verdict is FAIL. MERGE_CHECK_STAMP_NO_FETCH=1 is for tests: it adds
#     --no-fetch, which can only make a run refuse, never make a stale tree look current.
#   * THE SUITE RUNS AT EVERY TIER CI RUNS IT AT. Hosted CI runs tests/ three times, with
#     DOCKING_PRO_TIER = academic, pro, enterprise; on 2027-01-01 that matrix found 4 failures
#     that exist only under enterprise on a main that 233 merges had passed this gate, which then
#     set no tier at all. So `suite` is the academic leg and `suite-pro` and `suite-enterprise`
#     follow it, one after another inside the same lock hold (one heavy run at a time), each with
#     its own result line, and a `suite tiers:` roll-up names all three. --quick stays academic only.
#   * --ci swaps the local suite for GitHub's run of it on all three tiers, and only
#     for a commit this script has itself seen green (scripts/ci_suite_status.py). It is checked
#     before the lock, so a red or unfinished CI costs the machine nothing. A change made ONLY of
#     files that cannot reach the product or its image check (reaches_product) then skips web,
#     image and first-hour; the script decides that from the diff, never from a flag.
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
SHARDS="${MERGE_CHECK_SHARDS:-4}"
case "$SHARDS" in [1-8]) ;; *) echo "merge-check: MERGE_CHECK_SHARDS must be 1 to 8, not $SHARDS" >&2; exit 64 ;; esac
SESSION="${MERGE_CHECK_SESSION:-unknown}"
TAG="${SESSION:6:8}"; [ -n "$TAG" ] || TAG="nosess"
QUICK=0; LIST=0; ONLY=""; USE_LOCK=1; MINUTES=""; CI=0; ALLOW_BEHIND=0; ALLOW_DIRTY=0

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
    --ci) CI=1 ;;
    --allow-behind) ALLOW_BEHIND=1 ;;
    --allow-dirty) ALLOW_DIRTY=1 ;;
    --session) need_value "$1" "${2:-}"; SESSION="$2"; TAG="${SESSION:6:8}"; [ -n "$TAG" ] || TAG="nosess"; shift ;;
    -h|--help) sed -n '2,13p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) echo "merge-check: unknown argument $1" >&2; exit 64 ;;
  esac
  shift
done

# CI tested the commit as it merges into main, so neither waiver can be combined with it.
if [ "$CI" = 1 ] && { [ "$QUICK" = 1 ] || [ -n "$ONLY" ] || [ "$ALLOW_BEHIND" = 1 ] || [ "$ALLOW_DIRTY" = 1 ]; }; then
  echo "merge-check: --ci is a full gate on a current, clean commit: not with --quick, --only, --allow-behind or --allow-dirty" >&2
  exit 64
fi

STEPS=(rules suite suite-pro suite-enterprise web image first-hour)
[ "$CI" = 1 ] && STEPS=(rules web image first-hour)
[ "$QUICK" = 1 ] && STEPS=(rules suite)
[ -n "$ONLY" ] && STEPS=($ONLY)

describe() {
  case "$1" in
    rules) echo "the git guard, the rulebook size limit and the host-safe tests" ;;
    suite) echo "the whole pytest suite in containers at DOCKING_PRO_TIER=academic, in parts that must add up, tree copied to /app" ;;
    suite-pro) echo "the same suite again at DOCKING_PRO_TIER=pro (CI's second matrix leg)" ;;
    suite-enterprise) echo "the same suite again at DOCKING_PRO_TIER=enterprise (CI's third matrix leg)" ;;
    web)   echo "the React tests and the production build" ;;
    image) echo "build the customer image and run the release gate on it" ;;
    first-hour) echo "install-free walk: demo project, dock on Run-tab defaults, read the verdict" ;;
    *) echo "unknown step" ;;
  esac
}

# How long each step holds the machine, in minutes, rounded up. The owner file quotes
# the sum and other chats judge a dead hold by it, so one constant for every run is a
# false claim in either direction. Before 2027-01-01 the
# suite alone took 35 to 51 minutes. Correct these from the "took" column the
# summary prints; use --minutes for one unusual run.
step_minutes() {
  case "$1" in
    rules) echo 9 ;;  # 8m42s on a busy box, 2027-01-01
    suite|suite-pro|suite-enterprise) echo 8 ;;  # each tier leg: 5m27s in four parts on 2027-01-01 (academic); the same commit took 35m05s mounted, in one; correct from "took"
    web) echo 2 ;;
    image) echo 3 ;;
    first-hour) echo 4 ;;
    *) echo 1 ;;
  esac
}
if [ -z "$MINUTES" ]; then
  MINUTES=0
  for s in "${STEPS[@]}"; do [ "$s" = rules ] || MINUTES=$((MINUTES + $(step_minutes "$s"))); done
  # rules runs beside the other steps, so it only counts when it is the longer of the two.
  case " ${STEPS[*]} " in *" rules "*) m="$(step_minutes rules)"; [ "$MINUTES" -ge "$m" ] || MINUTES="$m" ;; esac
fi

if [ "$LIST" = 1 ]; then
  for s in "${STEPS[@]}"; do printf '%-16s %s\n' "$s" "$(describe "$s")"; done
  exit 0
fi

# ----------------------------------------------------------- which tree is this ---
# Stamp the tree this run will test BEFORE the lock, docker or any step, and refuse a full
# run on one that is not a commit someone can name. The refusal exits here, before
# `trap release` and `mkdir "$LOCK"`, so no lock is ever taken for it; --list, --help and
# argument errors never reach this point.
# The decision is made from the PARSED stamp line, not from the stamp's exit status alone:
# a stamp script that is missing, empty, garbled or `exit 0` is STALE, not "fine". A key is
# read only from a whole token that starts with `key=` and occurs once, so a worktree path
# that happens to contain `behind=9` cannot be mistaken for the field. `--tree "$REPO"` makes
# the stamp this tree's or nothing: a copy of the scripts sitting inside ANOTHER repository
# (not its root) is UNKNOWN, never the parent's stamp.
#   STALE = stamp exit not 0/4, or head is not a hex sha, or behind is not the integer 0,
#           or fetched is not a UTC timestamp (FAILED / SKIPPED / missing).
#   DIRTY = dirty is not the integer 0, or the stamp exited 4.
# Partial runs (--quick, --only) never print a pass, and a dirty tree is the normal state of
# a fast mid-work run, so they print the stamp and a NOTE and are not refused.
FULL=1; if [ -n "$ONLY" ] || [ "$QUICK" = 1 ]; then FULL=0; fi
STAMP_ARGS=(--require-current --require-clean --tree "$REPO")  # --tree: this root, or nothing
[ "${MERGE_CHECK_STAMP_NO_FETCH:-0}" = 1 ] && STAMP_ARGS+=(--no-fetch)
if [ -f scripts/tree-stamp.sh ]; then
  STAMP_OUT="$(bash scripts/tree-stamp.sh "${STAMP_ARGS[@]}" 2>&1)"
  STAMP_RC=$?
else
  STAMP_OUT="TREE-STAMP UNAVAILABLE: scripts/tree-stamp.sh is missing from this tree"
  STAMP_RC=127
fi
STAMP_LINE="$(printf '%s\n' "$STAMP_OUT" | grep -m1 '^TREE-STAMP ')"
[ -n "$STAMP_LINE" ] || STAMP_LINE="TREE-STAMP UNAVAILABLE: scripts/tree-stamp.sh printed no stamp (exit $STAMP_RC)"
read -ra STAMP_TOKENS <<< "$STAMP_LINE"
stamp_field() {
  local tok n=0 val='?'
  for tok in ${STAMP_TOKENS[@]+"${STAMP_TOKENS[@]}"}; do
    case "$tok" in "$1="*) n=$((n + 1)); val="${tok#"$1="}" ;; esac
  done
  if [ "$n" = 1 ]; then printf '%s' "$val"; else printf '?'; fi
}
T_HEAD="$(stamp_field head)"; T_BEHIND="$(stamp_field behind)"
T_DIRTY="$(stamp_field dirty)"; T_FETCHED="$(stamp_field fetched)"
HEAD_KNOWN=1
case "$T_HEAD" in ''|*[!0-9a-f]*) HEAD_KNOWN=0 ;; *) [ "${#T_HEAD}" -ge 12 ] || HEAD_KNOWN=0 ;; esac
STALE=0
case "$STAMP_RC" in 0|4) ;; *) STALE=1 ;; esac
[ "$HEAD_KNOWN" = 1 ] || STALE=1
[ "$T_BEHIND" = 0 ] || STALE=1
case "$T_FETCHED" in
  [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9]Z) ;;
  *) STALE=1 ;;
esac
DIRTY=0
[ "$T_DIRTY" = 0 ] || DIRTY=1
[ "$STAMP_RC" = 4 ] && DIRTY=1

echo "$STAMP_LINE"
REFUSE=0; BEHIND_MARK=""; DIRTY_MARK=""
if [ "$FULL" = 1 ]; then
  if [ "$STALE" = 1 ]; then
    if [ "$ALLOW_BEHIND" = 1 ]; then BEHIND_MARK=" (ALLOWED)"; else REFUSE=76; fi
  fi
  if [ "$DIRTY" = 1 ]; then
    if [ "$ALLOW_DIRTY" = 1 ]; then DIRTY_MARK=" (ALLOWED)"; elif [ "$REFUSE" = 0 ]; then REFUSE=77; fi
  fi
fi
if [ "$REFUSE" != 0 ]; then
  REASONS="$(printf '%s\n' "$STAMP_OUT" | grep -E '^(STALE|DIRTY):')"
  if [ "$STALE" = 1 ] && ! printf '%s\n' "$REASONS" | grep -q '^STALE:'; then
    REASONS="STALE: the stamp does not show this tree as current (head=$T_HEAD behind=$T_BEHIND fetched=$T_FETCHED, stamp exit $STAMP_RC)
$REASONS"
  fi
  if [ "$DIRTY" = 1 ] && ! printf '%s\n' "$REASONS" | grep -q '^DIRTY:'; then
    REASONS="$REASONS
DIRTY: the stamp shows dirty=$T_DIRTY (stamp exit $STAMP_RC)"
  fi
  printf '%s\n' "$REASONS" | grep -v '^$' >&2
  if [ "$REFUSE" = 76 ]; then
    echo "merge-check: REFUSED (stale tree), nothing was run. Merge origin/main into this branch (a merge commit, never rebase) and run again; --allow-behind runs it anyway and the verdict will say so." >&2
    [ "$DIRTY" = 1 ] && [ "$ALLOW_DIRTY" = 0 ] && echo "merge-check: nor is it shown clean (dirty=$T_DIRTY): commit first (never git stash), or add --allow-dirty." >&2
  else
    echo "merge-check: REFUSED (dirty tree), nothing was run. Commit your changes (never git stash) and run again; --allow-dirty runs it anyway and the verdict will say so." >&2
  fi
  exit "$REFUSE"
fi
if [ "$STALE" = 1 ]; then
  case "$T_BEHIND" in
    ''|*[!0-9]*|0) echo "NOTE: this tree is not shown to be current with origin/main (behind=$T_BEHIND fetched=$T_FETCHED); a green result is about this tree only." ;;
    *) echo "NOTE: this tree is ${T_BEHIND} commit(s) behind origin/main; PASS is about this tree, not the merged result." ;;
  esac
fi
if [ "$DIRTY" = 1 ]; then
  case "$T_DIRTY" in
    ''|*[!0-9]*) echo "NOTE: could not read whether this tree has uncommitted changes (dirty=$T_DIRTY)." ;;
    *) echo "NOTE: dirty=$T_DIRTY (uncommitted or untracked paths): a green result is about the files on disk, not about the commit." ;;
  esac
fi
TREE_DESC="tested tree at start: head=${T_HEAD} behind=${T_BEHIND}${BEHIND_MARK} dirty=${T_DIRTY}${DIRTY_MARK} fetched=${T_FETCHED}"

# ------------------------------------------------------------- CI as the suite ---
# Can this changed path alter the app, its image, or what the image step runs? Unknown means yes.
# docs/ outside these three folders ships in customer packs; the image step runs some tests.
reaches_product() {
  case "$1" in
    docs/reviews/*|docs/validation/*|docs/decisions/*) return 1 ;;
    tests/*/*) return 0 ;;
    tests/test_*.py) grep -qF "$1" scripts/smoke-test-image.sh; [ $? != 1 ] ;;
    *) return 0 ;;
  esac
}
no_ci() { echo "merge-check: REFUSED (no green CI), nothing was run. $1" >&2; exit 78; }
declare -a RESULTS
SKIPPED=""
if [ "$CI" = 1 ]; then
  SHA="$(git rev-parse --verify HEAD)" || no_ci "HEAD is unreadable."
  CHANGED="$(git diff --name-only --no-renames origin/main...HEAD)" || no_ci "The diff is unreadable."
  case "$CHANGED" in *.github/*) no_ci "This change edits CI itself, so CI cannot vouch for it: run the full gate without --ci." ;; esac
  ACTIONS="repos/{owner}/{repo}/actions"
  JSON="$(gh api "$ACTIONS/workflows/ci.yml/runs?head_sha=$SHA&per_page=100")" || no_ci "GitHub did not answer."
  RUN_ID="$(printf '%s' "$JSON" | python -I scripts/ci_suite_status.py run "$SHA")" || no_ci "See the reason above."
  RUN_ID="${RUN_ID%$'\r'}"
  JSON="$(gh api "$ACTIONS/runs/$RUN_ID/jobs?per_page=100")" || no_ci "GitHub did not answer."
  CI_LINE="$(printf '%s' "$JSON" | python -I scripts/ci_suite_status.py jobs "$SHA")" || no_ci "See the reason above."
  CI_LINE="${CI_LINE%$'\r'}"
  [ -n "$CI_LINE" ] || no_ci "The CI check said nothing."
  RESULTS+=("PASS suite (GitHub CI $CI_LINE)")
  LIGHT=1; [ -n "$CHANGED" ] || LIGHT=0
  while IFS= read -r f; do if reaches_product "$f"; then LIGHT=0; break; fi; done <<< "$CHANGED"
  if [ "$LIGHT" = 1 ]; then
    STEPS=(rules)
    SKIPPED="web image first-hour"
    RESULTS+=("SKIP $SKIPPED (every changed file is a test or a record that cannot reach the product)")
  fi
  printf '%s\n' "${RESULTS[@]}"
fi

# ---------------------------------------------------------------- the lock ---
HELD=0
SUITE_CONTAINERS=""; RULES_PID=""; RULES_DIR=""
# The suite's containers run in the background, so a signal no longer waits for them: stop them
# first, or the lock would be given up while they still load the machine.
release() {
  [ -z "$SUITE_CONTAINERS" ] || docker rm -fv $SUITE_CONTAINERS >/dev/null 2>&1
  SUITE_CONTAINERS=""
  [ -z "$RULES_PID" ] || kill "$RULES_PID" 2>/dev/null
  RULES_PID=""
  [ -z "$RULES_DIR" ] || rm -rf "$RULES_DIR"
  if [ "$HELD" = 1 ]; then rm -rf "$LOCK"; HELD=0; echo "[merge-check] lock released"; fi
}
# A handler that returns RESUMES the script: `trap release TERM` gave up the lock and then
# ran the remaining steps without it, and could still print PASS. So a signal must exit.
trap release EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

needs_machine=0
for s in "${STEPS[@]}"; do case "$s" in suite|suite-pro|suite-enterprise|image|first-hour) needs_machine=1 ;; esac; done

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
  # tests/test_tree_stamp.py and tests/test_merge_check_ci.py need git and bash. The runtime image has no git, so inside the
  # suite step its tests skip and could never go red there: they run here, on the host.
  # Most of their time is Windows starting git and bash, so they run in parts, judged like the suite's.
  # No bytecode: the suite step may be copying this tree at the same moment.
  local work i pids=()
  work="$(mktemp -d)" || return 1
  trap 'kill "${pids[@]}" 2>/dev/null; rm -rf "$work"; exit 143' TERM
  # On the build PC, Git's own usr/bin/bash.exe forks about 14 times slower than a byte-identical
  # copy under any other path (measured 2027-01-01, cause not found), and these tests are mostly
  # forks. So they use a copy. If it cannot be made they use the original: slower, same tests.
  mkdir -p "$work/bin"
  # Git Bash calls itself msys or cygwin depending on its version: ask for the file, not the name.
  if [ -f /usr/bin/bash.exe ] && ! cp /usr/bin/bash.exe "$work/bin/bash.exe"; then rm -f "$work/bin/bash.exe"; fi
  echo "[merge-check] rules tests use $(PATH="$work/bin:$PATH" type -P bash)"
  for ((i = 1; i <= SHARDS; i++)); do
    PATH="$work/bin:$PATH" SUITE_SHARD="$i/$SHARDS" SUITE_SPLIT_BY=test PYTHONPATH=scripts PYTHONDONTWRITEBYTECODE=1 \
      python -m pytest -q -p no:cacheprovider -p suite_split --no-header \
      tests/test_rulebook_stays_small.py tests/test_documented_flags_exist.py \
      tests/test_tree_stamp.py tests/test_merge_check_ci.py </dev/null >"$work/part-$i.log" 2>&1 &
    pids+=($!)
  done
  collect_parts rules "$work" "${pids[@]}"
}
# Wait for every part, show the log of any that failed, and let the judge decide.
collect_parts() {
  local what="$1" work="$2" i rc; shift 2
  for ((i = 1; i <= SHARDS; i++)); do
    wait "${!i}"
    rc=$?
    printf '\nSUITE-EXIT %s %s\n' "$i" "$rc" >>"$work/part-$i.log"
    echo "[merge-check] $what part $i of $SHARDS exited $rc"
    [ "$rc" = 0 ] || grep -v '^SUITE-PART ' "$work/part-$i.log" | tail -n 150
  done
  [ -z "${MERGE_CHECK_SUITE_LOGS:-}" ] || for ((i = 1; i <= SHARDS; i++)); do
    cp "$work/part-$i.log" "$MERGE_CHECK_SUITE_LOGS/$what-$i.log"; done
  cat "$work"/part-*.log | python -I scripts/suite_split.py judge "$SHARDS"
  rc=$?
  rm -rf "$work"
  return "$rc"
}
# The tree is COPIED onto Linux disk, not mounted: through the Windows mount a source file took
# about 7 ms to read and the suite sat idle for 50 minutes. Each part gets its own copy, so the
# parts cannot see each other's writes. --mode: the mount showed every file as 0777.
# One tier's leg. DOCKING_PRO_TIER is passed with -e, as CI's `docker compose run` does; without
# it the leg runs at whatever the image defaults to, which is how 4 enterprise-only failures
# got past 233 merges. The tier line is printed here, not only in the summary, so a red leg
# says which tier it was even when the scroll is read from the bottom. Containers are named
# mc-<tag>-suite-<part> (academic) and mc-<tag>-suite-<tier>-<part>, all under the lock prefix.
run_suite_tier() {
  local tier="$1" cname="$2" work i pids=() ids=()
  work="$(mktemp -d)" || return 1
  tar -C "$REPO" --mode=a+rwx --exclude=./.git --exclude=node_modules --exclude=__pycache__ --exclude=./.claude/worktrees \
    --exclude=./desktop/src-tauri/target -cf "$work/tree.tar" . || { rm -rf "$work"; return 1; }
  for ((i = 1; i <= SHARDS; i++)); do ids+=("${cname}-$i"); done
  SUITE_CONTAINERS="${ids[*]}"
  for ((i = 1; i <= SHARDS; i++)); do
    MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*' docker run --rm -i --name "${cname}-$i" \
      --mount type=volume,dst=/app,volume-nocopy=true -w /app -e HOME=/tmp \
      -e DOCKING_PRO_TIER="$tier" -e "SUITE_SHARD=$i/$SHARDS" -e PYTHONPATH=/app/scripts "$IMAGE_DEV" \
      sh -c 'tar -xf - -C /app && exec python -m pytest tests/ -q -p no:cacheprovider -p suite_split --no-header --tb=short </dev/null' \
      <"$work/tree.tar" >"$work/part-$i.log" 2>&1 &
    pids+=($!)
  done
  collect_parts "suite-$tier" "$work" "${pids[@]}"
  rc=$?
  SUITE_CONTAINERS=""
  if [ "$rc" = 0 ]; then echo "[merge-check] suite tier=${tier}: PASS"
  else echo "[merge-check] suite tier=${tier}: FAIL (exit ${rc})"; fi
  return "$rc"
}
run_suite() { run_suite_tier academic "mc-${TAG}-suite"; }
run_suite_pro() { run_suite_tier pro "mc-${TAG}-suite-pro"; }
run_suite_enterprise() { run_suite_tier enterprise "mc-${TAG}-suite-enterprise"; }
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

declare -a TIER_RESULTS=()
FAILED=0
# rules needs the host and every other step needs the containers or npm, so it runs beside them.
# Its output and its verdict are collected after the last of them.
if [ "${MERGE_CHECK_FAKE:-0}" != 1 ] && [ "${#STEPS[@]}" -gt 1 ] && [ "${STEPS[0]}" = rules ]; then
  RULES_DIR="$(mktemp -d)" || { echo "merge-check: no temporary folder" >&2; exit 1; }
  echo; echo "======== rules: started beside the other steps, reported at the end ========"
  rules_started="$(date -u +%H:%M:%S)"
  ( t0=$SECONDS; run_rules; echo "$? $((SECONDS - t0))" >"$RULES_DIR/rc" ) >"$RULES_DIR/log" 2>&1 &
  RULES_PID=$!
  STEPS=("${STEPS[@]:1}")
fi
for s in "${STEPS[@]}"; do
  echo; echo "======== ${s}: $(describe "$s") ========"
  started="$(date -u +%H:%M:%S)"; t0=$SECONDS
  if [ "${MERGE_CHECK_FAKE:-0}" = 1 ]; then
    case ",${MERGE_CHECK_FAKE_FAIL:-}," in *",${s},"*) false ;; *) true ;; esac
  else
    case "$s" in
      rules) run_rules ;;
      suite) run_suite ;;
      suite-pro) run_suite_pro ;;
      suite-enterprise) run_suite_enterprise ;;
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
  # The per-tier roll-up: one word per suite leg that ran, in the order it ran.
  case "$s" in suite) tier=academic ;; suite-pro) tier=pro ;; suite-enterprise) tier=enterprise ;; *) tier="" ;; esac
  if [ -n "$tier" ]; then
    if [ "$rc" = 0 ]; then TIER_RESULTS+=("${tier}=PASS"); else TIER_RESULTS+=("${tier}=FAIL"); fi
  fi
done
if [ -n "$RULES_PID" ]; then
  wait "$RULES_PID"
  echo; echo "======== rules: $(describe rules) ========"
  cat "$RULES_DIR/log"
  rc=""; secs=0
  read -r rc secs <"$RULES_DIR/rc"
  took="$((secs / 60))m$((secs % 60))s"
  # No status on file means rules never finished: that is a failure, not a pass.
  if [ "$rc" = 0 ]; then RESULTS+=("PASS rules (from $rules_started, took $took, beside the steps above)")
  else RESULTS+=("FAIL rules (from $rules_started, took $took, exit ${rc:-unknown})"); FAILED=1; fi
  rm -rf "$RULES_DIR"; RULES_PID=""; RULES_DIR=""
  STEPS=(rules "${STEPS[@]}")
fi

echo; echo "======== merge-check ========"
printf '%s\n' "${RESULTS[@]}"
if [ "${#TIER_RESULTS[@]}" -gt 0 ]; then echo "suite tiers: ${TIER_RESULTS[*]}"; fi
if [ "${MERGE_CHECK_FAKE:-0}" = 1 ]; then
  echo "THIS WAS A FAKE RUN (MERGE_CHECK_FAKE=1). Nothing was tested. ($TREE_DESC)"
  exit 3
fi
# The suite live-mounts this tree for the better part of an hour while agents keep working in
# it, so the commit named at the start may not be the one the steps ended on. Compare HEAD
# only (no fetch, no dirty compare: untracked files appear during a gate run on their own).
if [ "$HEAD_KNOWN" = 1 ]; then
  # `cd`, never `git -C "$REPO"`: $REPO is the MSYS form (/c/...), which a native git.exe cannot
  # open once MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*' are exported (CLAUDE.md has Git Bash do
  # that for `docker exec`). With -C, every real PASS there read "now UNREADABLE" and failed.
  END_HEAD="$(cd "$REPO" 2>/dev/null && git --no-optional-locks rev-parse HEAD 2>/dev/null)"
  case "$END_HEAD" in
    "$T_HEAD"*) ;;
    *) NOW_HEAD="${END_HEAD:0:12}"; [ -n "$NOW_HEAD" ] || NOW_HEAD=UNREADABLE
       echo "FAIL: HEAD moved while the gate ran (started at ${T_HEAD}, now ${NOW_HEAD}). Nothing above describes one commit: run the gate again. ($TREE_DESC)"
       exit 1 ;;
  esac
elif [ "$FULL" = 1 ]; then
  echo "NOTE: could not check whether HEAD moved during the run: no readable head at the start."
fi
if [ "$FULL" = 0 ]; then
  echo "PARTIAL RUN: $(printf '%s ' "${STEPS[@]}")-- this is not a merge-check pass. ($TREE_DESC)"
  [ "$FAILED" = 0 ] && exit 2
fi
if [ "$FAILED" = 0 ] && [ -n "$SKIPPED" ]; then
  echo "PASS (light): CI and rules passed; $SKIPPED skipped as unreachable by this change. Safe to merge. ($TREE_DESC)"; exit 0
fi
if [ "$FAILED" = 0 ]; then echo "PASS: every step ran and passed. Safe to merge. ($TREE_DESC)"; exit 0; fi
echo "FAIL: do not merge. Fix the step above, or say in the PR why it does not apply. ($TREE_DESC)"
exit 1
