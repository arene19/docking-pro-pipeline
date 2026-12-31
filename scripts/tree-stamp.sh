#!/usr/bin/env bash
# WHICH COMMIT IS THIS, AND IS IT CURRENT? One line per thing you are about to make a
# claim about. Quote the line next to the claim.
#
#   bash scripts/tree-stamp.sh --require-current     # exit 3 unless this tree holds all of origin/main
#   bash scripts/tree-stamp.sh --require-clean       # exit 4 if any change or untracked file
#   bash scripts/tree-stamp.sh --image docking-pro:1.0.4 --image docking-pro:merge-check
#   bash scripts/tree-stamp.sh --no-fetch            # no network: behind=? and --require-current refuses
#   bash scripts/tree-stamp.sh --tree DIR            # DIR must be a git work tree's ROOT, else UNKNOWN
#
# TREE-STAMP  path= head= branch= origin_main= behind= ahead= dirty= fetched=
# IMAGE-STAMP tag= id= created= revision= older_than_head=
# Exits: 0 stamp printed; 3 STALE (with --require-current); 4 DIRTY (with --require-clean;
# 3 wins if both); 64 bad argument. The stamps always print first; STALE:/DIRTY: go to stderr.
#
# Why: agents kept reporting on a stand-in for the thing they were asked about -- a worktree
# behind origin/main, an image built from some earlier tree. This is the TREE'S OWN COPY: a
# branch that edits it is judged by its own stamp, like every other gate step.
#
# RULES THIS FILE OBEYS:
#   * It never prints a stale-but-confident number. behind/ahead/origin_main come only from
#     an origin/main that THIS RUN fetched (explicit refspec, 3 tries, 2 s apart, 20 s each:
#     sibling worktrees share refs/remotes/origin/main and a fetch can lose a ref lock).
#     Failed or skipped fetch: behind=? ahead=? origin_main=UNKNOWN, never the days-old ref.
#   * A thing it cannot read prints UNKNOWN / UNAVAILABLE / `?`, never an empty field and never
#     a default that looks like an answer. `behind=?` is not `behind=0`.
#   * `ahead` is NOT a fault: a PR branch is ahead of origin/main by definition. Only `behind`
#     (or not knowing) is stale. behind counts commits on origin/main that HEAD cannot reach,
#     so a branch rebased onto current main reads 0 and a merge of an OLDER main reads >0.
#   * `dirty` counts tracked changes AND untracked files git does not ignore (a container that
#     mounts the tree sees both). Paths git is told to ignore, `assume-unchanged` and
#     sparse-checkout paths are invisible to it.
#   * The caller's git environment is not trusted: GIT_DIR and friends are unset, and the
#     untracked-files setting of the repo's own config is overridden (status.showUntrackedFiles=no
#     would otherwise make an untracked file read dirty=0).
#   * With --tree DIR (merge-check passes its own root) the stamp is of DIR or of nothing: a
#     directory that sits INSIDE another repository without being its root (an exported copy
#     under a checkout) prints head=UNKNOWN, never the parent repository's stamp. Without
#     --tree a subdirectory stamps the repository it is in, as git does.
#   * A missing image prints id=MISSING; a docker that cannot be asked (not installed, daemon
#     down, unreadable answer) prints id=UNAVAILABLE. Those are different facts.
#   * older_than_head=yes means the image was created before HEAD's commit time, so it cannot
#     contain HEAD. `no` proves NOTHING (a cached rebuild can have an older Created than the
#     commit it holds; commit time is a clock); nothing may act on it. revision= is the image's
#     org.opencontainers.image.revision label: NONE until the Dockerfiles carry one.
#   * NOT COVERED: an `origin` URL that is itself a stale mirror; clock skew in older_than_head;
#     what an image was really built from; which model is answering.
#   * TREE_STAMP_BACKOFF=<seconds> replaces the 2 s between fetch attempts (tests). It cannot
#     change what is printed, only how long a failing fetch takes.
set -u
export LC_ALL=C GIT_TERMINAL_PROMPT=0
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES \
      GIT_COMMON_DIR GIT_NAMESPACE GIT_CEILING_DIRECTORIES

REQUIRE_CURRENT=0; REQUIRE_CLEAN=0; FETCH=1; IMAGES=(); TREE_ARG=""
while [ $# -gt 0 ]; do
  case "$1" in
    --require-current) REQUIRE_CURRENT=1 ;;
    --require-clean) REQUIRE_CLEAN=1 ;;
    --no-fetch) FETCH=0 ;;
    --image)
      case "${2:-}" in ''|-*) echo "tree-stamp: --image needs a tag" >&2; exit 64 ;; esac
      IMAGES+=("$2"); shift ;;
    --tree)
      case "${2:-}" in ''|-*) echo "tree-stamp: --tree needs a directory" >&2; exit 64 ;; esac
      TREE_ARG="$2"; shift ;;
    -h|--help) sed -n '2,14p' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) echo "tree-stamp: unknown argument $1" >&2; exit 64 ;;
  esac
  shift
done

# A value with whitespace would break key=value; an empty one would hide itself.
tidy() { local v="${1//[[:space:]]/%20}"; if [ -n "$v" ]; then printf '%s' "$v"; else printf '?'; fi; }
numeric() { case "$1" in ''|*[!0-9]*) return 1 ;; *) return 0 ;; esac; }
is_sha() { case "$1" in ''|*[!0-9a-f]*) return 1 ;; esac; [ "${#1}" -ge 40 ]; }

HEAD12=UNKNOWN; HEAD_FULL=""; BRANCH=UNKNOWN; ORIGIN=UNKNOWN; BEHIND='?'; AHEAD='?'; DIRTY='?'
if [ "$FETCH" = 1 ]; then FETCHED=FAILED; else FETCHED=SKIPPED; fi
FETCH_ERR=""
NOT_TREE="not inside a git work tree"; TOP=""; PREFIX=""
if [ -n "$TREE_ARG" ] && ! { [ -d "$TREE_ARG" ] && cd "$TREE_ARG" 2>/dev/null; }; then
  NOT_TREE="$TREE_ARG is not a directory"
else
  # Root and prefix in one call: the prefix is empty exactly when the current directory IS the root.
  rt="$(git rev-parse --show-toplevel --show-prefix 2>/dev/null)"
  TOP="${rt%%$'\n'*}"
  case "$rt" in *$'\n'*) PREFIX="${rt#*$'\n'}" ;; esac
  if [ -n "$TREE_ARG" ] && [ -n "$TOP" ] && [ -n "$PREFIX" ]; then
    NOT_TREE="$(pwd) is inside the git work tree $TOP but is not its root"; TOP=""
  fi
fi
TREE_OK=0
if [ -n "$TOP" ] && [ -d "$TOP" ]; then
  TREE_OK=1
  g() { git --no-optional-locks -C "$TOP" "$@"; }
  # One call gives the head, the branch and every changed or untracked path.
  if st="$(g status --porcelain=v2 --branch --untracked-files=normal 2>/dev/null)"; then
    case "$st" in
      *'# branch.oid '*) o="${st#*'# branch.oid '}"; o="${o%%$'\n'*}"; is_sha "$o" && { HEAD_FULL="$o"; HEAD12="${o:0:12}"; } ;;
    esac
    case "$st" in
      *'# branch.head '*) b="${st#*'# branch.head '}"; b="${b%%$'\n'*}"
        if [ "$b" = "(detached)" ]; then BRANCH=DETACHED; elif [ -n "$b" ]; then BRANCH="$b"; fi ;;
    esac
    DIRTY="$(printf '%s\n' "$st" | awk '/^#/ {next} NF {n++} END {print n+0}')"
  fi
  if [ "$FETCH" = 1 ]; then
    # Explicit refspec: a narrow remote.origin.fetch would otherwise "succeed" and leave the
    # ref where it was. `timeout 1 true`, not `command -v`: Windows ships a timeout.exe (a
    # pause command) that is not GNU timeout and would fail every fetch.
    if timeout 1 true >/dev/null 2>&1; then lim=(timeout 20); else lim=(); fi
    n=0
    while [ "$n" -lt 3 ]; do
      n=$((n + 1))
      FETCH_ERR="$("${lim[@]+"${lim[@]}"}" git -c gc.auto=0 -C "$TOP" fetch --quiet origin '+refs/heads/main:refs/remotes/origin/main' 2>&1)"; frc=$?
      [ "$frc" = 0 ] && { FETCHED="$(date -u +%Y-%m-%dT%H:%M:%SZ)"; break; }
      [ "$frc" = 124 ] && break
      [ "$n" -lt 3 ] && sleep "${TREE_STAMP_BACKOFF:-2}"
    done
  fi
  case "$FETCHED" in
    FAILED|SKIPPED) ;;
    *)
      o="$(g rev-parse --verify -q 'refs/remotes/origin/main^{commit}' 2>/dev/null)"
      if is_sha "$o"; then
        ORIGIN="${o:0:12}"
        if [ -n "$HEAD_FULL" ] && counts="$(g rev-list --left-right --count HEAD...refs/remotes/origin/main 2>/dev/null)"; then
          read -r a b <<< "$counts"
          if numeric "$a" && numeric "$b"; then AHEAD="$a"; BEHIND="$b"; fi
        fi
      fi ;;
  esac
else
  if [ -n "$TREE_ARG" ] && [ -d "$TREE_ARG" ]; then TOP="$(pwd)"; elif [ -n "$TREE_ARG" ]; then TOP="$TREE_ARG"; else TOP="$(pwd)"; fi
  FETCH_ERR="$NOT_TREE"
fi
echo "TREE-STAMP path=$(tidy "$TOP") head=$HEAD12 branch=$(tidy "$BRANCH") origin_main=$ORIGIN behind=$BEHIND ahead=$AHEAD dirty=$DIRTY fetched=$FETCHED"

CREATED_RE='^([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})(\.[0-9]+)?Z$'
IDLINE_RE='^(sha256:)?[0-9a-f]{12,}\|'
HEAD_UTC=""
image_stamp() {
  local tag="$1" errf="" err="" rc id created rev older="?" row="" ln low out ct
  errf="$(mktemp "${TMPDIR:-/tmp}/tree-stamp.XXXXXX" 2>/dev/null)" || errf=""
  # stdout and stderr are read separately: a warning on either must not become a field.
  out="$(MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*' docker image inspect --format '{{.Id}}|{{.Created}}|{{index .Config.Labels "org.opencontainers.image.revision"}}' "$tag" 2>"${errf:-/dev/null}")"
  rc=$?
  [ -z "$errf" ] || { err="$(cat "$errf" 2>/dev/null)"; rm -f "$errf"; }
  if [ "$rc" != 0 ]; then
    low="$(printf '%s' "$err" | tr 'A-Z' 'a-z')"
    case "$low" in *"no such image"*) id=MISSING ;; *) id=UNAVAILABLE ;; esac
    echo "IMAGE-STAMP tag=$(tidy "$tag") id=$id created=? revision=? older_than_head=?"
    return
  fi
  while IFS= read -r ln; do
    if [[ "$ln" =~ $IDLINE_RE ]]; then row="$ln"; break; fi
  done <<< "$out"
  if [ -z "$row" ]; then
    echo "IMAGE-STAMP tag=$(tidy "$tag") id=UNAVAILABLE created=? revision=? older_than_head=?"
    return
  fi
  id="${row%%|*}"; row="${row#*|}"; created="${row%%|*}"; rev="${row#*|}"
  id="${id#sha256:}"; id="${id:0:12}"
  case "$rev" in ''|'<no value>'|'<nil>'|null) rev=NONE ;; esac
  if [ -z "$HEAD_UTC" ] && [ -n "$HEAD_FULL" ]; then
    ct="$(g log -1 --format=%ct HEAD 2>/dev/null)"
    if numeric "$ct"; then
      HEAD_UTC="$(date -u -d "@$ct" +%Y%m%d%H%M%S 2>/dev/null || date -u -r "$ct" +%Y%m%d%H%M%S 2>/dev/null)"
      case "$HEAD_UTC" in [0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9][0-9]) ;; *) HEAD_UTC="" ;; esac
    fi
  fi
  if [ -n "$HEAD_UTC" ] && [[ "$created" =~ $CREATED_RE ]]; then
    local c="${BASH_REMATCH[1]}${BASH_REMATCH[2]}${BASH_REMATCH[3]}${BASH_REMATCH[4]}${BASH_REMATCH[5]}${BASH_REMATCH[6]}"
    if [ "$c" -lt "$HEAD_UTC" ]; then older=yes; else older=no; fi
  fi
  echo "IMAGE-STAMP tag=$(tidy "$tag") id=$id created=$(tidy "$created") revision=$(tidy "$rev") older_than_head=$older"
}
i=0
while [ "$i" -lt "${#IMAGES[@]}" ]; do
  image_stamp "${IMAGES[$i]}"
  i=$((i + 1))
done

rc=0
if [ "$REQUIRE_CURRENT" = 1 ]; then
  if [ "$FETCHED" = SKIPPED ]; then
    echo "STALE: --no-fetch with --require-current proves nothing; drop --no-fetch" >&2; rc=3
  elif [ "$TREE_OK" = 0 ]; then
    echo "STALE: no git work tree to stamp (${FETCH_ERR%%$'\n'*}); cannot say whether this tree is current" >&2; rc=3
  elif [ "$FETCHED" = FAILED ]; then
    echo "STALE: could not fetch origin/main (${FETCH_ERR%%$'\n'*}); cannot say whether this tree is current" >&2; rc=3
  elif [ "$ORIGIN" = UNKNOWN ]; then
    echo "STALE: there is no origin/main to compare this tree with" >&2; rc=3
  elif ! numeric "$BEHIND"; then
    echo "STALE: could not count how far this tree is behind origin/main" >&2; rc=3
  elif [ "$BEHIND" -gt 0 ]; then
    echo "STALE: this tree is $BEHIND commit(s) behind origin/main; merge origin/main into it (never rebase) or start from a fresh worktree" >&2; rc=3
  fi
fi
if [ "$REQUIRE_CLEAN" = 1 ]; then
  if ! numeric "$DIRTY"; then
    echo "DIRTY: could not read the tree's state; cannot say whether it is clean" >&2; [ "$rc" = 0 ] && rc=4
  elif [ "$DIRTY" -gt 0 ]; then
    echo "DIRTY: $DIRTY path(s) changed or untracked; commit them (never git stash), or the sha above is not what was looked at" >&2; [ "$rc" = 0 ] && rc=4
  fi
fi
exit "$rc"
