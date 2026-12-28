"""A lapsed licence must not destroy the lab's own results (F5).

``sanitize_tier_artifacts()`` used to delete ``results/admet_profile.csv`` and
rewrite every ``*_screening_results.csv`` in the station with the GNINA/CNN
columns dropped. It runs at UI boot, at API boot and at every ``run_pipeline()``
entry, so a lab whose Pro licence lapsed lost the cumulative campaign table it
had paid to produce by doing nothing but opening the app — no warning, no copy.

Gating *access* to a paid feature is the product. Deleting results the customer
already produced is not.
"""

from __future__ import annotations

import pandas as pd
import pytest


@pytest.fixture(autouse=True)
def _no_baked_build_marker(monkeypatch):
    """Model a dev/CI build: the release smoke suite runs inside the customer image."""
    from docking_pro.licensing import license_manager

    monkeypatch.setattr(license_manager, "_build_mode_marker_paths", lambda: ())


def _lapsed_pro_station(monkeypatch, tmp_path):
    """A station holding two Pro-era runs, on a tier that has lapsed to Academic."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    monkeypatch.delenv("DOCKING_PRO_PURGE_PAID_ARTIFACTS", raising=False)
    from docking_pro.paths import clear_paths_cache, rel

    clear_paths_cache()
    csv_path = rel("results", "docked_poses", "EGFR", "EGFR_screening_results.csv")
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        [
            {
                "run_id": "run_2026-11-02_pro",
                "ligand_name": "gefitinib",
                "best_affinity": -8.5,
                "best_cnn_score": 0.82,
                "best_cnn_affinity": -9.1,
            },
            {
                "run_id": "run_2026-11-09_pro",
                "ligand_name": "erlotinib",
                "best_affinity": -8.1,
                "best_cnn_score": 0.77,
                "best_cnn_affinity": -8.9,
            },
        ]
    ).to_csv(csv_path, index=False)
    admet = rel("results", "admet_profile.csv")
    pd.DataFrame([{"Name": "gefitinib", "SMILES": "C", "MW": 446.9}]).to_csv(admet, index=False)
    return csv_path, admet


def test_lapsed_tier_keeps_the_cumulative_screening_columns(monkeypatch, tmp_path) -> None:
    from docking_pro.licensing.tier_manager import sanitize_tier_artifacts

    csv_path, _ = _lapsed_pro_station(monkeypatch, tmp_path)
    before = pd.read_csv(csv_path)

    sanitize_tier_artifacts()

    after = pd.read_csv(csv_path)
    assert list(after.columns) == list(before.columns)
    assert len(after) == 2
    assert after["best_cnn_score"].tolist() == [0.82, 0.77]
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()


def test_lapsed_tier_keeps_the_admet_profile(monkeypatch, tmp_path) -> None:
    from docking_pro.licensing.tier_manager import sanitize_tier_artifacts

    _, admet = _lapsed_pro_station(monkeypatch, tmp_path)
    before = admet.read_bytes()

    sanitize_tier_artifacts()

    assert admet.is_file(), "a lapsed licence deleted the lab's ADMET profile"
    assert admet.read_bytes() == before
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()


def test_withheld_artifacts_are_reported_without_being_touched(monkeypatch, tmp_path) -> None:
    """The disclosure path is read-only: it names the files, it does not move them."""
    from docking_pro.licensing.tier_manager import withheld_tier_artifacts

    csv_path, admet = _lapsed_pro_station(monkeypatch, tmp_path)
    before = (csv_path.read_bytes(), admet.read_bytes())

    withheld = withheld_tier_artifacts()

    assert {path.name for path in withheld} == {
        "admet_profile.csv",
        "EGFR_screening_results.csv",
    }
    assert (csv_path.read_bytes(), admet.read_bytes()) == before
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()


def test_purge_opt_in_keeps_a_copy_before_removing_anything(monkeypatch, tmp_path) -> None:
    """``DOCKING_PRO_PURGE_PAID_ARTIFACTS=1`` quarantines first, then removes."""
    from docking_pro.licensing.tier_manager import sanitize_tier_artifacts

    csv_path, admet = _lapsed_pro_station(monkeypatch, tmp_path)
    monkeypatch.setenv("DOCKING_PRO_PURGE_PAID_ARTIFACTS", "1")
    from docking_pro.paths import clear_paths_cache, rel

    sanitize_tier_artifacts()

    assert not admet.exists()
    assert "best_cnn_score" not in pd.read_csv(csv_path).columns
    quarantine = rel("results", "tier_quarantine")
    copies = sorted(path.name for path in quarantine.rglob("*.csv"))
    assert copies == ["EGFR_screening_results.csv", "admet_profile.csv"]
    kept = pd.read_csv(next(quarantine.rglob("EGFR_screening_results.csv")))
    assert kept["best_cnn_score"].tolist() == [0.82, 0.77]
    clear_paths_cache()


def test_pro_tier_is_untouched(monkeypatch, tmp_path) -> None:
    from docking_pro.licensing.tier_manager import sanitize_tier_artifacts

    csv_path, admet = _lapsed_pro_station(monkeypatch, tmp_path)
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    before = (csv_path.read_bytes(), admet.read_bytes())

    sanitize_tier_artifacts()

    assert (csv_path.read_bytes(), admet.read_bytes()) == before
    from docking_pro.paths import clear_paths_cache

    clear_paths_cache()


def test_orchestrator_does_not_unlink_the_admet_profile() -> None:
    """``run_pipeline`` had its own purge, past the one in ``sanitize_tier_artifacts``.

    It only fires inside a real docking run, so this guards the source: the
    orchestrator may stop *writing* ADMET rows on a lapsed tier, never delete the
    profile the lab already has.
    """
    from pathlib import Path

    import docking_pro.pipeline.orchestrator as orchestrator

    source = Path(orchestrator.__file__).read_text(encoding="utf-8")
    assert "admet_csv.unlink" not in source
