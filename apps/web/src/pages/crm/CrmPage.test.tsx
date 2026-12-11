import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { CrmCustomer, CrmLead, CrmTask, MeOut } from "../../api/types";
import { AuthContext } from "../../features/auth/auth-context";
import { CrmPage } from "./CrmPage";

const mockGetCrmStages = vi.fn<() => Promise<string[]>>();
const mockListCustomers = vi.fn<() => Promise<CrmCustomer[]>>();
const mockCreateCustomer = vi.fn();
const mockGetCustomerDetail = vi.fn();
const mockListLeads = vi.fn<() => Promise<CrmLead[]>>();
const mockCreateLead = vi.fn();
const mockUpdateLead = vi.fn();
const mockListTasks = vi.fn<() => Promise<CrmTask[]>>();
const mockCreateTask = vi.fn();
const mockUpdateTask = vi.fn();

vi.mock("../../api/endpoints", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../api/endpoints")>();
  return {
    ...actual,
    getCrmStages: () => mockGetCrmStages(),
    listCustomers: () => mockListCustomers(),
    createCustomer: (payload: unknown) => mockCreateCustomer(payload),
    getCustomerDetail: (id: string) => mockGetCustomerDetail(id),
    listLeads: () => mockListLeads(),
    createLead: (payload: unknown, idem?: string) => mockCreateLead(payload, idem),
    updateLead: (id: string, payload: unknown) => mockUpdateLead(id, payload),
    listTasks: () => mockListTasks(),
    createTask: (payload: unknown) => mockCreateTask(payload),
    updateTask: (id: string, payload: unknown) => mockUpdateTask(id, payload),
  };
});

function renderCrm(role: MeOut["role"] = "owner") {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const user: MeOut = {
    user_id: "user-1",
    email: "owner@example.com",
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
          <CrmPage />
        </MemoryRouter>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
}

describe("CrmPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockGetCrmStages.mockResolvedValue(["new", "qualified", "won"]);
    mockListTasks.mockResolvedValue([]);
  });

  it("renders empty leads state and allows creating and moving a lead stage", async () => {
    mockListCustomers.mockResolvedValue([
      {
        id: "cust-1",
        org_id: "org-1",
        full_name: "Asha Rao",
        email: "asha@example.com",
        phone: "",
        source: "manual",
        owner_user_id: "user-1",
        preferences: {},
        tags: [],
        created_at: "2026-12-11T00:00:00Z",
        updated_at: "2026-12-11T00:00:00Z",
      },
    ]);
    const lead: CrmLead = {
      id: "lead-1",
      org_id: "org-1",
      customer_id: "cust-1",
      customer_name: "Asha Rao",
      title: "Showroom SUV Inquiry",
      stage: "new",
      score: 80,
      source: "manual",
      assigned_to: "user-1",
      interested_product_ids: [],
      created_from_conversation: null,
      idempotency_key: null,
      notes: "",
      tags: [],
      created_at: "2026-12-11T00:00:00Z",
      updated_at: "2026-12-11T00:00:00Z",
    };
    mockListLeads.mockResolvedValueOnce([]).mockResolvedValue([lead]);
    mockCreateLead.mockResolvedValue(lead);
    mockUpdateLead.mockResolvedValue({ ...lead, stage: "qualified" });

    renderCrm("owner");

    expect(await screen.findByText(/No leads yet/i)).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Lead customer"), { target: { value: "cust-1" } });
    fireEvent.change(screen.getByLabelText("Deal title"), {
      target: { value: "Showroom SUV Inquiry" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Add Lead/i }));

    await waitFor(() => expect(mockCreateLead).toHaveBeenCalledTimes(1));
    expect(await screen.findByText("Showroom SUV Inquiry")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Move stage for Showroom SUV Inquiry"), {
      target: { value: "qualified" },
    });
    expect(await screen.findByText(/Confirm stage move/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Confirm Move/i }));

    await waitFor(() =>
      expect(mockUpdateLead).toHaveBeenCalledWith("lead-1", { stage: "qualified" }),
    );
  });

  it("hides write controls for read-only analyst role and supports follow-up completion", async () => {
    mockListCustomers.mockResolvedValue([]);
    mockListLeads.mockResolvedValue([]);
    mockListTasks.mockResolvedValue([
      {
        id: "task-1",
        org_id: "org-1",
        title: "Follow up on quote",
        description: "",
        status: "open",
        due_at: "2020-01-01T00:00:00Z",
        assigned_to: "user-1",
        customer_id: null,
        lead_id: null,
        ticket_id: null,
        created_by: "user-1",
        completed_at: null,
        created_at: "2026-12-11T00:00:00Z",
        updated_at: "2026-12-11T00:00:00Z",
      },
    ]);

    renderCrm("analyst");
    await screen.findByText(/No leads yet/i);
    expect(screen.queryByRole("button", { name: /Add Lead/i })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Follow-up Tasks/i }));
    expect(await screen.findByText("Follow up on quote")).toBeInTheDocument();
    expect(screen.getByText("Overdue")).toBeInTheDocument();
  });
});
