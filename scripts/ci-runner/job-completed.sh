#!/usr/bin/env bash
# Runner job-completed hook (ACTIONS_RUNNER_HOOK_JOB_COMPLETED). Runs after the last step,
# also when the job failed or was cancelled. Always exits 0: a failing cleanup must not turn a
# green job red, and it must still reach the lock release at the bottom.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
echo "[job-completed] $(date -u +%FT%TZ) job=${GITHUB_JOB:-?} run=${GITHUB_RUN_ID:-?}"

# Only compose project "dpci" -- the literal, never $COMPOSE_PROJECT_NAME: had the runner's .env
# lost the variable or been set to "repo", a cleanup keyed on it would remove the live stack.
# A cancelled step kills the docker CLI but not the container the daemon is running.
mine=$(docker ps -aq --filter "label=com.docker.compose.project=dpci" 2>/dev/null)
if [ -n "$mine" ]; then
  echo "[job-completed] removing containers of compose project dpci left by this job:"
  # shellcheck disable=SC2086
  docker rm -f $mine
fi
docker network rm dpci_default >/dev/null 2>&1 && echo "[job-completed] removed network dpci_default"

# Still holding the lock: what did this job change on the shared daemon? (report only)
"$HERE/docker-audit.sh" after
"$HERE/ci-lock.sh" release
echo "[job-completed] docker ps after (lock released):"
docker ps --format '   {{.Names}}  {{.Image}}  {{.Status}}' 2>&1
exit 0
