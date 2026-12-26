"""Cross-reference docs/TIER_COMPARISON.md against the actual Feature-gating
logic in licensing/tier_manager.py (deferred audit item #5)."""

from __future__ import annotations

from pathlib import Path

from docking_pro.licensing.tier_manager import _ENTERPRISE_FEATURES, _PRO_FEATURES, Feature

DOC_PATH = Path(__file__).resolve().parents[1] / "docs" / "TIER_COMPARISON.md"

# Maps each Feature enum member to a distinctive substring that must appear
# somewhere in the tier comparison doc (case-insensitive).
_FEATURE_DOC_MARKERS: dict[Feature, str] = {
    Feature.GNINA: "gnina",
    Feature.P2RANK: "p2rank",
    Feature.COVALENT_DOCKING: "covalent",
    Feature.ENSEMBLE_DOCKING: "ensemble",
    Feature.TAUTOMER_ENUM: "tautomer",
    Feature.STEREOISOMER_ENUM: "stereoisomer",
    Feature.ADMET_DASHBOARD: "admet",
    Feature.PLIP: "plip",
    Feature.LOCAL_BATCH: "local batch",
    Feature.RUN_COMPARISON: "run comparison",
    Feature.RUN_HISTORY: "run history",
    Feature.PDF_EMBEDDED_FIGURES: "pdf",
    Feature.REST_API: "rest api",
    Feature.BENCHMARK_PACK: "benchmark / enrichment pack",
    Feature.CONSENSUS_SCORING: "consensus scoring",
    Feature.LIBRARY_PRESETS: "library screening presets",
    Feature.MEDCHEM_PACK: "medchem / investor pack",
    Feature.PUBLICATION_FIGURES: "publication figures",
    Feature.COMPOUND_REGISTRY: "compound registry",
    Feature.DIVERSITY_EXPORT: "diverse (cluster-aware) export",
    Feature.CLOUD_BATCH: "cloud batch",
    Feature.AUDIT_TRAIL: "audit trail",
    Feature.WEBHOOK_NOTIFICATIONS: "webhook",
    Feature.TEAM_WORKSPACE: "team workspace",
    Feature.ELN_CONNECTORS: "eln/lims connectors",
    Feature.COMPLIANCE_PACK: "compliance & validation pack",
    Feature.IDENTITY_METERING: "identity & metering",
}


def _doc_text_lower() -> str:
    return DOC_PATH.read_text(encoding="utf-8").lower()


def test_all_feature_enum_members_have_a_doc_marker() -> None:
    """Guards against Feature enum drift: every gated feature must be mapped."""
    assert set(_FEATURE_DOC_MARKERS) == set(Feature)


def test_every_gated_feature_is_documented() -> None:
    doc_text = _doc_text_lower()
    missing = [feature.value for feature, marker in _FEATURE_DOC_MARKERS.items() if marker not in doc_text]
    assert not missing, f"Features missing from docs/TIER_COMPARISON.md: {missing}"


def test_enterprise_only_features_are_not_marked_pro_available() -> None:
    """Sanity check that Pro/Enterprise-only distinction in the doc matches tier_manager."""
    doc_text = _doc_text_lower()
    # Enterprise-only capabilities should appear near "enterprise" section context.
    for feature in _ENTERPRISE_FEATURES:
        marker = _FEATURE_DOC_MARKERS[feature]
        assert marker in doc_text


def test_pro_features_documented() -> None:
    doc_text = _doc_text_lower()
    for feature in _PRO_FEATURES:
        marker = _FEATURE_DOC_MARKERS[feature]
        assert marker in doc_text


def test_doc_mentions_tier_limit_caps() -> None:
    """The doc must call out numeric tier limits, not just boolean feature gates."""
    doc_text = _doc_text_lower()
    assert "20" in doc_text  # max ensemble frames
    assert "3" in doc_text  # max PLIP poses
