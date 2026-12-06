/** Trigger a browser file download. Returns a user-facing location hint. */
export function triggerDownload(
  blob: Blob,
  filename: string,
  exportPath?: string | null,
): string {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  if (exportPath) {
    return `Saved as ${filename}. Browser copy: Downloads folder. Project copy: ${exportPath}`;
  }
  return `Saved as ${filename} — check your Downloads folder (or the browser download bar).`;
}

/** Sentence for an export that produced nothing. Never the saved-file sentence. */
export function nothingExported(reason: string): string {
  return `Nothing was exported: ${reason} No file was saved.`;
}

/** What a finished download request should tell the user. */
export type DownloadOutcome = { kind: "success" | "notice"; text: string };

/**
 * Save the file, or say why nothing was saved. An empty export (server flag or a
 * zero-byte body) never produces the saved-file sentence. A partial export keeps
 * its server note next to the saved sentence.
 */
export function finishDownload(
  res: {
    blob: Blob;
    filename: string;
    exportPath?: string | null;
    empty?: boolean;
    emptyReason?: string;
    note?: string;
  },
  fallbackReason: string,
): DownloadOutcome {
  if (res.empty || res.blob.size === 0) {
    return { kind: "notice", text: nothingExported(res.emptyReason || fallbackReason) };
  }
  const saved = triggerDownload(res.blob, res.filename, res.exportPath);
  return { kind: "success", text: res.note ? `${saved} Note: ${res.note}` : saved };
}

/** Message after generating publication figures; zero files is "nothing exported". */
export function figuresMessage(count: number, caption?: string | null): string {
  if (count <= 0) {
    return nothingExported(
      `no publication figures could be built from the current results.${caption ? ` ${caption}` : ""}`,
    );
  }
  return `Figures saved (${count} file(s)).${caption ? ` ${caption}` : ""}`;
}
