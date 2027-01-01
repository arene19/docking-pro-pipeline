import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  api,
  apiErrorStatus,
  AUTH_LOST_EVENT,
  clearApiKey,
  hasStoredApiKey,
  PENDING_APPROVAL_DETAIL,
  setApiKey,
  storedApiKey,
  USER_LOGGED_OUT_KEY,
  type DeployNotice,
  type LicenseStatus,
} from "./api";
import { isDesktopShell } from "./desktop";

type Tier = "academic" | "pro" | "enterprise";

/** Browser SSO: the login card's Remember choice, carried across the IdP redirect. */
export const SSO_REMEMBER_KEY = "arene_sso_remember";
const STATION_KEY = "arene_station_id";
/** One-shot URL params the SPA consumes and then strips from the address bar. */
const AUTH_URL_PARAMS = ["desktop_auth_code", "sso_error", "desktop_session_expired"];

function stripAuthParamsFromUrl() {
  const url = new URL(window.location.href);
  let changed = false;
  for (const p of AUTH_URL_PARAMS) {
    if (url.searchParams.has(p)) {
      url.searchParams.delete(p);
      changed = true;
    }
  }
  if (changed) window.history.replaceState({}, "", url.pathname + url.search + url.hash);
}

export type JobRunState = {
  jobId: string;
  stationId: string | null;
  status: string;
  pipelineStatus: string;
  runId: string | null;
  error: string | null;
  logs: string[];
  busy: boolean;
  logOffset: number;
  startedAt: number | null;
  etaSeconds: number | null;
  progressLabel: string | null;
};

type AppState = {
  stationId: string | null;
  setStationId: (id: string | null) => void;
  /**
   * Saved id the server answered 404 for, kept only to tell the user once that
   * it is gone. The id itself has already been dropped, so the app is in its
   * normal "no project open" state while this is set - it is a notice, not a
   * state the app waits in.
   */
  missingSavedStation: string | null;
  /** The user has read the notice about the saved project that went missing. */
  dismissMissingSavedStation: () => void;
  /** Saved id exists for someone else, so this login must not keep or replace it. */
  savedStationUnlisted: boolean;
  /** False until a saved id has been checked against the stations the server can open. */
  stationReady: boolean;
  reportMissingStation: (id: string) => void;
  tierHint: Tier;
  setTierHint: (t: Tier) => void;
  /** False until a server response (client-config or another) has said which tier this is. */
  tierKnown: boolean;
  /** Record the tier a server response reported (client-config, capabilities, ...). */
  noteServerTier: (raw: string | null | undefined) => void;
  productVersion: string;
  /** License state from client-config; never null-silently Academic on customer builds. */
  licenseStatus: LicenseStatus | null;
  deployNotices: DeployNotice[];
  bootstrapped: boolean;
  ssoEnabled: boolean;
  ssoProviders: string[];
  apiKeyRequired: boolean;
  identityEmail: string | null;
  needsLogin: boolean;
  loginOptional: boolean;
  isSignedIn: boolean;
  pendingApproval: boolean;
  pendingEmail: string | null;
  clearPendingApproval: () => void;
  /** Why the user is on the login card (server sentence), or null. */
  authError: string | null;
  clearAuthError: () => void;
  exchangeDesktopAuthCode: (
    code: string,
    source?: "desktop" | "browser",
    remember?: boolean,
  ) => Promise<void>;
  signOut: () => Promise<void>;
  /**
   * 13#6: sign in with an API key. Probes it first (a bad key throws and leaves
   * the current session alone), then stores it; a different key also drops the
   * previous identity, tracked job and any station the new key cannot open.
   */
  switchApiKey: (key: string, opts?: { remember?: boolean; email?: string }) => Promise<void>;
  requestLogin: () => void;
  cancelLogin: (signedIn?: boolean) => void;
  jobRun: JobRunState | null;
  appendJobLog: (line: string) => void;
  clearJobRun: () => void;
  startTrackedJob: (jobId: string, stationId?: string | null) => void;
  setJobBusy: (busy: boolean) => void;
  /** Record a terminal status the server reported for the tracked job (e.g. a 409 on cancel). */
  settleJob: (jobId: string, status: string, error?: string | null) => void;
  connectionLost: boolean;
  clearConnectionLost: () => void;
};

const Ctx = createContext<AppState | null>(null);
const TERMINAL = new Set(["completed", "completed_with_errors", "failed", "cancelled", "not_found"]);
const POLL_FAIL_THRESHOLD = 3;
/** Status the client sets when the server answers 404 for the tracked job. */
export const JOB_NOT_FOUND = "not_found";
export const JOB_NOT_FOUND_MESSAGE = "Job not found";

/** Badge / button word for a live job status. */
export function liveJobWord(status: string | null | undefined): "Queued" | "Running" | "Cancelled" {
  if (status === "queued") return "Queued";
  if (status === "cancelled") return "Cancelled";
  return "Running";
}

function parseIsoMs(raw: unknown): number | null {
  if (typeof raw !== "string" || !raw) return null;
  const ms = Date.parse(raw);
  return Number.isFinite(ms) ? ms : null;
}

/** Parse "Docking LIG -> TARGET" lines from pipeline log for progress + ETA. */
function parseDockingProgress(logText: string): {
  done: number;
  lastLigand: string | null;
  lastTarget: string | null;
} {
  const re = /Docking\s+(\S+)\s*->\s*(\S+)/gi;
  const seen = new Set<string>();
  let lastLigand: string | null = null;
  let lastTarget: string | null = null;
  let m: RegExpExecArray | null;
  while ((m = re.exec(logText)) !== null) {
    const key = `${m[1]}|${m[2]}`;
    seen.add(key);
    lastLigand = m[1];
    lastTarget = m[2].replace(/[,.]$/, "");
  }
  return { done: seen.size, lastLigand, lastTarget };
}

function formatEta(seconds: number): string {
  if (!Number.isFinite(seconds) || seconds < 0) return "";
  const s = Math.round(seconds);
  if (s < 60) return `~${s}s left`;
  const mins = Math.round(s / 60);
  if (mins < 90) return `~${mins} min left`;
  const h = Math.floor(mins / 60);
  const rm = mins % 60;
  return `~${h}h ${rm}m left`;
}

export function normalizeTier(raw: string): Tier {
  const t = raw.trim().toLowerCase();
  if (t === "enterprise" || t === "biotech" || t === "premium") return "enterprise";
  if (t === "pro") return "pro";
  return "academic";
}

export function AppProvider({ children }: { children: ReactNode }) {
  const [stationId, setStationId] = useState<string | null>(
    () => localStorage.getItem("arene_station_id"),
  );
  const [missingSavedStation, setMissingSavedStation] = useState<string | null>(null);
  const [savedStationUnlisted, setSavedStationUnlisted] = useState(false);
  const [stationReady, setStationReady] = useState(
    () => !localStorage.getItem("arene_station_id"),
  );
  const [tierHint, setTierHint] = useState<Tier>("academic");
  const [tierKnown, setTierKnown] = useState(false);
  const noteServerTier = useCallback((raw: string | null | undefined) => {
    if (typeof raw !== "string" || !raw.trim()) return;
    setTierHint(normalizeTier(raw));
    setTierKnown(true);
  }, []);
  const [productVersion, setProductVersion] = useState("");
  const [licenseStatus, setLicenseStatus] = useState<LicenseStatus | null>(null);
  const [deployNotices, setDeployNotices] = useState<DeployNotice[]>([]);
  const [bootstrapped, setBootstrapped] = useState(false);
  const [ssoEnabled, setSsoEnabled] = useState(false);
  const [ssoProviders, setSsoProviders] = useState<string[]>([]);
  const [apiKeyRequired, setApiKeyRequired] = useState(false);
  const [identityEmail, setIdentityEmail] = useState<string | null>(
    () => localStorage.getItem("arene_identity_email"),
  );
  const [needsLogin, setNeedsLogin] = useState(false);
  const [loginOptional, setLoginOptional] = useState(false);
  const [pendingApproval, setPendingApproval] = useState(
    () => localStorage.getItem("arene_pending_approval") === "1",
  );
  const [pendingEmail, setPendingEmail] = useState<string | null>(
    () => localStorage.getItem("arene_pending_email"),
  );
  const [hasApiKey, setHasApiKey] = useState(() => hasStoredApiKey());
  const [authError, setAuthError] = useState<string | null>(null);
  const [jobRun, setJobRun] = useState<JobRunState | null>(null);
  const [connectionLost, setConnectionLost] = useState(false);
  const pollRef = useRef<number | null>(null);
  const logOffsetRef = useRef(0);
  const statusKeyRef = useRef("");
  const totalTasksRef = useRef<number | null>(null);
  const pollFailRef = useRef(0);
  const jobRunRef = useRef<JobRunState | null>(null);
  jobRunRef.current = jobRun;

  const isSignedIn = Boolean(identityEmail || hasApiKey);

  const appendJobLog = useCallback((line: string) => {
    setJobRun((prev) => {
      if (!prev) {
        return {
          jobId: "",
          stationId: null,
          status: "",
          pipelineStatus: "",
          runId: null,
          error: null,
          logs: [line],
          busy: false,
          logOffset: 0,
          startedAt: null,
          etaSeconds: null,
          progressLabel: null,
        };
      }
      const logs = [...prev.logs, line];
      if (logs.length > 800) logs.splice(0, logs.length - 800);
      return { ...prev, logs };
    });
  }, []);

  const clearJobRun = useCallback(() => setJobRun(null), []);

  const setJobBusy = useCallback((busy: boolean) => {
    setJobRun((prev) => (prev ? { ...prev, busy } : prev));
  }, []);

  const settleJob = useCallback((jobId: string, status: string, error?: string | null) => {
    setJobRun((prev) => {
      if (!prev || prev.jobId !== jobId) return prev;
      const done = TERMINAL.has(status);
      return {
        ...prev,
        status,
        error: error === undefined ? prev.error : error,
        busy: done ? false : prev.busy,
      };
    });
  }, []);

  const clearConnectionLost = useCallback(() => setConnectionLost(false), []);

  /**
   * A saved project the server no longer lists is dropped here and now.
   *
   * It used to be only half-dropped: the id went, but `missingSavedStation`
   * then stood in for it and every tab rendered "the saved project is missing"
   * instead of the empty state, with no way past it but the Projects page. On
   * a fresh install that inherited an old `arene_station_id` - which is what
   * the first launch after a reinstall looks like - that sentence was the
   * whole app. So the id is cleared, the app falls back to its normal empty
   * state, and what is left is a notice the user can read once and dismiss
   * (`NoStationNotice`), because for a customer whose project really has gone
   * it is the only thing that says so.
   */
  const reportMissingStation = useCallback((id: string) => {
    const saved = id.trim();
    if (!saved) return;
    // Outside the updater: React may call an updater twice, and dropping the
    // saved id is not something to do twice or to skip.
    if (localStorage.getItem(STATION_KEY) === saved) localStorage.removeItem(STATION_KEY);
    setMissingSavedStation(saved);
    setStationReady(true);
    setStationId((current) => (current === saved ? null : current));
  }, []);

  const dismissMissingSavedStation = useCallback(() => setMissingSavedStation(null), []);

  useEffect(() => {
    if (!bootstrapped || needsLogin) return;
    const saved = localStorage.getItem("arene_station_id");
    if (!saved) {
      setStationReady(true);
      return;
    }
    let cancelled = false;
    void (async () => {
      let listedIds: Set<string>;
      try {
        const listed = await api.listStations();
        listedIds = new Set((listed.stations || []).map((station) => station.id));
      } catch {
        if (!cancelled) setStationReady(true);
        return;
      }
      if (cancelled) return;
      if (listedIds.has(saved)) {
        setMissingSavedStation((prev) => (prev === saved ? null : prev));
        setStationReady(true);
        return;
      }
      try {
        await api.getStation(saved);
      } catch (err) {
        if (cancelled) return;
        const message = err instanceof Error ? err.message : String(err);
        if (/station not found/i.test(message)) {
          reportMissingStation(saved);
          return;
        }
        if (/access denied/i.test(message)) {
          if (localStorage.getItem("arene_station_id") === saved) {
            localStorage.removeItem("arene_station_id");
            setStationId((current) => (current === saved ? null : current));
          }
          setSavedStationUnlisted(true);
        }
      }
      if (!cancelled) setStationReady(true);
    })();
    return () => {
      cancelled = true;
    };
  }, [bootstrapped, needsLogin, reportMissingStation]);

  const startTrackedJob = useCallback((
    jobId: string,
    stationId?: string | null,
    restored?: { status: string; startedAt: number | null; runId: string | null },
  ) => {
    logOffsetRef.current = 0;
    statusKeyRef.current = "";
    totalTasksRef.current = null;
    pollFailRef.current = 0;
    setConnectionLost(false);
    const sid = stationId || null;
    setJobRun({
      jobId,
      stationId: sid,
      status: restored?.status || "queued",
      pipelineStatus: "",
      runId: restored?.runId || null,
      error: null,
      logs: [
        restored
          ? `Reconnected to ${restored.status} job ${jobId} from the server job store`
          : `Submitted job ${jobId}`,
      ],
      busy: true,
      logOffset: 0,
      startedAt: restored ? restored.startedAt || Date.now() : Date.now(),
      etaSeconds: null,
      progressLabel: null,
    });
    if (sid) {
      void api
        .liveLog(sid)
        .then((live) => {
          logOffsetRef.current = live.size || live.next_offset || 0;
          setJobRun((prev) =>
            prev && prev.jobId === jobId ? { ...prev, logOffset: logOffsetRef.current } : prev,
          );
        })
        .catch(() => {
          /* ignore */
        });
      void api
        .runPreflight(sid)
        .then((pf) => {
          const t = pf.complexity?.total_tasks;
          if (typeof t === "number" && t > 0) totalTasksRef.current = t;
        })
        .catch(() => {
          /* ignore */
        });
    }
  }, []);

  // After a refresh (or API restart) this browser has no job id in memory:
  // ask the server job store for the station's queued/running job and adopt it.
  useEffect(() => {
    if (!bootstrapped || needsLogin || !stationReady || !stationId) return;
    if (jobRunRef.current?.busy) return;
    let cancelled = false;
    void api
      .activeJob(stationId)
      .then((res) => {
        if (cancelled || !res?.job) return;
        if (jobRunRef.current?.busy) return;
        const job = res.job;
        const jobId = String(job.job_id || "");
        const status = String(job.status || "");
        if (!jobId || (status !== "queued" && status !== "running")) return;
        startTrackedJob(jobId, stationId, {
          status,
          startedAt: parseIsoMs(job.started_at) ?? parseIsoMs(job.created_at),
          runId: job.run_id ? String(job.run_id) : null,
        });
      })
      .catch(() => {
        /* older API without /jobs/active, or station not readable */
      });
    return () => {
      cancelled = true;
    };
  }, [bootstrapped, needsLogin, stationReady, stationId, startTrackedJob]);

  // Keep polling while a job is active — survives Run tab unmount / navigation.
  useEffect(() => {
    if (!jobRun?.jobId || !jobRun.busy) return;
    if (TERMINAL.has(jobRun.status)) return;

    const tick = async () => {
      try {
        const status = await api.getJob(jobRun.jobId);
        pollFailRef.current = 0;
        setConnectionLost(false);
        const st = String(status.status || "");
        const pipe = String(status.pipeline_status || "");
        const runId = status.run_id ? String(status.run_id) : null;
        const err = status.error ? String(status.error) : null;
        const queuePos =
          status.queue_position != null ? Number(status.queue_position) : null;

        let pipelineChunk = "";
        const sid = jobRun.stationId || (status.station_id ? String(status.station_id) : null);
        if (sid) {
          try {
            const live = await api.liveLog(sid, logOffsetRef.current || 0);
            if (live.text.trim()) pipelineChunk = live.text.trimEnd();
          } catch {
            /* log may not exist yet */
          }
        }

        const progress = parseDockingProgress(pipelineChunk);
        const totalHint = totalTasksRef.current;

        let progressLabel: string | null = null;
        let etaSeconds: number | null = null;
        if (st === "queued" || (queuePos != null && st !== "running")) {
          progressLabel =
            queuePos != null ? `queued (#${queuePos})` : "queued — waiting to start";
        } else if (progress.lastLigand && totalHint) {
          progressLabel = `docking ${progress.lastLigand} → ${progress.lastTarget || "?"} (${progress.done}/${totalHint})`;
        } else if (progress.lastLigand) {
          progressLabel = `docking ${progress.lastLigand} → ${progress.lastTarget || "?"}`;
        } else if (pipe) {
          progressLabel = pipe.replace(/_/g, " ");
        } else if (st === "running") {
          progressLabel = "preparing / docking…";
        } else {
          progressLabel = st;
        }

        const startedAt = jobRun.startedAt || Date.now();
        if (progress.done >= 3 && totalHint && totalHint > progress.done) {
          const elapsed = (Date.now() - startedAt) / 1000;
          const per = elapsed / progress.done;
          etaSeconds = per * (totalHint - progress.done);
        }

        const statusKey = [st, progressLabel, err || ""].join("|");
        const statusLine = [
          new Date().toLocaleTimeString(),
          progressLabel,
          etaSeconds != null ? formatEta(etaSeconds) : "",
          err ? `error=${err}` : "",
        ]
          .filter(Boolean)
          .join(" · ");

        setJobRun((prev) => {
          if (!prev || prev.jobId !== jobRun.jobId) return prev;
          let logs = prev.logs.filter((l) => !l.startsWith("--- pipeline log ---"));
          if (statusKey !== statusKeyRef.current) {
            logs.push(statusLine);
            statusKeyRef.current = statusKey;
          } else if (logs.length) {
            const last = logs[logs.length - 1];
            if (
              !last.startsWith("Submitted") &&
              !last.startsWith("Cancel") &&
              !last.startsWith("Starting") &&
              !last.startsWith("Poll error")
            ) {
              logs[logs.length - 1] = statusLine;
            }
          }
          if (pipelineChunk) {
            logs.push(`--- pipeline log ---\n${pipelineChunk}`);
          }
          if (logs.length > 800) logs = logs.slice(-800);
          const done = TERMINAL.has(st);
          return {
            ...prev,
            stationId: sid || prev.stationId,
            status: st,
            pipelineStatus: pipe,
            runId,
            error: err,
            logs,
            busy: !done,
            startedAt: prev.startedAt || startedAt,
            etaSeconds,
            progressLabel,
          };
        });
      } catch (e) {
        const msg = e instanceof Error ? e.message : String(e);
        if (apiErrorStatus(e) === 404) {
          // Missing (or not readable by this caller): stop polling. The API
          // answered, so this is not a lost connection.
          pollFailRef.current = 0;
          setConnectionLost(false);
          setJobRun((prev) =>
            prev && prev.jobId === jobRun.jobId
              ? {
                  ...prev,
                  status: JOB_NOT_FOUND,
                  error: JOB_NOT_FOUND_MESSAGE,
                  busy: false,
                  progressLabel: null,
                  etaSeconds: null,
                  logs: [...prev.logs, `${JOB_NOT_FOUND_MESSAGE} — stopped polling job ${prev.jobId}.`].slice(-800),
                }
              : prev,
          );
          return;
        }
        pollFailRef.current += 1;
        if (pollFailRef.current >= POLL_FAIL_THRESHOLD) {
          setConnectionLost(true);
        }
        setJobRun((prev) =>
          prev
            ? {
                ...prev,
                logs: [...prev.logs, `Poll error: ${msg}`].slice(-800),
              }
            : prev,
        );
      }
    };

    void tick();
    pollRef.current = window.setInterval(() => void tick(), 2000);
    return () => {
      if (pollRef.current) window.clearInterval(pollRef.current);
      pollRef.current = null;
    };
  }, [jobRun?.jobId, jobRun?.busy, jobRun?.status, jobRun?.stationId, jobRun?.startedAt]);

  /** Stop tracking the current job (its logs belong to whoever started it). */
  const dropTrackedJob = useCallback(() => {
    if (pollRef.current) window.clearInterval(pollRef.current);
    pollRef.current = null;
    logOffsetRef.current = 0;
    statusKeyRef.current = "";
    totalTasksRef.current = null;
    pollFailRef.current = 0;
    setConnectionLost(false);
    setJobRun(null);
  }, []);

  /** Forget this browser's session: key, identity, saved station and tracked job. Blocks local_api_key re-injection. */
  const endSession = useCallback(() => {
    localStorage.setItem(USER_LOGGED_OUT_KEY, "1");
    // 13#2: the next user must not see (or keep polling) this user's job.
    dropTrackedJob();
    clearApiKey();
    setHasApiKey(false);
    localStorage.removeItem("arene_identity_email");
    setIdentityEmail(null);
    localStorage.removeItem(STATION_KEY);
    setStationId(null);
    setMissingSavedStation(null);
    setSavedStationUnlisted(false);
    setStationReady(true);
  }, [dropTrackedJob]);

  const markPending = useCallback((email: string | null) => {
    if (email) {
      localStorage.setItem("arene_identity_email", email);
      localStorage.setItem("arene_pending_email", email);
    }
    localStorage.setItem("arene_pending_approval", "1");
    setIdentityEmail(email);
    setPendingApproval(true);
    setPendingEmail(email);
    setNeedsLogin(false);
  }, []);

  useEffect(() => {
    const onAuthLost = (event: Event) => {
      const detail = String((event as CustomEvent<string>).detail || "").trim();
      const email =
        localStorage.getItem("arene_pending_email") || localStorage.getItem("arene_identity_email");
      endSession();
      if (detail.startsWith(PENDING_APPROVAL_DETAIL)) {
        // Demoted to pending: the key was revoked, but the account still exists.
        markPending(email && email !== "Local session" && email !== "API key session" ? email : null);
        return;
      }
      setAuthError(detail || "Your session ended. Sign in again.");
      setLoginOptional(!(ssoEnabled || apiKeyRequired));
      setNeedsLogin(true);
    };
    window.addEventListener(AUTH_LOST_EVENT, onAuthLost);
    return () => window.removeEventListener(AUTH_LOST_EVENT, onAuthLost);
  }, [ssoEnabled, apiKeyRequired, endSession, markPending]);

  const exchangeDesktopAuthCode = useCallback(
    async (code: string, source?: "desktop" | "browser", remember = true) => {
      const resolved = source ?? (isDesktopShell() ? "desktop" : "browser");
      // The code is one-use: never leave it in the address bar, success or not.
      stripAuthParamsFromUrl();
      const result = await api.exchangeDesktopAuth(code, resolved);
      setAuthError(null);
      if (result.pending) {
        clearApiKey();
        setHasApiKey(false);
        markPending(result.email);
        return;
      }
      if (!result.api_key) {
        throw new Error("Desktop login succeeded but no API key was issued");
      }
      localStorage.removeItem("arene_pending_approval");
      localStorage.removeItem("arene_pending_email");
      setPendingApproval(false);
      setPendingEmail(null);
      // 13#2/13#6: a different account must not inherit the tracked job.
      if (localStorage.getItem("arene_identity_email") !== result.email) dropTrackedJob();
      setApiKey(result.api_key, remember);
      setHasApiKey(true);
      setIdentityEmail(result.email);
      localStorage.setItem("arene_identity_email", result.email);
      localStorage.removeItem(USER_LOGGED_OUT_KEY);
      setNeedsLogin(false);
      setLoginOptional(false);
    },
    [markPending, dropTrackedJob],
  );

  const clearPendingApproval = useCallback(() => {
    localStorage.removeItem("arene_pending_approval");
    localStorage.removeItem("arene_pending_email");
    setPendingApproval(false);
    setPendingEmail(null);
  }, []);

  const clearAuthError = useCallback(() => setAuthError(null), []);

  const signOut = useCallback(async () => {
    endSession();
    localStorage.removeItem("arene_pending_approval");
    localStorage.removeItem("arene_pending_email");
    setPendingApproval(false);
    setPendingEmail(null);
    setAuthError(null);
    // Always show login after explicit logout (even Academic local loopback).
    setLoginOptional(!(ssoEnabled || apiKeyRequired));
    setNeedsLogin(true);
  }, [ssoEnabled, apiKeyRequired, endSession]);

  const switchApiKey = useCallback(
    async (key: string, opts: { remember?: boolean; email?: string } = {}) => {
      const trimmed = key.trim();
      if (!trimmed) throw new Error("Paste an API key.");
      const visible = await api.probeApiKey(trimmed);
      const changed = storedApiKey() !== trimmed;
      setApiKey(trimmed, opts.remember ?? false);
      setHasApiKey(true);
      localStorage.removeItem(USER_LOGGED_OUT_KEY);
      localStorage.removeItem("arene_pending_approval");
      localStorage.removeItem("arene_pending_email");
      setPendingApproval(false);
      setPendingEmail(null);
      setAuthError(null);
      if (!changed && !opts.email) return;
      const email = opts.email || "API key session";
      localStorage.setItem("arene_identity_email", email);
      setIdentityEmail(email);
      if (!changed) return;
      dropTrackedJob();
      const saved = localStorage.getItem(STATION_KEY);
      const ids = new Set((visible?.stations || []).map((s) => s.id));
      if (saved && !ids.has(saved)) {
        localStorage.removeItem(STATION_KEY);
        setStationId(null);
        setMissingSavedStation(null);
        setSavedStationUnlisted(false);
        setStationReady(true);
      }
    },
    [dropTrackedJob],
  );

  const requestLogin = useCallback(() => {
    setLoginOptional(!(ssoEnabled || apiKeyRequired));
    setNeedsLogin(true);
  }, [ssoEnabled, apiKeyRequired]);

  const cancelLogin = useCallback((signedIn = false) => {
    setAuthError(null);
    if (signedIn) {
      localStorage.removeItem(USER_LOGGED_OUT_KEY);
      setIdentityEmail(localStorage.getItem("arene_identity_email"));
      setHasApiKey(hasStoredApiKey());
    }
    setLoginOptional(false);
    setNeedsLogin(false);
  }, []);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const params = new URLSearchParams(window.location.search);
        const code = params.get("desktop_auth_code");
        const ssoError = params.get("sso_error");
        const sessionExpired = params.get("desktop_session_expired") === "1";
        stripAuthParamsFromUrl();
        let loginError: string | null = null;
        if (sessionExpired) {
          // Desktop launch: the remembered sign-in was revoked (e.g. approval or
          // demotion). The stored pending flag is stale — let the user sign in again.
          localStorage.removeItem("arene_pending_approval");
          localStorage.removeItem("arene_pending_email");
          setPendingApproval(false);
          setPendingEmail(null);
          loginError = "Your saved sign-in on this device is no longer valid. Sign in again.";
        }
        if (ssoError) loginError = ssoError;
        if (code) {
          const remember = sessionStorage.getItem(SSO_REMEMBER_KEY) !== "0";
          sessionStorage.removeItem(SSO_REMEMBER_KEY);
          try {
            await exchangeDesktopAuthCode(code, undefined, remember);
          } catch (err) {
            // Keep any working key — only report why this code failed.
            loginError = err instanceof Error ? err.message : String(err);
          }
        }
        if (loginError && !cancelled) setAuthError(loginError);

        const cfg = await api.clientConfig();
        if (cancelled) return;
        noteServerTier(cfg.tier || "academic");
        setProductVersion((cfg.version || "").trim());
        setLicenseStatus(cfg.license ?? null);
        setDeployNotices(cfg.deploy_notices ?? []);
        setSsoEnabled(Boolean(cfg.sso_enabled));
        setSsoProviders(cfg.sso_providers || []);
        setApiKeyRequired(Boolean(cfg.api_key_required));

        const userLoggedOut = localStorage.getItem(USER_LOGGED_OUT_KEY) === "1";
        if (!userLoggedOut && cfg.local_api_key) {
          // Re-injected on every load until the user logs out, so it never
          // needs to outlive the browser session (13#10).
          setApiKey(cfg.local_api_key, false);
          setHasApiKey(true);
          if (!localStorage.getItem("arene_identity_email")) {
            localStorage.setItem("arene_identity_email", "Local session");
            setIdentityEmail("Local session");
          }
        }

        const hasKey = hasStoredApiKey();
        setHasApiKey(hasKey);
        if (loginError) {
          // Show the card with the error. A still-working key may continue.
          setNeedsLogin(true);
          setLoginOptional(hasKey || !(cfg.sso_enabled || cfg.api_key_required));
        } else if (userLoggedOut) {
          setNeedsLogin(true);
          setLoginOptional(!(cfg.sso_enabled || cfg.api_key_required));
        } else if (cfg.sso_enabled || cfg.api_key_required) {
          setNeedsLogin(!hasKey);
          setLoginOptional(false);
        } else {
          setNeedsLogin(false);
        }
      } catch {
        /* API may still be starting */
      } finally {
        if (!cancelled) setBootstrapped(true);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [exchangeDesktopAuthCode, noteServerTier]);

  const value = useMemo(
    () => ({
      stationId,
      setStationId: (id: string | null) => {
        if (id) localStorage.setItem(STATION_KEY, id);
        else localStorage.removeItem(STATION_KEY);
        setMissingSavedStation(null);
        setSavedStationUnlisted(false);
        setStationReady(true);
        setStationId(id);
      },
      missingSavedStation,
      dismissMissingSavedStation,
      savedStationUnlisted,
      stationReady,
      reportMissingStation,
      tierHint,
      setTierHint,
      tierKnown,
      noteServerTier,
      productVersion,
      licenseStatus,
      deployNotices,
      bootstrapped,
      ssoEnabled,
      ssoProviders,
      apiKeyRequired,
      identityEmail,
      needsLogin,
      loginOptional,
      isSignedIn,
      pendingApproval,
      pendingEmail,
      clearPendingApproval,
      authError,
      clearAuthError,
      exchangeDesktopAuthCode,
      signOut,
      switchApiKey,
      requestLogin,
      cancelLogin,
      jobRun,
      appendJobLog,
      clearJobRun,
      startTrackedJob,
      setJobBusy,
      settleJob,
      connectionLost,
      clearConnectionLost,
    }),
    [
      stationId,
      missingSavedStation,
      dismissMissingSavedStation,
      savedStationUnlisted,
      stationReady,
      reportMissingStation,
      tierHint,
      tierKnown,
      noteServerTier,
      productVersion,
      licenseStatus,
      deployNotices,
      bootstrapped,
      ssoEnabled,
      ssoProviders,
      apiKeyRequired,
      identityEmail,
      needsLogin,
      loginOptional,
      isSignedIn,
      pendingApproval,
      pendingEmail,
      clearPendingApproval,
      authError,
      clearAuthError,
      exchangeDesktopAuthCode,
      signOut,
      switchApiKey,
      requestLogin,
      cancelLogin,
      jobRun,
      appendJobLog,
      clearJobRun,
      startTrackedJob,
      setJobBusy,
      settleJob,
      connectionLost,
      clearConnectionLost,
    ],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAppState() {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useAppState outside provider");
  return ctx;
}
