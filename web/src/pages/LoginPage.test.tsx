/**
 * A refused licence key used to be a dead page (the container restarted in a loop); the
 * install now starts as Academic, and the first screen a lab owner sees is this one.
 * It has to say why (tier test 6.05, 6.06).
 */
import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { LoginPage } from "./LoginPage";
import type { LicenseStatus } from "../api";
import { setSignOutNotice } from "../signOutNotice";

let licenseStatus: LicenseStatus | null = null;

vi.mock("../state", async (importOriginal) => {
  const real = await importOriginal<typeof import("../state")>();
  return {
    ...real,
    useAppState: () => ({
      ssoEnabled: false,
      ssoProviders: [],
      apiKeyRequired: true,
      exchangeDesktopAuthCode: vi.fn(),
      identityEmail: null,
      signOut: vi.fn(),
      cancelLogin: vi.fn(),
      authError: null,
      clearAuthError: vi.fn(),
      switchApiKey: vi.fn(),
      licenseStatus,
    }),
  };
});

const REFUSED: LicenseStatus = {
  state: "invalid",
  severity: "error",
  message:
    "License not accepted: the license key's signature does not match this product (wrong or edited key). Running as Academic.",
};

describe("LoginPage licence notice", () => {
  it("shows why a refused licence key was refused, before the API key is typed", () => {
    licenseStatus = REFUSED;
    render(<LoginPage />);
    const notice = screen.getByTestId("login-license-notice");
    expect(notice).toHaveTextContent("License problem");
    expect(notice).toHaveTextContent("signature does not match");
    // The API-key form is still there: the licence problem does not block the app.
    expect(screen.getByText("Log in with API key")).toBeInTheDocument();
  });

  it("shows nothing for a good licence, a warning or no status at all", () => {
    for (const status of [
      null,
      { state: "valid", severity: "ok", message: "" } as LicenseStatus,
      { state: "maintenance_expired", severity: "warning", message: "Updates ended." } as LicenseStatus,
    ]) {
      licenseStatus = status;
      const { unmount } = render(<LoginPage />);
      expect(screen.queryByTestId("login-license-notice")).toBeNull();
      unmount();
    }
  });
});

describe("LoginPage sign-out notice", () => {
  it("shows a notice left by sign-out once, then not again (KNOWN-PROBLEMS #15)", () => {
    licenseStatus = null;
    setSignOutNotice("Signed out, but the saved login could not be removed: denied");
    const first = render(<LoginPage />);
    expect(screen.getByTestId("login-signout-notice")).toHaveTextContent("could not be removed: denied");
    first.unmount();
    render(<LoginPage />);
    expect(screen.queryByTestId("login-signout-notice")).toBeNull();
  });
});
