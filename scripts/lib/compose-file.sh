#!/usr/bin/env bash
# Shared compose-file resolver — sources scripts/resolve-compose-file.py
# Usage: source scripts/lib/compose-file.sh
#        COMPOSE_FILE="$(compose_file_resolve "${PWD}" "${COMPOSE_GPU:-0}")"

compose_file_resolve() {
  local root="${1:-.}"
  local gpu="${2:-0}"
  local script_dir
  script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
  local resolver="${script_dir}/resolve-compose-file.py"
  if [[ ! -f "${resolver}" ]]; then
    echo "docker-compose.yml"
    return 0
  fi
  local py="python3"
  if ! command -v python3 &>/dev/null; then
    py="python"
  fi
  if [[ "${gpu}" == "1" ]]; then
    "${py}" "${resolver}" --root "${root}" --gpu
  else
    "${py}" "${resolver}" --root "${root}"
  fi
}
