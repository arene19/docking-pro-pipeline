"""Reference (co-crystal) ligand SMILES, and how a target's is resolved.

The SMILES constants are the ones the legacy VKORC1 validation set uses. The
resolution helpers below answer a different question — *what was already known
to bind this target?* — so that a hit can be reported as a novel chemotype or
as a rediscovery of the known binder rather than leaving a reader to guess.

Where a reference comes from, in order:

1. ``receptors.<target>.reference_ligand_smiles`` in the station config — set
   it for any target whose co-crystal ligand you know.
2. ``receptors.<target>.native_ligand_resname`` (the PDB het code the grid box
   is already centred on) looked up in :data:`RESNAME_SMILES`, which carries
   only codes this app ships validation data for.

A PDB het group's bond orders cannot be read reliably out of the coordinate
file, so nothing here infers a SMILES from the structure: an unknown het code
resolves to ``None`` and the similarity column stays blank. Blank is honest;
a similarity against a guessed structure would not be.
"""

from __future__ import annotations

from typing import Any

WARFARIN_S_SMILES = "CC(=O)C[C@@H](C1=CC=CC=C1)C2=C([O-])C3=CC=CC=C3OC2=O"
WARFARIN_R_SMILES = "CC(=O)C[C@H](C1=CC=CC=C1)C2=C([O-])C3=CC=CC=C3OC2=O"

#: PDB het codes this app ships a reference structure for. Deliberately short:
#: an entry here is a claim that the SMILES is the ligand in that density.
RESNAME_SMILES: dict[str, str] = {
    "SWF": WARFARIN_S_SMILES,
    "RWF": WARFARIN_R_SMILES,
}

#: Config key a user sets to name a target's reference ligand themselves.
REFERENCE_SMILES_KEY = "reference_ligand_smiles"


def reference_smiles_from_receptor(receptor: Any) -> str | None:
    """Reference ligand SMILES for one receptor config entry, or ``None``."""
    if not isinstance(receptor, dict):
        return None
    explicit = receptor.get(REFERENCE_SMILES_KEY)
    if explicit:
        text = str(explicit).strip()
        if text and text.lower() not in {"nan", "none"}:
            return text
    resname = receptor.get("native_ligand_resname")
    if resname:
        return RESNAME_SMILES.get(str(resname).strip().upper())
    return None


def reference_smiles_by_target(config: Any = None) -> dict[str, str]:
    """Map target name -> reference ligand SMILES for the active station.

    Best-effort and never raises: an unreadable config yields an empty map and
    every reference-similarity cell stays blank.
    """
    receptors: Any = None
    if isinstance(config, dict):
        receptors = config.get("receptors")
    if receptors is None:
        try:
            from docking_pro.pipeline.config_utils import load_config

            receptors = (load_config() or {}).get("receptors")
        except Exception:
            return {}
    out: dict[str, str] = {}
    for name, entry in (receptors or {}).items():
        smiles = reference_smiles_from_receptor(entry)
        if smiles:
            out[str(name)] = smiles
    return out
