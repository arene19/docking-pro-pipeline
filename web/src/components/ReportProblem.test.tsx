/**
 * The report form.
 *
 * The first test here is a regression test for a bug that shipped and sat in
 * `main`: "What were you doing?" and "Your email" were bare <label> elements
 * with their controls as *siblings*. A <label> is inline by default, and
 * styles.css only makes labels block-level inside .row or .form-grid, neither
 * of which wraps this form — so each control came up beside its own label
 * text instead of under it.
 *
 * A DOM test cannot measure layout, so it cannot catch that directly. What it
 * can pin is the structure the correct layout depends on: the control nested
 * inside its label, within the .stacked-fields wrapper. If someone unnests
 * them, the old bug returns and this test fails.
 */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ReportProblem from "./ReportProblem";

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
  previewReport.mockResolvedValue({ size_bytes: 2048, name_map: {}, json: "{}" });
  // ReportSendResult uses `sent`; the Lambda's own wording stops at the route.
  sendReport.mockResolvedValue({ sent: true, ticket: "AR-1042" });
});

describe("the form's fields", () => {
  it("puts each control inside its own label, so it stacks under it", () => {
    render(<ReportProblem />);

    const what = screen.getByLabelText(/What were you doing/i);
    const email = screen.getByLabelText(/Your email/i);

    // Associated at all — this much was true even while the layout was wrong.
    expect(what).toBeInTheDocument();
    expect(email).toBeInTheDocument();

    // Nested, which is what actually stacks them. A sibling <label> is inline.
    expect(what.closest("label")).not.toBeNull();
    expect(email.closest("label")).not.toBeNull();

    // And inside the wrapper that gives them the full width of the card.
    expect(what.closest(".stacked-fields")).not.toBeNull();
    expect(email.closest(".stacked-fields")).not.toBeNull();
  });

  it("asks for nothing it does not need: both fields are optional", () => {
    render(<ReportProblem />);
    expect(screen.getByLabelText(/What were you doing/i)).not.toBeRequired();
    expect(screen.getByLabelText(/Your email/i)).not.toBeRequired();
  });
});

describe("what the form promises about privacy", () => {
  it("says plainly that no structure or result file is sent", () => {
    render(<ReportProblem />);
    expect(screen.getByText(/No structure, SMILES or result file is sent/i)).toBeInTheDocument();
  });

  it("leaves the attach-inputs box unticked", () => {
    render(<ReportProblem />);
    expect(screen.getByRole("checkbox")).not.toBeChecked();
  });

  it("sends nothing until Send is pressed", () => {
    render(<ReportProblem code="E2104" reference="7KQ-4F2" />);
    expect(sendReport).not.toHaveBeenCalled();
  });
});

describe("a report that is sent", () => {
  it("shows the ticket the endpoint gave it", async () => {
    render(<ReportProblem code="E2104" reference="7KQ-4F2" />);
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("AR-1042")).toBeInTheDocument();
  });

  it("carries the code and the reference it was opened with", async () => {
    render(<ReportProblem code="E2104" reference="7KQ-4F2" />);
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByText("AR-1042");
    // The prop is `reference`; the field on the wire is `ref`, which is what
    // the endpoint and the support tooling key on.
    expect(sendReport).toHaveBeenCalledWith(
      expect.objectContaining({ code: "E2104", ref: "7KQ-4F2" }),
    );
  });

  it("still thanks the user when the endpoint returns no ticket", async () => {
    sendReport.mockResolvedValue({ sent: true });
    render(<ReportProblem />);
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByRole("heading", { name: "Report sent" })).toBeInTheDocument();
  });
});

describe("a code that is already fixed", () => {
  it("says so before the user bothers writing anything", async () => {
    fixedIn.mockResolvedValue({ fixed_in: "1.0.6" });
    render(<ReportProblem code="E2104" />);
    expect(await screen.findByText(/Already fixed in version 1\.0\.6/i)).toBeInTheDocument();
  });

  it("does not block reporting when that check fails", async () => {
    fixedIn.mockRejectedValue(new Error("offline"));
    render(<ReportProblem code="E2104" />);
    expect(await screen.findByRole("button", { name: "Send" })).toBeEnabled();
  });
});
