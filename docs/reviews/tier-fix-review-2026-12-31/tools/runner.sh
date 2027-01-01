#!/usr/bin/env bash
# runner.sh: waits for go-file + a free suite lock with no older ready ticket, takes the lock with mkdir,
# builds web/dist and the green image from this worktree, then HOLDS the lock until $SP/release appears.
# Cleanup (trap, guarded by HELD, set only on my own successful mkdir): down every tier-14ba1c6a-* project, remove my lock.
set -u
B=C:/Users/Admin/AppData/Local/DockingProBuild; LOCK=$B/suite.lock; Q=$B/suite.queue
SP=/c/Users/Admin/AppData/Local/Temp/claude/s/576883435400/scratchpad
WT=/c/Users/Admin/AppData/Local/DockingProBuild/repo/.claude/worktrees/optimistic-edison-82f395
TAG=14ba1c6a; SESSION=local_14ba1c6a-6b25-4947-95f4-f8f09e8b67c5; IMG=docking-pro:tier-$TAG
STATE=$SP/runner.state; LOG=$SP/runner.log; HELD=0
state() { echo "$(date -u +%H:%M:%S) $*" >>"$LOG"; echo "$*" >"$STATE"; }
cleanup() {
  if [ "$HELD" = 1 ]; then
    for c in $(docker ps -a --format '{{.Names}}' | grep '^tier-14ba1c6a-'); do docker rm -f "$c" >>"$LOG" 2>&1; done
    rm -f "$LOCK/owner"; rmdir "$LOCK" 2>/dev/null; HELD=0; state RELEASED
  fi
}
trap cleanup EXIT INT TERM
my_ticket() { ls "$Q" | grep -- "-$TAG\$" | head -1; }
older_ticket_waiting() { # an older ticket (< 3h) that is not mine and not "READY: NOT YET"
  local now mine f ep; now=$(date -u +%s); mine=$(my_ticket | cut -d- -f1)
  for f in $(ls "$Q" | grep -E '^[0-9]+-'); do
    ep=${f%%-*}; [ "$f" = "$(my_ticket)" ] && continue
    [ "$ep" -lt "$mine" ] || continue
    [ $((now-ep)) -lt 10800 ] || continue
    grep -qiE '^READY:[[:space:]]*NOT YET' "$Q/$f" && continue
    echo "$f"; return 0
  done; return 1
}
state WAITING_FOR_GO
while :; do
  if [ -e "$SP/go" ] && ! older_ticket_waiting >/dev/null && mkdir "$LOCK" 2>/dev/null; then HELD=1; break; fi
  sleep 20
done
LOCK_DIR="$LOCK" bash "$B/write-lock-owner.sh" "tier-fix review (Pro/Ent/Academic stacks, red+green)" "$SESSION" 150 "tier-$TAG-" $$ >>"$LOG" 2>&1
rc=$?; if [ "$rc" != 0 ]; then state "FAILED owner-file rc=$rc"; exit 70; fi
state LOCK_TAKEN
docker ps --format '{{.Names}}' | grep -q "^tier-$TAG-" && { state "FAILED stale container with my prefix"; exit 71; }
( cd "$WT" && git fetch origin && git merge --no-edit origin/main ) >>"$LOG" 2>&1
( cd "$WT" && bash scripts/tree-stamp.sh --require-current --require-clean ) >>"$LOG" 2>&1; rc=$?
[ "$rc" = 0 ] || { state "FAILED tree-stamp rc=$rc"; exit 72; }
state WEB_BUILD
( cd "$WT/web" && npm ci --silent && npm run build ) >"$SP/web-build.log" 2>&1; rc=$?
[ "$rc" = 0 ] || { state "FAILED web build rc=$rc"; exit 73; }
state IMAGE_BUILD
( cd "$WT" && docker build --build-arg DOCKING_PRO_BUILD_MODE=customer -t "$IMG" . ) >"$SP/image-build.log" 2>&1; rc=$?
[ "$rc" = 0 ] || { state "FAILED image build rc=$rc"; exit 74; }
( cd "$WT" && bash scripts/tree-stamp.sh --require-current --image "$IMG" ) >>"$LOG" 2>&1
state READY_TO_USE
while [ ! -e "$SP/release" ]; do sleep 15; done
exit 0
