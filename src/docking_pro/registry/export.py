"""CSV / Excel export of the compound registry.

Built on the same export primitives the results exports use —
:func:`build_export_basename` for the file name,
:func:`neutralize_spreadsheet_formulas` so an id can never become a spreadsheet
formula, and :func:`build_export_metadata` for the provenance header — rather
than a second export stack. What it does *not* reuse is the results exporter's
run-caveat block: a registry export spans many runs, so a single run's caveats
would be a wrong claim about the file. The identity caveat goes in instead.
"""

from __future__ import annotations

import csv
import io
from typing import Any, Iterable, Sequence

from docking_pro.export.export_paths import build_export_basename
from docking_pro.export.limitations import (
    build_export_metadata,
    export_metadata_csv_comment_lines,
)
from docking_pro.export.report_export import neutralize_spreadsheet_formulas
from docking_pro.registry.identity import REGISTRY_IDENTITY_CAVEAT
from docking_pro.registry.store import registry_rows

REGISTRY_EXPORT_COLUMNS: tuple[str, ...] = (
    "InChIKey",
    "Skeleton",
    "Canonical_SMILES",
    "Ligand_IDs",
    "Run_Count",
    "Target_Count",
    "Best_Score_kcal_mol",
    "Best_Per_Target",
    "Current_Decision",
    "Decision_Reason",
    "Decided_By",
    "Decided_At",
    "First_Seen",
    "Last_Seen",
    "Normalisation",
    "MW",
    "LogP",
    "TPSA",
    "HBD",
    "HBA",
)


def _best_per_target_text(rows: Sequence[dict[str, Any]]) -> str:
    return "; ".join(
        f"{row.get('target') or '(unnamed)'}: {row.get('best_score')}" for row in rows
    )


def registry_export_rows(
    station_id: str, inchikeys: Iterable[str] | None = None
) -> list[dict[str, Any]]:
    """Flatten the registry into export rows."""
    out: list[dict[str, Any]] = []
    for row in registry_rows(station_id, inchikeys):
        decision = row.get("current_decision") or {}
        properties = row.get("properties") or {}
        out.append(
            {
                "InChIKey": row.get("inchikey"),
                "Skeleton": row.get("skeleton"),
                "Canonical_SMILES": row.get("canonical_smiles"),
                "Ligand_IDs": "; ".join(row.get("ligand_names") or []),
                "Run_Count": row.get("run_count"),
                "Target_Count": row.get("target_count"),
                "Best_Score_kcal_mol": row.get("best_score"),
                "Best_Per_Target": _best_per_target_text(row.get("best_per_target") or []),
                "Current_Decision": decision.get("state") or "untriaged",
                "Decision_Reason": decision.get("reason") or "",
                "Decided_By": decision.get("decided_by") or "",
                "Decided_At": decision.get("decided_at") or "",
                "First_Seen": row.get("first_seen_at"),
                "Last_Seen": row.get("last_seen_at"),
                "Normalisation": row.get("normalisation"),
                "MW": properties.get("mw"),
                "LogP": properties.get("logp"),
                "TPSA": properties.get("tpsa"),
                "HBD": properties.get("hbd"),
                "HBA": properties.get("hba"),
            }
        )
    return out


def _caveat_lines(prefix: str = "#") -> list[str]:
    return [f"{prefix} Compound identity: {REGISTRY_IDENTITY_CAVEAT}"]


def registry_csv_bytes(station_id: str, inchikeys: Iterable[str] | None = None) -> bytes:
    rows = registry_export_rows(station_id, inchikeys)
    buffer = io.StringIO()
    header = "\n".join(
        [
            f"# Arene Docking compound registry — project {station_id}",
            *export_metadata_csv_comment_lines(run_id="registry"),
            *_caveat_lines(),
        ]
    )
    buffer.write(header + "\n")
    writer = csv.DictWriter(buffer, fieldnames=list(REGISTRY_EXPORT_COLUMNS))
    writer.writeheader()
    for row in rows:
        writer.writerow(
            {key: neutralize_spreadsheet_formulas(row.get(key)) for key in REGISTRY_EXPORT_COLUMNS}
        )
    return buffer.getvalue().encode("utf-8")


def registry_excel_bytes(station_id: str, inchikeys: Iterable[str] | None = None) -> bytes:
    import pandas as pd

    rows = registry_export_rows(station_id, inchikeys)
    frame = pd.DataFrame(rows, columns=list(REGISTRY_EXPORT_COLUMNS))
    for column in frame.columns:
        frame[column] = frame[column].map(neutralize_spreadsheet_formulas)

    buffer = io.BytesIO()
    from openpyxl.utils import get_column_letter

    metadata = build_export_metadata(run_id="registry")
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        frame.to_excel(writer, index=False, sheet_name="Compound Registry")
        sheet = writer.sheets["Compound Registry"]
        for index, column in enumerate(frame.columns, start=1):
            sheet.column_dimensions[get_column_letter(index)].width = min(
                max(len(str(column)), 12) + 2, 40
            )

        caveats = pd.DataFrame({"What a compound match means": [REGISTRY_IDENTITY_CAVEAT]})
        caveats.to_excel(writer, index=False, sheet_name="Compound Identity")
        writer.sheets["Compound Identity"].column_dimensions["A"].width = 110

        meta_frame = pd.DataFrame(
            {
                "Field": ["project", *metadata.keys()],
                "Value": [station_id, *[str(value) for value in metadata.values()]],
            }
        )
        meta_frame.to_excel(writer, index=False, sheet_name="Export Metadata")
        writer.sheets["Export Metadata"].column_dimensions["A"].width = 18
        writer.sheets["Export Metadata"].column_dimensions["B"].width = 60
    buffer.seek(0)
    return buffer.read()


def registry_export_basename(station_id: str, *, timezone_name: str | None = None) -> str:
    return build_export_basename(
        station_id, "compound_registry", view_scope="all", timezone_name=timezone_name
    )
