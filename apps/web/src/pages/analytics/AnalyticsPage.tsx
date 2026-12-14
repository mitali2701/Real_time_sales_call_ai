import { useMutation, useQuery } from "@tanstack/react-query";
import { BarChart3, Download, RefreshCw } from "lucide-react";
import { useState } from "react";
import { ApiError } from "../../api/client";
import {
  createAnalyticsExport,
  downloadAnalyticsExportCsv,
  getAnalyticsSeries,
  listOrgBranches,
} from "../../api/endpoints";
import type { AnalyticsMetric, ExportJobOut } from "../../api/types";
import { Alert } from "../../components/ui/Alert";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { EmptyState, LoadingState } from "../../components/ui/LoadingState";
import { useAuth } from "../../features/auth/auth-context";
import { hasPermission } from "../../lib/permissions";

const METRIC_OPTIONS: { value: AnalyticsMetric; label: string }[] = [
  { value: "conversations", label: "Conversations" },
  { value: "leads", label: "Leads by Stage" },
  { value: "tickets", label: "Support Tickets" },
  { value: "intents", label: "Top Intents" },
  { value: "objections", label: "Top Objections" },
  { value: "popular_products", label: "Popular Products" },
];

export function AnalyticsPage() {
  const { user } = useAuth();
  const orgId = user?.active_org_id ?? null;
  const canExport = hasPermission(user?.role, "analytics:export");
  const canReadOrg = hasPermission(user?.role, "org:read");

  const [metric, setMetric] = useState<AnalyticsMetric>("leads");
  const [fromDate, setFromDate] = useState("");
  const [toDate, setToDate] = useState("");
  const [branchId, setBranchId] = useState("");
  const [lastExport, setLastExport] = useState<ExportJobOut | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);

  const [prevOrgId, setPrevOrgId] = useState(orgId);
  if (prevOrgId !== orgId) {
    setPrevOrgId(orgId);
    setFromDate("");
    setToDate("");
    setBranchId("");
    setLastExport(null);
    setExportError(null);
  }

  const branchesQuery = useQuery({
    queryKey: ["org", orgId, "branches"],
    queryFn: listOrgBranches,
    enabled: Boolean(orgId && canReadOrg),
  });

  const seriesQuery = useQuery({
    queryKey: ["analytics", orgId, "series", metric, fromDate, toDate, branchId],
    queryFn: () =>
      getAnalyticsSeries(metric, {
        from_date: fromDate ? new Date(`${fromDate}T00:00:00Z`).toISOString() : undefined,
        to_date: toDate ? new Date(`${toDate}T23:59:59Z`).toISOString() : undefined,
        branch_id: branchId || undefined,
      }),
    enabled: Boolean(orgId),
  });

  const exportMutation = useMutation({
    mutationFn: async () => {
      setExportError(null);
      const job = await createAnalyticsExport({
        metric,
        format: "csv",
        from_date: fromDate ? new Date(`${fromDate}T00:00:00Z`).toISOString() : null,
        to_date: toDate ? new Date(`${toDate}T23:59:59Z`).toISOString() : null,
        branch_id: branchId || null,
      });
      setLastExport(job);
      const csvText = await downloadAnalyticsExportCsv(job.id);
      const blob = new Blob([csvText], { type: "text/csv;charset=utf-8" });
      const blobUrl = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = blobUrl;
      anchor.download = `convora-${metric}-${job.id}.csv`;
      document.body.appendChild(anchor);
      anchor.click();
      document.body.removeChild(anchor);
      URL.revokeObjectURL(blobUrl);
      return job;
    },
    onError: (err) => {
      const msg =
        err instanceof ApiError
          ? `${err.detail || err.message}${err.requestId ? ` (Request ID: ${err.requestId})` : ""}`
          : "Export failed.";
      setExportError(msg);
    },
  });

  const data = seriesQuery.data;
  const maxSeriesCount = Math.max(1, ...(data?.series.map((p) => p.count) ?? [0]));
  const maxBreakdownCount = Math.max(1, ...(data?.breakdown.map((b) => b.count) ?? [0]));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Analytics &amp; Exports</h1>
          <p className="mt-1 text-sm text-slate-600">
            Real SQL trends, objections, popular products, and formula-safe audited CSV exports.
          </p>
        </div>
        {canExport ? (
          <Button
            onClick={() => exportMutation.mutate()}
            disabled={exportMutation.isPending || seriesQuery.isLoading}
          >
            <Download className="mr-1.5 h-4 w-4" />
            {exportMutation.isPending ? "Generating CSV..." : "Export CSV"}
          </Button>
        ) : (
          <Badge tone="neutral">Read-only analytics access</Badge>
        )}
      </div>

      {exportError && (
        <Alert variant="error" title="Could not export analytics">
          {exportError}
        </Alert>
      )}

      {lastExport && !exportError && (
        <Alert variant="success" title="Export generated and audited">
          <p className="text-sm">
            Exported {lastExport.row_count} row(s) for metric{" "}
            <span className="font-semibold">{lastExport.metric}</span> (Job ID:{" "}
            <code className="text-xs">{lastExport.id}</code>).
          </p>
        </Alert>
      )}

      <div className="rounded-xl border border-slate-200 bg-white p-4">
        <div className="grid gap-3 md:grid-cols-4">
          <div>
            <label
              htmlFor="analytics-metric"
              className="mb-1 block text-xs font-medium text-slate-700"
            >
              Metric
            </label>
            <select
              id="analytics-metric"
              value={metric}
              onChange={(e) => setMetric(e.target.value as AnalyticsMetric)}
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none"
            >
              {METRIC_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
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
          {canReadOrg ? (
            <div>
              <label
                htmlFor="analytics-branch"
                className="mb-1 block text-xs font-medium text-slate-700"
              >
                Branch filter
              </label>
              <select
                id="analytics-branch"
                value={branchId}
                onChange={(e) => setBranchId(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none"
              >
                <option value="">All accessible branches</option>
                {(branchesQuery.data ?? []).map((b) => (
                  <option key={b.id} value={b.id}>
                    {b.name}
                  </option>
                ))}
              </select>
            </div>
          ) : null}
        </div>
      </div>

      {seriesQuery.isLoading ? (
        <LoadingState label="Loading metric breakdown..." />
      ) : seriesQuery.error ? (
        <Alert variant="error" title="Could not load analytics series">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>
              {seriesQuery.error instanceof ApiError
                ? seriesQuery.error.detail
                : "Failed to load metric series."}
            </span>
            <Button variant="secondary" onClick={() => void seriesQuery.refetch()}>
              <RefreshCw className="mr-1.5 h-3.5 w-3.5" /> Retry
            </Button>
          </div>
        </Alert>
      ) : data && data.total === 0 ? (
        <EmptyState
          title="No analytics data yet"
          description="No matching records exist for the selected metric, date range, or branch."
        />
      ) : data ? (
        <div className="grid gap-6 lg:grid-cols-2">
          <section className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold text-slate-900">Daily Trend</h2>
              <Badge tone="brand">Total: {data.total}</Badge>
            </div>
            <ul className="mt-4 space-y-2.5">
              {data.series.map((point) => (
                <li key={point.bucket} className="space-y-1">
                  <div className="flex items-center justify-between text-xs text-slate-700">
                    <span>{point.bucket}</span>
                    <span className="font-semibold text-slate-900">{point.count}</span>
                  </div>
                  <svg
                    viewBox="0 0 100 8"
                    preserveAspectRatio="none"
                    aria-hidden="true"
                    className="h-2 w-full overflow-hidden rounded-full bg-slate-100"
                  >
                    <rect
                      x="0"
                      y="0"
                      width={Math.max(0, Math.min(100, Math.round((point.count / maxSeriesCount) * 100)))}
                      height="8"
                      rx="4"
                      className="fill-indigo-600"
                    />
                  </svg>
                </li>
              ))}
            </ul>
          </section>

          <section className="rounded-xl border border-slate-200 bg-white p-5">
            <div className="flex items-center justify-between">
              <h2 className="text-base font-semibold text-slate-900">Category Breakdown</h2>
              <BarChart3 className="h-4 w-4 text-slate-400" />
            </div>
            <ul className="mt-4 space-y-2.5">
              {data.breakdown.map((item) => (
                <li key={item.key} className="space-y-1">
                  <div className="flex items-center justify-between text-xs text-slate-700">
                    <span className="truncate font-medium text-slate-800">{item.label}</span>
                    <span className="font-semibold text-slate-900">{item.count}</span>
                  </div>
                  <svg
                    viewBox="0 0 100 8"
                    preserveAspectRatio="none"
                    aria-hidden="true"
                    className="h-2 w-full overflow-hidden rounded-full bg-slate-100"
                  >
                    <rect
                      x="0"
                      y="0"
                      width={Math.max(0, Math.min(100, Math.round((item.count / maxBreakdownCount) * 100)))}
                      height="8"
                      rx="4"
                      className="fill-emerald-600"
                    />
                  </svg>
                </li>
              ))}
            </ul>
          </section>
        </div>
      ) : null}
    </div>
  );
}
