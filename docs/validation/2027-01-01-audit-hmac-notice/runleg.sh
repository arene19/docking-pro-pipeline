#!/usr/bin/env bash
# runleg.sh <name-suffix> <image> <host-port> <hmac: unset|set> <strict: 0|1>
set -u
SP=${SP:?set SP to a folder holding secrets/ent-override.env (DOCKING_PRO_API_KEY=<throwaway>) and secrets/hmac-set.env (DOCKING_PRO_AUDIT_HMAC_KEY=<throwaway>)}
MAIN="$(git rev-parse --git-common-dir)/.."   # the main checkout: its .env carries the licence, passed with --env-file, never copied
sfx="$1"; img="$2"; port="$3"; hmac="$4"; strict="$5"
name="ahk-c3a8501e-$sfx"
extra=()
[ "$hmac" = set ] && extra+=(--env-file "$(cygpath -w $SP/secrets/hmac-set.env)")
MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*' docker run -d --name "$name" --restart unless-stopped \
  -p 127.0.0.1:$port:8000 \
  --env-file "$(cygpath -w $MAIN/.env)" --env-file "$(cygpath -w $SP/secrets/ent-override.env)" "${extra[@]}" \
  -e DOCKING_PRO_SSO_ENABLED= -e DOCKING_PRO_DEPLOY=customer -e DOCKING_PRO_UI=react -e DOCKING_PRO_API_REQUIRE_KEY=1 \
  -e DOCKING_PRO_ROOT=/app -e DOCKING_PRO_API_PORT=8000 -e DOCKING_PRO_API_BIND=0.0.0.0 -e MPLCONFIGDIR=/tmp/matplotlib \
  -e "DOCKING_PRO_AUDIT_STRICT=$([ "$strict" = 1 ] && echo 1)" \
  $([ "$hmac" = unset ] && echo "-e DOCKING_PRO_AUDIT_HMAC_KEY=") \
  "$img"
