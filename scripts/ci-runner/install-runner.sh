#!/usr/bin/env bash
# install-runner.sh -- set up (or refresh) the self-hosted GitHub Actions runner.
# Run INSIDE WSL Ubuntu, as the user that will run the runner (no sudo is used anywhere).
#
#   first install, registering the runner (the token is short-lived and is read from stdin, so it
#   never appears in argv, `ps` or this repo):
#     gh api -X POST repos/arene19/docking-pro-pipeline/actions/runners/registration-token --jq .token |
#       wsl.exe -d Ubuntu -- bash /mnt/c/<path to this repo>/scripts/ci-runner/install-runner.sh --token-stdin
#
#   refresh hooks, .env and the service unit after this repo's hooks change (no token, no re-register):
#       wsl.exe -d Ubuntu -- bash /mnt/c/<path to this repo>/scripts/ci-runner/install-runner.sh --refresh
#
# It does not touch Windows, Docker, the suite lock, or anything outside ~/ci-runner and
# ~/.config/systemd/user. docs/CI-SELF-HOSTED-RUNNER.md says what the runner may and may not do.
set -euo pipefail

RUNNER_VERSION=2.339.1
RUNNER_SHA256=54f810059f43463d2caf9d57fec2fc04fab8f57fd207c6d77be57ff7f07ba11f
REPO_URL=https://github.com/arene19/docking-pro-pipeline
RUNNER_NAME=docking-ci-wsl
RUNNER_LABELS=docking-ci
BASE="$HOME/ci-runner"
TARBALL="$BASE/dl/actions-runner.tar.gz"
ROOT="$BASE/runner"
HOOKS="$BASE/hooks"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UNIT_DIR="$HOME/.config/systemd/user"
UNIT=docking-ci-runner.service

MODE=""
for a in "$@"; do
  case "$a" in
    --token-stdin) MODE=register ;;
    --refresh) MODE=refresh ;;
    *) echo "unknown argument: $a" >&2; exit 64 ;;
  esac
done
[ -n "$MODE" ] || { sed -n '2,14p' "${BASH_SOURCE[0]}" >&2; exit 64; }

say() { echo "[install-runner] $*"; }

# ---- 1. the runner itself: pinned version, verified, extracted once ----------------------
if [ ! -x "$ROOT/config.sh" ]; then
  [ -f "$TARBALL" ] || { say "missing $TARBALL (actions-runner-linux-x64-$RUNNER_VERSION.tar.gz)"; exit 1; }
  got=$(sha256sum "$TARBALL" | cut -d' ' -f1)
  if [ "$got" != "$RUNNER_SHA256" ]; then
    say "SHA-256 of $TARBALL is $got, expected $RUNNER_SHA256 for runner $RUNNER_VERSION; not extracting"; exit 1
  fi
  mkdir -p "$ROOT"
  tar -xzf "$TARBALL" -C "$ROOT"
  say "extracted runner $RUNNER_VERSION (sha256 verified) into $ROOT"
fi

# ---- 2. hooks: COPIES, not links, so a change to a checkout cannot change what the runner runs ------
mkdir -p "$HOOKS" "$BASE/state"
for f in ci-lock.sh docker-audit.sh job-started.sh job-completed.sh; do
  tr -d '\r' < "$HERE/$f" > "$HOOKS/$f.new"   # belt and braces: .gitattributes keeps *.sh LF
  chmod 755 "$HOOKS/$f.new"; mv -f "$HOOKS/$f.new" "$HOOKS/$f"
done
say "hooks installed in $HOOKS"

# ---- 3. the runner's environment: what keeps jobs off the live containers and image tags -----
cat > "$ROOT/.env" <<EOF
DOCKING_PRO_IMAGE=docking-pro:ci-runner
COMPOSE_PROJECT_NAME=dpci
ACTIONS_RUNNER_HOOK_JOB_STARTED=$HOOKS/job-started.sh
ACTIONS_RUNNER_HOOK_JOB_COMPLETED=$HOOKS/job-completed.sh
EOF
say "wrote $ROOT/.env"

# ---- 4. register -----------------------------------------------------------------------------
if [ "$MODE" = register ]; then
  IFS= read -r token || true
  [ -n "${token:-}" ] || { say "no token on stdin"; exit 1; }
  (
    cd "$ROOT"
    # ACTIONS_RUNNER_INPUT_* is how config.sh takes options without argv, so the token is not in `ps`.
    ACTIONS_RUNNER_INPUT_URL="$REPO_URL" ACTIONS_RUNNER_INPUT_TOKEN="$token" \
    ACTIONS_RUNNER_INPUT_NAME="$RUNNER_NAME" ACTIONS_RUNNER_INPUT_LABELS="$RUNNER_LABELS" \
    ACTIONS_RUNNER_INPUT_WORK=_work ACTIONS_RUNNER_INPUT_REPLACE=true \
      ./config.sh --unattended
  )
  unset token
fi
[ -f "$ROOT/.runner" ] || { say "runner is not configured yet ($ROOT/.runner missing); run with --token-stdin"; exit 1; }

# ---- 5. the service: a systemd USER unit (no sudo) --------------------------------------------------
START="$ROOT/bin/runsvc.sh"; [ -x "$START" ] || START="$ROOT/run.sh"
mkdir -p "$UNIT_DIR"
cat > "$UNIT_DIR/$UNIT" <<EOF
[Unit]
Description=docking-pro GitHub Actions runner ($RUNNER_NAME, label $RUNNER_LABELS)
After=network-online.target

[Service]
WorkingDirectory=$ROOT
# Clear our OWN hold if a kill, crash or WSL restart stranded it (ci-lock.sh never touches another holder's).
ExecStartPre=$HOOKS/ci-lock.sh release-stale-own
ExecStart=$START
ExecStopPost=$HOOKS/ci-lock.sh release-stale-own
KillMode=process
KillSignal=SIGTERM
TimeoutStopSec=5min
Restart=always
RestartSec=10

[Install]
WantedBy=default.target
EOF
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
systemctl --user daemon-reload
systemctl --user enable "$UNIT" >/dev/null 2>&1 || true
systemctl --user restart "$UNIT"
sleep 3
systemctl --user --no-pager --lines=0 status "$UNIT" | sed -n '1,4p' || true
if loginctl enable-linger "$USER" 2>/dev/null; then say "linger enabled: the service outlives logins"; else say "could not enable linger without sudo: the service lives only while a WSL session exists (docs/CI-SELF-HOSTED-RUNNER.md, 'keeping WSL up')"; fi
say "done. Labels: $RUNNER_LABELS. Check: gh api repos/arene19/docking-pro-pipeline/actions/runners"
