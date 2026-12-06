import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { listAuditLogs } from "../api/endpoints";
import { Alert } from "../components/ui/Alert";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { EmptyState, LoadingState } from "../components/ui/LoadingState";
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
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-900">Audit Logs</h1>
          <p className="mt-1 text-sm text-slate-600">
            Append-only tenant security events correlated by Request ID.
          </p>
        </div>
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
      </div>

      {auditQuery.error ? (
        <Alert error={auditQuery.error} onRetry={() => void auditQuery.refetch()} />
      ) : null}
      {auditQuery.isLoading ? <LoadingState label="Loading audit log stream..." /> : null}

      {!auditQuery.isLoading && (auditQuery.data?.items.length ?? 0) === 0 ? (
        <EmptyState
          title="No matching audit events"
          description="Try clearing the action filter or perform an organization action."
        />
      ) : null}

      {(auditQuery.data?.items.length ?? 0) > 0 ? (
        <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
          <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
            <thead className="bg-slate-50 text-xs font-semibold text-slate-600 uppercase">
              <tr>
                <th className="px-4 py-3">Action</th>
                <th className="px-4 py-3">Result</th>
                <th className="px-4 py-3">Target</th>
                <th className="px-4 py-3">Request ID</th>
                <th className="px-4 py-3">Timestamp</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200">
              {auditQuery.data?.items.map((item) => (
                <tr key={item.id}>
                  <td className="px-4 py-3 font-mono text-xs font-semibold text-slate-900">
                    {item.action}
                  </td>
                  <td className="px-4 py-3">
                    <Badge tone={item.result === "success" ? "success" : "warning"}>
                      {item.result}
                    </Badge>
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-700">
                    {item.target_type}
                    {item.target_id ? ` (${item.target_id.slice(0, 8)}...)` : ""}
                  </td>
                  <td className="px-4 py-3 font-mono text-xs text-slate-500">{item.request_id}</td>
                  <td className="px-4 py-3 text-xs text-slate-500">
                    {new Date(item.created_at).toLocaleString()}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="flex items-center justify-between border-t border-slate-200 bg-slate-50 px-4 py-3">
            {beforeId ? (
              <Button variant="secondary" onClick={() => setBeforeId(undefined)} className="text-xs">
                Latest events
              </Button>
            ) : (
              <span className="text-xs text-slate-500">Showing newest tenant events</span>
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
