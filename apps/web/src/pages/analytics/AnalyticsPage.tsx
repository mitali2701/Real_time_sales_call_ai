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
import { PageHeader } from "../../components/ui/PageHeader";
import { useAuth } from "../../features/auth/auth-context";
import { hasPermission } from "../../lib/permissions";

const BAR_FILLS = [
  "fill-[#0f766e]",
  "fill-[#6d28d9]",
  "fill-[#d97706]",
  "fill-[#dc4a38]",
  "fill-[#463666]",
] as const;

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
      <PageHeader
        eyebrow="Reporting & Intelligence"
        title="Analytics & Exports"
        subtitle="Real SQL trends, objections, popular products, and formula-safe audited CSV exports."
        icon={BarChart3}
        tone="teal"
        breadcrumbs={[{ label: "Workspace", to: "/dashboard" }, { label: "Analytics" }]}
        actions={
          canExport ? (
            <Button
              variant="teal"
              onClick={() => exportMutation.mutate()}
              disabled={exportMutation.isPending || seriesQuery.isLoading}
            >
              <Download className="h-4 w-4" />
              {exportMutation.isPending ? "Generating CSV..." : "Export CSV"}
            </Button>
          ) : (
            <Badge tone="neutral">Read-only analytics access</Badge>
          )
        }
      />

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

      <div className="rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-5 shadow-2xs">
        <div className="grid gap-3 md:grid-cols-4">
          <div className="space-y-1.5">
            <label
              htmlFor="analytics-metric"
              className="block text-sm font-semibold text-[#221933]"
            >
              Metric
            </label>
            <select
              id="analytics-metric"
              value={metric}
              onChange={(e) => setMetric(e.target.value as AnalyticsMetric)}
              className="w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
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
            <div className="space-y-1.5">
              <label
                htmlFor="analytics-branch"
                className="block text-sm font-semibold text-[#221933]"
              >
                Branch filter
              </label>
              <select
                id="analytics-branch"
                value={branchId}
                onChange={(e) => setBranchId(e.target.value)}
                className="w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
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
              <RefreshCw className="h-3.5 w-3.5" /> Retry
            </Button>
          </div>
        </Alert>
      ) : data && data.total === 0 ? (
        <EmptyState
          icon={BarChart3}
          title="No analytics data yet"
          description="No matching records exist for the selected metric, date range, or branch."
        />
      ) : data ? (
        <div className="grid gap-6 lg:grid-cols-2">
          <section className="rounded-2xl border border-[#d9c7ff] bg-[#fffdf9] p-6 shadow-2xs">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-base font-bold text-[#1c1726]">Daily Trend</h2>
              <Badge tone="brand">Total: {data.total}</Badge>
            </div>
            <ul className="mt-4 space-y-3">
              {data.series.map((point) => (
                <li key={point.bucket} className="space-y-1.5">
                  <div className="flex items-center justify-between text-xs text-[#554c66]">
                    <span className="font-medium">{point.bucket}</span>
                    <span className="font-bold text-[#1c1726] tabular-nums">{point.count}</span>
                  </div>
                  <svg
                    viewBox="0 0 100 10"
                    preserveAspectRatio="none"
                    aria-hidden="true"
                    className="h-2.5 w-full overflow-hidden rounded-full bg-[#f3efe8]"
                  >
                    <rect
                      x="0"
                      y="0"
                      width={Math.max(0, Math.min(100, Math.round((point.count / maxSeriesCount) * 100)))}
                      height="10"
                      rx="5"
                      className="fill-[#6d28d9]"
                    />
                  </svg>
                </li>
              ))}
            </ul>
          </section>

          <section className="rounded-2xl border border-[#b4ebd9] bg-[#fffdf9] p-6 shadow-2xs">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-base font-bold text-[#1c1726]">Category Breakdown</h2>
              <BarChart3 className="h-4 w-4 text-[#0f766e]" />
            </div>
            <ul className="mt-4 space-y-3">
              {data.breakdown.map((item, idx) => (
                <li key={item.key} className="space-y-1.5">
                  <div className="flex items-center justify-between text-xs text-[#554c66]">
                    <span className="truncate font-semibold text-[#1c1726]">{item.label}</span>
                    <span className="font-bold text-[#1c1726] tabular-nums">{item.count}</span>
                  </div>
                  <svg
                    viewBox="0 0 100 10"
                    preserveAspectRatio="none"
                    aria-hidden="true"
                    className="h-2.5 w-full overflow-hidden rounded-full bg-[#f3efe8]"
                  >
                    <rect
                      x="0"
                      y="0"
                      width={Math.max(0, Math.min(100, Math.round((item.count / maxBreakdownCount) * 100)))}
                      height="10"
                      rx="5"
                      className={BAR_FILLS[idx % BAR_FILLS.length]}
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
