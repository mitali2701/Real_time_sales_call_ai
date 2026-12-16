import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Suspense, lazy, useState } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { PublicOnlyRoute, RequireAuth, RequirePermission } from "./components/guards/RouteGuards";
import { AppShell } from "./components/layout/AppShell";
import { DemoStatusBanner } from "./components/layout/DemoStatusBanner";
import { LoadingState } from "./components/ui/LoadingState";
import { AuthProvider } from "./features/auth/AuthProvider";
import { AcceptInvitePage } from "./pages/AcceptInvitePage";
import { CreateOrgPage } from "./pages/CreateOrgPage";
import { DashboardPage } from "./pages/DashboardPage";
import { ForgotPasswordPage } from "./pages/ForgotPasswordPage";
import { LoginPage } from "./pages/LoginPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { RegisterPage } from "./pages/RegisterPage";
import { ResetPasswordPage } from "./pages/ResetPasswordPage";
import { VerifyEmailPage } from "./pages/VerifyEmailPage";
import { LandingPage } from "./pages/public/LandingPage";
import { PrivacyPage } from "./pages/public/PrivacyPage";
import { TermsPage } from "./pages/public/TermsPage";

const DemoPage = lazy(() =>
  import("./pages/public/DemoPage").then((m) => ({ default: m.DemoPage })),
);
const AnalyticsPage = lazy(() =>
  import("./pages/analytics/AnalyticsPage").then((m) => ({ default: m.AnalyticsPage })),
);
const AssistantPage = lazy(() =>
  import("./pages/assistant/AssistantPage").then((m) => ({ default: m.AssistantPage })),
);
const AuditLogsPage = lazy(() =>
  import("./pages/AuditLogsPage").then((m) => ({ default: m.AuditLogsPage })),
);
const ConversationDetailPage = lazy(() =>
  import("./pages/conversations/ConversationDetailPage").then((m) => ({
    default: m.ConversationDetailPage,
  })),
);
const ConversationsPage = lazy(() =>
  import("./pages/conversations/ConversationsPage").then((m) => ({ default: m.ConversationsPage })),
);
const CrmPage = lazy(() =>
  import("./pages/crm/CrmPage").then((m) => ({ default: m.CrmPage })),
);
const KnowledgePage = lazy(() =>
  import("./pages/knowledge/KnowledgePage").then((m) => ({ default: m.KnowledgePage })),
);
const OnboardingWizardPage = lazy(() =>
  import("./pages/onboarding/OnboardingWizardPage").then((m) => ({
    default: m.OnboardingWizardPage,
  })),
);
const OrgSettingsPage = lazy(() =>
  import("./pages/OrgSettingsPage").then((m) => ({ default: m.OrgSettingsPage })),
);
const ProductsPage = lazy(() =>
  import("./pages/products/ProductsPage").then((m) => ({ default: m.ProductsPage })),
);
const SecurityPage = lazy(() =>
  import("./pages/SecurityPage").then((m) => ({ default: m.SecurityPage })),
);
const TeamSettingsPage = lazy(() =>
  import("./pages/TeamSettingsPage").then((m) => ({ default: m.TeamSettingsPage })),
);
const TicketsPage = lazy(() =>
  import("./pages/tickets/TicketsPage").then((m) => ({ default: m.TicketsPage })),
);
const WorkflowsPage = lazy(() =>
  import("./pages/workflows/WorkflowsPage").then((m) => ({ default: m.WorkflowsPage })),
);

export function AppRoutes() {
  return (
    <Suspense fallback={<LoadingState label="Loading view..." />}>
      <Routes>
      <Route path="/" element={<LandingPage />} />
      <Route path="/demo" element={<DemoPage />} />
      <Route path="/privacy" element={<PrivacyPage />} />
      <Route path="/terms" element={<TermsPage />} />

      <Route element={<PublicOnlyRoute />}>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
      </Route>

      <Route path="/forgot-password" element={<ForgotPasswordPage />} />
      <Route path="/verify-email" element={<VerifyEmailPage />} />
      <Route path="/reset-password" element={<ResetPasswordPage />} />
      <Route path="/accept-invite" element={<AcceptInvitePage />} />

      <Route element={<RequireAuth />}>
        <Route element={<AppShell />}>
          <Route path="/dashboard" element={<DashboardPage />} />
          <Route path="/orgs/new" element={<CreateOrgPage />} />
          <Route element={<RequirePermission permission="users:read" />}>
            <Route path="/settings/team" element={<TeamSettingsPage />} />
          </Route>
          <Route element={<RequirePermission permission="org:read" />}>
            <Route path="/settings/org" element={<OrgSettingsPage />} />
            <Route path="/onboarding" element={<OnboardingWizardPage />} />
          </Route>
          <Route element={<RequirePermission permission="catalog:read" />}>
            <Route path="/products" element={<ProductsPage />} />
          </Route>
          <Route element={<RequirePermission permission="kb:read" />}>
            <Route path="/knowledge" element={<KnowledgePage />} />
          </Route>
          <Route element={<RequirePermission permission="conv:read" />}>
            <Route path="/conversations" element={<ConversationsPage />} />
            <Route path="/conversations/:conversationId" element={<ConversationDetailPage />} />
          </Route>
          <Route element={<RequirePermission permission="crm:read" />}>
            <Route path="/crm" element={<CrmPage />} />
          </Route>
          <Route element={<RequirePermission permission="support:read" />}>
            <Route path="/tickets" element={<TicketsPage />} />
          </Route>
          <Route element={<RequirePermission permission="assistant:use" />}>
            <Route path="/assistant" element={<AssistantPage />} />
          </Route>
          <Route element={<RequirePermission permission="analytics:read" />}>
            <Route path="/analytics" element={<AnalyticsPage />} />
          </Route>
          <Route element={<RequirePermission permission="wf:read" />}>
            <Route path="/workflows" element={<WorkflowsPage />} />
          </Route>
          <Route element={<RequirePermission permission="audit:read" />}>
            <Route path="/settings/audit" element={<AuditLogsPage />} />
          </Route>
          <Route path="/settings/security" element={<SecurityPage />} />
        </Route>
      </Route>

      <Route path="*" element={<NotFoundPage />} />
    </Routes>
    </Suspense>
  );
}

export default function App() {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            retry: false,
            refetchOnWindowFocus: false,
          },
        },
      }),
  );

  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <BrowserRouter>
          <DemoStatusBanner />
          <AppRoutes />
        </BrowserRouter>
      </AuthProvider>
    </QueryClientProvider>
  );
}
