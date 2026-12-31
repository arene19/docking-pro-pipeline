#!/usr/bin/env bash
# tier-runner.sh -- waits for MY go-file, takes the suite lock with mkdir, builds web + the customer
# image from the detached origin/main worktree, starts the Pro and Enterprise containers, then holds
# everything until the release sentinel appears. Cleanup runs in a trap guarded by HELD (set only on
# my own successful mkdir). TaskStop would skip the trap: release with `touch $SP/release`.
set -u
B=C:/Users/Admin/AppData/Local/DockingProBuild
LOCK=$B/suite.lock
SP=/c/Users/Admin/AppData/Local/Temp/claude/s/043391883730/scratchpad
TREE=/c/Users/Admin/AppData/Local/DockingProBuild/repo/.claude/worktrees/tier-test-build
MAIN=/c/Users/Admin/AppData/Local/DockingProBuild/repo
TAG=d8cfa6de
IMG=docking-pro:tier-$TAG
SESSION=local_d8cfa6de-8193-4337-a295-0634e2739185
STATE=$SP/runner.state
LOG=$SP/runner.log
HELD=0
state() { echo "$(date -u +%H:%M:%S) $*" | tee -a "$LOG" >/dev/null; echo "$*" > "$STATE"; }

dc() { # dc <pro|ent> <compose args...>
  local t="$1"; shift
  local envs=()
  if [ "$t" = pro ]; then envs=(--env-file "$(cygpath -w $SP/secrets/pro.env)")
  else envs=(--env-file "$(cygpath -w $MAIN/.env)" --env-file "$(cygpath -w $SP/secrets/ent-override.env)"); fi
  ( cd "$TREE" && MSYS_NO_PATHCONV=1 docker compose -p "tier-$TAG-$t" \
      --project-directory "$(cygpath -w $SP/pack-$t)" \
      -f docker-compose.customer.yml -f "$(cygpath -w $SP/pack-$t/override.yml)" \
      "${envs[@]}" "$@" )
}
projname_ok() { # stop on name: repo, per CLAUDE.md
  local n; n="$(dc "$1" config 2>/dev/null | grep '^name:' | head -1)"
  [ "$n" = "name: tier-$TAG-$1" ] || { echo "refusing: compose project name is '$n'" >> "$LOG"; return 1; }
}
cleanup() {
  if [ "$HELD" = 1 ]; then
    for t in pro ent; do projname_ok $t && dc $t down >>"$LOG" 2>&1; done
    rm -f "$LOCK/owner"; rmdir "$LOCK" 2>/dev/null
    HELD=0
    state RELEASED
  fi
}
trap cleanup EXIT INT TERM

state WAITING_FOR_GO
while :; do
  if [ -e "$SP/go" ] && mkdir "$LOCK" 2>/dev/null; then HELD=1; break; fi
  sleep 20
done
LOCK_DIR="$LOCK" bash "$B/write-lock-owner.sh" "tier test (Pro+Enterprise, docs-only report PR)" "$SESSION" 150 "tier-$TAG-" $$ >>"$LOG" 2>&1
rc=$?
if [ "$rc" != 0 ]; then state "FAILED owner-file rc=$rc"; exit 70; fi
state LOCK_TAKEN
# nobody else may have a same-prefix container
docker ps --format '{{.Names}}' | grep -q "^tier-$TAG-" && { state "FAILED stale container with my prefix"; exit 71; }

( cd "$TREE" && bash scripts/tree-stamp.sh --require-current --require-clean ) >>"$LOG" 2>&1 || { state "FAILED tree-stamp before build"; exit 72; }
state WEB_BUILD
( cd "$TREE/web" && npm ci --silent && npm run build ) >"$SP/web-build.log" 2>&1 || { state "FAILED web build"; exit 73; }
state IMAGE_BUILD
( cd "$TREE" && docker build --build-arg DOCKING_PRO_BUILD_MODE=customer -t "$IMG" . ) >"$SP/image-build.log" 2>&1 || { state "FAILED image build"; exit 74; }
( cd "$TREE" && bash scripts/tree-stamp.sh --require-current --image "$IMG" ) >>"$LOG" 2>&1
state UP_STARTING
for t in pro ent; do
  projname_ok $t || { state "FAILED project name $t"; exit 75; }
  dc $t up -d >>"$LOG" 2>&1 || { state "FAILED compose up $t"; exit 76; }
done
for t in pro ent; do
  ok=0
  for _ in $(seq 1 90); do
    h="$(docker inspect -f '{{.State.Health.Status}}' tier-$TAG-$t-api 2>/dev/null)"
    [ "$h" = healthy ] && { ok=1; break; }
    sleep 2
  done
  [ "$ok" = 1 ] || { state "FAILED $t container never healthy (last=$h)"; exit 77; }
done
state UP_READY
while [ ! -e "$SP/release" ]; do sleep 15; done
exit 0
