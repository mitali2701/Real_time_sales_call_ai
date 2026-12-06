import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AppRoutes } from "./App";
import { AuthProvider } from "./features/auth/AuthProvider";
import { clearCsrfToken, getCsrfToken } from "./lib/csrf";

function renderAppAt(initialRoute: string) {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false, refetchOnWindowFocus: false },
    },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <MemoryRouter initialEntries={[initialRoute]}>
          <AppRoutes />
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
}

function jsonResponse(body: unknown, status = 200, headers: Record<string, string> = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      "Content-Type": "application/json",
      ...headers,
    },
  });
}

describe("CONVORA AI Frontend Auth & Shell (CNV-014)", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    clearCsrfToken();
    localStorage.clear();
    sessionStorage.clear();
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it("F-07: redirects unauthenticated visitors from /dashboard to /login", async () => {
    fetchMock.mockResolvedValueOnce(
      jsonResponse(
        {
          type: "https://convora.example/problems/unauthenticated",
          title: "Authentication required",
          status: 401,
          detail: "Authentication session required.",
        },
        401,
      ),
    );

    renderAppAt("/dashboard");

    expect(await screen.findByRole("heading", { name: /sign in to your workspace/i })).toBeInTheDocument();
  });

  it("F-01: supports registration validation, verification, login to empty dashboard, and zero web storage tokens", async () => {
    const user = userEvent.setup();

    // 1. Register page with client-side password validation (<12 chars rejected before fetch)
    fetchMock.mockResolvedValueOnce(jsonResponse({ detail: "unauthenticated", status: 401, title: "401", type: "about:blank" }, 401));
    renderAppAt("/register");

    await user.type(await screen.findByLabelText(/organization name/i), "Acme RevOps");
    await user.type(screen.getByLabelText(/work email/i), "owner@acme.example");
    await user.type(screen.getByLabelText(/^password$/i), "short");
    await user.type(screen.getByLabelText(/confirm password/i), "short");
    await user.click(screen.getByRole("button", { name: /create workspace/i }));

    expect(await screen.findByText(/password must be at least 12 characters/i)).toBeInTheDocument();

    const validPassword = "LongSecureTestPassword!2026";
    await user.clear(screen.getByLabelText(/^password$/i));
    await user.type(screen.getByLabelText(/^password$/i), validPassword);
    await user.clear(screen.getByLabelText(/confirm password/i));
    await user.type(screen.getByLabelText(/confirm password/i), validPassword);

    fetchMock.mockResolvedValueOnce(
      jsonResponse({ message: "Verification email dispatched." }, 202),
    );
    await user.click(screen.getByRole("button", { name: /create workspace/i }));
    expect(await screen.findByText(/verify your email/i)).toBeInTheDocument();
    cleanup();

    // 2. Verify email page consumes ?token= on mount
    fetchMock.mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/api/v1/auth/verify")) {
        expect(url).toContain("token=verify-tok-123");
        return Promise.resolve(new Response(null, { status: 204 }));
      }
      return Promise.resolve(
        jsonResponse({ status: 401, title: "401", detail: "none", type: "about:blank" }, 401),
      );
    });
    renderAppAt("/verify-email?token=verify-tok-123");

    expect(await screen.findByText(/email verified/i)).toBeInTheDocument();
    cleanup();

    // 3. Sign in -> lands on honest empty dashboard with "Not yet available" badges & zero browser storage
    fetchMock.mockImplementation((input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/auth/login")) {
        return Promise.resolve(
          jsonResponse({
            user_id: "u-1",
            email: "owner@acme.example",
            active_org_id: "org-1",
            role: "owner",
            csrf_token: "csrf-mem-secret",
            expires_at: "2026-12-20T00:00:00Z",
          }),
        );
      }
      if (url.endsWith("/api/v1/me")) {
        // First /me call before login returns 401, second returns verified session
        const calledLogin = fetchMock.mock.calls.some((c) => String(c[0]).includes("/auth/login"));
        if (!calledLogin) {
          return Promise.resolve(
            jsonResponse({ status: 401, title: "Unauthorized", detail: "No cookie", type: "about:blank" }, 401),
          );
        }
        return Promise.resolve(
          jsonResponse({
            user_id: "u-1",
            email: "owner@acme.example",
            email_verified: true,
            is_platform_admin: false,
            active_org_id: "org-1",
            role: "owner",
            csrf_token: "csrf-mem-secret",
          }),
        );
      }
      if (url.endsWith("/api/v1/orgs")) {
        return Promise.resolve(
          jsonResponse([
            {
              org_id: "org-1",
              name: "Acme RevOps",
              industry: "saas",
              status: "active",
              plan: "free",
              role: "owner",
              membership_status: "active",
            },
          ]),
        );
      }
      return Promise.resolve(jsonResponse({ detail: "Not mocked" }, 404));
    });

    renderAppAt("/login");
    await user.type(await screen.findByLabelText(/work email/i), "owner@acme.example");
    await user.type(screen.getByLabelText(/password/i), validPassword);
    await user.click(screen.getByRole("button", { name: /^sign in$/i }));

    expect(await screen.findByRole("heading", { name: "Acme RevOps" })).toBeInTheDocument();
    expect(screen.getByText(/no active sales calls yet/i)).toBeInTheDocument();
    expect(screen.getAllByText(/not yet available/i).length).toBeGreaterThanOrEqual(3);

    // Zero tokens stored in localStorage or sessionStorage; CSRF lives only in memory
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
    expect(getCsrfToken()).toBe("csrf-mem-secret");
  });

  it("F-02 & F-07: handles RFC 9457 error with Request ID, password reset, CSRF logout, and RBAC nav", async () => {
    const user = userEvent.setup();

    // Forgot + Reset password flow
    fetchMock.mockResolvedValueOnce(jsonResponse({ status: 401, title: "401", detail: "No cookie", type: "about:blank" }, 401));
    fetchMock.mockResolvedValueOnce(jsonResponse({ message: "Reset link sent if eligible." }, 202));
    renderAppAt("/forgot-password");
    await user.type(await screen.findByLabelText(/work email/i), "rep@acme.example");
    await user.click(screen.getByRole("button", { name: /send reset link/i }));
    expect(await screen.findByText(/reset instructions sent/i)).toBeInTheDocument();
    cleanup();

    // Authenticated as "sales" role: RBAC hides Team/Org/Audit links; logout sends X-CSRF-Token
    let signedOut = false;
    fetchMock.mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/me")) {
        if (signedOut) {
          return Promise.resolve(
            jsonResponse({ status: 401, title: "401", detail: "Signed out", type: "about:blank" }, 401),
          );
        }
        return Promise.resolve(
          jsonResponse({
            user_id: "u-sales",
            email: "rep@acme.example",
            email_verified: true,
            is_platform_admin: false,
            active_org_id: "org-1",
            role: "sales",
            csrf_token: "sales-csrf-token",
          }),
        );
      }
      if (url.endsWith("/api/v1/orgs")) {
        return Promise.resolve(
          jsonResponse([
            {
              org_id: "org-1",
              name: "Acme RevOps",
              industry: "saas",
              status: "active",
              plan: "free",
              role: "sales",
              membership_status: "active",
            },
            {
              org_id: "org-2",
              name: "Partner Co",
              industry: "retail",
              status: "active",
              plan: "pro",
              role: "admin",
              membership_status: "active",
            },
          ]),
        );
      }
      if (url.endsWith("/api/v1/auth/logout")) {
        signedOut = true;
        const hdrs = new Headers(init?.headers);
        expect(hdrs.get("X-CSRF-Token")).toBe("sales-csrf-token");
        return Promise.resolve(new Response(null, { status: 204 }));
      }
      if (url.endsWith("/api/v1/auth/login")) {
        return Promise.resolve(
          jsonResponse(
            {
              type: "https://convora.example/problems/invalid-credentials",
              title: "Authentication failed",
              status: 401,
              detail: "Invalid email or password.",
              request_id: "req-bad-login-42",
            },
            401,
          ),
        );
      }
      return Promise.resolve(jsonResponse({ detail: "Not found", request_id: "req-err-1" }, 404));
    });

    renderAppAt("/dashboard");
    expect(await screen.findByRole("heading", { name: "Acme RevOps" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /team & invitations/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /audit logs/i })).not.toBeInTheDocument();

    const signOutButtons = screen.getAllByRole("button", { name: /^sign out$/i });
    await user.click(signOutButtons[0]);
    await waitFor(() => {
      expect(getCsrfToken()).toBeNull();
    });
    expect(await screen.findByRole("heading", { name: /sign in to your workspace/i })).toBeInTheDocument();

    // Verify RFC 9457 ProblemDetail + Request ID rendered on failed login
    await user.type(screen.getByLabelText(/work email/i), "rep@acme.example");
    await user.type(screen.getByLabelText(/password/i), "wrong-password-1234");
    await user.click(screen.getByRole("button", { name: /^sign in$/i }));
    expect(await screen.findByText(/invalid email or password/i)).toBeInTheDocument();
    expect(screen.getByText(/request id: req-bad-login-42/i)).toBeInTheDocument();
  });

  it("B-04 MFA: enforces second-factor challenge on login and renders security enrollment", async () => {
    const user = userEvent.setup();
    let mfaDone = false;

    fetchMock.mockImplementation((input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/auth/login")) {
        return Promise.resolve(
          jsonResponse({
            user_id: "u-mfa",
            email: "mfa@acme.example",
            active_org_id: "org-mfa",
            role: "owner",
            csrf_token: "pending-mfa-csrf",
            expires_at: "2026-12-20T00:00:00Z",
            mfa_required: true,
            mfa_verified: false,
          }),
        );
      }
      if (url.endsWith("/api/v1/auth/mfa/verify")) {
        const hdrs = new Headers(init?.headers);
        expect(hdrs.get("X-CSRF-Token")).toBe("pending-mfa-csrf");
        mfaDone = true;
        return Promise.resolve(
          jsonResponse({
            user_id: "u-mfa",
            email: "mfa@acme.example",
            active_org_id: "org-mfa",
            role: "owner",
            csrf_token: "verified-mfa-csrf",
            expires_at: "2026-12-20T00:00:00Z",
            mfa_required: false,
            mfa_verified: true,
          }),
        );
      }
      if (url.endsWith("/api/v1/me")) {
        if (!mfaDone) {
          return Promise.resolve(
            jsonResponse({ status: 401, title: "401", detail: "No cookie", type: "about:blank" }, 401),
          );
        }
        return Promise.resolve(
          jsonResponse({
            user_id: "u-mfa",
            email: "mfa@acme.example",
            email_verified_at: "2026-12-06T00:00:00Z",
            active_org_id: "org-mfa",
            role: "owner",
            csrf_token: "verified-mfa-csrf",
            mfa_enabled: true,
            mfa_verified: true,
          }),
        );
      }
      if (url.endsWith("/api/v1/orgs")) {
        return Promise.resolve(
          jsonResponse([
            {
              org_id: "org-mfa",
              name: "MFA Security Co",
              industry: "saas",
              status: "active",
              plan: "free",
              role: "owner",
              membership_status: "active",
            },
          ]),
        );
      }
      if (url.endsWith("/api/v1/me/mfa")) {
        return Promise.resolve(
          jsonResponse({
            enabled: false,
            recovery_codes_remaining: 0,
            step_up_verified: false,
          }),
        );
      }
      if (url.endsWith("/api/v1/me/mfa/enroll")) {
        return Promise.resolve(
          jsonResponse({
            secret: "JBSWY3DPEHPK3PXP",
            otpauth_uri: "otpauth://totp/CONVORA:mfa@acme.example?secret=JBSWY3DPEHPK3PXP",
            key_id: "dek-v1",
          }),
        );
      }
      if (url.endsWith("/api/v1/me/mfa/confirm")) {
        return Promise.resolve(
          jsonResponse({
            recovery_codes: ["ABCD-EFGH", "JKLM-NPQR"],
          }),
        );
      }
      return Promise.resolve(jsonResponse({ detail: "Not mocked" }, 404));
    });

    renderAppAt("/login");
    await user.type(await screen.findByLabelText(/work email/i), "mfa@acme.example");
    await user.type(screen.getByLabelText(/password/i), "LongSecureTestPassword!2026");
    await user.click(screen.getByRole("button", { name: /^sign in$/i }));

    // MFA challenge appears and completes login with CSRF protection
    const codeInput = await screen.findByLabelText(/verification or recovery code/i);
    await user.type(codeInput, "123456");
    await user.click(screen.getByRole("button", { name: /verify & continue/i }));

    expect(await screen.findByRole("heading", { name: "MFA Security Co" })).toBeInTheDocument();
    expect(getCsrfToken()).toBe("verified-mfa-csrf");

    // Navigate to Security & MFA enrollment UI
    await user.click(screen.getByRole("link", { name: /security & mfa/i }));
    await user.click(await screen.findByRole("button", { name: /set up authenticator app/i }));
    expect(await screen.findByText("JBSWY3DPEHPK3PXP")).toBeInTheDocument();
    await user.type(screen.getByLabelText(/enter 6-digit verification code/i), "654321");
    await user.click(screen.getByRole("button", { name: /verify & enable mfa/i }));
    expect(await screen.findByText("ABCD-EFGH")).toBeInTheDocument();
  });
});
