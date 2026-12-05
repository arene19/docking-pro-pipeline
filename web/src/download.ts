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

/** Message after generating publication figures; zero files is "nothing exported". */
export function figuresMessage(count: number, caption?: string | null): string {
  if (count <= 0) {
    return nothingExported(
      `no publication figures could be built from the current results.${caption ? ` ${caption}` : ""}`,
    );
  }
  return `Figures saved (${count} file(s)).${caption ? ` ${caption}` : ""}`;
}
