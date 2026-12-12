import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { MeOut, SupportTicketOut } from "../../api/types";
import { AuthContext } from "../../features/auth/auth-context";
import { TicketsPage } from "./TicketsPage";

const mockListTickets = vi.fn<() => Promise<SupportTicketOut[]>>();
const mockCreateTicket = vi.fn();
const mockConfirmTicketDraft = vi.fn();
const mockUpdateTicket = vi.fn();
const mockListOrgMembers = vi.fn<() => Promise<unknown[]>>();

vi.mock("../../api/endpoints", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../api/endpoints")>();
  return {
    ...actual,
    listTickets: () => mockListTickets(),
    createTicket: (payload: unknown) => mockCreateTicket(payload),
    confirmTicketDraft: (id: string, payload: unknown) => mockConfirmTicketDraft(id, payload),
    updateTicket: (id: string, payload: unknown) => mockUpdateTicket(id, payload),
    listOrgMembers: () => mockListOrgMembers(),
  };
});

function renderTickets(role: MeOut["role"] = "support") {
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
          <TicketsPage />
        </MemoryRouter>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
}

describe("TicketsPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockListOrgMembers.mockResolvedValue([]);
  });

  it("renders assistant draft safely as plain text and allows human confirmation", async () => {
    const xssSubject = "Refund request <img src=x onerror=alert(1)>";
    mockListTickets.mockResolvedValue([
      {
        id: "tkt-1",
        org_id: "org-1",
        subject: xssSubject,
        description: "Low confidence answer",
        status: "draft",
        priority: "high",
        escalation_reason: "low_confidence",
        source: "assistant",
        assigned_to: null,
        customer_id: null,
        conversation_id: null,
        created_by: "user-1",
        confirmed_by: null,
        confirmed_at: null,
        resolved_at: null,
        created_at: "2026-12-12T10:00:00Z",
        updated_at: "2026-12-12T10:00:00Z",
      },
    ]);
    mockConfirmTicketDraft.mockResolvedValue({
      id: "tkt-1",
      status: "open",
    });

    const { container } = renderTickets("support");

    await waitFor(() => {
      expect(screen.getByText(xssSubject)).toBeInTheDocument();
    });
    expect(container.querySelector("img")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: /confirm & open ticket/i }));
    await waitFor(() => {
      expect(mockConfirmTicketDraft).toHaveBeenCalledWith("tkt-1", {});
    });
  });

  it("hides write controls for read_only users", async () => {
    mockListTickets.mockResolvedValue([]);
    renderTickets("read_only");
    await waitFor(() => {
      expect(screen.getByText("No support tickets")).toBeInTheDocument();
    });
    expect(screen.queryByRole("button", { name: /new ticket/i })).not.toBeInTheDocument();
  });
});
