/**
 * What a user sees when something fails.
 *
 * These assertions are the ones `tsc` and `vite build` cannot make: that the
 * code and the reference actually reach the screen, and that the Report button
 * carries them into the form. The support loop depends on a user being able to
 * read "E2104 · ref 7KQ-4F2" back to us over the phone.
 */
import { useState } from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ErrorNotice, { codedOf, errorText } from "./ErrorNotice";
import { ApiError, type CodedError } from "../api";

// Module-level mocks, given their answers in beforeEach: vitest.config.ts sets
// `restoreMocks`, so an answer made inside the factory is not there to rely on.
const fixedIn = vi.fn();
const previewReport = vi.fn();
const sendReport = vi.fn();

vi.mock("../api", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api")>();
  return {
    ...real,
    api: {
      ...real.api,
      fixedIn: (...a: unknown[]) => fixedIn(...a),
      previewReport: (...a: unknown[]) => previewReport(...a),
      sendReport: (...a: unknown[]) => sendReport(...a),
    },
  };
});

beforeEach(() => {
  fixedIn.mockResolvedValue({ fixed_in: "" });
  previewReport.mockResolvedValue({ size_bytes: 0, name_map: {}, json: "{}" });
  sendReport.mockResolvedValue({ sent: true, ticket: "AR-1042" });
});

const coded: CodedError = {
  code: "E2104",
  title: "The receptor file could not be prepared",
  hint: "Check that the PDB has no alternate locations, then run preparation again.",
  ref: "7KQ-4F2",
  help_url: "https://docs.example.com/errors/E2104",
};

const codedFailure = () => new ApiError("prepare failed", 500, coded);

// A second, different failure: another code and another reference.
const otherCoded: CodedError = {
  code: "E3001",
  title: "The results could not be exported",
  hint: "Free some disk space, then export again.",
  ref: "9ZZ-0A1",
};

const otherFailure = () => new ApiError("export failed", 500, otherCoded);

/** How a page holds its error: Dismiss clears it, a later failure sets a new one. */
function Host({ next }: { next: unknown }) {
  const [error, setError] = useState<unknown>(codedFailure());
  return (
    <>
      <ErrorNotice error={error} onDismiss={() => setError(null)} />
      <button type="button" onClick={() => setError(next)}>
        fail again
      </button>
    </>
  );
}

describe("a coded failure", () => {
  it("shows the code and the reference, not just a sentence", () => {
    render(<ErrorNotice error={codedFailure()} />);
    expect(screen.getByText("E2104 \u00b7 ref 7KQ-4F2")).toBeInTheDocument();
    expect(screen.getByText(coded.title)).toBeInTheDocument();
    expect(screen.getByText(coded.hint)).toBeInTheDocument();
  });

  it("is announced, so a screen reader does not miss it", () => {
    render(<ErrorNotice error={codedFailure()} />);
    expect(screen.getByRole("alert")).toBeInTheDocument();
  });

  it("links to the catalogue entry when the code has one", () => {
    render(<ErrorNotice error={codedFailure()} />);
    expect(screen.getByRole("link", { name: "What this means" })).toHaveAttribute(
      "href",
      coded.help_url,
    );
  });

  it("opens the report form with the code and reference already in it", async () => {
    render(<ErrorNotice error={codedFailure()} />);
    expect(screen.queryByRole("heading", { name: "Report a problem" })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Report this problem" }));

    expect(screen.getByRole("heading", { name: "Report a problem" })).toBeInTheDocument();
    // Both have to arrive, or the report we receive cannot be tied to the failure.
    expect(screen.getByText("E2104")).toBeInTheDocument();
    expect(screen.getByText("7KQ-4F2")).toBeInTheDocument();
  });

  it("calls Dismiss only when asked to", async () => {
    const onDismiss = vi.fn();
    render(<ErrorNotice error={codedFailure()} onDismiss={onDismiss} />);
    expect(onDismiss).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(onDismiss).toHaveBeenCalledTimes(1);
  });
});

describe("anything that is not a coded failure", () => {
  it("still renders as a plain sentence, with no Report button", () => {
    render(<ErrorNotice error={new Error("The station list could not be reached.")} />);
    expect(screen.getByText("The station list could not be reached.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Report this problem" })).not.toBeInTheDocument();
  });

  it("renders a bare string the same way", () => {
    render(<ErrorNotice error="Dry-run failed: no ligands selected" />);
    expect(screen.getByText("Dry-run failed: no ligands selected")).toBeInTheDocument();
  });

  it("renders nothing at all for no error", () => {
    const { container } = render(<ErrorNotice error={null} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("renders nothing for an empty string, rather than an empty red box", () => {
    const { container } = render(<ErrorNotice error="" />);
    expect(container).toBeEmptyDOMElement();
  });
});

describe("the helpers the pages use", () => {
  it("codedOf returns the body only for an ApiError that carried one", () => {
    expect(codedOf(codedFailure())).toEqual(coded);
    expect(codedOf(new ApiError("plain", 500))).toBeNull();
    expect(codedOf(new Error("not an ApiError"))).toBeNull();
    expect(codedOf(null)).toBeNull();
  });

  it("errorText falls back sensibly", () => {
    expect(errorText("a string")).toBe("a string");
    expect(errorText(new Error("an error"))).toBe("an error");
    expect(errorText(null)).toBe("");
    expect(errorText(42)).toBe("42");
  });
});

describe("a failure that follows another", () => {
  // The pages keep one <ErrorNotice> mounted for as long as they are open, so
  // whatever it remembers about one failure is still there for the next.
  it("does not open a report form that was left open on the last one", async () => {
    render(<Host next={otherFailure()} />);
    await userEvent.click(screen.getByRole("button", { name: "Report this problem" }));
    expect(screen.getByRole("heading", { name: "Report a problem" })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "fail again" }));
    expect(screen.getByText("E3001 \u00b7 ref 9ZZ-0A1")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Report a problem" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Report this problem" })).toBeInTheDocument();
  });

  it("does not carry the report form over a plain-text failure either", async () => {
    const { rerender } = render(<ErrorNotice error={codedFailure()} />);
    await userEvent.click(screen.getByRole("button", { name: "Report this problem" }));

    rerender(<ErrorNotice error="The station list could not be reached." />);
    rerender(<ErrorNotice error={otherFailure()} />);

    expect(screen.queryByRole("heading", { name: "Report a problem" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Report this problem" })).toBeInTheDocument();
  });

  it("gives a failure that replaces another a fresh report form, not the last one's", async () => {
    const { rerender } = render(<ErrorNotice error={codedFailure()} />);
    await userEvent.click(screen.getByRole("button", { name: "Report this problem" }));
    await userEvent.type(screen.getByLabelText(/What were you doing/i), "It stopped when I pressed Run");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    // The precondition: the first failure's report really was sent.
    expect(await screen.findByRole("heading", { name: "Report sent" })).toBeInTheDocument();

    // The second failure replaces the first with no empty render in between.
    rerender(<ErrorNotice error={otherFailure()} />);
    expect(screen.getByText("E3001 \u00b7 ref 9ZZ-0A1")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Report sent" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Report a problem" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Report this problem" })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Report this problem" }));
    expect(screen.getByLabelText(/What were you doing/i)).toHaveValue("");
  });

  it("keeps an open report form when the same failure is shown again", async () => {
    const { rerender } = render(<ErrorNotice error={codedFailure()} />);
    await userEvent.click(screen.getByRole("button", { name: "Report this problem" }));
    await userEvent.type(screen.getByLabelText(/What were you doing/i), "It stopped when I pressed Run");

    // A page re-render hands over an equal failure: same code, same reference.
    rerender(<ErrorNotice error={codedFailure()} />);

    expect(screen.getByRole("heading", { name: "Report a problem" })).toBeInTheDocument();
    expect(screen.getByLabelText(/What were you doing/i)).toHaveValue("It stopped when I pressed Run");
  });
});
