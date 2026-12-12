import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { AssistantAskOut, MeOut } from "../../api/types";
import { AuthContext } from "../../features/auth/auth-context";
import { AssistantPage } from "./AssistantPage";

const mockAskAssistant = vi.fn<(payload: unknown) => Promise<AssistantAskOut>>();
const mockCreateTicket = vi.fn();

vi.mock("../../api/endpoints", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../api/endpoints")>();
  return {
    ...actual,
    askAssistant: (payload: unknown) => mockAskAssistant(payload),
    createTicket: (payload: unknown) => mockCreateTicket(payload),
  };
});

function renderAssistant(role: MeOut["role"] = "support") {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const user: MeOut = {
    user_id: "user-1",
    email: "support@example.com",
    email_verified_at: "2026-01-01T00:00:00Z",
    expires_at: "2026-01-08T00:00:00Z",
    mfa_enabled: false,
    mfa_verified: false,
    active_org_id: "org-1",
    role,
    csrf_token: "csrf-1",
  };

  return render(
    <QueryClientProvider client={queryClient}>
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
          <AssistantPage />
        </MemoryRouter>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
}

describe("AssistantPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("shows grounded answer with source chips and allows escalating refusal to draft ticket", async () => {
    mockAskAssistant.mockResolvedValue({
      text: "I could not find this in your knowledge base.",
      citations: [],
      sources: [
        {
          id: "chunk-1",
          source_type: "knowledge",
          title: "Warranty FAQ <img src=x onerror=alert(1)>",
          section: "Coverage",
          snippet: "Standard warranty is 12 months.",
          signal_score: 0.42,
        },
      ],
      confidence: 0,
      refused: true,
      escalation_recommended: true,
      escalation_draft: {
        subject: "Assistant escalation: Refund exemption",
        description: "Customer question requiring human verification",
        priority: "high",
        escalation_reason: "policy_question",
        source: "assistant",
        conversation_id: null,
      },
      provenance: { model: "relevance-gate", digest: "", tier: "fallback", latency_ms: 0 },
      injection_flagged: false,
    });
    mockCreateTicket.mockResolvedValue({ id: "tkt-1", status: "draft" });

    const { container } = renderAssistant("support");

    fireEvent.change(screen.getByLabelText("Customer question"), {
      target: { value: "Can I get a refund exemption?" },
    });
    fireEvent.click(screen.getByRole("button", { name: /ask assistant/i }));

    await waitFor(() => {
      expect(screen.getByText("I could not find this in your knowledge base.")).toBeInTheDocument();
    });
    expect(container.querySelector("img")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: /escalate to ticket draft/i }));
    await waitFor(() => {
      expect(mockCreateTicket).toHaveBeenCalledWith(
        expect.objectContaining({ source: "assistant", escalation_reason: "policy_question" }),
      );
    });
    expect(screen.getByText(/draft ticket created/i)).toBeInTheDocument();
  });
});
