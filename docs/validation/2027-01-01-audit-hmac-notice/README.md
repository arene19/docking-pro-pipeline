# Missing `DOCKING_PRO_AUDIT_HMAC_KEY` boots with a banner: what was run

Tree: `claude/audit-hmac-notice-2f9cb8` at `84e6c057ff97` (merged with `origin/main` e597c80; `behind=0 dirty=0` by `scripts/tree-stamp.sh`),
customer image built from it as `docking-pro:audit-hmac-c3a8501e` (`--build-arg DOCKING_PRO_BUILD_MODE=customer`).
Red image: `docking-pro:tier-14ba1c6a`, an `origin/main` image built earlier the same day; it contains the raise
(`grep -c 'AUDIT_HMAC_KEY must be set for Enterprise production deployments'` on its `license_manager.py` and on `origin/main`: 1 each).
The licence is the main checkout's `.env`, passed with `--env-file`, never copied. The variable was forced empty with `-e DOCKING_PRO_AUDIT_HMAC_KEY=`,
SSO switched off (`-e DOCKING_PRO_SSO_ENABLED=`: the main `.env` has it on, which refuses the shared test API key). `runleg.sh` is the launcher.

| Leg | Image | Key | Strict | Result |
|---|---|---|---|---|
| red-unset | main | empty | no | `Restarting (1)`, 9 restarts in under 2 min, log: `ProductionDeployError: DOCKING_PRO_AUDIT_HMAC_KEY must be set for Enterprise production deployments.` (`red-unset.*.txt`) |
| green-unset-loose | branch | empty | no | healthy; `/ui/client-config` → `deploy_notices` = one `audit_hmac_key_missing` notice, "audit trail is OFF" wording |
| green-unset-strict | branch | empty | yes | healthy; same notice, "refused" wording (no "OFF") |
| green-set | branch | set | yes | healthy; `deploy_notices` = `[]` |
| red-set | main | set | yes | healthy; no `deploy_notices` field at all (predates #357) |

- **`gate.py`, 27 routes**, against red-set, green-set, green-unset-loose, green-unset-strict: route and status lines identical in all four
  (25 × 200, 1 × 400 and 1 × 404, the last two being the probe's own inputs). Bodies were not compared line by line (the script truncates them). `gate-*.route-status.txt`.
- **Audited action** (`POST /admin/compliance/legal-holds`): strict/unset → 503, body names the variable and where to set it; loose/unset → 200 and a
  WARNING in the container log naming the same variable; key-set → 200.
- **A real demo run per leg** (`run_job.py`, 1 ligand, fpocket, Vina): strict/unset → job `failed` after 8 s with the same message, before any compute;
  loose/unset → `completed`, warfarin_S = -10.932; key-set → `completed`, warfarin_S = -10.932 (identical). On disk afterwards:
  loose/unset: no `audit.jsonl`, no `audit.head.json`, 0 rows in `audit_events`, manifest warning "No audit record was written for this run: DOCKING_PRO_AUDIT_HMAC_KEY is not set…";
  strict/unset: none of those; key-set: 1 `audit.jsonl`, 1 head, 3 `audit_events` rows.
- **Container pytest** (tree mounted at `/app`, green image): 16 files, **249 passed, 1 skipped**. The new file against an `origin/main` tree: 10 failed, 4 passed
  (the four are the controls and the no-dev-key checks: that guarantee already held on main; what moved is the boot).

## Not checked

- The banner was **not seen rendered in the real UI**: the app shell is behind a licence-agreement consent screen, and accepting terms is the owner's act. The
  evidence is the payload the banner reads (`/ui/client-config` from the running container) and #357's `Layout.deployNotice.test.tsx`, which the web step of the gate runs.
- SSO-enabled Enterprise with strict and no key: sign-in is an audited action and is refused (the notice says so). Not run.
- The legacy Streamlit UI shows nothing for this notice (it never showed #357's either); the reason is in its log.
- `/ui/client-config` is served before sign-in, so the notice text (no secret values) is readable by anyone who can reach the port, as the licence status already is.
