# A3 — the methods paragraph, reviewed clause by clause

> **FIXED 2026-12-29 — both findings, by `local_fa8568ad` on branch
> `claude/a3-methods-outcome-not-request-c151b2`.** The closing section below still reads
> "No fix is included here", which was true when it was written; this block is what a later
> chat needs so that neither finding is re-derived or re-filed. Nothing else in the record
> is edited.
>
> * **F1.** The receptor sentence is now keyed to
>   `receptor_prep.<target>.preparation.protonation_engine` — the engine the run recorded —
>   and `_receptor_clause` no longer takes `workflow` at all, so the ligand key cannot be
>   read there again. The OpenBabel fallback states that missing residues and side-chain
>   atoms were not rebuilt. The configured voice lost its `protonation` receptor bit:
>   nothing in the configuration governs receptor protonation, so listing it told the
>   reader that switch would stop it.
> * **F2.** `build_run_manifest` writes `outputs.scoring_engines_used` from the
>   `scoring_engine` column of the run's own rows, and the engine sentence reads that.
>   `is_feature_enabled` is gone from the run path; the tier gate stays in the
>   *configured* voice alone, where "what would this install do now" is the question being
>   asked. A manifest with no such record — every run merged before this change — names the
>   configured engine as a configuration and says the outcome was not recorded.
>
> **The two-licence reproduction this record flagged as unperformed was performed**, and
> without a minted vendor key: `tests/conftest.py` arms an in-process issuer that turns
> `DOCKING_PRO_TIER=enterprise` into a real Ed25519-signed key checked by the production
> verifier, and `DOCKING_PRO_FORCE_DOWNGRADE=1` beside it takes the tier away before any
> key is read. Both renderings therefore go through the real `TierManager`, not a
> substituted `get_tier_manager`. On `origin/main` the two differed, printing
> *"Molecular docking was performed with AutoDock Vina"* and *"Molecular docking used GNINA
> with CNN scoring mode 'rescore'"* for one manifest; they are now equal. **What is still
> not done: a run on a customer's own vendor-signed key**, which needs the private half in
> `vendor.env` and is owner-only.
>
> **Corrected 2026-12-29 by MASTER 6 — the key is not the blocker, and it is not owner-only.**
> `vendor.env` **is on this machine**, at
> `C:/Users/Admin/AppData/Local/DockingProBuild/repo/vendor.env` — 330 bytes, untracked,
> `.gitignore` 13/14/57 — setting `DOCKING_PRO_LICENSE_PRIVATE_KEY` to a non-empty 44-character value.
> Three chats concluded it was absent because **it is gitignored, so it exists only in the main
> checkout and in no worktree**, and `git worktree add` copies no untracked file: looking for it
> from your own tree returns nothing *correctly* while the machine still has it. Verified by
> variable name and value **length** only, so **nobody has shown that key mints a valid
> licence** — do not read this as "paid-tier packs build here".
> **What stops a mint from a worktree is which COPY of the script runs — not the relative path,
> and not your shell's directory.** Corrected 2026-12-29, after MASTER 4 caught the first version
> of this block: all three licence scripts anchor with `cd "$(dirname "$0")/.."` as their first
> real statement (`update-customer.sh:8`, `release.sh:17`, `generate-customer-license.sh:5`), so
> the bare `vendor.env` resolves against the **script's own tree root**, deterministically. A
> worktree's copy lands in the worktree, the `-f` test is false, the source is skipped **in
> silence**, and the `-z` guard errors naming the variable — which reads as *your vendor.env is
> incomplete* rather than *this script's tree has no vendor.env*. **The symptom is unchanged and
> only the reason is**, which is why every observation made from a worktree confirmed the wrong
> mechanism. A `SCRIPT_DIR=` patch aimed at the old reading would be a **no-op**: it resolves to
> the directory the `cd` has already produced.
> The same correction applies to the sentence further down this file beginning *"there is
> no licence key installed on this machine"*. `CLAUDE.md`'s Git section carries the guard and
> the probe with its controls. **What this does not change:** a run against a key a real
> customer holds is still unperformed, and a pack assembled with a vendor-signed paid-tier key
> still has not been built here by anyone.
>
> **Negative results.** No field export was examined, so neither finding is reported as a
> defect closed in the field: both were reproduced from constructed manifests and, for F2,
> from a real two-tier render on this machine. No container leg and no CI (Actions billing
> is off until 2027-01-01). `tests/test_orchestrator_post_dock_hbond.py` contributes **7
> setup errors** that are **not** this diff: they are a `UnicodeDecodeError` on byte `0x97`
> inside `create_station`, identical on `origin/main` (1 passed, 7 errors) and on this
> branch (1 passed, 7 errors), and three of the seven are named in `BASELINE_AUDIT.md`
> (the other four are tests added after that 2026-12-21 list, failing at the same fixture
> line). **Reading probe 2's new output needs care:** both renderings say "GNINA was the
> configured scoring engine", which is the *unrecorded* voice naming a configuration — the
> probe's manifest carries no `scoring_engines_used` — and not a claim that GNINA ran.

**Base: `origin/main` at `4a4a616`** (the merge of #224), read and run from a detached
worktree of that commit, never from the reviewing worktree. **No heavy run was taken**: no
suite lock, no container, no `docker build`, no pytest leg. Everything below is rendered
text from `build_methods_paragraph`, produced by the two scripts in
`docs/reviews/a3-methods-probe/`, which are committed beside this note rather than left in a
scratchpad.

The agenda's instruction for this item was *"Probe the rendered text, do not reason about
the renderer"*, and that is what was done: every claim here is a string this product printed.

**Two findings, both the class A3 was opened for** — a clause asserting what was *requested*
rather than what *happened*. Both differ from the five already fixed in this file (D1 the
engine label, D7 the pharmacophore filter, tautomers, PLIP, ligand protonation) in one
respect that makes them worse, not better: **the outcome is already recorded in the run, one
key away from the code that ignores it.**

---

## F1 — The receptor-protonation sentence is keyed to the flag that governs *ligands*

### What it prints

Rendered from a manifest recording `protonation_engine: "pdbfixer"`, with
`physiological_protonation: true` in the run's config snapshot:

> …1 compound(s) were docked against KRAS_G12C. Search exhaustiveness was set to 8.
> **Protonation at pH 7.4 was configured; whether it ran was not recorded for this run.
> Receptor structures were prepared with protonation.** Receptor PDBQT preparation used
> Meeko (mk_prepare_receptor). …

**Two adjacent sentences, one config key, opposite epistemics.** The ligand half hedges
correctly — it has no run record, so it says so. The receptor half, from the *same*
`workflow.physiological_protonation`, asserts a completed preparation in the past tense.

### The mechanism

`_receptor_clause` appends *"Receptor structures were prepared with protonation"* when
`workflow.get("physiological_protonation")` is truthy, and `workflow` in the run path is the
**config snapshot** — `_context_from_manifest` takes `(snapshot or {}).get("workflow")` first.
That is the request, and it is the exact key the rest of this module refuses to trust.

`physiological_protonation` does not gate receptor protonation at all:

- It is read into `LigandPrepPolicy` (`prep_policy.py`, the class declared as
  `class LigandPrepPolicy`, whose `from_config` sets `protonation=bool(wf.get(...))`), and
  by the orchestrator's ligand expansion, guarding
  `expand_ligands_with_protonation_detailed`.
- `ReceptorPrepPolicy` carries **no protonation field**. The string `protonat` does not occur
  anywhere in that class's declaration. *Control: the same search over the
  `LigandPrepPolicy` region of the same file returns hits, so the empty result is absence,
  not a broken probe.*
- Receptors are protonated **unconditionally**: `_prepare_receptor_conformer` calls
  `add_hydrogens_pdbfixer` with no condition on it. Between that function's declaration and
  the call the only branches are a prep-cache early return, `member_suffix`,
  `strip_disulfides` and `relax_sterics` — none of them this flag. The cache return is not
  an exception: it hands back a receptor that was protonated when the cache was filled.

### Both consequences, as rendered

**(a) Silence where it happened.** With `physiological_protonation: false` the sentence is
omitted — for a run in which every receptor was protonated anyway.

**(b) One sentence for two different preparations.** `add_hydrogens_pdbfixer` catches
`ImportError` and falls back to OpenBabel, warning *"missing residues/atoms will not be
rebuilt, which can affect binding-site accuracy"*, and writing
`record.protonation_engine = "openbabel"` with a note ending *"missing residues and
side-chain atoms were NOT rebuilt"*. Rendered from a manifest carrying exactly that record,
**the whole paragraph is character-for-character identical** to the PDBFixer case once the
run id is removed — not merely the one sentence:

> Receptor structures were prepared with protonation.

No mention of OpenBabel, of PDBFixer, or of unrebuilt residues anywhere in the paragraph —
checked by substring, each reported separately by the probe. *Control, in the probe: the
same equality test reports a difference between C1 and C2, so `True` here is identity and
not a comparison that cannot fail.*

### The record this module declines to read

`_prepare_receptor_conformer` sets `prep_result.preparation = prep_record.as_dict()`;
`_summarize_receptor_prep` carries it into the manifest as
`receptor_prep.<target>.preparation`. `methods_export._receptor_prep_record` reads
`entry.get("tool")` and **nothing else** — the PDBQT typing toolchain, a different axis from
the protonation engine. So the outcome is in the manifest the paragraph is built from.

### Why this one matters more than its size

`_receptor_prep_clause` already argues, in its own docstring, that *"Atom typing and partial
charges are not a packaging detail: they are an input to every score in the table beside
it."* Whether missing loops and side chains were rebuilt is the same kind of input, in the
same paragraph, for the same reader — and it is the one the paragraph does not say.

**Reproduction:** `python docs/reviews/a3-methods-probe/receptor_protonation.py <root> <src>`
Controls are built in and both fired: case C1 **shows** the sentence (the probe can find it)
and case C2 **does not** (it can report absence for a real reason).

---

## F2 — The engine sentence is a function of the licence at EXPORT time, not of the run

### What it prints

The **same manifest** — `inputs.docking_params.scoring_engine: "gnina"`,
`cnn_scoring: "rescore"` — rendered twice, with nothing changed but the tier answer:

> Molecular docking used GNINA with CNN scoring mode 'rescore' (AI-augmented rescoring of
> Vina-generated poses).

> Molecular docking was performed with AutoDock Vina using the Arene Docking pipeline.

One run, one manifest, two methods paragraphs. **One of them is false for any given run.**

### The mechanism

`_resolve_scoring_engine` reads `dock_params["scoring_engine"]` — the request — and then
calls `get_tier_manager().is_feature_enabled(Feature.GNINA)`, resolving the licence **now**,
at export. The manifest records no engine outcome.

The dangerous direction is the second one: a Pro run on which GNINA genuinely ran, exported
after the licence lapses, prints *"Molecular docking was performed with AutoDock Vina"* into
the paragraph this product builds to be pasted into a paper.

This module's own `_receptor_prep_record` docstring states the principle it breaks here:
*"Reconstructing the tier from what resolves on PATH now would answer a different question
-- what this machine could do today, not what that run did."* Same error, licence instead of
PATH.

### The record this module declines to read — and a sibling that already reads it

The engine that produced each pose is recorded per row: `scoring_engine` is a column of
`docking_engine`'s canonical screening-result schema and is written on every result record.
**`report_export.py`, in the same package, already prefers it** —
`engine = str(row.get("scoring_engine") or manifest_engine or "vina").lower().strip()` — and its
`_resolve_manifest_scoring_engine` fallback applies **no tier gate** at all.

So in one export bundle the **table** can say `gnina` while the **paragraph** says AutoDock
Vina. They disagree because one reads the run and the other re-derives from the request plus
today's licence.

**Reproduction:** `python docs/reviews/a3-methods-probe/engine_tier_at_export.py <root> <src>`

**What this probe did and did not do.** The two renderings were produced by substituting
`methods_export.get_tier_manager` — the single seam the clause reads for the gate — not by
staging two licences. That is a substitution of the input, not of the assertion: the
rendered sentences are the module's own output. **A real two-licence reproduction was not
performed**, and a fix should carry one.

### The trigger, added 2026-12-29 — one environment variable support is documented to set

F2 as first written said only that the sentence *depends on* the licence at export, leaving
"how would the two differ in practice" open. It does not need a lapsed key.
`DOCKING_PRO_FORCE_DOWNGRADE` is checked before any key is read and returns Academic
outright, and `license_manager` describes it in those words: *"Support pins an install to
Academic to get"* — so support setting it for an unrelated reason is enough.

Verified here, by phrase and not by line number:

- Academic's limits are `scoring_engines=("vina",)`; the tier that carries GNINA lists
  `("vina", "vinardo", "gnina")`. On this install — no key present — the tier resolves to
  `academic` and `is_feature_enabled(Feature.GNINA)` returns **False**. *Run.*
- The force-downgrade branch returns `ProductTier.ACADEMIC` **before** `_installed_license_key()`
  is consulted, so it removes whatever a key would have granted. *Read, not run — see the
  limit below.*
- `compliance/pack/iqoq.py` **already emits a sentence saying the variable is set**. So the
  compliance layer reads this state at export time and the methods paragraph does not, which
  is probably where the fix is cheapest. *Read.*

So: a screen runs on a GNINA-bearing tier, support sets the variable, the lab re-exports, and
the paragraph names AutoDock Vina for a run that was GNINA. No key replaced, no file touched,
nothing expired.

**The limit, which neither session has closed.** *Per `local_71d82c69` (MASTER 4), which
supplied this trigger and states plainly that it did not run it.* Nor did this session: there
is **no licence key installed on this machine**, so the GNINA-licensed side cannot be
produced here, and minting a key needs the private signing half in `vendor.env`, which is
owner-only. **[Corrected 2026-12-29 — BOTH halves of this sentence are false, not just the minting half. The private signing half IS on this machine, in the main checkout only; and so is an installed licence — that `.env` sets `DOCKING_PRO_TIER=enterprise` with a non-empty 148-character `DOCKING_PRO_LICENSE_KEY`. Both files are gitignored, so neither reaches any worktree, which is why four chats read them as absent. The two-tier render was performed in #237 anyway, with no vendor key. Nobody has shown either value mints or verifies anything. See the correction block near the top of this file; this paragraph is kept as the record of what was believed when the finding was filed.]** Both halves of the mechanism are read code plus one substituted seam; **the
end-to-end two-tier run is still unperformed** and a fix must carry it. MASTER 4 also noted
the correct falsifier: if the paragraph turned out to read a recorded engine rather than
calling `is_feature_enabled`, this case would evaporate. It does call it — `_resolve_scoring_engine`
consults `get_tier_manager().is_feature_enabled(Feature.GNINA)` and the manifest holds no
engine outcome — so the case stands, on that much.

---

## Negative results, and what is NOT claimed

- **No heavy run.** No suite lock was taken, no container started, no pytest leg run. Nothing
  here is evidence about whether the existing suite passes. Per CLAUDE.md, a passing
  conformance suite would not bear on either finding anyway: nothing in it asserts that the
  sentence beside a column is true.
- **The `manifest.receptor_prep` multi-reader problem was NOT re-derived.** A3's brief files
  it as known-live per `local_1f050535` and `local_c2683702` — three producers, sixteen
  readers, the ensemble clause collapsing to the worst member while the per-receptor sidecar
  disagrees. It is untouched here and remains filed, with its attribution.
- **The conformer clause is a latent coupling, not a live defect.** `_conformer_clause`
  hardcodes *"3D ligand conformers used RDKit ETKDGv3"* while `ligand_prep` records an
  `embedding` field per ligand that the orchestrator reads back. Every writer of that field
  currently writes `ETKDGv3`, so the sentence is true today. It becomes a false claim the
  moment a second embedder is added, and it will not fail loudly when that happens.
- **The grid-box half of `_receptor_clause` is noted, not filed.** *"grid boxes were centered
  on co-crystal ligands unless manually overridden"* is derived from receptor config
  metadata, in the past tense — but it is hedged in the sentence itself, and the
  configuration genuinely determines it.
- **No fix is included here.** Both findings are reported with the record each should read;
  neither has been repaired, and whoever repairs them must not report them as defects they
  closed in the field. F1's fix needs the `preparation` block's shape pinned by a test; F2's
  needs the per-pose engine column read, and a two-licence reproduction.
