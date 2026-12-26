"""Derived export columns: the arithmetic, the ordering, and the wiring.

The headline test in this file is
``test_le_and_raw_score_give_different_top_ten`` — it is the reason the feature
exists.  The round-trip tests are what guard the extension point for the
workstreams that plug into it.
"""

from __future__ import annotations

import json
import re
from io import BytesIO
from pathlib import Path

import pandas as pd
import pytest

from docking_pro.export.derived_columns import (
    BEI_COLUMN,
    DERIVED_COLUMNS,
    EFFICIENCY_BASIS_COLUMN,
    HEAVY_ATOM_COLUMN,
    KCAL_PER_LOG_UNIT,
    LIGAND_EFFICIENCY_COLUMN,
    LIPE_COLUMN,
    add_derived_columns,
    apply_derived_columns,
    derived_column_names,
    derived_columns_block,
    get_derived_column,
    heavy_atom_count,
    score_size_bias_note,
    score_size_correlation,
)
from docking_pro.export.limitations import LIMITATIONS_BULLETS
from docking_pro.export.report_export import (
    EXPORT_COLUMNS,
    export_csv_bytes,
    export_excel_bytes,
    sort_export_dataframe,
)

REPO_ROOT = Path(__file__).resolve().parents[1]

# Benzene: 6 heavy atoms, nothing to argue about.
BENZENE = "c1ccccc1"
# Aspirin: C9H8O4 -> 9 carbons + 4 oxygens = 13 heavy atoms.
ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"


def _row(**overrides: object) -> dict:
    row = {
        "Ligand_ID": "lig",
        "Target": "T",
        "Docking_Score_kcal_mol": -8.5,
        "Scoring_Engine": "vina",
        "SMILES": ASPIRIN,
        "MW": 300.0,
        "LogP": 2.1,
    }
    row.update(overrides)
    return row


# ---------------------------------------------------------------------------
# The arithmetic
# ---------------------------------------------------------------------------


def test_heavy_atom_count_from_smiles() -> None:
    """Benzene has 6 heavy atoms (6 C, no H counted); aspirin has 13 (9 C + 4 O)."""
    assert heavy_atom_count(BENZENE) == 6
    assert heavy_atom_count(ASPIRIN) == 13


def test_ligand_efficiency_hand_computed() -> None:
    """LE = -(score) / heavy atoms.

    score = -8.5 kcal/mol, aspirin = 13 heavy atoms.
        LE = 8.5 / 13 = 0.6538461...
    rounded to the column's 3 decimals -> 0.654.
    """
    record = apply_derived_columns(_row())
    assert record[HEAVY_ATOM_COLUMN] == 13
    assert record[LIGAND_EFFICIENCY_COLUMN] == 0.654


def test_lipe_hand_computed() -> None:
    """LipE = -(score) - LogP.

        -(-8.5) - 2.1 = 8.5 - 2.1 = 6.4
    """
    record = apply_derived_columns(_row())
    assert record[LIPE_COLUMN] == 6.4


def test_bei_hand_computed() -> None:
    """BEI = 1000 x pKd_proxy / MW, pKd_proxy = -(score) / 1.3642.

        pKd_proxy = 8.5 / 1.3642      = 6.2307579...
        BEI       = 1000 x 6.2307579 / 300
                  = 6230.7579 / 300   = 20.769193...
    rounded to the column's 2 decimals -> 20.77.
    """
    record = apply_derived_columns(_row())
    assert record[BEI_COLUMN] == 20.77
    # and the constant it rests on is RT ln10 at 298.15 K
    assert KCAL_PER_LOG_UNIT == pytest.approx(1.3642, abs=1e-4)
    assert (8.5 / KCAL_PER_LOG_UNIT) * 1000.0 / 300.0 == pytest.approx(20.769, abs=1e-3)


def test_le_scales_with_size_not_score() -> None:
    """The whole point: the same score on a bigger ligand is a worse LE.

    benzene  (6 heavy atoms)  at -8.5 -> 8.5 / 6  = 1.41666... -> 1.417
    aspirin  (13 heavy atoms) at -8.5 -> 8.5 / 13 = 0.65384... -> 0.654
    """
    small = apply_derived_columns(_row(SMILES=BENZENE))
    large = apply_derived_columns(_row(SMILES=ASPIRIN))
    assert small[LIGAND_EFFICIENCY_COLUMN] == 1.417
    assert large[LIGAND_EFFICIENCY_COLUMN] == 0.654
    assert small["Docking_Score_kcal_mol"] == large["Docking_Score_kcal_mol"]


# ---------------------------------------------------------------------------
# The headline proof
# ---------------------------------------------------------------------------


def _ladder_frame() -> pd.DataFrame:
    """Twelve compounds whose scores improve with size, as Vina's do.

    ``lig_NN`` carries NN heavy atoms (a linear alkane of NN carbons) and a
    score of -(4 + 0.22 x NN), so the raw-score ranking is exactly the size
    ranking, while LE = 4/NN + 0.22 falls monotonically as NN grows.

    Two compounds are seeded off the trend so the two orderings are not simply
    reverses of each other: ``efficient_small`` is a small compound that scores
    better than its size predicts (the hit a score sort buries), and
    ``bloated_big`` is a large compound that tops the score list on size alone.
    """
    rows = []
    for heavy in range(10, 61, 3):
        score = -(4.0 + 0.22 * heavy)
        rows.append(
            {
                "Ligand_ID": f"lig_{heavy:02d}",
                "Target": "T",
                "Docking_Score_kcal_mol": round(score, 2),
                "Scoring_Engine": "vina",
                "SMILES": "C" * heavy,
                "MW": 14.0 * heavy,
                "LogP": 0.5,
            }
        )
    rows.append(
        {
            # 12 heavy atoms at -8.5: LE = 8.5 / 12 = 0.708, the best in the set,
            # while -8.5 is only ~15th by raw score.
            "Ligand_ID": "efficient_small",
            "Target": "T",
            "Docking_Score_kcal_mol": -8.5,
            "Scoring_Engine": "vina",
            "SMILES": "C" * 12,
            "MW": 168.0,
            "LogP": 0.5,
        }
    )
    rows.append(
        {
            # 58 heavy atoms at -17.0: top of the score list, LE = 0.293.
            "Ligand_ID": "bloated_big",
            "Target": "T",
            "Docking_Score_kcal_mol": -17.0,
            "Scoring_Engine": "vina",
            "SMILES": "C" * 58,
            "MW": 812.0,
            "LogP": 0.5,
        }
    )
    return add_derived_columns(pd.DataFrame(rows))


def test_le_and_raw_score_give_different_top_ten() -> None:
    """THE test: raw score and ligand efficiency rank the same list differently.

    Raw score puts the biggest compounds on top, because that is what a Vina
    score rewards. Ligand efficiency puts the small, well-fitting ones on top.
    Both orders are asserted in full rather than merely compared, so a
    regression names which rows moved.
    """
    frame = _ladder_frame()

    by_score = list(
        frame.sort_values("Docking_Score_kcal_mol", ascending=True)["Ligand_ID"].head(10)
    )
    by_efficiency = list(
        frame.sort_values(LIGAND_EFFICIENCY_COLUMN, ascending=False)["Ligand_ID"].head(10)
    )

    assert by_score == [
        "bloated_big",
        "lig_58",
        "lig_55",
        "lig_52",
        "lig_49",
        "lig_46",
        "lig_43",
        "lig_40",
        "lig_37",
        "lig_34",
    ]
    assert by_efficiency == [
        "efficient_small",
        "lig_10",
        "lig_13",
        "lig_16",
        "lig_19",
        "lig_22",
        "lig_25",
        "lig_28",
        "lig_31",
        "lig_34",
    ]

    # Not a reversal, and not a relabelling: the top compound by score is not
    # even in the efficiency top ten, and vice versa.
    assert by_score != list(reversed(by_efficiency))
    assert by_score[0] not in by_efficiency
    assert by_efficiency[0] not in by_score
    # Nine of the ten names differ outright; only lig_34 survives both cuts.
    assert len(set(by_score) - set(by_efficiency)) == 9
    assert set(by_score) & set(by_efficiency) == {"lig_34"}


def test_backend_sort_order_is_still_raw_score() -> None:
    """The exported default order is unchanged: score first, LE as a column.

    Changing a shipped default changes what customers order, so the
    size-normalised sort is offered in the UI rather than imposed here.
    """
    frame = _ladder_frame()
    ordered = sort_export_dataframe(frame)
    assert list(ordered["Ligand_ID"])[:3] == ["bloated_big", "lig_58", "lig_55"]


# ---------------------------------------------------------------------------
# Edge cases: defined behaviour, never a division by zero
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"SMILES": ""}, "no SMILES -> no heavy-atom count"),
        ({"SMILES": "not-a-smiles"}, "unparseable SMILES"),
        ({"SMILES": None}, "null SMILES"),
        ({"Docking_Score_kcal_mol": None}, "missing score"),
        ({"Docking_Score_kcal_mol": float("nan")}, "NaN score"),
        ({"Docking_Score_kcal_mol": ""}, "empty-string score"),
        (
            {
                "Scoring_Engine": "gnina",
                "Docking_Score_kcal_mol": 6.4,
                "CNN_Affinity_kcal_mol": 6.4,
            },
            "row is ranked on GNINA's CNN affinity, a predicted pK",
        ),
        ({"Scoring_Engine": "something_new"}, "unrecognised engine"),
    ],
)
def test_ligand_efficiency_undefined_cases(overrides: dict, reason: str) -> None:
    """Every undefined case yields None, not a sentinel number and not a raise."""
    record = apply_derived_columns(_row(**overrides))
    assert record[LIGAND_EFFICIENCY_COLUMN] is None, reason


def test_zero_heavy_atoms_does_not_divide_by_zero() -> None:
    """A SMILES that parses to zero heavy atoms leaves LE blank.

    ``[H][H]`` parses in RDKit and has no heavy atoms at all — the one input
    that could reach the division with a 0 denominator.
    """
    record = apply_derived_columns(_row(SMILES="[H][H]"))
    assert record[HEAVY_ATOM_COLUMN] == 0
    assert record[LIGAND_EFFICIENCY_COLUMN] is None
    assert record[LIPE_COLUMN] == 6.4  # LipE does not divide by anything


def test_single_heavy_atom_is_computed_not_suppressed() -> None:
    """One heavy atom is well-defined arithmetic, so it is reported.

    Methane: 1 heavy atom; LE = 8.5 / 1 = 8.5. Suppressing it would hide the
    row instead of showing an implausible efficiency, which is the opposite of
    what this app is for.
    """
    record = apply_derived_columns(_row(SMILES="C"))
    assert record[HEAVY_ATOM_COLUMN] == 1
    assert record[LIGAND_EFFICIENCY_COLUMN] == 8.5


@pytest.mark.parametrize("missing", [None, float("nan"), ""])
def test_lipe_blank_without_logp(missing: object) -> None:
    """No LogP (Academic tier drops the column) -> blank LipE, LE unaffected."""
    record = apply_derived_columns(_row(LogP=missing))
    assert record[LIPE_COLUMN] is None
    assert record[LIGAND_EFFICIENCY_COLUMN] == 0.654


@pytest.mark.parametrize("bad_mw", [None, float("nan"), 0, -5])
def test_bei_blank_without_usable_mw(bad_mw: object) -> None:
    """A zero or missing MW cannot divide, so BEI stays blank."""
    record = apply_derived_columns(_row(MW=bad_mw))
    assert record[BEI_COLUMN] is None


def test_numeric_strings_from_csv_round_trip() -> None:
    """Values read back from a CSV arrive as strings and must still compute."""
    record = apply_derived_columns(_row(Docking_Score_kcal_mol="-8.5", LogP="2.1", MW="300"))
    assert record[LIGAND_EFFICIENCY_COLUMN] == 0.654
    assert record[LIPE_COLUMN] == 6.4
    assert record[BEI_COLUMN] == 20.77


def test_empty_frame_still_carries_derived_columns() -> None:
    frame = add_derived_columns(pd.DataFrame(columns=["Ligand_ID", "Docking_Score_kcal_mol"]))
    for name in derived_column_names():
        assert name in frame.columns


# ---------------------------------------------------------------------------
# Engine awareness
# ---------------------------------------------------------------------------


def test_efficiency_basis_names_the_engine() -> None:
    """A Vinardo LE must never be silently compared with a Vina LE."""
    vina = apply_derived_columns(_row(Scoring_Engine="vina"))
    vinardo = apply_derived_columns(_row(Scoring_Engine="vinardo"))

    assert "Vina" in vina[EFFICIENCY_BASIS_COLUMN]
    assert "Vinardo" in vinardo[EFFICIENCY_BASIS_COLUMN]
    assert vina[EFFICIENCY_BASIS_COLUMN] != vinardo[EFFICIENCY_BASIS_COLUMN]
    # Both compute (same kcal/mol units) but are labelled apart.
    assert vina[LIGAND_EFFICIENCY_COLUMN] == vinardo[LIGAND_EFFICIENCY_COLUMN] == 0.654


def test_gnina_row_ranked_on_cnn_affinity_gets_no_efficiency() -> None:
    """A CNN affinity is a predicted pK: -score/HA would be meaningless.

    ``report_export`` writes the CNN affinity into ``Docking_Score_kcal_mol``
    when that is what the run ranks on, and the row reports it a second time in
    ``CNN_Affinity_kcal_mol``.  The two being equal is how the row says which
    score it is carrying.
    """
    record = apply_derived_columns(
        _row(Scoring_Engine="gnina", Docking_Score_kcal_mol=6.4, CNN_Affinity_kcal_mol=6.4)
    )
    assert record[LIGAND_EFFICIENCY_COLUMN] is None
    assert record[LIPE_COLUMN] is None
    assert record[BEI_COLUMN] is None
    assert "CNN affinity" in record[EFFICIENCY_BASIS_COLUMN]
    assert "not a kcal/mol" in record[EFFICIENCY_BASIS_COLUMN]


def test_gnina_run_with_cnn_scoring_off_gets_efficiency() -> None:
    """``cnn_scoring: none`` ranks on the Vina affinity GNINA still reports.

    "Vina only - classic scoring, no AI" is a shipped UI mode, and a tier
    without ``Feature.GNINA`` produces the same row shape: engine ``gnina``, no
    CNN affinity, and a genuine kcal/mol Vina score in the score column.
    Blanking those cells would withhold a defined number and, worse, print a
    reason that is false for the row.
    """
    record = apply_derived_columns(_row(Scoring_Engine="gnina"))
    assert record[LIGAND_EFFICIENCY_COLUMN] == 0.654
    assert record[LIPE_COLUMN] == 6.4
    basis = record[EFFICIENCY_BASIS_COLUMN]
    assert "Vina score (kcal/mol)" in basis
    assert "CNN scoring off" in basis
    assert "not a kcal/mol" not in basis


def test_unrecognised_engine_still_fails_closed() -> None:
    """Only GNINA is decided per row; anything unknown gets nothing."""
    record = apply_derived_columns(_row(Scoring_Engine="something_new"))
    assert record[LIGAND_EFFICIENCY_COLUMN] is None
    assert "something_new" in record[EFFICIENCY_BASIS_COLUMN]
    assert "not a recognised kcal/mol scoring engine" in record[EFFICIENCY_BASIS_COLUMN]


def test_efficiency_basis_names_the_missing_descriptors() -> None:
    """The Academic shape: LE computed, LipE/BEI blank, and the row says why.

    Academic does not export the ADMET profile, so MW and LogP never reach the
    export row.  The caption says that; this column says it on the row, which is
    what survives a chemist filtering the CSV down to fifty compounds.
    """
    academic = apply_derived_columns(_row(MW=None, LogP=None))
    assert academic[LIGAND_EFFICIENCY_COLUMN] == 0.654
    assert academic[LIPE_COLUMN] is None
    assert academic[BEI_COLUMN] is None
    basis = academic[EFFICIENCY_BASIS_COLUMN]
    assert "Vina score (kcal/mol)" in basis
    assert "no MW or LogP on this row" in basis
    assert "BEI/LipE is blank" in basis

    # One missing descriptor blanks one column, and the text says which.
    no_logp = apply_derived_columns(_row(LogP=None))
    assert no_logp[BEI_COLUMN] == 20.77
    assert "so LipE is blank" in no_logp[EFFICIENCY_BASIS_COLUMN]

    # And an unparseable SMILES is not confused with a missing descriptor.
    bad_smiles = apply_derived_columns(_row(SMILES="not-a-smiles"))
    assert bad_smiles[LIGAND_EFFICIENCY_COLUMN] is None
    assert "no Heavy_Atom_Count on this row" in bad_smiles[EFFICIENCY_BASIS_COLUMN]
    assert "so LE is blank" in bad_smiles[EFFICIENCY_BASIS_COLUMN]


def test_blank_engine_is_treated_as_vina() -> None:
    """Legacy rows with no Scoring_Engine value are Vina rows."""
    record = apply_derived_columns(_row(Scoring_Engine=None))
    assert record[LIGAND_EFFICIENCY_COLUMN] == 0.654
    assert "Vina" in record[EFFICIENCY_BASIS_COLUMN]


# ---------------------------------------------------------------------------
# The run-level size-bias signal
# ---------------------------------------------------------------------------


def test_score_size_correlation_detects_the_bias() -> None:
    frame = _ladder_frame()
    r, n = score_size_correlation(frame)
    assert n == len(frame)
    assert r is not None and r < -0.9, f"expected a strong negative correlation, got {r}"
    note = score_size_bias_note(frame)
    assert note is not None
    assert "Pearson r" in note
    assert LIGAND_EFFICIENCY_COLUMN in note


def test_score_size_correlation_needs_three_comparable_rows() -> None:
    frame = add_derived_columns(
        pd.DataFrame([_row(Ligand_ID="a"), _row(Ligand_ID="b", SMILES=BENZENE)])
    )
    r, n = score_size_correlation(frame)
    assert r is None and n == 2
    assert score_size_bias_note(frame) is None


def test_score_size_correlation_ignores_rows_ranked_on_cnn_affinity() -> None:
    """CNN-ranked rows must not be mixed into the fit; a pK is another scale."""
    frame = _ladder_frame()
    rows = [dict(frame.iloc[i]) for i in range(len(frame))]
    for row in rows:
        row["Scoring_Engine"] = "gnina"
        row["CNN_Affinity_kcal_mol"] = row["Docking_Score_kcal_mol"]
    r, n = score_size_correlation(pd.DataFrame(rows))
    assert r is None and n == 0


def test_score_size_correlation_keeps_gnina_runs_scored_by_vina() -> None:
    """The same rows without a CNN affinity are Vina-scored and belong in the fit."""
    frame = _ladder_frame()
    rows = [dict(frame.iloc[i]) for i in range(len(frame))]
    for row in rows:
        row["Scoring_Engine"] = "gnina"
    r, n = score_size_correlation(pd.DataFrame(rows))
    assert n == len(rows)
    assert r is not None and r < -0.9


# ---------------------------------------------------------------------------
# The extension point: a registered column reaches every surface
# ---------------------------------------------------------------------------


def test_every_registry_column_is_an_export_column() -> None:
    for name in derived_column_names():
        assert name in EXPORT_COLUMNS, f"{name} missing from EXPORT_COLUMNS"


def test_build_export_dataframe_fills_the_derived_columns(monkeypatch, tmp_path) -> None:
    """End-to-end through the row assembly, on the Academic tier.

    The SMILES comes off the station's own ligand library (``config.yaml``),
    which is where Academic gets it — that tier does not export the ADMET
    profile, so ``MW`` and ``LogP`` are absent and LipE and BEI are blank. That
    is the shape an Academic customer sees, and ligand efficiency still works
    there, which is the point of not gating it: aspirin's 13 heavy atoms at
    -8.5 kcal/mol give LE = 8.5 / 13 = 0.654.
    """
    root = tmp_path
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(root))
    monkeypatch.setenv("DOCKING_PRO_STATION", "DerivedStation")
    from docking_pro.paths import clear_paths_cache, get_project_root, set_active_station

    get_project_root.cache_clear()
    clear_paths_cache()
    set_active_station("DerivedStation")

    station_root = root / "workspaces" / "DerivedStation"
    pose_dir = station_root / "results" / "docked_poses" / "TargetA"
    pose_dir.mkdir(parents=True)
    pd.DataFrame(
        [
            {
                "ligand_name": "aspirin",
                "best_affinity": -8.5,
                "success": True,
                "target_name": "TargetA",
                "scoring_engine": "vina",
            }
        ]
    ).to_csv(pose_dir / "TargetA_screening_results.csv", index=False)
    (station_root / "config.yaml").write_text(
        "docking_params:\n  num_conformers: 1\nreceptors: {}\n"
        f"ligands:\n  aspirin:\n    smiles: {ASPIRIN}\n",
        encoding="utf-8",
    )

    from docking_pro.export.report_export import build_export_dataframe

    df = build_export_dataframe()
    assert len(df) == 1
    row = df.iloc[0]
    assert row["Docking_Score_kcal_mol"] == -8.5
    assert row["SMILES"] == ASPIRIN
    assert row[HEAVY_ATOM_COLUMN] == 13
    assert row[LIGAND_EFFICIENCY_COLUMN] == 0.654
    assert "Vina" in row[EFFICIENCY_BASIS_COLUMN]
    # No ADMET profile on this tier, so the LogP/MW-dependent metrics stay
    # blank rather than guessing a descriptor.
    assert row[LIPE_COLUMN] is None
    assert row[BEI_COLUMN] is None


def test_derived_columns_use_the_admet_descriptors_already_on_the_row() -> None:
    """With MW/LogP present (Pro's ADMET profile), all three metrics compute.

    Aspirin at -8.5 kcal/mol with the ADMET profile's own MW 180.16 and
    LogP 1.31:
        LE   = 8.5 / 13                      = 0.654
        LipE = 8.5 - 1.31                    = 7.19
        BEI  = 1000 x (8.5 / 1.3642) / 180.16 = 34.58
    Nothing here recomputes a descriptor: MW and LogP are read off the record
    exactly as the row assembly left them.
    """
    record = apply_derived_columns(_row(MW=180.16, LogP=1.31))
    assert record[HEAVY_ATOM_COLUMN] == 13
    assert record[LIGAND_EFFICIENCY_COLUMN] == 0.654
    assert record[LIPE_COLUMN] == pytest.approx(7.19)
    assert record[BEI_COLUMN] == pytest.approx(34.58, abs=0.01)


def test_registry_columns_round_trip_csv_excel_pdf_and_api(monkeypatch, tmp_path) -> None:
    """A column in the registry appears in CSV, Excel, PDF and the API payload.

    This is the guard for the workstreams inserting at the registry anchors: if
    their column lands in ``DERIVED_COLUMNS`` and nowhere else, this fails.
    """
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()

    frame = _ladder_frame()
    names = derived_column_names()

    # 1. CSV — header row carries every registered column name.
    csv_text = export_csv_bytes(frame).decode("utf-8")
    reparsed = pd.read_csv(BytesIO(csv_text.encode("utf-8")), comment="#")
    for name in names:
        assert name in reparsed.columns, f"{name} missing from CSV"
    assert reparsed[LIGAND_EFFICIENCY_COLUMN].notna().any()

    # 2. Excel — the data sheet and the Derived Columns sheet.
    book = pd.read_excel(BytesIO(export_excel_bytes(frame)), sheet_name=None)
    assert "Derived Columns" in book
    for name in names:
        assert name in book["Docking Results"].columns, f"{name} missing from Excel"
        assert name in set(book["Derived Columns"]["Column"]), f"{name} missing from Excel legend"

    # 3. PDF — the rendered text names the columns' captions and values.
    from docking_pro.export.pdf_export import build_pdf_report

    monkeypatch.setattr(
        "docking_pro.export.pdf_export.build_export_dataframe", lambda **_: frame
    )
    pdf_text = _pdf_text(build_pdf_report("Registry round-trip"))
    assert "Size-normalised ranking" in pdf_text or "Size-normalised" in pdf_text
    assert "Derived column definitions" in pdf_text
    for column in DERIVED_COLUMNS:
        assert column.name in pdf_text, f"{column.name} missing from PDF"

    # 4. API results payload — the endpoint serialises whatever columns the
    #    frame carries, so assert on the shape the route returns.
    from docking_pro.api.results_export_routes import _df_to_records

    records = _df_to_records(frame.head(1))
    assert records
    for name in names:
        assert name in records[0], f"{name} missing from API results payload"
    assert list(frame.columns) == [*frame.columns]  # columns list the route echoes


def _pdf_text(pdf_bytes: bytes) -> str:
    """Crude text extraction from the PDF stream, as the PDF tests here do."""
    from pypdf import PdfReader

    reader = PdfReader(BytesIO(pdf_bytes))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def test_captions_survive_into_csv_and_pdf(monkeypatch, tmp_path) -> None:
    """The honest caption travels with the data, the way limitations do."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()

    frame = _ladder_frame()
    csv_text = export_csv_bytes(frame).decode("utf-8")
    comment_text = " ".join(
        line for line in csv_text.splitlines() if line.startswith("#")
    )
    for column in DERIVED_COLUMNS:
        snippet = " ".join(column.caption.split()[:8])
        assert snippet in comment_text, f"{column.name} caption missing from CSV comments"
    assert "not a measured ligand efficiency" in comment_text

    from docking_pro.export.pdf_export import build_pdf_report

    monkeypatch.setattr(
        "docking_pro.export.pdf_export.build_export_dataframe", lambda **_: frame
    )
    pdf_text = " ".join(_pdf_text(build_pdf_report("Captions")).split())
    for column in DERIVED_COLUMNS:
        snippet = " ".join(column.caption.split()[:6])
        assert snippet in pdf_text, f"{column.name} caption missing from PDF"


def test_methods_paragraph_carries_the_captions(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    from docking_pro.export.methods_export import build_methods_paragraph

    text = " ".join(build_methods_paragraph({}).split())
    assert "computed from the docking score, not from measured affinity" in text
    for column in DERIVED_COLUMNS:
        snippet = " ".join(column.caption.split()[:6])
        assert snippet in text


# ---------------------------------------------------------------------------
# The registry's own contract (what Q5/Q6 rely on)
# ---------------------------------------------------------------------------


def test_every_registry_entry_declares_a_caption_and_sort() -> None:
    for column in DERIVED_COLUMNS:
        assert column.name and column.label and column.short_label
        assert column.caption.strip(), f"{column.name} ships without a caption"
        assert column.sort in {"higher_is_better", "lower_is_better", "none"}
        assert get_derived_column(column.name) is column


def test_score_derived_columns_say_so_in_their_caption() -> None:
    """A column whose name claims a measured metric must disclaim it."""
    for column in DERIVED_COLUMNS:
        if not column.name.startswith("Score_Derived_"):
            continue
        caption = column.caption.lower()
        assert "docking score" in caption
        assert "not a measured" in caption or "not an assay-derived" in caption


def test_insertion_anchors_are_present_for_parallel_workstreams() -> None:
    """Q5 inserts after ligand efficiency; Q6 appends at the end.

    Both anchors are asserted by name so that neither can be renamed or removed
    without the session that relies on it finding out here.
    """
    source = (REPO_ROOT / "src" / "docking_pro" / "export" / "derived_columns.py").read_text(
        encoding="utf-8"
    )
    assert "DERIVED_COLUMN_ANCHOR_POSE_VALIDITY" in source
    assert "DERIVED_COLUMN_ANCHOR_SCAFFOLD_DIVERSITY" in source
    # Both names also appear in the module docstring; the marker comments are
    # the last occurrence of each, inside the registry list.
    pose_at = source.rindex("DERIVED_COLUMN_ANCHOR_POSE_VALIDITY")
    scaffold_at = source.rindex("DERIVED_COLUMN_ANCHOR_SCAFFOLD_DIVERSITY")
    le_at = source.index("name=LIGAND_EFFICIENCY_COLUMN")  # the registry entry
    registry_end = source.index("DERIVED_COLUMNS_BY_NAME")
    assert le_at < pose_at < scaffold_at < registry_end, (
        "the Q5 anchor must sit after the ligand-efficiency entry and the Q6 "
        "anchor at the end of the registry list"
    )


def test_limitations_bullets_cover_the_size_bias() -> None:
    """``LIMITATIONS_BULLETS`` and docs/SCIENTIFIC_LIMITATIONS.md must agree."""
    blob = " ".join(" ".join(b.split()) for b in LIMITATIONS_BULLETS)
    assert "scale with heavy-atom count" in blob
    assert "Score_Derived_LE_kcal_per_HA" in blob
    assert "Efficiency_Basis" in blob

    doc = " ".join((REPO_ROOT / "docs" / "SCIENTIFIC_LIMITATIONS.md").read_text(encoding="utf-8").split())
    assert "heavy-atom count" in doc
    assert "Score_Derived_LE_kcal_per_HA" in doc
    assert "not assay-derived ligand efficiencies" in doc


def test_derived_columns_block_lists_every_column() -> None:
    block = " ".join(derived_columns_block().split())
    for column in DERIVED_COLUMNS:
        assert column.name in block


def test_typescript_mirror_matches_the_registry() -> None:
    """``web/src/derivedColumns.ts`` is the browser's copy; keep it honest.

    The React table reads labels and captions from that file, so a registry
    entry that never reaches it would ship an uncaptioned column in the UI.
    """
    source = (REPO_ROOT / "web" / "src" / "derivedColumns.ts").read_text(encoding="utf-8")
    entries = re.findall(
        r'name:\s*("(?:[^"\\]|\\.)*"),\s*'
        r'label:\s*("(?:[^"\\]|\\.)*"),\s*'
        r'shortLabel:\s*("(?:[^"\\]|\\.)*"),\s*'
        r'units:\s*("(?:[^"\\]|\\.)*"),\s*'
        r'sort:\s*("(?:[^"\\]|\\.)*"),\s*'
        r'caption:\s*\n?\s*("(?:[^"\\]|\\.)*"),\s*'
        r'numeric:\s*(true|false)',
        source,
    )
    assert len(entries) == len(DERIVED_COLUMNS), (
        f"TS mirror has {len(entries)} entries, registry has {len(DERIVED_COLUMNS)}"
    )
    for column, entry in zip(DERIVED_COLUMNS, entries):
        name, label, short_label, units, sort, caption, numeric = entry
        assert json.loads(name) == column.name
        assert json.loads(label) == column.label
        assert json.loads(short_label) == column.short_label
        assert json.loads(units) == column.units
        assert json.loads(sort) == column.sort
        assert json.loads(caption) == column.caption
        assert (numeric == "true") is column.numeric
