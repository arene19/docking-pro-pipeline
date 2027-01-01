/**
 * A configuration mistake in `.env` used to stop the container from starting, so the
 * lab met a dead page and the reason stayed in `docker compose logs`. The install now
 * comes up with the feature off and the reason in a banner (owner's call, 2027-01-01).
 */
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";
import { Layout } from "./Layout";
import type { DeployNotice } from "./api";

let deployNotices: DeployNotice[] = [];

vi.mock("./api", async (importOriginal) => {
  const real = await importOriginal<typeof import("./api")>();
  return {
    ...real,
    api: {
      ...real.api,
      productInfo: vi.fn().mockRejectedValue(new Error("not in this test")),
      runPreflight: vi.fn().mockRejectedValue(new Error("not in this test")),
      tierComparison: vi.fn().mockRejectedValue(new Error("not in this test")),
      pendingUsers: vi.fn().mockRejectedValue(new Error("not in this test")),
    },
  };
});

vi.mock("./state", async (importOriginal) => {
  const real = await importOriginal<typeof import("./state")>();
  return {
    ...real,
    useAppState: () => ({
      stationId: "demo",
      tierHint: "enterprise",
      productVersion: "1.0.4",
      identityEmail: null,
      requestLogin: vi.fn(),
      isSignedIn: true,
      jobRun: null,
      ssoEnabled: false,
      connectionLost: false,
      clearConnectionLost: vi.fn(),
      licenseStatus: null,
      deployNotices,
    }),
  };
});

const WEBHOOK: DeployNotice = {
  code: "webhook_secret_missing",
  severity: "error",
  message:
    "Webhooks are configured but cannot be sent: DOCKING_PRO_WEBHOOK_URL is set and " +
    "DOCKING_PRO_WEBHOOK_SECRET is empty, and an unsigned webhook is never sent.",
};

function show(notices: DeployNotice[]) {
  deployNotices = notices;
  render(
    <MemoryRouter>
      <Layout />
    </MemoryRouter>,
  );
}

describe("the deployment-problem banner", () => {
  it("shows what is off and how to fix it, as an alert", () => {
    show([WEBHOOK]);
    const banner = screen.getByTestId("deploy-notice");
    expect(banner.textContent).toContain("DOCKING_PRO_WEBHOOK_SECRET");
    expect(banner.getAttribute("role")).toBe("alert");
    expect(banner.getAttribute("data-code")).toBe("webhook_secret_missing");
  });

  it("shows nothing when the install is configured properly", () => {
    show([]);
    expect(screen.queryByTestId("deploy-notice")).toBeNull();
  });
});
