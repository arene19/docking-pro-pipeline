#!/usr/bin/env bash
# st.sh <red|green> <pro|ent|acad|x> "<env names, space separated (secrets/NAME.env)>" "<extra compose -f files>" <compose args...>
# red   = image docking-pro:tier-d8cfa6de (built from 54df6c4) + docker-compose.customer.yml AS OF 54df6c4
# green = image docking-pro:tier-14ba1c6a (built from origin/main 1c17568) + docker-compose.customer.yml of this tree
SP=/c/Users/Admin/AppData/Local/Temp/claude/s/576883435400/scratchpad
WT=/c/Users/Admin/AppData/Local/DockingProBuild/repo/.claude/worktrees/optimistic-edison-82f395
TAG=14ba1c6a
colour="$1"; slot="$2"; envs="$3"; extra="$4"; shift 4
case "$colour" in red) base=8300; img=docking-pro:tier-d8cfa6de; cf="$SP/red/docker-compose.customer.yml";;
                  green) base=8200; img=docking-pro:tier-$TAG; cf="$WT/docker-compose.customer.yml";; *) echo bad colour; exit 2;; esac
case "$slot" in pro) port=$((base+1));; ent) port=$((base+2));; acad) port=$((base+3));; x) port=$((base+4));; *) echo bad slot; exit 2;; esac
proj="tier-$TAG-$colour-$slot"; pack="$SP/pack/$colour-$slot"
mkdir -p "$pack"/{workspaces,runs,results,config,data}
# a customer pack ships config/ and data/ beside the compose file; an empty bind mount would shadow the image's copy
if [ ! -f "$pack/config/default.yaml" ]; then
  if [ "$colour" = red ]; then ref=54df6c4; else ref=HEAD; fi
  git -C "$WT" archive "$ref" config data | tar -x -C "$pack"
fi
cat > "$pack/override.yml" <<YML
services:
  docking-pro-api:
    container_name: $proj-api
    ports: !override
      - "127.0.0.1:$port:8000"
YML
echo "DOCKING_PRO_IMAGE=$img" > "$pack/image.env"
args=(--env-file "$(cygpath -w "$pack/image.env")")
for n in $envs; do args+=(--env-file "$(cygpath -w "$SP/tools/secrets/$n.env")"); done
fargs=(-f "$(cygpath -w "$cf")" -f "$(cygpath -w "$pack/override.yml")"); for f in $extra; do fargs+=(-f "$(cygpath -w "$f")"); done
cd "$WT" && MSYS_NO_PATHCONV=1 docker compose -p "$proj" --project-directory "$(cygpath -w "$pack")" "${fargs[@]}" "${args[@]}" "$@"
