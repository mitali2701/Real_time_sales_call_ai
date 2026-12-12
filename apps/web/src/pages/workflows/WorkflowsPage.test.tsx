import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ApprovalOut, MeOut, WorkflowExecutionOut, WorkflowOut } from "../../api/types";
import { AuthContext } from "../../features/auth/auth-context";
import { WorkflowsPage } from "./WorkflowsPage";

const mockListWorkflows = vi.fn<() => Promise<WorkflowOut[]>>();
const mockCreateWorkflow = vi.fn<(p: unknown) => Promise<WorkflowOut>>();
const mockListExecs = vi.fn<(id: string) => Promise<WorkflowExecutionOut[]>>();
const mockListApprovals = vi.fn<() => Promise<ApprovalOut[]>>();
const mockDecideApproval = vi.fn<(id: string, p: unknown) => Promise<ApprovalOut>>();

vi.mock("../../api/endpoints", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../api/endpoints")>();
  return {
    ...actual,
    listWorkflows: () => mockListWorkflows(),
    createWorkflow: (p: unknown) => mockCreateWorkflow(p),
    updateWorkflow: vi.fn(),
    listWorkflowExecutions: (id: string) => mockListExecs(id),
    listApprovals: () => mockListApprovals(),
    decideApproval: (id: string, p: unknown) => mockDecideApproval(id, p),
  };
});

function renderWorkflows(role: MeOut["role"] = "owner") {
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
          <WorkflowsPage />
        </MemoryRouter>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
}

describe("WorkflowsPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("creates preset workflow rule and lets manager approve pending approval request", async () => {
    const sampleWf: WorkflowOut = {
      id: "wf-1",
      org_id: "org-1",
      name: "Lead Followup Rule",
      trigger_event: "lead.created",
      conditions: {},
      actions: [{ type: "create_follow_up_task" }],
      is_enabled: true,
      retry_max: 3,
      created_by: "user-1",
      created_at: "2026-12-12T00:00:00Z",
      updated_at: "2026-12-12T00:00:00Z",
    };
    const pendingApp: ApprovalOut = {
      id: "app-1",
      org_id: "org-1",
      execution_id: "ex-1",
      action_type: "lead_status_change",
      target_type: "lead",
      target_id: "lead-1",
      requested_by: "workflow",
      requested_by_user_id: null,
      payload_json: { target_stage: "won" },
      status: "pending",
      decided_by: null,
      decision_reason: "",
      decided_at: null,
      created_at: "2026-12-12T00:00:00Z",
      updated_at: "2026-12-12T00:00:00Z",
    };
    mockListWorkflows.mockResolvedValue([sampleWf]);
    mockListExecs.mockResolvedValue([]);
    mockListApprovals.mockResolvedValue([pendingApp]);
    mockCreateWorkflow.mockResolvedValue(sampleWf);
    mockDecideApproval.mockResolvedValue({ ...pendingApp, status: "approved", decided_by: "user-1" });

    renderWorkflows("manager");

    expect(await screen.findByText("Lead Followup Rule")).toBeInTheDocument();
    expect(await screen.findByText("lead_status_change")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/Rule name/i), { target: { value: "Escalation Alert" } });
    fireEvent.click(screen.getByRole("button", { name: /Create Rule/i }));

    await waitFor(() => {
      expect(mockCreateWorkflow).toHaveBeenCalled();
    });

    fireEvent.click(screen.getByRole("button", { name: /Approve/i }));
    await waitFor(() => {
      expect(mockDecideApproval).toHaveBeenCalledWith("app-1", {
        decision: "approve",
        reason: "",
      });
    });
  });
});
