import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App";
import { buildApiUrl } from "./api/client";
import { AuthContext, type AuthContextValue } from "./features/auth/auth-context";
import { getCsrfToken } from "./lib/csrf";
import { getPermissionsForRole, hasPermission } from "./lib/permissions";
import { OnboardingWizardPage } from "./pages/onboarding/OnboardingWizardPage";
import { ProductsPage } from "./pages/products/ProductsPage";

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
    const user = userEvent.setup({ delay: null });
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

      if (url.includes("/api/v1/analytics/summary") && method === "GET") {
        return jsonResponse({
          org_id: activeOrgId,
          from_date: null,
          to_date: null,
          branch_id: null,
          conversations_count: 0,
          leads_count: 0,
          open_tasks_count: 0,
          overdue_tasks_count: 0,
          tickets_count: 0,
          leads_by_stage: {},
          has_any_data: false,
        });
      }

      if (url.endsWith("/api/v1/org/branches") && method === "GET") {
        return jsonResponse([]);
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
    expect(await screen.findByText("No data yet")).toBeInTheDocument();

    const orgSelect = await screen.findByLabelText("Active organization");
    await user.selectOptions(orgSelect, "org-2");

    await waitFor(() => {
      expect(switchPayload).toEqual({ org_id: "org-2" });
    });
    expect(fetchMock).toHaveBeenCalled();
  });

  it("handles 204 No Content on password reset confirmation without crashing (F-02 / P0-2)", async () => {
    const user = userEvent.setup({ delay: null });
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
    const user = userEvent.setup({ delay: null });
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
    await screen.findByRole("heading", { name: /Account Security & MFA/i }, { timeout: 5000 });
    expect(await screen.findByText("Authenticator App (TOTP MFA)")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Revoke all sessions/i }));
    await waitFor(() => expect(logoutAllCalled).toBe(true));
    secRender.unmount();

    window.history.pushState({}, "", "/unknown-route");
    render(<App />);
    await screen.findByRole("heading", { name: /Page not found/i });
  });

  it("B-04 MFA: enforces login challenge, renders local QR, and syncs /me (CNV-015)", async () => {
    const user = userEvent.setup({ delay: null });
    let mfaDone = false;
    let mfaEnabled = false;
    const demoKey = ["JBSWY3DP", "EHPK3PXP"].join("");

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";
      const hdrs = new Headers(init?.headers);

      if (url.endsWith("/api/v1/ready")) {
        return jsonResponse({ status: "ready", database: "ok" });
      }
      if (url.includes("/api/v1/analytics/summary")) {
        return jsonResponse({
          org_id: "org-mfa",
          from_date: null,
          to_date: null,
          branch_id: null,
          conversations_count: 0,
          leads_count: 0,
          open_tasks_count: 0,
          overdue_tasks_count: 0,
          tickets_count: 0,
          leads_by_stage: {},
          has_any_data: false,
        });
      }
      if (url.endsWith("/api/v1/org/branches")) {
        return jsonResponse([]);
      }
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
    render(<App />);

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
  });

  it("P0-3 / B-04 MFA: enforces invite-accept MFA challenge cleanly (CNV-015)", async () => {
    const user = userEvent.setup({ delay: null });
    let mfaDone = false;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";
      const hdrs = new Headers(init?.headers);

      if (url.endsWith("/api/v1/ready")) {
        return jsonResponse({ status: "ready", database: "ok" });
      }
      if (url.includes("/api/v1/analytics/summary")) {
        return jsonResponse({
          org_id: "org-mfa",
          from_date: null,
          to_date: null,
          branch_id: null,
          conversations_count: 0,
          leads_count: 0,
          open_tasks_count: 0,
          overdue_tasks_count: 0,
          tickets_count: 0,
          leads_by_stage: {},
          has_any_data: false,
        });
      }
      if (url.endsWith("/api/v1/org/branches")) {
        return jsonResponse([]);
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
          mfa_enabled: true,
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
      return jsonResponse({ detail: "Not mocked" }, 404);
    });

    window.history.pushState({}, "", "/accept-invite?token=invite-mfa-tok");
    render(<App />);
    await user.type(await screen.findByLabelText(/Set account password/i), "ExistingPassword!2026");
    await user.click(screen.getByRole("button", { name: /Accept invitation/i }));

    const inviteCode = await screen.findByLabelText(/Verification or recovery code/i);
    await user.type(inviteCode, "654321");
    await user.click(screen.getByRole("button", { name: /Verify & enter workspace/i }));
    expect(await screen.findByRole("heading", { name: "MFA Security Co" })).toBeInTheDocument();
  });

  it("displays active org template snapshot, product schema preview, and applies another template (CNV-016)", async () => {
    const user = userEvent.setup({ delay: null });
    let activeSlug = "general";
    let appliedPayload: Record<string, unknown> | null = null;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/v1/me") && method === "GET") {
        return jsonResponse({
          user_id: "u-tpl",
          email: "owner@motors.example",
          active_org_id: "org-tpl",
          role: "owner",
          csrf_token: "csrf-tpl",
          email_verified_at: "2026-12-06T00:00:00Z",
          expires_at: "2026-12-20T00:00:00Z",
        });
      }
      if (url.endsWith("/api/v1/orgs") && method === "GET") {
        return jsonResponse([
          {
            id: "org-tpl",
            name: "Motors Group",
            industry: activeSlug,
            plan: "free",
            status: "active",
            role: "owner",
            membership_status: "active",
            created_at: "2026-12-06T00:00:00Z",
            updated_at: "2026-12-06T00:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/api/v1/org") && method === "GET") {
        return jsonResponse({
          id: "org-tpl",
          name: "Motors Group",
          industry: activeSlug,
          plan: "free",
          status: "active",
          role: "owner",
          created_at: "2026-12-06T00:00:00Z",
          updated_at: "2026-12-06T00:00:00Z",
        });
      }
      if (url.endsWith("/api/v1/industry-templates") && method === "GET") {
        return jsonResponse([
          {
            id: "tpl-1",
            slug: "general",
            version: "1.0.0",
            name: "General Business",
            description: "Default workspace template.",
            support_class: "class_a",
            schema_version: "2026-01",
            intent_count: 5,
            product_field_count: 2,
          },
          {
            id: "tpl-2",
            slug: "car_showroom",
            version: "1.0.0",
            name: "Car Showroom",
            description: "Automotive showroom template.",
            support_class: "class_a",
            schema_version: "2026-01",
            intent_count: 8,
            product_field_count: 8,
          },
          {
            id: "tpl-3",
            slug: "healthcare_admin",
            version: "1.0.0",
            name: "Healthcare Administration",
            description: "Class B regulated admin scheduling template.",
            support_class: "class_b",
            schema_version: "2026-01",
            intent_count: 2,
            product_field_count: 3,
            compliance_notice: "Class E regulated vertical: no diagnosis or triage.",
          },
        ]);
      }
      if (url.endsWith("/api/v1/org/template") && method === "GET") {
        const isCar = activeSlug === "car_showroom";
        const schema = isCar
          ? {
              type: "object",
              properties: {
                make: { type: "string", title: "Make" },
                fuel: { type: "string", title: "Fuel Type", enum: ["petrol", "ev"] },
              },
              required: ["make", "fuel"],
            }
          : {
              type: "object",
              properties: {
                sku: { type: "string", title: "SKU" },
              },
              required: ["sku"],
            };
        const def = {
          schema_version: "2026-01",
          slug: activeSlug,
          version: "1.0.0",
          name: isCar ? "Car Showroom" : "General Business",
          description: "Template definition",
          support_class: "class_a",
          compliance_notice: null,
          intents: [],
          product_schema: schema,
          entity_types: [],
          pipeline_stages: [],
          disclaimers: [],
        };
        return jsonResponse({
          org_id: "org-tpl",
          template_slug: activeSlug,
          template_version: "1.0.0",
          latest_available_version: isCar ? "2.0.0" : "1.0.0",
          upgrade_available: isCar,
          template_snapshot: def,
          effective_template: def,
          effective_product_schema: schema,
          custom_overrides: {},
          updated_at: "2026-12-06T00:00:00Z",
        });
      }
      if (url.endsWith("/api/v1/org/template/apply") && method === "POST") {
        const parsed = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
        appliedPayload = parsed;
        activeSlug = String(parsed.slug);
        const schema = {
          type: "object",
          properties: {
            make: { type: "string", title: "Make" },
            fuel: { type: "string", title: "Fuel Type", enum: ["petrol", "ev"] },
          },
          required: ["make", "fuel"],
        };
        const def = {
          schema_version: "2026-01",
          slug: activeSlug,
          version: "1.0.0",
          name: "Car Showroom",
          description: "Automotive showroom template.",
          support_class: "class_a",
          compliance_notice: null,
          intents: [],
          product_schema: schema,
          entity_types: [],
          pipeline_stages: [],
          disclaimers: [],
        };
        return jsonResponse({
          org_id: "org-tpl",
          template_slug: activeSlug,
          template_version: "1.0.0",
          latest_available_version: "2.0.0",
          upgrade_available: true,
          template_snapshot: def,
          effective_template: def,
          effective_product_schema: schema,
          custom_overrides: {},
          updated_at: "2026-12-06T00:00:00Z",
        });
      }
      return jsonResponse({ detail: "Not mocked" }, 404);
    });

    window.history.pushState({}, "", "/settings/org");
    render(<App />);

    await screen.findByRole("heading", { name: /Industry Template & Snapshot/i });
    expect(await screen.findByText("SKU")).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: /Open 7-Step Business Onboarding Wizard/i }),
    ).toBeInTheDocument();

    const selector = await screen.findByLabelText("Industry template selector");
    await user.selectOptions(selector, "car_showroom");
    await user.click(screen.getByRole("button", { name: /Apply industry template/i }));

    await waitFor(() => {
      expect(appliedPayload).toEqual({ slug: "car_showroom", preserve_overrides: true });
    });
    expect(await screen.findByText(/Active tenant snapshot updated/i)).toBeInTheDocument();
    expect(await screen.findByText("Fuel Type")).toBeInTheDocument();
    expect(await screen.findByText(/Upgrade available: v2\.0\.0/i)).toBeInTheDocument();

    // Selecting regulated Class B vertical previews compliance notice before applying.
    await user.selectOptions(selector, "healthcare_admin");
    expect(
      await screen.findByText(/Class E regulated vertical: no diagnosis or triage\./i),
    ).toBeInTheDocument();
  });

  it("enforces read-only template state for manager role on /settings/org", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user_id: "u-mgr",
          email: "mgr@motors.example",
          active_org_id: "org-mgr",
          role: "manager",
          csrf_token: "csrf-mgr",
          email_verified_at: "2026-12-06T00:00:00Z",
          expires_at: "2026-12-20T00:00:00Z",
        });
      }
      if (url.endsWith("/api/v1/orgs")) {
        return jsonResponse([
          {
            id: "org-mgr",
            name: "Managed Motors",
            industry: "banking_support",
            plan: "free",
            status: "active",
            role: "manager",
            membership_status: "active",
            created_at: "2026-12-06T00:00:00Z",
            updated_at: "2026-12-06T00:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/api/v1/org")) {
        return jsonResponse({
          id: "org-mgr",
          name: "Managed Motors",
          industry: "banking_support",
          plan: "free",
          status: "active",
          role: "manager",
          created_at: "2026-12-06T00:00:00Z",
          updated_at: "2026-12-06T00:00:00Z",
        });
      }
      if (url.endsWith("/api/v1/industry-templates")) {
        return jsonResponse([
          {
            id: "tpl-bank",
            slug: "banking_support",
            version: "1.0.0",
            name: "Banking Support",
            description: "Class B regulated banking FAQ template.",
            support_class: "class_b",
            schema_version: "2026-01",
            intent_count: 2,
            product_field_count: 3,
            compliance_notice: "Class E regulated banking notice.",
          },
        ]);
      }
      if (url.endsWith("/api/v1/org/template")) {
        const schema = {
          type: "object",
          properties: { product_category: { type: "string", title: "Product Category" } },
          required: ["product_category"],
        };
        const def = {
          schema_version: "2026-01",
          slug: "banking_support",
          version: "1.0.0",
          name: "Banking Support",
          description: "Class B regulated banking FAQ template.",
          support_class: "class_b",
          compliance_notice: "Class E regulated banking notice.",
          intents: [],
          product_schema: schema,
          entity_types: [],
          pipeline_stages: [],
          disclaimers: [
            {
              code: "no_financial_advice",
              severity: "compliance",
              text: "General informational response only; not financial advice.",
            },
          ],
        };
        return jsonResponse({
          org_id: "org-mgr",
          template_slug: "banking_support",
          template_version: "1.0.0",
          latest_available_version: "1.0.0",
          upgrade_available: false,
          template_snapshot: def,
          effective_template: def,
          effective_product_schema: schema,
          custom_overrides: {},
          updated_at: "2026-12-06T00:00:00Z",
        });
      }
      return jsonResponse({}, 404);
    });

    window.history.pushState({}, "", "/settings/org");
    render(<App />);

    expect(
      await screen.findByText(/General informational response only; not financial advice\./i),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/only owners or admins can apply or upgrade industry templates\./i),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Industry template selector")).toBeDisabled();
    expect(screen.queryByRole("button", { name: /Apply industry template/i })).not.toBeInTheDocument();
  });

  it("renders /products with template-driven fields and creates & deletes product items (CNV-018)", async () => {
    const user = userEvent.setup({ delay: null });
    let createdProductBody: Record<string, unknown> | null = null;
    const productsList: Array<Record<string, unknown>> = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/v1/ready")) {
        return jsonResponse({ status: "ready", database: "ok" });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user_id: "u-cat",
          email: "owner@showroom.example",
          active_org_id: "org-cat",
          role: "owner",
          csrf_token: "csrf-cat",
          email_verified_at: "2026-12-06T00:00:00Z",
          expires_at: "2026-12-20T00:00:00Z",
        });
      }
      if (url.endsWith("/api/v1/orgs")) {
        return jsonResponse([
          {
            id: "org-cat",
            name: "Apex Motors",
            industry: "car_showroom",
            plan: "free",
            status: "active",
            role: "owner",
            membership_status: "active",
            created_at: "2026-12-06T00:00:00Z",
            updated_at: "2026-12-06T00:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/api/v1/org/template")) {
        const schema = {
          type: "object",
          properties: {
            make: { type: "string", title: "Make" },
            fuel: { type: "string", title: "Fuel Type", enum: ["petrol", "hybrid", "ev"] },
          },
          required: ["make", "fuel"],
        };
        return jsonResponse({
          org_id: "org-cat",
          template_slug: "car_showroom",
          template_version: "1.0.0",
          latest_available_version: "1.0.0",
          upgrade_available: false,
          template_snapshot: { name: "Car Showroom", slug: "car_showroom", support_class: "class_a", product_schema: schema, intents: [], entity_types: [], pipeline_stages: [], disclaimers: [] },
          effective_template: { name: "Car Showroom", slug: "car_showroom", support_class: "class_a", product_schema: schema, intents: [], entity_types: [], pipeline_stages: [], disclaimers: [] },
          effective_product_schema: schema,
          custom_overrides: {},
          updated_at: "2026-12-06T00:00:00Z",
        });
      }
      if (url.includes("/api/v1/products") && method === "GET") {
        return jsonResponse({ items: productsList, total: productsList.length, limit: 100, offset: 0 });
      }
      if (url.endsWith("/api/v1/products") && method === "POST") {
        const parsed = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
        createdProductBody = parsed;
        const item = {
          id: "prod-1",
          org_id: "org-cat",
          kind: parsed.kind,
          sku: parsed.sku,
          name: parsed.name,
          description: parsed.description ?? "",
          attributes: parsed.attributes ?? {},
          price: parsed.price,
          currency: parsed.currency ?? "USD",
          status: parsed.status ?? "active",
          created_by: "u-cat",
          created_at: "2026-12-06T00:00:00Z",
          updated_at: "2026-12-06T00:00:00Z",
        };
        productsList.push(item);
        return jsonResponse(item, 201);
      }
      if (url.includes("/api/v1/offers") && method === "GET") {
        return jsonResponse([]);
      }
      if (url.endsWith("/api/v1/products/prod-1") && method === "DELETE") {
        productsList.splice(0, productsList.length);
        return emptyResponse(204);
      }
      return jsonResponse({}, 404);
    });

    window.history.pushState({}, "", "/products");
    render(<App />);

    await screen.findByRole("heading", { name: /Products, Services & Offers/i });
    expect(screen.getByText(/CSV Bulk Import: Not yet available/i)).toBeInTheDocument();

    await user.type(screen.getByLabelText("SKU (unique per org)"), "CAR-EV-1");
    await user.type(screen.getByLabelText("Product / service name"), "Ioniq 5");
    await user.clear(screen.getByLabelText("Price"));
    await user.type(screen.getByLabelText("Price"), "45000");
    await user.type(screen.getByLabelText("Make *"), "Hyundai");
    await user.selectOptions(screen.getByLabelText("Fuel Type *"), "ev");
    await user.click(screen.getByRole("button", { name: /Create catalogue item/i }));

    await waitFor(() => {
      expect(createdProductBody?.sku).toBe("CAR-EV-1");
    });
    expect(await screen.findByText(/Saved authoritative entry/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /^Delete$/i }));
    await screen.findByText(/Confirm Product Deletion/i);
    await user.click(screen.getByRole("button", { name: /Confirm Delete/i }));
    await waitFor(() => expect(screen.queryByText("Ioniq 5")).not.toBeInTheDocument());
  });

  it("creates and pauses time-bound offers on /products (CNV-018)", async () => {
    const user = userEvent.setup({ delay: null });
    const offersList: Array<Record<string, unknown>> = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/v1/ready")) {
        return jsonResponse({ status: "ready", database: "ok" });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user_id: "u-cat",
          email: "owner@showroom.example",
          active_org_id: "org-cat",
          role: "owner",
          csrf_token: "csrf-cat",
          email_verified_at: "2026-12-06T00:00:00Z",
          expires_at: "2026-12-20T00:00:00Z",
        });
      }
      if (url.endsWith("/api/v1/orgs")) {
        return jsonResponse([
          {
            id: "org-cat",
            name: "Apex Motors",
            industry: "car_showroom",
            plan: "free",
            status: "active",
            role: "owner",
            membership_status: "active",
            created_at: "2026-12-06T00:00:00Z",
            updated_at: "2026-12-06T00:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/api/v1/org/template")) {
        const schema = {
          type: "object",
          properties: { make: { type: "string", title: "Make" } },
          required: ["make"],
        };
        return jsonResponse({
          org_id: "org-cat",
          template_slug: "car_showroom",
          template_version: "1.0.0",
          latest_available_version: "1.0.0",
          upgrade_available: false,
          template_snapshot: { name: "Car Showroom", slug: "car_showroom", support_class: "class_a", product_schema: schema, intents: [], entity_types: [], pipeline_stages: [], disclaimers: [] },
          effective_template: { name: "Car Showroom", slug: "car_showroom", support_class: "class_a", product_schema: schema, intents: [], entity_types: [], pipeline_stages: [], disclaimers: [] },
          effective_product_schema: schema,
          custom_overrides: {},
          updated_at: "2026-12-06T00:00:00Z",
        });
      }
      if (url.includes("/api/v1/products") && method === "GET") {
        return jsonResponse({ items: [], total: 0, limit: 100, offset: 0 });
      }
      if (url.includes("/api/v1/offers") && method === "GET") {
        return jsonResponse(offersList);
      }
      if (url.endsWith("/api/v1/offers") && method === "POST") {
        const parsed = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
        const off = {
          id: "off-1",
          org_id: "org-cat",
          product_id: parsed.product_id ?? null,
          title: parsed.title,
          description: "",
          discount_type: parsed.discount_type,
          discount_value: parsed.discount_value,
          valid_from: parsed.valid_from,
          valid_until: parsed.valid_until,
          conditions: {},
          is_active: true,
          is_currently_valid: true,
          created_at: "2026-12-06T00:00:00Z",
          updated_at: "2026-12-06T00:00:00Z",
        };
        offersList.push(off);
        return jsonResponse(off, 201);
      }
      if (url.endsWith("/api/v1/offers/off-1") && method === "PATCH") {
        offersList[0] = { ...offersList[0], is_active: false, is_currently_valid: false };
        return jsonResponse(offersList[0], 200);
      }
      return jsonResponse({}, 404);
    });

    window.history.pushState({}, "", "/products");
    render(<App />);

    await screen.findByRole("heading", { name: /Products, Services & Offers/i });
    await user.type(screen.getByLabelText("Offer title"), "EV Launch Bonus");
    await user.click(screen.getByRole("button", { name: /Create offer/i }));
    expect(await screen.findByText("EV Launch Bonus")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Pause offer/i }));
    expect(await screen.findByRole("button", { name: /Activate offer/i })).toBeInTheDocument();
  });

  it("hides catalogue write controls on /products for sales role without prod:write (CNV-018)", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/ready")) {
        return jsonResponse({ status: "ready", database: "ok" });
      }
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user_id: "u-sales",
          email: "sales@showroom.example",
          active_org_id: "org-cat",
          role: "sales",
          csrf_token: "csrf-sales",
          email_verified_at: "2026-12-06T00:00:00Z",
          expires_at: "2026-12-20T00:00:00Z",
        });
      }
      if (url.endsWith("/api/v1/orgs")) {
        return jsonResponse([
          {
            id: "org-cat",
            name: "Apex Motors",
            industry: "car_showroom",
            plan: "free",
            status: "active",
            role: "sales",
            membership_status: "active",
            created_at: "2026-12-06T00:00:00Z",
            updated_at: "2026-12-06T00:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/api/v1/org/template")) {
        const schema = {
          type: "object",
          properties: { make: { type: "string", title: "Make" } },
          required: ["make"],
        };
        return jsonResponse({
          org_id: "org-cat",
          template_slug: "car_showroom",
          template_version: "1.0.0",
          latest_available_version: "1.0.0",
          upgrade_available: false,
          template_snapshot: { name: "Car Showroom", slug: "car_showroom", support_class: "class_a", product_schema: schema, intents: [], entity_types: [], pipeline_stages: [], disclaimers: [] },
          effective_template: { name: "Car Showroom", slug: "car_showroom", support_class: "class_a", product_schema: schema, intents: [], entity_types: [], pipeline_stages: [], disclaimers: [] },
          effective_product_schema: schema,
          custom_overrides: {},
          updated_at: "2026-12-06T00:00:00Z",
        });
      }
      if (url.includes("/api/v1/products")) {
        return jsonResponse({ items: [], total: 0, limit: 100, offset: 0 });
      }
      if (url.includes("/api/v1/offers")) {
        return jsonResponse([]);
      }
      return jsonResponse({}, 404);
    });

    window.history.pushState({}, "", "/products");
    render(<App />);

    await screen.findByRole("heading", { name: /Products, Services & Offers/i });
    expect(screen.queryByRole("button", { name: /Create catalogue item/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Create offer/i })).not.toBeInTheDocument();
  });

  it("clears transient product/offer drafts and delete modals when switching organizations (FIND-M2-03)", async () => {
    const user = userEvent.setup({ delay: null });
    let activeOrg = "org-sw-1";

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user_id: "u-sw",
          email: "owner@switch.example",
          active_org_id: activeOrg,
          role: "owner",
          csrf_token: "csrf-sw",
          email_verified_at: "2026-12-06T00:00:00Z",
          expires_at: "2026-12-20T00:00:00Z",
        });
      }
      if (url.endsWith("/api/v1/orgs")) {
        return jsonResponse([
          {
            id: "org-sw-1",
            name: "Org One Motors",
            industry: "car_showroom",
            plan: "free",
            status: "active",
            role: "owner",
            membership_status: "active",
            created_at: "2026-12-06T00:00:00Z",
            updated_at: "2026-12-06T00:00:00Z",
          },
          {
            id: "org-sw-2",
            name: "Org Two Tech",
            industry: "mobile_retail",
            plan: "free",
            status: "active",
            role: "owner",
            membership_status: "active",
            created_at: "2026-12-06T00:00:00Z",
            updated_at: "2026-12-06T00:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/api/v1/auth/switch-org") && method === "POST") {
        const parsed = JSON.parse(String(init?.body ?? "{}")) as { org_id: string };
        activeOrg = parsed.org_id;
        return jsonResponse({
          user_id: "u-sw",
          email: "owner@switch.example",
          active_org_id: activeOrg,
          role: "owner",
          csrf_token: "csrf-sw-2",
          expires_at: "2026-12-20T00:00:00Z",
        });
      }
      if (url.endsWith("/api/v1/org/template")) {
        const schema =
          activeOrg === "org-sw-1"
            ? {
                type: "object",
                properties: { make: { type: "string", title: "Make" } },
                required: ["make"],
              }
            : {
                type: "object",
                properties: { brand: { type: "string", title: "Brand" } },
                required: ["brand"],
              };
        return jsonResponse({
          org_id: activeOrg,
          template_slug: activeOrg === "org-sw-1" ? "car_showroom" : "mobile_retail",
          template_version: "1.0.0",
          latest_available_version: "1.0.0",
          upgrade_available: false,
          template_snapshot: {
            name: activeOrg === "org-sw-1" ? "Car Showroom" : "Mobile Retail",
            slug: activeOrg === "org-sw-1" ? "car_showroom" : "mobile_retail",
            support_class: "class_a",
            product_schema: schema,
            intents: [],
            entity_types: [],
            pipeline_stages: [],
            disclaimers: [],
          },
          effective_template: {
            name: activeOrg === "org-sw-1" ? "Car Showroom" : "Mobile Retail",
            slug: activeOrg === "org-sw-1" ? "car_showroom" : "mobile_retail",
            support_class: "class_a",
            product_schema: schema,
            intents: [],
            entity_types: [],
            pipeline_stages: [],
            disclaimers: [],
          },
          effective_product_schema: schema,
          custom_overrides: {},
          updated_at: "2026-12-06T00:00:00Z",
        });
      }
      if (url.includes("/api/v1/products") && method === "GET") {
        const item =
          activeOrg === "org-sw-1"
            ? {
                id: "p-sw-1",
                org_id: "org-sw-1",
                kind: "product",
                sku: "ORG1-CAR",
                name: "Org One Sedan",
                description: "",
                attributes: { make: "Hyundai" },
                price: 30000,
                currency: "USD",
                status: "active",
                created_by: "u-sw",
                created_at: "2026-12-06T00:00:00Z",
                updated_at: "2026-12-06T00:00:00Z",
              }
            : {
                id: "p-sw-2",
                org_id: "org-sw-2",
                kind: "product",
                sku: "ORG2-PHN",
                name: "Org Two Phone",
                description: "",
                attributes: { brand: "Pixel" },
                price: 999,
                currency: "USD",
                status: "active",
                created_by: "u-sw",
                created_at: "2026-12-06T00:00:00Z",
                updated_at: "2026-12-06T00:00:00Z",
              };
        return jsonResponse({ items: [item], total: 1, limit: 100, offset: 0 });
      }
      if (url.includes("/api/v1/offers") && method === "GET") {
        return jsonResponse([]);
      }
      return jsonResponse({}, 404);
    });

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    const makeAuthValue = (orgId: string): AuthContextValue => ({
      user: {
        user_id: "u-sw",
        email: "owner@switch.example",
        active_org_id: orgId,
        role: "owner",
        csrf_token: "csrf-sw",
        mfa_enabled: false,
        mfa_verified: false,
        email_verified_at: "2026-12-06T00:00:00Z",
        expires_at: "2026-12-20T00:00:00Z",
      },
      isLoading: false,
      isAuthenticated: true,
      login: vi.fn(),
      verifyMfa: vi.fn(),
      logout: vi.fn(),
      logoutAll: vi.fn(),
      switchOrganization: vi.fn(),
      refreshUser: vi.fn(),
    });
    const renderProductsForOrg = (orgId: string) => (
      <QueryClientProvider client={queryClient}>
        <AuthContext.Provider value={makeAuthValue(orgId)}>
          <MemoryRouter initialEntries={["/products"]}>
            <ProductsPage />
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>
    );

    const { rerender } = render(renderProductsForOrg("org-sw-1"));

    await screen.findByText("Org One Sedan");
    await user.click(screen.getByRole("button", { name: /^Edit$/i }));
    expect(screen.getByText(/Edit Item \(ORG1-CAR\)/i)).toBeInTheDocument();
    await user.type(screen.getByLabelText("Offer title"), "Org1 Stale Offer Draft");
    await user.selectOptions(screen.getByLabelText("Target product"), "p-sw-1");
    await user.click(screen.getByRole("button", { name: /^Delete$/i }));
    await screen.findByText(/Confirm Product Deletion/i);

    activeOrg = "org-sw-2";
    rerender(renderProductsForOrg("org-sw-2"));

    await screen.findByText("Org Two Phone");
    expect(screen.queryByText("Org One Sedan")).not.toBeInTheDocument();
    expect(screen.queryByText(/Edit Item \(ORG1-CAR\)/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Confirm Product Deletion/i)).not.toBeInTheDocument();
    expect(screen.getByLabelText("SKU (unique per org)")).toHaveValue("");
    expect(screen.getByLabelText("Product / service name")).toHaveValue("");
    expect(screen.getByLabelText("Offer title")).toHaveValue("");
    expect(screen.getByLabelText("Target product")).toHaveValue("");
  });

  it("renders 7-step Onboarding Wizard, enforces typed cloud confirmation, and resumes state (CNV-017 / AC-05 / F-09)", async () => {
    const user = userEvent.setup({ delay: null });
    const completedSteps: string[] = [];
    let orgName = "Initial Org";
    let templateSlug = "general";
    let cloudOptIn = false;
    let transcriptDays = 365;
    let createdWizProdAttrs: Record<string, unknown> | null = null;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/v1/me") && method === "GET") {
        return jsonResponse({
          user_id: "u-wiz",
          email: "admin@convora.ai",
          active_org_id: "org-wiz",
          role: "admin",
          csrf_token: "csrf-wiz",
          email_verified_at: "2026-01-01T00:00:00Z",
          expires_at: "2026-12-30T00:00:00Z",
        });
      }
      if (url.endsWith("/api/v1/orgs") && method === "GET") {
        return jsonResponse([
          {
            id: "org-wiz",
            name: orgName,
            industry: templateSlug,
            plan: "free",
            status: "active",
            role: "admin",
            membership_status: "active",
            created_at: "2026-12-01T00:00:00Z",
            updated_at: "2026-12-01T00:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/api/v1/org/template") && method === "GET") {
        const schema = {
          type: "object",
          properties: {
            make: { type: "string", title: "Make" },
            fuel: { type: "string", title: "Fuel Type", enum: ["petrol", "ev"] },
          },
          required: ["make", "fuel"],
        };
        return jsonResponse({
          org_id: "org-wiz",
          template_slug: templateSlug,
          template_version: "1.0.0",
          latest_available_version: "1.0.0",
          upgrade_available: false,
          template_snapshot: { name: "Car Showroom", slug: templateSlug, support_class: "class_a", product_schema: schema, intents: [], entity_types: [], pipeline_stages: [], disclaimers: [] },
          effective_template: { name: "Car Showroom", slug: templateSlug, support_class: "class_a", product_schema: schema, intents: [], entity_types: [], pipeline_stages: [], disclaimers: [] },
          effective_product_schema: schema,
          custom_overrides: {},
          updated_at: "2026-12-01T00:00:00Z",
        });
      }
      if (url.endsWith("/api/v1/industry-templates") && method === "GET") {
        return jsonResponse([
          {
            slug: "general",
            version: "1.0.0",
            name: "General Sales & Support",
            description: "General",
            support_class: "class_a",
            schema_version: "2026-01",
            is_active: true,
          },
          {
            slug: "car_showroom",
            version: "1.0.0",
            name: "Car Showroom",
            description: "Automotive",
            support_class: "class_a",
            schema_version: "2026-01",
            is_active: true,
          },
        ]);
      }
      if (url.endsWith("/api/v1/org/branches") && method === "GET") {
        return jsonResponse([]);
      }
      if (url.includes("/api/v1/products") && method === "GET") {
        return jsonResponse({ items: [], total: 0, limit: 5, offset: 0 });
      }
      if (url.endsWith("/api/v1/products") && method === "POST") {
        const parsed = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
        createdWizProdAttrs = (parsed.attributes ?? {}) as Record<string, unknown>;
        return jsonResponse(
          {
            id: "wiz-prod-1",
            org_id: "org-wiz",
            kind: "product",
            sku: parsed.sku,
            name: parsed.name,
            description: "",
            attributes: createdWizProdAttrs,
            price: parsed.price,
            currency: "USD",
            status: "active",
            created_by: "u-wiz",
            created_at: "2026-12-01T00:00:00Z",
            updated_at: "2026-12-01T00:00:00Z",
          },
          201,
        );
      }
      if (url.endsWith("/api/v1/knowledge/documents") && method === "GET") {
        return jsonResponse([]);
      }
      if (url.endsWith("/api/v1/org/setup") && method === "GET") {
        const order = [
          "organization",
          "business_profile",
          "products",
          "knowledge",
          "team",
          "ai_settings",
          "privacy",
        ];
        const nextStep = order.find((s) => !completedSteps.includes(s)) ?? null;
        return jsonResponse({
          org_id: "org-wiz",
          organization_name: orgName,
          industry: templateSlug,
          template_slug: templateSlug,
          template_version: "1.0.0",
          completed_steps: [...completedSteps],
          next_step: nextStep,
          is_completed: nextStep === null,
          business_profile: { timezone: "UTC", default_language: "en" },
          ai_settings: {
            tone: "professional",
            response_language: "en",
            escalation_rules: [],
            cloud_opt_in: cloudOptIn,
            required_confirmation_phrase: "ENABLE CLOUD INFERENCE",
          },
          retention: {
            transcript_days: transcriptDays,
            audit_days: 730,
            audio_retention_enabled: false,
            audio_days: 30,
            consent_notice: "Calls may be transcribed with caller notice.",
            updated_at: "2026-12-01T00:00:00Z",
          },
          branches_count: 0,
          products_count: 0,
          knowledge_documents_count: 0,
          members_and_invites_count: 1,
          updated_at: "2026-12-01T00:00:00Z",
        });
      }
      if (url.endsWith("/api/v1/org/setup") && method === "PUT") {
        const body = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
        const step = String(body.step ?? "");
        if (step === "organization") {
          if (typeof body.organization_name === "string") {
            orgName = body.organization_name;
          }
          if (typeof body.template_slug === "string") {
            templateSlug = body.template_slug;
          }
        }
        if (step === "ai_settings") {
          const ai = body.ai_settings as Record<string, unknown>;
          cloudOptIn = Boolean(ai?.cloud_opt_in);
        }
        if (step === "privacy") {
          const ret = body.retention as Record<string, unknown>;
          transcriptDays = Number(ret?.transcript_days ?? 365);
        }
        if (!completedSteps.includes(step)) {
          completedSteps.push(step);
        }
        const order = [
          "organization",
          "business_profile",
          "products",
          "knowledge",
          "team",
          "ai_settings",
          "privacy",
        ];
        const nextStep = order.find((s) => !completedSteps.includes(s)) ?? null;
        return jsonResponse({
          org_id: "org-wiz",
          organization_name: orgName,
          industry: templateSlug,
          template_slug: templateSlug,
          template_version: "1.0.0",
          completed_steps: [...completedSteps],
          next_step: nextStep,
          is_completed: nextStep === null,
          business_profile: { timezone: "UTC", default_language: "en" },
          ai_settings: {
            tone: "professional",
            response_language: "en",
            escalation_rules: [],
            cloud_opt_in: cloudOptIn,
            required_confirmation_phrase: "ENABLE CLOUD INFERENCE",
          },
          retention: {
            transcript_days: transcriptDays,
            audit_days: 730,
            audio_retention_enabled: false,
            audio_days: 30,
            consent_notice: "Calls may be transcribed with caller notice.",
            updated_at: "2026-12-01T00:00:00Z",
          },
          branches_count: 0,
          products_count: 0,
          knowledge_documents_count: 0,
          members_and_invites_count: 1,
          updated_at: "2026-12-01T00:00:00Z",
        });
      }
      return jsonResponse({}, 404);
    });

    window.history.pushState({}, "", "/onboarding");
    render(<App />);

    await screen.findByRole("heading", { name: /Organization Onboarding Wizard/i });
    const nameInput = screen.getByLabelText(/Company \/ Organization Name/i);
    await user.clear(nameInput);
    await user.type(nameInput, "Apex Motors Wizard");
    await user.selectOptions(screen.getByLabelText(/Industry Template/i), "car_showroom");
    await user.click(screen.getByRole("button", { name: /Save & Continue/i }));

    await screen.findByRole("heading", { name: /Step 2 — Business Profile/i });
    await user.click(screen.getByRole("button", { name: /Step 3/i }));
    await screen.findByRole("heading", { name: /Step 3 — Products/i });
    await user.type(screen.getByLabelText("SKU"), "WIZ-EV-1");
    await user.type(screen.getByLabelText("Product / Service Name"), "Ioniq 6");
    await user.type(screen.getByLabelText("Make *"), "Hyundai");
    await user.selectOptions(screen.getByLabelText("Fuel Type *"), "ev");
    await user.click(screen.getByRole("button", { name: /Quick Add Item/i }));
    await waitFor(() => {
      expect(createdWizProdAttrs).toEqual({ make: "Hyundai", fuel: "ev" });
    });

    await user.click(screen.getByRole("button", { name: /Step 6/i }));
    await screen.findByRole("heading", { name: /Step 6 — AI Assistant/i });

    const optInCheckbox = screen.getByLabelText(/Enable optional Cloud LLM Fallback/i);
    expect(optInCheckbox).not.toBeChecked();
    await user.click(optInCheckbox);
    await user.click(screen.getByRole("button", { name: /Save & Continue/i }));
    expect(
      await screen.findByText(/Enabling cloud inference requires typing/i),
    ).toBeInTheDocument();

    await user.type(
      screen.getByLabelText(/Type "ENABLE CLOUD INFERENCE" to confirm/i),
      "ENABLE CLOUD INFERENCE",
    );
    await user.click(screen.getByRole("button", { name: /Save & Continue/i }));

    await screen.findByRole("heading", { name: /Step 7 — Privacy/i });
    await user.click(screen.getByRole("button", { name: /Complete Setup/i }));
    await waitFor(() => {
      expect(completedSteps).toContain("privacy");
    });
  }, 15_000);

  it("resets transient child-step onboarding drafts on org switch while preserving server progress (FIND-M2-03)", async () => {
    const user = userEvent.setup({ delay: null });
    let activeOrg = "org-w1";

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/v1/me") && method === "GET") {
        return jsonResponse({
          user_id: "u-wiz-sw",
          email: "owner@wizswitch.example",
          active_org_id: activeOrg,
          role: "owner",
          csrf_token: "csrf-wiz-sw",
          email_verified_at: "2026-01-01T00:00:00Z",
          expires_at: "2026-12-30T00:00:00Z",
        });
      }
      if (url.endsWith("/api/v1/orgs") && method === "GET") {
        return jsonResponse([
          {
            id: "org-w1",
            name: "Wizard Org One",
            industry: "car_showroom",
            plan: "free",
            status: "active",
            role: "owner",
            membership_status: "active",
            created_at: "2026-12-01T00:00:00Z",
            updated_at: "2026-12-01T00:00:00Z",
          },
          {
            id: "org-w2",
            name: "Wizard Org Two",
            industry: "mobile_retail",
            plan: "free",
            status: "active",
            role: "owner",
            membership_status: "active",
            created_at: "2026-12-01T00:00:00Z",
            updated_at: "2026-12-01T00:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/api/v1/auth/switch-org") && method === "POST") {
        const parsed = JSON.parse(String(init?.body ?? "{}")) as { org_id: string };
        activeOrg = parsed.org_id;
        return jsonResponse({
          user_id: "u-wiz-sw",
          email: "owner@wizswitch.example",
          active_org_id: activeOrg,
          role: "owner",
          csrf_token: "csrf-wiz-sw-2",
          expires_at: "2026-12-30T00:00:00Z",
        });
      }
      if (url.endsWith("/api/v1/industry-templates") && method === "GET") {
        return jsonResponse([
          {
            slug: "car_showroom",
            version: "1.0.0",
            name: "Car Showroom",
            description: "Automotive",
            support_class: "class_a",
            schema_version: "2026-01",
            is_active: true,
          },
          {
            slug: "mobile_retail",
            version: "1.0.0",
            name: "Mobile Retail",
            description: "Electronics",
            support_class: "class_a",
            schema_version: "2026-01",
            is_active: true,
          },
        ]);
      }
      if (url.endsWith("/api/v1/org/template") && method === "GET") {
        const schema =
          activeOrg === "org-w1"
            ? { type: "object", properties: { make: { type: "string", title: "Make" } }, required: [] }
            : { type: "object", properties: { brand: { type: "string", title: "Brand" } }, required: [] };
        return jsonResponse({
          org_id: activeOrg,
          template_slug: activeOrg === "org-w1" ? "car_showroom" : "mobile_retail",
          template_version: "1.0.0",
          latest_available_version: "1.0.0",
          upgrade_available: false,
          template_snapshot: {
            name: activeOrg === "org-w1" ? "Car Showroom" : "Mobile Retail",
            slug: activeOrg === "org-w1" ? "car_showroom" : "mobile_retail",
            support_class: "class_a",
            product_schema: schema,
            intents: [],
            entity_types: [],
            pipeline_stages: [],
            disclaimers: [],
          },
          effective_template: {
            name: activeOrg === "org-w1" ? "Car Showroom" : "Mobile Retail",
            slug: activeOrg === "org-w1" ? "car_showroom" : "mobile_retail",
            support_class: "class_a",
            product_schema: schema,
            intents: [],
            entity_types: [],
            pipeline_stages: [],
            disclaimers: [],
          },
          effective_product_schema: schema,
          custom_overrides: {},
          updated_at: "2026-12-01T00:00:00Z",
        });
      }
      if (url.endsWith("/api/v1/org/branches") && method === "GET") {
        return jsonResponse([]);
      }
      if (url.includes("/api/v1/products") && method === "GET") {
        return jsonResponse({ items: [], total: 0, limit: 5, offset: 0 });
      }
      if (url.endsWith("/api/v1/knowledge/documents") && method === "GET") {
        return jsonResponse([]);
      }
      if (url.endsWith("/api/v1/org/setup") && method === "GET") {
        const isOne = activeOrg === "org-w1";
        return jsonResponse({
          org_id: activeOrg,
          organization_name: isOne ? "Wizard Org One" : "Wizard Org Two",
          industry: isOne ? "car_showroom" : "mobile_retail",
          template_slug: isOne ? "car_showroom" : "mobile_retail",
          template_version: "1.0.0",
          completed_steps: isOne ? [] : ["organization"],
          next_step: isOne ? "organization" : "business_profile",
          is_completed: false,
          business_profile: { timezone: isOne ? "UTC" : "Asia/Kolkata", default_language: "en" },
          ai_settings: {
            tone: "professional",
            response_language: "en",
            escalation_rules: [],
            cloud_opt_in: false,
            required_confirmation_phrase: "ENABLE CLOUD INFERENCE",
          },
          retention: {
            transcript_days: 365,
            audit_days: 730,
            audio_retention_enabled: false,
            audio_days: 30,
            consent_notice: "Calls may be transcribed with notice.",
            updated_at: "2026-12-01T00:00:00Z",
          },
          branches_count: 0,
          products_count: 0,
          knowledge_documents_count: 0,
          members_and_invites_count: 1,
          updated_at: "2026-12-01T00:00:00Z",
        });
      }
      return jsonResponse({}, 404);
    });

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
    });
    const makeAuth = (orgId: string): AuthContextValue => ({
      user: {
        user_id: "u-wiz-sw",
        email: "owner@wizswitch.example",
        active_org_id: orgId,
        role: "owner",
        csrf_token: `csrf-${orgId}`,
        email_verified_at: "2026-01-01T00:00:00Z",
        expires_at: "2026-12-30T00:00:00Z",
      },
      isLoading: false,
      isAuthenticated: true,
      login: vi.fn(),
      verifyMfa: vi.fn(),
      logout: vi.fn(),
      logoutAll: vi.fn(),
      switchOrganization: vi.fn(),
      refreshUser: vi.fn(),
    });

    const { rerender } = render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>
          <AuthContext.Provider value={makeAuth("org-w1")}>
            <OnboardingWizardPage />
          </AuthContext.Provider>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await screen.findByText(/Resumable 7-step configuration for Wizard Org One\./i);

    await user.click(screen.getByRole("button", { name: /Step 2/i }));
    await user.type(screen.getByLabelText("Branch Name"), "Org1 Stale Branch");

    await user.click(screen.getByRole("button", { name: /Step 3/i }));
    await user.type(screen.getByLabelText("SKU"), "WIZ1-STALE");
    await user.type(screen.getByLabelText("Product / Service Name"), "Stale Car");
    await user.type(screen.getByLabelText("Make"), "Hyundai");

    await user.click(screen.getByRole("button", { name: /Step 4/i }));
    const staleDoc = new File(["Stale org1 content"], "org1_policy.txt", { type: "text/plain" });
    await user.upload(screen.getByLabelText("Choose knowledge document file"), staleDoc);
    await user.type(screen.getByLabelText("Document Title"), "Stale Title");

    await user.click(screen.getByRole("button", { name: /Step 5/i }));
    await user.type(screen.getByLabelText("Colleague Email"), "stale@org1.example");

    activeOrg = "org-w2";
    rerender(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>
          <AuthContext.Provider value={makeAuth("org-w2")}>
            <OnboardingWizardPage />
          </AuthContext.Provider>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await screen.findByText(/Resumable 7-step configuration for Wizard Org Two\./i);
    await screen.findByRole("heading", { name: /Step 2 — Business Profile/i });
    expect(screen.getByText(/1 \/ 7 completed/i)).toBeInTheDocument();
    expect(screen.getByLabelText("Branch Name")).toHaveValue("");

    await user.click(screen.getByRole("button", { name: /Step 3/i }));
    await screen.findByRole("heading", { name: /Step 3 — Products/i });
    expect(screen.getByLabelText("SKU")).toHaveValue("");
    expect(screen.getByLabelText("Product / Service Name")).toHaveValue("");

    await user.click(screen.getByRole("button", { name: /Step 4/i }));
    await screen.findByRole("heading", { name: /Step 4 — Knowledge Base/i });
    expect(screen.getByLabelText("Document Title")).toHaveValue("");

    await user.click(screen.getByRole("button", { name: /Step 5/i }));
    await screen.findByRole("heading", { name: /Step 5 — Team Members/i });
    expect(screen.getByLabelText("Colleague Email")).toHaveValue("");
  });

  it("uploads docs, validates files, polls multi-version jobs, tests retrieval & confirms delete (CNV-021 / F-05 / F-07)", async () => {
    const user = userEvent.setup({ applyAccept: false, delay: null });
    const docs: Record<string, unknown>[] = [];
    const uploadedDocIds: Array<string | null> = [];
    let detailShouldFail = false;
    let deletedDocId = "";

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/v1/me") && method === "GET") {
        return jsonResponse({
          user_id: "u-kb",
          email: "admin@convora.ai",
          active_org_id: "org-kb",
          role: "admin",
          csrf_token: "csrf-kb",
          email_verified_at: "2026-01-01T00:00:00Z",
          expires_at: "2026-12-30T00:00:00Z",
        });
      }
      if (url.endsWith("/api/v1/orgs") && method === "GET") {
        return jsonResponse([
          {
            id: "org-kb",
            name: "KB Org",
            industry: "general",
            plan: "free",
            status: "active",
            role: "admin",
            membership_status: "active",
            created_at: "2026-12-01T00:00:00Z",
            updated_at: "2026-12-01T00:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/api/v1/knowledge/documents") && method === "GET") {
        return jsonResponse(docs);
      }
      if (url.endsWith("/api/v1/knowledge/documents") && method === "POST") {
        const form = init?.body as FormData | undefined;
        const targetDocId = form?.get("document_id");
        uploadedDocIds.push(typeof targetDocId === "string" ? targetDocId : null);
        const versionNum = uploadedDocIds.length;
        const doc = {
          id: "doc-kb-1",
          org_id: "org-kb",
          title: "Service FAQ",
          kind: "faq",
          language: "en",
          branch_id: null,
          active_version_id: `ver-kb-${versionNum}`,
          status: "pending",
          failure_reason: null,
          warning_flags: ["prompt_injection_suspected"],
          created_at: "2026-12-10T00:00:00Z",
          updated_at: "2026-12-10T00:00:00Z",
        };
        if (docs.length === 0) {
          docs.push(doc);
        } else {
          docs[0] = doc;
        }
        return jsonResponse(
          {
            document: doc,
            version: {
              id: `ver-kb-${versionNum}`,
              version_number: versionNum,
              status: "pending",
              is_active: false,
              failure_reason: null,
              warning_flags: ["prompt_injection_suspected"],
              page_count: null,
              chunk_count: 0,
              created_at: "2026-12-10T00:00:00Z",
              activated_at: null,
            },
            job: {
              id: `job-kb-${versionNum}`,
              org_id: "org-kb",
              job_type: "knowledge.ingest_version",
              resource_type: "document_version",
              resource_id: `ver-kb-${versionNum}`,
              state: "queued",
              attempts: 0,
              max_attempts: 3,
              last_error: null,
              created_at: "2026-12-10T00:00:00Z",
              updated_at: "2026-12-10T00:00:00Z",
              finished_at: null,
            },
            warnings: ["prompt_injection_suspected"],
          },
          201,
        );
      }
      if (url.includes("/api/v1/jobs/job-kb-") && method === "GET") {
        if (docs[0]) {
          docs[0].status = "indexed";
        }
        const jobId = url.split("/").pop() ?? "job-kb-1";
        return jsonResponse({
          id: jobId,
          org_id: "org-kb",
          job_type: "knowledge.ingest_version",
          resource_type: "document_version",
          resource_id: "ver-kb-1",
          state: "succeeded",
          attempts: 1,
          max_attempts: 3,
          last_error: null,
          created_at: "2026-12-10T00:00:00Z",
          updated_at: "2026-12-10T00:00:01Z",
          finished_at: "2026-12-10T00:00:01Z",
        });
      }
      if (url.endsWith("/api/v1/knowledge/documents/doc-kb-1") && method === "GET") {
        if (detailShouldFail) {
          return jsonResponse({ detail: "Temporary detail read outage" }, 503);
        }
        return jsonResponse({
          document: docs[0],
          versions: [
            {
              id: "ver-kb-1",
              version_number: 1,
              status: "indexed",
              is_active: uploadedDocIds.length < 2,
              failure_reason: null,
              warning_flags: ["prompt_injection_suspected"],
              page_count: 2,
              chunk_count: 3,
              created_at: "2026-12-10T00:00:00Z",
              activated_at: "2026-12-10T00:00:01Z",
            },
            ...(uploadedDocIds.length >= 2
              ? [
                  {
                    id: "ver-kb-2",
                    version_number: 2,
                    status: "indexed",
                    is_active: true,
                    failure_reason: null,
                    warning_flags: [],
                    page_count: 2,
                    chunk_count: 4,
                    created_at: "2026-12-10T00:01:00Z",
                    activated_at: "2026-12-10T00:01:01Z",
                  },
                ]
              : []),
          ],
        });
      }
      if (url.endsWith("/api/v1/knowledge/search") && method === "POST") {
        const body = JSON.parse(String(init?.body ?? "{}")) as { query: string };
        if (body.query.includes("unrelated")) {
          return jsonResponse({
            query: body.query,
            abstained: true,
            message: "Not found in your knowledge base.",
            hits: [],
            vector_candidates: 1,
            keyword_candidates: 0,
            threshold_applied: 0.24,
          });
        }
        return jsonResponse({
          query: body.query,
          abstained: false,
          message: null,
          hits: [
            {
              chunk_id: "chk-1",
              document_id: "doc-kb-1",
              document_title: "Service FAQ",
              version_number: 1,
              kind: "faq",
              section: "Warranty",
              page_number: 1,
              language: "en",
              branch_id: null,
              content: "Extended coverage 5 years. <script>alert('xss')</script>",
              rrf_score: 0.0328,
              vector_score: 0.78,
              keyword_score: 0.65,
              signal_score: 0.78,
              untrusted_data: true,
            },
          ],
          vector_candidates: 1,
          keyword_candidates: 1,
          threshold_applied: 0.24,
        });
      }
      if (url.endsWith("/api/v1/knowledge/documents/doc-kb-1") && method === "DELETE") {
        deletedDocId = "doc-kb-1";
        docs.length = 0;
        return emptyResponse(204);
      }
      return jsonResponse({}, 404);
    });

    window.history.pushState({}, "", "/knowledge");
    const { container } = render(<App />);

    await screen.findByRole("heading", { name: /Knowledge Base/i });

    // Unsupported extension is rejected client-side before upload.
    const badFile = new File(["MZ"], "malware.exe", { type: "application/x-msdownload" });
    await user.upload(screen.getByLabelText("Knowledge document file"), badFile);
    expect(await screen.findByText(/Unsupported file type for "malware\.exe"/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Upload & Index/i })).toBeDisabled();

    const file = new File(["Warranty rules"], "service.docx", {
      type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    });
    await user.upload(screen.getByLabelText("Knowledge document file"), file);
    await user.click(screen.getByRole("button", { name: /Upload & Index/i }));

    await screen.findByText(/Indexing job: succeeded/i);
    await screen.findByText(/3 chunks/i);

    // Upload new version of existing document via optional selector and recover transient detail error.
    detailShouldFail = true;
    await user.selectOptions(screen.getByLabelText(/Upload Mode/i), "doc-kb-1");
    const v2File = new File(["Updated warranty v2"], "service_v2.csv", { type: "text/csv" });
    await user.upload(screen.getByLabelText("Knowledge document file"), v2File);
    await user.click(screen.getByRole("button", { name: /Upload & Index/i }));
    await waitFor(() => {
      expect(uploadedDocIds).toEqual([null, "doc-kb-1"]);
    });
    const retryBtn = await screen.findByRole("button", { name: /Retry/i });
    detailShouldFail = false;
    await user.click(retryBtn);
    await screen.findByText(/4 chunks/i);

    await user.type(screen.getByLabelText("Test Question / Query"), "warranty coverage");
    await user.click(screen.getByRole("button", { name: /Test Retrieval/i }));

    await screen.findByText(/RRF 0\.0328/i);
    expect(screen.getByText(/<script>alert\('xss'\)<\/script>/i)).toBeInTheDocument();
    expect(container.querySelector("script")).toBeNull();

    await user.clear(screen.getByLabelText("Test Question / Query"));
    await user.type(screen.getByLabelText("Test Question / Query"), "unrelated chocolate cake");
    await user.click(screen.getByRole("button", { name: /Test Retrieval/i }));
    await screen.findByText(/Not found in your knowledge base\./i);

    await user.click(screen.getByRole("button", { name: /Delete Service FAQ/i }));
    await screen.findByRole("heading", { name: /Confirm Knowledge Deletion/i });
    await user.click(screen.getByRole("button", { name: /Confirm Delete/i }));

    await waitFor(() => {
      expect(deletedDocId).toBe("doc-kb-1");
    });
  });

  it("renders accessible landmarks and non-interactive 'Not yet available' roadmap controls (F-08 / F-10)", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user_id: "u-a11y",
          email: "a11y@convora.ai",
          active_org_id: "org-1",
          role: "owner",
          csrf_token: "csrf-a11y",
          email_verified_at: "2026-01-01T00:00:00Z",
          expires_at: "2026-01-08T00:00:00Z",
        });
      }
      if (url.endsWith("/api/v1/orgs")) {
        return jsonResponse([
          {
            id: "org-1",
            name: "A11y Org",
            industry: "car_showroom",
            plan: "free",
            status: "active",
            role: "owner",
            membership_status: "active",
          },
        ]);
      }
      if (url.endsWith("/api/v1/analytics/summary")) {
        return jsonResponse({
          conversations_count: 0,
          leads_count: 0,
          open_tickets_count: 0,
          follow_up_tasks_count: 0,
          leads_by_stage: {},
          window_days: 30,
          from_date: null,
          to_date: null,
          branch_id: null,
        });
      }
      return jsonResponse({}, 404);
    });

    window.history.pushState({}, "", "/dashboard");
    render(<App />);

    await screen.findByRole("navigation", { name: "Primary navigation" });
    expect(screen.getByRole("main")).toBeInTheDocument();
    const unavailableLabels = await screen.findAllByText("Not yet available");
    expect(unavailableLabels.length).toBeGreaterThanOrEqual(2);
    for (const label of unavailableLabels) {
      const row = label.closest("[aria-disabled='true']");
      expect(row).not.toBeNull();
      expect(row?.tagName).toBe("DIV");
    }
  });

  it("allows resending verification email from expired /verify-email and post-register views", async () => {
    const user = userEvent.setup({ delay: null });
    const resendPayloads: Array<{ email: string }> = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";
      if (url.endsWith("/api/v1/me") && method === "GET") {
        return jsonResponse({ detail: "Unauthorized" }, 401);
      }
      if (url.includes("/api/v1/auth/verify?") && method === "GET") {
        return jsonResponse({ status: 400, detail: "Verification link is invalid or has expired." }, 400);
      }
      if (url.endsWith("/api/v1/auth/verify/resend") && method === "POST") {
        resendPayloads.push(JSON.parse(String(init?.body ?? "{}")) as { email: string });
        return jsonResponse({ message: "Fresh link dispatched to your inbox." }, 202);
      }
      return jsonResponse({}, 404);
    });

    window.history.pushState({}, "", "/verify-email?token=expired-tok");
    render(<App />);

    await screen.findByText(/Verification link is invalid or has expired/i);
    await user.type(screen.getByLabelText("Work email"), "founder@acme.example");
    await user.click(screen.getByRole("button", { name: /Resend verification email/i }));

    await screen.findByText(/Fresh link dispatched to your inbox/i);
    expect(resendPayloads).toEqual([{ email: "founder@acme.example" }]);
  });
});
