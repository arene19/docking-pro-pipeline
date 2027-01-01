"""Tier upgrade constants (Streamlit-free).

Sales/licensing contact and comparison rows stay in sync with
``docs/TIER_COMPARISON.md``. Streamlit render helpers remain in
``docking_pro.ui.components.upgrade_panel``.
"""

from __future__ import annotations

from docking_pro.licensing.tier_manager import Feature

# Sales/licensing contact — kept in sync with docs/TIER_COMPARISON.md "Upgrade path".
UPGRADE_CONTACT_URL = "mailto:arene.docking.support@gmail.com?subject=Arene%20Docking%20Pro%20upgrade"

# Customer-facing comparison rows aligned with Feature enum / docs/TIER_COMPARISON.md.
# Each row: (label, academic, pro, enterprise, optional Feature for tests).
TIER_COMPARISON_ROWS: list[tuple[str, str, str, str, Feature | None]] = [
    ("Vina docking", "✓", "✓", "✓", None),
    ("GNINA rescoring (GPU edition)", "—", "✓", "✓", Feature.GNINA),
    ("P2Rank pockets", "—", "✓", "✓", Feature.P2RANK),
    # Not in this build on any tier: the tethered protocol needs an engine this
    # image does not ship (COVALENT_UNAVAILABLE_MESSAGE). The row stays so the
    # capability is still documented and can come back.
    ("Covalent docking", "—", "—", "—", Feature.COVALENT_DOCKING),
    ("Ensemble docking", "—", "✓", "✓", Feature.ENSEMBLE_DOCKING),
    ("Tautomer enumeration", "—", "✓", "✓", Feature.TAUTOMER_ENUM),
    ("Stereoisomer enumeration", "—", "✓", "✓", Feature.STEREOISOMER_ENUM),
    ("ADMET dashboard", "—", "✓", "✓", Feature.ADMET_DASHBOARD),
    ("PLIP interaction analysis", "—", "✓", "✓", Feature.PLIP),
    ("PDB structure quality gate", "✓", "✓", "✓", None),
    ("Redocking validation (self-dock RMSD)", "✓", "✓", "✓", None),
    ("Batch CSV import / queue", "—", "✓", "✓", Feature.LOCAL_BATCH),
    ("Run history", "—", "✓", "✓", Feature.RUN_HISTORY),
    ("Run comparison", "—", "✓", "✓", Feature.RUN_COMPARISON),
    ("Publication figures", "—", "✓", "✓", Feature.PUBLICATION_FIGURES),
    ("PDF embedded figures", "—", "✓", "✓", Feature.PDF_EMBEDDED_FIGURES),
    # Not "—" on Academic. _require_jobs_api() lets any tier through when
    # DOCKING_PRO_UI=react, because the app's own screens drive the same job
    # routes, and react is the default and what the customer pack ships: an
    # Academic install has always answered POST /jobs (tier test 6.03). The
    # Feature stays, since a Streamlit-only install still gates on it.
    ("REST API", "✓ (React UI mode)", "✓", "✓", Feature.REST_API),
    ("Benchmark / enrichment pack", "Teaser", "✓", "✓", Feature.BENCHMARK_PACK),
    # Anchored after BENCHMARK_PACK, matching the Feature enum's own ordering.
    # NOT a teaser. Each of the three "Teaser" rows has a real Academic panel:
    # ui/components/benchmark_panel.py, ui/components/library_presets_panel.py,
    # and for medchem web/src/components/ResultsAnalyticsPanel.tsx, which renders
    # the caption docs/MEDCHEM_PACK.md promises without ever using the word
    # "teaser" - which is why a grep for it once filed that row as untraced.
    # Consensus has no such panel: orchestrator.py calls require_pro for both
    # Vinardo and consensus, which raises, and the pre-run validator refuses the
    # config before that. docs/TIER_COMPARISON.md has always said "-" for this
    # row; the table said "Teaser" and so offered Academic a feature the gate
    # refuses outright.
    ("Vinardo scoring + consensus rank (CPU)", "—", "✓", "✓", Feature.CONSENSUS_SCORING),
    ("Medchem / investor pack", "Teaser", "✓", "✓", Feature.MEDCHEM_PACK),
    ("Library screening presets", "Teaser", "✓", "✓", Feature.LIBRARY_PRESETS),
    ("Compound registry (cross-run compound view, triage decisions)", "—", "✓", "✓", Feature.COMPOUND_REGISTRY),
    # Not gated on COMPOUND_REGISTRY: the upload-time check only stops someone
    # re-docking what this project already docked, so it is on every tier.
    ("\u2003↳ \u201calready docked here\u201d check at ligand upload", "✓", "✓", "✓", None),
    ("Diverse (cluster-aware) export — top N per scaffold / per cluster", "—", "✓", "✓", Feature.DIVERSITY_EXPORT),
    # Not gated: the Murcko scaffold and cluster columns, and the run-level
    # chemotype diversity summary, ship on every tier. A top-50 that is really
    # three ideas is a correctness problem with the hit list, not a premium view.
    ("\u2003↳ scaffold / cluster columns + diversity summary", "✓", "✓", "✓", None),
    # NOT a teaser, and the Feature of None is why: nothing is gated. Academic
    # runs the whole guided flow - web/src/pages/FirstRunPage.tsx picks
    # ACADEMIC_STEPS, five steps ending in "Export CSV" - and only the figures
    # offered inside it are Pro. This cell read "Teaser" until 2026-12-28 and so
    # told Academic that something the tier fully includes was bait, on the one
    # table a buyer reads before judging whether Academic is enough.
    # docs/TIER_COMPARISON.md has always said "Academic quick start".
    ("Guided first docking (first paid hour)", "Academic quick start", "✓", "✓", None),
    ("Cloud batch", "—", "—", "✓", Feature.CLOUD_BATCH),
    ("Audit trail", "—", "—", "✓", Feature.AUDIT_TRAIL),
    ("Team workspace", "—", "—", "✓", Feature.TEAM_WORKSPACE),
    ("Job webhooks", "—", "—", "✓", Feature.WEBHOOK_NOTIFICATIONS),
    ("ELN / LIMS connectors", "—", "—", "✓", Feature.ELN_CONNECTORS),
    ("Compliance & validation pack", "—", "—", "✓", Feature.COMPLIANCE_PACK),
    ("Identity & metering", "—", "—", "✓", Feature.IDENTITY_METERING),
]
