"""Tests for centralized TierManager."""

from __future__ import annotations

import pandas as pd
import pytest

from docking_pro.licensing.tier_manager import Feature, ProductTier, TierManager, sanitize_tier_artifacts
from license_test_keys import install_test_keypair


@pytest.fixture(autouse=True)
def _no_baked_build_marker(monkeypatch):
    """Model a dev/CI build unless a test bakes the marker itself.

    The release smoke suite runs this module inside the customer image, where
    the real build marker sits at a fixed path the app always finds (10#5), so
    without this every test would silently run in customer mode. Tests that
    need customer mode set ``DOCKING_PRO_DEPLOY`` or call ``_bake_marker``.
    """
    from docking_pro.licensing import license_manager

    monkeypatch.setattr(license_manager, "_build_mode_marker_paths", lambda: ())


def test_academic_default(monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_TIER", raising=False)
    manager = TierManager.from_env()
    assert manager.tier == ProductTier.ACADEMIC
    assert not manager.is_pro_accessible()
    assert not manager.is_enterprise_accessible()


@pytest.mark.parametrize("alias", ["pro", "biotech", "premium"])
def test_pro_aliases(monkeypatch, alias: str) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", alias)
    manager = TierManager.from_env()
    assert manager.tier == ProductTier.PRO
    assert manager.is_pro_accessible()
    assert not manager.is_enterprise_accessible()


def test_enterprise_tier(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    manager = TierManager.from_env()
    assert manager.tier == ProductTier.ENTERPRISE
    assert manager.is_enterprise_accessible()
    assert manager.is_pro_accessible()


def test_unrecognized_env_defaults_academic(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "invalid-tier")
    assert TierManager.resolve_tier() == ProductTier.ACADEMIC


@pytest.mark.parametrize(
    "deploy_env",
    [
        {"DOCKING_PRO_USE_PREBUILT": "true"},
        {"DOCKING_PRO_DEPLOY": "customer"},
    ],
)
def test_production_deploy_ignores_env_tier_without_license(monkeypatch, deploy_env: dict[str, str]) -> None:
    """P4-001: DOCKING_PRO_TIER=pro/enterprise alone must not grant paid tiers
    once DOCKING_PRO_USE_PREBUILT=true or DOCKING_PRO_DEPLOY=customer is set."""
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    for key, value in deploy_env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    assert TierManager.resolve_tier() == ProductTier.ACADEMIC


def test_production_deploy_honors_verified_license(monkeypatch) -> None:
    """P4-001: a valid Ed25519 license key still grants the licensed tier in production."""
    from docking_pro.licensing.license_manager import generate_license_key

    install_test_keypair(monkeypatch)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_SECRET", raising=False)
    key = generate_license_key(ProductTier.PRO)
    monkeypatch.delenv("DOCKING_PRO_LICENSE_PRIVATE_KEY", raising=False)
    monkeypatch.setenv("DOCKING_PRO_USE_PREBUILT", "true")
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", key)
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    assert TierManager.resolve_tier() == ProductTier.PRO


def test_force_downgrade_ignores_present_license_key(monkeypatch) -> None:
    from docking_pro.licensing.license_manager import generate_license_key

    monkeypatch.setenv("DOCKING_PRO_LICENSE_SECRET", "test-secret")
    key = generate_license_key(ProductTier.PRO)
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", key)
    monkeypatch.setenv("DOCKING_PRO_FORCE_DOWNGRADE", "1")
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    assert TierManager.resolve_tier() == ProductTier.ACADEMIC


def test_academic_limits(monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_TIER", raising=False)
    limits = TierManager.from_env().limits
    assert limits.plip_max_poses == 1
    assert limits.pocket_engines == ("fpocket",)
    assert limits.scoring_engines == ("vina",)
    assert limits.cloud_backends == ("local",)
    assert limits.docking_modes == ("standard",)
    assert limits.max_ensemble_frames == 0
    assert limits.max_batch_ligands == 100


def test_pro_limits(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    limits = TierManager.from_env().limits
    assert limits.plip_max_poses == 3
    assert limits.pocket_engines == ("fpocket", "p2rank")
    assert limits.scoring_engines == ("vina", "vinardo", "gnina")
    assert limits.cloud_backends == ("local",)
    assert limits.docking_modes == ("standard", "covalent")
    assert limits.max_ensemble_frames == 20
    assert limits.max_batch_ligands == 2000


def test_enterprise_limits(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    limits = TierManager.from_env().limits
    assert limits.plip_max_poses == 3
    assert limits.cloud_backends == ("local", "slurm", "aws")
    assert limits.max_batch_ligands == 0


def test_academic_features_disabled(monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_TIER", raising=False)
    manager = TierManager.from_env()
    assert not manager.is_feature_enabled(Feature.PLIP)
    assert not manager.is_feature_enabled(Feature.LOCAL_BATCH)
    assert not manager.is_feature_enabled(Feature.GNINA)


def test_pipeline_options_disable_plip_on_academic(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    from docking_pro.pipeline.run_defaults import pipeline_options_from_workflow

    opts = pipeline_options_from_workflow({"run_enable_plip": True})
    assert opts.enable_plip is False


def test_pro_features_enabled(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    manager = TierManager.from_env()
    assert manager.is_feature_enabled(Feature.GNINA)
    assert manager.is_feature_enabled(Feature.PLIP)
    assert manager.is_feature_enabled(Feature.LOCAL_BATCH)
    assert manager.is_feature_enabled(Feature.ENSEMBLE_DOCKING)
    assert not manager.is_feature_enabled(Feature.CLOUD_BATCH)


def test_enterprise_features_enabled(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    manager = TierManager.from_env()
    assert manager.is_feature_enabled(Feature.GNINA)
    assert manager.is_feature_enabled(Feature.CLOUD_BATCH)
    assert manager.is_feature_enabled(Feature.AUDIT_TRAIL)


def test_require_pro_raises(monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_TIER", raising=False)
    with pytest.raises(PermissionError, match="GNINA"):
        TierManager.from_env().require_pro("GNINA AI rescoring")


def test_require_enterprise_raises(monkeypatch) -> None:
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    with pytest.raises(PermissionError, match="Cloud batch"):
        TierManager.from_env().require_enterprise("Cloud batch")


def test_display_names(monkeypatch) -> None:
    monkeypatch.delenv("DOCKING_PRO_TIER", raising=False)
    assert TierManager.from_env().display_name() == "Academic"
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    assert TierManager.from_env().display_name() == "Pro"
    monkeypatch.setenv("DOCKING_PRO_TIER", "enterprise")
    assert TierManager.from_env().display_name() == "Enterprise"


def test_sanitize_tier_artifacts_keeps_gnina_columns_on_academic(monkeypatch, tmp_path) -> None:
    """P4-006, revised: the columns are withheld, not deleted (see F5).

    This asserted the opposite until 2026-12-28: ``sanitize_tier_artifacts()``
    rewrote the station's cumulative screening CSVs in place with the CNN columns
    dropped, at UI boot, API boot and every run entry, so a lapsed Pro licence
    destroyed the lab's own results. Access is gated where it belongs — the export
    layer drops the CNN columns and the UI panels check the feature flag — so the
    data can stay on disk and come back when the licence is renewed. Preservation
    is covered in ``tests/test_tier_artifact_preservation.py``.
    """
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    from docking_pro.paths import clear_paths_cache, rel

    clear_paths_cache()
    csv_path = rel("results", "docked_poses", "VKORC1_Human", "VKORC1_Human_screening_results.csv")
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        [
            {
                "ligand_name": "warfarin_S",
                "best_affinity": -8.5,
                "best_cnn_score": 0.82,
                "best_cnn_affinity": -9.1,
                "all_cnn_scores": "[0.82]",
                "all_cnn_affinities": "[-9.1]",
            }
        ]
    ).to_csv(csv_path, index=False)

    sanitize_tier_artifacts()

    kept = pd.read_csv(csv_path)
    assert "best_cnn_score" in kept.columns
    assert "best_cnn_affinity" in kept.columns
    assert "all_cnn_scores" in kept.columns
    assert "all_cnn_affinities" in kept.columns
    assert kept.iloc[0]["ligand_name"] == "warfarin_S"
    clear_paths_cache()


def test_sanitize_tier_artifacts_keeps_admet_on_academic(monkeypatch, tmp_path) -> None:
    """P4-007, revised: the ADMET profile is withheld, not purged (see F5).

    Deleting ``results/admet_profile.csv`` at UI boot, API boot and every run
    entry meant that opening the app after a licence lapsed destroyed a profile
    the customer had paid to produce. Export, the REST routes and the UI all gate
    on ``ADMET_DASHBOARD``, so the file is unreadable on Academic while it sits
    there, and readable again on renewal.
    """
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
    from docking_pro.paths import clear_paths_cache, rel

    clear_paths_cache()
    admet = rel("results", "admet_profile.csv")
    admet.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([{"Name": "warfarin_S", "SMILES": "C", "MW": 300}]).to_csv(admet, index=False)

    sanitize_tier_artifacts()

    assert admet.is_file()
    assert pd.read_csv(admet).iloc[0]["Name"] == "warfarin_S"
    clear_paths_cache()


def test_sanitize_tier_artifacts_preserves_gnina_columns_on_pro(monkeypatch, tmp_path) -> None:
    """P4-006: Pro tier must not strip GNINA columns from on-disk screening CSVs."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    from docking_pro.paths import clear_paths_cache, rel

    clear_paths_cache()
    csv_path = rel("results", "docked_poses", "VKORC1_Human", "VKORC1_Human_screening_results.csv")
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame([{"ligand_name": "warfarin_S", "best_cnn_score": 0.82}]).to_csv(csv_path, index=False)

    sanitize_tier_artifacts()

    cleaned = pd.read_csv(csv_path)
    assert "best_cnn_score" in cleaned.columns
    clear_paths_cache()



def test_freeze_tier_manager_ignores_mid_run_env_change(monkeypatch) -> None:
    """N-016: frozen TierManager must not re-resolve from env mid-pipeline."""
    from docking_pro.licensing.tier_manager import freeze_tier_manager, get_tier_manager

    monkeypatch.setenv("DOCKING_PRO_TIER", "pro")
    with freeze_tier_manager() as frozen:
        assert frozen.tier == ProductTier.PRO
        assert get_tier_manager() is frozen
        monkeypatch.setenv("DOCKING_PRO_TIER", "academic")
        assert get_tier_manager().tier == ProductTier.PRO
        assert get_tier_manager().is_feature_enabled(Feature.GNINA) is True
    assert get_tier_manager().tier == ProductTier.ACADEMIC
