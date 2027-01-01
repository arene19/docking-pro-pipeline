# Missing `DOCKING_PRO_AUDIT_HMAC_KEY` boots with a banner: what was run

**Why this folder exists.** `scripts/merge-check.sh` does not boot this configuration. Its image step passes `-e DOCKING_PRO_TIER=academic`;
its first-hour step passes `-e DOCKING_PRO_TIER="${FIRST_HOUR_TIER:-academic}"` (academic by default, overridable from the runner's environment;
a literal grep for `DOCKING_PRO_TIER=academic` finds 0 there); the script itself sets no tier. So a gate PASS says nothing about an Enterprise pack
booting without the key. The legs below are that evidence, run separately, and they include the control a reviewer should ask for first: the
**current main image with the key unset, which must restart-loop** (and did).

Tree for the legs: `claude/audit-hmac-notice-2f9cb8` at `e86b53de34a5` (`scripts/tree-stamp.sh`: `behind=0 dirty=0` against `origin/main` 55facb0 when the hold started).
Main moved during the hold; the later heads are that plus merges of newer main, and none of them touches the files of this change (`git diff --name-only origin/main...HEAD` is the 13 files + this folder).
Images: branch `docking-pro:audit-hmac-c3a8501e`, main `docking-pro:main-c3a8501e` (built from `origin/main` 55facb0), both `--build-arg DOCKING_PRO_BUILD_MODE=customer`.
The licence is the main checkout's `.env` via `--env-file`, never copied; the variable forced empty with `-e DOCKING_PRO_AUDIT_HMAC_KEY=`; SSO switched off
(`-e DOCKING_PRO_SSO_ENABLED=`: the main `.env` has it on, which refuses the shared test API key). `runleg.sh` is the launcher. The shared test API key and the test audit key
are throwaway values generated for this run (a search of this folder for them, with a planted-value control, found 0 hits).

| Leg | Image | Key | Strict | Result |
|---|---|---|---|---|
| red-main-unset | **main** | empty | yes (the pack default) | `Restarting (1)`, 10 restarts in under 2 minutes, a `ProductionDeployError` traceback in `docker logs` (`red-unset.main-55facb0.*`). The earlier run's captured line with the message text is `red-unset.log-line.txt`: "DOCKING_PRO_AUDIT_HMAC_KEY must be set for Enterprise production deployments." |
| green-unset-loose | branch | empty | no | healthy; `client-config-green-unset-loose.txt`: one `audit_hmac_key_missing` notice, "The audit trail is OFF" wording |
| green-unset-strict | branch | empty | yes | healthy; one notice, "refused until the key is set" wording, no "OFF" |
| green-set (negative arm) | branch | set | yes | healthy; `deploy_notices` is `[]` |
| main-set | main | set | yes | healthy; `deploy_notices` is `[]` |

- **`gate.py`, 27 routes**, against main-set, green-set, green-unset-loose and green-unset-strict: the route and status lines are **byte-identical in all four**
  (`cmp`; 25 x 200, 1 x 400 and 1 x 404, the last two being the probe's own inputs). Bodies were not compared line by line (the script truncates them). `gate-*.route-status.txt`.
- **A real demo run per leg** (`run_job.py`, 1 ligand, fpocket, Vina), `run-*.result.txt`: strict/unset: job `failed` after 8 s, before any compute, the message naming the variable
  and where to set it; loose/unset: `completed`, warfarin_S = -10.932; key set: `completed`, warfarin_S = -10.932 (identical). On disk afterwards (`on-disk-after-runs.txt`):
  loose/unset: no `audit.jsonl`, no `audit.head.json`, 0 `audit_events` rows, 1 manifest carrying "No audit record was written for this run..."; strict/unset: none of those;
  key set: 1 `audit.jsonl`, 1 head file, 2 `audit_events` rows.
- **Targeted container pytest on the branch head** (tree mounted at `/app`, 18 files: the new one, the audit and licence tests, `test_run_lifecycle.py`, `test_laptop_audit_port.py`):
  **306 passed, 1 skipped, 4 xfailed** (`pytest-targeted-e86b53d.txt`). The **new file against an `origin/main` tree: 17 failed, 6 passed** (`pytest-new-file-on-main.txt`); the six that pass are the
  controls and the no-dev-key checks, which already held on main. What moved is the boot, the notice, the strict guards and the sweep.
- **GitHub CI on `e86b53d`** (run 53202589373; every job has a `runner_name`): `test (academic)`, `test (pro)`, `test (enterprise)`, `customer-image-smoke`, `customer-deploy`, `e2e`, `web-build`,
  `sdk-tests`, `api-smoke`, `desktop-*`, `gpu-image-smoke` all `success`. That is the suite on all three tiers; the local gate sets none.

## Not checked

- The banner was **not seen rendered in the real UI**: the app shell is behind a licence-agreement consent screen, and accepting terms is the owner's act. The
  evidence is the payload the banner reads (`/ui/client-config` from a running container) and #357's `Layout.deployNotice.test.tsx`, which the web step of the gate and CI run.
- The audited-action probe (`POST /admin/compliance/legal-holds`: strict/unset 503 naming the variable, loose/unset 200 plus a log warning, key set 200) was run on the earlier head `84e6c05`
  and not repeated on the final tree; the strict refusal is covered on this head by the demo run and by `test_strict_refuses_a_run_before_any_compute`.
- SSO-enabled Enterprise with strict and no key: sign-in is an audited action and is refused (the notice says so). Not run.
- The legacy Streamlit UI shows nothing for this notice (it never showed #357's either); the reason is in its log.
- `/ui/client-config` is served before sign-in, so the notice text (no secret values) is readable by anyone who can reach the port, as the licence status already is.
- The gate itself (`merge-check.sh`) is not in this folder: it is recorded in the PR.
