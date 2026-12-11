import { useQuery } from "@tanstack/react-query";
import { Building2, Lock, MailCheck } from "lucide-react";
import { Link } from "react-router-dom";
import { listUserOrganizations } from "../api/endpoints";
import { Alert } from "../components/ui/Alert";
import { Badge } from "../components/ui/Badge";
import { LoadingState } from "../components/ui/LoadingState";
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
    return <LoadingState label="Loading workspace..." />;
  }

  const activeOrg = (orgsQuery.data ?? []).find((o) => o.id === user?.active_org_id);
  const canViewAnalytics = hasPermission(user?.role, "analytics:read");

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-slate-200 bg-white p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <p className="text-xs font-semibold tracking-wider text-indigo-600 uppercase">
              Active Workspace
            </p>
            <h1 className="mt-1 text-2xl font-bold text-slate-900">
              {activeOrg?.name ?? "CONVORA AI Workspace"}
            </h1>
            <p className="mt-1 text-sm text-slate-600">
              Signed in as <span className="font-medium text-slate-900">{user?.email}</span>
            </p>
          </div>
          <div className="flex items-center gap-2">
            {user?.role ? <Badge tone="brand">Role: {user.role}</Badge> : null}
            {activeOrg ? <Badge tone="neutral">Plan: {activeOrg.plan}</Badge> : null}
          </div>
        </div>

        <div className="mt-6 grid gap-4 sm:grid-cols-3">
          <div className="flex items-start gap-3 rounded-lg border border-slate-200 bg-slate-50 p-4">
            <MailCheck className="mt-0.5 h-5 w-5 text-emerald-600" />
            <div>
              <p className="text-sm font-semibold text-slate-900">Verified Identity</p>
              <p className="text-xs text-slate-600">
                {user?.email_verified_at ? "Email address verified." : "Verification pending."}
                {" "}
                <Link to="/settings/security" className="font-medium text-indigo-600 hover:underline">
                  {user?.mfa_enabled ? "MFA enabled" : "Configure MFA"}
                </Link>
              </p>
            </div>
          </div>
          <div className="flex items-start gap-3 rounded-lg border border-slate-200 bg-slate-50 p-4">
            <Lock className="mt-0.5 h-5 w-5 text-indigo-600" />
            <div>
              <p className="text-sm font-semibold text-slate-900">Tenant RLS Active</p>
              <p className="text-xs text-slate-600">
                Server-bound session cookies with PostgreSQL row isolation.
              </p>
            </div>
          </div>
          <div className="flex items-start gap-3 rounded-lg border border-slate-200 bg-slate-50 p-4">
            <Building2 className="mt-0.5 h-5 w-5 text-slate-700" />
            <div>
              <p className="text-sm font-semibold text-slate-900">
                {orgsQuery.data?.length ?? 0} Organization(s)
              </p>
              <p className="text-xs text-slate-600">
                Switch workspaces safely from the header selector.
              </p>
            </div>
          </div>
        </div>
      </div>

      {orgsQuery.error ? <Alert error={orgsQuery.error} onRetry={() => void orgsQuery.refetch()} /> : null}

      {canViewAnalytics ? <OverviewPage /> : null}
    </div>
  );
}
