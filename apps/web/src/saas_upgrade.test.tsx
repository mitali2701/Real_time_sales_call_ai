import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "./api/client";
import type { MeOut } from "./api/types";
import { AppShell } from "./components/layout/AppShell";
import { DemoStatusBanner } from "./components/layout/DemoStatusBanner";
import { Alert } from "./components/ui/Alert";
import { Button } from "./components/ui/Button";
import { ConfirmDialog } from "./components/ui/ConfirmDialog";
import { EmptyState } from "./components/ui/LoadingState";
import { PageHeader } from "./components/ui/PageHeader";
import { KpiSkeletonGrid, TableSkeleton } from "./components/ui/Skeleton";
import { ToastProvider } from "./components/ui/ToastProvider";
import { useToast } from "./components/ui/toast-context";
import { AuthContext, type AuthContextValue } from "./features/auth/auth-context";
import { SalesCopilotPanel } from "./features/copilot/SalesCopilotPanel";
import { describeProvenanceTier, formatFriendlyError } from "./lib/aiErrors";
import { AssistantPage } from "./pages/assistant/AssistantPage";
import { AuditLogsPage } from "./pages/AuditLogsPage";
import { DashboardPage } from "./pages/DashboardPage";
import { LoginPage } from "./pages/LoginPage";
import { RegisterPage } from "./pages/RegisterPage";
import { TeamSettingsPage } from "./pages/TeamSettingsPage";

function jsonResponse(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
}

function makeAuth(role: MeOut["role"] = "owner"): AuthContextValue {
  return {
    user: {
      user_id: "u-1",
      email: "owner@convora.ai",
      email_verified_at: "2026-01-01T00:00:00Z",
      expires_at: "2026-12-31T00:00:00Z",
      mfa_enabled: false,
      mfa_verified: false,
      active_org_id: "org-1",
      role,
      csrf_token: "csrf-1",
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

function ToastTester() {
  const toast = useToast();
  return (
    <button type="button" onClick={() => toast.success("Saved item", "All changes persisted")}>
      Trigger Toast
    </button>
  );
}

describe("SaaS UI/UX Upgrade, Resilience & Disclosures", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("formats upstream AI 429 rate limits, daily quotas, 503 provider unavailable, and 504 timeouts safely", () => {
    const rateLimit = formatFriendlyError(
      new ApiError(
        {
          type: "about:blank",
          title: "Rate limit reached",
          status: 429,
          detail: "Too many requests to upstream model",
          request_id: "req-429-a",
        },
        "15",
      ),
    );
    expect(rateLimit.category).toBe("rate_limit");
    expect(rateLimit.guidance).toMatch(/Upstream AI free-tier request limits/i);

    const quotaErr = formatFriendlyError(
      new ApiError({
        type: "ai/quota-exceeded",
        title: "AI quota exceeded",
        status: 429,
        detail: "Daily AI usage quota reached for organization.",
        request_id: "req-q-1",
      }),
    );
    expect(quotaErr.category).toBe("quota_exceeded");
    expect(quotaErr.guidance).toMatch(/daily AI request quota/i);

    const providerDown = formatFriendlyError(
      new ApiError({
        type: "https://api.convora.example/problems/ai/provider-unavailable",
        title: "AI service unavailable",
        status: 503,
        detail: "All configured AI providers are temporarily unavailable.",
        request_id: "req-503-unavail",
      }),
    );
    expect(providerDown.category).toBe("provider_unavailable");
    expect(providerDown.guidance).toMatch(/No synthetic AI response was substituted/i);

    const timeoutErr = formatFriendlyError(
      new ApiError({
        type: "about:blank",
        title: "Gateway Timeout",
        status: 504,
        detail: "Upstream timeout",
      }),
    );
    expect(timeoutErr.category).toBe("timeout");
    expect(timeoutErr.guidance).toMatch(/waking from sleep/i);

    const primary = describeProvenanceTier("primary", "gemini-3.8-flash", "gemini");
    expect(primary.label).toBe("Gemini Primary");
    expect(primary.tone).toBe("success");

    const fallback = describeProvenanceTier("fallback", "qwen3:8b", "ollama");
    expect(fallback.label).toBe("Secondary Tier");
    expect(fallback.tone).toBe("warning");
  });

  it("Alert renders 429 guidance, retry countdown, Request ID, and Retry button", async () => {
    const user = userEvent.setup();
    const onRetry = vi.fn();
    render(
      <Alert
        onRetry={onRetry}
        error={
          new ApiError(
            {
              type: "about:blank",
              title: "Too Many Requests",
              status: 429,
              detail: "Groq free-tier busy",
              request_id: "req-retry-1",
            },
            "20",
          )
        }
      />,
    );

    expect(screen.getByRole("alert")).toHaveTextContent(/Upstream AI free-tier request limits/i);
    expect(screen.getByRole("alert")).toHaveTextContent("Please wait 20 seconds before retrying.");
    expect(screen.getByRole("alert")).toHaveTextContent("Request ID: req-retry-1");

    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("ToastProvider renders and dismisses accessible status notifications cleanly", async () => {
    const user = userEvent.setup();
    render(
      <ToastProvider>
        <ToastTester />
      </ToastProvider>,
    );

    expect(screen.getByRole("region", { name: "Workspace notifications" })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Trigger Toast" }));
    expect(await screen.findByText("Saved item")).toBeInTheDocument();
    expect(screen.getByText("All changes persisted")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Dismiss notification" }));
    expect(screen.queryByText("Saved item")).not.toBeInTheDocument();
  });

  it("ConfirmDialog closes on Escape and runs confirmation callback", async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    render(
      <ConfirmDialog
        open
        title="Delete record"
        description="This action cannot be undone."
        confirmLabel="Delete now"
        onConfirm={onConfirm}
        onCancel={onCancel}
      />,
    );

    expect(screen.getByRole("dialog")).toHaveAttribute("aria-modal", "true");
    await user.keyboard("{Escape}");
    expect(onCancel).toHaveBeenCalledTimes(1);

    await user.click(screen.getByRole("button", { name: "Delete now" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });

  it("Skeleton loaders expose polite status regions", () => {
    render(
      <div>
        <KpiSkeletonGrid count={2} />
        <TableSkeleton rows={2} />
      </div>,
    );
    expect(screen.getByRole("status", { name: "Loading metrics" })).toBeInTheDocument();
    expect(screen.getByRole("status", { name: "Loading records" })).toBeInTheDocument();
  });

  it("DemoStatusBanner distinguishes healthy primary AI styling from degraded amber fallback", () => {
    const { container, rerender } = render(
      <DemoStatusBanner
        demoMode
        initialStatus={{
          status: "ready",
          database: "ok",
          model_adapter: "openai_compatible_primary",
        }}
      />,
    );
    const aside = container.querySelector("aside");
    expect(aside?.className).toContain("bg-[#1e1629]");

    rerender(
      <DemoStatusBanner
        demoMode
        initialStatus={{
          status: "ready",
          database: "ok",
          model_adapter: "unavailable",
        }}
      />,
    );
    expect(container.querySelector("aside")?.className).toContain("bg-[#fef6e4]");
  });

  it("AssistantPage populates starter questions and displays friendly Groq provenance & 429 alerts", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      jsonResponse(
        {
          type: "about:blank",
          title: "Rate limit exceeded",
          status: 429,
          detail: "Upstream rate limit hit",
          request_id: "req-groq-429",
        },
        429,
        { "Retry-After": "12" },
      ),
    );

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <AuthContext.Provider value={makeAuth()}>
          <MemoryRouter>
            <AssistantPage />
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );

    const starterBtn = screen.getByRole("button", {
      name: /What warranty or return coverage/i,
    });
    await user.click(starterBtn);
    await user.click(screen.getByRole("button", { name: /Ask Assistant/i }));

    expect(await screen.findByText(/Upstream AI free-tier request limits/i)).toBeInTheDocument();
    expect(screen.getByText(/Please wait 12 seconds before retrying/i)).toBeInTheDocument();
  });

  it("SalesCopilotPanel displays deterministic fallback provenance badge and friendly error alert on failure", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      jsonResponse(
        {
          type: "about:blank",
          title: "Service Unavailable",
          status: 503,
          detail: "Upstream AI overloaded",
          request_id: "req-503-cp",
        },
        503,
      ),
    );

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <AuthContext.Provider value={makeAuth()}>
          <MemoryRouter>
            <SalesCopilotPanel conversationId="conv-1" />
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByRole("alert")).toHaveTextContent(
        /free-tier infrastructure or upstream AI connectivity to recover/i,
      );
    });
    expect(screen.getByText(/Request ID: req-503-cp/i)).toBeInTheDocument();
  });

  it("SalesCopilotPanel renders Gemini Primary provenance badge and provider cleanly", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      jsonResponse({
        conversation_id: "conv-1",
        provenance: {
          tier: "primary",
          model: "gemini-3.8-flash",
          provider: "gemini",
        },
        suggestions: {
          ai_reply: "Thank you for contacting us.",
          next_questions: ["Which trim fits best?"],
          objection_handling: "Highlight documented warranty terms.",
          product_recommendation: [],
          escalation_note: null,
        },
        lead_draft: {
          intent: "warranty_check",
          budget_detected: null,
          recommended_product_ids: [],
          notes: "Synthetic test",
        },
      }),
    );

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <AuthContext.Provider value={makeAuth()}>
          <MemoryRouter>
            <SalesCopilotPanel conversationId="conv-1" />
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );

    expect(await screen.findByText(/Gemini Primary · primary/i)).toBeInTheDocument();
    expect(screen.getByText(/gemini · Model: gemini-3\.8-flash/i)).toBeInTheDocument();
  });

  it("AppShell preserves exact nav labels, footer legal links, and Dashboard quick-launch cards", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/orgs")) {
        return jsonResponse([
          {
            id: "org-1",
            name: "Horizon Workspace",
            industry: "automotive",
            plan: "starter",
            status: "active",
            role: "owner",
            membership_status: "active",
            created_at: "2026-01-01T00:00:00Z",
            updated_at: "2026-01-01T00:00:00Z",
          },
        ]);
      }
      if (url.includes("/api/v1/analytics/summary")) {
        return jsonResponse({
          org_id: "org-1",
          from_date: null,
          to_date: null,
          branch_id: null,
          conversations_count: 2,
          leads_count: 1,
          open_tasks_count: 0,
          overdue_tasks_count: 0,
          tickets_count: 0,
          leads_by_stage: { qualified: 1 },
          has_any_data: true,
        });
      }
      if (url.endsWith("/api/v1/org/branches")) {
        return jsonResponse([]);
      }
      return jsonResponse({}, 404);
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <AuthContext.Provider value={makeAuth()}>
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

    expect(await screen.findByRole("heading", { name: "Horizon Workspace" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Dashboard" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Privacy" })).toHaveAttribute("href", "/privacy");
    expect(screen.getByRole("link", { name: "Terms" })).toHaveAttribute("href", "/terms");
    expect(screen.getByRole("link", { name: "Public Demo" })).toHaveAttribute("href", "/demo");
    expect(screen.getByRole("link", { name: /Record \/ Upload Call/i })).toBeInTheDocument();
    expect(screen.getByText(/Organization Data Isolation/i)).toBeInTheDocument();
    expect(screen.queryByText(/PostgreSQL/i)).not.toBeInTheDocument();
    const logoutButtons = screen.getAllByRole("button", { name: /^Sign out$/i });
    expect(logoutButtons.some((btn) => btn.getAttribute("aria-label") === "Sign out")).toBe(true);
  });

  it("hides Dashboard quick-launch links that require unavailable role permissions", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url =
        typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      if (url.endsWith("/api/v1/orgs")) {
        return jsonResponse([{ id: "org-1", name: "Horizon Workspace", role: "read_only" }]);
      }
      if (url.includes("/api/v1/analytics/summary")) {
        return jsonResponse({
          org_id: "org-1",
          from_date: null,
          to_date: null,
          branch_id: null,
          conversations_count: 1,
          leads_count: 0,
          open_tasks_count: 0,
          overdue_tasks_count: 0,
          tickets_count: 0,
          leads_by_stage: {},
          has_any_data: true,
        });
      }
      if (url.endsWith("/api/v1/org/branches")) {
        return jsonResponse([]);
      }
      return jsonResponse({}, 404);
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <AuthContext.Provider value={makeAuth("read_only")}>
          <MemoryRouter initialEntries={["/dashboard"]}>
            <DashboardPage />
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );

    expect(await screen.findByRole("heading", { name: "Horizon Workspace" })).toBeInTheDocument();
    expect(await screen.findByTestId("count-conversations")).toHaveTextContent("1");
    expect(screen.queryByRole("link", { name: /Test AI Assistant/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Review Setup Wizard/i })).not.toBeInTheDocument();
  });

  it("renders PageHeader breadcrumbs cleanly and keeps accessible disabled button contrast", () => {
    render(
      <MemoryRouter>
        <PageHeader
          breadcrumbs={[{ label: "Workspace", to: "/dashboard" }, { label: "CRM" }]}
          title="CRM & Leads"
          subtitle="Customer records, follow-up tasks, and timelines."
          tone="teal"
          actions={
            <div className="flex gap-2">
              <Button disabled>Disabled Primary</Button>
              <Button variant="teal" disabled>
                Disabled Teal
              </Button>
              <Button variant="danger" disabled>
                Disabled Danger
              </Button>
              <Button variant="ghost" disabled>
                Disabled Ghost
              </Button>
            </div>
          }
        />
      </MemoryRouter>,
    );

    expect(screen.getByRole("navigation", { name: "Breadcrumb" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Workspace" })).toHaveAttribute("href", "/dashboard");
    expect(screen.getByRole("heading", { name: "CRM & Leads" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Disabled Primary" }).className).toContain(
      "disabled:text-[#2e1065]",
    );
    expect(screen.getByRole("button", { name: "Disabled Teal" }).className).toContain(
      "disabled:text-[#0c4a42]",
    );
    expect(screen.getByRole("button", { name: "Disabled Danger" }).className).toContain(
      "disabled:text-[#6d1f16]",
    );
    expect(screen.getByRole("button", { name: "Disabled Ghost" }).className).toContain(
      "disabled:text-[#716784]",
    );
  });

  it("renders keyboard-scrollable AuditLogs table and sequential EmptyState headings", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url =
        typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
      if (url.includes("/api/v1/audit-logs")) {
        return jsonResponse({
          items: [
            {
              id: 1,
              org_id: "org-1",
              actor_user_id: "u-1",
              action: "auth.login",
              result: "success",
              target_type: "session",
              target_id: "sess-1",
              request_id: "req-1",
              diff_summary: null,
              created_at: "2026-12-14T16:00:00Z",
            },
          ],
          next_cursor: 99,
        });
      }
      return jsonResponse({}, 404);
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { unmount } = render(
      <QueryClientProvider client={qc}>
        <AuthContext.Provider value={makeAuth("owner")}>
          <MemoryRouter>
            <AuditLogsPage />
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );

    const region = await screen.findByRole("region", { name: "Audit logs table" });
    expect(region).toHaveAttribute("tabindex", "0");
    expect(screen.getByRole("navigation", { name: "Audit log pagination" })).toBeInTheDocument();

    const resultSelect = screen.getByLabelText("Filter by result");
    await user.selectOptions(resultSelect, "success");
    expect(resultSelect).toHaveFocus();
    await user.tab();
    expect(region).toHaveFocus();
    await user.tab();
    expect(screen.getByRole("button", { name: "Load older" })).toHaveFocus();
    unmount();

    render(
      <>
        <EmptyState title="Top-level empty state" description="Direct under h1" />
        <EmptyState
          headingLevel="h3"
          title="Nested empty state"
          description="Nested inside h2 card"
        />
      </>,
    );
    expect(screen.getByRole("heading", { level: 2, name: "Top-level empty state" })).toBeVisible();
    expect(screen.getByRole("heading", { level: 3, name: "Nested empty state" })).toBeVisible();
  });

  it("AuthLayout links cleanly to Demo, Privacy, and Terms without breaking auth forms", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { unmount } = render(
      <QueryClientProvider client={qc}>
        <AuthContext.Provider value={{ ...makeAuth(), isAuthenticated: false, user: null }}>
          <MemoryRouter>
            <LoginPage />
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );

    expect(screen.getByRole("link", { name: /Explore Interactive Demo/i })).toHaveAttribute(
      "href",
      "/demo",
    );
    expect(screen.getByRole("link", { name: "Privacy Policy" })).toHaveAttribute("href", "/privacy");
    expect(screen.getByRole("link", { name: "Terms of Service" })).toHaveAttribute(
      "href",
      "/terms",
    );
    unmount();

    render(
      <QueryClientProvider client={qc}>
        <AuthContext.Provider value={{ ...makeAuth(), isAuthenticated: false, user: null }}>
          <MemoryRouter>
            <RegisterPage />
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );
    expect(screen.getByRole("heading", { name: /Create your organization/i })).toBeInTheDocument();
  });

  it("formats email sandbox errors honestly and never shows success when signup or invite fails", async () => {
    const user = userEvent.setup({ delay: null });

    const sandboxInfo = formatFriendlyError(
      new ApiError({
        type: "https://convora.invalid/problems/email-sandbox-restricted",
        title: "External email delivery unavailable",
        status: 503,
        detail:
          "Automated verification emails are limited to approved sandbox addresses during Free Public Beta.",
        request_id: "req-email-sandbox",
      }),
    );
    expect(sandboxInfo.category).toBe("email_unavailable");
    expect(sandboxInfo.guidance).toMatch(/Resend free sandbox mode/i);
    expect(sandboxInfo.guidance).not.toMatch(/upstream AI/i);

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/v1/auth/register") && method === "POST") {
        return jsonResponse(
          {
            type: "https://convora.invalid/problems/email-sandbox-restricted",
            title: "External email delivery unavailable",
            status: 503,
            detail:
              "Automated verification emails are limited to approved sandbox addresses during Free Public Beta. No account was created; explore the public interactive demo instead.",
            request_id: "req-reg-503",
          },
          503,
        );
      }
      if (url.endsWith("/api/v1/org/members")) {
        return jsonResponse([
          {
            id: "mem-1",
            user_id: "u-1",
            email: "owner@convora.ai",
            role: "owner",
            status: "active",
            created_at: "2026-01-01T00:00:00Z",
          },
        ]);
      }
      if (url.endsWith("/api/v1/org/invitations") && method === "GET") {
        return jsonResponse([]);
      }
      if (url.endsWith("/api/v1/org/invitations") && method === "POST") {
        return jsonResponse(
          {
            type: "https://convora.invalid/problems/email-sandbox-restricted",
            title: "External invitation delivery unavailable",
            status: 503,
            detail:
              "Team invitation emails are limited to approved sandbox recipients during Free Public Beta because a custom email domain is not verified yet. No invitation was created or sent.",
            request_id: "req-inv-503",
          },
          503,
        );
      }
      return jsonResponse({}, 404);
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { unmount } = render(
      <QueryClientProvider client={qc}>
        <AuthContext.Provider value={{ ...makeAuth(), isAuthenticated: false, user: null }}>
          <MemoryRouter>
            <RegisterPage />
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );

    expect(screen.getByText(/Free Public Beta email notice/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Explore the interactive Demo/i })).toHaveAttribute(
      "href",
      "/demo",
    );

    await user.type(screen.getByLabelText("Organization name"), "Beta Prospect Org");
    await user.type(screen.getByLabelText("Work email"), "prospect@external.example");
    await user.type(screen.getByLabelText("Password"), "VeryStrongPassword!2026");
    await user.type(screen.getByLabelText("Confirm password"), "VeryStrongPassword!2026");
    await user.click(screen.getByRole("button", { name: /Create workspace/i }));

    const regAlert = await screen.findByRole("alert");
    expect(regAlert).toHaveTextContent(/External email delivery unavailable/i);
    expect(regAlert).toHaveTextContent(/Request ID: req-reg-503/i);
    expect(screen.queryByText(/Verify your email/i)).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Open the no-signup Interactive Demo/i })).toHaveAttribute(
      "href",
      "/demo",
    );
    unmount();

    const qcTeam = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qcTeam}>
        <AuthContext.Provider value={makeAuth("owner")}>
          <MemoryRouter>
            <TeamSettingsPage />
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );

    expect(await screen.findByText(/Free Beta invitation email scope/i)).toBeInTheDocument();
    await user.type(screen.getByLabelText("Teammate email"), "teammate@external.example");
    await user.click(screen.getByRole("button", { name: /Send invite/i }));

    const invAlert = await screen.findByRole("alert");
    expect(invAlert).toHaveTextContent(/External invitation delivery unavailable/i);
    expect(invAlert).toHaveTextContent(/No invitation was created or sent/i);
    expect(invAlert).toHaveTextContent(/Request ID: req-inv-503/i);
    expect(screen.queryByText(/Invitation email sent to/i)).not.toBeInTheDocument();
  });
});
