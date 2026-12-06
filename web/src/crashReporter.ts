/**
 * Opt-in crash reporting. Errors are always kept locally (last one only) so
 * Settings can show exactly what a report would contain; a report is sent
 * only while the server says crash reporting is enabled. Off by default.
 */
import { api, type CrashReportInput } from "./api";

const MAX_SENDS_PER_SESSION = 5;
let enabled = false;
let installed = false;
let sends = 0;
const sentKeys = new Set<string>();
let lastReport: CrashReportInput | null = null;
const listeners = new Set<() => void>();

export function setCrashReportingEnabled(on: boolean): void {
  enabled = on;
}

export function lastCrashReport(): CrashReportInput | null {
  return lastReport;
}

export function onCrashCaptured(fn: () => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

function currentRoute(): string {
  // MemoryRouter keeps the in-app route out of location; the visible page title is enough.
  return (window.location.pathname || "/").split("?")[0];
}

export function buildReport(kind: string, err: unknown): CrashReportInput {
  const e = err instanceof Error ? err : null;
  return {
    kind,
    message: e ? `${e.name}: ${e.message}` : String(err ?? "unknown error"),
    stack: e?.stack || "",
    route: currentRoute(),
    user_agent: navigator.userAgent,
    occurred_at: new Date().toISOString(),
  };
}

/** A sample report for the Settings preview when no error has happened yet. */
export function sampleReport(): CrashReportInput {
  return buildReport("example", new Error("Example error (nothing happened; this shows the format)"));
}

export function captureError(kind: string, err: unknown): void {
  const report = buildReport(kind, err);
  lastReport = report;
  listeners.forEach((fn) => fn());
  if (!enabled || sends >= MAX_SENDS_PER_SESSION) return;
  const key = `${report.kind}:${report.message}`;
  if (sentKeys.has(key)) return;
  sentKeys.add(key);
  sends += 1;
  void api.sendCrashReport(report).catch(() => {
    /* reporting must never cause another error */
  });
}

export function installCrashReporter(): void {
  if (installed) return;
  installed = true;
  window.addEventListener("error", (ev) => captureError("error", ev.error ?? ev.message));
  window.addEventListener("unhandledrejection", (ev) => captureError("unhandledrejection", ev.reason));
}
