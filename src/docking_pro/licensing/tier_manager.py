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

from docking_pro.logging_config import get_logger

logger = get_logger(__name__)


class ProductTier(str, Enum):
    ACADEMIC = "academic"
    PRO = "pro"
    ENTERPRISE = "enterprise"


#: What actually turns a paid tier on, named in every tier refusal. The hint
#: these messages used to end with, ``(DOCKING_PRO_TIER=pro)``, sent a lab to set
#: a variable that grants nothing: :meth:`TierManager.resolve_tier` takes the tier
#: from a verified licence key alone, in every environment. One definition here,
#: beside the rule it describes. #168 put a constant with the same name and the
#: same text in ``pipeline/prep_policy.py``; the text is identical on purpose, and
#: pointing that one here is a one-line follow-up (``pipeline/`` is Opus 5 only).
PRO_ACTIVATION_HINT = "Activate it with a signed licence key in DOCKING_PRO_LICENSE_KEY."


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
    def resolve_tier(cls) -> ProductTier:
        """The tier this install runs as. One grant path: a verified signature.

        ``DOCKING_PRO_TIER`` does not grant anything any more, in any
        environment. It used to grant Pro or Enterprise whenever
        ``is_production_deploy()`` was False, which made the whole question
        *"does this look like a customer pack?"* — and that question is answered
        by files inside a container whose compose file the customer writes. Two
        bind-mounts shadowed both build markers and the tier followed (sweep D's
        F1, fixed defensively in PR #140). Asking instead *"is there a signature
        we can verify?"* removes the question rather than hardening the answer.

        What still takes a tier away, never gives one:
          * ``DOCKING_PRO_FORCE_DOWNGRADE`` — support can pin an install to
            Academic without touching its key;
          * a key that does not verify, or no key at all → Academic.

        What the date in the key does **not** do: end the tier. An
        out-of-maintenance key keeps its tier permanently and is reported as
        "updates expired". The window is enforced only in the update path.

        Dev and test installs reach paid tiers by *being issued a real key*
        (:func:`docking_pro.licensing.license_manager.arm_development_licence_issuer`),
        which this verifier then checks like any other. There is no branch here
        that skips verification.
        """
        from docking_pro.licensing.license_manager import (
            _installed_license_key,
            verify_license,
        )

        force_downgrade = os.environ.get(cls.FORCE_DOWNGRADE_ENV_VAR, "").strip().lower() in {
            "1",
            "true",
            "yes",
        }
        if force_downgrade:
            return ProductTier.ACADEMIC
        license_key = _installed_license_key()
        if license_key:
            licensed = verify_license(license_key)
            if licensed is not None:
                return licensed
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
            raise PermissionError(f"{feature} requires Pro tier. {PRO_ACTIVATION_HINT}")

    def require_enterprise(self, feature: str) -> None:
        if not self.is_enterprise_accessible():
            raise PermissionError(f"{feature} requires Enterprise tier. {PRO_ACTIVATION_HINT}")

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

# Opt-in, off by default. Set it only where a paid artifact must physically
# leave the machine when the tier lapses; everything is copied into
# ``results/tier_quarantine/<UTC stamp>/`` first and the removal is logged.
PURGE_PAID_ARTIFACTS_ENV = "DOCKING_PRO_PURGE_PAID_ARTIFACTS"

_QUARANTINE_DIRNAME = "tier_quarantine"


def _purge_paid_artifacts_requested() -> bool:
    return os.environ.get(PURGE_PAID_ARTIFACTS_ENV, "").strip().lower() in {"1", "true", "yes", "on"}


def _pro_columns_in(df) -> list[str]:
    return [
        col
        for col in df.columns
        if col in _PRO_ONLY_SCREENING_COLUMNS or "cnn" in str(col).lower()
    ]


def _screening_csvs_with_pro_columns() -> list[Path]:
    """Cumulative screening CSVs that still carry GNINA/CNN columns (read-only)."""
    from docking_pro.paths import rel

    try:
        import pandas as pd
    except Exception:
        return []

    found: list[Path] = []
    pattern = rel("results", "docked_poses", "*", "*_screening_results.csv")
    for csv_path in sorted(glob.glob(str(pattern))):
        path = Path(csv_path)
        try:
            df = pd.read_csv(path)
        except Exception:
            continue
        if not df.empty and _pro_columns_in(df):
            found.append(path)
    return found


def withheld_tier_artifacts() -> list[Path]:
    """Paid-tier artifacts on disk that the current tier may not read.

    Read-only: nothing is moved, rewritten or deleted. These files stay where
    the run that produced them wrote them; the export layer and the UI gate on
    the same feature flags, so a withheld artifact is not shown, exported or
    re-published while the tier lacks the feature.
    """
    from docking_pro.paths import rel

    manager = get_tier_manager()
    withheld: list[Path] = []
    if not manager.is_feature_enabled(Feature.ADMET_DASHBOARD):
        admet_csv = rel("results", "admet_profile.csv")
        if admet_csv.is_file():
            withheld.append(admet_csv)
    if not manager.is_feature_enabled(Feature.GNINA):
        withheld.extend(_screening_csvs_with_pro_columns())
    return withheld


def _quarantine_copy(paths: list[Path]) -> Path | None:
    """Copy ``paths`` under ``results/tier_quarantine/<UTC stamp>/``; return the dir."""
    import shutil
    from datetime import datetime, timezone

    from docking_pro.paths import rel

    if not paths:
        return None
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = rel("results", _QUARANTINE_DIRNAME, stamp)
    results_root = rel("results")
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.error(
            "Refusing to remove paid-tier artifacts: could not create %s (%s)", target, exc
        )
        return None
    for path in paths:
        try:
            relative = path.relative_to(results_root)
        except ValueError:
            relative = Path(path.name)
        destination = target / relative
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)
        except OSError as exc:
            logger.error(
                "Refusing to remove paid-tier artifacts: could not copy %s to %s (%s)",
                path,
                destination,
                exc,
            )
            return None
    return target


def _purge_paid_artifacts(withheld: list[Path]) -> None:
    """Remove withheld artifacts after a verified copy exists. Opt-in only."""
    from docking_pro.paths import rel

    quarantine = _quarantine_copy(withheld)
    if quarantine is None:
        # No copy, no deletion. The artifacts stay; the error is already logged.
        return
    logger.warning(
        "%s is set: removing %d paid-tier artifact(s) after copying them to %s",
        PURGE_PAID_ARTIFACTS_ENV,
        len(withheld),
        quarantine,
    )
    admet_csv = rel("results", "admet_profile.csv")
    try:
        import pandas as pd
    except Exception:
        pd = None
    for path in withheld:
        if path == admet_csv:
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                logger.warning("Could not remove %s: %s", path, exc)
            continue
        if pd is None:
            continue
        try:
            df = pd.read_csv(path)
        except Exception:
            continue
        drop_cols = _pro_columns_in(df)
        if not drop_cols:
            continue
        try:
            df.drop(columns=drop_cols, errors="ignore").to_csv(path, index=False)
        except OSError as exc:
            # Some deployments (and some test environments) mount `workspaces/`
            # read-only or with restricted permissions.
            logger.warning("Could not rewrite %s: %s", path, exc)


def sanitize_tier_artifacts() -> None:
    """Disclose paid-tier artifacts the current tier cannot read. Deletes nothing.

    This used to delete ``results/admet_profile.csv`` and rewrite every
    ``*_screening_results.csv`` in the station with the GNINA/CNN columns
    dropped, at UI boot, at API boot and at every ``run_pipeline()`` entry. A
    lab whose Pro licence lapsed therefore lost the cumulative campaign table it
    had paid to produce by doing nothing more than opening the app — no warning,
    no copy, and the per-run ``runs/<id>/`` archives were the only survivors.

    Gating *access* to a paid feature is the product; destroying results the
    customer already produced is not. The access gates are elsewhere and are
    unaffected: ``export/report_export.py`` omits the ADMET sheet and drops the
    CNN columns when the feature is off, the REST export routes call
    ``_require_feature(Feature.ADMET_DASHBOARD)``, and the Streamlit panels check
    ``is_feature_enabled`` before rendering anything. So the files can stay on
    disk without any paid feature becoming readable, and they are there again
    the moment the licence is renewed.

    Set ``DOCKING_PRO_PURGE_PAID_ARTIFACTS=1`` where an artifact really must
    leave the machine on a downgrade: every file is copied into
    ``results/tier_quarantine/<UTC stamp>/`` and the removal is logged first,
    and nothing is removed if the copy fails.
    """
    withheld = withheld_tier_artifacts()
    if not withheld:
        return
    if _purge_paid_artifacts_requested():
        _purge_paid_artifacts(withheld)
        return
    logger.info(
        "%d paid-tier artifact(s) stay on disk but are withheld on the %s tier "
        "(not shown, not exported): %s. Nothing was deleted; renew the licence to "
        "read them again, or set %s=1 to remove them after a quarantine copy.",
        len(withheld),
        get_tier_manager().display_name(),
        ", ".join(str(path) for path in withheld),
        PURGE_PAID_ARTIFACTS_ENV,
    )
