#!/usr/bin/env python
"""Build the actives/decoys screening-power benchmark set from public PDB data.

Why this exists
---------------
A screening-power number is only worth publishing if the reader can see where
every active and every decoy came from and can rebuild the set themselves.
This script is that provenance: it queries RCSB, applies the documented
filters, and writes the set file that
``src/docking_pro/validation/screening_power.py`` consumes.

Licence
-------
Everything this script fetches is from the RCSB PDB / wwPDB, released into the
public domain under **CC0 1.0 Universal**. Nothing with an unclear or
restrictive licence is vendored. DUD-E and LIT-PCBA are *not* downloaded here:
their redistribution terms are not stated, so ``--from-dude`` ingests a copy
the user downloaded themselves and never ships one.

Definitions used here, and their limits
---------------------------------------
* **Active** = a drug-like chemical component observed co-crystallised with
  the target protein in at least one PDB entry. That is "demonstrated binder",
  not "potency below a threshold" — there is no affinity cut-off, and the set
  is biased towards ligands that crystallise.
* **Decoy** = a drug-like chemical component that has never been observed with
  the target, nor with *any* protein sharing the target's top-level EC class,
  and that is topologically dissimilar to every active. It is a **presumed**
  non-binder, not a measured one. False negatives in that assumption depress
  the measured enrichment, so the published number is conservative.

Usage
-----
    python scripts/build_screening_set.py --out <set.json>
    python scripts/build_screening_set.py --from-dude /path/to/dude/cdk2 --target cdk2 --out <set.json>
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

SEARCH_URL = "https://search.rcsb.org/rcsbsearch/v2/query"
GRAPHQL_URL = "https://data.rcsb.org/graphql"

#: Components that appear in thousands of structures because they are
#: crystallisation additives, cryoprotectants, detergents or buffer
#: components, not ligands anyone screened for. Excluded from both sides.
CRYSTALLISATION_ADDITIVES = frozenset(
    {
        "GOL", "EDO", "PEG", "PG4", "PGE", "P6G", "1PE", "2PE", "XPE", "7PE",
        "MPD", "MRD", "DMS", "TRS", "EPE", "MES", "BTB", "ACT", "ACY", "FMT",
        "SO4", "PO4", "CIT", "FLC", "TLA", "MLA", "MLI", "SIN", "AKR",
        "IPA", "EOH", "MOH", "ACN", "BME", "DTT", "DTU", "TCE", "GSH",
        "LDA", "LMT", "OCT", "C8E", "BOG", "SDS", "TRT", "BNG", "HTG",
        "NAG", "NDG", "BMA", "MAN", "GAL", "GLC", "FUC", "XYS", "SIA",
        "HEM", "HEC", "CLA", "BCL", "SF4", "FES", "F3S", "NFS",
        "UNL", "UNX", "UNK", "DMF", "IMD", "AZI", "CYN", "NO3", "SCN",
        "URE", "GLY", "BEN", "PYR", "OXL", "MAE", "TAR",
    }
)

#: Cofactors that bind far too many proteins to serve as either a meaningful
#: active (they are not what a screen is looking for) or a decoy (they bind
#: nearly everything with a Rossmann fold).
UBIQUITOUS_COFACTORS = frozenset(
    {
        "ATP", "ADP", "AMP", "ANP", "ACP", "AGS", "APC", "ADX",
        "GTP", "GDP", "GMP", "GNP", "GSP",
        "NAD", "NAI", "NAP", "NDP", "NAX",
        "FAD", "FMN", "FDA", "SAM", "SAH", "COA", "ACO", "TPP",
        "UDP", "UTP", "UMP", "CTP", "CDP", "CMP", "TTP", "TDP", "TMP",
        "PLP", "BTN", "B12", "MTA", "APR",
    }
)

#: Organic-only: a "drug-like" decoy or active must be made of these.
ALLOWED_ELEMENTS = frozenset({"C", "N", "O", "S", "P", "F", "Cl", "Br", "I", "H"})

# ---------------------------------------------------------------- targets


@dataclass
class TargetSpec:
    """One benchmark target: what the protein is and how to prepare it."""

    key: str
    label: str
    uniprot: str
    #: EC lineage prefix whose ligands are excluded from this target's decoy
    #: pool, so a decoy is never a known binder of a same-class enzyme.
    ec_exclude: str
    #: Receptor PDB entry and the co-crystal ligand that defines the box.
    #: Pinned, not auto-selected, so a published number always used the same
    #: structure; ``--propose-receptors`` prints the candidates these came from.
    pdb_id: str
    native_ligand_resname: str
    resolution_angstrom: float
    #: Per-target receptor preparation overrides, merged over the app defaults.
    prep_overrides: dict[str, Any] = field(default_factory=dict)
    notes: str = ""


TARGETS: list[TargetSpec] = [
    TargetSpec(
        key="cdk2",
        label="Cyclin-dependent kinase 2 (human)",
        uniprot="P24941",
        ec_exclude="2.7.11",
        pdb_id="6GUK",
        native_ligand_resname="FC8",
        resolution_angstrom=1.30,
        notes=(
            "ATP site of a serine/threonine kinase - the most-screened target class "
            "there is. 6GUK is a 1.30 A single-chain structure whose only drug-like "
            "heteroatom residue is the inhibitor CGP74514A (FC8). Decoys exclude "
            "every ligand ever seen with an EC 2.7.11 kinase, so a decoy here is not "
            "a kinase inhibitor borrowed from another kinase."
        ),
    ),
    TargetSpec(
        key="thrombin",
        label="Thrombin, alpha chain (human)",
        uniprot="P00734",
        ec_exclude="3.4.21",
        pdb_id="1OYT",
        native_ligand_resname="FSN",
        resolution_angstrom=1.67,
        notes=(
            "Serine protease with a deep, strongly charged S1 pocket. Decoys exclude "
            "every ligand seen with an EC 3.4.21 serine endopeptidase. This receptor "
            "is also in the redocking set (casf2013_core_subset20), so its docking "
            "power on this exact structure is already published."
        ),
    ),
    TargetSpec(
        key="ca2",
        label="Carbonic anhydrase II (human)",
        uniprot="P00918",
        ec_exclude="4.2.1",
        pdb_id="1G52",
        native_ligand_resname="F2B",
        resolution_angstrom=1.80,
        prep_overrides={"prep_ions": "keep"},
        notes=(
            "Zinc metalloenzyme: almost every active coordinates the catalytic Zn2+, "
            "so this target is prepared with ions KEPT. Running it with the app's "
            "default ions=remove measures a receptor the crystal does not support; "
            "both are reported. 1G52 also carries a crystallographic Hg(II) adduct "
            "away from the active site, which ions=keep retains."
        ),
    ),
]

# ---------------------------------------------------------------- http


def _get_json(url: str, *, timeout: int = 120, attempts: int = 4) -> dict[str, Any]:
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(url, timeout=timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as exc:
            if exc.code == 204:  # RCSB returns 204 for "no hits"
                return {}
            last = exc
        except Exception as exc:  # noqa: BLE001 - network flake, retry
            last = exc
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"GET failed after {attempts} attempts: {url[:120]}... ({last})")


def _post_graphql(query: str, *, timeout: int = 120, attempts: int = 4) -> dict[str, Any]:
    payload = json.dumps({"query": query}).encode("utf-8")
    last: Exception | None = None
    for attempt in range(attempts):
        try:
            request = urllib.request.Request(
                GRAPHQL_URL, data=payload, headers={"Content-Type": "application/json"}
            )
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.load(response)
        except Exception as exc:  # noqa: BLE001 - network flake, retry
            last = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"GraphQL failed after {attempts} attempts ({last})")


def _search_all(query: dict[str, Any], return_type: str, *, page: int = 10000) -> list[str]:
    """Run an RCSB search and page through every identifier it returns."""
    results: list[str] = []
    start = 0
    while True:
        body = {
            "query": query,
            "return_type": return_type,
            "request_options": {
                "paginate": {"start": start, "rows": page},
                "results_verbosity": "compact",
            },
        }
        url = SEARCH_URL + "?json=" + urllib.parse.quote(json.dumps(body))
        payload = _get_json(url)
        chunk = payload.get("result_set") or []
        results.extend(str(item) for item in chunk)
        total = int(payload.get("total_count") or 0)
        start += page
        if start >= total or not chunk:
            break
    return results


def _text_term(attribute: str, operator: str, value: Any) -> dict[str, Any]:
    return {
        "type": "terminal",
        "service": "text",
        "parameters": {"attribute": attribute, "operator": operator, "value": value},
    }


def _chem_term(attribute: str, operator: str, value: Any) -> dict[str, Any]:
    return {
        "type": "terminal",
        "service": "text_chem",
        "parameters": {"attribute": attribute, "operator": operator, "value": value},
    }


def nonpolymer_entities_for_uniprot(accession: str) -> list[str]:
    return _search_all(
        _text_term(
            "rcsb_polymer_entity_container_identifiers.reference_sequence_identifiers"
            ".database_accession",
            "exact_match",
            accession,
        ),
        "non_polymer_entity",
    )


def nonpolymer_entities_for_ec(ec_prefix: str) -> list[str]:
    return _search_all(
        _text_term("rcsb_polymer_entity.rcsb_ec_lineage.id", "exact_match", ec_prefix),
        "non_polymer_entity",
    )


def ccd_pool_ids(mw_from: float, mw_to: float) -> list[str]:
    query = {
        "type": "group",
        "logical_operator": "and",
        "nodes": [
            _chem_term("chem_comp.formula_weight", "range", {"from": mw_from, "to": mw_to}),
            _chem_term("chem_comp.type", "exact_match", "non-polymer"),
        ],
    }
    return _search_all(query, "mol_definition")


def comp_ids_of_entities(entity_ids: Iterable[str], *, batch: int = 250) -> set[str]:
    """Map ``<entry>_<entity>`` ids to their chemical component ids."""
    ids = sorted(set(entity_ids))
    found: set[str] = set()
    for index in range(0, len(ids), batch):
        chunk = ids[index : index + batch]
        query = (
            "{ nonpolymer_entities(entity_ids: %s) { nonpolymer_comp { chem_comp { id } } } }"
            % json.dumps(chunk)
        )
        payload = _post_graphql(query)
        for entity in (payload.get("data") or {}).get("nonpolymer_entities") or []:
            if not entity:
                continue
            comp = ((entity.get("nonpolymer_comp") or {}).get("chem_comp") or {}).get("id")
            if comp:
                found.add(str(comp).upper())
    return found


#: Component records already fetched in this process. The three targets'
#: decoy pools overlap almost completely, so without this the script spends
#: most of its wall clock asking RCSB the same questions three times.
_RECORD_CACHE: dict[str, dict[str, Any]] = {}


def chem_comp_records(comp_ids: Iterable[str], *, batch: int = 200) -> dict[str, dict[str, Any]]:
    """Fetch id, name, formula weight and stereo SMILES for CCD components."""
    wanted = sorted(set(str(c).upper() for c in comp_ids))
    out = {c: _RECORD_CACHE[c] for c in wanted if c in _RECORD_CACHE}
    ids = [c for c in wanted if c not in _RECORD_CACHE]
    for index in range(0, len(ids), batch):
        chunk = ids[index : index + batch]
        query = (
            "{ chem_comps(comp_ids: %s) { chem_comp { id name formula_weight type } "
            "rcsb_chem_comp_descriptor { SMILES_stereo } } }" % json.dumps(chunk)
        )
        payload = _post_graphql(query)
        for record in (payload.get("data") or {}).get("chem_comps") or []:
            if not record:
                continue
            comp = record.get("chem_comp") or {}
            comp_id = str(comp.get("id") or "").upper()
            smiles = (record.get("rcsb_chem_comp_descriptor") or {}).get("SMILES_stereo")
            if not comp_id or not smiles:
                continue
            record_out = {
                "comp_id": comp_id,
                "name": str(comp.get("name") or ""),
                "formula_weight": comp.get("formula_weight"),
                "type": str(comp.get("type") or ""),
                "smiles": str(smiles),
            }
            _RECORD_CACHE[comp_id] = record_out
            out[comp_id] = record_out
    return out


# ---------------------------------------------------------------- chemistry


_DESCRIPTOR_CACHE: dict[str, dict[str, Any] | None] = {}


def _descriptors(smiles: str) -> dict[str, Any] | None:
    """RDKit properties used for matching, or None when SMILES will not parse."""
    if smiles in _DESCRIPTOR_CACHE:
        return _DESCRIPTOR_CACHE[smiles]
    from rdkit import Chem, RDLogger
    from rdkit.Chem import Crippen, Descriptors, rdMolDescriptors

    RDLogger.DisableLog("rdApp.*")
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        _DESCRIPTOR_CACHE[smiles] = None
        return None
    elements = {atom.GetSymbol() for atom in mol.GetAtoms()}
    if not elements <= ALLOWED_ELEMENTS:
        _DESCRIPTOR_CACHE[smiles] = None
        return None
    computed = {
        "mw": float(Descriptors.MolWt(mol)),
        "logp": float(Crippen.MolLogP(mol)),
        "rotb": int(rdMolDescriptors.CalcNumRotatableBonds(mol)),
        "hbd": int(rdMolDescriptors.CalcNumHBD(mol)),
        "hba": int(rdMolDescriptors.CalcNumHBA(mol)),
        "charge": int(Chem.GetFormalCharge(mol)),
        "heavy_atoms": int(mol.GetNumHeavyAtoms()),
        "rings": int(rdMolDescriptors.CalcNumRings(mol)),
        "canonical_smiles": Chem.MolToSmiles(mol),
        "inchikey": Chem.MolToInchiKey(mol),
    }
    _DESCRIPTOR_CACHE[smiles] = computed
    return computed


_FINGERPRINT_CACHE: dict[str, Any] = {}


def _fingerprint(smiles: str):
    """ECFP4 (Morgan radius 2, 2048 bits) — the similarity basis for decoys."""
    if smiles in _FINGERPRINT_CACHE:
        return _FINGERPRINT_CACHE[smiles]
    from rdkit import Chem
    from rdkit.Chem import rdFingerprintGenerator

    mol = Chem.MolFromSmiles(smiles)
    fingerprint = None
    if mol is not None:
        generator = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048)
        fingerprint = generator.GetFingerprint(mol)
    _FINGERPRINT_CACHE[smiles] = fingerprint
    return fingerprint


def _drug_like(descriptors: dict[str, Any], *, min_heavy: int, max_heavy: int) -> bool:
    return (
        min_heavy <= descriptors["heavy_atoms"] <= max_heavy
        and descriptors["rings"] >= 1
        and abs(descriptors["charge"]) <= 2
    )


# ---------------------------------------------------------------- matching

#: Property-matching windows. Deliberately tighter than DUD-E's on charge
#: (exact, not binned): a charged active next to neutral decoys is the single
#: easiest way to inflate an enrichment number with Vina's scoring function.
MATCH_TOLERANCES = {
    "mw": 25.0,
    "logp": 1.0,
    "rotb": 2,
    "hbd": 1,
    "hba": 2,
}

#: An ECFP4 Tanimoto at or above this to ANY active disqualifies a decoy.
MAX_DECOY_TANIMOTO = 0.35


def _matches(active: dict[str, Any], candidate: dict[str, Any]) -> bool:
    return (
        abs(active["mw"] - candidate["mw"]) <= MATCH_TOLERANCES["mw"]
        and abs(active["logp"] - candidate["logp"]) <= MATCH_TOLERANCES["logp"]
        and abs(active["rotb"] - candidate["rotb"]) <= MATCH_TOLERANCES["rotb"]
        and abs(active["hbd"] - candidate["hbd"]) <= MATCH_TOLERANCES["hbd"]
        and abs(active["hba"] - candidate["hba"]) <= MATCH_TOLERANCES["hba"]
        and active["charge"] == candidate["charge"]
    )


def _stable_order(comp_ids: Iterable[str]) -> list[str]:
    """Deterministic, composition-independent shuffle of component ids.

    Sorting alphabetically would bias a truncated pool towards whichever block
    of CCD codes was assigned first. Sorting by a hash of the id spreads the
    pool across the dictionary and gives the same order on every machine.
    """
    return sorted(
        comp_ids, key=lambda c: hashlib.sha256(str(c).encode("utf-8")).hexdigest()
    )


def pick_diverse_actives(
    records: dict[str, dict[str, Any]], *, limit: int, similarity_cutoff: float
) -> list[str]:
    """Greedy diversity pick: no two actives above ``similarity_cutoff``.

    Forty analogues of one chemotype would make a screen look better than it
    is — one good pose generalises to all forty. Picking one per cluster keeps
    the actives independent, which is what an enrichment number assumes.

    Candidates are visited in :func:`_stable_order`, not alphabetically: CCD
    codes are issued in blocks, so an alphabetical walk would fill the quota
    from whichever era of the dictionary sorts first.
    """
    from rdkit import DataStructs

    chosen: list[str] = []
    chosen_fps: list[Any] = []
    for comp_id in _stable_order(records):
        fingerprint = records[comp_id].get("fingerprint")
        if fingerprint is None:
            continue
        if any(
            DataStructs.TanimotoSimilarity(fingerprint, other) >= similarity_cutoff
            for other in chosen_fps
        ):
            continue
        chosen.append(comp_id)
        chosen_fps.append(fingerprint)
        if len(chosen) >= limit:
            break
    return chosen


def select_decoys(
    actives: list[dict[str, Any]],
    pool: list[dict[str, Any]],
    *,
    per_active: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Property-matched, topologically dissimilar decoys, ``per_active`` each.

    Deterministic: candidates are ranked by their maximum similarity to any
    active (least similar first), then by component id.
    """
    from rdkit import DataStructs

    active_fps = [a["fingerprint"] for a in actives]
    annotated: list[dict[str, Any]] = []
    for candidate in pool:
        fingerprint = candidate.get("fingerprint")
        if fingerprint is None:
            continue
        similarities = DataStructs.BulkTanimotoSimilarity(fingerprint, active_fps)
        max_similarity = max(similarities) if similarities else 0.0
        if max_similarity >= MAX_DECOY_TANIMOTO:
            continue
        candidate = dict(candidate)
        candidate["max_tanimoto_to_actives"] = round(float(max_similarity), 4)
        annotated.append(candidate)

    annotated.sort(key=lambda c: (c["max_tanimoto_to_actives"], c["comp_id"]))

    used: set[str] = set()
    decoys: list[dict[str, Any]] = []
    shortfalls: dict[str, int] = {}
    for active in actives:
        taken = 0
        for candidate in annotated:
            if taken >= per_active:
                break
            if candidate["comp_id"] in used:
                continue
            if not _matches(active, candidate):
                continue
            used.add(candidate["comp_id"])
            entry = dict(candidate)
            entry["matched_active"] = active["comp_id"]
            decoys.append(entry)
            taken += 1
        if taken < per_active:
            shortfalls[active["comp_id"]] = per_active - taken

    stats = {
        "pool_after_similarity_filter": len(annotated),
        "decoys_per_active_requested": per_active,
        "actives_short_of_quota": shortfalls,
        "n_decoys": len(decoys),
    }
    return decoys, stats


# ---------------------------------------------------------------- build


def build_target(
    spec: TargetSpec,
    *,
    max_actives: int,
    decoys_per_active: int,
    active_similarity_cutoff: float,
    pool_limit: int,
    min_heavy: int,
    max_heavy: int,
    say,
) -> dict[str, Any]:
    say(f"[{spec.key}] non-polymer entities for {spec.uniprot}")
    entity_ids = nonpolymer_entities_for_uniprot(spec.uniprot)
    target_comp_ids = comp_ids_of_entities(entity_ids)
    say(f"[{spec.key}]   {len(entity_ids)} entities → {len(target_comp_ids)} components")

    say(f"[{spec.key}] components ever seen with EC {spec.ec_exclude}* (decoy exclusion)")
    ec_comp_ids = comp_ids_of_entities(nonpolymer_entities_for_ec(spec.ec_exclude))
    say(f"[{spec.key}]   {len(ec_comp_ids)} components excluded by EC class")

    banned = CRYSTALLISATION_ADDITIVES | UBIQUITOUS_COFACTORS
    candidate_actives = sorted(target_comp_ids - banned)
    say(f"[{spec.key}] fetching {len(candidate_actives)} candidate-active records")
    records = chem_comp_records(candidate_actives)

    actives_by_id: dict[str, dict[str, Any]] = {}
    seen_inchikeys: set[str] = set()
    for comp_id, record in records.items():
        descriptors = _descriptors(record["smiles"])
        if descriptors is None or not _drug_like(
            descriptors, min_heavy=min_heavy, max_heavy=max_heavy
        ):
            continue
        skeleton = descriptors["inchikey"].split("-")[0]
        if skeleton in seen_inchikeys:
            continue
        seen_inchikeys.add(skeleton)
        entry = {**record, **descriptors, "fingerprint": _fingerprint(record["smiles"])}
        if entry["fingerprint"] is None:
            continue
        actives_by_id[comp_id] = entry
    say(f"[{spec.key}]   {len(actives_by_id)} drug-like, de-duplicated candidate actives")

    chosen_ids = pick_diverse_actives(
        actives_by_id, limit=max_actives, similarity_cutoff=active_similarity_cutoff
    )
    actives = [actives_by_id[c] for c in chosen_ids]
    say(f"[{spec.key}]   {len(actives)} actives after diversity pick")
    if not actives:
        raise RuntimeError(f"No usable actives for {spec.key}")

    mws = [a["mw"] for a in actives]
    mw_from = max(100.0, min(mws) - MATCH_TOLERANCES["mw"] - 10.0)
    mw_to = max(mws) + MATCH_TOLERANCES["mw"] + 10.0
    say(f"[{spec.key}] decoy pool: CCD non-polymer components MW {mw_from:.0f}-{mw_to:.0f}")
    pool_ids = set(ccd_pool_ids(mw_from, mw_to))
    pool_ids -= target_comp_ids
    pool_ids -= ec_comp_ids
    pool_ids -= banned
    ordered_pool = _stable_order(pool_ids)[:pool_limit]
    say(f"[{spec.key}]   {len(pool_ids)} eligible, fetching {len(ordered_pool)}")
    pool_records = chem_comp_records(ordered_pool)

    pool: list[dict[str, Any]] = []
    pool_inchikeys = {a["inchikey"].split("-")[0] for a in actives}
    for comp_id, record in pool_records.items():
        descriptors = _descriptors(record["smiles"])
        if descriptors is None or not _drug_like(
            descriptors, min_heavy=min_heavy, max_heavy=max_heavy
        ):
            continue
        skeleton = descriptors["inchikey"].split("-")[0]
        if skeleton in pool_inchikeys:
            continue
        pool_inchikeys.add(skeleton)
        entry = {**record, **descriptors, "fingerprint": _fingerprint(record["smiles"])}
        if entry["fingerprint"] is None:
            continue
        pool.append(entry)
    say(f"[{spec.key}]   {len(pool)} drug-like decoy candidates")

    decoys, stats = select_decoys(actives, pool, per_active=decoys_per_active)
    say(f"[{spec.key}]   {len(decoys)} decoys selected ({stats['actives_short_of_quota'] or 'full quota'})")

    def _compound(entry: dict[str, Any], label: int) -> dict[str, Any]:
        payload = {
            "compound_id": f"{spec.key}_{'A' if label else 'D'}_{entry['comp_id']}",
            "ccd_id": entry["comp_id"],
            "label": label,
            "smiles": entry["canonical_smiles"],
            "name": entry["name"][:120],
            "mw": round(entry["mw"], 2),
            "logp": round(entry["logp"], 2),
            "rotatable_bonds": entry["rotb"],
            "hbd": entry["hbd"],
            "hba": entry["hba"],
            "formal_charge": entry["charge"],
            "heavy_atoms": entry["heavy_atoms"],
        }
        if label == 0:
            payload["matched_active"] = entry["matched_active"]
            payload["max_tanimoto_to_actives"] = entry["max_tanimoto_to_actives"]
        return payload

    compounds = [_compound(a, 1) for a in actives] + [_compound(d, 0) for d in decoys]

    return {
        "key": spec.key,
        "label": spec.label,
        "uniprot": spec.uniprot,
        "pdb_id": spec.pdb_id,
        "native_ligand_resname": spec.native_ligand_resname,
        "resolution_angstrom": spec.resolution_angstrom,
        "prep_overrides": dict(spec.prep_overrides),
        "notes": spec.notes,
        "decoy_exclusion": {
            "ec_lineage_prefix": spec.ec_exclude,
            "n_components_excluded_by_ec": len(ec_comp_ids),
            "n_components_excluded_as_target_ligands": len(target_comp_ids),
        },
        "selection_stats": {
            "n_candidate_actives": len(actives_by_id),
            "active_similarity_cutoff": active_similarity_cutoff,
            **stats,
        },
        "n_actives": len(actives),
        "n_decoys": len(decoys),
        "compounds": compounds,
    }


def _dude_target(directory: Path, key: str, spec: TargetSpec | None) -> dict[str, Any]:
    """Ingest a DUD-E target the user downloaded themselves (never shipped)."""
    actives_file = next(
        (p for p in (directory / "actives_final.ism", directory / "actives_final.smi") if p.is_file()),
        None,
    )
    decoys_file = next(
        (p for p in (directory / "decoys_final.ism", directory / "decoys_final.smi") if p.is_file()),
        None,
    )
    if actives_file is None or decoys_file is None:
        raise FileNotFoundError(
            f"{directory} does not look like a DUD-E target directory "
            "(expected actives_final.ism and decoys_final.ism)"
        )

    def _read(path: Path, label: int) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            parts = line.split()
            if len(parts) < 2:
                continue
            smiles = parts[0]
            identifier = parts[-1]
            descriptors = _descriptors(smiles)
            if descriptors is None:
                continue
            rows.append(
                {
                    "compound_id": f"{key}_{'A' if label else 'D'}_{identifier}",
                    "label": label,
                    "smiles": descriptors["canonical_smiles"],
                    "mw": round(descriptors["mw"], 2),
                    "logp": round(descriptors["logp"], 2),
                    "rotatable_bonds": descriptors["rotb"],
                    "hbd": descriptors["hbd"],
                    "hba": descriptors["hba"],
                    "formal_charge": descriptors["charge"],
                    "heavy_atoms": descriptors["heavy_atoms"],
                }
            )
        return rows

    compounds = _read(actives_file, 1) + _read(decoys_file, 0)
    return {
        "key": key,
        "label": f"DUD-E target {key}",
        "uniprot": spec.uniprot if spec else "",
        "pdb_id": spec.pdb_id if spec else "",
        "native_ligand_resname": spec.native_ligand_resname if spec else "",
        "prep_overrides": dict(spec.prep_overrides) if spec else {},
        "notes": (
            "Ingested from a local DUD-E download. DUD-E data is NOT redistributed "
            "with Arene Docking; this target's compounds live only in the operator's "
            "own copy of the set file."
        ),
        "n_actives": sum(1 for c in compounds if c["label"] == 1),
        "n_decoys": sum(1 for c in compounds if c["label"] == 0),
        "compounds": compounds,
    }


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--out",
        default=str(
            REPO_ROOT
            / "src/docking_pro/validation/benchmark_sets/pdb_ccd_screen_v1.json"
        ),
        help="Set file to write",
    )
    parser.add_argument("--name", default="pdb_ccd_screen_v1", help="Set name")
    parser.add_argument("--targets", default="", help="Comma-separated target keys (default: all)")
    parser.add_argument("--max-actives", type=int, default=20, help="Actives per target")
    parser.add_argument("--decoys-per-active", type=int, default=12, help="Decoys per active")
    parser.add_argument(
        "--active-similarity-cutoff",
        type=float,
        default=0.6,
        help="Two actives may not exceed this ECFP4 Tanimoto",
    )
    parser.add_argument("--pool-limit", type=int, default=20000, help="Decoy candidates to fetch")
    parser.add_argument("--min-heavy-atoms", type=int, default=14)
    parser.add_argument("--max-heavy-atoms", type=int, default=45)
    parser.add_argument("--from-dude", default=None, help="Ingest a local DUD-E target directory")
    parser.add_argument("--target", default=None, help="Target key for --from-dude")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)

    def say(message: str) -> None:
        print(message, flush=True)

    specs = {spec.key: spec for spec in TARGETS}
    if args.from_dude:
        key = args.target or Path(args.from_dude).name
        targets = [_dude_target(Path(args.from_dude), key, specs.get(key))]
        provenance = "DUD-E (local download; not redistributed)"
    else:
        wanted = [k.strip() for k in args.targets.split(",") if k.strip()] or list(specs)
        unknown = [k for k in wanted if k not in specs]
        if unknown:
            raise SystemExit(f"Unknown target(s): {', '.join(unknown)}")
        targets = [
            build_target(
                specs[key],
                max_actives=args.max_actives,
                decoys_per_active=args.decoys_per_active,
                active_similarity_cutoff=args.active_similarity_cutoff,
                pool_limit=args.pool_limit,
                min_heavy=args.min_heavy_atoms,
                max_heavy=args.max_heavy_atoms,
                say=say,
            )
            for key in wanted
        ]
        provenance = "RCSB PDB / wwPDB Chemical Component Dictionary (CC0 1.0 Universal)"

    payload = {
        "schema_version": 1,
        "name": args.name,
        "built_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": provenance,
        "source_url": "https://www.rcsb.org/",
        "licence": (
            "CC0 1.0 Universal (public domain dedication). wwPDB released all PDB "
            "data, the Chemical Component Dictionary included, under CC0 in 2023: "
            "https://www.wwpdb.org/about/usage-policies"
        ),
        "citation": (
            "Berman, H. M. et al. The Protein Data Bank. Nucleic Acids Res. 2000, 28, "
            "235-242. Enrichment metrics follow Truchon, J.-F. & Bayly, C. I. "
            "J. Chem. Inf. Model. 2007, 47, 488-508 (BEDROC)."
        ),
        "definitions": {
            "active": (
                "A drug-like chemical component observed co-crystallised with this "
                "target in at least one PDB entry. Demonstrated binder; NO affinity "
                "threshold is applied, and the set is biased towards ligands that "
                "crystallise well."
            ),
            "decoy": (
                "A drug-like chemical component never observed with this target nor "
                "with any protein in the target's EC class, property-matched to an "
                "active and below ECFP4 Tanimoto "
                f"{MAX_DECOY_TANIMOTO} to every active. PRESUMED inactive, not "
                "measured inactive: unlabelled true binders depress the measured "
                "enrichment, so the number is conservative."
            ),
            "property_matching": (
                "Each decoy matches its active within "
                f"MW +/-{MATCH_TOLERANCES['mw']} Da, cLogP +/-{MATCH_TOLERANCES['logp']}, "
                f"rotatable bonds +/-{MATCH_TOLERANCES['rotb']}, HBD +/-{MATCH_TOLERANCES['hbd']}, "
                f"HBA +/-{MATCH_TOLERANCES['hba']}, and net formal charge exactly equal. "
                "RDKit descriptors (Descriptors.MolWt, Crippen.MolLogP, "
                "rdMolDescriptors.CalcNumRotatableBonds/CalcNumHBD/CalcNumHBA, "
                "Chem.GetFormalCharge)."
            ),
            "protonation": (
                "Property matching uses the NEUTRAL deposited CCD form. The "
                "pipeline then applies its own physiological protonation (pH 7.4) "
                "to actives and decoys alike, so a benzamidine active and its "
                "matched decoy are both protonated by the same code before "
                "docking; the charge match is on the input, not on the docked "
                "species."
            ),
            "not_dude": (
                "This is NOT DUD-E and NOT LIT-PCBA. It is smaller, its decoys come "
                "from the PDB rather than from purchasable chemical space, and its "
                "numbers must not be compared with published DUD-E numbers."
            ),
        },
        "build_command": "python scripts/build_screening_set.py",
        "parameters": {
            "max_actives_per_target": args.max_actives,
            "decoys_per_active": args.decoys_per_active,
            "active_similarity_cutoff": args.active_similarity_cutoff,
            "max_decoy_tanimoto_to_actives": MAX_DECOY_TANIMOTO,
            "pool_limit": args.pool_limit,
            "min_heavy_atoms": args.min_heavy_atoms,
            "max_heavy_atoms": args.max_heavy_atoms,
            "property_tolerances": MATCH_TOLERANCES,
            "excluded_components": sorted(CRYSTALLISATION_ADDITIVES | UBIQUITOUS_COFACTORS),
        },
        "targets": targets,
    }

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    total_a = sum(t["n_actives"] for t in targets)
    total_d = sum(t["n_decoys"] for t in targets)
    say("")
    say(f"Wrote {out}")
    say(f"  {len(targets)} targets, {total_a} actives, {total_d} decoys, {total_a + total_d} dockings")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
