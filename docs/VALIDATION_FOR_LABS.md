# Before you trust Arene Docking: a guide for lab heads

**Who this is for.** A lab head or senior scientist deciding whether to rely on
Arene Docking's results, and how far. You do not need to be a computational
chemist to read it. Each section says first what a check does in ordinary words,
then gives its technical name, what we measured ourselves, what the published
literature says it is good for and **not** good for, and what you should do
about it.

**Where the numbers come from.** Every figure about this product comes from this
repository: [VALIDATION.md](VALIDATION.md) (the full measurements, bad results
included), [SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md) (the detailed
caveats) and [`validation/latest.json`](validation/latest.json) (the
machine-readable form of the docking-power, screening-power, reproducibility,
screening-wall-clock and Vinardo/consensus results; the Vinardo/consensus block is
transcribed from VALIDATION.md because that probe's raw output was never
committed, and says so).
Every claim about the field cites a peer-reviewed paper, listed under
[References](#references) with its DOI. If a sentence here
disagrees with those files, the files are right; please tell us.

---

## The short version

1. **Docking is good at proposing where a molecule might sit in a protein, and
   poor at saying how tightly it binds.** Treat the score as a rough sorting
   aid within one target, never as a measured affinity (Warren et al., 2006;
   Wang et al., 2016; Pantsar & Poso, 2018).
2. **On placing a known ligand back into its own crystal structure, the app
   succeeded on 10 of 19 test complexes (52.6 %).** The test is small, and
   narrower than 19 suggests: the 19 complexes come from only **13 different
   proteins**. The true rate could plausibly be anywhere from 29 % to 76 % (the
   95 % Clopper-Pearson interval is 28.9–75.6 %), and even that range assumes
   19 independent tests, which they are not quite. **These 19 are also the
   complexes the pose settings were tuned on, so read the figure as the
   optimistic end**; a 58-complex held-out set exists, has influenced nothing,
   and was measured once, on 2026-12-30: **34 of 58 — 58.6 %, exact
   Clopper-Pearson 95 % interval 44.9–71.4 %**, over all 58 complexes. That is
   the figure to quote for proteins this software was not shaped around, and it
   carries its own framing, not this one's. On
   the tuning half, changing only the random seed
   moved the same figure by 14.3 points. Two runs of the
   set on 2026-12-30 agreed to three decimal places; whether that holds across
   machines, loads and configurations has not been established.
   **This figure replaced a published 78.9 % on 2026-12-30, and the reason was
   an error in how we measured, not a change in the software's behaviour.** The
   old number was produced by a routine that slid the predicted pose on top of
   the crystal one before measuring the distance between them, which scores
   whether the shape is right and throws away whether the position is. We now
   measure without moving either molecule. Poses that are in the right pocket
   but pointing the wrong way used to score as successes and now do not — see
   [§1 below](#1-does-it-put-the-molecule-in-the-right-place-redocking-validation).
3. **On picking known binders out of a crowd of look-alike non-binders, the
   app's default engine was barely better than chance.** On one of three
   targets it was worse than chance. We publish this because it is true. Careful,
   bias-controlled benchmarks also find docking much weaker than older benchmark
   sets suggested (Chaput et al., 2016; Tran-Nguyen et al., 2020).
4. **The optional "second opinion" scoring (Vinardo plus a consensus rank) did
   not improve results on the one target we tested.** Given how similar the two
   scoring functions are, that is the expected outcome, not a malfunction (see
   [section 3](#3-a-second-opinion-vinardo-and-the-consensus-rank)).
5. **The automatic quality checks are floors, not verdicts.** "Physically
   possible pose", "efficient for its size" and "a distinct chemical idea" each
   rule something out. None of them tells you a compound is active.
6. **The release gate stops us from shipping something that got worse. It does
   not certify accuracy**, and it is built to refuse a verdict when a test is too
   small to give one.

The practical upshot: **use Arene Docking to shrink a list of compounds to the
ones worth buying or making, and plan to test them in the lab.** Do not use it
to decide that a compound works, or that one is better than another by a given
amount.

---

## 0. What a docking score is (and is not)

**What it does.** Docking software tries many positions and shapes of a small
molecule inside a pocket of a protein structure. It gives each one a number, the
*docking score*, meant to reflect how well the molecule fits. The best-scoring
position is the predicted *pose*. Arene Docking uses AutoDock Vina by default
(Trott & Olson, 2010; Eberhardt et al., 2021). The score is printed in
kcal/mol, which makes it look like a binding energy.

**What the literature says it is good for.** Finding plausible binding positions
and enriching a list for compounds more likely to bind. Large evaluations
consistently find that docking programs can reproduce crystallographic poses for
many complexes (Warren et al., 2006; Wang et al., 2016).

**What it is not good for.**
- **Predicting affinity.** A large industrial study of 10 docking programs and
  37 scoring functions found that none of them "made a useful prediction of
  ligand binding affinity" (Warren et al., 2006). Across 2,002 complexes, Vina
  had the best affinity correlation of ten programs tested, at a Pearson r of
  about 0.56 (Wang et al., 2016). That is a weak relationship: it explains
  roughly a third of the variation in measured affinity. A review asking
  whether docking can estimate binding affinity answers "the short answer is
  no" (Pantsar & Poso, 2018).
- **Comparing across targets or engines.** A −9 on one protein and a −9 on
  another are not the same statement. Neither are a −7 from Vina and a −7
  from Vinardo (see [SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md)).
- **Trusting the very top of a large list.** Modelling of real large-scale
  campaigns treats the docking score as a *noisy* predictor of binding energy.
  It finds that scoring artefacts can come to dominate the top-scoring
  compounds as libraries grow, and it recommends testing compounds from a range
  of ranks rather than only the top few (Moesgaard et al., 2026).

**What the app does about it.** The Strong/Medium/Weak label is printed as a
"heuristic band", not an affinity class. It is withheld wherever the score is
not on Vina's scale. The app has never measured how well its scores track
measured affinity ("scoring power"), and it makes no claim about it
([VALIDATION.md, Not yet measured](VALIDATION.md#not-yet-measured)).

---

## 1. Does it put the molecule in the right place? (Redocking validation)

**What it does.** Take a protein structure solved with a ligand bound. Remove
the ligand, scramble its shape, and ask the software to put it back. If the
predicted position lands within 2 Å of where the crystal shows it (roughly the
width of one chemical bond), count it a success. This is called *redocking* or
*self-docking*, and the 2 Å criterion is the standard one used by the CASF
benchmarks (Li et al., 2014; Su et al., 2019).

The app offers this per target ("Validate this target" in Setup), and we ran it
on a fixed benchmark set.

**What we measured.** 20 complexes drawn from the CASF-2013 core set; 19 could
be evaluated (one has a peptide ligand the tool cannot extract). **Those 19
cover 13 different proteins, not 19:** acetylcholinesterase appears three
times, and four other proteins twice each (the full list is in
[VALIDATION.md, The redocking set](VALIDATION.md#the-redocking-set)). **10 of 19
passed: 52.6 %, median error 1.65 Å.** Two independent runs from scratch agreed
on every one of the 19 results to three decimal places. Full
table: [VALIDATION.md, Results — docking power](VALIDATION.md#results--docking-power-2026-12-30).

**This page published 78.9 % until 2026-12-30. Here is exactly what changed.**
Two things differed, and they pulled in opposite directions.

*The measurement was wrong, and that is most of it.* Every distance behind the
old figure was computed by a routine that first superimposed the predicted pose
onto the crystal pose — rotating and sliding it into the best possible
agreement — and then measured what was left. That scores whether the predicted
*shape* is right while discarding whether it is in the right *place* or facing
the right way. A pose in completely the wrong pocket, 28 Å away, scored 0.067 Å
under it and would have counted as a success. We now measure without moving
either molecule. On this set that change alone takes the success rate from
89.5 % to 52.6 %.

*The predicted poses themselves got better, and it was worth less than the
measurement cost.* On 2026-12-06 the image did not carry `prepare_receptor`
(the ADFR middle tier of the three-step receptor-preparation fallback), so five
receptors fell straight through to Open Babel. That tier is in the image now,
and this page used to say 78.9 % should be read as **a floor** for exactly that
reason. **That caveat has now been measured rather than asserted, and it was
right:** re-measured on today's image with the *old* distance routine, this set
scores 89.5 %, not 78.9 %. So the poses improved by about 10 points' worth. We
cannot tell you how much of that was the receptor-preparation change
specifically: the whole image moved on between those two dates, and isolating
one part of it would need the old image, which we do not keep. The published
figure still fell, because the measurement fix cost nearly 37.

**So 52.6 % is not a floor in the way 78.9 % was.** It is measured on the
preparation path the product actually ships and with a distance that means what
it says. The full statement is in
[VALIDATION.md, Why 52.6 % replaces 78.9 %](VALIDATION.md#why-526--replaces-789--the-change-separated).

**One number this change did not touch: the shipped quality gate.** The
product's release gate requires at least 70 % on this set. **52.6 % does not
meet it, the gate reports a failure, and we have not lowered the gate to fit
the new number.** We would rather ship a gate that is failing honestly than one
that was moved to agree with the last measurement.

**How to read 52.6 %.** With 19 complexes, the statistical uncertainty is wide:
the 95 % **Clopper-Pearson** interval is **28.9–75.6 %**. (The Wilson score
interval is 31.7–72.7 %; we publish the wider, exact one. On the withdrawn
15/19 these were 54.4–93.9 % and 56.7–91.5 %. An earlier version of
this guide said "roughly 56–93 %", which matched neither.) And the 19 are not 19
independent tests: they come from 13 proteins, several of them the same protein
solved with a different ligand, so the true uncertainty is wider still. **A
success rate on this set describes these 13 proteins; it is not a promise about
yours.**

**And these 19 are the complexes the software was tuned against.** This is the
other half of the same point, and it matters more than the clustering. When the
pose-selection settings were chosen — which scoring function ranks the poses,
whether a pose-validity filter is applied, and so on — these are the complexes
the choices were measured on. A figure measured on the set that shaped the
settings is the optimistic end of what to expect, in a way no confidence
interval shows. The 94-complex set these 19 come from was deliberately split
before any result was looked at
(`src/docking_pro/validation/benchmark_sets/casf2013_pose_v1_split.json`): every
protein system containing one of the 19 went wholly to a 36-complex **tuning**
half, and the remaining **58 complexes — one per protein system — are held out
and have not been measured.** When that set is run, its figure will be the first
one from this product measured on proteins it was not shaped around, and we will
publish it whichever way it comes out.

**One more uncertainty the interval does not contain.** On the tuning half,
changing nothing but the random number seed — same code, same settings, same
complexes — moved the success rate 14.3 points (48.6 % to 34.3 %). Read as the
paired comparison it is, that was 5 of 35 complexes going from pass to fail and
none going the other way. Two things are both true about that, and quoting
either alone misleads: with only 5 discordant complexes it is **not a
statistically significant difference** (exact McNemar *p* = 0.0625, which is the
smallest value 5 can give), and it is **not just noise around the 2 Å line**
either, because the split was 5–0 and 19 of the 35 distances moved. Two runs at
the *same* seed agree exactly, so this is the seed and nothing else. Treat a
single docking run — ours or yours — as one sample, not a fixed property of the
software.
**Do not read it as better than published Vina results.** One study reports
Vina at 58 % on the larger 285-complex CASF-2016 set (Röhrig et al., 2023).
Our set is different, smaller, and drawn from an older benchmark, so the two
numbers cannot be compared.

**What the literature says it is good for.** Checking that the setup for a
particular target (protein preparation, search box, settings) can find a known
binding mode. A target that fails redocking is a warning sign before any
screening result is trusted.

**What it is not good for.**
- **Predicting success on new molecules.** Redocking puts a ligand back into the
  protein shape that formed around *that very ligand*. Real projects dock *new*
  molecules into a structure shaped by a different one (*cross-docking*), and
  success drops sharply. With Vina's scoring, success fell from 58 % in
  redocking to 27 % in cross-docking in one study (McNutt et al., 2021), and
  from 58.0 % to 33.1 % in another (Röhrig et al., 2023). **The app has not
  measured cross-docking.**
- **Metal-binding pockets.** Vina's scoring function has no term for
  metal coordination. Zinc-binding drugs typically coordinate the zinc directly,
  and a dedicated zinc potential was developed precisely because standard
  AutoDock scoring handles this poorly (Santos-Martins et al., 2014).

**What you should do.** Run "Validate this target" on every new target that has
a co-crystal ligand. A *pass* means the setup is sane. A *marginal* or *fail*
means fix the setup before trusting rankings. A pass does not mean your new
compounds will be posed correctly.

---

## 2. Is the pose physically possible? (Pose validity / PoseBusters)

**What it does.** Docking programs sometimes return a pose with a good score
that no real molecule could adopt: a ring buckled out of flat, a bond stretched
or squashed, the molecule passing through itself or through the protein, a
stereocentre flipped, or part of the molecule outside the search area. The app
checks every top-ranked pose for these problems. Ligand geometry is checked with
**PoseBusters** (version 0.6.5), a published, open-source checker (Buttenschoen
et al., 2024). The protein-clash, search-box and stereochemistry checks are the
app's own, because they need information only the app holds. The protein-clash
check knows that a ligand sitting close to a metal can be bonding to it rather
than clashing with it.

A failing pose is **marked, never hidden**: it stays in the list carrying the
label `PHYSICALLY IMPLAUSIBLE POSE` and the names of the failed checks. A blank
`Pose_Valid` cell means "not checked", never "passed".

**What the literature says it is good for.** PoseBusters was introduced because
newer AI docking methods often produce physically impossible structures despite
good headline accuracy. The authors argue that a method should be credited only
when its poses both pass these checks *and* match the experimental binding mode.
They found that classical tools such as AutoDock Vina remained ahead of the deep
learning methods on physical plausibility (Buttenschoen et al., 2024). For a
classical engine like the one this app uses, the check's main value is catching
the occasional broken pose before a chemist spends time on it, and making sure
it is labelled on every figure and report.

**What it is not good for.** A physically possible pose can still be the wrong
pose, in the wrong place, for a molecule that does not bind at all. PoseBusters
itself treats validity as necessary, not sufficient. The strain-energy number
reported next to it is a rough estimate, deliberately left out of the pass/fail
decision.

**What we have not measured.** How often the app's top poses fail on the
benchmark sets. The check exists and runs; its failure rate on our benchmarks
has not been published.

---

## 3. A second opinion: Vinardo and the consensus rank

**What it does.** Pro tier can dock every compound twice, with Vina and with a
second scoring function called **Vinardo** (Quiroga & Villarreal, 2016). It
then combines the two *rankings* (never the scores, which are on different
scales) into a **consensus rank**. It also reports **`Rank_Disagreement`**: how
far apart the two engines placed each compound. This is off by default, and it
roughly doubles to triples run time.

**Where the consensus columns live:** `Consensus_Rank`, `Consensus_Engines`,
`Rank_Disagreement`, `Consensus_Score` and `Consensus_Method` are written to the
run's own results file, `results/docked_poses/<target>/<target>_screening_results.csv`,
and are reachable from the Python API. They are **not** in the exported CSV, the
Excel workbook, the PDF report, the `/results/export` payload or the results
table on screen. Consensus is off by default and every exported column must have
a value in every row, so exporting them would ship permanently empty columns to
every run that never asked for consensus.

**What the literature says it is good for.**
- Combining several scoring functions has repeatedly been reported to cut false
  positives and improve hit rates. Charifson et al. (1999) found this across
  three enzyme targets. Ericksen et al. (2017) found simple consensus methods
  outperformed individual docking programs, and were more robust from target to
  target, across 21 benchmark targets. Rank-based variants have also shown gains
  (Palacio-Rodríguez et al., 2019). One benchmark study recommends always using
  several programs and combining their results (Chaput et al., 2016).
- *Why* it works is well understood. An idealised experiment showed the benefit
  comes from a simple statistical effect: averaging several noisy estimates
  lands closer to the truth, provided the errors are random and independent.
  Three or four functions were enough (Wang & Wang, 2001).
- Agreement between programs on the *pose* also helps: poses that independent
  programs agree on are more often correct (Houston & Walkinshaw, 2013).

**What it is not good for, and why a negative result is expected here.**
- The averaging argument needs the scoring functions to make *different*
  mistakes. **Vinardo is a re-weighted derivative of Vina** (Quiroga &
  Villarreal, 2016), so the two tend to make the same mistakes. On our probe the
  two rankings agreed almost perfectly (Spearman ρ = 0.956). With two
  near-identical opinions there is little error left to cancel. The literature
  gains come from combining more numerous and more different functions, and
  they are averages over many targets.
- **What we measured:** one target (HIV-1 protease), 7 approved drugs against 7
  unrelated drugs. That is a probe, not a benchmark. Vina alone ranked them
  perfectly. Vinardo made one error and failed to redock the native ligand
  (3.95 Å against Vina's 1.70 Å). The consensus matched Vina and could not beat
  it. Note that Vinardo's authors reported it outperforming Vina in all their
  tests (Quiroga & Villarreal, 2016). One target cannot contradict that, and it
  does not confirm it either.
- **The consensus has not been run on the screening benchmark** in section 6.
  We make no claim that it improves this app's hit rate.
- Consensus does not turn a score into an affinity. Two weak rankings combined
  are still weak.

**What is useful today.** `Rank_Disagreement`. On the probe it singled out the
one compound the engines genuinely disagreed about. Read it as "look at this one
yourself", next to the rank.

---

## 4. Is a compound scoring well just because it is big? (Ligand efficiency)

**What it does.** Vina's score adds up contributions from each atom, so bigger
molecules tend to score better simply by being bigger. Sort by raw score and you
largely sort by size. To counter this, the app reports, on every tier:
- `Heavy_Atom_Count`, the number of non-hydrogen atoms;
- `Score_Derived_LE_kcal_per_HA`: the score divided by heavy atoms (a
  *score-derived* ligand efficiency).

On Pro and above, with the property data, it also reports `Score_Derived_LipE`
(score minus a lipophilicity estimate) and `Score_Derived_BEI` (an
efficiency per unit of molecular weight). The Results page also plots score
against heavy-atom count, with the correlation, so the size effect is visible.

**What the literature says it is good for.**
- The size bias is real in scoring functions. Molecules ranked high by common
  scoring functions show properties that correlate with molecular weight
  (Carta et al., 2007).
- Ligand efficiency (binding energy per heavy atom) was proposed as a simple way
  to compare compounds of different size when choosing leads (Hopkins et al.,
  2004; reviewed in Hopkins et al., 2014). LipE (Leeson & Springthorpe, 2007)
  and BEI (Abad-Zapatero & Metz, 2005) were proposed in the same spirit.

**What it is not good for.**
- **These were defined on measured affinity, not docking scores.** Published LE,
  LipE and BEI values come from assays. The app's columns are labelled
  "Score_Derived" because they are size-normalised *docking scores*. They must
  not be compared with literature efficiency values.
- **The lipophilicity term is a computed cLogP of the parent compound, not of
  what was docked.** `Score_Derived_LipE` subtracts RDKit's Crippen cLogP,
  computed on the SMILES you supplied — not a measured logD, and not the pH-7.4
  species the pipeline docks by default. `Efficiency_Basis` names the molecule on
  every row. The basis matters for ranking, not just for one number: ionisation
  of either sign lowers Crippen cLogP, so taking it from the docked ion would
  raise the LipE of every ionisable compound in your library and leave the
  neutral ones alone. Up to and including `09837dc` it was taken from the ion;
  aspirin's LipE read 7.025 where the parent gives 5.690.
- **Per-atom normalisation over-corrects toward small molecules.** For the
  strongest binders, measured binding energy rises about 1.5 kcal/mol per atom
  at first, then barely increases beyond about 15 heavy atoms (Kuntz et al.,
  1999). Across thousands of ligands, smaller ligands have higher efficiency on
  average (Reynolds et al., 2008). Sorting purely by LE will therefore tend to
  float fragments to the top.
- **The metric itself is debated.** Ligand efficiency depends on the arbitrary
  concentration unit used to express affinity, which has led to the argument
  that it is "not physically meaningful". The recommended alternative is to look
  at affinity versus size directly (Kenny, 2019). That is what the app's
  score-versus-heavy-atom plot shows.
- Size normalisation does not fix a wrong pose, a wrong protonation state or a
  wrong binding site. A confidently mis-docked compound gets a confident
  efficiency.

**What you should do.** Look at the raw-score and LE rankings side by side.
Compare LE mainly among compounds of similar size, and use the plot to see
whether your top hits are just your biggest molecules.

---

## 5. Is my hit list really one idea repeated? (Scaffolds and clusters)

**What it does.** A top-10 list may contain ten variations on the same core
structure. If that core is a false positive, all ten fail together. The app
labels each compound with:
- `Murcko_Scaffold`: the ring systems and the linkers between them, with side
  chains stripped off (Bemis & Murcko, 1996), computed with RDKit;
- `Scaffold_Cluster_ID`: groups of structurally similar compounds, using Butina
  clustering (Butina, 1999) on Morgan fingerprints at a Tanimoto similarity of
  0.6;
- a summary such as "your top 10 is really 2 ideas", and (Pro and above) an
  export that picks a diverse top-N.

These columns are in every tier.

**What the literature says it is good for.** The Bemis–Murcko framework is a
standard, reproducible way to group molecules by core structure (Bemis & Murcko,
1996). Butina clustering is a fast, standard way to group compounds by
fingerprint similarity (Butina, 1999). Both are good for noticing redundancy and
for spreading purchases or syntheses across several distinct ideas.

**What it is not good for.**
- **Similar structure does not mean similar activity.** In follow-up data from
  115 high-throughput screens, a compound highly similar (Tanimoto ≥ 0.85) to an
  active had only about a 30 % chance of being active itself (Martin et al.,
  2002). Two compounds in one cluster can behave differently. Two in different
  clusters can share a binding mode.
- **The similarity cutoff is a convention, and it is fixed.** Martin et al. used
  0.85 with one fingerprint type; the app uses 0.6 with another. A cutoff is tied
  to its fingerprint and cannot be carried over to a different one. **The app
  does not expose this setting.** 0.6 is a constant
  (`DEFAULT_TANIMOTO_CUTOFF` in
  [`chemistry/diversity.py`](../src/docking_pro/chemistry/diversity.py)): there
  is no config key, no API parameter and no control in either UI, so a lab
  cannot re-cluster its own hit list at a different threshold from inside the
  app. Treat the clusters as one fixed view of the list, not as a tunable one.
- A Murcko scaffold is not a medicinal-chemistry series. A plain benzene ring
  can be the "scaffold" of unrelated compounds. The diversity summary describes
  the list; it does not say the list is wrong.

---

## 6. Does it find real binders among look-alikes? (Screening-power benchmark)

**What it does.** This is the test closest to how a lab uses docking. Mix a
small number of known binders (*actives*) into a much larger set of molecules
that look similar on paper but are presumed not to bind (*decoys*). Dock them
all, sort by score, and ask whether the actives rise to the top. Results are
summarised with three standard measures:
- **ROC-AUC**: the chance that a randomly chosen active outscores a randomly
  chosen decoy. 0.5 is a coin flip; 1.0 is perfect.
- **EF@1 %** (enrichment factor): how many times more actives are in the top
  1 % than random picking would give. 1.0 means no better than random.
- **BEDROC**: a score that rewards finding actives *early* in the list. Its
  coin-flip value is not 0.5; it depends on the set, so the app prints it
  alongside.

AUC looks at the whole list. A screening chemist only looks at the top, which
is why early-recognition measures such as BEDROC were introduced (Truchon &
Bayly, 2007).

**How the benchmark set was built.** Three targets of different kinds: a kinase
(CDK2), a protease (thrombin) and a zinc enzyme (carbonic anhydrase II). Each
has 20 actives taken from the Protein Data Bank and about 450 decoys matched to
the actives on size, lipophilicity, flexibility, hydrogen-bonding and charge,
but structurally unlike them. This follows the recipe popularised by DUD-E
(Mysinger et al., 2012). The set is ours, not DUD-E, and is built entirely from
public-domain PDB data
([VALIDATION.md, The screening set](VALIDATION.md#the-screening-set)).

**What we measured (Vina, 1,416 compounds, 2026-12-26).**

| Target | ROC-AUC | EF@1 % | EF@5 % | BEDROC | BEDROC at random |
|---|---|---|---|---|---|
| Carbonic anhydrase II | **0.481** (below chance) | 0.00 | 0.00 | 0.035 | 0.075 |
| CDK2 | 0.633 | 0.00 | 0.97 | 0.066 | 0.074 |
| Thrombin | 0.660 | 4.75 | 0.99 | 0.159 | 0.074 |

In plain terms: on two targets, **not one of the top five compounds was an
active**. On thrombin, one was. Across the list there is a little signal (AUC
≈ 0.6), but almost none where a chemist actually looks. Carbonic anhydrase II
is below chance. That is consistent with Vina having no term for the zinc
coordination these inhibitors rely on (see section 1; Santos-Martins et al.,
2014).

**What the literature says about numbers like these.**
- **Benchmark construction largely decides the score.** Four widely used docking
  programs looked good across DUD-E's 102 targets. When targets with remaining
  active-versus-decoy biases were removed, success collapsed (for example, from
  30 of 102 targets to 5 of 47 for the best program). The authors warn that good
  benchmark performance "may be due to wrong reasons" (Chaput et al., 2016).
  Hidden biases in common benchmark sets have been documented in detail
  (Sieg et al., 2019).
- **Sets built from real assay results are harder.** LIT-PCBA uses experimentally
  confirmed inactives instead of presumed decoys, because older sets
  overestimate accuracy. When it was built, docking and two other standard
  methods could not enrich the top 1 % by even a factor of 2 on 6 of the 21
  candidate targets (Tran-Nguyen et al., 2020).
- **No single program works on every target** (Warren et al., 2006).

**What it is not good for.**
- **Three targets cannot describe the product in general.** These numbers say
  "Vina, in this pipeline, enriched weakly on these three targets". They are not
  a hit rate for your target.
- **They cannot be compared with published DUD-E numbers.** The decoys are
  different and harder: every decoy is a real drug-like molecule that has
  crystallised with *some* protein.
- **"Active" means "seen bound in a crystal", not "potent".** There is no
  affinity cutoff, so some actives are weak binders. "Decoy" means presumed, not
  measured, inactive. Any decoy that secretly binds pulls the score *down*, so
  the published figures lean conservative.
- **EF@1 % on this set is very coarse.** The top 1 % is five compounds, so one
  compound moving one place can change it from 4.75 to 0.

**What you should do.** Before trusting a screen on *your* target, run a small
control of your own: dock a handful of known actives for your target together
with property-matched inactives, and check that the actives rise. A practical
guide to large-scale docking recommends control calculations like this before
any prospective screen (Bender et al., 2021). If your known actives do not rise,
the screen will not be informative either.

---

## 7. The release gate: what it guards, and what it refuses to judge

**What it does.** Before a new version ships, automated tests re-run parts of
the benchmarks and **block the release if a measured number falls below a set
floor**. The floors live in one reviewed file,
[`release_floors.json`](../src/docking_pro/validation/release_floors.json),
and each one states why it has its value. Loosening a floor requires a written
reason.

- **When automated checks run on a change:** four redocking complexes are run
  twice from scratch and the check fails if any result differs at the third
  decimal place. This shows a run is repeatable; it does not show it is
  accurate.
- **Nightly:** the full 20-complex redocking set (floors: at least 70 % success,
  median error at most 1.6 Å) and a cut-down screening run (floors: mean AUC at
  least 0.50, no single target below 0.40).

The redocking floors above (at least 70 % success, median error at most 1.6 Å)
are not met by the current build. The last measurement, on the 20-complex
redocking set (`casf2013_core_subset20`, 2026-12-30), had 10 of the 19 evaluated
complexes within 2 Å (52.6 %) and a median error of 1.65 Å; one complex has no
usable ligand and is not counted, receptor preparation used two toolchains
(Meeko for 15 complexes, ADFR for 4), and several complexes share a protein. It
is a different measurement, on a different set, from the held-out figure in
`VALIDATION.md`. The release check reports the unmet floors as a failure rather
than hiding it.

**What it is good for.** Catching *regressions*: a library update or code change
that quietly makes the app worse or less reproducible. A floor that cannot be
evaluated is reported as *skipped*, never as *passed*.

**What it deliberately does not do.**
- **It does not judge accuracy on four complexes.** With four complexes, three of
  which give a result, the only possible success rates are 0, 33, 67 and 100 %.
  A 70 % floor could not be met short of perfection. So the per-change gate
  checks only that results reproduce, and accuracy is judged nightly on the
  full set.
- **Its floors are tripwires, not quality bars.** The screening floors sit
  *below* today's weak result on purpose: the worst-target floor (0.40) is below
  carbonic anhydrase's 0.481, which is itself below chance. Passing the gate
  means "no worse than before", not "good".
- **No floor is set on EF@1 %.** The measured 1.58 averages 0.00, 0.00 and 4.75,
  where the 4.75 rests on a single compound, and screening runs are not
  bit-for-bit reproducible. A floor there would fire on noise.

---

## 8. What has not been measured

Do not quote any of these for this product. Each is listed in
[VALIDATION.md, Not yet measured](VALIDATION.md#not-yet-measured).

- **GNINA accuracy**, in pose or screening terms. GNINA is a deep-learning
  rescoring engine (McNutt et al., 2021). It runs only on the GPU edition, and
  no benchmark has been run with it.
- **Cross-docking.** This is the realistic case, and published work shows it is
  much harder than redocking (section 1).
- **Scoring power**, meaning how well scores track measured affinity.
- **DUD-E and LIT-PCBA.** Neither has been run.
- **Consensus ranking on the screening benchmark.**
- **The pose-validity failure rate** on the benchmark sets.
- **Pocket-detection accuracy**, used when no co-crystal ligand is available.
  Runs that rely on it are flagged.

---

## 9. How a small lab should use the results

1. **Validate each target first** with "Validate this target". Fix the setup
   if it fails.
2. **Run your own positive controls.** Include a few known actives and similar
   inactives in your first screen of a new target (Bender et al., 2021).
3. **Read several columns, not one.** Look at the score together with ligand
   efficiency, pose validity, scaffold cluster and, if you used consensus,
   `Rank_Disagreement`.
4. **Buy or make a spread.** Choose across several scaffolds and across a range
   of ranks, not just the top 10 by score (Moesgaard et al., 2026; Martin et al.,
   2002).
5. **Look at the poses.** Check that the key contacts make chemical sense for
   your target, especially for metal-containing pockets.
6. **Treat every computational result as a hypothesis.** Docking narrows the
   list; the assay decides.

---

## Glossary

| Term | Plain meaning |
|---|---|
| Pose | The predicted position and shape of a molecule in the protein pocket |
| Docking score | The software's estimate of how well a pose fits; not a measured affinity |
| RMSD (Å) | Average distance between predicted and crystal atom positions; under 2 Å counts as correct |
| Redocking / self-docking | Putting a crystal ligand back into its own protein structure |
| Cross-docking | Docking a ligand into a structure solved with a different ligand; the realistic case |
| Active / decoy | Known binder / presumed non-binder used in a benchmark |
| ROC-AUC | Chance an active outscores a decoy; 0.5 is random |
| Enrichment factor (EF) | How many times more actives are in the top of the list than random picking would give |
| BEDROC | A score that rewards finding actives early in the list |
| Ligand efficiency (LE) | Binding strength per heavy atom; here computed from the docking score |
| Murcko scaffold | The ring-and-linker core of a molecule, with side chains removed |
| Tanimoto similarity | A 0–1 measure of how alike two molecules' fingerprints are |
| Consensus rank | A combined ranking from more than one scoring function |

---

## References

Every reference below was checked against the OpenAlex scholarly index on
2026-12-27, and each claim was checked against the paper's abstract. Years are
the journal-issue years.

- Abad-Zapatero C, Metz JT (2005). Ligand efficiency indices as guideposts for drug discovery. *Drug Discov Today* 10:464–469. https://doi.org/10.1016/S1359-6446(05)03386-6
- Bemis GW, Murcko MA (1996). The properties of known drugs. 1. Molecular frameworks. *J Med Chem* 39:2887–2893. https://doi.org/10.1021/jm9602928
- Bender BJ, Gahbauer S, Luttens A, et al. (2021). A practical guide to large-scale docking. *Nat Protoc* 16:4799–4832. https://doi.org/10.1038/s41596-021-00597-z
- Butina D (1999). Unsupervised data base clustering based on Daylight's fingerprint and Tanimoto similarity. *J Chem Inf Comput Sci* 39:747–750. https://doi.org/10.1021/ci9803381
- Buttenschoen M, Morris GM, Deane CM (2024). PoseBusters: AI-based docking methods fail to generate physically valid poses or generalise to novel sequences. *Chem Sci* 15:3130–3139. https://doi.org/10.1039/D3SC04185A
- Carta G, Knox AJS, Lloyd DG (2007). Unbiasing scoring functions: a new normalization and rescoring strategy. *J Chem Inf Model* 47:1564–1571. https://doi.org/10.1021/ci600471m
- Chaput L, Martinez-Sanz J, Saettel N, Mouawad L (2016). Benchmark of four popular virtual screening programs: construction of the active/decoy dataset remains a major determinant of measured performance. *J Cheminform* 8:56. https://doi.org/10.1186/s13321-016-0167-x
- Charifson PS, Corkery JJ, Murcko MA, Walters WP (1999). Consensus scoring: a method for obtaining improved hit rates from docking databases of three-dimensional structures into proteins. *J Med Chem* 42:5100–5109. https://doi.org/10.1021/jm990352k
- Eberhardt J, Santos-Martins D, Tillack AF, Forli S (2021). AutoDock Vina 1.2.0: new docking methods, expanded force field, and Python bindings. *J Chem Inf Model* 61:3891–3898. https://doi.org/10.1021/acs.jcim.1c00203
- Ericksen SS, Wu H, Zhang H, et al. (2017). Machine learning consensus scoring improves performance across targets in structure-based virtual screening. *J Chem Inf Model* 57:1579–1590. https://doi.org/10.1021/acs.jcim.7b00153
- Hopkins AL, Groom CR, Alex A (2004). Ligand efficiency: a useful metric for lead selection. *Drug Discov Today* 9:430–431. https://doi.org/10.1016/S1359-6446(04)03069-7
- Hopkins AL, Keserü GM, Leeson PD, Rees DC, Reynolds CH (2014). The role of ligand efficiency metrics in drug discovery. *Nat Rev Drug Discov* 13:105–121. https://doi.org/10.1038/nrd4163
- Houston DR, Walkinshaw MD (2013). Consensus docking: improving the reliability of docking in a virtual screening context. *J Chem Inf Model* 53:384–390. https://doi.org/10.1021/ci300399w
- Kenny PW (2019). The nature of ligand efficiency. *J Cheminform* 11:8. https://doi.org/10.1186/s13321-019-0330-2
- Kuntz ID, Chen K, Sharp KA, Kollman PA (1999). The maximal affinity of ligands. *Proc Natl Acad Sci USA* 96:9997–10002. https://doi.org/10.1073/pnas.96.18.9997
- Leeson PD, Springthorpe B (2007). The influence of drug-like concepts on decision-making in medicinal chemistry. *Nat Rev Drug Discov* 6:881–890. https://doi.org/10.1038/nrd2445
- Li Y, Han L, Liu Z, Wang R (2014). Comparative assessment of scoring functions on an updated benchmark: 2. Evaluation methods and general results. *J Chem Inf Model* 54:1717–1736. https://doi.org/10.1021/ci500081m
- Martin YC, Kofron JL, Traphagen LM (2002). Do structurally similar molecules have similar biological activity? *J Med Chem* 45:4350–4358. https://doi.org/10.1021/jm020155c
- McNutt AT, Francoeur P, Aggarwal R, et al. (2021). GNINA 1.0: molecular docking with deep learning. *J Cheminform* 13:43. https://doi.org/10.1186/s13321-021-00522-2
- Moesgaard L, Shoichet BK, Mailhot O (2026). Modeling the sensitivity of large-scale virtual screening to scoring function accuracy, artifacts, and library composition. *J Chem Inf Model* 66:8325–8335. https://doi.org/10.1021/acs.jcim.6c01066
- Mysinger MM, Carchia M, Irwin JJ, Shoichet BK (2012). Directory of useful decoys, enhanced (DUD-E): better ligands and decoys for better benchmarking. *J Med Chem* 55:6582–6594. https://doi.org/10.1021/jm300687e
- Palacio-Rodríguez K, Lans I, Cavasotto CN, Cossio P (2019). Exponential consensus ranking improves the outcome in docking and receptor ensemble docking. *Sci Rep* 9:5142. https://doi.org/10.1038/s41598-019-41594-3
- Pantsar T, Poso A (2018). Binding affinity via docking: fact and fiction. *Molecules* 23:1899. https://doi.org/10.3390/molecules23081899
- Quiroga R, Villarreal MA (2016). Vinardo: a scoring function based on AutoDock Vina improves scoring, docking, and virtual screening. *PLoS One* 11:e0155183. https://doi.org/10.1371/journal.pone.0155183
- Reynolds CH, Tounge BA, Bembenek SD (2008). Ligand binding efficiency: trends, physical basis, and implications. *J Med Chem* 51:2432–2438. https://doi.org/10.1021/jm701255b
- Röhrig UF, Goullieux M, Bugnon M, Zoete V (2023). Attracting Cavities 2.0: improving the flexibility and robustness for small-molecule docking. *J Chem Inf Model* 63:3925–3940. https://doi.org/10.1021/acs.jcim.3c00054
- Santos-Martins D, Forli S, Ramos MJ, Olson AJ (2014). AutoDock4Zn: an improved AutoDock force field for small-molecule docking to zinc metalloproteins. *J Chem Inf Model* 54:2371–2379. https://doi.org/10.1021/ci500209e
- Sieg J, Flachsenberg F, Rarey M (2019). In need of bias control: evaluating chemical data for machine learning in structure-based virtual screening. *J Chem Inf Model* 59:947–961. https://doi.org/10.1021/acs.jcim.8b00712
- Su M, Yang Q, Du Y, et al. (2019). Comparative assessment of scoring functions: the CASF-2016 update. *J Chem Inf Model* 59:895–913. https://doi.org/10.1021/acs.jcim.8b00545
- Tran-Nguyen VK, Jacquemard C, Rognan D (2020). LIT-PCBA: an unbiased data set for machine learning and virtual screening. *J Chem Inf Model* 60:4263–4273. https://doi.org/10.1021/acs.jcim.0c00155
- Trott O, Olson AJ (2010). AutoDock Vina: improving the speed and accuracy of docking with a new scoring function, efficient optimization, and multithreading. *J Comput Chem* 31:455–461. https://doi.org/10.1002/jcc.21334
- Truchon JF, Bayly CI (2007). Evaluating virtual screening methods: good and bad metrics for the "early recognition" problem. *J Chem Inf Model* 47:488–508. https://doi.org/10.1021/ci600426e
- Wang R, Wang S (2001). How does consensus scoring work for virtual library screening? An idealized computer experiment. *J Chem Inf Comput Sci* 41:1422–1426. https://doi.org/10.1021/ci010025x
- Wang Z, Sun H, Yao X, et al. (2016). Comprehensive evaluation of ten docking programs on a diverse set of protein–ligand complexes: the prediction accuracy of sampling power and scoring power. *Phys Chem Chem Phys* 18:12964–12975. https://doi.org/10.1039/C6CP01555G
- Warren GL, Andrews CW, Capelli AM, et al. (2006). A critical assessment of docking programs and scoring functions. *J Med Chem* 49:5912–5931. https://doi.org/10.1021/jm050362n
