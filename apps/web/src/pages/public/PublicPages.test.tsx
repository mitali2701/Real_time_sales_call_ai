import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AppRoutes } from "../../App";
import { AuthContext, type AuthContextValue } from "../../features/auth/auth-context";
import { DemoPage } from "./DemoPage";
import { LandingPage } from "./LandingPage";
import { PrivacyPage } from "./PrivacyPage";
import { TermsPage } from "./TermsPage";

function makeGuestAuth(): AuthContextValue {
  return {
    user: null,
    isLoading: false,
    isAuthenticated: false,
    login: vi.fn(),
    verifyMfa: vi.fn(),
    logout: vi.fn(),
    logoutAll: vi.fn(),
    switchOrganization: vi.fn(),
    refreshUser: vi.fn(),
  };
}

function renderWithAuth(ui: React.ReactNode, initialPath = "/") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <AuthContext.Provider value={makeGuestAuth()}>
        <MemoryRouter initialEntries={[initialPath]}>{ui}</MemoryRouter>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
}

describe("Public SaaS Landing, Interactive Demo & Legal Pages", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders customer-friendly Landing Page at '/' without internal DB/infra jargon and zero unauthenticated API calls", async () => {
    const user = userEvent.setup();
    const fetchSpy = vi.spyOn(globalThis, "fetch");

    const { container } = renderWithAuth(<AppRoutes />, "/");

    expect(
      screen.getByRole("heading", { name: /Every Conversation\. Smarter Decisions\./i }),
    ).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: /Explore Demo/i }).length).toBeGreaterThan(0);
    expect(screen.getAllByRole("link", { name: /Get Started/i }).length).toBeGreaterThan(0);
    expect(
      screen.getByRole("heading", { name: /AI Conversation Intelligence/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: /Grounded Sales Copilot & Assistant/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: /Built With Privacy & Clear Controls First/i }),
    ).toBeInTheDocument();

    // Ensure marketing landing copy avoids exposing internal database/infra jargon
    const textContent = container.textContent ?? "";
    expect(textContent).not.toMatch(/PostgreSQL|NOBYPASSRLS|FORCE ROW|CSRF|Content Security Policy/i);
    expect(textContent).not.toMatch(/Recruiter/i);

    // Switch preview tabs cleanly and verify ARIA tab/tabpanel semantics
    const copilotTab = screen.getByRole("tab", { name: "Copilot" });
    await user.click(copilotTab);
    expect(copilotTab).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tabpanel")).toBeInTheDocument();
    expect(screen.getByText(/Grounded Copilot Suggestion/i)).toBeInTheDocument();

    // Footer legal links exist
    expect(screen.getAllByRole("link", { name: "Privacy Policy" })[0]).toHaveAttribute(
      "href",
      "/privacy",
    );
    expect(screen.getAllByRole("link", { name: "Terms of Service" })[0]).toHaveAttribute(
      "href",
      "/terms",
    );
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("keeps /dashboard protected and redirects unauthenticated visitors to /login", async () => {
    renderWithAuth(<AppRoutes />, "/dashboard");
    expect(
      await screen.findByRole("heading", { name: /Sign in to your workspace/i }),
    ).toBeInTheDocument();
  });

  it("renders read-only interactive /demo with sample data and makes zero backend API calls", async () => {
    const user = userEvent.setup();
    const fetchSpy = vi.spyOn(globalThis, "fetch");

    renderWithAuth(<DemoPage />, "/demo");

    expect(
      screen.getByText(/Interactive Product Demo · Read-Only Sample Data/i),
    ).toBeInTheDocument();
    expect(screen.getByText("Sample Conversations")).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: /Call Analysis & Consent/i }));
    expect(screen.getByText(/AI Call Analysis/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Consent Gate: Active/i }));
    expect(
      screen.getByText(/Audio Capture & Upload Locked Until Consent Recorded/i),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: /Sales Copilot/i }));
    await user.click(screen.getByRole("button", { name: /Simulate Lead Confirmation/i }));
    expect(
      screen.getByText(/no real CRM database record created/i),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: /AI Assistant/i }));
    await user.type(screen.getByLabelText(/Try a simulated knowledge question/i), "warranty");
    await user.click(screen.getByRole("button", { name: /Simulate Query/i }));
    expect(screen.getByText(/Simulated sample match:/i)).toBeInTheDocument();

    await user.click(screen.getByRole("tab", { name: /CRM & Knowledge/i }));
    expect(screen.getByText(/Sample CRM Leads Pipeline/i)).toBeInTheDocument();

    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("renders truthful Privacy Policy and Terms of Service with clear beta and legal notices", () => {
    const { unmount } = renderWithAuth(<PrivacyPage />, "/privacy");
    expect(
      screen.getByRole("heading", { name: /Privacy Policy & Data Handling/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/Beta Transparency Notice — Legal Counsel Review Recommended/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/onboarding@resend\.dev/i)).toBeInTheDocument();
    expect(screen.getByText(/SOC 2, ISO 27001, or HIPAA certification/i)).toBeInTheDocument();
    unmount();

    renderWithAuth(<TermsPage />, "/terms");
    expect(screen.getByRole("heading", { name: /Terms of Service/i })).toBeInTheDocument();
    expect(
      screen.getByText(/Beta Service Terms — Legal Review Recommended/i),
    ).toBeInTheDocument();
    expect(screen.getByText(/Human staff must review and approve/i)).toBeInTheDocument();
  });

  it("shows Go to Workspace CTA on LandingPage when already authenticated", () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <AuthContext.Provider
          value={{
            ...makeGuestAuth(),
            isAuthenticated: true,
            user: {
              user_id: "u1",
              email: "owner@convora.ai",
              email_verified_at: "2026-01-01T00:00:00Z",
              expires_at: "2026-12-31T00:00:00Z",
              mfa_enabled: false,
              mfa_verified: false,
              active_org_id: "org-1",
              role: "owner",
              csrf_token: "csrf-1",
            },
          }}
        >
          <MemoryRouter initialEntries={["/"]}>
            <LandingPage />
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );
    expect(screen.getByRole("link", { name: /Go to Workspace/i })).toHaveAttribute(
      "href",
      "/dashboard",
    );
  });
});
