import { StrictMode, useEffect, useMemo } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Navigate, Route, Routes } from "react-router-dom";
import { Layout } from "./Layout";
import { AdminPage } from "./pages/AdminPage";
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
import "./styles.css";

const APP_BASENAME = "/app";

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
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<FirstRunPage />} />
        <Route path="first-run" element={<FirstRunPage />} />
        <Route path="stations" element={<StationsPage />} />
        <Route path="setup" element={<SetupPage />} />
        <Route path="ligands" element={<LigandsPage />} />
        <Route path="run" element={<RunPage />} />
        <Route path="results" element={<ResultsPage />} />
        <Route path="export" element={<ExportPage />} />
        <Route path="admin" element={<AdminPage />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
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
    <Root />
  </StrictMode>,
);
