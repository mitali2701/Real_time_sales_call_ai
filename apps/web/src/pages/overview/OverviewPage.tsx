import { useQuery } from "@tanstack/react-query";
import { Calendar, MessageSquare, RefreshCw, Ticket, TrendingUp } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "../../api/client";
import { getAnalyticsSummary, listOrgBranches } from "../../api/endpoints";
import { Alert } from "../../components/ui/Alert";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { EmptyState, LoadingState } from "../../components/ui/LoadingState";
import { useAuth } from "../../features/auth/auth-context";
import { hasPermission } from "../../lib/permissions";

const STAGE_FILL_CLASSES = [
  "fill-[#6d28d9]",
  "fill-[#0d9488]",
  "fill-[#d97706]",
  "fill-[#059669]",
  "fill-[#dc4a38]",
  "fill-[#463666]",
] as const;

const STAGE_BADGE_TONES = ["brand", "teal", "warning", "success", "coral", "plum"] as const;

export function OverviewPage() {
  const { user } = useAuth();
  const orgId = user?.active_org_id ?? null;
  const canReadOrg = hasPermission(user?.role, "org:read");

  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const [branchId, setBranchId] = useState("");

  const [prevOrgId, setPrevOrgId] = useState(orgId);
  if (prevOrgId !== orgId) {
    setPrevOrgId(orgId);
    setFromDate("");
    setToDate("");
    setBranchId("");
  }

  const branchesQuery = useQuery({
    queryKey: ["org", orgId, "branches"],
    queryFn: listOrgBranches,
    enabled: Boolean(orgId && canReadOrg),
  });

  const summaryQuery = useQuery({
    queryKey: ["analytics", orgId, "summary", fromDate, toDate, branchId],
    queryFn: () =>
      getAnalyticsSummary({
        from_date: fromDate ? new Date(`${fromDate}T00:00:00Z`).toISOString() : undefined,
        to_date: toDate ? new Date(`${toDate}T23:59:59Z`).toISOString() : undefined,
        branch_id: branchId || undefined,
      }),
    enabled: Boolean(orgId),
  });

  const branches = branchesQuery.data ?? [];

  if (summaryQuery.isLoading) {
    return <LoadingState label="Loading real workspace counts..." />;
  }

  if (summaryQuery.error) {
    const err = summaryQuery.error;
    const detail = err instanceof ApiError ? err.detail || err.message : "Failed to load metrics.";
    const requestId = err instanceof ApiError ? err.requestId : undefined;
    return (
      <Alert variant="error" title="Could not load dashboard metrics">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <p>{detail}</p>
            {requestId && <p className="mt-1 font-mono text-xs opacity-75">Request ID: {requestId}</p>}
          </div>
          <Button variant="secondary" onClick={() => void summaryQuery.refetch()}>
            <RefreshCw className="mr-1.5 h-3.5 w-3.5" /> Retry
          </Button>
        </div>
      </Alert>
    );
  }

  const summary = summaryQuery.data;
  if (!summary) {
    return null;
  }

  const stageEntries = Object.entries(summary.leads_by_stage);

  return (
    <div className="space-y-5">
      <div className="rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-4 shadow-2xs sm:p-5">
        <div className="grid gap-3 md:grid-cols-4">
          <Input
            label="From date"
            type="date"
            value={fromDate}
            onChange={(e) => setFromDate(e.target.value)}
          />
          <Input
            label="To date"
            type="date"
            value={toDate}
            onChange={(e) => setToDate(e.target.value)}
          />
          {canReadOrg && (
            <div className="min-w-0 space-y-1.5">
              <label htmlFor="overview-branch" className="block text-sm font-semibold text-[#221933]">
                Branch
              </label>
              <select
                id="overview-branch"
                aria-label="Branch"
                value={branchId}
                onChange={(e) => setBranchId(e.target.value)}
                className="w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] shadow-2xs focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
              >
                <option value="">All branches</option>
                {branches.map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
              </select>
            </div>
          )}
          <div className="flex items-end">
            <Button
              variant="secondary"
              onClick={() => {
                setFromDate("");
                setToDate("");
                setBranchId("");
              }}
              className="w-full"
            >
              Reset Filters
            </Button>
          </div>
        </div>
      </div>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-2xl border border-[#d9c7ff] bg-gradient-to-br from-[#fffdf9] to-[#f4efff]/70 p-5 shadow-2xs">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-bold tracking-wider text-[#5b21b6] uppercase">
              Conversations
            </span>
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#f4efff] text-[#6d28d9] ring-1 ring-[#d9c7ff]">
              <MessageSquare className="h-4 w-4" aria-hidden="true" />
            </span>
          </div>
          <p
            className="mt-3 text-3xl font-bold tracking-tight text-[#1c1726] tabular-nums"
            data-testid="count-conversations"
          >
            {summary.conversations_count}
          </p>
          <p className="mt-1 text-xs text-[#554c66]">Consented calls &amp; recordings</p>
        </div>

        <div className="rounded-2xl border border-[#b4ebd9] bg-gradient-to-br from-[#fffdf9] to-[#e9fbf6]/75 p-5 shadow-2xs">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-bold tracking-wider text-[#0f766e] uppercase">
              Leads
            </span>
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#e9fbf6] text-[#0f766e] ring-1 ring-[#a7e9d7]">
              <TrendingUp className="h-4 w-4" aria-hidden="true" />
            </span>
          </div>
          <p
            className="mt-3 text-3xl font-bold tracking-tight text-[#1c1726] tabular-nums"
            data-testid="count-leads"
          >
            {summary.leads_count}
          </p>
          <p className="mt-1 text-xs text-[#554c66]">Active sales opportunities</p>
        </div>

        <div className="rounded-2xl border border-[#f7dca2] bg-gradient-to-br from-[#fffdf9] to-[#fef6e4]/75 p-5 shadow-2xs">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-bold tracking-wider text-[#b45309] uppercase">
              Open Tasks
            </span>
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#fef6e4] text-[#b45309] ring-1 ring-[#f7dca2]">
              <Calendar className="h-4 w-4" aria-hidden="true" />
            </span>
          </div>
          <div className="mt-3 flex flex-wrap items-baseline gap-2">
            <p
              className="text-3xl font-bold tracking-tight text-[#1c1726] tabular-nums"
              data-testid="count-tasks"
            >
              {summary.open_tasks_count}
            </p>
            {summary.overdue_tasks_count > 0 && (
              <Badge tone="coral">{summary.overdue_tasks_count} overdue</Badge>
            )}
          </div>
          <p className="mt-1 text-xs text-[#554c66]">Scheduled follow-up actions</p>
        </div>

        <div className="rounded-2xl border border-[#fbc6be] bg-gradient-to-br from-[#fffdf9] to-[#fff0ed]/75 p-5 shadow-2xs">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-bold tracking-wider text-[#b93829] uppercase">
              Support Tickets
            </span>
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#fff0ed] text-[#dc4a38] ring-1 ring-[#fbc6be]">
              <Ticket className="h-4 w-4" aria-hidden="true" />
            </span>
          </div>
          <p
            className="mt-3 text-3xl font-bold tracking-tight text-[#1c1726] tabular-nums"
            data-testid="count-tickets"
          >
            {summary.tickets_count}
          </p>
          <p className="mt-1 text-xs text-[#554c66]">Escalations &amp; customer cases</p>
        </div>
      </div>

      {!summary.has_any_data ? (
        <EmptyState
          title="No data yet"
          description="Record or upload a consented conversation, or create a CRM lead to see real counts here."
          action={
            <div className="flex flex-wrap gap-2">
              <Link
                to="/conversations"
                className="rounded-xl bg-[#6d28d9] px-4 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-[#5b21b6]"
              >
                Go to Conversations
              </Link>
              <Link
                to="/crm"
                className="rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-4 py-2 text-xs font-semibold text-[#1c1726] transition hover:bg-[#f3efe8]"
              >
                Open CRM
              </Link>
            </div>
          }
        />
      ) : stageEntries.length > 0 ? (
        <div className="rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-base font-bold text-[#1c1726]">Leads by Stage</h2>
              <p className="text-xs text-[#716784]">Live SQL breakdown across your active pipeline</p>
            </div>
            <Link
              to="/analytics"
              className="rounded-xl border border-[#d9c7ff] bg-[#f4efff] px-3 py-1.5 text-xs font-semibold text-[#5b21b6] transition hover:bg-[#e7dcff]"
            >
              Open full analytics
            </Link>
          </div>
          <div className="mb-5 flex flex-wrap gap-2">
            {stageEntries.map(([stage, count], idx) => (
              <Badge key={stage} tone={STAGE_BADGE_TONES[idx % STAGE_BADGE_TONES.length]}>
                {stage}: {count}
              </Badge>
            ))}
          </div>
          <ul className="space-y-3">
            {stageEntries.map(([stage, count], idx) => {
              const maxStageCount = Math.max(1, ...stageEntries.map(([, c]) => c));
              const pct = Math.max(4, Math.min(100, Math.round((count / maxStageCount) * 100)));
              const fillClass = STAGE_FILL_CLASSES[idx % STAGE_FILL_CLASSES.length];
              return (
                <li key={stage} className="flex items-center gap-3 text-xs">
                  <span className="w-24 truncate font-semibold text-[#3c344a] capitalize">
                    {stage}
                  </span>
                  <svg
                    viewBox="0 0 100 10"
                    preserveAspectRatio="none"
                    aria-hidden="true"
                    className="h-2.5 flex-1 overflow-hidden rounded-full bg-[#f3efe8]"
                  >
                    <rect x="0" y="0" width={pct} height="10" rx="5" className={fillClass} />
                  </svg>
                  <span className="w-8 text-right font-bold text-[#1c1726] tabular-nums">
                    {count}
                  </span>
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}
    </div>
  );
}
