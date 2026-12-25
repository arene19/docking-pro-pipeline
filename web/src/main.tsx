import { Component, StrictMode, useEffect, useMemo, type ErrorInfo, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./Layout";
import { AdminPage } from "./pages/AdminPage";
import { CompoundsPage } from "./pages/CompoundsPage";
import { ExportPage } from "./pages/ExportPage";
import { FirstRunPage } from "./pages/FirstRunPage";
import { LigandsPage } from "./pages/LigandsPage";
import { LoginPage } from "./pages/LoginPage";
import { PendingApprovalPage } from "./pages/PendingApprovalPage";
import { ResultsPage } from "./pages/ResultsPage";
import { RunPage } from "./pages/RunPage";
import { SettingsPage } from "./pages/SettingsPage";
import { SetupPage } from "./pages/SetupPage";
import { StationsPage } from "./pages/StationsPage";
import { AppProvider, useAppState } from "./state";
import { api } from "./api";
import { LegalGate } from "./components/LegalDocuments";
import { captureError, installCrashReporter, setCrashReportingEnabled } from "./crashReporter";
import "./tokens.css";
import "./styles.css";

const APP_BASENAME = "/app";

/**
 * Remounts a station-scoped page whenever the active station changes (review
 * summary PR 12: 14#1, 14#2, 14#9, 13#8). Every piece of page state (the loaded
 * config, selections, compare rows, admin lists) starts empty for the new
 * station, and a response still in flight for the previous station lands on
 * the unmounted instance, so it can never be shown or submitted under the new
 * station's id. Pages that switch the station themselves (the first-run wizard,
 * Stations, Export's import) are not wrapped; they guard their own loads.
 */
function StationScoped({ children }: { children: ReactNode }) {
  const { stationId } = useAppState();
  return <StationScopedFrame key={stationId ?? "__no_station__"}>{children}</StationScopedFrame>;
}

function StationScopedFrame({ children }: { children: ReactNode }) {
  return <>{children}</>;
}

function pathFromLocation(): string {
  const p = window.location.pathname;
  if (p === APP_BASENAME || p === `${APP_BASENAME}/`) return "/";
  if (p.startsWith(`${APP_BASENAME}/`)) {
    const rest = p.slice(APP_BASENAME.length);
    // Keep the query (e.g. /results?runId=…) so deep links reach the page.
    return `${rest.startsWith("/") ? rest : `/${rest}`}${window.location.search}`;
  }
  return "/";
}

/**
 * Desktop WebView swipe/edge-back uses the *browser* history stack.
 * MemoryRouter keeps tab changes out of that stack, so swipe cannot jump tabs.
 * Also block mouse X1/X2 and Alt+Arrow history keys.
 */
function BlockBrowserHistoryChrome() {
  useEffect(() => {
    const blockAux = (e: MouseEvent) => {
      if (e.button === 3 || e.button === 4) {
        e.preventDefault();
        e.stopPropagation();
      }
    };
    const blockKeys = (e: KeyboardEvent) => {
      if (e.altKey && (e.key === "ArrowLeft" || e.key === "ArrowRight")) {
        e.preventDefault();
        e.stopPropagation();
      }
    };
    const onPop = () => {
      // If something still pops history out of /app (splash), bounce back.
      if (!window.location.pathname.startsWith(APP_BASENAME)) {
        window.location.replace(`${APP_BASENAME}/`);
      }
    };
    window.addEventListener("mouseup", blockAux, true);
    window.addEventListener("auxclick", blockAux, true);
    window.addEventListener("keydown", blockKeys, true);
    window.addEventListener("popstate", onPop);
    return () => {
      window.removeEventListener("mouseup", blockAux, true);
      window.removeEventListener("auxclick", blockAux, true);
      window.removeEventListener("keydown", blockKeys, true);
      window.removeEventListener("popstate", onPop);
    };
  }, []);
  return null;
}

installCrashReporter();

/** A render error shows a recoverable message (and is reported only if crash reporting is on). */
class AppErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  componentDidCatch(error: Error, info: ErrorInfo) {
    const err = new Error(error.message);
    err.name = error.name;
    err.stack = `${error.stack || ""}
${info.componentStack || ""}`;
    captureError("render", err);
  }
  render() {
    if (this.state.failed) {
      return (
        <div className="login-shell">
          <div className="login-card">
            <h1>Something went wrong</h1>
            <p className="muted">
              This page hit an error. Your projects and results are safe on disk. Reload to continue; if it
              happens again, use Download diagnostics in the sidebar when you contact support.
            </p>
            <button type="button" onClick={() => window.location.reload()}>
              Reload
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

/** Load the crash-reporting switch once signed in (it stays off until the server says on). */
function ProductBootstrap() {
  useEffect(() => {
    void api
      .productInfo()
      .then((info) => setCrashReportingEnabled(info.crash_reports_enabled))
      .catch(() => setCrashReportingEnabled(false));
  }, []);
  return null;
}

function AppRoutes() {
  const { bootstrapped, needsLogin, loginOptional, pendingApproval } = useAppState();
  if (!bootstrapped) {
    return (
      <div className="login-shell">
        <div className="login-card">
          <h1>Arene Docking</h1>
          <p className="muted">Starting…</p>
        </div>
      </div>
    );
  }
  if (pendingApproval) {
    return <PendingApprovalPage />;
  }
  if (needsLogin) {
    return <LoginPage optional={loginOptional} />;
  }
  return (
    <LegalGate>
      <ProductBootstrap />
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<FirstRunPage />} />
        <Route path="first-run" element={<FirstRunPage />} />
        <Route path="stations" element={<StationsPage />} />
        <Route path="setup" element={<StationScoped><SetupPage /></StationScoped>} />
        <Route path="ligands" element={<StationScoped><LigandsPage /></StationScoped>} />
        <Route path="run" element={<StationScoped><RunPage /></StationScoped>} />
        <Route path="results" element={<StationScoped><ResultsPage /></StationScoped>} />
        <Route path="compounds" element={<StationScoped><CompoundsPage /></StationScoped>} />
        <Route path="export" element={<ExportPage />} />
        <Route path="admin" element={<StationScoped><AdminPage /></StationScoped>} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
    </LegalGate>
  );
}

function Root() {
  const initial = useMemo(() => pathFromLocation(), []);
  return (
    <AppProvider>
      <MemoryRouter initialEntries={[initial]} initialIndex={0}>
        <BlockBrowserHistoryChrome />
        <AppRoutes />
      </MemoryRouter>
    </AppProvider>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <AppErrorBoundary>
      <Root />
    </AppErrorBoundary>
  </StrictMode>,
);
