#!/usr/bin/env bash
# ci-lock.sh -- take and release the box-wide suite lock for ONE self-hosted-runner job.
#   usage: ci-lock.sh acquire | release | release-stale-own
#
# Installed into ~/ci-runner/hooks/ by install-runner.sh and called by job-started.sh and
# job-completed.sh. It speaks the same protocol as every other chat on this box
# (CLAUDE.md, "Sharing the machine"): a ticket in suite.queue/, then `mkdir suite.lock`,
# then an owner file; release removes the lock directory.
#
# WHY THIS IS NOT write-lock-owner.sh. That helper records "MSYS <pid> / WINDOWS <pid>" and
# translates between them with the Git Bash `ps`. The holder here is a LINUX process inside
# WSL Ubuntu (the runner's Runner.Worker), and a Linux process has no Windows pid at all:
# wslhost.exe is not it, and `Get-Process -Id <n>` for any n answers nothing true about it.
# Inventing one would produce exactly the false-stranded / false-alive reading that helper
# exists to prevent. So the owner file written here says "WSL Ubuntu <pid>", says outright
# that no Windows pid exists, and gives the command that tests the real one:
#   wsl.exe -d Ubuntu -- ps -p <pid> -o pid,etime,cmd
# The pid is the Runner.Worker of the job, found by walking up from the hook, because the
# hook itself exits within a second of taking the lock and a bare $$ or $PPID of a shell
# that dies records a dead holder (the defect write-lock-owner.sh documents for itself).
#
# Everything the script touches is overridable so a test can point it at a scratch lock:
#   DOCKING_CI_LOCK_DIR, DOCKING_CI_QUEUE_DIR, DOCKING_CI_STATE_DIR, DOCKING_CI_HOLDER_PID,
#   DOCKING_CI_POLL_SECS, DOCKING_CI_MAX_WAIT_SECS, DOCKING_CI_EXPECT_MIN.
# Writing to the real lock needs none of them: the defaults ARE the real lock, so a test
# that forgets to override would damage a live holder -- tests/test_ci_runner_lock.py sets
# all three directories on every call and asserts so.
set -u

LOCK_DIR="${DOCKING_CI_LOCK_DIR:-/mnt/c/Users/Admin/AppData/Local/DockingProBuild/suite.lock}"
QUEUE_DIR="${DOCKING_CI_QUEUE_DIR:-/mnt/c/Users/Admin/AppData/Local/DockingProBuild/suite.queue}"
STATE_DIR="${DOCKING_CI_STATE_DIR:-$HOME/ci-runner/state}"
POLL_SECS="${DOCKING_CI_POLL_SECS:-30}"
MAX_WAIT_SECS="${DOCKING_CI_MAX_WAIT_SECS:-28800}"   # 8 h: a full queue is ~5 h of merge-checks
TICKET_MAX_AGE=10800                                   # CLAUDE.md: a ticket under 3 hours blocks
SESSION_MARK="docking-ci-runner"                       # the line that says "this hold is ours"
CONTAINER_PREFIX="dpci-"
COMPOSE_PROJECT="${COMPOSE_PROJECT_NAME:-dpci}"
SHA12="${GITHUB_SHA:-unknown}"; SHA12="${SHA12:0:12}"

log() { echo "[ci-lock] $*"; }
now() { date +%s; }

# Expected hold, in minutes, by job id. Only what the owner file quotes; an overrun is not a death.
expect_minutes() {
  if [ -n "${DOCKING_CI_EXPECT_MIN:-}" ]; then echo "$DOCKING_CI_EXPECT_MIN"; return; fi
  case "${GITHUB_JOB:-}" in
    test) echo 45 ;; e2e) echo 30 ;; sdk-tests) echo 10 ;; web-build) echo 15 ;; *) echo 60 ;;
  esac
}

# ---------------------------------------------------------------- the holder pid ---
proc_cmd() { tr '\0' ' ' < "/proc/$1/cmdline" 2>/dev/null; }
proc_alive() { [ -n "${1:-}" ] && kill -0 "$1" 2>/dev/null; }

# The Runner.Worker of this job: the nearest ancestor whose command line names it. Prints
# "<pid> verified" or "<pid> UNVERIFIED" (no such ancestor; falls back to the parent).
find_holder_pid() {
  if [ -n "${DOCKING_CI_HOLDER_PID:-}" ]; then echo "$DOCKING_CI_HOLDER_PID override"; return; fi
  local p=$PPID i=0
  while [ -n "$p" ] && [ "$p" -gt 1 ] 2>/dev/null && [ $i -lt 12 ]; do
    case "$(proc_cmd "$p")" in *Runner.Worker*) echo "$p verified"; return ;; esac
    p=$(ps -o ppid= -p "$p" 2>/dev/null | tr -d ' ')
    i=$((i + 1))
  done
  echo "$PPID UNVERIFIED"
}

# --------------------------------------------------------------------- the queue ---
ticket_is_not_ready() { tr -d '\r' < "$1" 2>/dev/null | grep -qiE '^READY:[[:space:]]*NOT YET'; }

# Print the name of a ticket that is AHEAD of ours, if any: READY, under 3 hours old, not ours.
# Order is the numeric epoch prefix, never the filename (CLAUDE.md, "Queue") -- EXCEPT that a CI
# ticket (`<epoch>-ci-...`, ours) is behind every non-CI ticket whatever its epoch. CI is generated
# work (every push makes more of it) and it queues with a fresh epoch each time, so by epoch alone it
# would outrank a merge-check a person is waiting on, because local waiters yield to any OLDER ticket.
# A CI job that waits costs minutes; a fix that waits costs the beta (asked for by the fix queue, 2027-01-01).
older_ticket() {
  local mine_epoch="$1" mine_name="$2" mine_ci=0 theirs_ci ahead f name epoch t
  case "$mine_name" in [0-9]*-ci-*) mine_ci=1 ;; esac
  t=$(now)
  [ -d "$QUEUE_DIR" ] || return 1
  for f in "$QUEUE_DIR"/*; do
    [ -f "$f" ] || continue
    name="${f##*/}"; epoch="${name%%-*}"
    [ "$name" = "$mine_name" ] && continue
    case "$epoch" in ''|*[!0-9]*) continue ;; esac
    [ $((t - epoch)) -ge "$TICKET_MAX_AGE" ] && continue
    theirs_ci=0; case "$name" in [0-9]*-ci-*) theirs_ci=1 ;; esac
    ahead=0
    if [ "$mine_ci" = 1 ] && [ "$theirs_ci" = 0 ]; then ahead=1
    elif [ "$epoch" -lt "$mine_epoch" ] || { [ "$epoch" -eq "$mine_epoch" ] && [[ "$name" < "$mine_name" ]]; }; then ahead=1
    fi
    [ "$ahead" = 1 ] || continue
    ticket_is_not_ready "$f" && continue
    echo "$name"; return 0
  done
  return 1
}

# --------------------------------------------------------------------- the owner ---
write_owner() {  # write_owner <token> <pid> <pid-status>
  local token="$1" pid="$2" status="$3" mins t_local t_utc end_utc n
  mins=$(expect_minutes); n=$(now)
  t_local=$(date -d "@$n" '+%H:%M:%S %z'); t_utc=$(date -u -d "@$n" '+%H:%M:%S')
  end_utc=$(date -u -d "@$((n + mins * 60))" '+%H:%M:%S')
  {
    echo "CI job ${GITHUB_JOB:-?} (run ${GITHUB_RUN_ID:-?}, ${GITHUB_EVENT_NAME:-?} @ $SHA12) on the WSL self-hosted runner"
    echo "session: $SESSION_MARK (GitHub Actions runner in WSL Ubuntu; no Claude session owns this hold)"
    echo "holder-token: $token"
    echo "pid: WSL Ubuntu $pid (Runner.Worker of this job; $status) -- NO WINDOWS PID EXISTS for it"
    echo "  ^ test it inside WSL:  wsl.exe -d Ubuntu -- ps -p $pid -o pid,etime,cmd"
    echo "    Get-Process -Id <anything> proves nothing either way: the holder is a Linux process,"
    echo "    and an MSYS pid test is just as meaningless."
    echo "containers: ${CONTAINER_PREFIX}*  <- durable identifier (COMPOSE_PROJECT_NAME=$COMPOSE_PROJECT; compose run names dpci-docking-pro-run-*)"
    echo "taken: $t_local (= $t_utc UTC)"
    echo "expect ~${mins} min, about ${end_utc} UTC. An overrun looks exactly like a death; it is not."
    echo "STALE only if ALL hold: no ${CONTAINER_PREFIX}* container, AND \`wsl.exe -d Ubuntu -- ps -p $pid\` is empty,"
    echo "  AND \`wsl.exe -d Ubuntu -- systemctl --user is-active docking-ci-runner\` is not 'active',"
    echo "  AND the clock well past the time above. Then TELL the box owner (who runs the runner) -- do not remove it."
    echo "  (The runner clears its own dead hold when it restarts; see scripts/ci-runner/ci-lock.sh release-stale-own.)"
  } > "$LOCK_DIR/owner.tmp.$$" && mv -f "$LOCK_DIR/owner.tmp.$$" "$LOCK_DIR/owner"
}

owner_field() { tr -d '\r' < "$LOCK_DIR/owner" 2>/dev/null | sed -n "s/^$1: //p" | head -n 1; }

# ------------------------------------------------------------------------ acquire ---
HELD=0; TICKET=""; SLEEP_PID=""
cleanup_acquire() {
  [ -n "$SLEEP_PID" ] && kill "$SLEEP_PID" 2>/dev/null
  [ -n "$TICKET" ] && rm -f "$TICKET"
  # The flag is set only on OUR successful mkdir, so a dying waiter never clears someone else's lock.
  if [ "$HELD" = 1 ] && [ "${ACQUIRED_OK:-0}" != 1 ]; then rm -rf "$LOCK_DIR"; fi
}

cmd_acquire() {
  cmd_release_stale_own
  local epoch name first_wait=1 waited=0 blocker holder_line found hpid hstatus
  found=$(find_holder_pid); hpid="${found%% *}"; hstatus="${found#* }"
  epoch=$(now)
  name="${epoch}-ci-${GITHUB_RUN_ID:-0}-${GITHUB_JOB:-job}-$$"
  TICKET="$QUEUE_DIR/$name"
  mkdir -p "$QUEUE_DIR" "$STATE_DIR" || { log "cannot create $QUEUE_DIR / $STATE_DIR"; return 1; }
  trap 'cleanup_acquire; exit 143' TERM
  trap 'cleanup_acquire; exit 130' INT
  trap 'cleanup_acquire' EXIT
  {
    echo "job: CI job '${GITHUB_JOB:-?}' of ${GITHUB_WORKFLOW:-?} run ${GITHUB_RUN_ID:-?} (${GITHUB_REPOSITORY:-?} ${GITHUB_EVENT_NAME:-?} @ $SHA12)"
    echo "session: $SESSION_MARK (GitHub Actions self-hosted runner in WSL Ubuntu; no Claude session)"
    echo "READY: YES"
    echo "container prefix: $CONTAINER_PREFIX"
    echo "expected duration: $(expect_minutes) minutes from taking the lock"
    echo "note: written by scripts/ci-runner/ci-lock.sh. The runner's job-started hook polls the lock and every OLDER READY"
    echo "      ticket under 3 h, takes the lock, removes this ticket; the job-completed hook releases the lock."
    echo "written: $(date '+%F %T %z') (= $(date -u '+%F %T') UTC)"
  } > "$TICKET"
  log "queued as $name; waiting for older tickets and the lock (poll ${POLL_SECS}s, give up after ${MAX_WAIT_SECS}s)"
  while :; do
    # A cancelled job, a stopped runner: the Runner.Worker is gone and nobody is waiting any more. An
    # orphaned waiter that later took the lock would strand it, so stop waiting the moment it dies.
    if [ "$hstatus" != UNVERIFIED ] && ! proc_alive "$hpid"; then
      log "holder process $hpid is gone (job cancelled or runner stopped); leaving the queue without the lock"
      return 1
    fi
    blocker=$(older_ticket "$epoch" "$name")
    if [ -z "$blocker" ]; then
      if mkdir "$LOCK_DIR" 2>/dev/null; then HELD=1; break; fi
    fi
    if [ "$waited" -ge "$MAX_WAIT_SECS" ]; then
      log "gave up after ${waited}s without the lock. Nothing of the lock was touched."
      [ -n "$blocker" ] && log "  older ticket still ahead: $blocker"
      [ -f "$LOCK_DIR/owner" ] && { log "  current holder:"; head -n 3 "$LOCK_DIR/owner" | sed 's/^/    /'; }
      return 1
    fi
    if [ "$first_wait" = 1 ] || [ $((waited % 300)) -lt "$POLL_SECS" ]; then
      holder_line=$(head -n 1 "$LOCK_DIR/owner" 2>/dev/null | tr -d '\r')
      log "waiting ${waited}s: ${blocker:+older ticket $blocker; }lock holder: ${holder_line:-none (lock free, an older ticket is ahead)}"
      first_wait=0
    fi
    # interruptible: a plain `sleep` would defer the TERM trap for up to POLL_SECS
    sleep "$POLL_SECS" & SLEEP_PID=$!
    wait "$SLEEP_PID" 2>/dev/null; SLEEP_PID=""
    waited=$((waited + POLL_SECS))
  done

  local pid status token
  pid="$hpid"; status="$hstatus"
  if [ "$status" != UNVERIFIED ] && ! proc_alive "$pid"; then
    log "holder process $pid died while the lock was being taken; releasing it"
    return 1
  fi
  token="$(date +%s)-$$-$RANDOM"
  if ! write_owner "$token" "$pid" "$status"; then
    log "LOCK DIR TAKEN BUT THE OWNER FILE COULD NOT BE WRITTEN -- releasing it rather than leave a hold nobody can trace."
    return 1
  fi
  printf 'token=%s\npid=%s\njob=%s\nrun=%s\ntaken=%s\n' "$token" "$pid" "${GITHUB_JOB:-?}" "${GITHUB_RUN_ID:-?}" "$(now)" > "$STATE_DIR/holding"
  ACQUIRED_OK=1
  rm -f "$TICKET"; TICKET=""
  log "LOCK HELD after ${waited}s. Owner file now reads:"
  sed 's/^/    | /' "$LOCK_DIR/owner"
  [ "$status" = UNVERIFIED ] && log "WARNING: no Runner.Worker ancestor found; pid $pid is the hook's parent and may be shorter-lived than the job."
  return 0
}

# ------------------------------------------------------------------------ release ---
cmd_release() {
  local token
  [ -f "$STATE_DIR/holding" ] || { log "no hold recorded by this runner; nothing to release"; return 0; }
  token=$(sed -n 's/^token=//p' "$STATE_DIR/holding" | head -n 1)
  if [ -n "$token" ] && [ "$(owner_field holder-token)" = "$token" ]; then
    rm -rf "$LOCK_DIR" && log "LOCK RELEASED (token matched the owner file)"
  else
    log "WARNING: the lock's owner file does not carry this runner's token; leaving $LOCK_DIR alone."
    [ -d "$LOCK_DIR" ] && head -n 3 "$LOCK_DIR/owner" 2>/dev/null | sed 's/^/    /'
  fi
  rm -f "$STATE_DIR/holding"
  return 0
}

# A lock whose owner file says it is OURS and whose holder process is gone. Only ever our
# own hold: a foreign owner file, or none, is left alone (CLAUDE.md: never clear a lock you
# did not take). The runner runs one job at a time, so at job start or service start a hold of
# ours with a dead Runner.Worker was stranded by a kill, a crash or a WSL restart.
cmd_release_stale_own() {
  [ -d "$LOCK_DIR" ] || return 0
  [ "$(owner_field session | cut -d' ' -f1)" = "$SESSION_MARK" ] || return 0
  local line pid
  line=$(tr -d '\r' < "$LOCK_DIR/owner" | sed -n 's/^pid: WSL Ubuntu \([0-9][0-9]*\) .*/\1/p' | head -n 1)
  pid="$line"
  if proc_alive "$pid" && case "$(proc_cmd "$pid")" in *Runner.Worker*) true ;; *) [ -n "${DOCKING_CI_HOLDER_PID:-}" ] ;; esac; then
    log "our lock is held by live pid $pid; leaving it"
    return 0
  fi
  log "our own hold has a dead holder (pid ${pid:-unreadable}); removing it"
  rm -rf "$LOCK_DIR"; rm -f "$STATE_DIR/holding"
  return 0
}

case "${1:-}" in
  acquire) cmd_acquire ;;
  release) cmd_release ;;
  release-stale-own) cmd_release_stale_own ;;
  *) echo "usage: $0 acquire | release | release-stale-own" >&2; exit 64 ;;
esac
