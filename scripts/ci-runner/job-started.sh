#!/usr/bin/env bash
# Runner job-started hook (ACTIONS_RUNNER_HOOK_JOB_STARTED). Runs before any step of a job.
#   1. refuse to run at all unless the runner environment keeps the job OFF the live containers
#      and image tags (see the guard below);
#   2. take the box-wide suite lock (queue + mkdir + owner file; ci-lock.sh);
#   3. with the lock held, show what the daemon is running, and clear our OWN leftovers.
# A non-zero exit fails the job before it starts, which is the point of a guard.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
echo "[job-started] $(date -u +%FT%TZ) job=${GITHUB_JOB:-?} run=${GITHUB_RUN_ID:-?} event=${GITHUB_EVENT_NAME:-?} repo=${GITHUB_REPOSITORY:-?} sha=${GITHUB_SHA:-?}"

# ---- 1. the shared-daemon guard ------------------------------------------------------
# This runner shares ONE Docker daemon with the live docking-pro-api container and every
# chat's images. Two variables keep a job off them: COMPOSE_PROJECT_NAME stops compose
# naming networks/containers like the live stack (project "repo"), DOCKING_PRO_IMAGE stops
# `compose build` retagging docking-pro:1.0.4. If the runner's .env stops reaching jobs, the
# failure would be silent and destructive, so check here and fail loudly instead.
if [ "${COMPOSE_PROJECT_NAME:-}" != "dpci" ] || [ "${DOCKING_PRO_IMAGE:-}" != "docking-pro:ci-runner" ]; then
  echo "[job-started] REFUSING TO RUN: COMPOSE_PROJECT_NAME='${COMPOSE_PROJECT_NAME:-}' DOCKING_PRO_IMAGE='${DOCKING_PRO_IMAGE:-}'" >&2
  echo "  expected dpci and docking-pro:ci-runner from ~/ci-runner/runner/.env. Without them a job on this" >&2
  echo "  runner would share the compose project and image tag of the live docking-pro-api stack." >&2
  exit 1
fi

# Env names only, never values: a hook's environment is not ours to print.
if [ "${DOCKING_CI_DEBUG:-}" = 1 ]; then
  echo "[job-started] debug: github/runner env names:"; env | sed -n 's/^\(\(GITHUB\|RUNNER\|ACTIONS\)_[A-Z_]*\)=.*/\1/p' | sort | tr '\n' ' '; echo
  echo "[job-started] debug: ancestry of this hook:"; p=$$; for _ in 1 2 3 4 5 6; do ps -o pid=,ppid=,args= -p "$p" 2>/dev/null | cut -c1-150; p=$(ps -o ppid= -p "$p" 2>/dev/null | tr -d ' '); [ -z "$p" ] && break; done
fi

# ---- 2. the lock -------------------------------------------------------------------
# Run the waiter as a child and forward INT/TERM to it: the runner cancels a job by signalling THIS
# process, and a waiter that does not hear it keeps its ticket and later takes a lock for a dead job.
"$HERE/ci-lock.sh" acquire & waiter=$!
on_signal() { kill -TERM "$waiter" 2>/dev/null; wait "$waiter" 2>/dev/null; echo "[job-started] cancelled while waiting for the suite lock" >&2; exit 143; }
trap on_signal INT TERM
wait "$waiter"; rc=$?
trap - INT TERM
[ "$rc" = 0 ] || { echo "[job-started] the suite lock was not taken; failing the job before any step runs" >&2; exit 1; }

# ---- 3. lock held: look first, then clear only what is provably ours ---------------------
echo "[job-started] docker ps at job start (lock held):"
if ! docker ps --format '   {{.Names}}  {{.Image}}  {{.Status}}'; then
  echo "[job-started] docker is unreachable from WSL; releasing the lock and failing" >&2
  "$HERE/ci-lock.sh" release
  exit 1
fi
leftovers=$(docker ps -aq --filter "label=com.docker.compose.project=dpci")
if [ -n "$leftovers" ]; then
  echo "[job-started] removing leftover containers of compose project dpci (ours; a killed earlier job):"
  # shellcheck disable=SC2086
  docker rm -f $leftovers
fi
"$HERE/docker-audit.sh" before
exit 0
