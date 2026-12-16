import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Clock, Plus, RefreshCw, ShieldAlert, Workflow, XCircle } from "lucide-react";
import { useState } from "react";
import { ApiError } from "../../api/client";
import {
  createWorkflow,
  decideApproval,
  getCrmStages,
  listApprovals,
  listWorkflowExecutions,
  listWorkflows,
  updateWorkflow,
} from "../../api/endpoints";
import type { WorkflowActionType, WorkflowTrigger } from "../../api/types";
import { Alert } from "../../components/ui/Alert";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { EmptyState, LoadingState } from "../../components/ui/LoadingState";
import { PageHeader } from "../../components/ui/PageHeader";
import { useAuth } from "../../features/auth/auth-context";
import { hasPermission } from "../../lib/permissions";

export function WorkflowsPage() {
  const { user } = useAuth();
  const orgId = user?.active_org_id ?? null;
  const queryClient = useQueryClient();
  const canWrite = hasPermission(user?.role, "wf:write");
  const canApprove = hasPermission(user?.role, "approve");
  const canReadCrm = hasPermission(user?.role, "crm:read");

  const [selectedWorkflowId, setSelectedWorkflowId] = useState<string>("");
  const [wfName, setWfName] = useState("");
  const [triggerEvent, setTriggerEvent] = useState<WorkflowTrigger>("lead.created");
  const [actionType, setActionType] = useState<WorkflowActionType>("create_follow_up_task");
  const [targetStage, setTargetStage] = useState("won");
  const [actionError, setActionError] = useState<string | null>(null);
  const [decisionReason, setDecisionReason] = useState("");
  const [approvalStatusFilter, setApprovalStatusFilter] = useState<
    "all" | "pending" | "approved" | "rejected"
  >("all");

  const [prevOrgId, setPrevOrgId] = useState(orgId);
  if (prevOrgId !== orgId) {
    setPrevOrgId(orgId);
    setSelectedWorkflowId("");
    setWfName("");
    setTargetStage("won");
    setActionError(null);
    setDecisionReason("");
    setApprovalStatusFilter("all");
  }

  const stagesQuery = useQuery({
    queryKey: ["crm", orgId, "stages"],
    queryFn: getCrmStages,
    enabled: Boolean(
      orgId &&
        canWrite &&
        canReadCrm &&
        triggerEvent === "lead.created" &&
        actionType === "request_status_approval",
    ),
  });
  const stageOptions = stagesQuery.data?.length
    ? stagesQuery.data
    : ["new", "qualified", "proposal", "negotiation", "won", "lost"];

  const workflowsQuery = useQuery({
    queryKey: ["workflows", orgId],
    queryFn: () => listWorkflows(),
    enabled: Boolean(orgId),
  });

  const executionsQuery = useQuery({
    queryKey: ["workflow-executions", orgId, selectedWorkflowId],
    queryFn: () => listWorkflowExecutions(selectedWorkflowId),
    enabled: Boolean(orgId && selectedWorkflowId),
  });

  const approvalsQuery = useQuery({
    queryKey: ["approvals", orgId, approvalStatusFilter],
    queryFn: () =>
      listApprovals(approvalStatusFilter === "all" ? undefined : approvalStatusFilter),
    enabled: Boolean(orgId && canApprove),
  });

  const createMutation = useMutation({
    mutationFn: () =>
      createWorkflow({
        name: wfName.trim(),
        trigger_event: triggerEvent,
        actions: [
          actionType === "request_status_approval"
            ? triggerEvent === "ticket.escalated"
              ? { type: actionType, approval_action: "ticket_escalate" }
              : {
                  type: actionType,
                  target_stage: stageOptions.includes(targetStage)
                    ? targetStage
                    : (stageOptions[stageOptions.length - 1] ?? "won"),
                  approval_action: "lead_status_change",
                }
            : { type: actionType, due_in_hours: 24 },
        ],
      }),
    onSuccess: (created) => {
      setWfName("");
      setActionError(null);
      setSelectedWorkflowId(created.id);
      void queryClient.invalidateQueries({ queryKey: ["workflows", orgId] });
    },
    onError: (err) => {
      setActionError(err instanceof ApiError ? err.detail : "Failed to create workflow.");
    },
  });

  const toggleMutation = useMutation({
    mutationFn: ({ id, is_enabled }: { id: string; is_enabled: boolean }) =>
      updateWorkflow(id, { is_enabled }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["workflows", orgId] });
    },
    onError: (err) => {
      setActionError(err instanceof ApiError ? err.detail : "Failed to update workflow.");
    },
  });

  const decideMutation = useMutation({
    mutationFn: ({ id, decision }: { id: string; decision: "approve" | "reject" }) =>
      decideApproval(id, { decision, reason: decisionReason.trim() }),
    onSuccess: () => {
      setDecisionReason("");
      setActionError(null);
      void queryClient.invalidateQueries({ queryKey: ["approvals", orgId] });
      void queryClient.invalidateQueries({ queryKey: ["workflow-executions", orgId] });
    },
    onError: (err) => {
      setActionError(err instanceof ApiError ? err.detail : "Approval decision failed.");
    },
  });

  const workflows = workflowsQuery.data ?? [];
  const approvals = approvalsQuery.data ?? [];

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Rules & Governance"
        title="Automation & Approvals"
        subtitle="Preset automation rules with idempotent replay safety and mandatory human approvals for sensitive actions."
        icon={Workflow}
        tone="amber"
        breadcrumbs={[{ label: "Workspace", to: "/dashboard" }, { label: "Automation" }]}
      />

      {actionError && (
        <Alert variant="error" title="Automation error">
          {actionError}
        </Alert>
      )}

      {canWrite && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (wfName.trim().length >= 2) {
              createMutation.mutate();
            }
          }}
          className="rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-5 shadow-2xs sm:p-6"
        >
          <h2 className="text-base font-bold text-[#1c1726]">Add Preset Rule</h2>
          <div className="mt-3 grid gap-3 md:grid-cols-4">
            <Input
              label="Rule name"
              placeholder="Auto Follow-up on Lead"
              value={wfName}
              onChange={(e) => setWfName(e.target.value)}
            />
            <div className="space-y-1.5">
              <label htmlFor="wf-trigger" className="block text-sm font-semibold text-[#221933]">
                Trigger event
              </label>
              <select
                id="wf-trigger"
                value={triggerEvent}
                onChange={(e) => setTriggerEvent(e.target.value as WorkflowTrigger)}
                className="w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
              >
                <option value="lead.created">Lead created</option>
                <option value="ticket.escalated">Ticket escalated</option>
              </select>
            </div>
            <div className="space-y-1.5">
              <label htmlFor="wf-action" className="block text-sm font-semibold text-[#221933]">
                Action preset
              </label>
              <select
                id="wf-action"
                value={actionType}
                onChange={(e) => setActionType(e.target.value as WorkflowActionType)}
                className="w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
              >
                <option value="create_follow_up_task">Create follow-up task</option>
                <option value="notify_assignee">Notify assignee</option>
                <option value="request_status_approval">Request status approval</option>
              </select>
            </div>
            {actionType === "request_status_approval" && triggerEvent === "lead.created" ? (
              <div className="space-y-1.5">
                <label htmlFor="wf-stage" className="block text-sm font-semibold text-[#221933]">
                  Target lead stage
                </label>
                <select
                  id="wf-stage"
                  value={stageOptions.includes(targetStage) ? targetStage : (stageOptions[0] ?? "won")}
                  onChange={(e) => setTargetStage(e.target.value)}
                  className="w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
                >
                  {stageOptions.map((stage) => (
                    <option key={stage} value={stage}>
                      {stage}
                    </option>
                  ))}
                </select>
              </div>
            ) : null}
            <div className="flex items-end">
              <Button
                type="submit"
                disabled={createMutation.isPending || wfName.trim().length < 2}
                className="w-full"
              >
                <Plus className="h-4 w-4" />
                {createMutation.isPending ? "Saving..." : "Create Rule"}
              </Button>
            </div>
          </div>
        </form>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-5 shadow-2xs sm:p-6">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-bold text-[#1c1726]">Workflows</h2>
            <Button
              variant="ghost"
              aria-label="Refresh workflows"
              onClick={() => void workflowsQuery.refetch()}
            >
              <RefreshCw className="h-4 w-4" />
            </Button>
          </div>
          {workflowsQuery.isLoading ? (
            <LoadingState label="Loading automation rules..." />
          ) : workflowsQuery.error ? (
            <div className="mt-3">
              <Alert
                title="Could not load workflows"
                error={workflowsQuery.error}
                onRetry={() => void workflowsQuery.refetch()}
              />
            </div>
          ) : workflows.length === 0 ? (
            <EmptyState
              headingLevel="h3"
              icon={Workflow}
              title="No workflows configured"
              description="Create a preset automation rule above to automate follow-ups or approval checks."
            />
          ) : (
            <ul className="mt-4 space-y-3">
              {workflows.map((wf) => (
                <li
                  key={wf.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#e5ded1] bg-[#faf8f5] p-3.5 transition hover:border-[#d4cab9]"
                >
                  <button
                    type="button"
                    onClick={() => setSelectedWorkflowId(wf.id)}
                    className="min-w-0 text-left"
                  >
                    <p className="text-sm font-bold text-[#1c1726]">{wf.name}</p>
                    <p className="text-xs text-[#554c66]">Trigger: {wf.trigger_event}</p>
                  </button>
                  <div className="flex items-center gap-2">
                    <Badge tone={wf.is_enabled ? "teal" : "neutral"}>
                      {wf.is_enabled ? "Enabled" : "Disabled"}
                    </Badge>
                    {canWrite && (
                      <Button
                        variant="secondary"
                        onClick={() =>
                          toggleMutation.mutate({ id: wf.id, is_enabled: !wf.is_enabled })
                        }
                      >
                        {wf.is_enabled ? "Disable" : "Enable"}
                      </Button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}

          {selectedWorkflowId && (
            <div className="mt-5 border-t border-[#efe8dc] pt-4">
              <h3 className="text-sm font-bold text-[#1c1726]">Execution History</h3>
              {executionsQuery.isLoading ? (
                <LoadingState label="Loading executions..." />
              ) : executionsQuery.error ? (
                <div className="mt-2">
                  <Alert
                    title="Could not load execution history"
                    error={executionsQuery.error}
                    onRetry={() => void executionsQuery.refetch()}
                  />
                </div>
              ) : (executionsQuery.data ?? []).length === 0 ? (
                <p className="mt-2 text-xs text-[#716784]">No executions recorded yet.</p>
              ) : (
                <ul className="mt-2 space-y-2">
                  {(executionsQuery.data ?? []).map((ex) => (
                    <li
                      key={ex.id}
                      className="flex items-center justify-between gap-2 rounded-xl border border-[#efe8dc] bg-[#faf8f5] px-3 py-2 text-xs"
                    >
                      <span className="min-w-0 truncate font-mono text-[#3c344a]">{ex.idempotency_key}</span>
                      <Badge tone={ex.status === "succeeded" ? "teal" : "warning"} className="shrink-0">
                        {ex.status} (tries: {ex.attempts})
                      </Badge>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </section>

        <section className="rounded-2xl border border-[#f7dca2] bg-[#fffdf9] p-5 shadow-2xs sm:p-6">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <ShieldAlert className="h-4 w-4 text-[#d97706]" />
              <h2 className="text-base font-bold text-[#1c1726]">Approvals Inbox</h2>
            </div>
            {canApprove ? (
              <select
                aria-label="Filter approvals by status"
                value={approvalStatusFilter}
                onChange={(e) =>
                  setApprovalStatusFilter(
                    e.target.value as "all" | "pending" | "approved" | "rejected",
                  )
                }
                className="rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3 py-1.5 text-xs font-medium text-[#1c1726]"
              >
                <option value="all">All statuses</option>
                <option value="pending">Pending</option>
                <option value="approved">Approved</option>
                <option value="rejected">Rejected</option>
              </select>
            ) : null}
          </div>
          {!canApprove ? (
            <p className="mt-3 text-sm text-[#716784]">
              Only Owners, Admins, and Managers can review sensitive approval tasks.
            </p>
          ) : approvalsQuery.isLoading ? (
            <LoadingState label="Loading approvals..." />
          ) : approvalsQuery.error ? (
            <div className="mt-3">
              <Alert
                title="Could not load approvals"
                error={approvalsQuery.error}
                onRetry={() => void approvalsQuery.refetch()}
              />
            </div>
          ) : approvals.length === 0 ? (
            <EmptyState
              headingLevel="h3"
              icon={ShieldAlert}
              title="No pending approvals"
              description="Sensitive workflow or AI actions requiring human sign-off appear here."
            />
          ) : (
            <div className="mt-4 space-y-3">
              <Input
                label="Decision reason (optional)"
                placeholder="Verified with account owner"
                value={decisionReason}
                onChange={(e) => setDecisionReason(e.target.value)}
              />
              <ul className="space-y-3">
                {approvals.map((app) => (
                  <li
                    key={app.id}
                    className={`rounded-xl border p-4 ${
                      app.status === "pending"
                        ? "border-[#f7dca2] bg-[#fef6e4]/55"
                        : "border-[#e5ded1] bg-[#faf8f5]"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-sm font-bold text-[#1c1726]">{app.action_type}</span>
                      <Badge
                        tone={
                          app.status === "approved"
                            ? "teal"
                            : app.status === "rejected"
                              ? "coral"
                              : "warning"
                        }
                      >
                        {app.status}
                      </Badge>
                    </div>
                    <p className="mt-1 text-xs text-[#554c66]">
                      Target: {app.target_type} | Requested by: {app.requested_by}
                    </p>
                    {Object.keys(app.payload_json ?? {}).length > 0 ? (
                      <p className="mt-1 rounded-lg bg-[#fffdf9] px-2.5 py-1 font-mono text-[11px] break-all text-[#4e465c]">
                        {JSON.stringify(app.payload_json)}
                      </p>
                    ) : null}
                    {app.status === "pending" && (
                      <div className="mt-3 flex flex-wrap gap-2">
                        <Button
                          variant="teal"
                          onClick={() =>
                            decideMutation.mutate({ id: app.id, decision: "approve" })
                          }
                          disabled={decideMutation.isPending}
                        >
                          <CheckCircle2 className="h-3.5 w-3.5" /> Approve
                        </Button>
                        <Button
                          variant="danger"
                          onClick={() =>
                            decideMutation.mutate({ id: app.id, decision: "reject" })
                          }
                          disabled={decideMutation.isPending}
                        >
                          <XCircle className="h-3.5 w-3.5" /> Reject
                        </Button>
                      </div>
                    )}
                    {app.status !== "pending" && app.decided_at && (
                      <p className="mt-1.5 flex items-center gap-1 text-xs text-[#716784]">
                        <Clock className="h-3 w-3" /> Decided{" "}
                        {new Date(app.decided_at).toLocaleString()}
                      </p>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
