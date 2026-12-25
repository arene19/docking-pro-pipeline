"""Tier gating for Vinardo and consensus scoring (Pro+).

Matches the style of ``tests/test_dry_run_tier.py`` and
``tests/test_tier_manager.py``: Academic must be refused at the dry run, at the
tier limits, and at the orchestrator's own guard — not merely hidden in the UI.
"""

from __future__ import annotations

import pytest

from docking_pro.licensing.tier_manager import (
    Feature,
    ProductTier,
    TierManager,
    _PRO_FEATURES,
)
from docking_pro.pipeline.dry_run import validate_pipeline_config
from docking_pro.workflow.complexity_estimate import estimate_run_complexity


BASE_CONFIG = {
    "ligands": {"aspirin": {"smiles": "CC(=C)OC(=O)C1=CC=CC=C1C(=O)O", "active": True}},
    "receptors": {
        "T1": {
            "pdb_id": "6WV3",
            "chain": "A",
            "active": True,
            "native_ligand_resname": "SWF",
        }
    },
    "workflow": {},
}


def _config(**docking_params) -> dict:
    config = {key: dict(value) for key, value in BASE_CONFIG.items()}
    config["docking_params"] = dict(docking_params)
    return config


@pytest.fixture(autouse=True)
def _no_baked_build_marker(monkeypatch):
    """Model a dev/CI build, as tests/test_tier_manager.py does."""
    from docking_pro.licensing import license_manager

    monkeypatch.setattr(license_manager, "_build_mode_marker_paths", lambda: ())


# --------------------------------------------------------------------------
# the feature gate itself
# --------------------------------------------------------------------------


def test_consensus_scoring_is_a_pro_feature() -> None:
    assert Feature.CONSENSUS_SCORING in _PRO_FEATURES
    assert not TierManager(ProductTier.ACADEMIC).is_feature_enabled(Feature.CONSENSUS_SCORING)
    assert TierManager(ProductTier.PRO).is_feature_enabled(Feature.CONSENSUS_SCORING)
    assert TierManager(ProductTier.ENTERPRISE).is_feature_enabled(Feature.CONSENSUS_SCORING)


def test_vinardo_is_not_an_academic_scoring_engine() -> None:
    assert TierManager(ProductTier.ACADEMIC).limits.scoring_engines == ("vina",)
    assert "vinardo" in TierManager(ProductTier.PRO).limits.scoring_engines
    assert "vinardo" in TierManager(ProductTier.ENTERPRISE).limits.scoring_engines


# --------------------------------------------------------------------------
# dry run
# --------------------------------------------------------------------------


def test_dry_run_rejects_consensus_on_academic(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    result = validate_pipeline_config(
        _config(scoring_engine="vina", consensus_scoring=True), download_missing_pdb=False
    )
    assert any("Consensus scoring requires Pro tier" in err for err in result.errors)


def test_dry_run_rejects_vinardo_on_academic(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    result = validate_pipeline_config(
        _config(scoring_engine="vinardo"), download_missing_pdb=False
    )
    assert any("'vinardo' requires Pro tier" in err for err in result.errors)


def test_dry_run_allows_consensus_on_pro_and_states_the_cost(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    result = validate_pipeline_config(
        _config(scoring_engine="vina", consensus_scoring=True), download_missing_pdb=False
    )
    assert not any("Consensus scoring requires Pro tier" in err for err in result.errors)
    assert any(
        "Consensus scoring: 2 scoring functions" in message and "2x the dock time" in message
        for message in result.messages
    )


def test_dry_run_rejects_vinardo_for_covalent_docking(monkeypatch) -> None:
    """Vinardo's weights were fitted on non-covalent complexes — refuse, do not guess."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    config = _config(scoring_engine="vinardo", docking_mode="covalent")
    config["receptors"]["T1"]["covalent_residue"] = "A:215"
    result = validate_pipeline_config(config, download_missing_pdb=False)
    assert any("not supported for covalent docking" in err for err in result.errors)


def test_dry_run_rejects_an_unknown_ensemble_aggregation(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    result = validate_pipeline_config(
        _config(scoring_engine="vina", ensemble_scoring="median"), download_missing_pdb=False
    )
    assert any("Unknown ensemble frame aggregation" in err for err in result.errors)


# --------------------------------------------------------------------------
# pre-run cost, which is how the user sees what consensus buys
# --------------------------------------------------------------------------


def test_pro_consensus_doubles_the_estimated_task_count(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    single = estimate_run_complexity(
        _config(scoring_engine="vina") | {"workflow": {"physiological_protonation": False}}
    )
    both = estimate_run_complexity(
        _config(scoring_engine="vina", consensus_scoring=True)
        | {"workflow": {"physiological_protonation": False}}
    )
    assert both.scoring_engine_multiplier == 2
    assert both.scoring_engines == ("vina", "vinardo")
    assert both.total_tasks == single.total_tasks * 2


def test_academic_consensus_costs_nothing_because_it_never_runs(monkeypatch) -> None:
    """An Academic config asking for consensus is refused, not silently run twice."""
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    estimate = estimate_run_complexity(
        _config(scoring_engine="vina", consensus_scoring=True)
        | {"workflow": {"physiological_protonation": False}}
    )
    assert estimate.scoring_engine_multiplier == 1
    assert estimate.scoring_engines == ("vina",)


# --------------------------------------------------------------------------
# the orchestrator's own guard, so the gate does not live only in the dry run
# --------------------------------------------------------------------------


def test_orchestrator_guard_refuses_consensus_below_pro(monkeypatch) -> None:
    """``require_pro`` is what the pipeline calls; a dry run can be skipped."""
    manager = TierManager(ProductTier.ACADEMIC)
    with pytest.raises(PermissionError, match="Consensus scoring requires Pro tier"):
        manager.require_pro("Consensus scoring")
    with pytest.raises(PermissionError, match="Vinardo scoring requires Pro tier"):
        manager.require_pro("Vinardo scoring")
    # Pro does not raise.
    TierManager(ProductTier.PRO).require_pro("Consensus scoring")
