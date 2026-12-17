import { useQuery } from "@tanstack/react-query";
import { FileClock } from "lucide-react";
import { useState } from "react";
import { listAuditLogs } from "../api/endpoints";
import type { AuditResult } from "../api/types";
import { Alert } from "../components/ui/Alert";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { EmptyState, LoadingState } from "../components/ui/LoadingState";
import { PageHeader } from "../components/ui/PageHeader";
import { useAuth } from "../features/auth/auth-context";

export function AuditLogsPage() {
  const { user } = useAuth();
  const orgId = user?.active_org_id ?? "";
  const [actionFilter, setActionFilter] = useState("");
  const [resultFilter, setResultFilter] = useState<"" | AuditResult>("");
  const [beforeId, setBeforeId] = useState<number | undefined>(undefined);
  const [cursorHistory, setCursorHistory] = useState<Array<number | undefined>>([]);

  const [prevOrgId, setPrevOrgId] = useState(orgId);
  if (prevOrgId !== orgId) {
    setPrevOrgId(orgId);
    setActionFilter("");
    setResultFilter("");
    setBeforeId(undefined);
    setCursorHistory([]);
  }

  const auditQuery = useQuery({
    queryKey: ["org", orgId, "audit-logs", actionFilter, resultFilter, beforeId],
    queryFn: () =>
      listAuditLogs({
        action: actionFilter.trim() || undefined,
        result: resultFilter || undefined,
        before_id: beforeId,
        limit: 25,
      }),
    placeholderData: (previousData) =>
      previousData && previousData.items.every((item) => item.org_id === orgId)
        ? previousData
        : undefined,
    enabled: Boolean(orgId),
  });

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Security & Governance"
        title="Audit Logs"
        subtitle="Append-only organization security events correlated by Request ID."
        icon={FileClock}
        tone="amber"
        breadcrumbs={[{ label: "Workspace", to: "/dashboard" }, { label: "Audit Logs" }]}
        actions={
          <div className="flex w-full flex-wrap items-end gap-2 sm:w-auto">
            <div className="w-full sm:w-56">
              <Input
                name="action_filter"
                label="Filter exact action"
                placeholder="e.g. auth.login"
                value={actionFilter}
                onChange={(e) => {
                  setBeforeId(undefined);
                  setCursorHistory([]);
                  setActionFilter(e.target.value);
                }}
              />
            </div>
            <div>
              <label
                htmlFor="audit-result-filter"
                className="block text-xs font-semibold text-[#221933]"
              >
                Result
              </label>
              <select
                id="audit-result-filter"
                name="result_filter"
                aria-label="Filter by result"
                value={resultFilter}
                onChange={(e) => {
                  setBeforeId(undefined);
                  setCursorHistory([]);
                  setResultFilter(e.target.value as "" | AuditResult);
                }}
                className="mt-1.5 block rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3 py-2 text-xs font-medium text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
              >
                <option value="">All</option>
                <option value="success">Success</option>
                <option value="denied">Denied</option>
                <option value="failure">Failure</option>
              </select>
            </div>
          </div>
        }
      />

      {auditQuery.error ? (
        <Alert error={auditQuery.error} onRetry={() => void auditQuery.refetch()} />
      ) : null}
      {auditQuery.isLoading ? <LoadingState label="Loading audit log stream..." /> : null}

      {!auditQuery.isLoading && (auditQuery.data?.items.length ?? 0) === 0 ? (
        <EmptyState
          icon={FileClock}
          title="No matching audit events"
          description="Try clearing the action filter or perform an organization action."
        />
      ) : null}

      {(auditQuery.data?.items.length ?? 0) > 0 ? (
        <div className="overflow-hidden rounded-2xl border border-[#e5ded1] bg-[#fffdf9] shadow-2xs">
          <div
            tabIndex={0}
            role="region"
            aria-label="Audit logs table"
            className="overflow-x-auto focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-[#6d28d9]"
          >
            <table className="min-w-full divide-y divide-[#e5ded1] text-left text-sm">
              <caption className="sr-only">
                Organization security audit log events; scroll horizontally with arrow keys when
                focused.
              </caption>
              <thead className="bg-[#f3efe8] text-xs font-bold tracking-wider text-[#4e465c] uppercase">
              <tr>
                <th className="px-4 py-3.5">Action</th>
                <th className="px-4 py-3.5">Result</th>
                <th className="px-4 py-3.5">Target</th>
                <th className="px-4 py-3.5">Details</th>
                <th className="px-4 py-3.5">Request ID</th>
                <th className="px-4 py-3.5">Timestamp</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#efe8dc]">
              {auditQuery.data?.items.map((item) => (
                <tr key={item.id} className="transition hover:bg-[#faf8f5]">
                  <td className="px-4 py-3 font-mono text-xs font-semibold text-[#1c1726]">
                    {item.action}
                  </td>
                  <td className="px-4 py-3">
                    <Badge
                      tone={
                        item.result === "success"
                          ? "teal"
                          : item.result === "denied"
                            ? "coral"
                            : "warning"
                      }
                    >
                      {item.result}
                    </Badge>
                  </td>
                  <td className="px-4 py-3 text-xs text-[#3c344a]">
                    {item.target_type}
                    {item.target_id ? ` (${item.target_id.slice(0, 8)}...)` : ""}
                  </td>
                  <td className="max-w-xs truncate px-4 py-3 font-mono text-[11px] text-[#554c66]">
                    {Object.keys(item.diff_summary ?? {}).length > 0
                      ? JSON.stringify(item.diff_summary)
                      : "—"}
                  </td>
                  <td className="px-4 py-3 font-mono text-xs text-[#554c66]">{item.request_id}</td>
                  <td className="px-4 py-3 text-xs text-[#716784]">
                    {new Date(item.created_at).toLocaleString()}
                  </td>
                </tr>
              ))}
            </tbody>
            </table>
          </div>
          <nav
            aria-label="Audit log pagination"
            className="flex flex-wrap items-center justify-between gap-2 border-t border-[#e5ded1] bg-[#f3efe8] px-4 py-3"
          >
            <div className="flex flex-wrap items-center gap-2">
              {beforeId !== undefined ? (
                <>
                  <Button
                    variant="secondary"
                    onClick={() => {
                      setBeforeId(undefined);
                      setCursorHistory([]);
                    }}
                    className="text-xs"
                  >
                    Latest events
                  </Button>
                  <Button
                    variant="secondary"
                    onClick={() => {
                      const prev = cursorHistory[cursorHistory.length - 1];
                      setCursorHistory((h) => h.slice(0, -1));
                      setBeforeId(prev);
                    }}
                    className="text-xs"
                  >
                    Newer page
                  </Button>
                </>
              ) : (
                <span className="text-xs font-medium text-[#554c66]">
                  Showing newest organization events
                </span>
              )}
            </div>
            {auditQuery.data?.next_cursor ? (
              <Button
                variant="secondary"
                onClick={() => {
                  const nextCursor = auditQuery.data?.next_cursor ?? undefined;
                  if (nextCursor !== undefined) {
                    setCursorHistory((h) => [...h, beforeId]);
                    setBeforeId(nextCursor);
                  }
                }}
                className="text-xs"
              >
                Load older
              </Button>
            ) : null}
          </nav>
        </div>
      ) : null}
    </div>
  );
}
