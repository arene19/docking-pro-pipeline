/**
 * What a user sees when something fails.
 *
 * These assertions are the ones `tsc` and `vite build` cannot make: that the
 * code and the reference actually reach the screen, and that the Report button
 * carries them into the form. The support loop depends on a user being able to
 * read "E2104 · ref 7KQ-4F2" back to us over the phone.
 */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import ErrorNotice, { codedOf, errorText } from "./ErrorNotice";
import { ApiError, type CodedError } from "../api";

vi.mock("../api", async (importOriginal) => {
  const real = await importOriginal<typeof import("../api")>();
  return {
    ...real,
    api: {
      ...real.api,
      fixedIn: vi.fn().mockResolvedValue({ fixed_in: "" }),
      previewReport: vi.fn().mockResolvedValue({ size_bytes: 0, name_map: {}, json: "{}" }),
    },
  };
});

const coded: CodedError = {
  code: "E2104",
  title: "The receptor file could not be prepared",
  hint: "Check that the PDB has no alternate locations, then run preparation again.",
  ref: "7KQ-4F2",
  help_url: "https://docs.example.com/errors/E2104",
};

const codedFailure = () => new ApiError("prepare failed", 500, coded);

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
