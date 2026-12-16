import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { MeOut } from "./api/types";
import { AppShell } from "./components/layout/AppShell";
import { AuthContext } from "./features/auth/auth-context";
import { SecurityPage } from "./pages/SecurityPage";
import { OrgSettingsPage } from "./pages/OrgSettingsPage";
import { CrmPage } from "./pages/crm/CrmPage";

const mockListOrgs = vi.fn();
const mockListNotifications = vi.fn();
const mockMarkNotificationRead = vi.fn();
const mockChangeMyPassword = vi.fn();
const mockExportMyData = vi.fn();
const mockGetMfaStatus = vi.fn();
const mockRegenerateRecoveryCodes = vi.fn();
const mockDisableMfa = vi.fn();
const mockGetActiveOrg = vi.fn();
const mockListTemplates = vi.fn();
const mockGetActiveOrgTemplate = vi.fn();
const mockGetOrgAiSettings = vi.fn();
const mockUpdateOrgAiSettings = vi.fn();
const mockGetAiHealth = vi.fn();
const mockGetOrgRetentionPolicy = vi.fn();
const mockUpdateOrgRetentionPolicy = vi.fn();
const mockRunOrgRetentionPurge = vi.fn();
const mockGetCrmStages = vi.fn();
const mockListCustomers = vi.fn();
const mockGetCustomerDetail = vi.fn();
const mockListLeads = vi.fn();
const mockListTasks = vi.fn();
const mockUpdateCustomer = vi.fn();
const mockExportCustomerPrivacy = vi.fn();
const mockDeleteCustomerPrivacy = vi.fn();

vi.mock("./api/endpoints", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./api/endpoints")>();
  return {
    ...actual,
    listUserOrganizations: () => mockListOrgs(),
    listNotifications: (unread?: boolean) => mockListNotifications(unread),
    markNotificationRead: (id: string) => mockMarkNotificationRead(id),
    changeMyPassword: (p: unknown) => mockChangeMyPassword(p),
    exportMyData: () => mockExportMyData(),
    getMfaStatus: () => mockGetMfaStatus(),
    regenerateRecoveryCodes: () => mockRegenerateRecoveryCodes(),
    disableMfa: () => mockDisableMfa(),
    getActiveOrganization: () => mockGetActiveOrg(),
    listIndustryTemplates: () => mockListTemplates(),
    getActiveOrgTemplate: () => mockGetActiveOrgTemplate(),
    getOrgAiSettings: () => mockGetOrgAiSettings(),
    updateOrgAiSettings: (p: unknown) => mockUpdateOrgAiSettings(p),
    getAiHealth: () => mockGetAiHealth(),
    getOrgRetentionPolicy: () => mockGetOrgRetentionPolicy(),
    updateOrgRetentionPolicy: (p: unknown) => mockUpdateOrgRetentionPolicy(p),
    runOrgRetentionPurge: () => mockRunOrgRetentionPurge(),
    getCrmStages: () => mockGetCrmStages(),
    listCustomers: (q?: string) => mockListCustomers(q),
    getCustomerDetail: (id: string) => mockGetCustomerDetail(id),
    listLeads: () => mockListLeads(),
    listTasks: () => mockListTasks(),
    updateCustomer: (id: string, p: unknown) => mockUpdateCustomer(id, p),
    exportCustomerPrivacy: (id: string) => mockExportCustomerPrivacy(id),
    deleteCustomerPrivacy: (id: string) => mockDeleteCustomerPrivacy(id),
  };
});

function makeUser(role: MeOut["role"] = "owner"): MeOut {
  return {
    user_id: "user-1",
    email: "owner@convora.example",
    email_verified_at: "2026-01-01T00:00:00Z",
    expires_at: "2026-12-31T00:00:00Z",
    mfa_enabled: true,
    mfa_verified: true,
    active_org_id: "org-1",
    role,
    csrf_token: "csrf-token",
  };
}

function renderWithAuth(ui: React.ReactElement, role: MeOut["role"] = "owner") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <AuthContext.Provider
        value={{
          user: makeUser(role),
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
        {ui}
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
}

describe("Completion features regression suite", () => {
  const origCreateObjectURL = URL.createObjectURL;
  const origRevokeObjectURL = URL.revokeObjectURL;

  beforeEach(() => {
    vi.clearAllMocks();
    URL.createObjectURL = vi.fn(() => "blob:convora-test");
    URL.revokeObjectURL = vi.fn();
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  });

  afterEach(() => {
    URL.createObjectURL = origCreateObjectURL;
    URL.revokeObjectURL = origRevokeObjectURL;
    vi.restoreAllMocks();
  });

  it("AppShell notifications bell shows unread count, marks read, and closes on Escape", async () => {
    const user = userEvent.setup();
    mockListOrgs.mockResolvedValue([
      {
        id: "org-1",
        name: "Apex Motors",
        industry: "car_showroom",
        status: "active",
        plan: "free",
        role: "owner",
        membership_status: "active",
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z",
      },
    ]);
    mockListNotifications.mockResolvedValue([
      {
        id: "n-1",
        org_id: "org-1",
        user_id: "user-1",
        title: "Lead follow-up due",
        body: "Call Rhea Nair",
        kind: "info",
        resource_type: "task",
        resource_id: null,
        is_read: false,
        created_at: "2026-01-01T00:00:00Z",
      },
    ]);
    mockMarkNotificationRead.mockResolvedValue({
      id: "n-1",
      org_id: "org-1",
      user_id: "user-1",
      title: "Lead follow-up due",
      body: "Call Rhea Nair",
      kind: "info",
      resource_type: "task",
      resource_id: null,
      is_read: true,
      created_at: "2026-01-01T00:00:00Z",
    });

    renderWithAuth(
      <MemoryRouter initialEntries={["/dashboard"]}>
        <Routes>
          <Route element={<AppShell />}>
            <Route path="/dashboard" element={<div>Home Body</div>} />
          </Route>
        </Routes>
      </MemoryRouter>,
    );

    const bell = await screen.findByRole("button", { name: /Notifications \(1 unread\)/i });
    await user.click(bell);

    const dialog = screen.getByRole("dialog", { name: /Notifications/i });
    expect(within(dialog).getByText("Lead follow-up due")).toBeInTheDocument();

    await user.click(within(dialog).getByRole("button", { name: /^Read$/i }));
    await waitFor(() => expect(mockMarkNotificationRead).toHaveBeenCalledWith("n-1"));

    await user.keyboard("{Escape}");
    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: /Notifications/i })).not.toBeInTheDocument(),
    );
  });

  it("SecurityPage validates password update, exports account JSON, and confirms MFA disable", async () => {
    const user = userEvent.setup();
    mockGetMfaStatus.mockResolvedValue({
      enabled: true,
      step_up_verified: true,
      step_up_expires_at: "2026-12-31T00:00:00Z",
      recovery_codes_remaining: 8,
    });
    mockChangeMyPassword.mockResolvedValue({ message: "Password updated." });
    mockExportMyData.mockResolvedValue({
      exported_at: "2026-01-01T00:00:00Z",
      user_id: "user-1",
      email: "owner@convora.example",
      email_verified_at: "2026-01-01T00:00:00Z",
      mfa_enabled: true,
      active_org_id: "org-1",
      active_role: "owner",
      memberships: [],
    });
    mockDisableMfa.mockResolvedValue({ message: "MFA disabled." });

    renderWithAuth(
      <MemoryRouter initialEntries={["/settings/security"]}>
        <Routes>
          <Route path="/settings/security" element={<SecurityPage />} />
          <Route path="/login" element={<div>Login View</div>} />
        </Routes>
      </MemoryRouter>,
    );

    await user.click(screen.getByRole("button", { name: /Export my account data/i }));
    await waitFor(() => expect(mockExportMyData).toHaveBeenCalled());

    await user.click(await screen.findByRole("button", { name: /^Disable MFA$/i }));
    const confirmDialog = screen.getByRole("dialog");
    expect(within(confirmDialog).getByText(/Disable Two-Factor Authentication/i)).toBeInTheDocument();
    await user.click(within(confirmDialog).getByRole("button", { name: /Disable MFA/i }));
    await waitFor(() => expect(mockDisableMfa).toHaveBeenCalled());

    await user.type(screen.getByLabelText(/Current password/i), "StrongPassword!1234");
    await user.type(screen.getByLabelText(/^New password/i), "BrandNewStrongPass!5678");
    await user.type(screen.getByLabelText(/Confirm new password/i), "BrandNewStrongPass!5678");
    await user.click(screen.getByRole("button", { name: /Update password/i }));

    await waitFor(() =>
      expect(mockChangeMyPassword).toHaveBeenCalledWith({
        current_password: "StrongPassword!1234",
        new_password: "BrandNewStrongPass!5678",
      }),
    );
  });

  it("OrgSettingsPage loads AI & Retention settings and runs owner retention purge after confirmation", async () => {
    const user = userEvent.setup();
    mockGetActiveOrg.mockResolvedValue({
      id: "org-1",
      name: "Apex Motors",
      industry: "car_showroom",
      status: "active",
      plan: "free",
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
    });
    mockListTemplates.mockResolvedValue([]);
    mockGetActiveOrgTemplate.mockResolvedValue({
      org_id: "org-1",
      template_slug: "car_showroom",
      template_version: 1,
      latest_available_version: 1,
      upgrade_available: false,
      effective_template: {
        name: "Car Showroom",
        support_class: "class_a",
        description: "Showroom template",
        disclaimers: [],
        assistant_prompt_rules: { disclaimer: "" },
      },
      effective_product_schema: { type: "object", properties: {}, required: [] },
      custom_overrides: {},
    });
    mockGetOrgAiSettings.mockResolvedValue({
      tone: "professional",
      response_language: "en",
      escalation_rules: ["refund"],
      cloud_opt_in: true,
      required_confirmation_phrase: "ENABLE CLOUD INFERENCE",
    });
    mockGetAiHealth.mockResolvedValue({
      status: "healthy",
      provider: "gemini",
      primary_model: "gemini-3.8-flash",
      secondary_model: "gemini-3.5-flash-lite",
      fallback_model: "",
      primary_healthy: true,
      secondary_healthy: true,
      fallback_healthy: false,
      fallback_provider: "",
      fallback_active: false,
      latency_ms: 42,
    });
    mockGetOrgRetentionPolicy.mockResolvedValue({
      transcript_days: 180,
      audit_days: 730,
      audio_retention_enabled: false,
      audio_days: 30,
      consent_notice: "Call recording notice.",
      updated_at: "2026-01-01T00:00:00Z",
    });
    mockRunOrgRetentionPurge.mockResolvedValue({
      conversations_deleted: 2,
      audio_blobs_removed: 1,
    });

    renderWithAuth(
      <MemoryRouter>
        <OrgSettingsPage />
      </MemoryRouter>,
    );

    expect(await screen.findByText(/gemini: gemini-3\.8-flash \(healthy\)/i)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Run retention purge now/i }));
    const purgeDialog = screen.getByRole("dialog");
    await user.click(within(purgeDialog).getByRole("button", { name: /Purge expired data/i }));
    await waitFor(() => expect(mockRunOrgRetentionPurge).toHaveBeenCalled());
    expect(
      await screen.findByText(/Purge complete: 2 expired conversation\(s\) and 1 audio object\(s\)/i),
    ).toBeInTheDocument();
  });

  it("CrmPage supports customer edit, shows linked leads/tasks, and owner GDPR export/delete", async () => {
    const user = userEvent.setup();
    mockGetCrmStages.mockResolvedValue(["new", "qualified"]);
    mockListCustomers.mockResolvedValue([
      {
        id: "cust-1",
        org_id: "org-1",
        full_name: "Rhea Nair",
        email: "rhea@synthetic.example",
        phone: "555-0101",
        source: "manual",
        owner_user_id: "user-1",
        preferences: {},
        tags: [],
        created_at: "2026-01-01T00:00:00Z",
      },
    ]);
    mockListLeads.mockResolvedValue([]);
    mockListTasks.mockResolvedValue([]);
    mockGetCustomerDetail.mockResolvedValue({
      customer: {
        id: "cust-1",
        org_id: "org-1",
        full_name: "Rhea Nair",
        email: "rhea@synthetic.example",
        phone: "555-0101",
        source: "manual",
        owner_user_id: "user-1",
        preferences: {},
        tags: [],
        created_at: "2026-01-01T00:00:00Z",
      },
      timeline: [],
      leads: [
        {
          id: "l-1",
          org_id: "org-1",
          customer_id: "cust-1",
          title: "Creta Inquiry",
          stage: "qualified",
          score: 80,
          source: "manual",
          assigned_to: null,
          interested_product_ids: [],
          created_from_conversation: null,
          notes: "",
          created_at: "2026-01-01T00:00:00Z",
          updated_at: "2026-01-01T00:00:00Z",
        },
      ],
      tasks: [
        {
          id: "t-1",
          org_id: "org-1",
          customer_id: "cust-1",
          lead_id: null,
          title: "Send brochure",
          status: "open",
          due_at: null,
          assigned_to: null,
          created_at: "2026-01-01T00:00:00Z",
          updated_at: "2026-01-01T00:00:00Z",
        },
      ],
    });
    mockUpdateCustomer.mockResolvedValue({
      id: "cust-1",
      org_id: "org-1",
      full_name: "Rhea Nair-Updated",
      email: "rhea@synthetic.example",
      phone: "555-0199",
      source: "manual",
      owner_user_id: "user-1",
      preferences: {},
      tags: [],
      created_at: "2026-01-01T00:00:00Z",
    });
    mockExportCustomerPrivacy.mockResolvedValue({
      exported_at: "2026-01-01T00:00:00Z",
      customer: {
        id: "cust-1",
        org_id: "org-1",
        full_name: "Rhea Nair",
        email: "rhea@synthetic.example",
        phone: "555-0101",
        source: "manual",
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z",
      },
      conversations: [],
    });
    mockDeleteCustomerPrivacy.mockResolvedValue({
      customer_id: "cust-1",
      conversations_deleted: 1,
      audio_blobs_removed: 0,
    });

    renderWithAuth(
      <MemoryRouter>
        <CrmPage />
      </MemoryRouter>,
    );

    await user.click(await screen.findByRole("button", { name: /Customers \(1\)/i }));
    await user.click(await screen.findByRole("button", { name: /Rhea Nair/i }));

    expect(await screen.findByText("Creta Inquiry")).toBeInTheDocument();
    expect(screen.getByText("Send brochure")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Edit customer/i }));
    const nameInput = screen.getByLabelText(/^Edit full name$/i);
    await user.clear(nameInput);
    await user.type(nameInput, "Rhea Nair-Updated");
    await user.click(screen.getByRole("button", { name: /^Save changes$/i }));
    await waitFor(() =>
      expect(mockUpdateCustomer).toHaveBeenCalledWith("cust-1", {
        full_name: "Rhea Nair-Updated",
        email: "rhea@synthetic.example",
        phone: "555-0101",
      }),
    );

    await user.click(screen.getByRole("button", { name: /Export data JSON/i }));
    await waitFor(() => expect(mockExportCustomerPrivacy).toHaveBeenCalledWith("cust-1"));

    await user.click(screen.getByRole("button", { name: /Delete customer & calls/i }));
    const delDialog = screen.getByRole("dialog");
    await user.click(within(delDialog).getByRole("button", { name: /Permanently delete/i }));
    await waitFor(() => expect(mockDeleteCustomerPrivacy).toHaveBeenCalledWith("cust-1"));
  });
});
