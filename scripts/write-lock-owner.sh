#!/usr/bin/env bash
# write-lock-owner.sh -- emit a CORRECT suite.lock/owner file.
#   usage: bash write-lock-owner.sh "<job>" "<session id>" "<expected minutes>" "<container prefix>" [holder-pid]
# Why this exists (2026-12-28): the owner-file rule has several halves and they do not travel
# together. One chat adopted the `owner` filename within minutes of it being named and still
# wrote a bare `pid:`. A bare pid invites a Windows-side test against an MSYS number, which
# answers "no such process" for a LIVE holder -- the false-stranded direction, where someone
# clears a lock out from under a running leg. `ps` prints PID and WINPID side by side, so
# nothing here has to be remembered.
set -u
# DEFAULTING THIS TO THE LIVE LOCK WAS A DEFECT: on 2026-12-28 a chat self-testing this
# script passed SUITE_LOCK=<scratch> instead of LOCK_DIR=<scratch>. An unknown variable is
# not an error, so the script wrote to the default and DESTROYED A LIVE HOLDER'S OWNER FILE
# mid-run. A self-test must not be able to reach the real lock by getting a name wrong.
# So: no default. Writing to the real lock now takes LOCK_DIR set explicitly to it.
if [ -z "${LOCK_DIR:-}" ]; then
  echo "write-lock-owner: set LOCK_DIR. For the real lock:" >&2
  echo "  LOCK_DIR=C:/Users/Admin/AppData/Local/DockingProBuild/suite.lock bash $0 ..." >&2
  echo "  For a self-test, point it at a scratch directory you own." >&2
  exit 2
fi
LOCK="$LOCK_DIR"

# --- BLAST RADIUS (local_1f050535's finding, 2026-12-28) -------------------------
# Requiring LOCK_DIR stops a MISTYPED variable reaching the real lock. It does NOT stop
# a self-test that correctly points at the real lock from destroying a live holder's
# file -- which is what happened, and the text was unrecoverable. A lock-safety tool
# must not be testable only by damaging a lock. Two fixes:
#   DRY_RUN=1  -> write to stdout, touch nothing. Test with zero side effects.
#   existing owner file -> REFUSE unless FORCE=1. You cannot clobber a live hold by
#                          accident; you must say you meant it.
OWNER_TARGET="$LOCK/owner"
if [ "${DRY_RUN:-}" = "1" ]; then
  OWNER_TARGET="/dev/stdout"
  echo "=== DRY_RUN: this is what would be written to $LOCK/owner. Nothing is touched. ===" >&2
elif [ -e "$LOCK/owner" ] && [ "${FORCE:-}" != "1" ]; then
  echo "write-lock-owner: REFUSING -- $LOCK/owner already exists." >&2
  echo "  Someone may be holding this lock RIGHT NOW and its text may be unrecoverable." >&2
  echo "  Read it first:  cat '$LOCK/owner'" >&2
  echo "  Testing?        DRY_RUN=1 LOCK_DIR=... bash $0 ..." >&2
  echo "  Really replace? FORCE=1 LOCK_DIR=... bash $0 ..." >&2
  exit 3
fi
JOB="${1:?job description}"; SESS="${2:?session id}"; MINS="${3:-30}"; CPREFIX="${4:-}"
[ -d "$LOCK" ] || { echo "write-lock-owner: $LOCK does not exist -- take the lock first" >&2; exit 1; }
# The holder is the CALLER, not this script. `$$` here is this script's own pid,
# which exits seconds after writing the file -- so a bare `$$` records a DEAD pid
# and guarantees the false-stranded reading this file exists to prevent. Verified
# by running it and testing the pid it wrote: already gone. Default to $PPID (the
# invoking shell); a caller that runs this from a subshell or pipeline passes its
# own pid as $5, because $PPID would then be the subshell.
MSYSPID="${5:-$PPID}"
WINPID=$(ps -p "$MSYSPID" 2>/dev/null | awk 'NR==2{print $4}')
# WRITING THE LITERAL "UNRESOLVED" HERE WAS A DEFECT (2026-12-29). It produced
# `pid: MSYS <n> / WINDOWS UNRESOLVED`, so the next line told a reader to run
# `Get-Process -Id UNRESOLVED` and one of the three staleness conditions became a test on
# a string -- while the number in front of them was usable all along. local_5734b7cf hit it
# on its own hold and hand-repaired its file. Root cause was the WRITTEN ADVICE, not this
# script: arg 5 is the MSYS pid and this script does the translation, but the standing
# guidance said to resolve the Windows pid in anything you write, so a caller resolved it
# first and passed the wrong namespace.
#
# The forward lookup above is EMPTY FOR TWO DIFFERENT CONDITIONS and cannot tell them
# apart -- an already-resolved Windows pid, and a genuinely dead/unknown pid. Treating
# those the same is what made the old fallback useless. `ps` prints PID in column 1 and
# WINPID in column 4, so a REVERSE lookup discriminates. Found by local_71d82c69 and
# re-derived here on this host, round trip plus three controls: MSYS 843 -> WINPID 33300
# -> reverse -> 843; reverse on an MSYS pid is empty; a dead number is empty both ways;
# and forward on an already-resolved WINPID is empty, which is the reported case.
if [ -z "${WINPID:-}" ]; then
  ASWIN=$(ps 2>/dev/null | awk -v n="$MSYSPID" '$4==n{print $1}')
  if [ -n "${ASWIN:-}" ]; then
    # RECOVERABLE: arg 5 was an already-resolved WINDOWS pid. Translate back and continue.
    # Deliberately NOT a refusal: refusing here would convert a mislabelled owner file into
    # a hard refusal to take the lock for every caller that followed the old advice -- a fix
    # checked for what it changes and not for what it makes reachable.
    echo "write-lock-owner: NOTE -- arg 5 ($MSYSPID) is a WINDOWS pid, not an MSYS one." >&2
    echo "  Pass \$\$ (your MSYS pid) and let this script translate; resolve the Windows" >&2
    echo "  pid only for what you PRINT. Recovered MSYS pid $ASWIN. Continuing." >&2
    WINPID="$MSYSPID"
    MSYSPID="$ASWIN"
  else
    # NOT RECOVERABLE: no live process either way. Refuse rather than write a file whose
    # pid line cannot be tested -- a useless owner file reads exactly like a usable one.
    echo "write-lock-owner: REFUSING -- cannot translate pid $MSYSPID to either namespace." >&2
    echo "  It matches no live MSYS process and no live WINPID, so the owner file's pid" >&2
    echo "  line would name something nobody can test." >&2
    echo "  Pass your own MSYS pid as arg 5 from a subshell:  \"\$\$\"" >&2
    echo "  YOU STILL HOLD THE LOCK. Fix the call and re-run, or release it -- do not" >&2
    echo "  proceed with no owner file: a held lock nobody can trace is worse than this." >&2
    exit 4
  fi
fi
# REMAINING HOLE, not closable by the above and stated rather than hidden: if the Windows
# pid passed in happens to equal a LIVE MSYS pid, the forward lookup succeeds and this
# writes a confidently wrong WINPID with nothing reporting a problem. That is this
# project's "right by luck had any stranger's process held that number", inside the helper
# instead of inside a reader. Pass "$$" and it cannot arise.
END=$(date -u -d "+${MINS} minutes" '+%H:%M:%S' 2>/dev/null || echo unknown)
{
  echo "$JOB"
  echo "session: $SESS"
  echo "pid: MSYS $MSYSPID / WINDOWS $WINPID"
  echo "  ^ test the WINDOWS one: Get-Process -Id $WINPID"
  echo "    Testing $MSYSPID the Windows way answers 'no such process' for a LIVE holder."
  [ -n "$CPREFIX" ] && echo "containers: ${CPREFIX}*  <- durable identifier, needs no namespace"
  echo "taken: $(date '+%H:%M:%S %z') (= $(date -u '+%H:%M:%S') UTC)"
  echo "expect ~${MINS} min, about ${END} UTC. An overrun looks exactly like a death; it is not."
  echo "STALE only if ALL hold: no ${CPREFIX:-<my>}* container, AND Get-Process -Id $WINPID empty,"
  echo "  AND the clock well past the time above. Then TELL the holder -- do not remove it."
} > "$OWNER_TARGET"
# THIS STATUS LINE WENT TO STDOUT AND BROKE DRY_RUN (found 2026-12-29, pre-existing).
# Under DRY_RUN the block above is written to /dev/stdout, which reopens the redirect at
# offset 0; this line then wrote at the shell's own offset and CLOBBERED the first lines
# of the very output a dry run exists to show -- the job, session and pid lines vanished
# whenever stdout was a file. It also said "wrote $LOCK/owner" during a DRY_RUN, which is
# false by construction: a dry run touches nothing. A status line that reports success for
# something that did not happen is this project's false-green class, inside the tool meant
# to be trustworthy. Status belongs on stderr, where it cannot share offsets with content.
if [ "${DRY_RUN:-}" = "1" ]; then
  echo "write-lock-owner: DRY_RUN -- nothing written (MSYS $MSYSPID / WINDOWS $WINPID)" >&2
else
  echo "write-lock-owner: wrote $LOCK/owner (MSYS $MSYSPID / WINDOWS $WINPID)" >&2
fi
