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
