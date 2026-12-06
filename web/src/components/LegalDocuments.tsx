/** EULA / privacy statement: first-run acceptance gate and a re-readable viewer. */

import { useEffect, useState, type ReactNode } from "react";
import { api, type LegalDoc, type LegalState } from "../api";

/** Minimal Markdown → React (headings, bold, paragraphs, bullet lists). */
function renderInline(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, i) =>
    part.startsWith("**") && part.endsWith("**") ? <strong key={i}>{part.slice(2, -2)}</strong> : part,
  );
}

export function LegalText({ doc }: { doc: LegalDoc }) {
  const blocks = doc.text.split(/\n{2,}/);
  return (
    <div className="legal-text">
      {doc.draft && (
        <div className="draft-banner" role="note">
          DRAFT — needs lawyer review. This text is a placeholder for the beta.
        </div>
      )}
      {blocks.map((block, i) => {
        const trimmed = block.trim();
        if (!trimmed) return null;
        if (trimmed.startsWith("# ")) return <h3 key={i}>{trimmed.slice(2)}</h3>;
        if (trimmed.startsWith("## ")) return <h4 key={i}>{trimmed.slice(3)}</h4>;
        const lines = trimmed.split("\n");
        if (lines.every((l) => l.startsWith("- "))) {
          return (
            <ul key={i}>
              {lines.map((l, k) => (
                <li key={k}>{renderInline(l.slice(2))}</li>
              ))}
            </ul>
          );
        }
        return <p key={i}>{renderInline(lines.join(" "))}</p>;
      })}
    </div>
  );
}

function DocTabs({
  state,
  tab,
  setTab,
}: {
  state: LegalState;
  tab: "eula" | "privacy";
  setTab: (t: "eula" | "privacy") => void;
}) {
  return (
    <>
      <div className="row" role="tablist" style={{ marginBottom: "0.5rem" }}>
        {(["eula", "privacy"] as const).map((k) => (
          <button
            key={k}
            type="button"
            role="tab"
            aria-selected={tab === k}
            className={tab === k ? "" : "secondary"}
            onClick={() => setTab(k)}
          >
            {k === "eula" ? "License agreement (EULA)" : "Privacy statement"}
          </button>
        ))}
      </div>
      <div className="legal-scroll">
        {state.documents[tab].available ? (
          <LegalText doc={state.documents[tab]} />
        ) : (
          <div className="error">This document is missing on this install. Contact support.</div>
        )}
      </div>
      <p className="muted" style={{ fontSize: "0.8rem" }}>
        Version {state.documents[tab].version}
      </p>
    </>
  );
}

/** Shown after sign-in until the current EULA and privacy versions are accepted. */
export function LegalGate({ children }: { children: ReactNode }) {
  const [state, setState] = useState<LegalState | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [tab, setTab] = useState<"eula" | "privacy">("eula");
  const [readPrivacy, setReadPrivacy] = useState(false);
  const [agree, setAgree] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = () => {
    setLoadError(null);
    api
      .productLegal()
      .then(setState)
      .catch((e) => setLoadError(e instanceof Error ? e.message : String(e)));
  };
  useEffect(load, []);
  useEffect(() => {
    if (tab === "privacy") setReadPrivacy(true);
  }, [tab]);

  if (loadError) {
    // An older server without these routes must not lock users out.
    return <>{children}</>;
  }
  if (!state) {
    return (
      <div className="login-shell">
        <div className="login-card">
          <p className="muted">Loading…</p>
        </div>
      </div>
    );
  }
  if (state.accepted_current) return <>{children}</>;

  const missing = !state.documents.eula.available || !state.documents.privacy.available;

  async function accept() {
    if (!state) return;
    setBusy(true);
    setError(null);
    try {
      await api.acceptLegal(state.documents.eula.version, state.documents.privacy.version);
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      load();
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="login-shell">
      <div className="login-card legal-card">
        <h1>Before you start</h1>
        <p className="muted">
          {state.acceptance
            ? "The license agreement or privacy statement changed since you last accepted it. Please read the new version."
            : "Please read the license agreement and the privacy statement. You can read them again later in Settings."}
        </p>
        <DocTabs state={state} tab={tab} setTab={setTab} />
        {error && <div className="error">{error}</div>}
        <label className="check-row">
          <input type="checkbox" checked={agree} onChange={(e) => setAgree(e.target.checked)} disabled={missing} />
          I have read and accept the license agreement, and I have read the privacy statement.
        </label>
        {!readPrivacy && (
          <p className="muted" style={{ marginTop: 0 }}>
            Open the Privacy statement tab before accepting.
          </p>
        )}
        <button type="button" disabled={!agree || !readPrivacy || busy || missing} onClick={() => void accept()}>
          {busy ? "Saving…" : "I accept"}
        </button>
      </div>
    </div>
  );
}

/** Settings: re-read the documents and see when they were accepted. */
export function LegalViewer() {
  const [state, setState] = useState<LegalState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<"eula" | "privacy" | null>(null);

  useEffect(() => {
    api
      .productLegal()
      .then(setState)
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, []);

  if (error) return <div className="error">Legal documents could not load: {error}</div>;
  if (!state) return <p className="muted">Loading…</p>;
  return (
    <div>
      <div className="row">
        <button type="button" className="secondary" onClick={() => setOpen(open === "eula" ? null : "eula")}>
          {open === "eula" ? "Hide" : "Read"} license agreement
        </button>
        <button type="button" className="secondary" onClick={() => setOpen(open === "privacy" ? null : "privacy")}>
          {open === "privacy" ? "Hide" : "Read"} privacy statement
        </button>
      </div>
      {state.acceptance?.accepted_at && (
        <p className="muted" style={{ marginBottom: 0 }}>
          Accepted {new Date(state.acceptance.accepted_at).toLocaleString()} (EULA {state.acceptance.eula_version},
          privacy {state.acceptance.privacy_version}).
        </p>
      )}
      {open && (
        <div className="legal-scroll" style={{ marginTop: "0.75rem" }}>
          <LegalText doc={state.documents[open]} />
        </div>
      )}
    </div>
  );
}
