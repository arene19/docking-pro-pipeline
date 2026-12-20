/** Reconcile a multi-select filter with the options that currently exist (14#7).
 *
 * The Hits filters on the results page used to be seeded only when empty, so a
 * selection made for one run survived a switch of run, scope or station: rows
 * whose target was not in the stale selection were filtered out, and the table
 * read "No rows match the current filters" with nothing to say why. With
 * several targets it was quieter still — only the new ones disappeared.
 *
 * Pure, and separate from the hook that calls it, so the behaviour can be
 * tested rather than asserted against the source text.
 *
 * @param previous the options present the last time this ran, or null on the
 *   first run, when there is nothing to compare against
 * @param options the options present now
 * @param selected what the user currently has selected
 * @returns the selection to apply, ordered as `options` is
 */
export function reconcileFilterSelection(
  previous: readonly string[] | null,
  options: readonly string[],
  selected: readonly string[],
): string[] {
  if (!options.length) return [...selected];
  // First run: an empty filter means "everything" to the table, so fill it in
  // to match what the checkboxes show; a filter already set is the user's.
  if (previous === null) return selected.length ? [...selected] : [...options];

  const known = new Set(previous);
  const offered = new Set(options);
  // Keep what the user deselected, but only among options that still exist.
  const kept = selected.filter((value) => offered.has(value));
  // Anything that has only just appeared is shown: new rows must never be
  // hidden by a filter the user set for different data.
  const appeared = options.filter((value) => !known.has(value));
  const next = new Set([...kept, ...appeared]);
  // Everything deselected while options exist would present a table with every
  // row filtered out. An empty filter already means "everything" to the table,
  // so fall back to that rather than to a contradiction.
  if (!next.size) return [...options];
  return options.filter((value) => next.has(value));
}
