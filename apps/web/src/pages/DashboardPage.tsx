import { useQuery } from "@tanstack/react-query";
import { Building2, Lock, MailCheck, Shield } from "lucide-react";
import { Link } from "react-router-dom";
import { listUserOrganizations } from "../api/endpoints";
import { Alert } from "../components/ui/Alert";
import { Badge } from "../components/ui/Badge";
import { EmptyState, LoadingState } from "../components/ui/LoadingState";
import { useAuth } from "../features/auth/auth-context";
import { hasPermission } from "../lib/permissions";

const FUTURE_WORKFLOWS: ReadonlyArray<{
  name: string;
  detail: string;
  active?: boolean;
}> = [
  {
    name: "Real-Time Sales Call Assistant",
    detail: "Live call capture, transcription, and coaching suggestions ship in M3.",
  },
  {
    name: "Knowledge Base & Catalog Grounding",
    detail: "Hybrid pgvector RAG ingestion and products/offers catalogue are active in M2.",
    active: true,
  },
  {
    name: "CRM Sync, Follow-Ups & Analytics",
    detail: "Pipeline updates, automated call summaries, and team KPIs ship in M3–M4.",
  },
];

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
  const canManageTeam = hasPermission(user?.role, "users:read");
  const canViewOrg = hasPermission(user?.role, "org:read");
  const canViewAudit = hasPermission(user?.role, "audit:read");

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

      <EmptyState
        title="No active sales calls yet"
        description="Your organization authentication, RBAC permissions, and audit trail are ready. Conversation analytics and call workflows will appear here as later milestones ship."
        action={
          <div className="flex flex-wrap justify-center gap-3">
            {canManageTeam ? (
              <Link
                to="/settings/team"
                className="inline-flex items-center rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
              >
                Manage team &amp; invitations
              </Link>
            ) : null}
            {canViewOrg ? (
              <Link
                to="/onboarding"
                className="inline-flex items-center rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800"
              >
                Onboarding wizard
              </Link>
            ) : null}
            {canViewOrg ? (
              <Link
                to="/settings/org"
                className="inline-flex items-center rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-800 hover:bg-slate-50"
              >
                Organization settings
              </Link>
            ) : null}
            {canViewAudit ? (
              <Link
                to="/settings/audit"
                className="inline-flex items-center rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-800 hover:bg-slate-50"
              >
                View audit logs
              </Link>
            ) : null}
          </div>
        }
      />

      <section aria-labelledby="upcoming-heading" className="space-y-3">
        <div className="flex items-center gap-2">
          <Shield className="h-4 w-4 text-slate-500" />
          <h2 id="upcoming-heading" className="text-sm font-semibold text-slate-700">
            Upcoming Platform Capabilities
          </h2>
        </div>
        <div className="grid gap-4 md:grid-cols-3">
          {FUTURE_WORKFLOWS.map((card) => (
            <div key={card.name} className="rounded-xl border border-slate-200 bg-white p-5">
              <div className="flex items-center justify-between gap-2">
                <h3 className="text-sm font-semibold text-slate-900">{card.name}</h3>
                <Badge tone={card.active ? "success" : "muted"}>
                  {card.active ? "Active in M2" : "Not yet available"}
                </Badge>
              </div>
              <p className="mt-2 text-xs leading-relaxed text-slate-600">{card.detail}</p>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
