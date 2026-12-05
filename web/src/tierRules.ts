/**
 * Tier rules shared by every page, so Export, beginner Results and Streamlit agree.
 * Server source of truth: workflow/station_io.export_station_zip (Pro and Enterprise).
 */
export type TierName = "academic" | "pro" | "enterprise";

/** One-project backup ZIP (download + restore) is Pro and Enterprise. */
export function canStationZip(tier: TierName): boolean {
  return tier === "pro" || tier === "enterprise";
}

/** Methods paragraph download follows the same Pro+ rule as New docking step 5. */
export function canDownloadMethods(tier: TierName): boolean {
  return tier === "pro" || tier === "enterprise";
}
