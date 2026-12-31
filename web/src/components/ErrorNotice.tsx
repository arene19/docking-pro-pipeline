/**
 * One failure, shown the same way everywhere.
 *
 * Before this, a failed call became `e.message` in a red box: a sentence with
 * the code and ref glued on the end, and nothing to do about it. The support
 * loop the error catalogue (#73) and Report a problem (#74) were built for
 * needs the other half — the user has to be able to *see* the code and the
 * reference, and to hand them to us without typing them out.
 *
 * So a coded failure shows
 *
 *     E2104 · ref 7KQ-4F2
 *
 * with the catalogue's title and hint, and a **Report this problem** button
 * that opens the report form with both already filled in. Anything that is not
 * a coded failure — a network error, a plain string a page composed itself —
 * renders exactly as it did before, because a red box with a sentence in it is
 * still the right answer for those.
 */
import { useState } from "react";
import { ApiError, codedErrorLabel, type CodedError } from "../api";
import ReportProblem from "./ReportProblem";

type Props = {
  /** Whatever was caught or composed: an ApiError, an Error, a string, null. */
  error: unknown;
  /** Passed to the report, so a report about a run is tied to that run. */
  runId?: string;
  jobId?: string;
  /** Shown as a Dismiss button when given. */
  onDismiss?: () => void;
};

/** The coded body the server sent, when this failure carried one. */
export function codedOf(error: unknown): CodedError | null {
  return error instanceof ApiError && error.coded ? error.coded : null;
}

/** What to put in a red box when there is no coded body to show. */
export function errorText(error: unknown): string {
  if (error == null) return "";
  if (typeof error === "string") return error;
  if (error instanceof Error) return error.message;
  return String(error);
}

export default function ErrorNotice({ error, runId = "", jobId = "", onDismiss }: Props) {
  const coded = codedOf(error);

  if (error == null || (!coded && !errorText(error))) return null;

  if (!coded) {
    return <div className="error">{errorText(error)}</div>;
  }

  return (
    <CodedNotice
      key={`${coded.code}|${coded.ref}`}
      coded={coded}
      runId={runId}
      jobId={jobId}
      onDismiss={onDismiss}
    />
  );
}

/**
 * The state lives here, not in `ErrorNotice`: the pages mount `ErrorNotice` for
 * their whole life, so state kept there outlives the error and the next failure
 * would arrive with the last one's open report form. The key gives each failure
 * its own notice, and so its own form.
 */
function CodedNotice({
  coded,
  runId,
  jobId,
  onDismiss,
}: {
  coded: CodedError;
  runId: string;
  jobId: string;
  onDismiss?: () => void;
}) {
  const [reporting, setReporting] = useState(false);

  return (
    <>
      <div className="error" role="alert">
        <p style={{ margin: 0, fontWeight: 600 }}>{coded.title}</p>
        {coded.hint ? <p style={{ margin: "0.35rem 0 0" }}>{coded.hint}</p> : null}
        <p className="muted" style={{ margin: "0.35rem 0 0" }}>
          {/* The one string a user reads out to us on the phone. */}
          <code>{codedErrorLabel(coded)}</code>
        </p>
        <div className="row" style={{ gap: "0.5rem", marginTop: "0.6rem" }}>
          <button type="button" onClick={() => setReporting((v) => !v)}>
            {reporting ? "Cancel report" : "Report this problem"}
          </button>
          {coded.help_url ? (
            <a href={coded.help_url} target="_blank" rel="noreferrer noopener">
              What this means
            </a>
          ) : null}
          {onDismiss ? (
            <button type="button" className="secondary" onClick={onDismiss}>
              Dismiss
            </button>
          ) : null}
        </div>
      </div>
      {reporting && (
        <ReportProblem
          code={coded.code}
          reference={coded.ref}
          runId={runId}
          jobId={jobId}
          onClose={() => setReporting(false)}
        />
      )}
    </>
  );
}
