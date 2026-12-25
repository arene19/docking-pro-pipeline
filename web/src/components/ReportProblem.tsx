/**
 * Report a problem.
 *
 * Two jobs, and the second is the harder one. Send us enough to find the
 * failure, and show the user *exactly* what that is before anything leaves the
 * machine — not a summary of it, the bytes. A lab that cannot see what a
 * support feature sends will not use it, and should not.
 *
 * The preview comes from the server, from the same builder the send route
 * uses, so what is displayed cannot drift from what is posted.
 *
 * Nothing here sends on its own: Send is a button.
 */
import { useCallback, useEffect, useState } from "react";
import {
  api,
  ApiError,
  type FixedInResult,
  type ReportInput,
  type ReportPreview,
  type ReportSendResult,
} from "../api";
import { triggerDownload } from "../download";

type Props = {
  /** Prefilled when opened from an error; empty from Help → Report a problem. */
  code?: string;
  reference?: string;
  runId?: string;
  jobId?: string;
  onClose?: () => void;
};

function PreviewBlock({ preview }: { preview: ReportPreview }) {
  const names = Object.entries(preview.name_map);
  return (
    <>
      <p className="muted" style={{ marginBottom: "0.25rem" }}>
        This is the whole report, exactly as it would be sent ({Math.max(1, Math.round(preview.size_bytes / 1024))} kB).
      </p>
      <pre
        aria-label="Exactly what will be sent"
        style={{ maxHeight: "22rem", overflow: "auto", fontSize: "0.8rem" }}
      >
        {JSON.stringify(preview.payload, null, 2)}
      </pre>
      {names.length > 0 && (
        <details>
          <summary>
            {names.length} name{names.length === 1 ? "" : "s"} replaced — this list stays on this PC
          </summary>
          <p className="muted" style={{ marginBottom: "0.25rem" }}>
            Your compound, target and project names are replaced by tokens before anything is sent. The
            list below is <strong>not</strong> part of the report; it is here so you can read our answer
            back onto your own names.
          </p>
          <table>
            <thead>
              <tr>
                <th>Your name</th>
                <th>Appears as</th>
              </tr>
            </thead>
            <tbody>
              {names.map(([real, token]) => (
                <tr key={real}>
                  <td>{real}</td>
                  <td>
                    <code>{token}</code>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      )}
    </>
  );
}

export default function ReportProblem({ code = "", reference = "", runId = "", jobId = "", onClose }: Props) {
  const [userText, setUserText] = useState("");
  const [replyTo, setReplyTo] = useState("");
  const [includeInputs, setIncludeInputs] = useState(false);
  const [preview, setPreview] = useState<ReportPreview | null>(null);
  const [showPreview, setShowPreview] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ReportSendResult | null>(null);
  const [fixed, setFixed] = useState<FixedInResult | null>(null);
  const [error, setError] = useState("");

  const input = useCallback(
    (): ReportInput => ({
      code,
      ref: reference,
      user_text: userText,
      reply_to: replyTo,
      run_id: runId,
      job_id: jobId,
      include_inputs: includeInputs,
    }),
    [code, reference, userText, replyTo, runId, jobId, includeInputs],
  );

  // If this code is already fixed, say so before asking for a report at all.
  useEffect(() => {
    if (!code) return;
    let live = true;
    api
      .fixedIn(code)
      .then((r) => {
        if (live && r.fixed_in) setFixed(r);
      })
      .catch(() => {
        /* a version check must never get in the way of reporting */
      });
    return () => {
      live = false;
    };
  }, [code]);

  // Keep the preview in step with the form while it is open, so the user never
  // reads a stale preview and sends something else.
  useEffect(() => {
    if (!showPreview) return;
    let live = true;
    api
      .previewReport(input())
      .then((p) => {
        if (live) setPreview(p);
      })
      .catch((e: unknown) => {
        if (live) setError(e instanceof ApiError ? e.message : "The preview could not be built.");
      });
    return () => {
      live = false;
    };
  }, [showPreview, input]);

  async function send() {
    setBusy(true);
    setError("");
    try {
      setResult(await api.sendReport(input()));
    } catch (e: unknown) {
      setError(e instanceof ApiError ? e.message : "The report could not be sent.");
    } finally {
      setBusy(false);
    }
  }

  async function saveToFile() {
    setBusy(true);
    setError("");
    try {
      const file = await api.reportFile(input());
      triggerDownload(new Blob([file.content], { type: "application/json" }), file.filename);
      setResult({
        sent: false,
        reason: `Saved as ${file.filename}. Email it to ${file.support_email || "support"} and we will pick it up from there.`,
        support_email: file.support_email,
      });
    } catch (e: unknown) {
      setError(e instanceof ApiError ? e.message : "The report could not be saved.");
    } finally {
      setBusy(false);
    }
  }

  if (result?.sent) {
    return (
      <div className="card">
        <h3>Report sent</h3>
        <p>
          Thank you — we have it{result.ticket ? <> as ticket <code>{result.ticket}</code></> : null}.
          {result.fixed_in ? <> This is already fixed in version {result.fixed_in}.</> : null}
        </p>
        {replyTo ? <p className="muted">We will reply to {replyTo}.</p> : null}
        {onClose && (
          <button type="button" onClick={onClose}>
            Close
          </button>
        )}
      </div>
    );
  }

  return (
    <div className="card">
      <h3>Report a problem</h3>

      {code ? (
        <p className="muted" style={{ marginTop: 0 }}>
          About <code>{code}</code>
          {reference ? (
            <>
              {" "}
              · ref <code>{reference}</code>
            </>
          ) : null}
        </p>
      ) : null}

      {fixed?.fixed_in && (
        <p role="status">
          <strong>Already fixed in version {fixed.fixed_in}.</strong> Updating may be quicker than
          waiting for an answer — you can still send the report.
        </p>
      )}

      {/* The label wraps its control, as everywhere else in the app: a bare
          <label> next to a bare <textarea> is inline, so both controls used to
          come up beside their own label text instead of under it. */}
      <div className="stacked-fields">
        <label htmlFor="report-what">
          What were you doing? (optional)
          <textarea
            id="report-what"
            rows={4}
            value={userText}
            onChange={(e) => setUserText(e.target.value)}
            placeholder="I pressed Run on the Setup tab and it stopped after about a minute."
          />
        </label>

        <label htmlFor="report-email">
          Your email, if you would like an answer (optional)
          <input
            id="report-email"
            type="email"
            value={replyTo}
            onChange={(e) => setReplyTo(e.target.value)}
            placeholder="you@yourlab.org"
          />
        </label>
      </div>

      <p className="muted">
        The report carries the error code and reference, the app version, facts about this PC, and the
        last few hundred log lines with credentials, file paths and structures removed and your
        compound, target and project names replaced by tokens.{" "}
        <strong>No structure, SMILES or result file is sent</strong> unless you tick the box below.
      </p>

      <label className="row" style={{ gap: "0.5rem", alignItems: "center" }}>
        <input
          type="checkbox"
          checked={includeInputs}
          onChange={(e) => setIncludeInputs(e.target.checked)}
        />
        <span>
          Attach this job&apos;s input files — <strong>sends your structures</strong>. Only tick this if
          we have asked, and only for a compound you are willing to share.
        </span>
      </label>

      <div className="row" style={{ gap: "0.5rem", marginTop: "0.75rem" }}>
        <button type="button" className="secondary" onClick={() => setShowPreview((v) => !v)}>
          {showPreview ? "Hide what will be sent" : "Show exactly what will be sent"}
        </button>
        <button type="button" onClick={() => void send()} disabled={busy}>
          {busy ? "Sending…" : "Send"}
        </button>
        <button type="button" className="secondary" onClick={() => void saveToFile()} disabled={busy}>
          Save to a file instead
        </button>
        {onClose && (
          <button type="button" className="secondary" onClick={onClose}>
            Cancel
          </button>
        )}
      </div>

      {showPreview && preview && <PreviewBlock preview={preview} />}

      {error && (
        <p className="warn-text" role="alert">
          {error}
        </p>
      )}
      {result && !result.sent && result.reason && <p role="status">{result.reason}</p>}
    </div>
  );
}
