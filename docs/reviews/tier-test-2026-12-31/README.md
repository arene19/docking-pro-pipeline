# Tier test 2026-12-31: probes, inputs and raw evidence

Report: [`../PRO-ENTERPRISE-TIER-TEST-2026-12-31.md`](../PRO-ENTERPRISE-TIER-TEST-2026-12-31.md).

No licence key, API key or other secret value is in this folder (checked by searching the folder for every value in the env files used, with a planted-value control). `$KEY` below is the stack's throwaway test API key. The scripts were run from one session's scratchpad, so `dcx.sh` and `tier-runner.sh` carry that session's absolute paths (`SP=`, `TREE=`); change those two lines before reusing them.

| File | What it does |
|---|---|
| `tier-runner.sh` | Waits for a `go` file, takes the suite lock with `mkdir`, builds `web/dist` and the customer image from the detached tree, starts the Pro and Enterprise stacks, waits until a `release` file appears, then takes both down and removes the lock (in an EXIT/INT/TERM trap guarded by a flag set only on its own `mkdir`). |
| `dcx.sh` | `docker compose` wrapper for either stack (`pro` or `ent`) with the env files and extra override files you pass; project name `tier-d8cfa6de-<t>`. |
| `pass-through.yml` | Compose override that forwards the seven variables the shipped `docker-compose.customer.yml` does not (finding F3). |
| `gate.py <base> <label> [station]` | 27 tier-gated routes; prints status and a one-line body for each. |
| `run_job.py <base> <station> <label> [--engine ...] [--consensus] [--plip] [--pocket ...] [--tautomer] [--covalent] [--ensemble-zip ...]` | The wizard's own API sequence (station, demo target, ligands, config, dry run, job, wait). |
| `results_probe.py`, `batch_probe.py`, `ent_probe.py`, `state_probe.py` | Result routes, batch queue, 38 Enterprise-only calls, and the client-config tier summary. `ent_probe.py` prints the key-mint line without the key. |
| `hook_receiver.py` | A local webhook receiver (not usable on a customer deploy: only public https URLs validate). |
| `make_ensemble_zip.py` | Builds the `shift` (works) and `jitter` (fails in flexible prep) ensemble ZIPs from a PDB. |
| `cshape.py` | Reads `docker compose config` JSON and prints the container's tier, ports, mounts and a few settings; lengths only for secrets. |
| `inputs/` | `batch_5.csv`, `covalent_ligands.csv`, `stereo_in.txt`. |
| `results.jsonl`, `rec.py`, `mkreport.py` | The row data (a later line with the same section and id replaces an earlier one), the appender, and the table generator: `python mkreport.py > tables.md`. |
| `PROMPT-fix.md`, `PROMPT-review.md` | Ready-to-paste prompts for a chat that fixes the findings and a fresh chat that reviews those fixes. |
| `evidence/` | Raw probe output: `gate-*.txt` (gate matrix per licence state), `rp-*.txt` (result routes per tier), `ep-*.txt` (Enterprise-only calls per state), `strict.out`, `scim.out`. |
