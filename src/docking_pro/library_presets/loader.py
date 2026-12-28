"""Load ligands from a built-in Library screening preset."""

from __future__ import annotations

from typing import Any

import pandas as pd

from docking_pro.library_presets.catalog import get_preset, preset_csv_path
from docking_pro.licensing.tier_manager import PRO_ACTIVATION_HINT, Feature, get_tier_manager


def _require_library_presets() -> None:
    if not get_tier_manager().is_feature_enabled(Feature.LIBRARY_PRESETS):
        raise PermissionError(
            "Library screening presets require Feature.LIBRARY_PRESETS "
            f"(Pro or Enterprise). {PRO_ACTIVATION_HINT}"
        )


def load_preset_ligands(preset_id: str) -> list[dict[str, Any]]:
    """Return ``[{ligand_id, smiles}, ...]`` for a packaged preset.

    Primary return type is a list of dicts (same column shape as batch CSV
    import: ``ligand_id``, ``smiles``). Use :func:`load_preset_ligands_df`
    when a DataFrame is more convenient.

    Raises:
        PermissionError: if ``Feature.LIBRARY_PRESETS`` is not enabled.
        KeyError: unknown ``preset_id``.
        FileNotFoundError: packaged CSV missing.
        ValueError: CSV missing required columns or empty rows.
    """
    _require_library_presets()
    meta = get_preset(preset_id)
    path = preset_csv_path(preset_id)
    if not path.is_file():
        raise FileNotFoundError(
            f"Preset CSV missing for {preset_id!r}: {path}. "
            "Reinstall the docking_pro package or restore library_presets/data/."
        )

    df = pd.read_csv(path)
    columns = {col.lower().strip(): col for col in df.columns}
    id_col = columns.get("ligand_id") or columns.get("name") or columns.get("id")
    smiles_col = columns.get("smiles")
    if not id_col or not smiles_col:
        raise ValueError("CSV must contain columns: ligand_id,smiles")

    rows: list[dict[str, Any]] = []
    for idx, row in df.iterrows():
        row_num = int(idx) + 2
        ligand_id = str(row[id_col]).strip()
        smiles = str(row[smiles_col]).strip()
        if not ligand_id or ligand_id.lower() == "nan":
            raise ValueError(f"Row {row_num}: missing ligand_id in {path.name}")
        if not smiles or smiles.lower() == "nan":
            raise ValueError(f"Row {row_num}: missing smiles in {path.name}")
        if not ligand_id.startswith(meta.id_prefix):
            raise ValueError(
                f"Row {row_num}: ligand_id {ligand_id!r} does not start with "
                f"expected prefix {meta.id_prefix!r}"
            )
        rows.append({"ligand_id": ligand_id, "smiles": smiles})

    if not rows:
        raise ValueError(f"Preset CSV is empty: {path}")
    return rows


def load_preset_ligands_df(preset_id: str) -> pd.DataFrame:
    """Return a DataFrame with ``ligand_id`` and ``smiles`` columns.

    Same gating and errors as :func:`load_preset_ligands`.
    """
    rows = load_preset_ligands(preset_id)
    return pd.DataFrame(rows, columns=["ligand_id", "smiles"])
