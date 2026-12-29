/** Does this target have a binding site a run could place a box on?
 *
 * The three branches mirror `BINDING_SITE_SOURCES` in
 * `pipeline/grid_box.py`, in the order `resolve_docking_box` tries them:
 * explicit coordinates, the structure's co-crystal ligand, then a detected
 * pocket. The first and third are config facts the client can read straight
 * after a PATCH. The second is not: a configured `native_ligand_resname` is
 * only a site if that residue is in the structure, which only the server can
 * check — it arrives as `binding_site_targets` on the first-run status.
 *
 * Leaving the co-crystal branch out is what stopped the guided wizard on
 * step 2 for the shipped VKORC1/SWF demo: the one site source that is an
 * observation rather than a prediction did not count, so Continue stayed
 * disabled while the page's own Site line already named the bound molecule.
 */

export type ReceptorEntry = Record<string, unknown> | undefined;

function hasTypedBox(entry: ReceptorEntry): boolean {
  if (!entry) return false;
  const center = entry.force_center;
  const size = entry.force_size;
  return Array.isArray(center) && Array.isArray(size) && center.length >= 3 && size.length >= 3;
}

function hasAppliedPocket(entry: ReceptorEntry): boolean {
  return !!entry && entry.selected_pocket != null;
}

function serverSaysCocrystal(target: string | null, siteTargets: string[] | undefined): boolean {
  return !!target && Array.isArray(siteTargets) && siteTargets.includes(target);
}

export function entryHasBindingSite(
  entry: ReceptorEntry,
  target: string | null,
  siteTargets: string[] | undefined,
): boolean {
  if (!entry) return false;
  if (hasTypedBox(entry)) return true;
  if (hasAppliedPocket(entry)) return true;
  return serverSaysCocrystal(target, siteTargets);
}

/** True when a co-crystal ligand is the *only* site this target has.
 *
 * Step 2 says so in words, because "you already have a site, and a better one
 * than a prediction" is not something a user can infer from a page whose only
 * button looks for pockets.
 */
export function siteIsCocrystalOnly(
  entry: ReceptorEntry,
  target: string | null,
  siteTargets: string[] | undefined,
): boolean {
  if (!entry) return false;
  if (hasTypedBox(entry) || hasAppliedPocket(entry)) return false;
  return serverSaysCocrystal(target, siteTargets);
}
