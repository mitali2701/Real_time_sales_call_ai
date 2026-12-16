import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Bot, Building2, Lock, MailCheck, Mic, Sparkles } from "lucide-react";
import { Link } from "react-router-dom";
import { getAuthProviders, getReadyStatus, listUserOrganizations } from "../api/endpoints";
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

  const readyQuery = useQuery({
    queryKey: ["system", "ready"],
    queryFn: ({ signal }) => getReadyStatus(signal),
    retry: false,
    staleTime: 60_000,
  });

  const providersQuery = useQuery({
    queryKey: ["auth", "providers"],
    queryFn: () => getAuthProviders(),
    retry: false,
    staleTime: 60_000,
  });
  const maxOrgsPerUser = providersQuery.data?.max_orgs_per_user ?? 3;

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
  const canViewConversations = hasPermission(user?.role, "conv:read");
  const canUseAssistant = hasPermission(user?.role, "assistant:use");
  const canViewOnboarding = hasPermission(user?.role, "org:read");
  const hasQuickLaunchLinks = canViewConversations || canUseAssistant || canViewOnboarding;

  return (
    <div className="space-y-6">
      <section className="overflow-hidden rounded-2xl border border-[#e5ded1] bg-[#fffdf9] shadow-xs">
        <div className="border-b border-[#efe8dc] bg-gradient-to-r from-[#221933] via-[#312549] to-[#43236d] px-6 py-6 text-white">
          <div className="flex flex-wrap items-start justify-between gap-4">
            <div className="min-w-0">
              <p className="text-[11px] font-semibold tracking-wider text-[#c4b5fd] uppercase">
                Active Workspace
              </p>
              <h1 className="mt-1 text-2xl font-bold tracking-tight text-white sm:text-3xl">
                {activeOrg?.name ?? "CONVORA AI Workspace"}
              </h1>
              <p className="mt-1 text-sm text-[#ddd4ee]">
                Signed in as <span className="font-semibold text-white">{user?.email}</span>
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {user?.role ? (
                <span className="inline-flex items-center rounded-full border border-[#a78bfa]/40 bg-[#6d28d9]/40 px-3 py-1 text-xs font-semibold text-[#f3e8ff]">
                  Role: {user.role}
                </span>
              ) : null}
              {activeOrg ? (
                <span className="inline-flex items-center rounded-full border border-white/20 bg-white/10 px-3 py-1 text-xs font-semibold text-white">
                  Plan: {activeOrg.plan}
                </span>
              ) : null}
              {activeOrg?.industry ? (
                <span className="inline-flex items-center rounded-full border border-[#5eead4]/35 bg-[#0f766e]/40 px-3 py-1 text-xs font-semibold text-[#ccf5ea]">
                  Industry: {activeOrg.industry}
                </span>
              ) : null}
            </div>
          </div>
        </div>

        <div className="p-6">
          <div className="grid gap-4 md:grid-cols-3">
            <div className="flex items-start gap-3.5 rounded-2xl border border-[#b4ebd9] bg-[#e9fbf6]/60 p-4">
              <span
                className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#0f766e] text-white shadow-2xs"
                aria-hidden="true"
              >
                <MailCheck className="h-5 w-5" />
              </span>
              <div className="min-w-0">
                <p className="text-sm font-bold text-[#1c1726]">Verified Identity</p>
                <p className="mt-0.5 text-xs leading-relaxed text-[#3c344a]">
                  {user?.email_verified_at ? "Email address verified." : "Verification pending."}{" "}
                  <Link
                    to="/settings/security"
                    className="font-semibold text-[#0f766e] hover:underline"
                  >
                    {user?.mfa_enabled ? "MFA enabled" : "Configure MFA"}
                  </Link>
                </p>
              </div>
            </div>

            <div className="flex items-start gap-3.5 rounded-2xl border border-[#d9c7ff] bg-[#f4efff]/70 p-4">
              <span
                className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#6d28d9] text-white shadow-2xs"
                aria-hidden="true"
              >
                <Lock className="h-5 w-5" />
              </span>
              <div className="min-w-0">
                <p className="text-sm font-bold text-[#1c1726]">Organization Data Isolation</p>
                <p className="mt-0.5 text-xs leading-relaxed text-[#3c344a]">
                  Protected workspace sessions with organization-scoped data boundaries.
                </p>
              </div>
            </div>

            <div className="flex items-start gap-3.5 rounded-2xl border border-[#f7dca2] bg-[#fef6e4]/70 p-4">
              <span
                className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#d97706] text-white shadow-2xs"
                aria-hidden="true"
              >
                <Building2 className="h-5 w-5" />
              </span>
              <div className="min-w-0">
                <p className="text-sm font-bold text-[#1c1726]">
                  {orgsQuery.data?.length ?? 0} Organization(s)
                </p>
                <p className="mt-0.5 text-xs leading-relaxed text-[#3c344a]">
                  Switch workspaces safely from the header organization selector.
                </p>
              </div>
            </div>
          </div>

          {hasQuickLaunchLinks ? (
            <div className="mt-5 flex flex-wrap items-center gap-2.5 border-t border-[#efe8dc] pt-4">
              <span className="text-xs font-bold tracking-wider text-[#716784] uppercase">
                Quick launch:
              </span>
              {canViewConversations ? (
                <Link
                  to="/conversations"
                  className="inline-flex items-center gap-2 rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2 text-xs font-semibold text-[#1c1726] shadow-2xs transition hover:border-[#6d28d9] hover:bg-[#f4efff] hover:text-[#5b21b6]"
                >
                  <Mic className="h-3.5 w-3.5 text-[#6d28d9]" aria-hidden="true" />
                  Record / Upload Call
                  <ArrowRight className="h-3 w-3" aria-hidden="true" />
                </Link>
              ) : null}
              {canUseAssistant ? (
                <Link
                  to="/assistant"
                  className="inline-flex items-center gap-2 rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2 text-xs font-semibold text-[#1c1726] shadow-2xs transition hover:border-[#0f766e] hover:bg-[#e9fbf6] hover:text-[#0f766e]"
                >
                  <Bot className="h-3.5 w-3.5 text-[#0f766e]" aria-hidden="true" />
                  Test AI Assistant
                </Link>
              ) : null}
              {canViewOnboarding ? (
                <Link
                  to="/onboarding"
                  className="inline-flex items-center gap-2 rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2 text-xs font-semibold text-[#1c1726] shadow-2xs transition hover:border-[#d97706] hover:bg-[#fef6e4] hover:text-[#b45309]"
                >
                  <Sparkles className="h-3.5 w-3.5 text-[#d97706]" aria-hidden="true" />
                  Review Setup Wizard
                </Link>
              ) : null}
              {activeOrg ? (
                <Badge
                  tone={
                    readyQuery.data?.model_adapter === "unavailable" ||
                    readyQuery.data?.status === "not_ready"
                      ? "warning"
                      : "plum"
                  }
                  className="ml-auto hidden sm:inline-flex"
                >
                  {readyQuery.data?.model_adapter === "unavailable"
                    ? "AI Unavailable"
                    : readyQuery.data?.status === "ready"
                      ? "Workspace & AI Ready"
                      : "Workspace Ready"}
                </Badge>
              ) : null}
            </div>
          ) : null}
        </div>
      </section>

      {orgsQuery.error ? (
        <Alert error={orgsQuery.error} onRetry={() => void orgsQuery.refetch()} />
      ) : null}

      {!activeOrg && !orgsQuery.isLoading ? (
        <section className="rounded-2xl border border-[#d9c7ff] bg-[#fffdf9] p-6 shadow-xs">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="max-w-2xl">
              <h2 className="text-lg font-bold text-[#1c1726]">Create your organization workspace</h2>
              <p className="mt-1 text-sm leading-relaxed text-[#554c66]">
                Your account identity is verified, and you do not belong to an organization yet.
                Create your workspace (free beta quota: up to {maxOrgsPerUser} owned organizations) or
                explore the read-only interactive demo first.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2.5">
              <Link
                to="/orgs/new"
                className="inline-flex items-center gap-2 rounded-xl bg-[#6d28d9] px-4 py-2.5 text-sm font-semibold text-white shadow-xs transition hover:bg-[#5b21b6]"
              >
                Create Organization <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
              <Link
                to="/demo"
                className="inline-flex items-center gap-2 rounded-xl border border-[#d4cab9] bg-[#faf8f5] px-4 py-2.5 text-sm font-semibold text-[#1c1726] transition hover:bg-[#f3efe8]"
              >
                Explore Demo
              </Link>
            </div>
          </div>
        </section>
      ) : null}

      {canViewAnalytics ? <OverviewPage /> : null}
    </div>
  );
}
