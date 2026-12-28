/** Rows shown before GET /ui/tier-comparison succeeds, and kept if it fails. */
export const TIER_ROWS_FALLBACK = [
  { feature: "Vina docking", academic: "✓", pro: "✓", enterprise: "✓" },
  { feature: "GNINA rescoring (GPU edition)", academic: "—", pro: "✓", enterprise: "✓" },
  // Academic is "—", not "Teaser": there is no Academic consensus panel and
  // require_pro refuses the run. Kept in step with TIER_COMPARISON_ROWS in
  // src/docking_pro/shared/upgrade.py (tests/test_doc_claims_match_code.py).
  { feature: "Vinardo scoring + consensus rank (CPU)", academic: "—", pro: "✓", enterprise: "✓" },
  { feature: "PLIP / ADMET", academic: "—", pro: "✓", enterprise: "✓" },
  { feature: "Batch CSV", academic: "—", pro: "✓", enterprise: "✓" },
  { feature: "Cloud batch / audit", academic: "—", pro: "—", enterprise: "✓" },
];
