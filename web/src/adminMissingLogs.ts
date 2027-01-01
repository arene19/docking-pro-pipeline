/** The Admin run-history warning for runs whose audit log has gone (KNOWN-PROBLEMS #54). */
export function missingLogWarning(rows: { run_id: string }[] | undefined): string | null {
  if (!rows || rows.length === 0) return null;
  const ids = rows.map((r) => r.run_id).slice(0, 5).join(", ");
  const more = rows.length > 5 ? ` and ${rows.length - 5} more` : "";
  return `Audit log missing for ${rows.length} run${rows.length === 1 ? "" : "s"}: ${ids}${more}. The run folder was deleted or moved.`;
}
