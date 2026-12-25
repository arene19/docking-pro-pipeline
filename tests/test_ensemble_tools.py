"""Tests for ensemble result collapse.

The fixture used throughout is three receptor frames with known per-frame
scores, so every expectation below is arithmetic on those three numbers.
"""

from __future__ import annotations

import pandas as pd
import pytest

from docking_pro.chemistry.ensemble_tools import (
    DEFAULT_ENSEMBLE_AGGREGATION,
    ENSEMBLE_AGGREGATIONS,
    collapse_ensemble_screening_results,
    ensemble_aggregation_caption,
    normalize_ensemble_aggregation,
)


def three_frame_fixture() -> pd.DataFrame:
    """lig1 scores -7.0 / -8.5 / -9.5, lig2 scores -6.0 / -6.5 / -7.0.

    lig1: best -9.5, worst -7.0, mean (-7.0 + -8.5 + -9.5)/3 = -8.333..., spread 2.5
    lig2: best -7.0, worst -6.0, mean (-6.0 + -6.5 + -7.0)/3 = -6.5,      spread 1.0
    """
    return pd.DataFrame(
        [
            {"ligand_name": "lig1", "best_affinity": -7.0, "ensemble_member": "frame_a"},
            {"ligand_name": "lig1", "best_affinity": -8.5, "ensemble_member": "frame_b"},
            {"ligand_name": "lig1", "best_affinity": -9.5, "ensemble_member": "frame_c"},
            {"ligand_name": "lig2", "best_affinity": -6.0, "ensemble_member": "frame_a"},
            {"ligand_name": "lig2", "best_affinity": -6.5, "ensemble_member": "frame_b"},
            {"ligand_name": "lig2", "best_affinity": -7.0, "ensemble_member": "frame_c"},
        ]
    )


def _row(frame: pd.DataFrame, ligand: str) -> pd.Series:
    return frame[frame["ligand_name"] == ligand].iloc[0]


def test_default_aggregation_is_mean_not_best() -> None:
    """Best-of-N inflates the score, so the default had to stop being 'best'."""
    assert DEFAULT_ENSEMBLE_AGGREGATION == "mean"
    assert normalize_ensemble_aggregation(None) == "mean"
    assert set(ENSEMBLE_AGGREGATIONS) == {"best", "mean", "worst"}


def test_unknown_aggregation_is_refused() -> None:
    with pytest.raises(ValueError, match="Unknown ensemble frame aggregation"):
        normalize_ensemble_aggregation("median")


def test_collapse_best_selects_the_best_frame() -> None:
    """best: lig1 -> -9.5 (frame_c), lig2 -> -7.0 (frame_c)."""
    collapsed = collapse_ensemble_screening_results(three_frame_fixture(), scoring="best")
    assert len(collapsed) == 2
    assert _row(collapsed, "lig1")["best_affinity"] == pytest.approx(-9.5)
    assert _row(collapsed, "lig1")["ensemble_member"] == "frame_c"
    assert _row(collapsed, "lig2")["best_affinity"] == pytest.approx(-7.0)
    assert _row(collapsed, "lig2")["ensemble_member"] == "frame_c"


def test_collapse_worst_selects_the_worst_frame() -> None:
    """worst: lig1 -> -7.0 (frame_a), lig2 -> -6.0 (frame_a)."""
    collapsed = collapse_ensemble_screening_results(three_frame_fixture(), scoring="worst")
    assert _row(collapsed, "lig1")["best_affinity"] == pytest.approx(-7.0)
    assert _row(collapsed, "lig1")["ensemble_member"] == "frame_a"
    assert _row(collapsed, "lig2")["best_affinity"] == pytest.approx(-6.0)
    assert _row(collapsed, "lig2")["ensemble_member"] == "frame_a"


def test_collapse_mean_reports_the_mean_and_keeps_the_nearest_frame() -> None:
    """mean: lig1 -> (-7.0 + -8.5 + -9.5)/3 = -8.3333, lig2 -> -6.5.

    The retained pose is the frame nearest that mean — frame_b for both (-8.5 is
    0.1667 from lig1's mean; -6.5 is exactly lig2's mean) — and that frame's own
    score stays in ensemble_frame_score, so the pose file and the headline
    number can both be checked.
    """
    collapsed = collapse_ensemble_screening_results(three_frame_fixture(), scoring="mean")
    lig1 = _row(collapsed, "lig1")
    lig2 = _row(collapsed, "lig2")
    assert lig1["best_affinity"] == pytest.approx((-7.0 + -8.5 + -9.5) / 3)
    assert lig2["best_affinity"] == pytest.approx(-6.5)
    assert lig1["ensemble_member"] == "frame_b"
    assert lig1["ensemble_frame_score"] == pytest.approx(-8.5)
    assert lig2["ensemble_member"] == "frame_b"
    assert lig2["ensemble_frame_score"] == pytest.approx(-6.5)


def test_mean_is_between_worst_and_best() -> None:
    """The three modes bracket each other, which is the whole point of exposing them."""
    frame = three_frame_fixture()
    best = _row(collapse_ensemble_screening_results(frame, scoring="best"), "lig1")
    mean = _row(collapse_ensemble_screening_results(frame, scoring="mean"), "lig1")
    worst = _row(collapse_ensemble_screening_results(frame, scoring="worst"), "lig1")
    assert best["best_affinity"] < mean["best_affinity"] < worst["best_affinity"]


@pytest.mark.parametrize("mode", ["best", "mean", "worst"])
def test_every_mode_reports_spread_frames_and_its_own_name(mode: str) -> None:
    """The headline score never ships without the frame disagreement behind it.

    Spread: lig1 = -7.0 - -9.5 = 2.5, lig2 = -6.0 - -7.0 = 1.0. Three frames each.
    """
    collapsed = collapse_ensemble_screening_results(three_frame_fixture(), scoring=mode)
    lig1 = _row(collapsed, "lig1")
    assert lig1["ensemble_score_spread"] == pytest.approx(2.5)
    assert lig1["ensemble_frames_docked"] == 3
    assert lig1["ensemble_aggregation"] == mode
    assert _row(collapsed, "lig2")["ensemble_score_spread"] == pytest.approx(1.0)


def test_cnn_affinity_direction_is_respected() -> None:
    """GNINA CNN pK is higher-is-better: best is the largest, worst the smallest.

    lig1 CNN 5.0 / 6.0 / 7.0 -> best 7.0, worst 5.0, mean 6.0, spread 2.0.
    """
    frame = pd.DataFrame(
        [
            {
                "ligand_name": "lig1",
                "best_affinity": -7.0,
                "best_cnn_affinity": cnn,
                "ensemble_member": label,
            }
            for cnn, label in ((5.0, "frame_a"), (6.0, "frame_b"), (7.0, "frame_c"))
        ]
    )
    best = collapse_ensemble_screening_results(frame, scoring="best", scoring_engine="gnina")
    worst = collapse_ensemble_screening_results(frame, scoring="worst", scoring_engine="gnina")
    mean = collapse_ensemble_screening_results(frame, scoring="mean", scoring_engine="gnina")
    assert best.iloc[0]["best_cnn_affinity"] == pytest.approx(7.0)
    assert worst.iloc[0]["best_cnn_affinity"] == pytest.approx(5.0)
    assert mean.iloc[0]["best_cnn_affinity"] == pytest.approx(6.0)
    assert best.iloc[0]["ensemble_score_spread"] == pytest.approx(2.0)


def test_single_frame_collapses_to_itself_with_zero_spread() -> None:
    frame = pd.DataFrame(
        [{"ligand_name": "lig1", "best_affinity": -8.0, "ensemble_member": "frame_a"}]
    )
    for mode in ENSEMBLE_AGGREGATIONS:
        collapsed = collapse_ensemble_screening_results(frame, scoring=mode)
        assert collapsed.iloc[0]["best_affinity"] == pytest.approx(-8.0)
        assert collapsed.iloc[0]["ensemble_score_spread"] == pytest.approx(0.0)
        assert collapsed.iloc[0]["ensemble_frames_docked"] == 1


def test_empty_and_missing_inputs_are_passed_through() -> None:
    assert collapse_ensemble_screening_results(None).empty
    assert collapse_ensemble_screening_results(pd.DataFrame()).empty


def test_caption_names_what_the_headline_score_actually_is() -> None:
    assert "best of N" in ensemble_aggregation_caption("best")
    assert "mean across receptor frames" in ensemble_aggregation_caption("mean")
    assert "worst of N" in ensemble_aggregation_caption("worst")
    for mode in ENSEMBLE_AGGREGATIONS:
        assert "ensemble_score_spread" in ensemble_aggregation_caption(mode)
