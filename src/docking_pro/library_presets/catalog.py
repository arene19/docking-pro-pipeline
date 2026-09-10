"""Preset catalog metadata for Library screening presets."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


DISCLAIMER = (
    "Example / demo mini-libraries for workflow setup and product demos only. "
    "Not validated screening collections, not DUD-E/LIT-PCBA downloads, and not "
    "therapeutic claims. See docs/SCIENTIFIC_LIMITATIONS.md."
)

_DATA_DIR = Path(__file__).resolve().parent / "data"


@dataclass(frozen=True)
class LibraryPresetMeta:
    """Chemist-facing metadata for one built-in screening preset."""

    id: str
    title: str
    description: str
    n_ligands: int
    id_prefix: str
    is_demo: bool = True
    disclaimer: str = DISCLAIMER


# Built-in v1 presets — all demo / curated examples (is_demo=True).
_PRESETS: tuple[LibraryPresetMeta, ...] = (
    LibraryPresetMeta(
        id="fragment_like_demo",
        title="Fragment-like demo",
        description="Tiny fragment-like public SMILES set for workflow demos.",
        n_ligands=24,
        id_prefix="PRESET_FRAG_",
        is_demo=True,
    ),
    LibraryPresetMeta(
        id="drug_like_mini",
        title="Drug-like mini set",
        description="Small set of well-known public drug-like SMILES for POCs.",
        n_ligands=24,
        id_prefix="PRESET_DRUG_",
        is_demo=True,
    ),
    LibraryPresetMeta(
        id="diversity_poc",
        title="Diversity POC set",
        description="Chemotype-diverse public SMILES for first-screen demos.",
        n_ligands=24,
        id_prefix="PRESET_DIV_",
        is_demo=True,
    ),
)

_PRESETS_BY_ID: dict[str, LibraryPresetMeta] = {p.id: p for p in _PRESETS}

_CSV_FILENAMES: dict[str, str] = {
    "fragment_like_demo": "fragment_like_demo.csv",
    "drug_like_mini": "drug_like_mini.csv",
    "diversity_poc": "diversity_poc.csv",
}


def data_dir() -> Path:
    """Directory containing packaged preset CSVs."""
    return _DATA_DIR


def preset_csv_path(preset_id: str) -> Path:
    """Return the packaged CSV path for ``preset_id`` (raises KeyError if unknown)."""
    get_preset(preset_id)  # validate id
    return _DATA_DIR / _CSV_FILENAMES[preset_id]


def list_presets() -> list[LibraryPresetMeta]:
    """Return built-in preset metadata (three demo mini-libraries in v1)."""
    return list(_PRESETS)


def get_preset(preset_id: str) -> LibraryPresetMeta:
    """Return one preset by id.

    Raises:
        KeyError: unknown ``preset_id``.
    """
    try:
        return _PRESETS_BY_ID[preset_id]
    except KeyError as exc:
        known = ", ".join(sorted(_PRESETS_BY_ID))
        raise KeyError(
            f"Unknown library preset id {preset_id!r}. Known presets: {known}"
        ) from exc
