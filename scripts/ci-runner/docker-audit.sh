#!/usr/bin/env bash
# docker-audit.sh -- what did this job change on the SHARED Docker daemon?
#   docker-audit.sh before   (job-started, lock held): record containers, images, networks, volumes
#   docker-audit.sh after    (job-completed, before the lock is released): print the difference
#
# The suite lock is held between the two, so by convention no other chat runs anything heavy in
# that window; the live docking-pro-api container is unchanged unless something touched it. The
# only expected differences are ours: the image docking-pro:ci-runner (and the untagged layers
# a rebuild orphans) and containers / the network of compose project dpci. Anything else is
# printed under a WARNING line. This only reports; it never removes anything and never fails a job.
set -u
STATE_DIR="${DOCKING_CI_STATE_DIR:-$HOME/ci-runner/state}"
snap() {
  {
    echo "## containers (id name image)";  docker ps -a --format '{{.ID}} {{.Names}} {{.Image}}' | sort
    echo "## images (id repo:tag)";         docker images --format '{{.ID}} {{.Repository}}:{{.Tag}}' | sort
    echo "## networks (name)";              docker network ls --format '{{.Name}}' | sort
    echo "## volumes (name)";               docker volume ls --format '{{.Name}}' | sort
  }
}
case "${1:-}" in
  before)
    mkdir -p "$STATE_DIR"
    snap > "$STATE_DIR/docker-before.txt" 2>&1 || true
    echo "[docker-audit] recorded $(grep -vc '^##' "$STATE_DIR/docker-before.txt") docker objects before the job"
    ;;
  after)
    [ -f "$STATE_DIR/docker-before.txt" ] || { echo "[docker-audit] no 'before' snapshot; nothing to compare"; exit 0; }
    snap > "$STATE_DIR/docker-after.txt" 2>&1 || true
    d=$(diff "$STATE_DIR/docker-before.txt" "$STATE_DIR/docker-after.txt" | grep '^[<>]')
    if [ -z "$d" ]; then echo "[docker-audit] docker containers, images, networks and volumes: no difference across this job"; exit 0; fi
    echo "[docker-audit] difference across this job ('<' gone, '>' new):"; echo "$d" | sed 's/^/   /'
    other=$(echo "$d" | grep -vE 'dpci|docking-pro:ci-runner|<none>')
    if [ -n "$other" ]; then
      echo "[docker-audit] WARNING: changes that are not dpci / docking-pro:ci-runner / untagged layers:"; echo "$other" | sed 's/^/   /'
    else
      echo "[docker-audit] every difference is ours (dpci, docking-pro:ci-runner, untagged layers)"
    fi
    ;;
  *) echo "usage: $0 before|after" >&2; exit 64 ;;
esac
exit 0
