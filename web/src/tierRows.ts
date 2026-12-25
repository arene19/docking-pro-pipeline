/** Rows shown before GET /ui/tier-comparison succeeds, and kept if it fails. */
export const TIER_ROWS_FALLBACK = [
  { feature: "Vina docking", academic: "✓", pro: "✓", enterprise: "✓" },
  { feature: "GNINA rescoring (GPU edition)", academic: "—", pro: "✓", enterprise: "✓" },
  { feature: "Vinardo scoring + consensus rank (CPU)", academic: "Teaser", pro: "✓", enterprise: "✓" },
  { feature: "PLIP / ADMET", academic: "—", pro: "✓", enterprise: "✓" },
  { feature: "Batch CSV", academic: "—", pro: "✓", enterprise: "✓" },
  { feature: "Cloud batch / audit", academic: "—", pro: "—", enterprise: "✓" },
];
