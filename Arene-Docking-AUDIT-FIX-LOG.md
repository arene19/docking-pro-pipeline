# Arene Docking audit fix log (main repo)

Logged: 2026-09-03  
Workspace: `/home/amar/docking_pro_pipeline`  
Status: **ported 2026-09-03 — S1–S50 applied in source tree**

Professor-pack bake items (S26, S43) are **not applicable** here: this is the
main `src/docking_pro/` repository, not a `patches/` overlay pack.

---

## Counts

| Severity | IDs | Status |
|----------|-----|--------|
| Critical | S1–S3 | fixed |
| High | S4–S11, S39–S43 | fixed (S43 N/A) |
| Medium | S12–S32, S37, S44–S49 | fixed (S26 N/A; S15 E/Z invert scientifically deferred — enantiomers preserve E/Z) |
| Low | S33–S36, S38, S50 | fixed |

---

## Change log

| Date | Action |
|------|--------|
| 2026-09-03 | Ported professor-copy audit fixes into the main repo: PDBQT RMSD typing and residue-instance selection; pocket ranking + 28 Å forced-grid gate; comparable ranking defaults and OpenBabel/oversize gates; engine-honest bands/labels/matrix scores; GNINA none-sort and unknown-mode rejection; receptor prep solvent/H-strip/ADFR retry/fail-closed UFF; CCD cache TTL; job-store sanitization; SDK `receptors` map; docs/GUIDE first-run target. |
| 2026-09-03 | Ported remaining laptop-overlay (1.0.2.1) behaviors into live modules: Vina write-all-then-trim and stamped recover; GNINA timeout partial / GPU retry / CNN 0.0 / CSV persist; PAINS catalog cache; vina_maps cleanup on success; keep_run_id sweep; worker/execute fail-closed; SPA absolute-path guard; vs-metrics upload cap; export permission on methods/poses/overview/export.zip; tautomer apply sanitization; station-scoped `/ui/backup-projects`; SDK `requests==2.33.1`. |
| 2026-09-04 | Live Pro desktop: leftover `:8000` Docker/WSL relay + stale Cursor `:8001` forward made Arene show “Cannot reach …:8001/health” and/or an old Ligands page with no drawings. Recovery is now automatic on shortcut launch (`scripts/ensure-live-ui.sh` + `scripts/ensure-windows-loopback.ps1`). Log: `docs/LIVE_DESKTOP.md`. |
| 2026-09-10 | Live Pro desktop icon did nothing: leftover silent `.lnk` arguments plus `desktop_launch pick` treating `/health` as UI-ready while `web/dist` was empty (`/app` 404). Shortcuts now always target `wscript.exe`; ready means real `/app` HTML. Log: `docs/LIVE_DESKTOP.md`. |
