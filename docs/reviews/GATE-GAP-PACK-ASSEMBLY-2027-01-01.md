# The merge gate never builds a customer pack (found 2027-01-01)

**Status: open.** Reproduction beside this note:
`docs/reviews/gate-gap-pack-assembly-2027-01-01/probe.sh` (exit 0 = still open,
2 = closed and this note can be retired, 1 = a control failed and it proved
nothing).

## The finding

`scripts/merge-check.sh` has no step that assembles a customer pack, and no step
that runs `scripts/assert-customer-pack.sh`. Nothing else in the suite covers it
either: **no test anywhere calls `assemble_release`.** Every pack-gate test
builds its pack by hand — `_make_pack` in `tests/test_customer_pack_asserts.py`,
`_pack` and the synthetic rootfs tars in `tests/test_wsl_pack_gate.py` — and the
tests that name `update-customer.sh` read it as *text* (the `.env` heredoc
derivation in `tests/test_customer_compose_passes_product_env.py`, the name list
in `tests/test_pack_gate_unknown_tier.py`), they do not run it.

So the assembler and the gate are each well covered against fixtures, and the
pack the assembler actually produces is gated nowhere.

That is not a hypothetical seam. **B1 fell straight through it** (PR #303 found
it, PR #361 fixed it, merged `f80b930`): `update-customer.sh` copied
`launch-silent.vbs` into every pack unconditionally, while
`assert-customer-pack.sh` refuses a pack holding `launch-silent.vbs` and no
`bin/Arene Docking.exe`. Both scripts behaved exactly as their own tests said.
A clean clone of `main` could not build a pack its own release gate would
accept, and the full suite was green the whole time.

## What the "image" step actually does

The step announces itself as *"build the customer image and run the release gate
on it"*. What it runs is `docker build --build-arg DOCKING_PRO_BUILD_MODE=customer`
then `scripts/smoke-test-image.sh`: build mode, VERSION, `web/dist`, the in-image
pytest smoke suite, and an API boot in the customer env. That is the **image**
gate. The **pack** gate is a different script and does not run.

The wording is worth fixing whatever happens to the gap: read quickly, "run the
release gate on it" is exactly the artefact that resembles the thing.

## What this does not say

- It does not say `merge-check.sh` is weak elsewhere. On PR #361 it ran rules,
  the whole container suite, web, image and the professor's first hour, and the
  first-hour walk does exercise a real install-free run end to end.
- It does not say the pack gate is untested. It is exercised by nine test files;
  what is missing is a pack that `assemble_release` produced.
- **Negative result, checked and cleared:** the comment in
  `tests/test_wsl_pack_gate.py` reading *"scripts/update-customer.sh copies it
  unconditionally"* is about `CUSTOMER_INSTALL.md`, not the launcher. The
  assembler still copies that file unconditionally, so PR #361 did not make the
  comment stale.

## What closing it would take

One step in `merge-check.sh`, between `image` and `first-hour`: assemble an
Academic pack from the tree under test and run `scripts/assert-customer-pack.sh`
over it. The Academic tier is the one that needs nothing from the owner — no
signing key, no `vendor.env` — so it can run from a worktree, which is what
`merge-check.sh` already does. It is heavy (it builds a pack), so it belongs
inside the lock the gate already takes, and it will lengthen a full run.

Not started: the goal rule says to work only on what stops the professor's first
hour until it has passed twice, and this does not stop it. It is a guard against
the next B1, which is a different thing from B1.

## Reproduction, and how to trust it

    bash docs/reviews/gate-gap-pack-assembly-2027-01-01/probe.sh

It reads `origin/main`, never the working copy. Each probe is paired with a
control that must find something, so an empty result cannot be mistaken for an
answer. All three verdicts were shown able to fire, by planted mutations that
change a *value*, not an order:

| mutation | expected | got |
|---|---|---|
| probe for `smoke-test-image` (present in `merge-check.sh`, value 0 → 2) | closed, exit 2 | exit 2 |
| controls probe an absent string, gap probe a present one | inconclusive, exit 1 — the broken control must dominate the closed verdict | exit 1 |
| tests arm probes `assert-customer-pack` (9 files) instead of `assemble_release` (0) | closed, exit 2 | exit 2 |

The second mutation is there because the first draft of this probe got it wrong:
it assigned one status variable, so a failed control landing after a closed
verdict reported *inconclusive* and hid the closure. The two are tracked
separately now.

A fourth attempt to mutate the tests arm with `sed` failed with
`unknown option to 's'` and was redone with an anchored replacement; its first
result proved nothing and is not counted above.
