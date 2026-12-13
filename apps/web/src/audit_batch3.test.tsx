import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AppRoutes } from "./App";
import { ApiError, apiRequest } from "./api/client";
import type { MeOut } from "./api/types";
import { Alert } from "./components/ui/Alert";
import { AuthProvider } from "./features/auth/AuthProvider";
import { AuthContext, type AuthContextValue } from "./features/auth/auth-context";
import { AnalyticsPage } from "./pages/analytics/AnalyticsPage";
import { AssistantPage } from "./pages/assistant/AssistantPage";
import { ConversationDetailPage } from "./pages/conversations/ConversationDetailPage";
import { ConversationsPage } from "./pages/conversations/ConversationsPage";
import { RegisterPage } from "./pages/RegisterPage";
import { TicketsPage } from "./pages/tickets/TicketsPage";
import { WorkflowsPage } from "./pages/workflows/WorkflowsPage";

function jsonResponse(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
}

function makeAuthContext(overrides: Partial<AuthContextValue> = {}): AuthContextValue {
  const user: MeOut = {
    user_id: "u-owner",
    email: "owner@convora.ai",
    email_verified_at: "2026-01-01T00:00:00Z",
    expires_at: "2026-01-08T00:00:00Z",
    mfa_enabled: false,
    mfa_verified: false,
    active_org_id: "org-1",
    role: "owner",
    csrf_token: "csrf-1",
  };
  return {
    user,
    isLoading: false,
    isAuthenticated: true,
    login: vi.fn(),
    verifyMfa: vi.fn(),
    logout: vi.fn(),
    logoutAll: vi.fn(),
    switchOrganization: vi.fn(),
    refreshUser: vi.fn(),
    ...overrides,
  };
}

describe("Audit Batch 3 — Frontend Contracts, Security & UX Fixes", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("Alert renders plain string errors and ApiError Retry-After & Request ID", () => {
    const { rerender } = render(<Alert error="Plain error message" />);
    expect(screen.getByRole("alert")).toHaveTextContent("Plain error message");

    const apiErr = new ApiError(
      {
        type: "about:blank",
        title: "Too Many Requests",
        status: 429,
        detail: "Rate limit exceeded.",
        request_id: "req-429-xyz",
      },
      "30",
    );
    rerender(<Alert error={apiErr} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Too Many Requests");
    expect(screen.getByRole("alert")).toHaveTextContent("Rate limit exceeded.");
    expect(screen.getByRole("alert")).toHaveTextContent("30 seconds");
    expect(screen.getByRole("alert")).toHaveTextContent("req-429-xyz");
  });

  it("TicketsPage and AssistantPage display non-empty ApiError details on mutation failure", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";
      if (url.includes("/api/v1/tickets") && method === "GET") {
        return jsonResponse([]);
      }
      if (url.includes("/api/v1/org/members") && method === "GET") {
        return jsonResponse([]);
      }
      if (url.includes("/api/v1/tickets") && method === "POST") {
        return jsonResponse(
          {
            type: "about:blank",
            title: "Forbidden",
            status: 403,
            detail: "Support ticket quota reached for tenant.",
            request_id: "req-ticket-403",
          },
          403,
        );
      }
      if (url.includes("/api/v1/assistant/ask") && method === "POST") {
        return jsonResponse(
          {
            type: "about:blank",
            title: "Too Many Requests",
            status: 429,
            detail: "Daily AI quota exceeded.",
            request_id: "req-ai-429",
          },
          429,
          { "Retry-After": "60" },
        );
      }
      return jsonResponse({}, 404);
    });

    const qc1 = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { unmount } = render(
      <QueryClientProvider client={qc1}>
        <AuthContext.Provider value={makeAuthContext()}>
          <MemoryRouter>
            <TicketsPage />
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );

    await user.click(await screen.findByRole("button", { name: /New Ticket/i }));
    await user.type(screen.getByLabelText(/Subject/i), "Billing question");
    await user.click(screen.getAllByRole("button", { name: /^Create Ticket$/i })[0]);
    expect(await screen.findByText(/Support ticket quota reached for tenant/i)).toBeInTheDocument();
    expect(screen.getByText(/req-ticket-403/i)).toBeInTheDocument();
    unmount();

    const qc2 = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc2}>
        <AuthContext.Provider value={makeAuthContext()}>
          <MemoryRouter>
            <AssistantPage />
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );

    await user.type(screen.getByLabelText(/Customer question/i), "What is your return policy?");
    await user.click(screen.getByRole("button", { name: /Ask Assistant/i }));
    expect(await screen.findByText(/Daily AI quota exceeded/i)).toBeInTheDocument();
    expect(screen.getByText(/60 seconds/i)).toBeInTheDocument();
  });

  it("allows authenticated users to navigate to /forgot-password without redirecting to /dashboard", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <AuthContext.Provider value={makeAuthContext()}>
          <MemoryRouter initialEntries={["/forgot-password"]}>
            <AppRoutes />
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );

    expect(await screen.findByRole("heading", { name: /Reset your password/i })).toBeInTheDocument();
  });

  it("evicts session and per-user MFA caches when any protected API call returns 401", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/me")) {
        return jsonResponse({
          user_id: "u-1",
          email: "alice@convora.ai",
          email_verified_at: "2026-01-01T00:00:00Z",
          expires_at: "2026-01-08T00:00:00Z",
          mfa_enabled: true,
          mfa_verified: true,
          active_org_id: "org-1",
          role: "owner",
          csrf_token: "csrf-1",
        });
      }
      if (url.endsWith("/api/v1/leads")) {
        return jsonResponse({ detail: "Session expired" }, 401);
      }
      return jsonResponse({}, 404);
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qc.setQueryData(["auth", "mfa-status"], { enabled: true });
    qc.setQueryData(["user", "u-1", "mfa-status"], { enabled: true });

    render(
      <QueryClientProvider client={qc}>
        <AuthProvider>
          <div>app</div>
        </AuthProvider>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(qc.getQueryData(["auth", "me"])).toBeTruthy();
    });

    await expect(apiRequest("/leads")).rejects.toThrow(ApiError);

    await waitFor(() => {
      expect(qc.getQueryData(["auth", "me"])).toBeNull();
      expect(qc.getQueryData(["auth", "mfa-status"])).toBeUndefined();
      expect(qc.getQueryData(["user", "u-1", "mfa-status"])).toBeUndefined();
    });
  });

  it("retries /me on transient 504 gateway cold-start errors without logging the user out", async () => {
    let attempts = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.endsWith("/api/v1/me")) {
        attempts += 1;
        if (attempts === 1) {
          return jsonResponse({ title: "Gateway Timeout", status: 504, detail: "Waking backend" }, 504);
        }
        return jsonResponse({
          user_id: "u-cold",
          email: "cold@convora.ai",
          email_verified_at: "2026-01-01T00:00:00Z",
          expires_at: "2026-01-08T00:00:00Z",
          mfa_enabled: false,
          mfa_verified: false,
          active_org_id: "org-1",
          role: "owner",
          csrf_token: "csrf-cold",
        });
      }
      return jsonResponse({}, 404);
    });

    const qc = new QueryClient({
      defaultOptions: { queries: { retryDelay: 10 } },
    });
    render(
      <QueryClientProvider client={qc}>
        <AuthProvider>
          <div>booting</div>
        </AuthProvider>
      </QueryClientProvider>,
    );

    await waitFor(
      () => {
        expect(qc.getQueryData<MeOut>(["auth", "me"])?.user_id).toBe("u-cold");
      },
      { timeout: 6000 },
    );
    expect(attempts).toBe(2);
  });

  it("AnalyticsPage renders CSP-safe SVG bars with zero inline styles and hides branch select without org:read", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/api/v1/analytics/leads")) {
        return jsonResponse({
          org_id: "org-1",
          metric: "leads",
          from_date: null,
          to_date: null,
          branch_id: null,
          total: 5,
          series: [{ bucket: "2026-12-12", count: 5 }],
          breakdown: [{ key: "won", label: "Won", count: 5 }],
        });
      }
      return jsonResponse([], 200);
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { container } = render(
      <QueryClientProvider client={qc}>
        <AuthContext.Provider
          value={makeAuthContext({
            user: { ...makeAuthContext().user!, role: "sales" },
          })}
        >
          <MemoryRouter>
            <AnalyticsPage />
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );

    expect(await screen.findByText("Won")).toBeInTheDocument();
    expect(container.querySelectorAll("[style]").length).toBe(0);
    expect(container.querySelectorAll("svg rect").length).toBeGreaterThanOrEqual(2);
    expect(screen.queryByLabelText(/Branch filter/i)).not.toBeInTheDocument();
  });

  it("ConversationDetailPage rotates self-contained audio chunks, uses .m4a for audio/mp4, skips eager copilot on empty conv, and orders withdraw-and-delete safely", async () => {
    const consentCalls: Array<{ consent_type: string; delete_derived_data?: boolean }> = [];
    const uploadedFilenames: string[] = [];
    let suggestionsFetched = false;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";
      if (url.includes("/suggestions")) {
        suggestionsFetched = true;
        return jsonResponse({}, 422);
      }
      if (url.endsWith("/api/v1/conversations/conv-9/consent") && method === "GET") {
        return jsonResponse({
          conversation_id: "conv-9",
          effective: { recording: true, transcription: true },
          history: [],
        });
      }
      if (url.endsWith("/api/v1/conversations/conv-9/consent") && method === "POST") {
        const body = JSON.parse(String(init?.body ?? "{}")) as {
          consent_type: string;
          delete_derived_data?: boolean;
        };
        consentCalls.push(body);
        return jsonResponse({
          consent: {
            id: "c-1",
            conversation_id: "conv-9",
            consent_type: body.consent_type,
            granted: false,
            lawful_basis: "customer_affirmative",
            recorded_at: "2026-12-13T00:00:00Z",
          },
          derived_data_deleted: Boolean(body.delete_derived_data),
        });
      }
      if (url.endsWith("/api/v1/conversations/conv-9/live-gate") && method === "POST") {
        return jsonResponse({
          conversation_id: "conv-9",
          allowed: true,
          effective: { recording: true, transcription: true },
        });
      }
      if (url.endsWith("/api/v1/conversations/conv-9/audio") && method === "POST") {
        const fd = init?.body as FormData;
        const file = fd.get("file") as File;
        uploadedFilenames.push(file.name);
        return jsonResponse(
          {
            conversation_id: "conv-9",
            job: {
              id: "j-1",
              org_id: "org-1",
              job_type: "audio_transcribe",
              resource_type: "conversation",
              resource_id: "conv-9",
              state: "succeeded",
              attempts: 1,
              max_attempts: 2,
              last_error: null,
              created_at: "2026-12-13T00:00:00Z",
              updated_at: "2026-12-13T00:00:00Z",
              finished_at: "2026-12-13T00:00:00Z",
            },
            segments: [],
          },
          202,
        );
      }
      if (url.endsWith("/api/v1/conversations/conv-9/speakers")) {
        return jsonResponse({ conversation_id: "conv-9", participants: [], customer_utterance_count: 0 });
      }
      if (url.endsWith("/api/v1/conversations/conv-9")) {
        return jsonResponse({
          conversation: {
            id: "conv-9",
            org_id: "org-1",
            customer_id: null,
            branch_id: null,
            owner_user_id: "u-owner",
            channel: "live",
            title: "Empty Fresh Call",
            language: "en",
            duration_seconds: null,
            status: "created",
            handoff_required: false,
            handoff_reason: "",
            started_at: "2026-12-13T00:00:00Z",
            expires_at: null,
            created_at: "2026-12-13T00:00:00Z",
            updated_at: "2026-12-13T00:00:00Z",
          },
          segments: [],
          analysis: null,
        });
      }
      return jsonResponse({}, 404);
    });

    const stopTrack = vi.fn();
    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true,
      value: {
        getUserMedia: vi.fn().mockResolvedValue({
          getTracks: () => [{ stop: stopTrack }],
        }),
      },
    });

    let recorderConstructCount = 0;
    vi.stubGlobal(
      "MediaRecorder",
      class {
        static isTypeSupported(mime: string) {
          return mime === "audio/mp4";
        }
        state = "inactive";
        ondataavailable: ((evt: { data: Blob }) => void) | null = null;
        onstop: (() => void) | null = null;
        constructor() {
          recorderConstructCount += 1;
        }
        start() {
          this.state = "recording";
        }
        stop() {
          this.state = "inactive";
          this.ondataavailable?.({ data: new Blob(["ftyp-mp4"], { type: "audio/mp4" }) });
          this.onstop?.();
        }
      },
    );

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <AuthContext.Provider value={makeAuthContext()}>
          <MemoryRouter initialEntries={["/conversations/conv-9"]}>
            <Routes>
              <Route path="/conversations/:conversationId" element={<ConversationDetailPage />} />
            </Routes>
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );

    expect(await screen.findByText("Empty Fresh Call")).toBeInTheDocument();
    // Copilot must NOT fire eager 422 on an empty conversation
    expect(suggestionsFetched).toBe(false);

    // Start recording and trigger 4-second segment rotation
    vi.useFakeTimers();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Start Recording/i }));
      await Promise.resolve();
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(recorderConstructCount).toBe(1);

    await act(async () => {
      vi.advanceTimersByTime(4100);
      await Promise.resolve();
    });
    expect(recorderConstructCount).toBe(2);

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Stop Recording/i }));
      await Promise.resolve();
      await Promise.resolve();
    });
    vi.useRealTimers();

    await waitFor(() => {
      expect(uploadedFilenames).toEqual(["chunk-0.m4a", "chunk-1.m4a"]);
    });
    expect(stopTrack).toHaveBeenCalled();

    // Withdraw & Delete requires confirmation dialog and orders transcription before recording
    fireEvent.click(screen.getByRole("button", { name: /Withdraw & Delete Data/i }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Confirm Withdraw & Delete/i }));

    await waitFor(() => {
      expect(consentCalls).toEqual([
        {
          consent_type: "transcription",
          granted: false,
          lawful_basis: "customer_affirmative",
          delete_derived_data: false,
        },
        {
          consent_type: "recording",
          granted: false,
          lawful_basis: "customer_affirmative",
          delete_derived_data: true,
        },
      ]);
    });
  });

  it("WorkflowsPage renders query errors and uses ticket_escalate action for ticket.escalated approvals", async () => {
    let createdPayload: unknown = null;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";
      if (url.endsWith("/api/v1/workflows") && method === "GET") {
        return jsonResponse({ title: "Internal Error", status: 500, detail: "Workflows DB offline" }, 500);
      }
      if (url.endsWith("/api/v1/approvals") && method === "GET") {
        return jsonResponse({ title: "Internal Error", status: 500, detail: "Approvals DB offline" }, 500);
      }
      if (url.endsWith("/api/v1/workflows") && method === "POST") {
        createdPayload = JSON.parse(String(init?.body ?? "{}"));
        return jsonResponse({
          id: "wf-new",
          org_id: "org-1",
          name: "Escalate Ticket",
          trigger_event: "ticket.escalated",
          conditions: {},
          actions: [{ type: "request_status_approval", approval_action: "ticket_escalate" }],
          is_enabled: true,
          retry_max: 3,
          created_by: "u-owner",
          created_at: "2026-12-13T00:00:00Z",
          updated_at: "2026-12-13T00:00:00Z",
        });
      }
      return jsonResponse([], 200);
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <AuthContext.Provider value={makeAuthContext()}>
          <MemoryRouter>
            <WorkflowsPage />
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );

    expect(await screen.findByText(/Workflows DB offline/i)).toBeInTheDocument();
    expect(await screen.findByText(/Approvals DB offline/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Refresh workflows/i })).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/Rule name/i), { target: { value: "Escalate Ticket" } });
    fireEvent.change(screen.getByLabelText(/Trigger event/i), { target: { value: "ticket.escalated" } });
    fireEvent.change(screen.getByLabelText(/Action preset/i), {
      target: { value: "request_status_approval" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Create Rule/i }));

    await waitFor(() => {
      expect(createdPayload).toEqual({
        name: "Escalate Ticket",
        trigger_event: "ticket.escalated",
        actions: [{ type: "request_status_approval", approval_action: "ticket_escalate" }],
      });
    });
  });

  it("renders accessible id, name, and autocomplete attributes on form controls", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(jsonResponse([], 200));
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <AuthContext.Provider value={makeAuthContext()}>
          <MemoryRouter>
            <RegisterPage />
            <ConversationsPage />
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );

    const orgInput = screen.getByLabelText(/Organization name/i);
    expect(orgInput).toHaveAttribute("autocomplete", "organization");
    expect(orgInput).toHaveAttribute("name", "organizationName");
    expect(orgInput.id).toBeTruthy();

    const searchInput = await screen.findByLabelText(/Search conversations/i);
    expect(searchInput).toHaveAttribute("id", "conversations-search");
    expect(searchInput).toHaveAttribute("name", "search");

    const statusSelect = screen.getByLabelText(/Filter by status/i);
    expect(statusSelect).toHaveAttribute("id", "conversations-status-filter");
    expect(statusSelect).toHaveAttribute("name", "status");
  });
});
