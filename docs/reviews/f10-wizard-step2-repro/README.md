# F10 — the guided wizard could not pass step 2 on the demo it ships

**Fixed on `main` by PR 269 (`0a87ded`).** The title is past tense on purpose: this
directory is the reproduction of a closed defect, kept because the measurements in it
are the argument for *why* it was closed that way. What is still open is below.

`reproduce.py` drives the defect end to end: it resolves the demo receptor's box the way
the pipeline does, runs fpocket the way the API runs it, measures where the pocket box
sizes come from, then seeds a station from the shipped `config/default.yaml` and drives
the first-run status, pocket detection and `PATCH …/grid` through the real routers.

It needs the PDB the demo names, `6WV3`, which is not in the repository. Any RCSB copy
will do; the product downloads it on first use, so an install that has run the demo
already has one under `proteins/raw/6WV3.pdb`.

```bash
# <pdbdir> is any directory holding 6WV3.pdb
docker run --rm \
    -v "$PWD:/app" -w /app \
    -v "<pdbdir>:/pdb:ro" \
    -e DOCKING_PRO_TIER=academic \
    docking-pro:1.0.4-dev \
    python docs/reviews/f10-wizard-step2-repro/reproduce.py
```

`F10_PDB` overrides the path if `/pdb/6WV3.pdb` is not where yours is.

## What it printed on `origin/main` `47e1338`, 2026-12-29

```
1. resolve_docking_box      source cocrystal_ligand, guessed False
                            size 19.5 x 17.3 x 20.3   oversized_grid_error -> None
2. 6WV3 chain A protein     extent 90.7 x 49.0 x 51.7      SWF ligand  7.5 x 5.3 x 8.3
3. fpocket (padding 6.0)    #1 32.2  #2 40.7  #3 35.0   -- all three refused at 28
                            #1 contains_native_ligand=True, centre 3.45 A from the SWF box
4. where the sizes come from
   #1  lining atoms 20.2 x 17.5 x 16.2  ->  shipped box 32.2 x 29.5 x 28.2
       alpha spheres 12.8 x 14.4 x  9.4  ->  alpha box   24.8 x 26.4 x 21.4
   #2  lining 23.4 x 28.7 x 23.1  -> 35.4 x 40.7 x 35.1 ; alpha -> 30.2 x 38.0 x 31.5
   #3  lining 11.5 x 12.0 x 23.0  -> 23.5 x 24.0 x 35.0 ; alpha -> 20.9 x 18.1 x 27.8
5. the wizard through the API
   first-run status:  suggested_step 2  has_binding_site False  can_redock True
   PATCH grid selected_pocket=1,2,3  ->  400, 400, 400
   after trying every pocket:  has_binding_site False  suggested_step 2
6. dry run on the SAME station:  ok True, 0 errors, box 19.5 x 17.3 x 20.3
```

Sections 5 and 6 together are the defect: the guide says there is no binding site while
the run path resolves one, from the co-crystal ligand, inside the limit.

With the fix, section 5 reads `suggested_step 3`, `has_binding_site True`,
`binding_site_targets ['VKORC1_Human']`. The three pockets are still refused, correctly —
they are genuinely larger than the limit, and nothing needs them.

**Confirmed by running, 2026-12-29:** the command above, from a detached worktree of
`0a87ded`, exits 0 and prints exactly that — `suggested_step 3`, `has_binding_site True`,
`binding_site_targets ['VKORC1_Human']`, the three pockets still 400 — with sections 1–4
and 6 identical to the `47e1338` output recorded above. The receptor entry at that point
carries no `force_center`, `force_size` or `selected_pocket`, so the site comes from the
co-crystal path and not from anything the three failed `PATCH`es wrote.

## Still open

A target with **no** co-crystal ligand still dead-ends here, and section 4 is why:
`findBindingSite()` asks for `padding: 6`, and the pocket box is the lining-atom extent
plus 2 × padding. From pocket #1's extent of 20.2 Å, padding 3 would give 26.2 Å and
padding 1 would give 22.2 Å, both inside the limit. That number was **not** changed: at
padding 0 this pocket is 20.2 × 17.5 × 16.2 against the co-crystal box's
19.5 × 17.3 × **20.3** — narrower than the observed box on the third axis — so one
structure cannot choose a default. Picking one wants this pocket-box-against-co-crystal-box
comparison over several complexes.
