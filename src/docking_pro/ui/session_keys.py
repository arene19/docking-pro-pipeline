"""Station-scoped Streamlit widget session keys."""

from __future__ import annotations


def station_key(station_id: str | None, key: str) -> str:
    """Prefix a widget key with the active station id to prevent cross-station bleed."""
    safe_station = str(station_id or "none").replace(" ", "_")
    return f"st_{safe_station}_{key}"


def receptor_widget_key(station_id: str | None, target_name: str | None, widget: str) -> str:
    """Scope receptor setup widgets by station and target."""
    safe_target = str(target_name or "default").replace(" ", "_")
    return station_key(station_id, f"receptor_{safe_target}_{widget}")


def validation_cache_key(station_id: str | None) -> str:
    """Session key for the last validation report dict."""
    return station_key(station_id, "last_validation")


def validation_text_key(station_id: str | None) -> str:
    """Session key for the formatted validation log text."""
    return station_key(station_id, "last_validation_text")


def pocket_cache_key(station_id: str | None, target_name: str) -> str:
    """Session key for detected pocket list for a target."""
    return station_key(station_id, f"pockets_{target_name}")


def selected_pocket_cache_key(station_id: str | None, target_name: str) -> str:
    """Session key for the user-selected pocket dict for a target."""
    return station_key(station_id, f"selected_pocket_{target_name}")


def batch_csv_upload_key(station_id: str | None) -> str:
    """Streamlit file_uploader key for legacy batch CSV import."""
    return station_key(station_id, "ligand_csv_legacy")


def batch_csv_path_key(station_id: str | None) -> str:
    """Session key for the temp file path backing a batch CSV upload."""
    return f"{batch_csv_upload_key(station_id)}_path"


def batch_csv_upload_id_key(station_id: str | None) -> str:
    """Session key tracking which upload is cached for batch CSV parsing."""
    return f"{batch_csv_upload_key(station_id)}_upload_id"


# Logical widget/cache keys that must be station-prefixed in the UI (Phase 5 registry).
STATION_SCOPED_LOGICAL_KEYS: tuple[str, ...] = (
    "main_tab",
    "ligand_csv_legacy",
    "ligand_structure_library",
    "batch_csv_import_btn",
    "complexity_cloud_offload",
    "complexity_cloud_offload_toggle",
    "complexity_cloud_backend_sel",
    "batch_cloud_backend",
    "stereo_enum_base",
    "stereo_enum_smiles",
    "stereo_enum_max",
    "stereo_enum_btn",
    "tautomer_preview_base",
    "tautomer_preview_smiles",
    "tautomer_preview_max",
    "tautomer_preview_btn",
    "tautomer_preview_rows",
    "tautomer_add_btn",
    "last_validation",
    "last_validation_text",
)
