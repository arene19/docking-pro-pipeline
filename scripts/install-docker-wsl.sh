#!/usr/bin/env bash
# One-time Docker setup for Ubuntu/WSL (run with sudo once).
# Usage: sudo bash scripts/install-docker-wsl.sh
set -euo pipefail

if [[ "${EUID:-$(id -u)}" -ne 0 ]]; then
  echo "Run as root: sudo bash scripts/install-docker-wsl.sh"
  exit 1
fi

TARGET_USER="${SUDO_USER:-$USER}"
echo "Installing Docker for user: ${TARGET_USER}"

export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y docker.io docker-compose-v2 ca-certificates curl

systemctl enable docker 2>/dev/null || true
service docker start 2>/dev/null || systemctl start docker 2>/dev/null || true

usermod -aG docker "${TARGET_USER}" 2>/dev/null || true

echo ""
echo "Docker installed."
echo "IMPORTANT: Log out and back in (or run: newgrp docker) so group membership applies."
echo "Then from the project folder run:  ./start.sh"
