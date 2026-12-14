import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Bot, Building2, Lock, MailCheck, Mic, Sparkles } from "lucide-react";
import { Link } from "react-router-dom";
import { listUserOrganizations } from "../api/endpoints";
import { Alert } from "../components/ui/Alert";
import { Badge } from "../components/ui/Badge";
import { KpiSkeletonGrid } from "../components/ui/Skeleton";
import { useAuth } from "../features/auth/auth-context";
import { hasPermission } from "../lib/permissions";
import { OverviewPage } from "./overview/OverviewPage";

export function DashboardPage() {
  const { user } = useAuth();
  const orgsQuery = useQuery({
    queryKey: ["user", user?.user_id, "orgs"],
    queryFn: listUserOrganizations,
    enabled: Boolean(user),
  });

  if (orgsQuery.isLoading) {
    return (
      <div className="space-y-6" role="status" aria-label="Loading workspace">
        <KpiSkeletonGrid count={3} />
        <KpiSkeletonGrid count={4} />
      </div>
    );
  }

  const activeOrg = (orgsQuery.data ?? []).find((o) => o.id === user?.active_org_id);
  const canViewAnalytics = hasPermission(user?.role, "analytics:read");

  return (
    <div className="space-y-6">
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <p className="text-xs font-semibold tracking-wider text-indigo-600 uppercase">
              Active Workspace
            </p>
            <h1 className="mt-1 text-2xl font-bold tracking-tight text-slate-900">
              {activeOrg?.name ?? "CONVORA AI Workspace"}
            </h1>
            <p className="mt-1 text-sm text-slate-600">
              Signed in as <span className="font-medium text-slate-900">{user?.email}</span>
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {user?.role ? <Badge tone="brand">Role: {user.role}</Badge> : null}
            {activeOrg ? <Badge tone="neutral">Plan: {activeOrg.plan}</Badge> : null}
            {activeOrg?.industry ? (
              <Badge tone="muted">Industry: {activeOrg.industry}</Badge>
            ) : null}
          </div>
        </div>

        <div className="mt-6 grid gap-4 sm:grid-cols-3">
          <div className="flex items-start gap-3 rounded-xl border border-slate-200 bg-slate-50/80 p-4">
            <MailCheck className="mt-0.5 h-5 w-5 shrink-0 text-emerald-600" aria-hidden="true" />
            <div>
              <p className="text-sm font-semibold text-slate-900">Verified Identity</p>
              <p className="mt-0.5 text-xs text-slate-600">
                {user?.email_verified_at ? "Email address verified." : "Verification pending."}
                {" "}
                <Link to="/settings/security" className="font-medium text-indigo-600 hover:underline">
                  {user?.mfa_enabled ? "MFA enabled" : "Configure MFA"}
                </Link>
              </p>
            </div>
          </div>
          <div className="flex items-start gap-3 rounded-xl border border-slate-200 bg-slate-50/80 p-4">
            <Lock className="mt-0.5 h-5 w-5 shrink-0 text-indigo-600" aria-hidden="true" />
            <div>
              <p className="text-sm font-semibold text-slate-900">Tenant RLS Active</p>
              <p className="mt-0.5 text-xs text-slate-600">
                Server-bound session cookies with PostgreSQL row isolation.
              </p>
            </div>
          </div>
          <div className="flex items-start gap-3 rounded-xl border border-slate-200 bg-slate-50/80 p-4">
            <Building2 className="mt-0.5 h-5 w-5 shrink-0 text-slate-700" aria-hidden="true" />
            <div>
              <p className="text-sm font-semibold text-slate-900">
                {orgsQuery.data?.length ?? 0} Organization(s)
              </p>
              <p className="mt-0.5 text-xs text-slate-600">
                Switch workspaces safely from the header selector.
              </p>
            </div>
          </div>
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-4">
          <span className="text-xs font-semibold tracking-wider text-slate-500 uppercase">
            Quick launch:
          </span>
          <Link
            to="/conversations"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-indigo-50 hover:text-indigo-700"
          >
            <Mic className="h-3.5 w-3.5 text-indigo-600" aria-hidden="true" />
            Record / Upload Call
            <ArrowRight className="h-3 w-3" aria-hidden="true" />
          </Link>
          <Link
            to="/assistant"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-indigo-50 hover:text-indigo-700"
          >
            <Bot className="h-3.5 w-3.5 text-indigo-600" aria-hidden="true" />
            Test AI Assistant
          </Link>
          <Link
            to="/onboarding"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-800 hover:bg-indigo-50 hover:text-indigo-700"
          >
            <Sparkles className="h-3.5 w-3.5 text-indigo-600" aria-hidden="true" />
            Review Setup Wizard
          </Link>
        </div>
      </section>

      {orgsQuery.error ? <Alert error={orgsQuery.error} onRetry={() => void orgsQuery.refetch()} /> : null}

      {canViewAnalytics ? <OverviewPage /> : null}
    </div>
  );
}
