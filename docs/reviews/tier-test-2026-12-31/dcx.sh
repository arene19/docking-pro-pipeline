#!/usr/bin/env bash
# dcx.sh <pro|ent> "<env-file paths, space separated, MSYS style>" "<extra compose -f files>" <compose args...>
# Same project name / pack dir / override as tier-runner.sh's dc(), but with the env files and extra override I choose.
SP=/c/Users/Admin/AppData/Local/Temp/claude/s/043391883730/scratchpad
TREE=/c/Users/Admin/AppData/Local/DockingProBuild/repo/.claude/worktrees/tier-test-build
TAG=d8cfa6de
t="$1"; envfiles="$2"; extra="$3"; shift 3
args=(); for f in $envfiles; do args+=(--env-file "$(cygpath -w "$f")"); done
fargs=(-f docker-compose.customer.yml -f "$(cygpath -w $SP/pack-$t/override.yml)"); for f in $extra; do fargs+=(-f "$(cygpath -w "$f")"); done
cd "$TREE" && MSYS_NO_PATHCONV=1 docker compose -p "tier-$TAG-$t" --project-directory "$(cygpath -w $SP/pack-$t)" "${fargs[@]}" "${args[@]}" "$@"
