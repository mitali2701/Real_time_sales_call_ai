import { useQuery } from "@tanstack/react-query";
import { FileClock } from "lucide-react";
import { useState } from "react";
import { listAuditLogs } from "../api/endpoints";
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
  const [beforeId, setBeforeId] = useState<number | undefined>(undefined);

  const auditQuery = useQuery({
    queryKey: ["org", orgId, "audit-logs", actionFilter, beforeId],
    queryFn: () =>
      listAuditLogs({
        action: actionFilter.trim() || undefined,
        before_id: beforeId,
        limit: 25,
      }),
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
          <div className="w-full sm:w-64">
            <Input
              label="Filter exact action"
              placeholder="e.g. auth.login"
              value={actionFilter}
              onChange={(e) => {
                setBeforeId(undefined);
                setActionFilter(e.target.value);
              }}
            />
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
        <div
          tabIndex={0}
          role="region"
          aria-label="Audit logs table"
          className="overflow-x-auto rounded-2xl border border-[#e5ded1] bg-[#fffdf9] shadow-2xs focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#6d28d9]"
        >
          <table className="min-w-full divide-y divide-[#e5ded1] text-left text-sm">
            <thead className="bg-[#f3efe8] text-xs font-bold tracking-wider text-[#4e465c] uppercase">
              <tr>
                <th className="px-4 py-3.5">Action</th>
                <th className="px-4 py-3.5">Result</th>
                <th className="px-4 py-3.5">Target</th>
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
                  <td className="px-4 py-3 font-mono text-xs text-[#554c66]">{item.request_id}</td>
                  <td className="px-4 py-3 text-xs text-[#716784]">
                    {new Date(item.created_at).toLocaleString()}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-[#e5ded1] bg-[#f3efe8] px-4 py-3">
            {beforeId ? (
              <Button variant="secondary" onClick={() => setBeforeId(undefined)} className="text-xs">
                Latest events
              </Button>
            ) : (
              <span className="text-xs font-medium text-[#554c66]">
                Showing newest organization events
              </span>
            )}
            {auditQuery.data?.next_cursor ? (
              <Button
                variant="secondary"
                onClick={() => setBeforeId(auditQuery.data?.next_cursor ?? undefined)}
                className="text-xs"
              >
                Load older
              </Button>
            ) : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}
