import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ComponentProps } from "react";
import { ApiError, apiRequest } from "../../api/client";
import type { MeOut, SalesCopilotOut } from "../../api/types";
import { Alert } from "../../components/ui/Alert";
import { AuthContext } from "../auth/auth-context";
import { SalesCopilotPanel } from "./SalesCopilotPanel";

const mockGetSuggestions =
  vi.fn<(id: string, opts?: { signal?: AbortSignal }) => Promise<SalesCopilotOut>>();
const mockListCustomers = vi.fn();
const mockCreateLead = vi.fn();

vi.mock("../../api/endpoints", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../api/endpoints")>();
  return {
    ...actual,
    getConversationSuggestions: (id: string, opts?: { signal?: AbortSignal }) =>
      mockGetSuggestions(id, opts),
    listCustomers: () => mockListCustomers(),
    createLead: (payload: unknown, idem?: string) => mockCreateLead(payload, idem),
  };
});

function renderPanel(
  role: MeOut["role"] = "sales",
  panelProps: Partial<ComponentProps<typeof SalesCopilotPanel>> = {},
) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const user: MeOut = {
    user_id: "u-sales",
    email: "sales@convora.ai",
    email_verified_at: "2026-01-01T00:00:00Z",
    expires_at: "2026-01-08T00:00:00Z",
    mfa_enabled: false,
    mfa_verified: false,
    active_org_id: "org-1",
    role,
    csrf_token: "csrf-1",
  };
  return render(
    <QueryClientProvider client={qc}>
      <AuthContext.Provider
        value={{
          user,
          isLoading: false,
          isAuthenticated: true,
          login: vi.fn(),
          verifyMfa: vi.fn(),
          refreshUser: vi.fn(),
          logout: vi.fn(),
          logoutAll: vi.fn(),
          switchOrganization: vi.fn(),
        }}
      >
        <MemoryRouter>
          <SalesCopilotPanel
            conversationId="conv-1"
            customerId="cust-1"
            retryDelayMs={() => 0}
            {...panelProps}
          />
        </MemoryRouter>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
}

describe("SalesCopilotPanel (CNV-032 / AC-14 / B-16)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockListCustomers.mockResolvedValue([
      {
        id: "cust-1",
        org_id: "org-1",
        full_name: "Priya Nair",
        email: "priya@example.com",
        phone: "",
        source: "call",
        owner_user_id: "u-sales",
        preferences: {},
        tags: [],
        created_at: "2026-12-11T00:00:00Z",
        updated_at: "2026-12-11T00:00:00Z",
      },
    ]);
  });

  it("renders suggestions as XSS-safe text and requires explicit confirmation to create lead", async () => {
    mockGetSuggestions.mockResolvedValue({
      conversation_id: "conv-1",
      suggestions: {
        ai_reply: "Thank you for your interest!<script>alert(1)</script>",
        next_questions: ["What is your delivery timeline?"],
        objection_handling: "Highlight 5-year warranty.",
        product_recommendation: [
          {
            product_id: "prod-1",
            sku: "SUV-X1",
            name: "SUV X1",
            verified_price: "USD 32000.00",
            reason: "Matches family SUV budget",
            sources: ["catalog:SUV-X1", "kb:warranty-policy"],
          },
        ],
        escalation_note: "",
      },
      provenance: { model: "qwen2.5:7b", digest: "sha256:abc", tier: "primary", latency_ms: 42 },
      sources: ["catalog:SUV-X1"],
      lead_draft: {
        draft_only: true,
        conversation_id: "conv-1",
        intent: "purchase_inquiry",
        budget_detected: "35000.00",
        recommended_product_ids: ["prod-1"],
        notes: "Interested in SUV X1",
      },
    });
    mockCreateLead.mockResolvedValue({
      id: "lead-99",
      org_id: "org-1",
      customer_id: "cust-1",
      customer_name: "Priya Nair",
      title: "Lead: purchase_inquiry",
      stage: "new",
      score: 50,
      source: "ai_copilot",
      assigned_to: "u-sales",
      interested_product_ids: ["prod-1"],
      created_from_conversation: "conv-1",
      idempotency_key: "idem-1",
      notes: "Interested in SUV X1",
      tags: [],
      created_at: "2026-12-11T00:00:00Z",
      updated_at: "2026-12-11T00:00:00Z",
    });

    const { container } = renderPanel("sales");
    expect(await screen.findByText("What is your delivery timeline?")).toBeInTheDocument();
    expect(screen.getByText("SUV X1")).toBeInTheDocument();
    expect(screen.getByText("USD 32000.00")).toBeInTheDocument();
    expect(screen.getByText("catalog:SUV-X1")).toBeInTheDocument();
    expect(container.querySelector("script")).toBeNull();
    expect(mockCreateLead).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: /Create Lead/i }));
    expect(await screen.findByText(/Confirm Lead Creation/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Confirm & Create Lead/i }));

    await waitFor(() => expect(mockCreateLead).toHaveBeenCalledTimes(1));
    const [payload, idem] = mockCreateLead.mock.calls[0];
    expect(payload.confirmed).toBe(true);
    expect(payload.source).toBe("ai_copilot");
    expect(idem).toBeTruthy();
    expect(await screen.findByText(/Lead created in CRM/i)).toBeInTheDocument();
  });

  it("shows empty grounded state when no suggestions are available", async () => {
    mockGetSuggestions.mockResolvedValue({
      conversation_id: "conv-1",
      suggestions: {
        ai_reply: "",
        next_questions: [],
        objection_handling: "",
        product_recommendation: [],
        escalation_note: "",
      },
      provenance: { model: "fallback", digest: "none", tier: "fallback", latency_ms: 1 },
      sources: [],
      lead_draft: {
        draft_only: true,
        conversation_id: "conv-1",
        intent: "general_inquiry",
        budget_detected: null,
        recommended_product_ids: [],
        notes: "",
      },
    });

    renderPanel("analyst");
    expect(await screen.findByText(/No grounded suggestion available/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Create Lead/i })).not.toBeInTheDocument();
  });

  it("auto-retries once on transient 504 gateway timeout (cold start) and succeeds without showing fake data", async () => {
    mockGetSuggestions
      .mockRejectedValueOnce(
        new ApiError({
          type: "https://api.convora.example/problems/upstream-timeout",
          title: "Upstream API timeout",
          status: 504,
          detail: "The CONVORA AI backend took too long to respond. Retry shortly.",
        }),
      )
      .mockResolvedValueOnce({
        conversation_id: "conv-1",
        suggestions: {
          ai_reply: "Recovered after backend wake-up",
          next_questions: ["Would you like a live trial?"],
          objection_handling: "",
          product_recommendation: [],
          escalation_note: "",
        },
        provenance: {
          model: "gemini-3.8-flash",
          provider: "gemini",
          digest: "",
          tier: "primary",
          latency_ms: 410,
        },
        sources: [],
        lead_draft: {
          draft_only: true,
          conversation_id: "conv-1",
          intent: "purchase_inquiry",
          budget_detected: null,
          recommended_product_ids: [],
          notes: "Draft",
        },
      });

    renderPanel("sales");
    expect(await screen.findByText("Recovered after backend wake-up")).toBeInTheDocument();
    expect(mockGetSuggestions).toHaveBeenCalledTimes(2);
    expect(mockGetSuggestions.mock.calls[0]?.[1]?.signal).toBeInstanceOf(AbortSignal);
  });

  it("does not auto-retry on 503 provider unavailable, 429 quota, or 401/403 auth errors", async () => {
    for (const err of [
      new ApiError({
        type: "ai/provider-unavailable",
        title: "AI service unavailable",
        status: 503,
        detail: "All configured AI providers are temporarily unavailable.",
      }),
      new ApiError({
        type: "ai/quota-exceeded",
        title: "AI quota exceeded",
        status: 429,
        detail: "Daily AI usage quota reached for organization.",
      }),
      new ApiError({
        type: "auth/forbidden",
        title: "Forbidden",
        status: 403,
        detail: "Insufficient permissions.",
      }),
    ]) {
      vi.clearAllMocks();
      mockGetSuggestions.mockRejectedValue(err);
      const { unmount } = renderPanel("sales");
      expect(await screen.findByRole("alert")).toHaveTextContent(err.detail);
      expect(mockGetSuggestions).toHaveBeenCalledTimes(1);
      unmount();
    }
  });

  it("deduplicates rapid Retry clicks and disables Retry button while refetching", async () => {
    let resolveSecond!: (value: SalesCopilotOut) => void;
    mockGetSuggestions
      .mockRejectedValueOnce(
        new ApiError({
          type: "ai/provider-unavailable",
          title: "AI service unavailable",
          status: 503,
          detail: "All configured AI providers are temporarily unavailable.",
        }),
      )
      .mockImplementationOnce(
        () =>
          new Promise<SalesCopilotOut>((resolve) => {
            resolveSecond = resolve;
          }),
      );

    renderPanel("sales");
    const retryBtn = await screen.findByRole("button", { name: /^Retry$/i });
    expect(retryBtn).toBeEnabled();

    // Synchronous duplicate clicks must only trigger a single refetch
    fireEvent.click(retryBtn);
    fireEvent.click(retryBtn);
    await waitFor(() => {
      expect(screen.getByRole("status")).toBeInTheDocument();
    });
    expect(screen.queryByRole("button", { name: /Retry/i })).not.toBeInTheDocument();
    expect(mockGetSuggestions).toHaveBeenCalledTimes(2);

    resolveSecond({
      conversation_id: "conv-1",
      suggestions: {
        ai_reply: "Manual retry succeeded",
        next_questions: ["When can we onboard?"],
        objection_handling: "",
        product_recommendation: [],
        escalation_note: "",
      },
      provenance: {
        model: "gemini-3.5-flash-lite",
        provider: "gemini",
        digest: "",
        tier: "secondary",
        latency_ms: 250,
      },
      sources: [],
      lead_draft: {
        draft_only: true,
        conversation_id: "conv-1",
        intent: "general_inquiry",
        budget_detected: null,
        recommended_product_ids: [],
        notes: "",
      },
    });
    expect(await screen.findByText("Manual retry succeeded")).toBeInTheDocument();
  });

  it("Alert disables Retry button with 'Retrying...' when retrying prop is true", () => {
    const onRetry = vi.fn();
    render(
      <Alert variant="error" title="Sales Copilot error" onRetry={onRetry} retrying>
        Timed out
      </Alert>,
    );
    const btn = screen.getByRole("button", { name: /Retrying/i });
    expect(btn).toBeDisabled();
    expect(btn).toHaveAttribute("aria-busy", "true");
  });

  it("apiRequest converts client timeoutMs abort into 504 ApiError while preserving caller AbortError", async () => {
    vi.useFakeTimers();
    const fetchSpy = vi.spyOn(globalThis, "fetch").mockImplementation((_url, init) => {
      return new Promise<Response>((_resolve, reject) => {
        init?.signal?.addEventListener("abort", () => {
          reject(new DOMException("The operation was aborted", "AbortError"));
        });
      });
    });

    try {
      const p = apiRequest("/conversations/conv-1/suggestions", { timeoutMs: 250 });
      const expectation = expect(p).rejects.toMatchObject({
        name: "ApiError",
        status: 504,
        title: "Request timed out",
      });
      await vi.advanceTimersByTimeAsync(260);
      await expectation;

      const caller = new AbortController();
      const pCancelled = apiRequest("/conversations/conv-1/suggestions", {
        signal: caller.signal,
        timeoutMs: 5000,
      });
      const cancelExpectation = expect(pCancelled).rejects.toMatchObject({ name: "AbortError" });
      caller.abort();
      await cancelExpectation;
    } finally {
      fetchSpy.mockRestore();
      vi.useRealTimers();
    }
  });
});
