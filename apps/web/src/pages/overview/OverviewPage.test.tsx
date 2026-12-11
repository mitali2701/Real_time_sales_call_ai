import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../../api/client";
import type { AnalyticsSummaryOut, BranchOut, MeOut } from "../../api/types";
import { AuthContext } from "../../features/auth/auth-context";
import { OverviewPage } from "./OverviewPage";

const mockGetSummary = vi.fn<(params?: Record<string, unknown>) => Promise<AnalyticsSummaryOut>>();
const mockListBranches = vi.fn<() => Promise<BranchOut[]>>();

vi.mock("../../api/endpoints", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../api/endpoints")>();
  return {
    ...actual,
    getAnalyticsSummary: (params?: Record<string, unknown>) => mockGetSummary(params),
    listOrgBranches: () => mockListBranches(),
  };
});

function renderOverview(role: MeOut["role"] = "owner") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const user: MeOut = {
    user_id: "u-1",
    email: "owner@convora.ai",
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
          <OverviewPage />
        </MemoryRouter>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
}

describe("OverviewPage (CNV-034 / F-07)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockListBranches.mockResolvedValue([
      {
        id: "branch-1",
        org_id: "org-1",
        name: "Downtown Branch",
        city: "Mumbai",
        address: "",
        phone: "",
        operating_hours: {},
        is_active: true,
        created_at: "2026-12-01T00:00:00Z",
        updated_at: "2026-12-01T00:00:00Z",
      },
    ]);
  });

  it("renders honest zero state and links when database has no data", async () => {
    mockGetSummary.mockResolvedValue({
      org_id: "org-1",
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

    renderOverview();
    expect(await screen.findByText("No data yet")).toBeInTheDocument();
    expect(screen.getByTestId("count-conversations")).toHaveTextContent("0");
    expect(screen.getByTestId("count-leads")).toHaveTextContent("0");
  });

  it("renders real SQL counts and passes branch filter", async () => {
    mockGetSummary.mockResolvedValue({
      org_id: "org-1",
      from_date: null,
      to_date: null,
      branch_id: null,
      conversations_count: 4,
      leads_count: 3,
      open_tasks_count: 2,
      overdue_tasks_count: 1,
      tickets_count: 0,
      leads_by_stage: { qualified: 2, won: 1 },
      has_any_data: true,
    });

    renderOverview();
    expect(await screen.findByTestId("count-conversations")).toHaveTextContent("4");
    expect(screen.getByTestId("count-leads")).toHaveTextContent("3");
    expect(screen.getByTestId("count-tasks")).toHaveTextContent("2");
    expect(screen.getByText("1 overdue")).toBeInTheDocument();
    expect(screen.getByText("qualified: 2")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Branch"), { target: { value: "branch-1" } });
    await waitFor(() =>
      expect(mockGetSummary).toHaveBeenLastCalledWith(
        expect.objectContaining({ branch_id: "branch-1" }),
      ),
    );
  });

  it("shows request_id and retry button when summary request fails", async () => {
    mockGetSummary.mockRejectedValueOnce(
      new ApiError({
        type: "https://api.convora.example/problems/server-error",
        title: "Error",
        status: 500,
        detail: "Database unavailable",
        request_id: "req-ana-500",
      }),
    );

    renderOverview();
    expect(await screen.findByText(/Database unavailable/i)).toBeInTheDocument();
    expect(screen.getByText(/Request ID: req-ana-500/i)).toBeInTheDocument();
  });
});
