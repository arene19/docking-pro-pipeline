#!/usr/bin/env bash
# Reproduction for docs/reviews/GATE-GAP-PACK-ASSEMBLY-2027-01-01.md
#
# Reads origin/main, never the working copy, so a stale worktree cannot
# answer for the tree. Every probe is paired with a control that MUST find
# something: an empty result from a guessed name means nothing on its own.
#
#   bash docs/reviews/gate-gap-pack-assembly-2027-01-01/probe.sh
#
# Exit 0: the gap is still open (the finding reproduces).
# Exit 1: a control failed, so this probe proved nothing.
# Exit 2: the gap is closed -- something now assembles and gates a pack.
set -u
git fetch origin -q 2>/dev/null || true
MAIN=$(git rev-parse origin/main)
echo "probing origin/main = ${MAIN}"
echo

mc() { git show origin/main:scripts/merge-check.sh | grep -c -- "$1"; }
ctl_failed=0
gap_closed=0

echo "-- merge-check.sh: does any step assemble or assert a customer pack?"
for s in assert-customer-pack update-customer assemble_release browser-only; do
  n=$(mc "$s"); printf '   %-24s %s\n' "$s" "$n"
  [ "$n" -eq 0 ] || { echo "   ^ GAP CLOSED: merge-check.sh now mentions $s"; gap_closed=1; }
done

echo "-- control: strings merge-check.sh certainly has (0 here = broken probe)"
for s in smoke-test-image first-hour; do
  n=$(mc "$s"); printf '   %-24s %s\n' "$s" "$n"
  [ "$n" -gt 0 ] || { echo "   ^ CONTROL FAILED"; ctl_failed=1; }
done
echo

echo "-- tests: does anything call the assembler's pack-assembly function?"
hits=$(git grep -lE 'assemble_release' origin/main -- 'tests/*.py' | wc -l)
echo "   files calling assemble_release: ${hits}"
[ "$hits" -eq 0 ] || { echo "   ^ GAP CLOSED: a test now drives assemble_release"; gap_closed=1; }

echo "-- control: the same grep for a string the tests do contain"
ctl=$(git grep -lE 'assert-customer-pack' origin/main -- 'tests/*.py' | wc -l)
echo "   files naming assert-customer-pack: ${ctl}"
[ "$ctl" -gt 0 ] || { echo "   ^ CONTROL FAILED"; ctl_failed=1; }
echo

# A failed control dominates: it means the instrument is broken, so the
# gap verdict it produced -- open OR closed -- carries no weight.
if [ "$ctl_failed" = 1 ]; then
  echo "RESULT: inconclusive -- a control failed, this probe proved nothing"
  exit 1
fi
if [ "$gap_closed" = 1 ]; then
  echo "RESULT: the gap is CLOSED; retire this note"
  exit 2
fi
echo "RESULT: the gap is still open -- no step and no test gates a pack the assembler built"
exit 0
