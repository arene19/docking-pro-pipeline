const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined)?.replace(/\/$/, "") || "";

export const USER_LOGGED_OUT_KEY = "arene_user_logged_out";
/** Dispatched when an authenticated request returns 401 — AppProvider clears session.
 *  `event.detail` is the server's error sentence. */
export const AUTH_LOST_EVENT = "arene_auth_lost";
/** Server 401 detail prefix when the key's owner was moved back to pending (auth.py). */
export const PENDING_APPROVAL_DETAIL = "Account pending approval";
/** Server 403 detail when the shared env key is used while Enterprise SSO is on (auth.py). */
const SHARED_KEY_REJECTED_DETAIL = "Enterprise SSO is enabled. Use a per-user API key";
const API_KEY_LS = "arene_api_key";
const API_KEY_SESSION = "arene_api_key_session";

function apiKey(): string | null {
  return localStorage.getItem(API_KEY_LS) || sessionStorage.getItem(API_KEY_SESSION);
}

/** The key requests are sent with, if any. */
export function storedApiKey(): string | null {
  return apiKey();
}

/**
 * Persist API key. remember=true → localStorage (survives relaunch); false (the
 * default, 13#10) → this browser session only, so a long-lived key does not stay
 * on a shared PC after the browser closes.
 */
export function setApiKey(key: string, remember = false) {
  const trimmed = key.trim();
  sessionStorage.removeItem(API_KEY_SESSION);
  localStorage.removeItem(API_KEY_LS);
  if (remember) {
    localStorage.setItem(API_KEY_LS, trimmed);
  } else {
    sessionStorage.setItem(API_KEY_SESSION, trimmed);
  }
  localStorage.removeItem(USER_LOGGED_OUT_KEY);
}

export function clearApiKey() {
  localStorage.removeItem(API_KEY_LS);
  sessionStorage.removeItem(API_KEY_SESSION);
}

export function hasStoredApiKey(): boolean {
  return Boolean(apiKey());
}

function notifyAuthLost(detail = "") {
  try {
    window.dispatchEvent(new CustomEvent(AUTH_LOST_EVENT, { detail }));
  } catch {
    /* ignore */
  }
}

/** True when the server refused the stored key itself (not a per-endpoint permission 403). */
export function isStoredKeyRejected(status: number, detail: string): boolean {
  if (status === 401) return true;
  return status === 403 && detail.startsWith(SHARED_KEY_REJECTED_DETAIL);
}

/** Clear the stored key and tell AppProvider, when the server rejected the key itself. */
async function failAuthenticated(res: Response, notify = true): Promise<never> {
  const { text, coded } = await parseError(res);
  if (notify && isStoredKeyRejected(res.status, text)) {
    clearApiKey();
    notifyAuthLost(text);
  }
  throw new ApiError(text, res.status, coded);
}

/** A coded failure as the API sends it (docking_pro.errors / catalogue.json). */
export type CodedError = {
  code: string;
  title: string;
  hint: string;
  ref: string;
  help_url?: string;
  /**
   * The few facts the UI needs beyond the message, when the server sends any.
   * A cancel that lost the race carries `job_status`, the status the job
   * stopped in — see `finishedJobStatus`.
   */
  fields?: Record<string, unknown>;
};

/** True for the coded-error body the API returns for every AreneError. */
export function isCodedError(body: unknown): body is CodedError {
  const rec = asRecord(body);
  return (
    !!rec &&
    typeof rec.code === "string" &&
    /^E\d{4}$/.test(rec.code) &&
    typeof rec.title === "string" &&
    typeof rec.ref === "string"
  );
}

/** "E2104 · ref 7KQ-4F2" — the one string the user reads out to us. */
export function codedErrorLabel(e: CodedError): string {
  return `${e.code} \u00b7 ref ${e.ref}`;
}

/** Error thrown for a non-2xx API answer; ``status`` is the HTTP status code. */
export class ApiError extends Error {
  status: number;
  /** Set when the server answered with a coded error; drives the Report button. */
  coded?: CodedError;
  constructor(message: string, status: number, coded?: CodedError) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    if (coded) this.coded = coded;
  }
}

export function apiErrorStatus(e: unknown): number | null {
  return e instanceof ApiError ? e.status : null;
}

/**
 * The status a job had already reached when a cancel arrived, or null.
 *
 * A cancel that loses the race is not a failure, so the Run page shows the
 * status instead of a red box. The server says so with `E3021` and a
 * `job_status` field; the regex is the pre-catalogue sentence
 * ("Job already finished (cancelled)"), kept so an older API still settles the
 * badge instead of showing an error.
 */
export function finishedJobStatus(e: unknown): string | null {
  const coded = e instanceof ApiError ? e.coded : undefined;
  if (coded?.code === "E3021") {
    const status = coded.fields?.job_status;
    if (typeof status === "string" && status.trim()) return status.trim().toLowerCase();
  }
  if (apiErrorStatus(e) !== 409) return null;
  const text = e instanceof Error ? e.message : String(e);
  const match = /already finished \((\w+)\)/i.exec(text);
  return match ? match[1].toLowerCase() : null;
}

export type ResultsScopeQuery = { view_scope?: string; selected_run_id?: string | null };

function scopeQuery(q: URLSearchParams, scope?: ResultsScopeQuery) {
  if (scope?.view_scope) q.set("view_scope", scope.view_scope);
  if (scope?.selected_run_id) q.set("selected_run_id", scope.selected_run_id);
  return q;
}

export type StationRunSummary = {
  run_id: string;
  status?: string;
  started_at?: string | null;
  finished_at?: string | null;
  completed_at?: string | null;
  error?: string | null;
};

/** Sentences for a pipeline validation result ({ok, messages, errors}); shared by Dry-run and Start. */
export function validationFailureText(result: { errors?: unknown; messages?: unknown }): string {
  const list = (v: unknown) =>
    Array.isArray(v) ? v.map((x) => String(x ?? "").trim()).filter(Boolean) : [];
  const errors = list(result.errors);
  return (errors.length ? errors : list(result.messages)).join("; ") || "validation failed";
}

function asRecord(v: unknown): Record<string, unknown> | null {
  return v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : null;
}

function joinSentences(parts: string[]): string {
  return parts
    .map((p) => p.trim())
    .filter(Boolean)
    .map((p) => (/[.!?]$/.test(p) ? p : `${p}.`))
    .join(" ");
}

/** Turn any FastAPI ``detail`` (string, object, or 422 list) into readable sentences. */
export function formatErrorDetail(detail: unknown): string {
  if (detail == null || detail === "") return "";
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    // FastAPI/pydantic 422: [{loc, msg, ...}]
    return joinSentences(
      detail.map((item) => {
        const rec = asRecord(item);
        if (!rec) return String(item);
        const loc = Array.isArray(rec.loc)
          ? rec.loc.filter((p) => p !== "body" && typeof p === "string").join(".")
          : "";
        const msg = String(rec.msg ?? rec.message ?? JSON.stringify(rec));
        return loc ? `${loc}: ${msg}` : msg;
      }),
    );
  }
  const rec = asRecord(detail);
  if (!rec) return String(detail);
  // A coded error: the title says what happened, the hint says what to do, and the
  // code and ref are what the user quotes back to us.
  if (isCodedError(rec)) {
    return joinSentences([rec.title, rec.hint]) + ` (${codedErrorLabel(rec)})`;
  }
  // Pipeline validation result from POST /jobs (run_validation=true).
  if ("ok" in rec && ("errors" in rec || "messages" in rec)) {
    return `Validation failed: ${validationFailureText(rec)}`;
  }
  const parts: string[] = [];
  if (typeof rec.message === "string") parts.push(rec.message);
  else if (typeof rec.detail === "string") parts.push(rec.detail);
  if (Array.isArray(rec.invalid)) {
    for (const row of rec.invalid) {
      const r = asRecord(row);
      if (!r) continue;
      const name = String(r.name ?? "").trim();
      const msg = String(r.message ?? "invalid").trim();
      parts.push(name ? `${name}: ${msg}` : msg);
    }
  }
  if (Array.isArray(rec.duplicate_names) && rec.duplicate_names.length) {
    parts.push(`Name already used: ${rec.duplicate_names.map(String).join(", ")}`);
  }
  if (Array.isArray(rec.duplicate_structures)) {
    for (const row of rec.duplicate_structures) {
      const r = asRecord(row);
      if (!r) continue;
      const matches = Array.isArray(r.matches) ? r.matches.map(String).join(", ") : "";
      parts.push(`${String(r.name ?? "")} is the same structure as ${matches || "another ligand"}`);
    }
  }
  if (Array.isArray(rec.errors)) {
    parts.push(...rec.errors.map((e) => (typeof e === "string" ? e : formatErrorDetail(e))));
  }
  return parts.length ? joinSentences(parts) : JSON.stringify(detail);
}

async function parseError(res: Response): Promise<{ text: string; coded?: CodedError }> {
  let detail: unknown = res.statusText;
  let coded: CodedError | undefined;
  try {
    const body = await res.json();
    // A coded error is the whole body, not a `detail` field.
    if (isCodedError(body)) {
      coded = body;
      detail = body;
    } else {
      detail = body?.detail ?? body;
    }
  } catch {
    /* ignore */
  }
  const text = formatErrorDetail(detail) || res.statusText || `HTTP ${res.status}`;
  return coded ? { text, coded } : { text };
}


async function request<T>(
  path: string,
  init: RequestInit = {},
  opts: { authLost?: boolean; apiKey?: string } = {},
): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");
  if (init.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const key = opts.apiKey ?? apiKey();
  if (key) headers.set("X-API-Key", key);
  const res = await fetch(`${API_BASE}${path}`, { ...init, headers });
  if (!res.ok) await failAuthenticated(res, opts.authLost !== false);
  if (res.status === 204) return undefined as T;
  const ct = res.headers.get("content-type") || "";
  if (ct.includes("application/json")) return res.json() as Promise<T>;
  return res.text() as unknown as T;
}

export type Station = { id: string; name: string; description?: string };

/** GET /stations — openable stations plus the reasons the list may be short. */
export type StationList = {
  stations: Station[];
  /** Visible folders whose station.yaml could not be read. */
  unreadable?: { id: string; error: string }[];
  /** Visible folders with no station.yaml (name is taken, cannot be opened). */
  incomplete?: { id: string }[];
  /** Every station folder on disk, granted or not. */
  on_disk?: number;
  /** Folders on disk this login was not granted. */
  hidden_count?: number;
  /** Visible folder names a new station cannot reuse. */
  taken_ids?: string[];
  can_create?: boolean;
  role?: string | null;
};

/** Mirror of workspace.manager.sanitize_station_id. */
export function sanitizeStationId(name: string): string {
  const cleaned = name
    .trim()
    .replace(/[^A-Za-z0-9_-]+/g, "_")
    .replace(/_+/g, "_")
    .replace(/^_+|_+$/g, "");
  return cleaned || "Station";
}

export type StationTransferInventoryItem = { name: string; label: string; pdb_id?: string };

export type StationTransferInventory = {
  station_id: string;
  proteins: StationTransferInventoryItem[];
  ligands: StationTransferInventoryItem[];
};

export type StationTransferResult = {
  source_station_id: string;
  dest_station_id: string;
  copied_proteins: string[];
  copied_ligands: string[];
  skipped_proteins: string[];
  skipped_ligands: string[];
  overwritten_proteins: string[];
  overwritten_ligands: string[];
  omitted_proteins?: string[];
  binding_sites_not_copied?: string[];
  errors: string[];
  files_copied: string[];
};
export type MasterConfig = {
  project_name?: string;
  receptors?: Record<string, Record<string, unknown>>;
  ligands?: Record<string, Record<string, unknown> | string>;
  docking_params?: Record<string, unknown>;
  workflow?: Record<string, unknown>;
};

export type PublicationFigurePlanItem = {
  id: string;
  title: string;
  ready: boolean;
  reason: string;
};

export type ClientConfig = {
  ui: string;
  tier: string;
  version?: string;
  api_key_required: boolean;
  local_api_key?: string;
  sso_enabled?: boolean;
  sso_providers?: string[];
  rbac_active?: boolean;
  /** Plain-language license state; the Layout shows `message` as a banner. */
  license?: LicenseStatus;
};

/** Mirrors `license_status()` in src/docking_pro/licensing/license_manager.py. */
export type LicenseStatus = {
  /**
   * Every value `license_status()` returns. #158 added "unlicensed", which the
   * server emitted then (PR #140). The licence hardening changed the set: a paid
   * tier now needs a verified signature, so "unlicensed" cannot occur; "No key"
   * is "missing" on every build, so "not_required" is gone; and a key past its
   * date keeps its tier, so "expired" became "maintenance_expired": its update
   * period has ended, its tier is kept for good, and only newer releases stop
   * installing.
   */
  state: "valid" | "missing" | "invalid" | "maintenance_expired" | "downgraded";
  severity: "ok" | "info" | "warning" | "error";
  message: string;
  reason_code?: string;
  requested_tier?: string;
  effective_tier?: string;
  licensed_tier?: string | null;
  expiry?: string | null;
  customer_build?: boolean;
  /** Whether this install reads as a customer deployment. */
  production?: boolean;
  /** Set when the build-mode marker shows signs of having been shadowed. */
  build_marker_tampered?: boolean;
  /** Who signed the installed key: the vendor, the test-suite issuer, or nobody. */
  provenance?: "vendor" | "development" | "none";
};

export type DesktopExchangeResult = {
  email: string;
  role: string;
  display_name?: string | null;
  pending: boolean;
  api_key?: string;
};

async function downloadBlob(path: string, fallbackName: string) {
  const headers = new Headers();
  const key = apiKey();
  if (key) headers.set("X-API-Key", key);
  const res = await fetch(`${API_BASE}${path}`, { headers });
  if (!res.ok) await failAuthenticated(res);
  const blob = await res.blob();
  const cd = res.headers.get("Content-Disposition") || "";
  const match = /filename="?([^";]+)"?/i.exec(cd);
  const exportPath = res.headers.get("X-Arene-Export-Path") || undefined;
  return {
    blob,
    filename: match?.[1] || fallbackName,
    exportPath,
    /** Server said there was nothing to export (header-only CSV, missing report). */
    empty: res.headers.get("X-Arene-Export-Empty") === "1",
    /** Server's own sentence for an empty export, when it gave one. */
    emptyReason: res.headers.get("X-Arene-Export-Empty-Reason") || undefined,
    /** Partial-export note (e.g. poses skipped); shown next to the saved message. */
    note: res.headers.get("X-Arene-Export-Note") || undefined,
    count: Number(res.headers.get("X-Arene-Export-Count") || "") || undefined,
  };
}

function clientTimezone(): string | undefined {
  try {
    return (
      localStorage.getItem("arene_client_timezone") ||
      Intl.DateTimeFormat().resolvedOptions().timeZone ||
      undefined
    );
  } catch {
    return undefined;
  }
}

function poseExportQuery(sel: PoseExportQuery): string {
  const q = withTimezone(new URLSearchParams());
  if (sel.view_scope) q.set("view_scope", sel.view_scope);
  if (sel.selected_run_id) q.set("selected_run_id", sel.selected_run_id);
  if (sel.target) q.set("target", sel.target);
  if (sel.stem) q.set("stem", sel.stem);
  if (sel.models?.length) q.set("models", sel.models.join(","));
  if (sel.run_id) q.set("run_id", sel.run_id);
  if (sel.top_n != null) q.set("top_n", String(sel.top_n));
  if (sel.poses_per_ligand != null) q.set("poses_per_ligand", String(sel.poses_per_ligand));
  return q.toString();
}

function withTimezone(q: URLSearchParams) {
  const tz = clientTimezone();
  if (tz) q.set("timezone", tz);
  return q;
}

export const api = {
  uiMode: () => request<{ ui: string }>("/ui/mode"),
  clientConfig: () => request<ClientConfig>("/ui/client-config"),
  exchangeDesktopAuth: (
    desktop_auth_code: string,
    source: "desktop" | "browser" = "desktop",
  ) =>
    // A bad one-use code must not log out a working session: no auth-lost on 401.
    request<DesktopExchangeResult>(
      "/ui/desktop-exchange",
      {
        method: "POST",
        body: JSON.stringify({ desktop_auth_code, source }),
      },
      { authLost: false },
    ),
  health: () => request<{ status: string }>("/health"),
  listStations: () => request<StationList>("/stations"),
  /**
   * 13#6: try a key without storing it. A rejected key throws here and does not
   * end the current session (no AUTH_LOST, stored key untouched).
   */
  probeApiKey: (key: string) =>
    request<StationList>("/stations", {}, { apiKey: key.trim(), authLost: false }),
  createStation: (name: string, description = "") =>
    request<{ id: string; meta?: Record<string, unknown> }>("/stations", {
      method: "POST",
      body: JSON.stringify({ name, description }),
    }),
  getStation: (stationId: string) =>
    request<{
      id: string;
      meta: Record<string, unknown>;
      delete_blockers: string[];
    }>(`/stations/${stationId}`),
  deleteStation: (stationId: string) =>
    request<{ deleted: string }>(`/stations/${stationId}`, { method: "DELETE" }),
  transferInventory: (stationId: string) =>
    request<StationTransferInventory>(`/stations/${stationId}/transfer/inventory`),
  transferAssets: (
    destStationId: string,
    body: {
      source_station_id: string;
      proteins?: string[];
      ligands?: string[];
      overwrite?: boolean;
    },
  ) =>
    request<StationTransferResult>(`/stations/${destStationId}/transfer`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
  getConfig: (stationId: string) =>
    request<{ station_id: string; master: MasterConfig }>(`/stations/${stationId}/config`),
  putConfig: (stationId: string, patch: Partial<MasterConfig>) =>
    request<{ station_id: string; master: MasterConfig }>(`/stations/${stationId}/config`, {
      method: "PUT",
      body: JSON.stringify(patch),
    }),
  runPreflight: (
    stationId: string,
    opts: { tautomer_enum?: boolean; n_cpu?: number; cloud_backend?: string } = {},
  ) => {
    const q = new URLSearchParams();
    if (opts.tautomer_enum != null) q.set("tautomer_enum", String(opts.tautomer_enum));
    if (opts.n_cpu != null) q.set("n_cpu", String(opts.n_cpu));
    if (opts.cloud_backend) q.set("cloud_backend", opts.cloud_backend);
    const qs = q.toString();
    return request<RunPreflight>(`/stations/${stationId}/run/preflight${qs ? `?${qs}` : ""}`);
  },
  resolveOnboarding: (stationId: string, mode: "demo" | "empty") =>
    // station_id/created_station: the demo goes to a station of its own when
    // this one already holds work, so it is never overwritten (05#3).
    request<{
      ok: boolean;
      mode: string;
      station_id?: string;
      created_station?: boolean;
      master?: MasterConfig;
    }>(
      `/stations/${stationId}/onboarding/resolve`,
      { method: "POST", body: JSON.stringify({ mode }) },
    ),
  firstRunStatus: (stationId: string) =>
    request<FirstRunStatus>(`/stations/${stationId}/first-run/status`),
  firstRunAction: (stationId: string, action: "complete" | "skip" | "reset") =>
    request<FirstRunStatus & { ok: boolean; action: string }>(
      `/stations/${stationId}/first-run/status`,
      { method: "POST", body: JSON.stringify({ action }) },
    ),
  downloadDiagnostics: async () => {
    const { blob, filename } = await downloadBlob("/ui/diagnostics", "docking_pro_diagnostics.txt");
    return { blob, filename };
  },
  tierComparison: () =>
    request<{
      rows: Array<{ feature: string; academic: string; pro: string; enterprise: string }>;
      upgrade_url: string;
      tier: string;
    }>("/ui/tier-comparison"),
  screening: (stationId: string, limit = 200) =>
    request<{ total: number; rows: Record<string, string>[] }>(
      `/stations/${stationId}/results/screening?limit=${limit}`,
    ),
  runs: (stationId: string) =>
    request<{ runs: StationRunSummary[] }>(`/stations/${stationId}/runs`),
  runManifest: (stationId: string, runId: string) =>
    request<Record<string, unknown>>(
      `/stations/${stationId}/runs/${encodeURIComponent(runId)}/manifest`,
    ),
  runNotes: (stationId: string, runId: string) =>
    request<RunNotes>(`/stations/${stationId}/runs/${encodeURIComponent(runId)}/notes`),
  dryRun: (body: Record<string, unknown>) =>
    request<{ ok: boolean; errors?: string[]; messages?: string[]; dry_run_passed?: boolean }>(
      "/jobs/dry-run",
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    ),
  submitJob: (body: Record<string, unknown>) =>
    request<{ job_id: string; status: string }>("/jobs", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  getJob: (jobId: string) => request<Record<string, unknown>>(`/jobs/${jobId}`),
  /** Newest queued/running job for a station from the server job store (survives refresh). */
  activeJob: (stationId: string) =>
    request<{ job: Record<string, unknown> | null }>(
      `/jobs/active?${new URLSearchParams({ station_id: stationId })}`,
    ),
  cancelJob: (jobId: string) =>
    request<{ job_id: string; status: string; cancelled: boolean }>(`/jobs/${jobId}/cancel`, {
      method: "POST",
    }),
  liveLog: (stationId: string, offset?: number | null, maxChars = 12000) => {
    const q = new URLSearchParams({ max_chars: String(maxChars) });
    if (offset != null && offset >= 0) q.set("offset", String(offset));
    return request<{
      station_id: string;
      path: string;
      size: number;
      offset: number | null;
      next_offset: number;
      text: string;
    }>(`/stations/${stationId}/logs/live?${q}`);
  },
  exportCsvUrl: (stationId: string) => `/stations/${stationId}/exports/screening.csv`,
  downloadExportCsv: (stationId: string) =>
    downloadBlob(`/stations/${stationId}/exports/screening.csv`, `${stationId}_screening.csv`),
  downloadExportSummary: (stationId: string) =>
    downloadBlob(`/stations/${stationId}/exports/summary.txt`, `${stationId}_summary.txt`),

  setupCapabilities: (stationId: string) =>
    request<SetupCapabilities>(`/stations/${stationId}/setup/capabilities`),

  fetchProtein: (stationId: string, body: ProteinFetchRequest) =>
    request<ProteinFetchResult>(`/stations/${stationId}/receptors/fetch`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  detectPockets: (
    stationId: string,
    target: string,
    body: { method?: string; padding?: number; top_n?: number; download_if_missing?: boolean } = {},
  ) =>
    request<{
      pockets: DetectedPocket[];
      method: string;
      pdb_path_used: string;
      selection_required?: boolean;
      recommended_pocket_id?: number | null;
    }>(
      `/stations/${stationId}/receptors/${encodeURIComponent(target)}/pockets/detect`,
      { method: "POST", body: JSON.stringify(body) },
    ),

  patchGrid: (stationId: string, target: string, body: GridPatch) =>
    request<{ receptor: Record<string, unknown>; master: MasterConfig }>(
      `/stations/${stationId}/receptors/${encodeURIComponent(target)}/grid`,
      { method: "PATCH", body: JSON.stringify(body) },
    ),

  uploadReceptor: async (stationId: string, target: string, file: File, kind: "structure" | "ensemble") => {
    const form = new FormData();
    form.append("kind", kind);
    form.append("file", file);
    const headers = new Headers();
    const key = apiKey();
    if (key) headers.set("X-API-Key", key);
    const res = await fetch(
      `${API_BASE}/stations/${stationId}/receptors/${encodeURIComponent(target)}/upload`,
      { method: "POST", headers, body: form },
    );
    if (!res.ok) {
      let detail = res.statusText;
      try {
        const body = await res.json();
        detail = body.detail || JSON.stringify(body);
      } catch {
        /* ignore */
      }
      throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    }
    return res.json() as Promise<{
      target: string;
      custom_pdb_path?: string;
      ensemble_members?: string[];
      atom_count?: number;
      chain_ids?: string[];
      master: MasterConfig;
    }>;
  },

  runRedocking: (stationId: string, target: string) =>
    request<RedockingResult>(
      `/stations/${stationId}/receptors/${encodeURIComponent(target)}/validate/redocking`,
      { method: "POST", body: JSON.stringify({}) },
    ),

  getRedocking: (stationId: string, target: string) =>
    request<{ result: RedockingResult | null }>(
      `/stations/${stationId}/receptors/${encodeURIComponent(target)}/validate/redocking`,
    ),

  runValidationChecklist: (
    stationId: string,
    target: string,
    body: { ref_ligand_name?: string | null; ref_ligand_smiles?: string | null } = {},
  ) =>
    request<ValidationChecklistResult>(
      `/stations/${stationId}/receptors/${encodeURIComponent(target)}/validate/checklist`,
      { method: "POST", body: JSON.stringify(body) },
    ),

  uploadStructures: async (stationId: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    const headers = new Headers();
    const key = apiKey();
    if (key) headers.set("X-API-Key", key);
    const res = await fetch(`${API_BASE}/stations/${stationId}/ligands/upload/structures`, {
      method: "POST",
      headers,
      body: form,
    });
    if (!res.ok) {
      let detail = res.statusText;
      try {
        const body = await res.json();
        detail = body.detail || JSON.stringify(body);
      } catch {
        /* ignore */
      }
      throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    }
    return res.json() as Promise<{
      imported: Record<string, string>;
      errors: string[];
      added: number;
      master: MasterConfig;
    }>;
  },

  lookupPubChem: (stationId: string, query: string) =>
    request<PubChemLookupResult>(`/stations/${stationId}/ligands/pubchem/lookup`, {
      method: "POST",
      body: JSON.stringify({ query }),
    }),

  /** 14#10: change one ligand's SMILES, validated and canonicalised server-side. */
  editLigandSmiles: (stationId: string, name: string, smiles: string) =>
    request<{ station_id: string; ligand: Record<string, unknown>; master: MasterConfig }>(
      `/stations/${stationId}/ligands/${encodeURIComponent(name)}/smiles`,
      { method: "PUT", body: JSON.stringify({ smiles }) },
    ),

  validateAddLigands: (stationId: string, entries: LigandAddEntry[]) =>
    request<LigandAddResult>(`/stations/${stationId}/ligands/validate-add`, {
      method: "POST",
      body: JSON.stringify({ entries }),
    }),

  listLibraryPresets: (stationId: string) =>
    request<{
      enabled: boolean;
      disclaimer: string;
      presets: Array<{
        id: string;
        title: string;
        description: string;
        n_ligands: number;
      }>;
    }>(`/stations/${stationId}/library-presets`),

  applyLibraryPreset: (stationId: string, presetId: string) =>
    request<{ added: number; skipped: number; master: MasterConfig }>(
      `/stations/${stationId}/library-presets/${encodeURIComponent(presetId)}/apply`,
      { method: "POST", body: JSON.stringify({}) },
    ),

  expandStereoisomers: (
    stationId: string,
    body: { base_name: string; smiles: string; max_isomers?: number; persist?: boolean },
  ) =>
    request<{
      entries: Array<{ name: string; smiles: string }>;
      added: number;
      replaced?: string[];
      master?: MasterConfig;
    }>(
      `/stations/${stationId}/ligands/chemistry/stereoisomers`,
      { method: "POST", body: JSON.stringify(body) },
    ),

  listWarheads: (stationId: string) =>
    request<{
      choices: string[];
      presets: Array<{ name: string; label: string; target_residue_types: string[] }>;
      covalent_enabled: boolean;
    }>(`/stations/${stationId}/ligands/warheads`),

  enantiomerPair: (
    stationId: string,
    body: {
      base_name: string;
      smiles: string;
      persist?: boolean;
      active?: boolean;
      overwrite?: boolean;
    },
  ) =>
    request<{
      rows: Array<{ name: string; suffix: string; stereocenters: string; smiles: string }>;
      warnings: string[];
      added: number;
      master?: MasterConfig;
    }>(`/stations/${stationId}/ligands/chemistry/enantiomer-pair`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  structurePreview: (
    stationId: string,
    body: {
      smiles: string;
      name?: string;
      large?: boolean;
      source?: string;
      pubchem_cid?: number;
    },
  ) =>
    request<StructurePreview>(`/stations/${stationId}/ligands/structure-preview`, {
      method: "POST",
      body: JSON.stringify({
        smiles: body.smiles,
        name: body.name || "",
        large: Boolean(body.large),
        source: body.source || null,
        pubchem_cid: body.pubchem_cid || null,
      }),
    }),

  savedLigandPreview: (stationId: string, ligandName: string, large = false) =>
    request<StructurePreview>(
      `/stations/${stationId}/ligands/${encodeURIComponent(ligandName)}/structure-preview${large ? "?large=true" : ""}`,
    ),

  importLigandCsv: async (stationId: string, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    const headers = new Headers();
    const key = apiKey();
    if (key) headers.set("X-API-Key", key);
    const res = await fetch(`${API_BASE}/stations/${stationId}/ligands/csv/import`, {
      method: "POST",
      headers,
      body: fd,
    });
    if (!res.ok) {
      let detail = res.statusText;
      try {
        const body = await res.json();
        detail = body.detail || JSON.stringify(body);
      } catch {
        /* ignore */
      }
      throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    }
    return res.json() as Promise<{
      added: number;
      skipped: number;
      count: number;
      errors: string[];
      warnings: string[];
      master: MasterConfig;
    }>;
  },

  previewTautomers: (
    stationId: string,
    body: { base_name: string; smiles: string; max_tautomers?: number },
  ) =>
    request<{ rows: Array<{ name: string; smiles: string }> }>(
      `/stations/${stationId}/ligands/chemistry/tautomers/preview`,
      { method: "POST", body: JSON.stringify(body) },
    ),

  applyTautomers: (stationId: string, rows: Array<{ name: string; smiles: string }>) =>
    request<{ added: number; replaced?: string[]; master: MasterConfig }>(
      `/stations/${stationId}/ligands/chemistry/tautomers/apply`,
      { method: "POST", body: JSON.stringify({ rows }) },
    ),

  clearLigandCache: (
    stationId: string,
    body: {
      ligand_ids?: string[];
      all?: boolean;
      clear_input?: boolean;
      clear_docked?: boolean;
      clear_csv_rows?: boolean;
    },
  ) =>
    request<{
      cleared: Array<Record<string, unknown>>;
      errors: string[];
      ligand_count: number;
      leftover_meta?: string[];
    }>(
      `/stations/${stationId}/ligands/cache/clear`,
      { method: "POST", body: JSON.stringify(body) },
    ),

  archivePreview: (stationId: string) =>
    request<{ files: string[] }>(`/stations/${stationId}/archive/preview`),

  startFresh: (stationId: string) =>
    request<{ archive_name: string; archive_dir: string; manifest: Array<Record<string, unknown>> }>(
      `/stations/${stationId}/archive/start-fresh`,
      { method: "POST", body: JSON.stringify({}) },
    ),

  resultsCapabilities: (stationId: string) =>
    request<ResultsCapabilities>(`/stations/${stationId}/results/capabilities`),

  resultsOverview: (
    stationId: string,
    opts: { view_scope?: string; selected_run_id?: string | null } = {},
  ) => {
    const q = new URLSearchParams();
    if (opts.view_scope) q.set("view_scope", opts.view_scope);
    if (opts.selected_run_id) q.set("selected_run_id", opts.selected_run_id);
    const qs = q.toString();
    return request<ResultsOverview>(`/stations/${stationId}/results/overview${qs ? `?${qs}` : ""}`);
  },

  resultsAssetUrl: (stationId: string, kind: "figures" | "plots" | "publication", filename: string) => {
    const key = apiKey();
    const q = key ? `?api_key=${encodeURIComponent(key)}` : "";
    // Prefer Authorization via fetch for blobs; URL helper for img src uses header-less fetch path
    return `${API_BASE}/stations/${stationId}/results/assets/${kind}/${encodeURIComponent(filename)}${q}`;
  },

  // --- Compound registry ---
  compoundRegistryMeta: () => request<CompoundRegistryMeta>("/compounds/meta"),
  compounds: (stationId: string, q = "", limit = 100, offset = 0) =>
    request<CompoundSearch>(
      `/stations/${stationId}/compounds?q=${encodeURIComponent(q)}&limit=${limit}&offset=${offset}`,
    ),
  compound: (stationId: string, inchikey: string) =>
    request<CompoundDetail>(
      `/stations/${stationId}/compounds/${encodeURIComponent(inchikey)}`,
    ),
  compoundDecisions: (stationId: string, inchikey: string) =>
    request<{ station_id: string; inchikey: string; history: CompoundDecision[] }>(
      `/stations/${stationId}/compounds/${encodeURIComponent(inchikey)}/decisions`,
    ),
  recordCompoundDecisions: (
    stationId: string,
    body: { inchikeys: string[]; state: string; reason?: string; run_id?: string },
  ) =>
    request<{ station_id: string; recorded: number; decisions: CompoundDecision[] }>(
      `/stations/${stationId}/compounds/decisions`,
      { method: "POST", body: JSON.stringify(body) },
    ),
  /** Every tier: has this project docked these ligands before? */
  compoundsSeenBefore: (stationId: string, ligands: Record<string, string>) =>
    request<SeenBeforeResult>(`/stations/${stationId}/compounds/seen-before`, {
      method: "POST",
      body: JSON.stringify({ ligands }),
    }),
  backfillCompounds: (stationId: string, force = false) =>
    request<BackfillReport>(
      `/stations/${stationId}/compounds/backfill?force=${force ? "true" : "false"}`,
      { method: "POST" },
    ),
  downloadCompoundRegistry: async (stationId: string, fmt: "csv" | "xlsx") =>
    downloadBlob(
      `/stations/${stationId}/compounds/export/${fmt}`,
      `compound_registry.${fmt}`,
    ),
  shortlistElnPayload: (
    stationId: string,
    body: { inchikeys?: string[]; states?: string[] },
  ) =>
    request<Record<string, unknown>>(
      `/stations/${stationId}/compounds/shortlist/eln-payload`,
      { method: "POST", body: JSON.stringify(body) },
    ),

  fetchResultsAsset: async (
    stationId: string,
    kind: "figures" | "plots" | "publication",
    filename: string,
  ) => {
    const { blob } = await downloadBlob(
      `/stations/${stationId}/results/assets/${kind}/${encodeURIComponent(filename)}`,
      filename,
    );
    return URL.createObjectURL(blob);
  },

  publicationFiguresPlan: (stationId: string) =>
    request<{ ok: boolean; items: PublicationFigurePlanItem[]; ready_count: number }>(
      `/stations/${stationId}/results/publication-figures/plan`,
    ),

  generatePublicationFigures: (stationId: string, selected_ligands?: string[]) =>
    request<{
      ok: boolean;
      output_dir: string;
      files: string[];
      caption: string;
      plan?: PublicationFigurePlanItem[];
    }>(`/stations/${stationId}/results/publication-figures`, {
      method: "POST",
      body: JSON.stringify({ selected_ligands: selected_ligands || null }),
    }),

  exportChimeraX: (stationId: string, selected_ligands?: string[]) =>
    request<{
      ok: boolean;
      success: number;
      total: number;
      output_dir: string;
      caption: string;
    }>(`/stations/${stationId}/results/chimerax-export`, {
      method: "POST",
      body: JSON.stringify({ selected_ligands: selected_ligands || null }),
    }),

  publicationAssets: (stationId: string) =>
    request<{
      publication_files: string[];
      chimerax_script_count: number;
      visualizations_dir: string | null;
    }>(`/stations/${stationId}/results/publication-assets`),

  runBenchmark: async (
    stationId: string,
    opts: {
      mode: "demo" | "labeled_csv";
      target_name?: string | null;
      run_id?: string | null;
      include_redock?: boolean;
      file?: File | null;
    },
  ) => {
    const form = new FormData();
    form.append("mode", opts.mode);
    if (opts.target_name) form.append("target_name", opts.target_name);
    if (opts.run_id) form.append("run_id", opts.run_id);
    form.append("include_redock", String(Boolean(opts.include_redock)));
    if (opts.file) form.append("file", opts.file);
    const headers = new Headers();
    const key = apiKey();
    if (key) headers.set("X-API-Key", key);
    const res = await fetch(`${API_BASE}/stations/${stationId}/results/benchmark`, {
      method: "POST",
      headers,
      body: form,
    });
    if (!res.ok) {
      let detail = res.statusText;
      try {
        const body = await res.json();
        detail = body.detail || JSON.stringify(body);
      } catch {
        /* ignore */
      }
      throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    }
    return res.json() as Promise<{
      report: Record<string, unknown>;
      markdown_b64: string;
      pdf_b64: string;
    }>;
  },

  computeVsMetrics: async (stationId: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    const headers = new Headers();
    const key = apiKey();
    if (key) headers.set("X-API-Key", key);
    const res = await fetch(`${API_BASE}/stations/${stationId}/results/vs-metrics`, {
      method: "POST",
      headers,
      body: form,
    });
    if (!res.ok) {
      let detail = res.statusText;
      try {
        const body = await res.json();
        detail = body.detail || JSON.stringify(body);
      } catch {
        /* ignore */
      }
      throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    }
    return res.json() as Promise<{ roc_auc: number | null; ef_1pct: number | null }>;
  },

  downloadVsMetricsTemplate: (stationId: string, viewScope = "all", runId?: string | null) => {
    const q = new URLSearchParams({ view_scope: viewScope });
    if (runId) q.set("selected_run_id", runId);
    return downloadBlob(
      `/stations/${stationId}/results/vs-metrics/template?${q}`,
      `${stationId}_vs_metrics_template.csv`,
    );
  },

  auditEsign: (body: {
    run_id: string;
    station_id?: string | null;
    meaning?: string;
    password_or_reauth_token?: string | null;
    fmt?: string;
  }) =>
    request<{ record: Record<string, unknown>; bytes_b64: string; fmt: string }>(
      "/admin/audit/esign",
      { method: "POST", body: JSON.stringify(body) },
    ),

  resultsExport: (
    stationId: string,
    opts: {
      view_scope?: string;
      selected_run_id?: string | null;
      collapse_by_parent?: boolean;
      include_all_enumerants?: boolean;
      limit?: number;
      offset?: number;
    } = {},
  ) => {
    const q = new URLSearchParams();
    if (opts.view_scope) q.set("view_scope", opts.view_scope);
    if (opts.selected_run_id) q.set("selected_run_id", opts.selected_run_id);
    if (opts.collapse_by_parent != null) q.set("collapse_by_parent", String(opts.collapse_by_parent));
    if (opts.include_all_enumerants != null)
      q.set("include_all_enumerants", String(opts.include_all_enumerants));
    if (opts.limit != null) q.set("limit", String(opts.limit));
    if (opts.offset != null) q.set("offset", String(opts.offset));
    const qs = q.toString();
    return request<{
      total: number;
      offset: number;
      limit: number;
      columns: string[];
      rows: Record<string, unknown>[];
      view_scope: string;
      selected_run_id?: string | null;
      /** The single run the returned rows belong to, or null when they span runs. */
      scoped_run_id?: string | null;
      /** Ranking-gate sentences when a gate emptied the comparable view. */
      ranking_gate_reasons?: string[];
    }>(`/stations/${stationId}/results/export${qs ? `?${qs}` : ""}`);
  },

  resultsPlip: (stationId: string, limit = 500, scope?: ResultsScopeQuery) =>
    request<{ total: number; rows: Record<string, string>[]; plip_enabled: boolean }>(
      `/stations/${stationId}/results/plip?${scopeQuery(new URLSearchParams({ limit: String(limit) }), scope)}`,
    ),

  resultsAdmet: (stationId: string, limit = 500, scope?: ResultsScopeQuery) =>
    request<{ total: number; rows: Record<string, string>[] }>(
      `/stations/${stationId}/results/admet?${scopeQuery(new URLSearchParams({ limit: String(limit) }), scope)}`,
    ),

  plipBackfill: (stationId: string, regenerate_heatmap = true) =>
    request<{ filled: string[]; count: number }>(`/stations/${stationId}/plip/backfill`, {
      method: "POST",
      body: JSON.stringify({ regenerate_heatmap }),
    }),

  listPoses: (stationId: string, scope?: ResultsScopeQuery) => {
    const qs = scopeQuery(new URLSearchParams(), scope).toString();
    return request<{
      targets: Array<{
        target: string;
        pose_count: number;
        truncated: boolean;
        poses: Array<{ stem: string; ligand: string; model_count: number; run_id?: string | null }>;
      }>;
    }>(`/stations/${stationId}/poses${qs ? `?${qs}` : ""}`);
  },

  posePdb: (
    stationId: string,
    target: string,
    stem: string,
    opts: { model?: number; include_receptor?: boolean; run_id?: string | null } = {},
  ) => {
    const q = new URLSearchParams();
    if (opts.model != null) q.set("model", String(opts.model));
    if (opts.include_receptor) q.set("include_receptor", "true");
    if (opts.run_id) q.set("run_id", opts.run_id);
    const qs = q.toString();
    return request<PosePdbResponse>(
      `/stations/${stationId}/poses/${encodeURIComponent(target)}/${encodeURIComponent(stem)}/pdb${
        qs ? `?${qs}` : ""
      }`,
    );
  },

  productInfo: () => request<ProductInfo>("/ui/product/info"),
  productLegal: () => request<LegalState>("/ui/product/legal"),
  acceptLegal: (eula_version: string, privacy_version: string) =>
    request<{ accepted_current: boolean }>("/ui/product/legal/accept", {
      method: "POST",
      body: JSON.stringify({ eula_version, privacy_version }),
    }),
  checkForUpdates: () => request<UpdateCheckResult>("/ui/product/update-check", { method: "POST" }),
  setCrashReports: (enabled: boolean) =>
    request<{ crash_reports_enabled: boolean }>("/ui/product/crash-reports", {
      method: "PUT",
      body: JSON.stringify({ enabled }),
    }),
  previewCrashReport: (report: CrashReportInput) =>
    request<{ payload: Record<string, unknown>; endpoint: string | null; crash_reports_enabled: boolean }>(
      "/ui/product/crash-reports/preview",
      { method: "POST", body: JSON.stringify(report) },
    ),
  sendCrashReport: (report: CrashReportInput) =>
    request<{ sent: boolean; reason?: string }>("/ui/product/crash-reports", {
      method: "POST",
      body: JSON.stringify(report),
    }),

  /** Exactly what Send would post. Sends nothing. */
  previewReport: (report: ReportInput) =>
    request<ReportPreview>("/ui/product/report/preview", {
      method: "POST",
      body: JSON.stringify(report),
    }),
  sendReport: (report: ReportInput) =>
    request<ReportSendResult>("/ui/product/report", {
      method: "POST",
      body: JSON.stringify(report),
    }),
  /** The same report as a file, for an offline lab to attach to an email. */
  reportFile: (report: ReportInput) =>
    request<ReportFile>("/ui/product/report/file", {
      method: "POST",
      body: JSON.stringify(report),
    }),
  /** Whether a released version already fixes this code. */
  fixedIn: (code: string) =>
    request<FixedInResult>(`/ui/product/report/fixed/${encodeURIComponent(code)}`),

  poseInteractions: (
    stationId: string,
    target: string,
    stem: string,
    opts: { model?: number; run_id?: string | null } = {},
  ) => {
    const q = new URLSearchParams();
    if (opts.model != null) q.set("model", String(opts.model));
    if (opts.run_id) q.set("run_id", opts.run_id);
    const qs = q.toString();
    return request<PoseInteractionsResponse>(
      `/stations/${stationId}/poses/${encodeURIComponent(target)}/${encodeURIComponent(stem)}/interactions${
        qs ? `?${qs}` : ""
      }`,
    );
  },

  downloadPosesSdf: (stationId: string, sel: PoseExportQuery) =>
    downloadBlob(
      `/stations/${stationId}/exports/poses.sdf?${poseExportQuery(sel)}`,
      `${stationId}_poses.sdf`,
    ),

  downloadPymolScript: (stationId: string, sel: PoseExportQuery) =>
    downloadBlob(
      `/stations/${stationId}/exports/pymol.pml?${poseExportQuery(sel)}`,
      `${stationId}_pymol.pml`,
    ),

  downloadPosePdbqt: async (stationId: string, target: string, stem: string, runId?: string | null) => {
    const qs = runId ? `?${new URLSearchParams({ run_id: runId }).toString()}` : "";
    const { blob, filename } = await downloadBlob(
      `/stations/${stationId}/poses/${encodeURIComponent(target)}/${encodeURIComponent(stem)}/pdbqt${qs}`,
      `${stem}.pdbqt`,
    );
    return { blob, filename };
  },

  plipSharedPocket: (
    stationId: string,
    opts: { view_scope?: string; selected_run_id?: string | null; top_n?: number } = {},
  ) => {
    const q = new URLSearchParams();
    if (opts.view_scope) q.set("view_scope", opts.view_scope);
    if (opts.selected_run_id) q.set("selected_run_id", opts.selected_run_id);
    if (opts.top_n != null) q.set("top_n", String(opts.top_n));
    const qs = q.toString();
    return request<{ station_id: string; residues: string[]; top_n: number }>(
      `/stations/${stationId}/results/plip/shared-pocket${qs ? `?${qs}` : ""}`,
    );
  },

  runsCompare: (stationId: string, runA: string, runB: string) =>
    request<{
      run_a: string;
      run_b: string;
      signature_a: Record<string, string>;
      signature_b: Record<string, string>;
      warnings: string[];
      rows: Array<{
        Ligand: string;
        Baseline_kcal_mol: number | null;
        Compare_kcal_mol: number | null;
        Delta_kcal_mol: number | null;
      }>;
      /** Null when the two runs use different score scales (deltas withheld). */
      score_column?: string | null;
      score_label?: string | null;
      higher_is_better?: boolean | null;
    }>(
      `/stations/${stationId}/runs/compare?run_a=${encodeURIComponent(runA)}&run_b=${encodeURIComponent(runB)}`,
    ),

  methodsParagraph: (stationId: string, runId?: string | null, viewScope?: string | null) => {
    const params = new URLSearchParams();
    if (runId) params.set("run_id", runId);
    if (viewScope) params.set("view_scope", viewScope);
    const q = params.toString() ? `?${params}` : "";
    return request<{ text: string; run_id?: string | null }>(
      `/stations/${stationId}/exports/methods.txt${q}`,
    );
  },

  downloadBlob,

  /**
   * The results CSV. `diversity` asks the server for the cluster-aware
   * selection instead of the full list: at most `perGroup` rows per Murcko
   * scaffold or per fingerprint cluster, capped at `topN` (0 = no cap). Pro+;
   * the file's comment header states how many rows the selection left out.
   */
  downloadReportCsv: (
    stationId: string,
    viewScope = "all",
    runId?: string | null,
    diversity?: { mode: "per_scaffold" | "per_cluster"; perGroup?: number; topN?: number },
  ) => {
    const q = withTimezone(new URLSearchParams({ view_scope: viewScope }));
    if (runId) q.set("selected_run_id", runId);
    if (diversity) {
      q.set("diversity_mode", diversity.mode);
      q.set("diversity_per_group", String(diversity.perGroup ?? 1));
      q.set("diversity_top_n", String(diversity.topN ?? 0));
    }
    return downloadBlob(
      `/stations/${stationId}/exports/report.csv?${q}`,
      `${stationId}_results.csv`,
    );
  },

  downloadReportXlsx: (stationId: string, viewScope = "all", runId?: string | null) => {
    const q = withTimezone(new URLSearchParams({ view_scope: viewScope }));
    if (runId) q.set("selected_run_id", runId);
    return downloadBlob(
      `/stations/${stationId}/exports/report.xlsx?${q}`,
      `${stationId}_results.xlsx`,
    );
  },

  downloadReportPdf: (
    stationId: string,
    viewScope = "all",
    runId?: string | null,
    plipCutoffA?: number | null,
  ) => {
    const q = withTimezone(new URLSearchParams({ view_scope: viewScope }));
    if (runId) q.set("selected_run_id", runId);
    if (plipCutoffA != null) q.set("plip_cutoff_a", String(plipCutoffA));
    return downloadBlob(
      `/stations/${stationId}/exports/report.pdf?${q}`,
      `${stationId}_report.pdf`,
    );
  },

  downloadMedchemPackZip: (
    stationId: string,
    viewScope = "all",
    runId?: string | null,
    topN = 10,
  ) => {
    const q = withTimezone(new URLSearchParams({ view_scope: viewScope, top_n: String(topN) }));
    if (runId) q.set("selected_run_id", runId);
    return downloadBlob(
      `/stations/${stationId}/exports/medchem-pack.zip?${q}`,
      `${stationId}_medchem_pack.zip`,
    );
  },

  downloadMedchemPackPdf: (
    stationId: string,
    viewScope = "all",
    runId?: string | null,
    topN = 10,
  ) => {
    const q = withTimezone(new URLSearchParams({ view_scope: viewScope, top_n: String(topN) }));
    if (runId) q.set("selected_run_id", runId);
    return downloadBlob(
      `/stations/${stationId}/exports/medchem-pack.pdf?${q}`,
      `${stationId}_medchem_pack.pdf`,
    );
  },

  downloadMethods: (stationId: string, runId?: string | null, viewScope?: string | null) => {
    const params = new URLSearchParams();
    if (runId) params.set("run_id", runId);
    if (viewScope) params.set("view_scope", viewScope);
    const q = params.toString() ? `?${params}` : "";
    return downloadBlob(
      `/stations/${stationId}/exports/methods.txt/download${q}`,
      `${stationId}_methods.txt`,
    );
  },

  downloadStationZip: (stationId: string) =>
    downloadBlob(`/stations/${stationId}/export.zip`, `${stationId}_backup.zip`),

  importStationZip: async (file: File, stationName?: string) => {
    const form = new FormData();
    form.append("file", file);
    if (stationName) form.append("station_name", stationName);
    const headers = new Headers();
    const key = apiKey();
    if (key) headers.set("X-API-Key", key);
    const res = await fetch(`${API_BASE}/stations/import-zip`, {
      method: "POST",
      headers,
      body: form,
    });
    if (!res.ok) {
      let detail = res.statusText;
      try {
        const body = await res.json();
        detail = body.detail || JSON.stringify(body);
      } catch {
        /* ignore */
      }
      throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    }
    return res.json() as Promise<{ station_id: string }>;
  },

  // ── Prompt 4: Batch / cloud ───────────────────────────────────────────────
  batchCapabilities: (stationId: string) =>
    request<BatchCapabilities>(`/stations/${stationId}/batch/capabilities`),
  batchCheckpoint: (stationId: string) =>
    request<{ checkpoint: BatchCheckpointSummary | null; raw: Record<string, unknown> | null }>(
      `/stations/${stationId}/batch/checkpoint`,
    ),
  clearBatchCheckpoint: (stationId: string) =>
    request<{ ok: boolean }>(`/stations/${stationId}/batch/checkpoint`, { method: "DELETE" }),
  parseBatchCsv: async (stationId: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    const headers = new Headers();
    const k = apiKey();
    if (k) headers.set("X-API-Key", k);
    const res = await fetch(`${API_BASE}/stations/${stationId}/batch/csv/parse`, {
      method: "POST",
      headers,
      body: form,
    });
    if (!res.ok) {
      let detail = res.statusText;
      try {
        const body = await res.json();
        detail = body.detail || JSON.stringify(body);
      } catch {
        /* ignore */
      }
      throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    }
    return res.json() as Promise<BatchParseResult>;
  },
  startBatch: (
    stationId: string,
    body: {
      receptor_name: string;
      ligands?: Record<string, string>;
      resume?: boolean;
      top_n?: number;
      enable_plip?: boolean;
      cloud?: boolean | null;
      cloud_backend?: string | null;
      skip_pre_dock_filter?: boolean;
    },
  ) =>
    request<{ mode: string; running?: boolean; submission?: Record<string, unknown>; ligand_count?: number }>(
      `/stations/${stationId}/batch/start`,
      { method: "POST", body: JSON.stringify(body) },
    ),
  cancelBatch: (stationId: string) =>
    request<{ ok: boolean; message?: string }>(`/stations/${stationId}/batch/cancel`, {
      method: "POST",
    }),
  batchStatus: (stationId: string) =>
    request<BatchStatus>(`/stations/${stationId}/batch/status`),
  batchResults: (stationId: string, topN = 0) =>
    request<{ rows: Record<string, string>[]; total: number; truncated: boolean }>(
      `/stations/${stationId}/batch/results?top_n=${topN}`,
    ),
  downloadBatchResults: (stationId: string, topN = 0) =>
    downloadBlob(
      `/stations/${stationId}/batch/results/download?top_n=${topN}`,
      `${stationId}_batch_results.csv`,
    ),
  listCloudJobs: (stationId: string) =>
    request<{ jobs: Record<string, unknown>[] }>(`/stations/${stationId}/cloud/jobs`),
  getCloudJob: (stationId: string, jobId: string) =>
    request<{ job: Record<string, unknown> }>(`/stations/${stationId}/cloud/jobs/${encodeURIComponent(jobId)}`),
  pollCloudJob: (stationId: string, jobId: string) =>
    request<{ job: Record<string, unknown>; status: Record<string, string> }>(
      `/stations/${stationId}/cloud/jobs/${encodeURIComponent(jobId)}/poll`,
      { method: "POST" },
    ),
  submitCloudBatch: (
    stationId: string,
    body: { receptor_name: string; ligands: Record<string, string>; backend: string },
  ) =>
    request<{ submission: Record<string, unknown> }>(`/stations/${stationId}/cloud/batch/submit`, {
      method: "POST",
      body: JSON.stringify(body),
    }),

  // ── Prompt 4: Enterprise Admin ────────────────────────────────────────────
  adminCapabilities: () => request<AdminCapabilities>("/admin/capabilities"),
  adminTeamRuns: (stationId?: string | null, limit = 50) => {
    const q = new URLSearchParams();
    if (stationId) q.set("station_id", stationId);
    q.set("limit", String(limit));
    return request<{ runs: Record<string, unknown>[] }>(`/admin/team-runs?${q}`);
  },
  adminRunHistory: (stationId?: string | null, limit = 30) => {
    const q = new URLSearchParams();
    if (stationId) q.set("station_id", stationId);
    q.set("limit", String(limit));
    return request<{ history: Record<string, unknown>[]; runs_dir_found?: boolean }>(
      `/admin/runs/history?${q}`,
    );
  },
  adminAuditTrail: (runId: string, stationId?: string | null) => {
    const q = stationId ? `?station_id=${encodeURIComponent(stationId)}` : "";
    return request<{ trail: Record<string, unknown> }>(
      `/admin/audit/runs/${encodeURIComponent(runId)}${q}`,
    );
  },
  downloadAuditCertificatePdf: (runId: string, stationId?: string | null) => {
    const q = stationId ? `?station_id=${encodeURIComponent(stationId)}` : "";
    return downloadBlob(
      `/admin/audit/runs/${encodeURIComponent(runId)}/certificate.pdf${q}`,
      `audit_${runId}.pdf`,
    );
  },
  downloadAuditCertificateTxt: (runId: string, stationId?: string | null) => {
    const q = stationId ? `?station_id=${encodeURIComponent(stationId)}` : "";
    return downloadBlob(
      `/admin/audit/runs/${encodeURIComponent(runId)}/certificate.txt${q}`,
      `audit_${runId}.txt`,
    );
  },
  prepareAuditExport: (body: { start: string; end: string; fmt?: string }) =>
    request<{
      verified: number;
      total: number;
      integrity_error: string | null;
      ok: boolean;
      fmt: string;
      start: string;
      end: string;
    }>("/admin/audit/events/prepare", { method: "POST", body: JSON.stringify(body) }),
  downloadAuditEvents: (start: string, end: string, fmt = "jsonl") => {
    const q = new URLSearchParams({ start, end, fmt });
    return downloadBlob(`/admin/audit/events/export?${q}`, `audit_events.${fmt === "csv" ? "csv" : "jsonl"}`);
  },
  retentionConfig: () =>
    request<{ retention_days: number | null; default_days: number }>("/admin/retention/config"),
  retentionPreview: (body: { retention_days: number; station_id?: string | null }) =>
    request<{
      retention_days: number;
      candidates: Array<{
        station_id: string;
        run_id: string;
        age_days: number;
        status: string;
        user: string;
        project_name: string;
        purgeable_bytes: number;
      }>;
      total_purgeable_bytes: number;
    }>("/admin/retention/preview", { method: "POST", body: JSON.stringify(body) }),
  retentionApply: (body: {
    retention_days: number;
    station_id?: string | null;
    run_ids: string[];
  }) =>
    request<{
      retention_days: number;
      purged: Array<{ station_id: string; run_id: string; bytes_freed: number }>;
      total_bytes_freed: number;
      skipped_run_ids?: string[];
      skipped_legal_hold?: string[];
    }>("/admin/retention/apply", { method: "POST", body: JSON.stringify(body) }),
  listLegalHolds: (stationId?: string | null) => {
    const q = stationId ? `?station_id=${encodeURIComponent(stationId)}` : "";
    return request<{ holds: Record<string, unknown>[] }>(`/admin/compliance/legal-holds${q}`);
  },
  setLegalHold: (body: { station_id: string; run_id?: string | null; reason?: string }) =>
    request<{ hold: Record<string, unknown> }>("/admin/compliance/legal-holds", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  clearLegalHold: (stationId: string, runId?: string | null) => {
    const q = new URLSearchParams({ station_id: stationId });
    if (runId) q.set("run_id", runId);
    return request<{ cleared: boolean }>(`/admin/compliance/legal-holds?${q}`, { method: "DELETE" });
  },
  runIqChecks: () => request<{ checks: Record<string, unknown>[] }>("/admin/compliance/iq", { method: "POST" }),
  runOqChecks: () => request<{ checks: Record<string, unknown>[] }>("/admin/compliance/oq", { method: "POST" }),
  downloadEvidenceZip: () => downloadBlob("/admin/compliance/evidence.zip", "compliance_evidence.zip"),
  usageDashboard: (start?: string, end?: string) => {
    const q = new URLSearchParams();
    if (start) q.set("start", start);
    if (end) q.set("end", end);
    const qs = q.toString();
    return request<Record<string, unknown>>(`/admin/usage/dashboard${qs ? `?${qs}` : ""}`);
  },
  refreshCloudJobs: () =>
    request<{ refreshed: number }>("/admin/cloud/refresh", { method: "POST" }),
  samlReadiness: () =>
    request<{
      ready?: boolean;
      provider?: string | null;
      oidc_configured?: boolean;
      redirect_uri_ok?: boolean;
      cookie_secret_ok?: boolean;
      bootstrap_admins_ok?: boolean;
      notes?: string[];
    }>("/admin/identity/saml-readiness"),
  scimStatus: () =>
    request<{ enabled: boolean; base_path: string; note: string }>("/admin/identity/scim"),
  meteringSummary: () => request<Record<string, unknown>>("/admin/identity/metering"),
  elnConnectors: () =>
    request<{ connectors: Record<string, unknown>[] }>("/admin/eln/connectors"),
  testElnConnector: (key: string) =>
    request<Record<string, unknown>>(`/admin/eln/connectors/${encodeURIComponent(key)}/test`, {
      method: "POST",
    }),
  elnDryRunPreview: (stationId?: string | null) => {
    const q = stationId ? `?station_id=${encodeURIComponent(stationId)}` : "";
    return request<Record<string, unknown>>(`/admin/eln/benchling/dry-run/preview${q}`);
  },
  elnDryRunPush: (stationId?: string | null, confirm = true) => {
    const q = new URLSearchParams({ confirm: confirm ? "true" : "false" });
    if (stationId) q.set("station_id", stationId);
    return request<{ ok: boolean; external_id?: string | null; error?: string | null }>(
      `/admin/eln/benchling/dry-run/push?${q}`,
      { method: "POST" },
    );
  },
  /** Chemist Results → Benchling preview for a real completed run (not Admin dry-run). */
  benchlingRunPreview: (stationId: string, runId: string) =>
    request<BenchlingRunPreview>(
      `/stations/${encodeURIComponent(stationId)}/runs/${encodeURIComponent(runId)}/eln/benchling/preview`,
    ),
  /** Chemist Results → confirmed Benchling push for a real completed run. */
  benchlingRunPush: (stationId: string, runId: string, confirm = true) => {
    const q = new URLSearchParams({ confirm: confirm ? "true" : "false" });
    return request<BenchlingRunPushResult>(
      `/stations/${encodeURIComponent(stationId)}/runs/${encodeURIComponent(runId)}/eln/benchling/push?${q}`,
      { method: "POST" },
    );
  },
  adminUsers: (role?: string) => {
    const q = role ? `?role=${encodeURIComponent(role)}` : "";
    return request<{ users: Array<Record<string, unknown>>; sso_enabled: boolean }>(`/admin/users${q}`);
  },
  setUserRole: (email: string, role: string) =>
    request<{ ok: boolean }>(`/admin/users/${encodeURIComponent(email)}/role`, {
      method: "PATCH",
      body: JSON.stringify({ role }),
    }),
  userStations: (email: string) =>
    request<{ station_ids: string[] }>(`/admin/users/${encodeURIComponent(email)}/stations`),
  setUserStations: (email: string, station_ids: string[]) =>
    request<{ station_ids: string[] }>(`/admin/users/${encodeURIComponent(email)}/stations`, {
      method: "PUT",
      body: JSON.stringify({ station_ids }),
    }),
  listUserApiKeys: (email: string) =>
    request<{ keys: Record<string, unknown>[] }>(`/admin/users/${encodeURIComponent(email)}/api-keys`),
  mintUserApiKey: (email: string, label = "react-admin") =>
    request<{ api_key: string; label: string; email: string }>(
      `/admin/users/${encodeURIComponent(email)}/api-keys`,
      { method: "POST", body: JSON.stringify({ label }) },
    ),
  revokeApiKey: (keyHash: string) =>
    request<{ ok: boolean }>(`/admin/api-keys/${encodeURIComponent(keyHash)}`, { method: "DELETE" }),
};

export type ResultsCapabilities = {
  tier: string;
  large_export_row_threshold: number;
  features: {
    admet: boolean;
    plip: boolean;
    run_compare: boolean;
    pdf: boolean;
    excel: boolean;
    methods: boolean;
    structure_viewer: boolean;
    team_workspace: boolean;
    gnina: boolean;
    benchmark_pack?: boolean;
    medchem_pack?: boolean;
    publication_figures?: boolean;
    chimerax_export?: boolean;
    eln_connectors?: boolean;
    station_zip?: boolean;
    /** Cluster-aware (diverse top-N) export. The columns it reads are untiered. */
    diversity_export?: boolean;
  };
  /** What this caller may do (export_data, station ZIP export/import). */
  permissions?: {
    export: boolean;
    export_reason?: string | null;
    station_zip_export: boolean;
    station_zip_import: boolean;
  };
};

export type BenchlingRunPreview = {
  station_id: string;
  run_id: string;
  run_status?: string | null;
  ready: boolean;
  disabled_reason?: string | null;
  connector: {
    key: string;
    enabled: boolean;
    configured: boolean;
    registered: boolean;
  };
  project_name?: string | null;
  ligand_count: number;
  max_ligands: number;
  sample_ligands: Array<{
    ligand_name: string;
    best_affinity?: number | null;
    target?: string | null;
    interactions_summary?: string | null;
  }>;
  warnings: string[];
  last_push?: {
    at?: string;
    ok?: boolean;
    external_id?: string | null;
    error?: string | null;
    ligand_count?: number;
  } | null;
  docs?: string;
};

export type BenchlingRunPushResult = {
  ok: boolean;
  external_id?: string | null;
  error?: string | null;
  run_id: string;
  station_id: string;
  ligand_count: number;
};

export type ResultsOverview = {
  station_id: string;
  view_scope: string;
  selected_run_id?: string | null;
  affinity_assets: Array<{ target: string; kind: string; filename: string; url: string }>;
  heatmap_assets: Array<{ target: string; kind: string; filename: string; url: string }>;
  scoped_affinity_series: Record<string, Array<{ ligand: string; score: number }>>;
  /** Per target: which score the series holds and which direction wins. */
  scoped_affinity_series_meta?: Record<
    string,
    { score_column: string; score_label: string; higher_is_better: boolean }
  >;
  matrix: {
    targets: string[];
    rows: Array<{ ligand: string; scores: Record<string, number | null> }>;
  };
  pdb_quality: Array<{
    target: string;
    pdb_id: string;
    level: string;
    text: string;
    resolution_angstrom?: number | null;
    r_free?: number | null;
  }>;
  receptor_prep: Array<{
    target: string;
    tool: string | null;
    level: string;
    label: string;
    blurb: string;
    heterogens_stripped: string[];
    cofactor_conflict: boolean;
  }>;
};

export type PosePdbResponse = {
  target: string;
  stem: string;
  model: number;
  model_count: number;
  ligand_pdb: string;
  receptor_pdb?: string | null;
  box_center?: number[] | null;
  box_size?: number[] | null;
  /** Heavy-atom centroid of this pose (binding-site focus). */
  ligand_center?: number[] | null;
  /** Receptor residues within pocket_cutoff_a of the pose. */
  pocket_residues?: PocketResidue[];
  pocket_cutoff_a?: number;
  /** Scores from this pose's REMARK lines (vina_kcal_mol, cnn_score, ...). */
  scores?: Record<string, number>;
  /** Prep / binding-site notes from the run record, when the run wrote any. */
  run_context?: Record<string, unknown>;
};

export type PocketResidue = {
  chain: string;
  resnr: number;
  icode?: string;
  resname: string;
  label: string;
  min_distance: number;
};

export type PoseInteractionType = "hbond" | "hydrophobic" | "pi_stacking" | "salt_bridge" | "halogen";

export type PoseInteraction = {
  type: PoseInteractionType;
  residue: string;
  resname: string;
  resnr: number;
  chain: string;
  distance: number;
  /** Atom ids (same ids as ligand_2d.atoms[].id). */
  ligand_atoms: number[];
  ligand_point: number[];
  protein_point: number[];
  ligand_role?: string;
  ligand_charge?: string;
  stacking?: string;
  sidechain?: boolean;
};

export type PoseInteractionsResponse = {
  target: string;
  stem: string;
  ligand: string;
  model: number;
  model_count: number;
  scores: Record<string, number>;
  engine: "plip" | "geometric" | "none";
  bond_source: "pdbqt_smiles" | "smiles_template" | "connectivity_only";
  ligand_2d: {
    atoms: Array<{
      id: number;
      element: string;
      x: number;
      y: number;
      charge: number;
      hs: number;
      aromatic: boolean;
    }>;
    bonds: Array<{ a: number; b: number; order: number }>;
    smiles: string;
  };
  interactions: PoseInteraction[];
  warnings: string[];
};

/** Which poses a pose export covers: one pose (stem + models) or a scope's top ligands. */
export type PoseExportQuery = {
  view_scope?: string;
  selected_run_id?: string | null;
  target?: string | null;
  stem?: string | null;
  models?: number[] | null;
  run_id?: string | null;
  top_n?: number;
  poses_per_ligand?: number;
};

export type ProductInfo = {
  version: string;
  help_url: string | null;
  support_url: string | null;
  support_email: string | null;
  update_manifest_url: string | null;
  /** The address actually asked: the configured one unless a signed manifest moved it. */
  update_manifest_url_in_use?: string | null;
  update_checks_enabled?: boolean;
  update_signature_checked?: boolean;
  update_follows_manifest_url?: boolean;
  crash_report_url: string | null;
  report_url: string | null;
  crash_reports_enabled: boolean;
  changed_at?: string | null;
};

export type LegalDoc = {
  kind: "eula" | "privacy";
  version: string;
  draft: boolean;
  text: string;
  available: boolean;
  source?: string | null;
};

export type LegalState = {
  documents: { eula: LegalDoc; privacy: LegalDoc };
  acceptance: { eula_version?: string; privacy_version?: string; accepted_at?: string } | null;
  accepted_current: boolean;
};

export type UpdateCheckResult = {
  /** "disabled": DOCKING_PRO_UPDATE_CHECK=0. "moved": the manifest only carried a new address. */
  status: "ok" | "not_configured" | "error" | "disabled" | "moved";
  current_version: string;
  latest_version?: string;
  released?: string | null;
  notes_url?: string | null;
  download_url?: string | null;
  update_available: boolean;
  /** The address asked, which may be one a signed manifest redirected this install to. */
  manifest_url?: string | null;
  configured_manifest_url?: string | null;
  /** Whether the manifest's signature was checked against this install's update key. */
  verified?: boolean;
  /** Set when this check was told, with a valid signature, to use another address next time. */
  manifest_url_moved_to?: string | null;
  message?: string | null;
  /**
   * Whether this install's licence covers the newer release (null when there is
   * no verified newer release to judge). A check never refuses: this only reports
   * what an install attempt would do.
   */
  entitled?: boolean | null;
  maintenance?: MaintenanceVerdict | null;
};

/** Mirrors `MaintenanceVerdict.as_dict()` in src/docking_pro/updates/maintenance.py. */
export type MaintenanceVerdict = {
  allowed: boolean;
  /** "E5004" (outside the update period) or "E5005" (clock behind the record). */
  code: string | null;
  reason: string;
  released: string | null;
  window_end: string | null;
  window_source: "licence" | "none";
  /** The signed security/data-loss claim that let a late patch release through. */
  exempt: { reason: "security" | "data-loss"; fixes: string[] } | null;
  /**
   * "ok": the clock-rollback check ran. "unavailable": the licence record could
   * not be read or written, so the check was skipped (the decision still stands
   * on the two signed dates). "behind": the clock was behind the record and a
   * security/data-loss fix went through anyway.
   */
  clock_record: "ok" | "unavailable" | "behind";
};

export type CrashReportInput = {
  kind: string;
  message: string;
  stack: string;
  route: string;
  user_agent: string;
  occurred_at: string;
};

/** What the user fills in on Report a problem. Everything is optional. */
export type ReportInput = {
  code?: string;
  ref?: string;
  user_text?: string;
  reply_to?: string;
  run_id?: string;
  job_id?: string;
  /** Off by default; the only way a structure can ever be attached. */
  include_inputs?: boolean;
};

export type ReportPreview = {
  /** Byte-for-byte what Send would post. */
  payload: Record<string, unknown>;
  size_bytes: number;
  /**
   * Real name -> token, for the names replaced in the report. Stays on this PC;
   * it is shown so the user can read our answer back onto their own names.
   */
  name_map: Record<string, string>;
  endpoint: string | null;
  support_email: string | null;
};

export type ReportSendResult = {
  sent: boolean;
  status?: number;
  reason?: string;
  support_email?: string | null;
  /** Set by the report service when it knows a ticket number. */
  ticket?: string | null;
  /** Set when a released version already fixes this code. */
  fixed_in?: string | null;
};

export type ReportFile = {
  filename: string;
  content: string;
  name_map: Record<string, string>;
  support_email: string | null;
};

export type FixedInResult = {
  code: string;
  fixed_in: string | null;
  update_available?: boolean;
};

export type SetupCapabilities = {
  tier: string;
  pocket_engines: string[];
  max_ensemble_frames: number;
  features: {
    p2rank: boolean;
    ensemble: boolean;
    library_presets: boolean;
    stereoisomer_enum: boolean;
    tautomer_enum: boolean;
  };
};

export type ProteinQuality = {
  resolution_angstrom: number | null;
  r_free: number | null;
  experimental_method: string | null;
  resolution_is_coarse: boolean;
  is_ensemble_method: boolean;
};

export type ProteinFetchRequest = {
  pdb_id: string;
  target_name?: string;
  padding?: number;
};

export type ProteinFetchResult = {
  station_id: string;
  target: string;
  pdb_id: string;
  pdb_path: string;
  title: string | null;
  quality: ProteinQuality;
  atom_count: number;
  chain_ids: string[];
  receptor: Record<string, unknown>;
  master: MasterConfig;
};

export type PubChemLookupResult = {
  station_id: string;
  cid: number;
  name: string;
  canonical_smiles: string;
  isomeric_smiles: string;
};

export type LigandAddEntry = {
  name: string;
  smiles: string;
  source?: string;
  pubchem_cid?: number;
};

export type LigandAddResult = {
  station_id: string;
  added: Array<LigandAddEntry & { active: boolean }>;
  count: number;
  master: MasterConfig;
};

export type DetectedPocket = {
  pocket_id: number;
  score: number;
  center: number[];
  size: number[];
  residues?: string[];
  method?: string;
};

export type GridPatch = {
  force_center?: number[];
  force_size?: number[];
  selected_pocket?: number;
  pocket_method?: string;
  detected_pockets?: DetectedPocket[];
  ensemble_enabled?: boolean;
  ensemble_members?: string[];
  clear?: boolean;
  use_forced_grid?: boolean;
  flexible_residues?: string[];
  covalent_residue?: string;
  native_ligand_resname?: string;
  native_ligand_chain?: string | null;
  chain_mode?: "single" | "multi" | "all";
  chains?: string[];
  chain?: string;
  require_cofactors?: boolean;
  retain_heterogens?: boolean;
  /** Explicit receptor-preparation policy; omit a field to inherit the project default. */
  prep_waters?: "keep" | "remove";
  prep_ions?: "keep" | "remove";
  prep_cofactors?: "keep" | "remove";
  /** One switch for a metalloprotein: expands to prep_ions + prep_cofactors = keep. */
  prep_keep_metals_and_cofactors?: boolean;
  prep_ph?: number;
  prep_rebuild_missing_loops?: boolean;
  prep_complete_side_chains?: boolean;
  padding?: number;
};

export type RedockingResult = {
  target_name: string;
  status: string;
  rmsd_angstrom?: number | null;
  native_ligand_resname?: string | null;
  detail?: string;
  engine?: string;
  checked_at?: string;
  ligand_chemistry_source?: string;
};

export type StructurePreview = {
  ok?: boolean;
  name?: string | null;
  smiles?: string;
  svg?: string | null;
  png?: string | null;
  canonical_smiles?: string | null;
  formula?: string | null;
  molecular_weight?: number | null;
  source?: string | null;
  pubchem_cid?: number | null;
  warnings?: string[];
  fragment_count?: number;
  message?: string;
  confirmation?: string;
  width?: number;
  height?: number;
  station_id?: string;
};

export type ValidationCheck = {
  check_id: string;
  label: string;
  passed: boolean;
  detail?: string;
  value?: unknown;
};

export type ValidationChecklistResult = {
  target_name: string;
  overall_pass: boolean;
  checks: ValidationCheck[];
  warnings: string[];
  text?: string;
  ref_ligand_name?: string | null;
  redocking?: RedockingResult | null;
};

export type BatchCapabilities = {
  station_id: string;
  tier: string;
  max_batch_ligands: number;
  cloud_backends: string[];
  max_display_rows: number;
  features: {
    local_batch: boolean;
    cloud_batch: boolean;
    plip: boolean;
  };
  permissions: {
    run_jobs: boolean;
    manage_cloud_batch: boolean;
    manage_aws: boolean;
  };
};

export type BatchCheckpointSummary = {
  receptor_name?: string;
  total: number;
  completed: number;
  status: string;
  remaining_count: number;
  pending_count: number;
  results_count: number;
};

export type BatchParseResult = {
  ligands: Record<string, string>;
  filtered_ligands: Record<string, string>;
  errors: string[];
  warnings: string[];
  skip_messages: string[];
  skip_count: number;
  count: number;
  filtered_count: number;
};

export type BatchStatus = {
  running: boolean;
  done: boolean;
  outcome?: "completed" | "cancelled" | "locked" | "failed" | string | null;
  progress: {
    current: number;
    total: number;
    ligand_id: string;
    status: string;
    updates: number;
  } | null;
  error: string | null;
  error_type?: string;
  results: Record<string, unknown>[];
  results_total?: number;
  top_n?: number;
  receptor_name?: string;
  checkpoint: BatchCheckpointSummary | null;
};

export type AdminCapabilities = {
  tier: string;
  sso_enabled: boolean;
  rbac_active: boolean;
  caller: { email: string | null; role: string | null };
  permissions: Record<string, boolean>;
  /** pin: blank PIN rejected · sso: no PIN needed · unconfigured: signing refused. */
  esign_reauth?: "pin" | "sso" | "unconfigured";
  features: {
    audit_trail: boolean;
    team_workspace: boolean;
    compliance_pack: boolean;
    eln_connectors: boolean;
    identity_metering: boolean;
    cloud_batch: boolean;
    run_history: boolean;
  };
};

export type RunPreflight = {
  station_id: string;
  duplicates: Array<{ canonical: string; example: string; names: string[] }>;
  complexity: {
    active_ligands: number;
    active_targets: number;
    protonation_multiplier: number;
    tautomer_multiplier: number;
    receptor_conformations: number;
    total_tasks: number;
    per_target_frames: Record<string, number>;
    scoring_engine_multiplier?: number;
    scoring_engines?: string[];
    eta_seconds_low?: number | null;
    eta_seconds_high?: number | null;
    eta_caption?: string | null;
  };
  complexity_warnings: string[];
  dry_run_passed: boolean;
  pipeline_lock: {
    active: boolean;
    message: string | null;
    holder: Record<string, unknown> | null;
  };
  receptor_prep: Array<{
    target: string;
    tool: string | null;
    level: string;
    label: string;
    blurb: string;
    heterogens_stripped: string[];
    cofactor_conflict: boolean;
  }>;
  gnina_gpu: boolean;
  /** False in the standard CPU edition: GNINA ships only in the GPU edition. */
  gnina_available?: boolean;
  onboarding: {
    has_ligands: boolean;
    has_active_ligands: boolean;
    has_targets: boolean;
    has_active_targets: boolean;
    dry_run_ok: boolean;
    has_summary: boolean;
    has_export: boolean;
    wizard_pending: boolean;
    first_paid_hour_completed?: boolean;
    first_paid_hour_skipped?: boolean;
  };
  cloud_backend: string;
};

export type FirstRunStatus = {
  station_id: string;
  completed: boolean;
  skipped: boolean;
  completed_at: string | null;
  skipped_at: string | null;
  prompt_eligible: boolean;
  suggested_step: number;
  has_targets: boolean;
  has_binding_site: boolean;
  /** Active targets a run could place a box on. Optional: an older API omits it. */
  binding_site_targets?: string[];
  /**
   * Active targets whose structure file is on this machine. A configured target
   * is not a downloaded one — `has_targets` reads the config, and a fresh demo
   * station holds no PDB. Optional: an older API omits it, and the screen must
   * then promise nothing either way.
   */
  structure_targets?: string[];
  has_ligands: boolean;
  ligand_count: number;
  has_results: boolean;
  can_redock: boolean;
  primary_target: string | null;
  wizard_pending: boolean;
};

// --- Compound registry (cross-run compound view + triage decisions) ---

export type CompoundDecision = {
  id?: number;
  inchikey?: string;
  state: string;
  reason?: string | null;
  decided_by?: string;
  decided_at?: string;
  run_id?: string | null;
  source?: string;
};

export type CompoundBestPerTarget = {
  target: string;
  best_score: number;
  run_id: string;
  ligand_name?: string | null;
  cnn_affinity?: number | null;
  pose_path?: string | null;
};

export type CompoundRow = {
  inchikey: string;
  skeleton: string;
  canonical_smiles: string;
  normalisation: string;
  first_seen_at: string;
  last_seen_at: string;
  properties: Record<string, number>;
  run_count: number;
  target_count: number;
  best_score: number | null;
  ligand_names: string[];
  best_per_target: CompoundBestPerTarget[];
  current_decision: CompoundDecision;
};

export type CompoundSearch = {
  station_id: string;
  query: string;
  matched_as: "all" | "inchikey" | "skeleton" | "smiles" | "text";
  total: number;
  limit: number;
  offset: number;
  compounds: CompoundRow[];
  registry_present?: boolean;
};

export type CompoundRunRow = {
  run_id: string;
  target: string;
  ligand_name: string;
  score: number | null;
  cnn_affinity: number | null;
  pose_path: string | null;
  recorded_at: string;
};

export type CompoundDetail = CompoundRow & {
  input_smiles?: string | null;
  runs: CompoundRunRow[];
  decision_history: CompoundDecision[];
  related_by_skeleton: { inchikey: string; canonical_smiles: string }[];
  other_projects?: { station_id: string; first_seen_at: string; updated_at: string }[];
  identity_caveat: string;
};

/** One "have we docked this before?" answer for a pasted/uploaded ligand. */
export type SeenBeforeEntry = {
  ligand_name?: string;
  input_smiles: string;
  known: boolean;
  inchikey: string | null;
  skeleton: string | null;
  canonical_smiles?: string;
  desalted?: boolean;
  reason?: string | null;
  run_count?: number;
  previous_best_score?: number | null;
  best_per_target?: CompoundBestPerTarget[];
  previous_decision?: CompoundDecision;
  related_by_skeleton?: { inchikey: string; canonical_smiles: string }[];
  first_seen_at?: string;
  last_seen_at?: string;
};

export type SeenBeforeResult = {
  station_id: string;
  checked: SeenBeforeEntry[];
  known_count: number;
};

export type CompoundRegistryMeta = {
  decision_states: string[];
  identity_caveat: string;
  cross_run_view_enabled: boolean;
  seen_before_enabled: boolean;
  eln_push_enabled: boolean;
  tier: string;
};

export type BackfillReport = {
  station_id: string;
  runs_seen: number;
  runs_indexed: number;
  runs_skipped: number;
  compounds_registered: number;
  observations: number;
  unparseable: number;
  problems: string[];
};

export type ReceptorPrepRow = {
  target: string;
  tool: string | null;
  level: string;
  label: string;
  blurb: string;
  heterogens_stripped: string[];
  cofactor_conflict: boolean;
};

export type RunNotes = {
  run_id: string;
  status?: string | null;
  error?: string | null;
  warnings: string[];
  caveat_lines: string[];
  post_dock_hbond_skips: string[];
  receptor_prep: ReceptorPrepRow[];
  env_fallback: boolean;
};
