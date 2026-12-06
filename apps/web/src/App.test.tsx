import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { buildApiUrl } from "./api/client";
import { getCsrfToken } from "./lib/csrf";
import { getPermissionsForRole, hasPermission } from "./lib/permissions";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function emptyResponse(status = 204): Response {
  return new Response(null, { status });
}

describe("CONVORA AI Web Authentication & Orgs (CNV-014)", () => {
  beforeEach(() => {
    window.history.pushState({}, "", "/");
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("buildApiUrl preserves absolute origin when configured and supports relative paths", () => {
    expect(buildApiUrl("/auth/login", "/api/v1")).toBe("/api/v1/auth/login");
    expect(buildApiUrl("/auth/login", "https://api.convora.example/api/v1/")).toBe(
      "https://api.convora.example/api/v1/auth/login",
    );
  });

  it("aligns RBAC permission matrix with backend ROLE_PERMISSIONS (manager lacks audit:read & users:write)", () => {
    expect(hasPermission("manager", "users:read")).toBe(true);
    expect(hasPermission("manager", "users:write")).toBe(false);
    expect(hasPermission("manager", "audit:read")).toBe(false);
    expect(hasPermission("admin", "audit:read")).toBe(true);
    expect(getPermissionsForRole("owner")).toContain("users:write");
  });

  it("redirects unauthenticated traffic to /login, signs in, and switches orgs via org.id (F-07 / P0-1)", async () => {
    const user = userEvent.setup();
    let authenticated = false;
    let activeOrgId = "org-1";
    let switchPayload: unknown = null;

    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/v1/me") && method === "GET") {
        if (!authenticated) {
          return jsonResponse({ error: { code: "unauthorized", message: "Unauthorized" } }, 401);
        }
        return jsonResponse({
          user_id: "u1",
          email: "alex@convora.ai",
          active_org_id: activeOrgId,
          role: activeOrgId === "org-1" ? "owner" : "admin",
          csrf_token: "csrf-1",
          email_verified_at: "2026-01-01T00:00:00Z",
          expires_at: "2026-01-08T00:00:00Z",
        });
      }

      if (url.endsWith("/api/v1/auth/login") && method === "POST") {
        authenticated = true;
        return jsonResponse({
          user_id: "u1",
          email: "alex@convora.ai",
          active_org_id: activeOrgId,
          role: "owner",
          csrf_token: "csrf-1",
          expires_at: "2026-01-08T00:00:00Z",
        });
      }

      if (url.endsWith("/api/v1/orgs") && method === "GET") {
        return jsonResponse([
          {
            id: "org-1",
            name: "Acme Sales",
            industry: "saas",
            plan: "starter",
            status: "active",
            role: "owner",
            membership_status: "active",
            created_at: "2026-01-01T00:00:00Z",
            updated_at: "2026-01-01T00:00:00Z",
          },
          {
            id: "org-2",
            name: "Beta Corp",
            industry: "fintech",
            plan: "growth",
            status: "active",
            role: "admin",
            membership_status: "active",
            created_at: "2026-01-01T00:00:00Z",
            updated_at: "2026-01-01T00:00:00Z",
          },
        ]);
      }

      if (url.endsWith("/api/v1/auth/switch-org") && method === "POST") {
        switchPayload = JSON.parse(String(init?.body ?? "{}"));
        activeOrgId = (switchPayload as { org_id: string }).org_id;
        return jsonResponse({
          user_id: "u1",
          email: "alex@convora.ai",
          active_org_id: activeOrgId,
          role: "admin",
          csrf_token: "csrf-2",
          expires_at: "2026-01-08T00:00:00Z",
        });
      }

      return jsonResponse({ error: { code: "not_found", message: "Not found" } }, 404);
    });

    window.history.pushState({}, "", "/dashboard");
    render(<App />);

    await screen.findByRole("heading", { name: /Sign in to your workspace/i });
    await user.type(screen.getByLabelText("Work email"), "alex@convora.ai");
    await user.type(screen.getByLabelText("Password"), "CorrectHorseBattery!2026");
    await user.click(screen.getByRole("button", { name: /Sign in/i }));

    await screen.findByText(/Email address verified\./i);
    expect(screen.getAllByText("alex@convora.ai").length).toBeGreaterThan(0);

    const orgSelect = await screen.findByLabelText("Active organization");
    await user.selectOptions(orgSelect, "org-2");

    await waitFor(() => {
      expect(switchPayload).toEqual({ org_id: "org-2" });
    });
    expect(fetchMock).toHaveBeenCalled();
  });

  it("handles 204 No Content on password reset confirmation without crashing (F-02 / P0-2)", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({ error: { code: "unauthorized", message: "Unauthorized" } }, 401);
      }
      if (url.endsWith("/api/v1/auth/password-reset/confirm") && init?.method === "POST") {
        return emptyResponse(204);
      }
      return jsonResponse({}, 404);
    });

    window.history.pushState({}, "", "/reset-password?token=reset-token-123");
    render(<App />);

    await screen.findByRole("heading", { name: /Choose a new password/i });
    await user.type(screen.getByLabelText("New password"), "NewSecurePassword!2026");
    await user.type(screen.getByLabelText("Confirm new password"), "NewSecurePassword!2026");
    await user.click(screen.getByRole("button", { name: /Update password/i }));

    await screen.findByText("Password updated");
    expect(screen.getByText(/All active sessions have been signed out/i)).toBeInTheDocument();
  });

  it("gates invitations query for manager on /settings/team and avoids 403 invite fetch (P1-1 / P2-1)", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user_id: "u-mgr",
          email: "mgr@convora.ai",
          active_org_id: "org-1",
          role: "manager",
          csrf_token: "csrf-mgr",
          email_verified_at: "2026-01-01T00:00:00Z",
          expires_at: "2026-01-08T00:00:00Z",
        });
      }
      if (url.endsWith("/api/v1/orgs")) {
        return jsonResponse([
          {
            id: "org-1",
            name: "Acme Sales",
            industry: "saas",
            plan: "starter",
            status: "active",
            role: "manager",
            membership_status: "active",
            created_at: "2026-01-01T00:00:00Z",
            updated_at: "2026-01-01T00:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/api/v1/org/members")) {
        return jsonResponse([
          {
            id: "m1",
            org_id: "org-1",
            user_id: "u-mgr",
            email: "mgr@convora.ai",
            role: "manager",
            status: "active",
            created_at: "2026-01-01T00:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/api/v1/org/invitations")) {
        throw new Error("Manager must not request GET /api/v1/org/invitations");
      }
      return jsonResponse({}, 404);
    });

    window.history.pushState({}, "", "/settings/team");
    render(<App />);

    await screen.findByRole("heading", { name: /Team & Invitations/i });
    expect(screen.getAllByText("mgr@convora.ai").length).toBeGreaterThan(0);
    expect(screen.queryByRole("heading", { name: /Invite a team member/i })).not.toBeInTheDocument();
    expect(fetchMock).not.toHaveBeenCalledWith(
      expect.stringContaining("/api/v1/org/invitations"),
      expect.anything(),
    );
  });

  it("renders ForbiddenPage on unauthorized manager navigation to /settings/audit", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user_id: "u-mgr",
          email: "mgr@convora.ai",
          active_org_id: "org-1",
          role: "manager",
          csrf_token: "csrf-mgr",
          email_verified_at: "2026-01-01T00:00:00Z",
          expires_at: "2026-01-08T00:00:00Z",
        });
      }
      if (url.endsWith("/api/v1/orgs")) {
        return jsonResponse([
          {
            id: "org-1",
            name: "Acme Sales",
            industry: "saas",
            plan: "starter",
            status: "active",
            role: "manager",
            membership_status: "active",
            created_at: "2026-01-01T00:00:00Z",
            updated_at: "2026-01-01T00:00:00Z",
          },
        ]);
      }
      return jsonResponse({}, 404);
    });

    window.history.pushState({}, "", "/settings/audit");
    render(<App />);

    await screen.findByRole("heading", { name: /Access denied/i });
    expect(screen.getByText(/Missing permission: audit:read/i)).toBeInTheDocument();
  });

  it("supports owner workflows across team, security logout-all, and 404", async () => {
    const user = userEvent.setup();
    let logoutAllCalled = false;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user_id: "u-own",
          email: "owner@convora.ai",
          active_org_id: "org-1",
          role: "owner",
          csrf_token: "csrf-own",
          email_verified_at: "2026-01-01T00:00:00Z",
          expires_at: "2026-01-08T00:00:00Z",
        });
      }
      if (url.endsWith("/api/v1/orgs") && method === "GET") {
        return jsonResponse([
          {
            id: "org-1",
            name: "Acme Sales",
            industry: "saas",
            plan: "starter",
            status: "active",
            role: "owner",
            membership_status: "active",
            created_at: "2026-01-01T00:00:00Z",
            updated_at: "2026-01-01T00:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/api/v1/org/members")) {
        return jsonResponse([
          {
            id: "m-owner",
            org_id: "org-1",
            user_id: "u-own",
            email: "owner@convora.ai",
            role: "owner",
            status: "active",
            created_at: "2026-01-01T00:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/api/v1/org/invitations")) {
        return jsonResponse([
          {
            id: "inv-1",
            org_id: "org-1",
            email: "rep@convora.ai",
            role: "sales",
            status: "pending",
            expires_at: "2026-01-08T00:00:00Z",
            created_at: "2026-01-01T00:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/api/v1/me/mfa") && method === "GET") {
        return jsonResponse({
          enabled: false,
          recovery_codes_remaining: 0,
          step_up_verified: false,
        });
      }
      if (url.endsWith("/api/v1/auth/logout-all") && method === "POST") {
        logoutAllCalled = true;
        return emptyResponse(204);
      }
      return jsonResponse({}, 404);
    });

    window.history.pushState({}, "", "/settings/team");
    const firstRender = render(<App />);
    await screen.findByText("Last owner");
    expect(screen.getByText("rep@convora.ai")).toBeInTheDocument();
    expect(screen.getAllByRole("option", { name: "owner" }).length).toBeGreaterThan(0);
    firstRender.unmount();

    window.history.pushState({}, "", "/settings/security");
    const secRender = render(<App />);
    await screen.findByRole("heading", { name: /Account Security & MFA/i });
    expect(await screen.findByText("Authenticator App (TOTP MFA)")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Revoke all sessions/i }));
    await waitFor(() => expect(logoutAllCalled).toBe(true));
    secRender.unmount();

    window.history.pushState({}, "", "/unknown-route");
    render(<App />);
    await screen.findByRole("heading", { name: /Page not found/i });
  });

  it("B-04 MFA: enforces login & invite-accept challenges, renders local QR, and syncs /me (CNV-015)", async () => {
    const user = userEvent.setup();
    let mfaDone = false;
    let mfaEnabled = false;
    const demoKey = ["JBSWY3DP", "EHPK3PXP"].join("");

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";
      const hdrs = new Headers(init?.headers);

      if (url.endsWith("/api/v1/auth/login") && method === "POST") {
        return jsonResponse({
          user_id: "u-mfa",
          email: "mfa@acme.example",
          active_org_id: "org-mfa",
          role: "owner",
          csrf_token: "pending-mfa-csrf",
          expires_at: "2026-12-20T00:00:00Z",
          mfa_required: true,
          mfa_verified: false,
        });
      }
      if (url.endsWith("/api/v1/invitations/accept") && method === "POST") {
        return jsonResponse({
          user_id: "u-mfa",
          email: "mfa@acme.example",
          active_org_id: "org-mfa",
          role: "sales",
          csrf_token: "pending-mfa-csrf",
          expires_at: "2026-12-20T00:00:00Z",
          mfa_required: true,
          mfa_verified: false,
        });
      }
      if (url.endsWith("/api/v1/auth/mfa/verify") && method === "POST") {
        expect(hdrs.get("X-CSRF-Token")).toBe("pending-mfa-csrf");
        mfaDone = true;
        return jsonResponse({
          user_id: "u-mfa",
          email: "mfa@acme.example",
          active_org_id: "org-mfa",
          role: "owner",
          csrf_token: "verified-mfa-csrf",
          expires_at: "2026-12-20T00:00:00Z",
          mfa_required: false,
          mfa_verified: true,
        });
      }
      if (url.endsWith("/api/v1/me") && method === "GET") {
        if (!mfaDone) {
          return jsonResponse(
            { status: 401, title: "401", detail: "No cookie", type: "about:blank" },
            401,
          );
        }
        return jsonResponse({
          user_id: "u-mfa",
          email: "mfa@acme.example",
          email_verified_at: "2026-12-06T00:00:00Z",
          active_org_id: "org-mfa",
          role: "owner",
          csrf_token: "verified-mfa-csrf",
          expires_at: "2026-12-20T00:00:00Z",
          mfa_enabled: mfaEnabled,
          mfa_verified: true,
        });
      }
      if (url.endsWith("/api/v1/orgs") && method === "GET") {
        return jsonResponse([
          {
            id: "org-mfa",
            name: "MFA Security Co",
            industry: "saas",
            status: "active",
            plan: "free",
            role: "owner",
            membership_status: "active",
            created_at: "2026-01-01T00:00:00Z",
            updated_at: "2026-01-01T00:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/api/v1/me/mfa") && method === "GET") {
        return jsonResponse({
          enabled: mfaEnabled,
          recovery_codes_remaining: mfaEnabled ? 2 : 0,
          step_up_verified: mfaEnabled,
        });
      }
      if (url.endsWith("/api/v1/me/mfa/enroll") && method === "POST") {
        return jsonResponse({
          secret: demoKey,
          otpauth_uri: `otpauth://totp/CONVORA:mfa@acme.example?secret=${demoKey}`,
          key_id: "dek-v1",
        });
      }
      if (url.endsWith("/api/v1/me/mfa/confirm") && method === "POST") {
        mfaEnabled = true;
        return jsonResponse({
          recovery_codes: ["ABCD-EFGH", "JKLM-NPQR"],
        });
      }
      return jsonResponse({ detail: "Not mocked" }, 404);
    });

    window.history.pushState({}, "", "/login");
    const loginRender = render(<App />);

    await user.type(await screen.findByLabelText(/work email/i), "mfa@acme.example");
    await user.type(screen.getByLabelText(/password/i), "LongSecureTestPassword!2026");
    await user.click(screen.getByRole("button", { name: /^sign in$/i }));

    const codeInput = await screen.findByLabelText(/verification or recovery code/i);
    await user.type(codeInput, "123456");
    await user.click(screen.getByRole("button", { name: /verify & continue/i }));

    expect(await screen.findByRole("heading", { name: "MFA Security Co" })).toBeInTheDocument();
    expect(getCsrfToken()).toBe("verified-mfa-csrf");
    expect(screen.getByText("Configure MFA")).toBeInTheDocument();

    await user.click(screen.getByRole("link", { name: /security & mfa/i }));
    await user.click(await screen.findByRole("button", { name: /set up authenticator app/i }));
    expect(await screen.findByText(demoKey)).toBeInTheDocument();
    await waitFor(() => {
      const qrImg = screen.getByAltText("Authenticator TOTP QR code") as HTMLImageElement;
      expect(qrImg.src).toMatch(/^data:image\/png;base64,/);
    });

    await user.type(screen.getByLabelText(/enter 6-digit verification code/i), "654321");
    await user.click(screen.getByRole("button", { name: /verify & enable mfa/i }));
    expect(await screen.findByText("ABCD-EFGH")).toBeInTheDocument();

    await user.click(screen.getByRole("link", { name: /^Dashboard$/i }));
    expect(await screen.findByText("MFA enabled")).toBeInTheDocument();
    loginRender.unmount();

    // P0-3: AcceptInvitePage renders MFA verification step when session.mfa_required=true
    mfaDone = false;
    window.history.pushState({}, "", "/accept-invite?token=invite-mfa-tok");
    render(<App />);
    await user.type(await screen.findByLabelText(/Set account password/i), "ExistingPassword!2026");
    await user.click(screen.getByRole("button", { name: /Accept invitation/i }));

    const inviteCode = await screen.findByLabelText(/Verification or recovery code/i);
    await user.type(inviteCode, "654321");
    await user.click(screen.getByRole("button", { name: /Verify & enter workspace/i }));
    expect(await screen.findByRole("heading", { name: "MFA Security Co" })).toBeInTheDocument();
  });
});
