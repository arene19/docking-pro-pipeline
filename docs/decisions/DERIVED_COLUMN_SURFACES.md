# Where a derived column is allowed to appear, and who decides

Date: 2026-12-27. Resolves defects D2, D3 and D8 of
`docs/reviews/VERIFICATION-2026-12-27.md`, which this record treats as one
defect with three faces.

## 0. The shape of the problem

A column's **existence** and the **set of surfaces it must reach** were declared
in separate hand-maintained lists:

| the list | where | what it decided |
|---|---|---|
| `DERIVED_COLUMNS` | `src/docking_pro/export/derived_columns.py` | the column exists and how it is computed |
| `EXPORT_COLUMNS` | `src/docking_pro/export/report_export.py` | it reaches CSV, Excel and the API payload |
| `_DERIVED_TABLE_COLUMNS` | `src/docking_pro/export/pdf_export.py` | it reaches the PDF as a value |
| `DERIVED_COLUMNS` (TS) | `web/src/derivedColumns.ts` | it reaches the React hit table |
| `LIMITATIONS_BULLETS` + `docs/SCIENTIFIC_LIMITATIONS.md` | two files | it is documented honestly |

Nothing failed when they drifted. The verification audit had to build its
column-by-surface matrix (section 5) **by hand**, which is the clearest
possible statement that no mechanism did it.

Two of the three defects are that drift:

- **D3** — four scaffold-diversity columns printed their caption in the PDF and
  never a value, because `_DERIVED_TABLE_COLUMNS` was a second list that the
  scaffold workstream never touched. #101 never edited `pdf_export.py` at all:
  NOT DONE, not BROKEN.
- **D2** — five consensus columns were promised by six customer-facing texts
  and reached no export surface at all.

**D8** is the same thing in documentation: the limitations "lockstep" compared
two hand-written lists, which catches divergence but cannot prevent it.

## 1. The mechanism: declare the surfaces on the column

`ColumnSurfaces` (`derived_columns.py`) is now a field of every
`DerivedColumn`. It names every surface explicitly:

```python
DerivedColumn(
    name=SCAFFOLD_COLUMN,
    surfaces=_exported_everywhere("diversity_table"),
    ...
)
```

Four properties make it hold:

1. **`False` is a declaration, not an omission.** Every surface is stated on
   every column, and `__post_init__` refuses a declaration that turns one off
   without a `withheld` reason. "Not on this surface" is therefore argued at the
   point of declaration, where the next reader meets it.
2. **The derived lists are generated.** `pdf_export` asks `columns_on_pdf()`
   for each table's body and holds no column names of its own; a conformance
   test asserts that no declared column name is spelled literally in that
   module, so the second list cannot come back.
3. **A column may declare no customer surface.** `DECLARED_ONLY_COLUMNS` holds
   declarations for columns the pipeline writes and the export deliberately
   omits — today the five consensus columns. They are **not** in
   `DERIVED_COLUMNS`, so `apply_derived_columns` never tries to compute them and
   `derived_column_names()` never splices them into `EXPORT_COLUMNS`.
4. **The conformance test checks a value, not a name.**
   `tests/test_column_surface_conformance.py` renders every artefact from a row
   of improbable sentinel values and looks for the sentinel. This is the whole
   point: D3 *was* a caption naming a column, and the pre-existing round-trip
   test asserted `column.name in pdf_text`, which the caption block satisfied.
   The new probe would still pass if every caption were deleted, and still fail
   if every value were.

It fails in both directions. A column present on a surface it never declared is
drift too — splicing `Consensus_Score` into `EXPORT_COLUMNS` turns the suite red
just as deleting `Tanimoto_To_Reference` from it does.

### What each probe does and does not prove

The CSV, Excel, API and PDF probes are handed a frame directly, so they prove a
value in that column reaches that artefact. That the customer's export is
*built* with the column in it is the `export_columns` check plus the
materialisation loop in `build_export_dataframe`. The two together are the
contract; neither alone is. Stated here so nobody reads a green
`<column>-csv` case as more than it is.

## 2. D2: retract now, promote if earned

`Consensus_Rank`, `Consensus_Engines`, `Rank_Disagreement`, `Consensus_Score`
and `Consensus_Method` stay out of `EXPORT_COLUMNS`. The six texts that said
otherwise now say where the columns are.

### The deciding fact

`report_export.py` materialises every declared column on every row:

```python
for column in export_columns:
    if column not in export_df.columns:
        export_df[column] = None
```

The only conditional mechanism is `_active_export_columns()`, which filters by
**tier**, not by what the run did. There is no run-based gate and nothing
anywhere drops an all-null column — grepped for, and the four exporters
(`export_csv_bytes`, `export_excel_bytes`, `_df_to_records`, `build_pdf_report`)
carry whatever the frame holds.

Consensus requires Vinardo, which ships **off by default**. So splicing these
in would put five permanently-empty columns in front of nearly every customer.

### The supporting facts

- Consensus measured **no better than Vina alone** on the one target this app
  has probed (`docs/VALIDATION.md`: AUC 1.000 Vina, 1.000 consensus, ρ 0.956).
  Its screening power is not yet measured at all.
- Promoting a column later is additive. Removing a shipped one is breaking.

### What would earn them a surface

Any one of:

- a measured screening-power result for consensus on `pdb_ccd_screen_v1` that
  beats Vina alone, which would make the columns worth a customer's attention;
- a run-based (not tier-based) export gate, so a column can be present only for
  the runs that produced it — at which point the empty-column objection is gone
  and the five can be promoted with no cost to anyone else.

The second is the more general fix and is the one to prefer. Until one of them
lands, the columns are reachable where they are produced: the run's
`results/docked_poses/<target>/<target>_screening_results.csv` and the Python
API (`docking_pro.pipeline.consensus`).

**The computation is untouched.** Nothing here removes a column, a value or a
test; D2 was a claim defect, and what was fixed is the claim.

### Why six places, not four

The brief for this work named four claim sites. Grepping the repository for the
column names found two more that presented them as reported:
`docs/SCIENTIFIC_LIMITATIONS.md:27` and `README.md:92`. Both are corrected here.
Finding more sites does not change the decision — it is more pressure to tell
the truth about where the columns are, not evidence that they should be
exported — but leaving two known-false claims standing while correcting four
was not an option worth taking.

So the rule is no longer a list of claim sites at all. The conformance test
greps for **every** file that names a column declared as reaching no customer
surface, and fails unless that file also carries
`limitations.WITHHELD_COLUMN_SCOPE_MARKER`. Writing `Rank_Disagreement` into a
seventh document turns the suite red.

## 3. D3: the PDF now prints what it defines

Two tables, both built from the declarations:

- a **per-pose verdict** table inside the existing "Pose physical validity"
  section — Pose OK / Pose fails / Strain;
- a new **"Scaffold diversity"** section — Scaffold / Cluster / Cl. size /
  Tc ref.

The diversity columns were already in `EXPORT_COLUMNS` and valued in CSV and
Excel, and `annotate_diversity` (`derived_columns.py`) is ungated and documented
as never raising. `Feature.DIVERSITY_EXPORT` gates the cluster-aware export
*mode* that re-orders rows, not the columns, so the values are on every row at
every tier and the PDF was simply the one surface that defined a column and then
showed nothing.

### It was six columns, not four

Measured on main at `cddf650`, with a frame carrying a sentinel value for each
of the twelve registry columns and the rendered PDF's text extracted:

```
Pose_Validity_Failures           value=NO
Pose_Strain_kcal_mol             value=NO
Murcko_Scaffold                  value=NO
Scaffold_Cluster_ID              value=NO
Cluster_Size                     value=NO
Tanimoto_To_Reference            value=NO
```

The audit's section-5 matrix records `Pose_Validity_Failures` and
`Pose_Strain_kcal_mol` as "✓ (own section)". `grep -n POSE_STRAIN
src/docking_pro/export/pdf_export.py` on `cddf650` returns nothing, and the
section prints a count, the marker and `failure_labels(...)` — never the cell
values. Both are fixed here along with the four.

A first probe reported the opposite for `Pose_Valid` and `Scaffold_Cluster_ID`,
because sentinels of `False`, `7` and `3` match text anywhere in a 14 000-character
PDF — including, for `Pose_Valid`, the word "False" in its own caption. That is
why the committed test uses sentinels improbable enough to mean something.

## 4. D8: the lockstep is generated

Every declared column must be **named** in `LIMITATIONS_BULLETS` and in
`docs/SCIENTIFIC_LIMITATIONS.md`. Generated from the declarations, so adding a
registry entry fails the suite until both texts cover it.

Verbatim bullet-for-paragraph matching was never the contract — the document is
prose with markdown emphasis, and the audit measured 21 of 21 bullets with no
verbatim counterpart, which is the format and not a sync failure. What is now
mechanical is that a column cannot go **unmentioned**; whether what is said
about it is true remains a human judgement, and no test will change that.

The pre-existing `test_limitations_bullets_cover_the_size_bias` is untouched and
still passes. `tests/test_pose_validity_docs.py` likewise: the generated check
is in addition to both, not in place of them.

## 5. Recorded, not fixed

`CNN_AFFINITY_COLUMN = "CNN_Affinity_kcal_mol"` (`derived_columns.py`) and
`GNINA_Ranking_Score_kcal_mol` (`EXPORT_COLUMNS`) both name a predicted pK as
kcal/mol. It is the same contradiction PR #108 fixed in the Streamlit header
(D5), except these two are in the **exported schema**. Renaming either is a
schema change across eleven sites including the `web/src` TypeScript mirror, so
it is a defect of its own and not this PR's.

`ColumnSurfaces` has no field for it. A `unit_note` was drafted and removed:
neither column is a registry entry, so the field would have had no live user,
and a declaration format with a field nothing fills is one more thing that can
drift. The contradiction is recorded in a comment at `CNN_AFFINITY_COLUMN` and
here.

## 6. What this does and does not license

Licensed: adding a derived column by declaring it once, and trusting that the
suite will say which surfaces it has not yet reached.

Not licensed: reading a green conformance run as a statement that a column's
*values* are right. Every probe here uses a written-in sentinel, so this file
tests delivery and nothing else. Whether the arithmetic is right is
`tests/test_derived_columns.py`; whether a pose verdict is right is
`tests/test_pose_validity.py`, which needs the PoseBusters image to run at all.
