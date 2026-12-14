import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState } from "react";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { PublicOnlyRoute, RequireAuth, RequirePermission } from "./components/guards/RouteGuards";
import { AppShell } from "./components/layout/AppShell";
import { DemoStatusBanner } from "./components/layout/DemoStatusBanner";
import { AuthProvider } from "./features/auth/AuthProvider";
import { AcceptInvitePage } from "./pages/AcceptInvitePage";
import { AnalyticsPage } from "./pages/analytics/AnalyticsPage";
import { AssistantPage } from "./pages/assistant/AssistantPage";
import { AuditLogsPage } from "./pages/AuditLogsPage";
import { ConversationDetailPage } from "./pages/conversations/ConversationDetailPage";
import { ConversationsPage } from "./pages/conversations/ConversationsPage";
import { CreateOrgPage } from "./pages/CreateOrgPage";
import { CrmPage } from "./pages/crm/CrmPage";
import { DashboardPage } from "./pages/DashboardPage";
import { ForgotPasswordPage } from "./pages/ForgotPasswordPage";
import { KnowledgePage } from "./pages/knowledge/KnowledgePage";
import { LoginPage } from "./pages/LoginPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { OnboardingWizardPage } from "./pages/onboarding/OnboardingWizardPage";
import { OrgSettingsPage } from "./pages/OrgSettingsPage";
import { ProductsPage } from "./pages/products/ProductsPage";
import { RegisterPage } from "./pages/RegisterPage";
import { ResetPasswordPage } from "./pages/ResetPasswordPage";
import { SecurityPage } from "./pages/SecurityPage";
import { TeamSettingsPage } from "./pages/TeamSettingsPage";
import { TicketsPage } from "./pages/tickets/TicketsPage";
import { VerifyEmailPage } from "./pages/VerifyEmailPage";
import { WorkflowsPage } from "./pages/workflows/WorkflowsPage";
import { DemoPage } from "./pages/public/DemoPage";
import { LandingPage } from "./pages/public/LandingPage";
import { PrivacyPage } from "./pages/public/PrivacyPage";
import { TermsPage } from "./pages/public/TermsPage";

export function AppRoutes() {
  return (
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
