"""Pro+ Library screening presets (feature-gated).

Gate pack capabilities with ``Feature.LIBRARY_PRESETS`` (Pro and Enterprise).
Loads tiny built-in demo / curated mini-libraries into the ligand library path.

Preferred imports::

    from docking_pro.library_presets import (
        DISCLAIMER,
        LibraryPresetMeta,
        get_preset,
        list_presets,
        load_preset_ligands,
        load_preset_ligands_df,
    )
"""

from __future__ import annotations

from docking_pro.library_presets.catalog import (
    DISCLAIMER,
    LibraryPresetMeta,
    get_preset,
    list_presets,
)
from docking_pro.library_presets.loader import (
    load_preset_ligands,
    load_preset_ligands_df,
)

__all__ = [
    "DISCLAIMER",
    "LibraryPresetMeta",
    "get_preset",
    "list_presets",
    "load_preset_ligands",
    "load_preset_ligands_df",
]
