# Compound registry

The rest of the app is run-shaped: results, manifests and reports are keyed on
`run_id`. A medicinal chemist is compound-shaped. The registry answers the
question that follows from that:

> Have we docked this compound before, against which targets, what did it
> score, and what did we decide about it?

It is an **index over results that already exist**. It never docks, re-scores
or changes anything in a run folder, and it can be rebuilt in full from run
artefacts at any time.

## Where the data lives

| What | Where | Tier |
| --- | --- | --- |
| Per-station compound registry | `workspaces/<station_id>/compound_registry.db` | every tier |
| Cross-station compound → project edge | `workspaces/_team.db`, table `compound_station_index` | Enterprise |

The registry is **its own SQLite file inside the station's own workspace**, not
a table in `_team.db`. `_team.db` only exists for Enterprise team workspaces,
and "have we docked this before?" has to work for an Academic user on their own
laptop. Deleting a Docking Station deletes its registry with it, as it should.

Both files are versioned with `PRAGMA user_version` and upgraded by numbered,
idempotent migrations in `src/docking_pro/db/workspace_db.py`. Read that
module's docstring before changing either schema.

### Tables (per station)

- `compounds` — full InChIKey (primary key), skeleton (first InChIKey block),
  canonical SMILES, the SMILES first seen, the normalisation applied, first and
  last seen timestamps, and a small property set (MW, logP, TPSA, HBD, HBA).
- `compound_runs` — one row per `(compound, run, target, ligand id)`: score,
  CNN affinity, pose path. Re-recording an observation updates that row, which
  is what makes the backfill idempotent.
- `decisions` — the triage log. **Append-only, enforced in SQL**: `BEFORE
  UPDATE` and `BEFORE DELETE` triggers abort, so "why did we drop this in
  March" stays answerable no matter what later code does. Correcting a decision
  means appending the correction.
- `registry_meta` — backfill checkpoints and other bookkeeping.

## Triage decisions

States: `untriaged`, `shortlisted`, `ordered`, `rejected`, each with a
free-text reason, an author and a timestamp. The author is always the
authenticated caller — never a field in the request body — because an
append-only log whose author can be spoofed is not an audit trail. The log
doubles as evidence for the Enterprise compliance pack.

Bulk actions are supported: select 20 compounds, apply one decision. A bulk
decision either lands for every compound in the selection or for none of them.

## Tiers

| Capability | Academic | Pro | Enterprise |
| --- | --- | --- | --- |
| "Already docked in this project?" at ligand upload | ✅ | ✅ | ✅ |
| Cross-run compound view, decisions, backfill, export | — | ✅ | ✅ |
| Cross-project "which project has this compound" | — | — | ✅ |
| Shortlist → ELN payload (Benchling / CDD / Dotmatics) | — | — | ✅ |

The upload-time check is deliberately **not** gated: it exists to stop someone
spending an hour of compute re-docking what this project already docked, and
charging for that would mean selling a tier that re-does its own work. The full
cross-run view is `Feature.COMPOUND_REGISTRY` (Pro+).

## Backfill

Day one usefulness: index the runs the project already has.

```bash
docker exec docking-pro python -m docking_pro.registry.backfill <station_id>
```

Or from the Compounds page: **Index existing runs**.

Resumable and idempotent. Each run's screening CSVs get a fingerprint stored in
`registry_meta`, so a second pass skips runs that have not changed and
re-indexes the ones that have. Even with the checkpoints thrown away the result
is identical, because observations are keyed and upserted — an interrupted
backfill is simply run again. Pass `--force` to re-read every run.

## Export and ELN

`GET /stations/{id}/compounds/export/csv` and `.../export/xlsx` write the
registry through the shared export primitives (the same filename builder,
spreadsheet-formula neutralisation and provenance metadata the results exports
use). The identity caveat below travels with the file — as a CSV comment header
and as its own Excel sheet.

A shortlist is pushed to an ELN with the **existing** hit-export payload
(`docking_pro.integrations.eln.payload.HitExportPayload`), so there is no second
serialiser for connectors to map. Because a shortlist is cross-run by nature, it
carries the marker run id `compound_registry_shortlist` and names the run each
best pose came from, rather than claiming a provenance it does not have.

## What a compound match means

An InChIKey match means **the same parent structure after the recorded
normalisation** — not the same assay-relevant species. Salts are reduced to the
largest organic fragment (the same path the docking pipeline uses), the
ionisation the counter-ion left behind is neutralised so a sodium salt and its
free acid are one compound, and protomer/tautomer differences that InChI
normalises away are collapsed on purpose so the question is answerable at all.
That is a convenience for triage, not a chemical identity claim.

Stereoisomers and protomers that InChI does distinguish are registered
separately and share a **skeleton** (the first InChIKey block), so the UI can
show "related, but not the same structure" without merging them.

See [SCIENTIFIC_LIMITATIONS.md](SCIENTIFIC_LIMITATIONS.md) for the full list.

## API

| Method | Path | Gate |
| --- | --- | --- |
| GET | `/compounds/meta` | workspace API |
| GET | `/stations/{id}/compounds?q=&limit=&offset=` | Pro+ |
| GET | `/stations/{id}/compounds/{inchikey}` | Pro+ |
| GET | `/stations/{id}/compounds/{inchikey}/decisions` | Pro+ |
| POST | `/stations/{id}/compounds/decisions` | Pro+ |
| POST | `/stations/{id}/compounds/seen-before` | every tier |
| POST | `/stations/{id}/compounds/backfill?force=` | Pro+ |
| GET | `/stations/{id}/compounds/export/{csv\|xlsx}` | Pro+ |
| POST | `/stations/{id}/compounds/shortlist/eln-payload` | Enterprise |

Search accepts a SMILES (normalised to an InChIKey before lookup), a full
InChIKey, a bare 14-character skeleton, or free text matched against ligand ids
and stored SMILES.
