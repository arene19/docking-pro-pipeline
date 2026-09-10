#!/usr/bin/env bash
# Install GNINA binary into /usr/local/bin/gnina
set -euo pipefail

GNINA_VERSION="${GNINA_VERSION:-1.3.2}"
GNINA_VARIANT="${GNINA_VARIANT:-default}"
DEST="/usr/local/bin/gnina"

if [[ "${GNINA_VARIANT}" == "cuda12.8" ]]; then
  URL="https://github.com/gnina/gnina/releases/download/v${GNINA_VERSION}/gnina.${GNINA_VERSION}.cuda12.8"
else
  URL="https://github.com/gnina/gnina/releases/download/v${GNINA_VERSION}/gnina.${GNINA_VERSION}"
fi

echo "Downloading GNINA ${GNINA_VERSION} (${GNINA_VARIANT})..."
curl -fsSL -o "${DEST}" "${URL}"
chmod +x "${DEST}"
"${DEST}" --help >/dev/null 2>&1 || "${DEST}" -h >/dev/null 2>&1 || true
echo "GNINA installed at ${DEST}"
