import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { AnalyticsSeriesOut, ExportJobOut, MeOut } from "../../api/types";
import { AuthContext } from "../../features/auth/auth-context";
import { AnalyticsPage } from "./AnalyticsPage";

const mockGetSeries = vi.fn<(metric: string, params?: unknown) => Promise<AnalyticsSeriesOut>>();
const mockCreateExport = vi.fn<(payload: unknown) => Promise<ExportJobOut>>();
const mockDownloadCsv = vi.fn<(id: string) => Promise<string>>();

vi.mock("../../api/endpoints", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../../api/endpoints")>();
  return {
    ...actual,
    listOrgBranches: vi.fn().mockResolvedValue([]),
    getAnalyticsSeries: (metric: string, params?: unknown) => mockGetSeries(metric, params),
    createAnalyticsExport: (payload: unknown) => mockCreateExport(payload),
    downloadAnalyticsExportCsv: (id: string) => mockDownloadCsv(id),
  };
});

function renderAnalytics(role: MeOut["role"] = "analyst") {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const user: MeOut = {
    user_id: "user-1",
    email: "analyst@example.com",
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
          <AnalyticsPage />
        </MemoryRouter>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
}

describe("AnalyticsPage", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    if (!URL.createObjectURL) {
      URL.createObjectURL = vi.fn(() => "blob:mock-csv");
    }
    if (!URL.revokeObjectURL) {
      URL.revokeObjectURL = vi.fn();
    }
  });

  it("renders breakdowns, switches metrics, and downloads audited CSV for permitted roles", async () => {
    mockGetSeries.mockResolvedValue({
      org_id: "org-1",
      metric: "leads",
      from_date: null,
      to_date: null,
      branch_id: null,
      total: 4,
      series: [{ bucket: "2026-12-12", count: 4 }],
      breakdown: [{ key: "qualified", label: "Qualified", count: 4 }],
    });
    mockCreateExport.mockResolvedValue({
      id: "job-exp-1",
      org_id: "org-1",
      metric: "leads",
      format: "csv",
      state: "succeeded",
      row_count: 4,
      download_url: "/api/v1/exports/job-exp-1/download",
      created_at: "2026-12-12T10:00:00Z",
      finished_at: "2026-12-12T10:00:01Z",
    });
    mockDownloadCsv.mockResolvedValue("id,title\n1,Safe Lead\n");

    renderAnalytics("analyst");

    expect(await screen.findByText("Qualified")).toBeInTheDocument();
    expect(screen.getByText("Total: 4")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Export CSV/i }));
    await waitFor(() => {
      expect(mockCreateExport).toHaveBeenCalledWith({
        metric: "leads",
        format: "csv",
        from_date: null,
        to_date: null,
        branch_id: null,
      });
      expect(mockDownloadCsv).toHaveBeenCalledWith("job-exp-1");
    });
    expect(await screen.findByText(/Export generated and audited/i)).toBeInTheDocument();
  });

  it("hides Export CSV button for read-only roles without analytics:export permission", async () => {
    mockGetSeries.mockResolvedValue({
      org_id: "org-1",
      metric: "leads",
      from_date: null,
      to_date: null,
      branch_id: null,
      total: 0,
      series: [],
      breakdown: [],
    });
    renderAnalytics("sales");

    expect(await screen.findByText(/No analytics data yet/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Export CSV/i })).not.toBeInTheDocument();
    expect(screen.getByText(/Read-only analytics access/i)).toBeInTheDocument();
  });
});
