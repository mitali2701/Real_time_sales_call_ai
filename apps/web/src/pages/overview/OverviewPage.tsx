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
            {requestId && <p className="mt-1 text-xs opacity-75">Request ID: {requestId}</p>}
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
    <div className="space-y-4">
      <div className="rounded-xl border border-slate-200 bg-white p-4">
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
            <div className="space-y-1">
              <label htmlFor="overview-branch" className="block text-sm font-medium text-slate-700">
                Branch
              </label>
              <select
                id="overview-branch"
                aria-label="Branch"
                value={branchId}
                onChange={(e) => setBranchId(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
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
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>Conversations</span>
            <MessageSquare className="h-4 w-4 text-indigo-600" />
          </div>
          <p className="mt-2 text-3xl font-bold text-slate-900" data-testid="count-conversations">
            {summary.conversations_count}
          </p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>Leads</span>
            <TrendingUp className="h-4 w-4 text-emerald-600" />
          </div>
          <p className="mt-2 text-3xl font-bold text-slate-900" data-testid="count-leads">
            {summary.leads_count}
          </p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>Open Tasks</span>
            <Calendar className="h-4 w-4 text-amber-600" />
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <p className="text-3xl font-bold text-slate-900" data-testid="count-tasks">
              {summary.open_tasks_count}
            </p>
            {summary.overdue_tasks_count > 0 && (
              <Badge tone="warning">{summary.overdue_tasks_count} overdue</Badge>
            )}
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>Support Tickets</span>
            <Ticket className="h-4 w-4 text-slate-600" />
          </div>
          <p className="mt-2 text-3xl font-bold text-slate-900" data-testid="count-tickets">
            {summary.tickets_count}
          </p>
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
                className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
              >
                Go to Conversations
              </Link>
              <Link
                to="/crm"
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
              >
                Open CRM
              </Link>
            </div>
          }
        />
      ) : stageEntries.length > 0 ? (
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-slate-900">Leads by Stage</h2>
            <Link
              to="/analytics"
              className="text-xs font-semibold text-indigo-600 hover:underline"
            >
              Open full analytics
            </Link>
          </div>
          <div className="mb-4 flex flex-wrap gap-2">
            {stageEntries.map(([stage, count]) => (
              <Badge key={stage} tone="brand">
                {stage}: {count}
              </Badge>
            ))}
          </div>
          <ul className="space-y-2">
            {stageEntries.map(([stage, count]) => {
              const maxStageCount = Math.max(1, ...stageEntries.map(([, c]) => c));
              const pct = Math.max(4, Math.min(100, Math.round((count / maxStageCount) * 100)));
              return (
                <li key={stage} className="flex items-center gap-3 text-xs">
                  <span className="w-24 truncate font-medium capitalize text-slate-700">
                    {stage}
                  </span>
                  <svg
                    viewBox="0 0 100 8"
                    preserveAspectRatio="none"
                    aria-hidden="true"
                    className="h-2 flex-1 overflow-hidden rounded-full bg-slate-100"
                  >
                    <rect x="0" y="0" width={pct} height="8" rx="4" className="fill-indigo-600" />
                  </svg>
                  <span className="w-8 text-right font-semibold text-slate-900">{count}</span>
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}
    </div>
  );
}
