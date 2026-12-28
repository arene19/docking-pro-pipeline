"""What happens to a lab's existing results when the descriptor basis changes.

``results/admet_profile.csv`` accumulates across runs. The moment descriptors
moved from the pH-7.4 species to the parent compound, that file could hold rows
from both bases in the same columns -- and it looks internally consistent while
it does, so a lab head ranking the whole file by ``Score_Derived_LipE`` would be
comparing two different quantities without any sign of it. That is a worse
failure than the defect it came from, so it is handled in three places:

1. a cached row is keyed on the DOCKED species, and a row with no
   ``Docked_SMILES`` predates the change, so it misses the cache and is
   recomputed when that ligand is next docked;
2. every row carries ``Descriptor_Basis``, surfaced per row by
   ``Efficiency_Basis`` (``tests/test_descriptor_basis.py``);
3. a run whose merged frame still holds both bases records a caveat, which
   ``build_run_caveats`` carries into the PDF, CSV, Excel and methods text.

Existing results are NOT recomputed in place. A compound the lab re-docks is
refreshed; one it does not re-dock keeps its old numbers and says so.
"""

from __future__ import annotations

import pandas as pd
import pytest

from docking_pro.pipeline.analysis import (
    admet_cache_keys,
    compute_admet_profile,
    mixed_descriptor_basis_warning,
)

ASPIRIN = "CC(=O)Oc1ccccc1C(=O)O"
ASPIRIN_ANION = "CC(=O)Oc1ccccc1C(=O)[O-]"


def _legacy_row(name: str = "aspirin") -> dict:
    """A row as written before the change: SMILES is the docked ion, no basis."""
    return {
        "Name": name,
        "SMILES": ASPIRIN_ANION,
        "MW": 179.15,
        "LogP": -0.025,
        "HBD": 0,
    }


# ---------------------------------------------------------------------------
# The cache key
# ---------------------------------------------------------------------------


def test_the_cache_is_keyed_on_the_docked_species() -> None:
    """Not on ``SMILES``: that is the parent now, and never equals the ion."""
    frame = compute_admet_profile(
        {"aspirin": ASPIRIN_ANION}, parent_smiles={"aspirin": ASPIRIN}
    )
    assert admet_cache_keys(frame) == {"aspirin": ASPIRIN_ANION}


def test_keying_on_smiles_would_have_recomputed_every_ligand() -> None:
    """The regression this guards: the parent never matches what is docked."""
    frame = compute_admet_profile(
        {"aspirin": ASPIRIN_ANION}, parent_smiles={"aspirin": ASPIRIN}
    )
    naive = dict(zip(frame["Name"].astype(str), frame["SMILES"].astype(str)))
    assert naive["aspirin"] != ASPIRIN_ANION
    assert admet_cache_keys(frame)["aspirin"] == ASPIRIN_ANION


def test_a_legacy_row_misses_the_cache_so_it_is_recomputed() -> None:
    assert admet_cache_keys(pd.DataFrame([_legacy_row()])) == {}


def test_a_mixed_frame_caches_only_the_rows_with_a_recorded_basis() -> None:
    new = compute_admet_profile(
        {"aspirin": ASPIRIN_ANION}, parent_smiles={"aspirin": ASPIRIN}
    )
    merged = pd.concat([pd.DataFrame([_legacy_row("warfarin")]), new], ignore_index=True)
    assert admet_cache_keys(merged) == {"aspirin": ASPIRIN_ANION}


@pytest.mark.parametrize("frame", [None, pd.DataFrame()])
def test_an_absent_cache_is_empty_not_an_error(frame) -> None:
    assert admet_cache_keys(frame) == {}


# ---------------------------------------------------------------------------
# The file-level caveat
# ---------------------------------------------------------------------------


def test_a_single_basis_frame_raises_no_caveat() -> None:
    frame = compute_admet_profile(
        {"aspirin": ASPIRIN_ANION}, parent_smiles={"aspirin": ASPIRIN}
    )
    assert mixed_descriptor_basis_warning(frame) is None


def test_an_all_legacy_frame_raises_no_caveat() -> None:
    """Nothing is mixed yet, and every row already reads as unrecorded."""
    assert mixed_descriptor_basis_warning(pd.DataFrame([_legacy_row()])) is None


def test_a_mixed_frame_says_so_and_counts_the_stale_rows() -> None:
    new = compute_admet_profile(
        {"aspirin": ASPIRIN_ANION}, parent_smiles={"aspirin": ASPIRIN}
    )
    merged = pd.concat(
        [pd.DataFrame([_legacy_row("warfarin"), _legacy_row("ibuprofen")]), new],
        ignore_index=True,
    )
    warning = mixed_descriptor_basis_warning(merged)
    assert warning is not None
    assert warning.startswith("2 of 3 row(s) in results/admet_profile.csv")
    assert "are not recomputed by this run" in warning
    assert "Do not rank the whole file by Score_Derived_LipE across both" in warning


def test_the_caveat_names_what_a_lab_must_do() -> None:
    new = compute_admet_profile(
        {"aspirin": ASPIRIN_ANION}, parent_smiles={"aspirin": ASPIRIN}
    )
    merged = pd.concat([pd.DataFrame([_legacy_row("warfarin")]), new], ignore_index=True)
    warning = mixed_descriptor_basis_warning(merged)
    assert "re-dock the affected compounds to refresh them" in warning
    assert "compare only within one Efficiency_Basis" in warning


@pytest.mark.parametrize("frame", [None, pd.DataFrame()])
def test_no_caveat_for_an_absent_frame(frame) -> None:
    assert mixed_descriptor_basis_warning(frame) is None
