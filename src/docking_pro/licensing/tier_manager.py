"""Centralized product tier enforcement — single source of truth for feature gating."""

from __future__ import annotations

import glob
import os
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Iterator

class ProductTier(str, Enum):
    ACADEMIC = "academic"
    PRO = "pro"
    ENTERPRISE = "enterprise"


class Feature(str, Enum):
    GNINA = "gnina"
    P2RANK = "p2rank"
    COVALENT_DOCKING = "covalent_docking"
    ENSEMBLE_DOCKING = "ensemble_docking"
    TAUTOMER_ENUM = "tautomer_enum"
    STEREOISOMER_ENUM = "stereoisomer_enum"
    ADMET_DASHBOARD = "admet_dashboard"
    PLIP = "plip"
    LOCAL_BATCH = "local_batch"
    RUN_COMPARISON = "run_comparison"
    RUN_HISTORY = "run_history"
    PDF_EMBEDDED_FIGURES = "pdf_embedded_figures"
    REST_API = "rest_api"
    CLOUD_BATCH = "cloud_batch"
    AUDIT_TRAIL = "audit_trail"
    TEAM_WORKSPACE = "team_workspace"
    WEBHOOK_NOTIFICATIONS = "webhook_notifications"
    ELN_CONNECTORS = "eln_connectors"
    COMPLIANCE_PACK = "compliance_pack"
    IDENTITY_METERING = "identity_metering"
    BENCHMARK_PACK = "benchmark_pack"
    # Vinardo as a second physics-based scoring function plus the cross-engine
    # consensus rank. Inserted here, right after BENCHMARK_PACK, rather than at
    # the end of the enum, so parallel work appending members does not conflict.
    CONSENSUS_SCORING = "consensus_scoring"
    LIBRARY_PRESETS = "library_presets"
    MEDCHEM_PACK = "medchem_pack"
    PUBLICATION_FIGURES = "publication_figures"
    COMPOUND_REGISTRY = "compound_registry"
    # Cluster-aware (diverse top-N) exports. The scaffold/cluster COLUMNS and the
    # run-level diversity summary are on every tier — a hit list that is secretly
    # three ideas is a correctness problem, not an upsell — and only the
    # diversified CSV/Excel selection is gated here.
    DIVERSITY_EXPORT = "diversity_export"


_PRO_FEATURES = frozenset(
    {
        Feature.GNINA,
        Feature.P2RANK,
        Feature.COVALENT_DOCKING,
        Feature.ENSEMBLE_DOCKING,
        Feature.TAUTOMER_ENUM,
        Feature.STEREOISOMER_ENUM,
        Feature.ADMET_DASHBOARD,
        Feature.PLIP,
        Feature.LOCAL_BATCH,
        Feature.RUN_COMPARISON,
        Feature.RUN_HISTORY,
        Feature.PDF_EMBEDDED_FIGURES,
        Feature.REST_API,
        Feature.BENCHMARK_PACK,
        Feature.CONSENSUS_SCORING,
        Feature.LIBRARY_PRESETS,
        Feature.MEDCHEM_PACK,
        Feature.PUBLICATION_FIGURES,
        # The cross-run compound view is Pro+. The "seen before?" check at
        # ligand-upload time is NOT gated on this: it only prevents wasted
        # compute, and withholding it from Academic would mean selling a tier
        # that re-docks what it already docked.
        Feature.COMPOUND_REGISTRY,
        Feature.DIVERSITY_EXPORT,
    }
)

_ENTERPRISE_FEATURES = frozenset(
    {
        Feature.CLOUD_BATCH,
        Feature.AUDIT_TRAIL,
        Feature.TEAM_WORKSPACE,
        Feature.WEBHOOK_NOTIFICATIONS,
        Feature.ELN_CONNECTORS,
        Feature.COMPLIANCE_PACK,
        Feature.IDENTITY_METERING,
    }
)


@dataclass(frozen=True)
class TierLimits:
    plip_max_poses: int
    pocket_engines: tuple[str, ...]
    scoring_engines: tuple[str, ...]
    cloud_backends: tuple[str, ...]
    docking_modes: tuple[str, ...]
    max_ensemble_frames: int
    # Hard cap for local batch queue ligand count (P4-011). 0 = unlimited.
    max_batch_ligands: int


_TIER_LIMITS: dict[ProductTier, TierLimits] = {
    ProductTier.ACADEMIC: TierLimits(
        plip_max_poses=1,
        pocket_engines=("fpocket",),
        scoring_engines=("vina",),
        cloud_backends=("local",),
        docking_modes=("standard",),
        max_ensemble_frames=0,
        max_batch_ligands=100,
    ),
    ProductTier.PRO: TierLimits(
        plip_max_poses=3,
        pocket_engines=("fpocket", "p2rank"),
        scoring_engines=("vina", "vinardo", "gnina"),
        cloud_backends=("local",),
        docking_modes=("standard", "covalent"),
        max_ensemble_frames=20,
        max_batch_ligands=2000,
    ),
    ProductTier.ENTERPRISE: TierLimits(
        plip_max_poses=3,
        pocket_engines=("fpocket", "p2rank"),
        scoring_engines=("vina", "vinardo", "gnina"),
        cloud_backends=("local", "slurm", "aws"),
        docking_modes=("standard", "covalent"),
        max_ensemble_frames=20,
        max_batch_ligands=0,
    ),
}

_DISPLAY_NAMES: dict[ProductTier, str] = {
    ProductTier.ACADEMIC: "Academic",
    ProductTier.PRO: "Pro",
    ProductTier.ENTERPRISE: "Enterprise",
}


class TierManager:
    """Resolve and enforce product tier from environment."""

    ENV_VAR = "DOCKING_PRO_TIER"
    FORCE_DOWNGRADE_ENV_VAR = "DOCKING_PRO_FORCE_DOWNGRADE"
    PRO_ALIASES = frozenset({"pro", "biotech", "premium"})

    def __init__(self, tier: ProductTier) -> None:
        self._tier = tier

    @classmethod
    def resolve_tier(cls, raw: str | None = None) -> ProductTier:
        from docking_pro.licensing.license_manager import is_production_deploy

        force_downgrade = os.environ.get(cls.FORCE_DOWNGRADE_ENV_VAR, "").strip().lower() in {
            "1",
            "true",
            "yes",
        }
        license_key = os.environ.get("DOCKING_PRO_LICENSE_KEY", "").strip()
        if license_key and not force_downgrade:
            from docking_pro.licensing.license_manager import verify_license

            licensed = verify_license(license_key)
            if licensed is not None:
                return licensed
        value = (raw if raw is not None else os.environ.get(cls.ENV_VAR, "academic")).strip().lower()
        # Production: Pro/Enterprise require a valid DOCKING_PRO_LICENSE_KEY (enforce_production_deploy).
        # Without a verified license, never grant paid tiers from env alone.
        if is_production_deploy():
            return ProductTier.ACADEMIC
        if value == ProductTier.ENTERPRISE.value:
            return ProductTier.ENTERPRISE
        if value in cls.PRO_ALIASES:
            return ProductTier.PRO
        return ProductTier.ACADEMIC

    @classmethod
    def from_env(cls) -> TierManager:
        return cls(cls.resolve_tier())

    @property
    def tier(self) -> ProductTier:
        return self._tier

    def is_pro_accessible(self) -> bool:
        return self._tier in {ProductTier.PRO, ProductTier.ENTERPRISE}

    def is_enterprise_accessible(self) -> bool:
        return self._tier == ProductTier.ENTERPRISE

    @property
    def limits(self) -> TierLimits:
        return _TIER_LIMITS[self._tier]

    def is_feature_enabled(self, feature: Feature) -> bool:
        if feature in _ENTERPRISE_FEATURES:
            return self.is_enterprise_accessible()
        if feature in _PRO_FEATURES:
            return self.is_pro_accessible()
        return False

    def require_pro(self, feature: str) -> None:
        if not self.is_pro_accessible():
            raise PermissionError(f"{feature} requires Pro tier (DOCKING_PRO_TIER=pro)")

    def require_enterprise(self, feature: str) -> None:
        if not self.is_enterprise_accessible():
            raise PermissionError(f"{feature} requires Enterprise tier (DOCKING_PRO_TIER=enterprise)")

    def display_name(self) -> str:
        return _DISPLAY_NAMES[self._tier]

    def pro_feature_label(self, feature: str) -> str:
        return (
            f"{feature} requires **Arene Docking Pro**. "
            "Upgrade your license to unlock GNINA, ensemble docking, ADMET, and more."
        )

    def enterprise_feature_label(self, feature: str) -> str:
        return (
            f"{feature} requires **Arene Docking Enterprise**. "
            "Upgrade for cloud batch, audit trails, and team deployment."
        )


def get_tier_manager() -> TierManager:
    """Return the active TierManager.

    During a pipeline run, :func:`freeze_tier_manager` pins a snapshot so
    mid-run env/license changes cannot flip feature gates (N-016).
    """
    override = _tier_manager_override.get()
    if override is not None:
        return override
    return TierManager.from_env()


_tier_manager_override: ContextVar[TierManager | None] = ContextVar(
    "docking_pro_tier_manager", default=None
)


@contextmanager
def freeze_tier_manager(manager: TierManager | None = None) -> Iterator[TierManager]:
    """Pin a TierManager for the current context (N-016).

    Snapshot at job/pipeline start so ``get_tier_manager()`` stays stable for
    the duration of the run even if env vars change mid-flight.
    """
    snapshot = manager if manager is not None else TierManager.from_env()
    token = _tier_manager_override.set(snapshot)
    try:
        yield snapshot
    finally:
        _tier_manager_override.reset(token)

def get_limits() -> TierLimits:
    return get_tier_manager().limits


def is_pro_accessible() -> bool:
    return get_tier_manager().is_pro_accessible()


def is_enterprise_accessible() -> bool:
    return get_tier_manager().is_enterprise_accessible()


_PRO_ONLY_SCREENING_COLUMNS = {
    "best_cnn_score",
    "best_cnn_affinity",
    "all_cnn_scores",
    "all_cnn_affinities",
}


def _strip_pro_screening_columns() -> None:
    from docking_pro.paths import rel

    try:
        import pandas as pd
    except Exception:
        return

    pattern = rel("results", "docked_poses", "*", "*_screening_results.csv")
    for csv_path in glob.glob(str(pattern)):
        path = Path(csv_path)
        try:
            df = pd.read_csv(path)
        except Exception:
            continue
        if df.empty:
            continue
        drop_cols = [
            col
            for col in df.columns
            if col in _PRO_ONLY_SCREENING_COLUMNS or "cnn" in str(col).lower()
        ]
        if not drop_cols:
            continue
        df = df.drop(columns=drop_cols, errors="ignore")
        try:
            df.to_csv(path, index=False)
        except PermissionError:
            # Some deployments (and some test environments) mount `workspaces/`
            # read-only or with restricted permissions.
            continue


def sanitize_tier_artifacts() -> None:
    """Remove paid-tier artifacts when current tier cannot access them."""
    from docking_pro.paths import rel

    manager = get_tier_manager()
    if not manager.is_feature_enabled(Feature.ADMET_DASHBOARD):
        admet_csv = rel("results", "admet_profile.csv")
        if admet_csv.is_file():
            try:
                admet_csv.unlink(missing_ok=True)
            except PermissionError:
                # Some deployments (and some test environments) mount `workspaces/`
                # read-only or with restricted permissions.
                pass
    if not manager.is_feature_enabled(Feature.GNINA):
        _strip_pro_screening_columns()
