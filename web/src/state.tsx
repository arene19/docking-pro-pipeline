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
import { api, AUTH_LOST_EVENT, clearApiKey, hasStoredApiKey, setApiKey, USER_LOGGED_OUT_KEY } from "./api";
import { isDesktopShell } from "./desktop";

type Tier = "academic" | "pro" | "enterprise";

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
  tierHint: Tier;
  setTierHint: (t: Tier) => void;
  productVersion: string;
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
  exchangeDesktopAuthCode: (code: string, source?: "desktop" | "browser") => Promise<void>;
  signOut: () => Promise<void>;
  requestLogin: () => void;
  cancelLogin: (signedIn?: boolean) => void;
  jobRun: JobRunState | null;
  appendJobLog: (line: string) => void;
  clearJobRun: () => void;
  startTrackedJob: (jobId: string, stationId?: string | null) => void;
  setJobBusy: (busy: boolean) => void;
  connectionLost: boolean;
  clearConnectionLost: () => void;
};

const Ctx = createContext<AppState | null>(null);
const TERMINAL = new Set(["completed", "completed_with_errors", "failed", "cancelled"]);
const POLL_FAIL_THRESHOLD = 3;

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

function normalizeTier(raw: string): Tier {
  const t = raw.trim().toLowerCase();
  if (t === "enterprise" || t === "biotech" || t === "premium") return "enterprise";
  if (t === "pro") return "pro";
  return "academic";
}

export function AppProvider({ children }: { children: ReactNode }) {
  const [stationId, setStationId] = useState<string | null>(
    () => localStorage.getItem("arene_station_id"),
  );
  const [tierHint, setTierHint] = useState<Tier>("academic");
  const [productVersion, setProductVersion] = useState("");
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
  const [jobRun, setJobRun] = useState<JobRunState | null>(null);
  const [connectionLost, setConnectionLost] = useState(false);
  const pollRef = useRef<number | null>(null);
  const logOffsetRef = useRef(0);
  const statusKeyRef = useRef("");
  const totalTasksRef = useRef<number | null>(null);
  const pollFailRef = useRef(0);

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

  const clearConnectionLost = useCallback(() => setConnectionLost(false), []);

  const startTrackedJob = useCallback((jobId: string, stationId?: string | null) => {
    logOffsetRef.current = 0;
    statusKeyRef.current = "";
    totalTasksRef.current = null;
    pollFailRef.current = 0;
    setConnectionLost(false);
    const sid = stationId || null;
    setJobRun({
      jobId,
      stationId: sid,
      status: "queued",
      pipelineStatus: "",
      runId: null,
      error: null,
      logs: [`Submitted job ${jobId}`],
      busy: true,
      logOffset: 0,
      startedAt: Date.now(),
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

  useEffect(() => {
    const onAuthLost = () => {
      clearApiKey();
      setHasApiKey(false);
      localStorage.removeItem("arene_identity_email");
      setIdentityEmail(null);
      setLoginOptional(!(ssoEnabled || apiKeyRequired));
      setNeedsLogin(true);
    };
    window.addEventListener(AUTH_LOST_EVENT, onAuthLost);
    return () => window.removeEventListener(AUTH_LOST_EVENT, onAuthLost);
  }, [ssoEnabled, apiKeyRequired]);

  const exchangeDesktopAuthCode = useCallback(async (code: string, source?: "desktop" | "browser") => {
    const resolved =
      source ?? (isDesktopShell() ? "desktop" : "browser");
    const result = await api.exchangeDesktopAuth(code, resolved);
    if (result.pending) {
      setIdentityEmail(result.email);
      localStorage.setItem("arene_identity_email", result.email);
      localStorage.setItem("arene_pending_approval", "1");
      localStorage.setItem("arene_pending_email", result.email);
      setPendingApproval(true);
      setPendingEmail(result.email);
      clearApiKey();
      setHasApiKey(false);
      setNeedsLogin(false);
      return;
    }
    localStorage.removeItem("arene_pending_approval");
    localStorage.removeItem("arene_pending_email");
    setPendingApproval(false);
    setPendingEmail(null);
    if (!result.api_key) {
      throw new Error("Desktop login succeeded but no API key was issued");
    }
    setApiKey(result.api_key);
    setHasApiKey(true);
    setIdentityEmail(result.email);
    localStorage.setItem("arene_identity_email", result.email);
    localStorage.removeItem(USER_LOGGED_OUT_KEY);
    setNeedsLogin(false);
    setLoginOptional(false);
    const url = new URL(window.location.href);
    url.searchParams.delete("desktop_auth_code");
    window.history.replaceState({}, "", url.pathname + url.search + url.hash);
  }, []);

  const clearPendingApproval = useCallback(() => {
    localStorage.removeItem("arene_pending_approval");
    localStorage.removeItem("arene_pending_email");
    setPendingApproval(false);
    setPendingEmail(null);
  }, []);

  const signOut = useCallback(async () => {
    localStorage.setItem(USER_LOGGED_OUT_KEY, "1");
    clearApiKey();
    setHasApiKey(false);
    localStorage.removeItem("arene_identity_email");
    localStorage.removeItem("arene_pending_approval");
    localStorage.removeItem("arene_pending_email");
    setIdentityEmail(null);
    setPendingApproval(false);
    setPendingEmail(null);
    // Always show login after explicit logout (even Academic local loopback).
    setLoginOptional(!(ssoEnabled || apiKeyRequired));
    setNeedsLogin(true);
  }, [ssoEnabled, apiKeyRequired]);

  const requestLogin = useCallback(() => {
    setLoginOptional(!(ssoEnabled || apiKeyRequired));
    setNeedsLogin(true);
  }, [ssoEnabled, apiKeyRequired]);

  const cancelLogin = useCallback((signedIn = false) => {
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
        if (code) {
          try {
            await exchangeDesktopAuthCode(code);
          } catch {
            /* surfaced via needsLogin */
          }
        }

        const cfg = await api.clientConfig();
        if (cancelled) return;
        setTierHint(normalizeTier(cfg.tier || "academic"));
        setProductVersion((cfg.version || "").trim());
        setSsoEnabled(Boolean(cfg.sso_enabled));
        setSsoProviders(cfg.sso_providers || []);
        setApiKeyRequired(Boolean(cfg.api_key_required));

        const userLoggedOut = localStorage.getItem(USER_LOGGED_OUT_KEY) === "1";
        if (!userLoggedOut && cfg.local_api_key) {
          setApiKey(cfg.local_api_key, true);
          setHasApiKey(true);
          if (!localStorage.getItem("arene_identity_email")) {
            localStorage.setItem("arene_identity_email", "Local session");
            setIdentityEmail("Local session");
          }
        }

        const hasKey = hasStoredApiKey();
        setHasApiKey(hasKey);
        if (userLoggedOut) {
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
  }, [exchangeDesktopAuthCode]);

  const value = useMemo(
    () => ({
      stationId,
      setStationId: (id: string | null) => {
        if (id) localStorage.setItem("arene_station_id", id);
        else localStorage.removeItem("arene_station_id");
        setStationId(id);
      },
      tierHint,
      setTierHint,
      productVersion,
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
      exchangeDesktopAuthCode,
      signOut,
      requestLogin,
      cancelLogin,
      jobRun,
      appendJobLog,
      clearJobRun,
      startTrackedJob,
      setJobBusy,
      connectionLost,
      clearConnectionLost,
    }),
    [
      stationId,
      tierHint,
      productVersion,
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
      exchangeDesktopAuthCode,
      signOut,
      requestLogin,
      cancelLogin,
      jobRun,
      appendJobLog,
      clearJobRun,
      startTrackedJob,
      setJobBusy,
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
