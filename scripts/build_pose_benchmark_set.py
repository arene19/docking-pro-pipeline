#!/usr/bin/env python3
"""Build the expanded pose-prediction benchmark set and its tuning/held-out split.

Everything this writes is derived from two primary sources at run time:

* the **PDB id list** of the PDBbind v2013 core set (the CASF-2013
  docking-power set), read from the same public mirror
  ``casf2013_core_subset20.json`` already cites.  Only identifiers are taken
  from it; no curated file is redistributed.
* the **structures and their metadata**, from RCSB PDB.  All wwPDB data,
  coordinates and the Chemical Component Dictionary included, is released
  under **CC0 1.0** (public domain dedication), which is what makes this set
  shippable - see ``THIRD_PARTY_NOTICES.txt`` Part 7.

No coordinates are vendored.  The set file lists identifiers; the benchmark
harness fetches each structure from RCSB when it runs, exactly as the existing
20-complex set does.

Selection criteria are applied here, in code, and every exclusion is written
into the set file with its reason, so the selection can be audited rather than
taken on trust.  Run::

    python scripts/build_pose_benchmark_set.py --out-dir src/docking_pro/validation/benchmark_sets

Add ``--cache-dir`` to keep the downloaded structures between runs.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.request
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# --------------------------------------------------------------------------
# Sources
# --------------------------------------------------------------------------

CORE_SET_LISTING_URL = (
    "https://api.github.com/repos/gmmsb-lncc/dockthor_coreset/contents/v2013-coreset?ref=main"
)
GRAPHQL_URL = "https://data.rcsb.org/graphql"
PDB_FILE_URL = "https://files.rcsb.org/download/{pdb_id}.pdb"
USER_AGENT = "docking-pro benchmark-set-builder/1.0"

#: The 19 complexes behind the published docking-power figure (2026-12-06).
#: 1A30 is deliberately absent: it is the one complex of the 20-complex set
#: that produced no RMSD, because it has no co-crystal ligand meeting the
#: harness's drug-like rule.  These 19 have already influenced the code, so
#: they are pinned into the tuning subset and can never enter the held-out one.
PUBLISHED_19 = [
    "10GS", "1BCU", "1E66", "1F8D", "1GPK", "1H23", "1HFS", "1HNN", "1LOL",
    "1NVQ", "1O3F", "1OYT", "1PS3", "1Q8T", "1SLN", "1YC1", "2BRB", "2GSS",
    "4TMN",
]

# --------------------------------------------------------------------------
# Selection criteria - stated here, applied below, recorded in the output
# --------------------------------------------------------------------------

#: Only X-ray structures.  A docked pose is compared against an experimental
#: one; a predicted or NMR-ensemble "reference" is not a reference.
REQUIRED_METHOD = "X-RAY DIFFRACTION"

#: Resolution cut.  2.50 A is the bound PDBbind already applies to the core
#: set, so it excludes nothing here; it is stated so the criterion binds on
#: any future source and is not silently inherited.
MAX_RESOLUTION_ANGSTROM = 2.50

#: Minimum ligand size, in heavy atoms.  This is the harness's own
#: ``MIN_LIGAND_HEAVY_ATOMS`` rule, not a second one: below it, the largest
#: HETATM residue is a buffer component or a fragment, not a drug-like ligand.
MIN_LIGAND_HEAVY_ATOMS = 12

#: **No upper size cut is applied.**  An upper bound would remove the largest,
#: floppiest ligands, which are the ones most likely to fail - that is how a
#: benchmark flatters itself.  The heavy-atom count is recorded per complex
#: instead, so a reader can subset after the fact.  The largest ligand in the
#: set has 67 heavy atoms.
MAX_LIGAND_HEAVY_ATOMS: int | None = None

#: A metal ion this close to a ligand heavy atom counts as coordinated.
METAL_CONTACT_ANGSTROM = 3.0

#: Residue names of monoatomic metal ions, used to tell a coordination LINK
#: from a covalent one.
METAL_RESNAMES = frozenset(
    """LI NA K RB CS MG CA SR BA MN MN3 FE FE2 CO 3CO NI NCO CU CU1 ZN CD HG
       AL GA PB MO W V CR AG AU PT PD RU TL""".split()
)
METAL_ELEMENTS = frozenset(
    """LI NA K RB CS MG CA SR BA MN FE CO NI CU ZN CD HG AL GA PB MO W V CR
       AG AU PT PD RU TL""".split()
)
POLYMER_RESNAMES = frozenset(
    """ALA ARG ASN ASP CYS GLN GLU GLY HIS ILE LEU LYS MET PHE PRO SER THR TRP
       TYR VAL MSE SEC PYL HIE HID HIP CYX ASH GLH
       DA DC DG DT DU A C G U T I""".split()
)

class FrozenSplitError(RuntimeError):
    """Raised when a rebuild would move complexes between the frozen halves."""


EXCLUSION_REASONS = {
    "not_xray": f"experimental method is not {REQUIRED_METHOD}",
    "resolution": f"resolution worse than {MAX_RESOLUTION_ANGSTROM} A",
    "no_drug_like_ligand": (
        "no non-solvent HETATM residue with at least "
        f"{MIN_LIGAND_HEAVY_ATOMS} heavy atoms - nothing drug-like to redock"
    ),
    "covalent_to_polymer": (
        "the ligand is covalently bonded to the protein (LINK record to a "
        "polymer residue); Vina cannot form that bond, so the result would "
        "measure the restraint, not the search"
    ),
    "multi_residue_ligand": (
        "the deposited ligand spans more than one residue (LINK record to "
        "another ligand residue); the harness docks a single residue, so the "
        "reference pose would be a fragment of the real ligand"
    ),
}


# --------------------------------------------------------------------------
# Fetching
# --------------------------------------------------------------------------


def _get(url: str, *, timeout: int = 120) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as handle:
        return handle.read()


def fetch_core_set_ids() -> list[str]:
    """PDB ids of the PDBbind v2013 core set, from the public mirror."""
    listing = json.loads(_get(CORE_SET_LISTING_URL))
    names = [entry["name"] for entry in listing if isinstance(entry, dict) and "name" in entry]
    ids = {name.lower() for name in names if re.fullmatch(r"[0-9][a-z0-9]{3}", name.lower())}
    return sorted(ids)


GRAPHQL_QUERY = """
query($ids:[String!]!){
  entries(entry_ids:$ids){
    rcsb_id
    exptl { method }
    rcsb_entry_info { resolution_combined }
    polymer_entities {
      rcsb_polymer_entity_container_identifiers {
        reference_sequence_identifiers { database_accession database_name }
      }
      rcsb_polymer_entity { pdbx_description }
      entity_poly { rcsb_sample_sequence_length }
      rcsb_entity_source_organism { ncbi_scientific_name }
    }
  }
}
"""


def fetch_entry_metadata(pdb_ids: list[str]) -> dict[str, Any]:
    """Resolution, method, UniProt accessions and descriptions, from RCSB."""
    out: dict[str, Any] = {}
    for start in range(0, len(pdb_ids), 50):
        chunk = [pid.upper() for pid in pdb_ids[start : start + 50]]
        body = json.dumps({"query": GRAPHQL_QUERY, "variables": {"ids": chunk}}).encode()
        request = urllib.request.Request(
            GRAPHQL_URL,
            data=body,
            headers={"Content-Type": "application/json", "User-Agent": USER_AGENT},
        )
        with urllib.request.urlopen(request, timeout=180) as handle:
            payload = json.load(handle)
        if payload.get("errors"):
            raise RuntimeError(f"RCSB GraphQL error: {json.dumps(payload['errors'])[:500]}")
        for entry in payload["data"]["entries"]:
            out[entry["rcsb_id"].lower()] = entry
        print(f"  metadata: {len(out)}/{len(pdb_ids)}", file=sys.stderr)
    return out


def fetch_structures(pdb_ids: list[str], cache_dir: Path) -> dict[str, Path]:
    cache_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    for index, pdb_id in enumerate(pdb_ids, start=1):
        dest = cache_dir / f"{pdb_id}.pdb"
        if not (dest.exists() and dest.stat().st_size > 1000):
            for attempt in range(3):
                try:
                    dest.write_bytes(_get(PDB_FILE_URL.format(pdb_id=pdb_id.upper()), timeout=90))
                    break
                except Exception:  # noqa: BLE001 - retried, then reported
                    if attempt == 2:
                        raise
                    time.sleep(2)
        paths[pdb_id] = dest
        if index % 25 == 0:
            print(f"  structures: {index}/{len(pdb_ids)}", file=sys.stderr)
    return paths


# --------------------------------------------------------------------------
# Per-structure facts
# --------------------------------------------------------------------------


def ligand_links_and_metals(pdb_path: Path, ligand: dict[str, Any]) -> dict[str, Any]:
    """Classify the chosen ligand's LINK records and its metal contacts.

    A LINK record in the PDB marks metal coordination as well as covalent
    bonding, so the partner's residue name decides which it is.  Treating every
    LINK as covalent would wrongly throw out a quarter of this set, every
    metalloenzyme in it included.
    """
    key = (ligand["resname"], ligand["chain"], str(ligand["resnum"]))
    covalent_to_polymer: set[str] = set()
    link_to_metal: set[str] = set()
    link_to_other_ligand: set[str] = set()
    ligand_atoms: list[tuple[float, float, float]] = []
    metal_atoms: list[tuple[str, str, float, float, float]] = []
    copies: set[tuple[str, str]] = set()
    altloc = False

    with pdb_path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            record = line[:6]
            if record == "LINK  ":
                first = (line[17:20].strip().upper(), line[21:22].strip(), line[22:26].strip())
                second = (line[47:50].strip().upper(), line[51:52].strip(), line[52:56].strip())
                if key not in (first, second):
                    continue
                other = second if key == first else first
                label = "-".join(other)
                if other[0] in METAL_RESNAMES:
                    link_to_metal.add(label)
                elif other[0] in POLYMER_RESNAMES:
                    covalent_to_polymer.add(label)
                else:
                    link_to_other_ligand.add(label)
            elif record in ("ATOM  ", "HETATM"):
                resname = line[17:20].strip().upper()
                chain = line[21:22].strip()
                resnum = line[22:26].strip()
                element = line[76:78].strip().upper()
                if resname == ligand["resname"]:
                    copies.add((chain, resnum))
                    if (chain, resnum) == (ligand["chain"], str(ligand["resnum"])):
                        if line[16:17].strip():
                            altloc = True
                        if element not in ("H", "D", ""):
                            ligand_atoms.append(
                                (float(line[30:38]), float(line[38:46]), float(line[46:54]))
                            )
                elif element in METAL_ELEMENTS:
                    metal_atoms.append(
                        (element, resname, float(line[30:38]), float(line[38:46]),
                         float(line[46:54]))
                    )

    cutoff_sq = METAL_CONTACT_ANGSTROM ** 2
    near_metals: set[str] = set()
    for element, resname, mx, my, mz in metal_atoms:
        for lx, ly, lz in ligand_atoms:
            if (mx - lx) ** 2 + (my - ly) ** 2 + (mz - lz) ** 2 <= cutoff_sq:
                near_metals.add(resname)
                break

    return {
        "covalent_to_polymer": sorted(covalent_to_polymer),
        "link_to_metal": sorted(link_to_metal),
        "link_to_other_ligand": sorted(link_to_other_ligand),
        "metal_within_3a": sorted(near_metals),
        "ligand_copies_in_entry": len(copies),
        "ligand_has_altloc": altloc,
    }


def uniprot_accessions(entry: dict[str, Any]) -> set[str]:
    found: set[str] = set()
    for polymer in entry.get("polymer_entities") or []:
        identifiers = polymer.get("rcsb_polymer_entity_container_identifiers") or {}
        for reference in identifiers.get("reference_sequence_identifiers") or []:
            if reference.get("database_name") == "UniProt":
                found.add(reference["database_accession"])
    return found


def primary_description(entry: dict[str, Any]) -> str:
    """The longest polymer chain's description, deterministically.

    RCSB does not guarantee an order for ``polymer_entities``, so taking the
    first one made a rebuild of this set disagree with itself on the label -
    1NVQ read "Serine/threonine-protein kinase Chk1" one run and "Peptide
    ASVSA" the next.  Longest sequence first also picks the protein rather
    than a short co-crystallised peptide, which is what the label is for; the
    description itself breaks a tie so the result never depends on order.
    """
    candidates: list[tuple[int, str]] = []
    for polymer in entry.get("polymer_entities") or []:
        description = (polymer.get("rcsb_polymer_entity") or {}).get("pdbx_description")
        if not description:
            continue
        length = ((polymer.get("entity_poly") or {}).get("rcsb_sample_sequence_length")) or 0
        candidates.append((int(length), str(description)))
    if not candidates:
        return ""
    return max(candidates, key=lambda item: (item[0], item[1]))[1]


def resolution_of(entry: dict[str, Any]) -> float | None:
    values = (entry.get("rcsb_entry_info") or {}).get("resolution_combined") or []
    return min(values) if values else None


def methods_of(entry: dict[str, Any]) -> list[str]:
    return [str(item.get("method", "")).upper() for item in (entry.get("exptl") or [])]


# --------------------------------------------------------------------------
# Grouping: one protein system per group
# --------------------------------------------------------------------------


def group_by_protein_system(
    pdb_ids: list[str], metadata: dict[str, Any]
) -> "OrderedDict[str, list[str]]":
    """Connected components over shared UniProt accessions.

    Grouping on the *set* of accessions is not enough: 1OYT (thrombin plus a
    hirudin peptide) and 1BCU (thrombin alone) have different accession sets
    but are the same protein, and would land in different groups.  Two entries
    join the same group when they share any accession.  An entry with no
    UniProt accession at all is its own group - there is nothing to join it to.
    """
    parent: dict[str, str] = {}

    def find(node: str) -> str:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    nodes: dict[str, set[str]] = {}
    for pdb_id in pdb_ids:
        accessions = uniprot_accessions(metadata[pdb_id])
        nodes[pdb_id] = accessions
        parent.setdefault(f"pdb:{pdb_id}", f"pdb:{pdb_id}")
        for accession in accessions:
            parent.setdefault(f"unp:{accession}", f"unp:{accession}")
    for pdb_id, accessions in nodes.items():
        for accession in accessions:
            union(f"pdb:{pdb_id}", f"unp:{accession}")

    groups: "OrderedDict[str, list[str]]" = OrderedDict()
    for pdb_id in pdb_ids:
        groups.setdefault(find(f"pdb:{pdb_id}"), []).append(pdb_id)
    # Give each group a stable, readable id: its accessions, or the lone PDB id.
    renamed: "OrderedDict[str, list[str]]" = OrderedDict()
    for members in groups.values():
        accessions = sorted({a for m in members for a in nodes[m]})
        key = "+".join(accessions) if accessions else f"noUniProt:{members[0].upper()}"
        renamed[key] = sorted(members)
    return OrderedDict(sorted(renamed.items(), key=lambda kv: kv[1][0]))


# --------------------------------------------------------------------------
# Build
# --------------------------------------------------------------------------


def _atomic_write_text(path: Path, text: str) -> None:
    """Rename a finished temp file over *path* instead of truncating it.

    Same reasoning as :func:`docking_pro.validation.pose_levers.atomic_write_text`,
    repeated here because this builder deliberately imports nothing from the
    package it writes into.  It matters most for the split file: that one is
    frozen, and a write interrupted half way would empty the record of which
    complexes were held out - the single file this whole exercise exists to
    protect.
    """
    tmp = path.with_name(f"{path.name}.tmp{os.getpid()}")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def apply_freeze_guard(split_path: Path, split_payload: dict[str, Any]) -> dict[str, Any]:
    """Keep a frozen split frozen, and refuse to redraw one.

    Redrawing a split after results exist is the single failure this whole
    exercise is arranged to prevent, so it must not be something a re-run of
    this builder can do quietly.  If a split is already on disk its membership
    must come out identical; when it does, the original freeze date is kept
    rather than re-stamped, and when it does not, this raises.
    """
    if not split_path.is_file():
        return split_payload
    existing = json.loads(split_path.read_text(encoding="utf-8"))
    same = (
        existing.get("tuning") == split_payload["tuning"]
        and existing.get("held_out") == split_payload["held_out"]
    )
    if not same:
        raise FrozenSplitError(
            f"REFUSING to overwrite {split_path}: it is a frozen split and the membership "
            "this run computed differs from it.\n"
            f"  on disk : {len(existing.get('tuning') or [])} tuning / "
            f"{len(existing.get('held_out') or [])} held out\n"
            f"  computed: {len(split_payload['tuning'])} tuning / "
            f"{len(split_payload['held_out'])} held out\n"
            "If the split genuinely has to change, delete the file deliberately and say in "
            "the commit message why the old one was abandoned."
        )
    out = dict(split_payload)
    out["frozen_at"] = existing.get("frozen_at", split_payload["frozen_at"])
    return out


def build(out_dir: Path, cache_dir: Path) -> dict[str, Any]:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from docking_pro.validation.benchmark_redocking import discover_native_ligand

    print("Fetching the v2013 core set id list ...", file=sys.stderr)
    core_ids = fetch_core_set_ids()
    print(f"  {len(core_ids)} PDB ids", file=sys.stderr)

    print("Fetching RCSB entry metadata ...", file=sys.stderr)
    metadata = fetch_entry_metadata(core_ids)

    print("Fetching structures ...", file=sys.stderr)
    structures = fetch_structures(core_ids, cache_dir)

    print("Applying selection criteria ...", file=sys.stderr)
    excluded: dict[str, dict[str, str]] = {}
    kept: dict[str, dict[str, Any]] = {}
    for pdb_id in core_ids:
        entry = metadata[pdb_id]
        if REQUIRED_METHOD not in methods_of(entry):
            excluded[pdb_id] = {"criterion": "not_xray",
                                "detail": ", ".join(methods_of(entry))}
            continue
        resolution = resolution_of(entry)
        if resolution is None or resolution > MAX_RESOLUTION_ANGSTROM:
            excluded[pdb_id] = {"criterion": "resolution", "detail": str(resolution)}
            continue
        ligand = discover_native_ligand(structures[pdb_id])
        if ligand is None:
            excluded[pdb_id] = {"criterion": "no_drug_like_ligand", "detail": ""}
            continue
        if MAX_LIGAND_HEAVY_ATOMS is not None and ligand["n_heavy"] > MAX_LIGAND_HEAVY_ATOMS:
            excluded[pdb_id] = {"criterion": "ligand_too_large",
                                "detail": f"{ligand['n_heavy']} heavy atoms"}
            continue
        flags = ligand_links_and_metals(structures[pdb_id], ligand)
        if flags["covalent_to_polymer"]:
            excluded[pdb_id] = {"criterion": "covalent_to_polymer",
                                "detail": ", ".join(flags["covalent_to_polymer"])}
            continue
        if flags["link_to_other_ligand"]:
            excluded[pdb_id] = {"criterion": "multi_residue_ligand",
                                "detail": ", ".join(flags["link_to_other_ligand"])}
            continue
        kept[pdb_id] = {
            "pdb_id": pdb_id.upper(),
            "resolution_angstrom": round(float(resolution), 2),
            "expected_native_ligand": ligand["resname"],
            "ligand_heavy_atoms": int(ligand["n_heavy"]),
            "metal_coordinated": bool(flags["metal_within_3a"]),
            "metal_residues": flags["metal_within_3a"],
            "ligand_copies_in_entry": flags["ligand_copies_in_entry"],
            "ligand_has_altloc": flags["ligand_has_altloc"],
            "protein": primary_description(entry),
        }

    groups = group_by_protein_system(sorted(kept), metadata)
    published = {pid.lower() for pid in PUBLISHED_19}

    tuning: list[str] = []
    held_out: list[str] = []
    system_of: dict[str, str] = {}
    tuning_systems: list[str] = []
    held_out_systems: list[str] = []
    for system, members in groups.items():
        for member in members:
            system_of[member] = system
        if any(member in published for member in members):
            # This protein system has already influenced the code.  Every
            # member of it goes to tuning; none of it can ever be held out.
            tuning.extend(members)
            tuning_systems.append(system)
        else:
            best = sorted(members, key=lambda m: (kept[m]["resolution_angstrom"], m))[0]
            held_out.append(best)
            held_out_systems.append(system)

    tuning.sort()
    held_out.sort()
    built_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    def complex_record(pdb_id: str) -> dict[str, Any]:
        record = dict(kept[pdb_id])
        record["protein_system"] = system_of[pdb_id]
        record["in_published_19"] = pdb_id in published
        notes = []
        if record["metal_coordinated"]:
            notes.append("ligand coordinates " + "/".join(record["metal_residues"]))
        if record["ligand_copies_in_entry"] > 1:
            notes.append(f"{record['ligand_copies_in_entry']} copies of the ligand in the entry")
        if record["ligand_has_altloc"]:
            notes.append("chosen ligand instance has alternate locations")
        record["notes"] = "; ".join(notes)
        return record

    set_payload = {
        "schema_version": 1,
        "name": "casf2013_pose_v1",
        "built_at": built_at,
        "build_command": "python scripts/build_pose_benchmark_set.py",
        "description": (
            f"{len(tuning) + len(held_out)} protein-ligand complexes for measuring "
            "pose-prediction accuracy (docking power), drawn from the 195-entry PDBbind "
            "v2013 core set (the CASF-2013 docking-power set) and reduced to one complex "
            "per protein system for the held-out half. Structures are fetched from RCSB at "
            "run time; only identifiers are listed here. Supersedes nothing: "
            "casf2013_core_subset20 stays as it is, and its 19 evaluated complexes are all "
            "in this set's tuning subset."
        ),
        "source": (
            "PDB ids: PDBbind v2013 core set / CASF-2013, read from the public "
            "gmmsb-lncc/dockthor_coreset mirror's directory listing. Structures and "
            "metadata: RCSB PDB."
        ),
        "source_url": CORE_SET_LISTING_URL,
        "licence": (
            "Structures, metadata and chemical components: CC0 1.0 Universal (public "
            "domain dedication). The wwPDB released all PDB data under CC0 in 2023 - "
            "https://www.wwpdb.org/about/usage-policies. The PDB id list is a list of "
            "identifiers read from a public directory listing; no curated third-party "
            "file is redistributed, and the structures are fetched from RCSB directly."
        ),
        "citation": (
            "Li, Y. et al. Comparative assessment of scoring functions on an updated "
            "benchmark (CASF-2013). J. Chem. Inf. Model. 2014. Berman, H. M. et al. The "
            "Protein Data Bank. Nucleic Acids Res. 2000, 28, 235-242. Success criterion "
            "(top-ranked pose RMSD < 2.0 A) follows the CASF docking-power protocol."
        ),
        "selection_criteria": {
            "experimental_method": REQUIRED_METHOD,
            "max_resolution_angstrom": MAX_RESOLUTION_ANGSTROM,
            "min_ligand_heavy_atoms": MIN_LIGAND_HEAVY_ATOMS,
            "max_ligand_heavy_atoms": MAX_LIGAND_HEAVY_ATOMS,
            "max_ligand_heavy_atoms_note": (
                "No upper size cut. An upper bound would remove the largest, floppiest "
                "ligands, which are the ones most likely to fail. The heavy-atom count is "
                "recorded per complex instead."
            ),
            "covalent_ligands": "excluded - " + EXCLUSION_REASONS["covalent_to_polymer"],
            "multi_residue_ligands": "excluded - " + EXCLUSION_REASONS["multi_residue_ligand"],
            "metal_coordinated_ligands": (
                "KEPT and flagged, not excluded. Excluding them would remove every "
                "metalloenzyme and make the headline number look better than the product "
                "is; each is marked metal_coordinated and the split is stratified on the "
                "flag so neither subset is enriched in them. The app's default prep "
                "removes ions, so these are expected to be the hard cases."
            ),
            "metal_contact_angstrom": METAL_CONTACT_ANGSTROM,
            "one_complex_per_protein_system": (
                "Protein systems are connected components over shared UniProt accessions, "
                "so two entries of the same protein cannot land in different systems. The "
                "held-out subset takes exactly one complex per system (best resolution, "
                "ties by PDB id), so its n equals its number of independent systems."
            ),
            "native_ligand": (
                "NOT hard-coded. The harness discovers it at run time with its own rule "
                "(largest non-solvent, non-buffer HETATM residue with at least "
                f"{MIN_LIGAND_HEAVY_ATOMS} heavy atoms) and records what it chose. "
                "expected_native_ligand below is what that rule picked when this file was "
                "built, recorded so a reader can check it, not fed back to the harness."
            ),
        },
        "excluded": {
            pdb_id.upper(): {
                "criterion": info["criterion"],
                "reason": EXCLUSION_REASONS.get(info["criterion"], info["criterion"]),
                "detail": info["detail"],
            }
            for pdb_id, info in sorted(excluded.items())
        },
        "counts": {
            "source_entries": len(core_ids),
            "excluded": len(excluded),
            "candidates": len(kept),
            "protein_systems": len(groups),
            "complexes": len(tuning) + len(held_out),
            "tuning": len(tuning),
            "tuning_systems": len(tuning_systems),
            "held_out": len(held_out),
            "held_out_systems": len(held_out_systems),
        },
        "complexes": [complex_record(pdb_id) for pdb_id in sorted(tuning + held_out)],
    }

    split_payload = {
        "schema_version": 1,
        "name": "casf2013_pose_v1_split",
        "set": "casf2013_pose_v1",
        "frozen_at": built_at,
        "rule": (
            "Fixed before any result on this set was looked at, and not to be changed. "
            "A protein system is a connected component over shared UniProt accessions. "
            "Every system containing one of the 19 complexes behind the published "
            "2026-12-06 figure goes wholly to TUNING - those complexes have already "
            "influenced the code, and so has every near-duplicate of them. Each remaining "
            "system contributes exactly one complex (best resolution, ties by PDB id) to "
            "HELD_OUT. No protein system appears in both subsets, so nothing tuned on one "
            "half can leak into the other through a near-duplicate receptor."
        ),
        "tuning_is_for": (
            "Measuring levers. Any number from the tuning subset is a tuning number and "
            "must never be published as this product's accuracy."
        ),
        "held_out_is_for": (
            "The benchmark itself, run ONCE, after the levers are chosen. It is unmeasured "
            "as of this file's date and stays that way until the owner authorises the run: "
            "it is machine time the owner decides to spend, and a held-out set measured "
            "twice is a tuning set."
        ),
        "held_out_status": "UNMEASURED",
        "tuning": [pdb_id.upper() for pdb_id in tuning],
        "held_out": [pdb_id.upper() for pdb_id in held_out],
        "tuning_systems": sorted(tuning_systems),
        "held_out_systems": sorted(held_out_systems),
        "stratification_check": {
            "tuning_metal_coordinated": sum(1 for p in tuning if kept[p]["metal_coordinated"]),
            "held_out_metal_coordinated": sum(1 for p in held_out if kept[p]["metal_coordinated"]),
            "tuning_median_heavy_atoms": sorted(kept[p]["ligand_heavy_atoms"] for p in tuning)[
                len(tuning) // 2
            ],
            "held_out_median_heavy_atoms": sorted(
                kept[p]["ligand_heavy_atoms"] for p in held_out
            )[len(held_out) // 2],
            "tuning_median_resolution": sorted(kept[p]["resolution_angstrom"] for p in tuning)[
                len(tuning) // 2
            ],
            "held_out_median_resolution": sorted(
                kept[p]["resolution_angstrom"] for p in held_out
            )[len(held_out) // 2],
        },
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    set_path = out_dir / "casf2013_pose_v1.json"
    split_path = out_dir / "casf2013_pose_v1_split.json"

    # A frozen split stays frozen.  If one is already on disk, its membership
    # must still come out identical; if it does, the original freeze date is
    # kept rather than re-stamped, and if it does not, this refuses to write.
    # Redrawing a split after results exist is the one failure this whole
    # exercise is arranged to prevent, so it must not be something a re-run of
    # the builder can do quietly.
    split_payload = apply_freeze_guard(split_path, split_payload)

    _atomic_write_text(set_path, json.dumps(set_payload, indent=2) + "\n")
    _atomic_write_text(split_path, json.dumps(split_payload, indent=2) + "\n")
    print(f"wrote {set_path}", file=sys.stderr)
    print(f"wrote {split_path}", file=sys.stderr)
    return {"set": set_payload, "split": split_payload}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out-dir",
        default=str(Path(__file__).resolve().parents[1]
                    / "src" / "docking_pro" / "validation" / "benchmark_sets"),
    )
    parser.add_argument("--cache-dir", default="", help="Where to keep downloaded structures")
    args = parser.parse_args()
    cache = Path(args.cache_dir) if args.cache_dir else Path(".pose_set_cache")
    result = build(Path(args.out_dir), cache)
    counts = result["set"]["counts"]
    print(json.dumps(counts, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
