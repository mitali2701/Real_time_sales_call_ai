import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { MeOut } from "./api/types";
import { AppShell } from "./components/layout/AppShell";
import { AuthContext, type AuthContextValue } from "./features/auth/auth-context";
import { AcceptInvitePage } from "./pages/AcceptInvitePage";
import { DashboardPage } from "./pages/DashboardPage";
import { LoginPage } from "./pages/LoginPage";
import { RegisterPage } from "./pages/RegisterPage";
import { SecurityPage } from "./pages/SecurityPage";
import { TeamSettingsPage } from "./pages/TeamSettingsPage";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function makeAuth(overrides: Partial<MeOut> = {}): AuthContextValue {
  return {
    user: {
      user_id: "u-1",
      email: "owner@convora.ai",
      email_verified_at: "2026-01-01T00:00:00Z",
      expires_at: "2026-12-31T00:00:00Z",
      mfa_enabled: false,
      mfa_verified: false,
      active_org_id: "org-1",
      role: "owner",
      csrf_token: "csrf-1",
      ...overrides,
    },
    isLoading: false,
    isAuthenticated: true,
    login: vi.fn(),
    verifyMfa: vi.fn(),
    logout: vi.fn(),
    logoutAll: vi.fn(),
    switchOrganization: vi.fn(),
    refreshUser: vi.fn(),
  };
}

describe("GitHub OAuth onboarding, shareable invite links, and empty-org dashboard", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders GitHub button on LoginPage when enabled, friendly oauth_error, and ?mfa=required step", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/auth/providers")) {
        return jsonResponse({
          github_oauth_enabled: true,
          password_auth_enabled: true,
          email_verification_required: true,
        });
      }
      return jsonResponse({}, 404);
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { unmount } = render(
      <QueryClientProvider client={qc}>
        <AuthContext.Provider value={{ ...makeAuth(), isAuthenticated: false, user: null }}>
          <MemoryRouter initialEntries={["/login?oauth_error=account_exists_use_password"]}>
            <Routes>
              <Route path="/login" element={<LoginPage />} />
            </Routes>
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );

    const ghLink = await screen.findByRole("link", { name: /Continue with GitHub/i });
    expect(ghLink).toHaveAttribute(
      "href",
      expect.stringContaining("/api/v1/auth/github/start?next=%2Fdashboard&mode=login"),
    );
    expect(
      screen.getByText(/Sign in with your password first, then link GitHub in Security Settings/i),
    ).toBeInTheDocument();
    unmount();

    const qcMfa = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qcMfa}>
        <AuthContext.Provider value={{ ...makeAuth(), isAuthenticated: false, user: null }}>
          <MemoryRouter initialEntries={["/login?mfa=required"]}>
            <Routes>
              <Route path="/login" element={<LoginPage />} />
            </Routes>
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );

    expect(screen.getByRole("heading", { name: /Two-factor verification/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/Verification or recovery code/i)).toBeInTheDocument();
  });

  it("offers instant verified GitHub onboarding on RegisterPage and AcceptInvitePage", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/auth/providers")) {
        return jsonResponse({
          github_oauth_enabled: true,
          password_auth_enabled: true,
          email_verification_required: true,
        });
      }
      return jsonResponse({}, 404);
    });

    const qcReg = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { unmount } = render(
      <QueryClientProvider client={qcReg}>
        <AuthContext.Provider value={{ ...makeAuth(), isAuthenticated: false, user: null }}>
          <MemoryRouter initialEntries={["/register"]}>
            <RegisterPage />
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );

    const signupLink = await screen.findByRole("link", { name: /Sign up with GitHub/i });
    expect(signupLink).toHaveAttribute(
      "href",
      expect.stringContaining("/api/v1/auth/github/start?next=%2Fdashboard&mode=login"),
    );
    expect(screen.getByText(/Free Public Beta email notice/i)).toBeInTheDocument();
    unmount();

    const qcInv = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qcInv}>
        <AuthContext.Provider value={{ ...makeAuth(), isAuthenticated: false, user: null }}>
          <MemoryRouter initialEntries={["/accept-invite?token=tok-abc-123"]}>
            <AcceptInvitePage />
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );

    const inviteGhLink = await screen.findByRole("link", { name: /Continue with GitHub/i });
    expect(inviteGhLink).toHaveAttribute(
      "href",
      expect.stringContaining("next=%2Faccept-invite%3Ftoken%3Dtok-abc-123"),
    );
  });

  it("supports one-time Shareable invite link delivery mode in TeamSettingsPage", async () => {
    const user = userEvent.setup({ delay: null });
    let capturedBody: Record<string, unknown> | null = null;
    const writeTextMock = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: writeTextMock },
      configurable: true,
    });

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/v1/org/members")) {
        return jsonResponse([]);
      }
      if (url.endsWith("/api/v1/org/invitations") && method === "GET") {
        return jsonResponse([]);
      }
      if (url.endsWith("/api/v1/org/invitations") && method === "POST") {
        capturedBody = JSON.parse(String(init?.body ?? "{}")) as Record<string, unknown>;
        return jsonResponse({
          id: "inv-link-1",
          org_id: "org-1",
          email: "rep@company.test",
          role: "sales",
          status: "pending",
          expires_at: "2026-01-08T00:00:00Z",
          accepted_at: null,
          created_at: "2026-01-01T00:00:00Z",
          invite_url: "https://staging.convora-ai-web-staging.pages.dev/accept-invite?token=one-time-tok",
        });
      }
      return jsonResponse({}, 404);
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <AuthContext.Provider value={makeAuth()}>
          <MemoryRouter>
            <TeamSettingsPage />
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );

    const toggle = await screen.findByRole("button", { name: /Shareable invite link/i });
    await user.click(toggle);
    expect(screen.getByText(/Share invitation links securely/i)).toBeInTheDocument();

    await user.type(screen.getByLabelText(/Teammate email/i), "rep@company.test");
    await user.click(screen.getByRole("button", { name: /Generate invite link/i }));

    await waitFor(() => {
      expect(capturedBody).toEqual({
        email: "rep@company.test",
        role: "sales",
        delivery_mode: "link",
      });
    });

    const urlField = await screen.findByLabelText(/Generated one-time invitation URL/i);
    expect(urlField).toHaveValue(
      "https://staging.convora-ai-web-staging.pages.dev/accept-invite?token=one-time-tok",
    );

    await user.click(screen.getByRole("button", { name: /Copy link/i }));
    await waitFor(() => {
      expect(writeTextMock).toHaveBeenCalledWith(
        "https://staging.convora-ai-web-staging.pages.dev/accept-invite?token=one-time-tok",
      );
    });
  });

  it("displays linked GitHub identity and recovery note on SecurityPage", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/auth/providers")) {
        return jsonResponse({
          github_oauth_enabled: true,
          password_auth_enabled: true,
          email_verification_required: true,
        });
      }
      if (url.endsWith("/api/v1/me/oauth")) {
        return jsonResponse({
          has_password: true,
          identities: [
            {
              provider: "github",
              provider_login: "octo-qa",
              verified_email: "octo-qa@users.noreply.github.com",
              linked_at: "2026-01-01T00:00:00Z",
            },
          ],
        });
      }
      return jsonResponse({}, 404);
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <AuthContext.Provider value={makeAuth()}>
          <MemoryRouter>
            <SecurityPage />
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );

    expect(await screen.findByText(/GitHub Linked/i)).toBeInTheDocument();
    expect(screen.getByText(/@octo-qa/i)).toBeInTheDocument();
    expect(screen.getByText(/Account recovery for OAuth sign-in/i)).toBeInTheDocument();
  });

  it("handles brand-new users with zero organizations cleanly in AppShell and DashboardPage", async () => {
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/orgs")) {
        return jsonResponse([]);
      }
      if (url.endsWith("/ready")) {
        return jsonResponse({ status: "ready", database: "ok", model_adapter: "gemini_primary" });
      }
      return jsonResponse({}, 404);
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <AuthContext.Provider value={makeAuth({ active_org_id: null, role: null })}>
          <MemoryRouter initialEntries={["/dashboard"]}>
            <Routes>
              <Route element={<AppShell />}>
                <Route path="/dashboard" element={<DashboardPage />} />
              </Route>
            </Routes>
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );

    expect(await screen.findByRole("heading", { name: /Create your organization workspace/i })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Create Workspace/i })).toHaveAttribute("href", "/orgs/new");
    expect(fetchSpy).not.toHaveBeenCalledWith(
      expect.stringContaining("/api/v1/notifications"),
      expect.anything(),
    );
  });
});
