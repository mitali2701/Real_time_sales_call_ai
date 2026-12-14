import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CalendarClock, CheckCircle2, Plus, RefreshCw, Tags, UserPlus, Users } from "lucide-react";
import { useState } from "react";
import { ApiError } from "../../api/client";
import {
  attachTag,
  createCustomer,
  createLead,
  createTag,
  createTask,
  getCrmStages,
  getCustomerDetail,
  listCustomers,
  listLeads,
  listTasks,
  updateLead,
  updateTask,
} from "../../api/endpoints";
import type { CrmLead, CrmTask } from "../../api/types";
import { Alert } from "../../components/ui/Alert";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { LoadingState } from "../../components/ui/LoadingState";
import { useAuth } from "../../features/auth/auth-context";
import { hasPermission } from "../../lib/permissions";

type CrmTab = "leads" | "customers" | "tasks";

function formatError(err: unknown): { message: string; requestId?: string } {
  if (err instanceof ApiError) {
    return { message: err.detail || err.message, requestId: err.requestId };
  }
  return { message: err instanceof Error ? err.message : "Request failed." };
}

export function CrmPage() {
  const { user } = useAuth();
  const orgId = user?.active_org_id ?? null;
  const canWrite = hasPermission(user?.role, "crm:write");
  const queryClient = useQueryClient();

  const [tab, setTab] = useState<CrmTab>("leads");
  const [customerSearch, setCustomerSearch] = useState("");
  const [selectedCustomerId, setSelectedCustomerId] = useState<string | null>(null);
  const [taskStatusFilter, setTaskStatusFilter] = useState<string>("open");
  const [pendingStageLead, setPendingStageLead] = useState<{
    lead: CrmLead;
    nextStage: string;
  } | null>(null);
  const [actionError, setActionError] = useState<{ message: string; requestId?: string } | null>(
    null,
  );

  // Create customer form
  const [custName, setCustName] = useState("");
  const [custEmail, setCustEmail] = useState("");
  const [custPhone, setCustPhone] = useState("");

  // Create lead form
  const [leadCustomerId, setLeadCustomerId] = useState("");
  const [leadTitle, setLeadTitle] = useState("");
  const [leadStage, setLeadStage] = useState("");
  const [leadScore, setLeadScore] = useState("65");

  // Create task form
  const [taskTitle, setTaskTitle] = useState("");
  const [taskCustomerId, setTaskCustomerId] = useState("");
  const [taskDueAt, setTaskDueAt] = useState("");

  // Tag form
  const [tagName, setTagName] = useState("");

  const [nowMs] = useState(() => Date.now());
  const [prevOrgId, setPrevOrgId] = useState(orgId);
  if (prevOrgId !== orgId) {
    setPrevOrgId(orgId);
    setSelectedCustomerId(null);
    setPendingStageLead(null);
    setActionError(null);
    setLeadCustomerId("");
    setTaskCustomerId("");
  }

  const stagesQuery = useQuery({
    queryKey: ["crm", orgId, "stages"],
    queryFn: getCrmStages,
    enabled: Boolean(orgId),
  });

  const leadsQuery = useQuery({
    queryKey: ["crm", orgId, "leads"],
    queryFn: () => listLeads(),
    enabled: Boolean(orgId),
  });

  const customersQuery = useQuery({
    queryKey: ["crm", orgId, "customers", customerSearch],
    queryFn: () => listCustomers(customerSearch),
    enabled: Boolean(orgId),
  });

  const tasksQuery = useQuery({
    queryKey: ["crm", orgId, "tasks", taskStatusFilter],
    queryFn: () => listTasks(taskStatusFilter ? { status: taskStatusFilter } : undefined),
    enabled: Boolean(orgId),
  });

  const customerDetailQuery = useQuery({
    queryKey: ["crm", orgId, "customer-detail", selectedCustomerId],
    queryFn: () => getCustomerDetail(selectedCustomerId!),
    enabled: Boolean(orgId && selectedCustomerId),
  });

  const createCustomerMutation = useMutation({
    mutationFn: () =>
      createCustomer({
        full_name: custName.trim(),
        email: custEmail.trim(),
        phone: custPhone.trim(),
        source: "manual",
      }),
    onSuccess: (created) => {
      setActionError(null);
      setCustName("");
      setCustEmail("");
      setCustPhone("");
      setSelectedCustomerId(created.id);
      void queryClient.invalidateQueries({ queryKey: ["crm", orgId] });
    },
    onError: (err) => setActionError(formatError(err)),
  });

  const createLeadMutation = useMutation({
    mutationFn: () => {
      const parsedScore = leadScore.trim() === "" ? 50 : Number(leadScore);
      const boundedScore = Number.isNaN(parsedScore)
        ? 50
        : Math.max(0, Math.min(100, Math.round(parsedScore)));
      return createLead(
        {
          customer_id: leadCustomerId,
          title: leadTitle.trim(),
          stage: leadStage || undefined,
          score: boundedScore,
          source: "manual",
        },
        crypto.randomUUID(),
      );
    },
    onSuccess: () => {
      setActionError(null);
      setLeadTitle("");
      void queryClient.invalidateQueries({ queryKey: ["crm", orgId] });
    },
    onError: (err) => setActionError(formatError(err)),
  });

  const moveStageMutation = useMutation({
    mutationFn: ({ leadId, stage }: { leadId: string; stage: string }) =>
      updateLead(leadId, { stage }),
    onSuccess: () => {
      setActionError(null);
      setPendingStageLead(null);
      void queryClient.invalidateQueries({ queryKey: ["crm", orgId] });
    },
    onError: (err) => setActionError(formatError(err)),
  });

  const createTaskMutation = useMutation({
    mutationFn: () =>
      createTask({
        title: taskTitle.trim(),
        customer_id: taskCustomerId || null,
        due_at: taskDueAt ? new Date(taskDueAt).toISOString() : null,
      }),
    onSuccess: () => {
      setActionError(null);
      setTaskTitle("");
      setTaskDueAt("");
      void queryClient.invalidateQueries({ queryKey: ["crm", orgId] });
    },
    onError: (err) => setActionError(formatError(err)),
  });

  const updateTaskMutation = useMutation({
    mutationFn: ({ taskId, status }: { taskId: string; status: CrmTask["status"] }) =>
      updateTask(taskId, { status }),
    onSuccess: () => {
      setActionError(null);
      void queryClient.invalidateQueries({ queryKey: ["crm", orgId] });
    },
    onError: (err) => setActionError(formatError(err)),
  });

  const addTagMutation = useMutation({
    mutationFn: async () => {
      if (!selectedCustomerId || !tagName.trim()) return;
      const tag = await createTag(tagName.trim(), "indigo");
      await attachTag({
        tag_id: tag.id,
        entity_type: "customer",
        entity_id: selectedCustomerId,
      });
    },
    onSuccess: () => {
      setActionError(null);
      setTagName("");
      void queryClient.invalidateQueries({ queryKey: ["crm", orgId] });
    },
    onError: (err) => setActionError(formatError(err)),
  });

  const stages = stagesQuery.data ?? [
    "new",
    "qualified",
    "proposal",
    "negotiation",
    "won",
    "lost",
  ];
  const leads = leadsQuery.data ?? [];
  const customers = customersQuery.data ?? [];
  const tasks = tasksQuery.data ?? [];

  const isLoading = stagesQuery.isLoading || leadsQuery.isLoading || customersQuery.isLoading;
  const activeQueryError =
    stagesQuery.error ?? leadsQuery.error ?? customersQuery.error ?? tasksQuery.error;
  const stageSet = new Set(stages);
  const extraLeadStages = Array.from(
    new Set(leads.map((l) => l.stage).filter((stage) => !stageSet.has(stage))),
  );
  const boardStages = [...stages, ...extraLeadStages];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">CRM & Pipeline</h1>
        <p className="mt-1 text-sm text-slate-600">
          Manage customers, template-driven lead stages, activity timelines, and follow-up tasks.
        </p>
      </div>

      {actionError && (
        <Alert variant="error" title="CRM action failed">
          <p>{actionError.message}</p>
          {actionError.requestId && (
            <p className="mt-1 text-xs opacity-75">Request ID: {actionError.requestId}</p>
          )}
        </Alert>
      )}

      {activeQueryError && (
        <Alert variant="error" title="Failed to load CRM data">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <p>{formatError(activeQueryError).message}</p>
              {formatError(activeQueryError).requestId && (
                <p className="mt-1 text-xs opacity-75">
                  Request ID: {formatError(activeQueryError).requestId}
                </p>
              )}
            </div>
            <Button
              variant="secondary"
              onClick={() => void queryClient.invalidateQueries({ queryKey: ["crm", orgId] })}
            >
              <RefreshCw className="mr-1.5 h-3.5 w-3.5" /> Retry
            </Button>
          </div>
        </Alert>
      )}

      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
        <Button
          variant={tab === "leads" ? "primary" : "secondary"}
          onClick={() => setTab("leads")}
        >
          Leads Pipeline ({leads.length})
        </Button>
        <Button
          variant={tab === "customers" ? "primary" : "secondary"}
          onClick={() => setTab("customers")}
        >
          <Users className="mr-1.5 h-3.5 w-3.5" /> Customers ({customers.length})
        </Button>
        <Button
          variant={tab === "tasks" ? "primary" : "secondary"}
          onClick={() => setTab("tasks")}
        >
          <CalendarClock className="mr-1.5 h-3.5 w-3.5" /> Follow-up Tasks ({tasks.length})
        </Button>
      </div>

      {isLoading ? (
        <LoadingState label="Loading CRM workspace..." />
      ) : tab === "leads" ? (
        <div className="space-y-6">
          {canWrite && (
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <h2 className="mb-3 text-sm font-semibold text-slate-900">Create Lead</h2>
              <form
                className="grid gap-3 md:grid-cols-5"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!leadCustomerId || !leadTitle.trim()) return;
                  createLeadMutation.mutate();
                }}
              >
                <div className="space-y-1">
                  <label htmlFor="lead-customer-select" className="block text-sm font-medium text-slate-700">
                    Customer
                  </label>
                  <select
                    id="lead-customer-select"
                    aria-label="Lead customer"
                    value={leadCustomerId}
                    onChange={(e) => setLeadCustomerId(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                    required
                  >
                    <option value="">Select customer...</option>
                    {customers.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.full_name}
                      </option>
                    ))}
                  </select>
                </div>
                <Input
                  label="Deal title"
                  placeholder="Deal title"
                  value={leadTitle}
                  onChange={(e) => setLeadTitle(e.target.value)}
                  required
                />
                <div className="space-y-1">
                  <label htmlFor="lead-stage-select" className="block text-sm font-medium text-slate-700">
                    Stage
                  </label>
                  <select
                    id="lead-stage-select"
                    aria-label="Lead stage"
                    value={leadStage || stages[0]}
                    onChange={(e) => setLeadStage(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                  >
                    {stages.map((s) => (
                      <option key={s} value={s}>
                        {s}
                      </option>
                    ))}
                  </select>
                </div>
                <Input
                  label="Score"
                  type="number"
                  min={0}
                  max={100}
                  value={leadScore}
                  onChange={(e) => setLeadScore(e.target.value)}
                />
                <div className="flex items-end">
                  <Button
                    type="submit"
                    disabled={createLeadMutation.isPending || !leadCustomerId}
                    className="w-full"
                  >
                    <Plus className="mr-1.5 h-4 w-4" /> Add Lead
                  </Button>
                </div>
              </form>
            </div>
          )}

          {pendingStageLead && (
            <Alert variant="info" title="Confirm stage move">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p>
                  Move <strong>{pendingStageLead.lead.title}</strong> from{" "}
                  <strong>{pendingStageLead.lead.stage}</strong> to{" "}
                  <strong>{pendingStageLead.nextStage}</strong>?
                </p>
                <div className="flex gap-2">
                  <Button
                    onClick={() =>
                      moveStageMutation.mutate({
                        leadId: pendingStageLead.lead.id,
                        stage: pendingStageLead.nextStage,
                      })
                    }
                    disabled={moveStageMutation.isPending}
                  >
                    Confirm Move
                  </Button>
                  <Button variant="secondary" onClick={() => setPendingStageLead(null)}>
                    Cancel
                  </Button>
                </div>
              </div>
            </Alert>
          )}

          {leads.length === 0 ? (
            <div className="rounded-xl border border-slate-200 bg-white p-8 text-center">
              <p className="text-sm font-medium text-slate-900">No leads yet</p>
              <p className="mt-1 text-xs text-slate-500">
                Create a customer first, then add a lead or confirm one from Sales Copilot.
              </p>
            </div>
          ) : (
            <div className="grid gap-4 md:grid-cols-3 lg:grid-cols-4">
              {boardStages.map((stage) => {
                const stageLeads = leads.filter((l) => l.stage === stage);
                return (
                  <div key={stage} className="rounded-xl border border-slate-200 bg-white p-3">
                    <div className="mb-3 flex items-center justify-between">
                      <span className="text-xs font-semibold uppercase tracking-wide text-slate-700">
                        {stage}
                      </span>
                      <Badge tone="neutral">{stageLeads.length}</Badge>
                    </div>
                    <div className="space-y-2">
                      {stageLeads.map((lead) => (
                        <div
                          key={lead.id}
                          className="rounded-md border border-slate-200 bg-slate-50 p-2.5 text-sm"
                        >
                          <div className="font-medium text-slate-900">{lead.title}</div>
                          <div className="text-xs text-slate-600">
                            {lead.customer_name || "Customer"} · Score {lead.score}
                          </div>
                          {canWrite && (
                            <div className="mt-2">
                              <select
                                id={`lead-stage-${lead.id}`}
                                name={`leadStage-${lead.id}`}
                                aria-label={`Move stage for ${lead.title}`}
                                value={lead.stage}
                                onChange={(e) => {
                                  if (e.target.value !== lead.stage) {
                                    setPendingStageLead({ lead, nextStage: e.target.value });
                                  }
                                }}
                                className="w-full rounded border border-slate-300 bg-white px-2 py-1 text-xs"
                              >
                                {Array.from(new Set([lead.stage, ...stages])).map((opt) => (
                                  <option key={opt} value={opt}>
                                    {opt}
                                  </option>
                                ))}
                              </select>
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      ) : tab === "customers" ? (
        <div className="grid gap-6 lg:grid-cols-3">
          <div className="space-y-4 lg:col-span-2">
            {canWrite && (
              <div className="rounded-xl border border-slate-200 bg-white p-4">
                <h2 className="mb-3 text-sm font-semibold text-slate-900">Add Customer</h2>
                <form
                  className="grid gap-3 sm:grid-cols-4"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (!custName.trim()) return;
                    createCustomerMutation.mutate();
                  }}
                >
                  <Input
                    label="Full name"
                    placeholder="Full name"
                    value={custName}
                    onChange={(e) => setCustName(e.target.value)}
                    required
                  />
                  <Input
                    label="Email"
                    type="email"
                    placeholder="Email"
                    value={custEmail}
                    onChange={(e) => setCustEmail(e.target.value)}
                  />
                  <Input
                    label="Phone"
                    placeholder="Phone"
                    value={custPhone}
                    onChange={(e) => setCustPhone(e.target.value)}
                  />
                  <div className="flex items-end">
                    <Button
                      type="submit"
                      disabled={createCustomerMutation.isPending}
                      className="w-full"
                    >
                      <UserPlus className="mr-1.5 h-4 w-4" /> Save
                    </Button>
                  </div>
                </form>
              </div>
            )}

            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <div className="mb-3">
                <Input
                  label="Search customers"
                  placeholder="Search by name, email, or phone..."
                  value={customerSearch}
                  onChange={(e) => setCustomerSearch(e.target.value)}
                />
              </div>
              {customers.length === 0 ? (
                <p className="py-6 text-center text-sm text-slate-500">
                  No customers found. Add a customer to start tracking leads and interactions.
                </p>
              ) : (
                <div className="divide-y divide-slate-200">
                  {customers.map((c) => (
                    <button
                      key={c.id}
                      type="button"
                      onClick={() => setSelectedCustomerId(c.id)}
                      className={`flex w-full items-center justify-between py-3 text-left transition hover:bg-slate-50 ${
                        selectedCustomerId === c.id ? "bg-indigo-50/60 px-2" : "px-1"
                      }`}
                    >
                      <div>
                        <div className="font-medium text-slate-900">{c.full_name}</div>
                        <div className="text-xs text-slate-500">
                          {c.email || "No email"} · {c.phone || "No phone"}
                        </div>
                      </div>
                      <div className="flex gap-1">
                        {c.tags.map((t) => (
                          <Badge key={t.id} tone="brand">
                            {t.name}
                          </Badge>
                        ))}
                      </div>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <h2 className="mb-3 text-sm font-semibold text-slate-900">
              Customer Profile & Timeline
            </h2>
            {!selectedCustomerId ? (
              <p className="text-sm text-slate-500">
                Select a customer to view their activity timeline, tags, and linked leads.
              </p>
            ) : customerDetailQuery.isLoading ? (
              <LoadingState label="Loading customer timeline..." />
            ) : customerDetailQuery.error ? (
              <Alert
                title="Could not load customer timeline"
                error={customerDetailQuery.error}
                onRetry={() => void customerDetailQuery.refetch()}
              />
            ) : customerDetailQuery.data ? (
              <div className="space-y-4">
                <div>
                  <div className="text-base font-semibold text-slate-900">
                    {customerDetailQuery.data.customer.full_name}
                  </div>
                  <div className="text-xs text-slate-600">
                    {customerDetailQuery.data.customer.email}{" "}
                    {customerDetailQuery.data.customer.phone}
                  </div>
                </div>

                {canWrite && (
                  <form
                    className="flex items-end gap-2"
                    onSubmit={(e) => {
                      e.preventDefault();
                      addTagMutation.mutate();
                    }}
                  >
                    <div className="flex-1">
                      <Input
                        label="Add tag"
                        placeholder="Add tag..."
                        value={tagName}
                        onChange={(e) => setTagName(e.target.value)}
                      />
                    </div>
                    <Button type="submit" variant="secondary">
                      <Tags className="mr-1 h-3.5 w-3.5" /> Tag
                    </Button>
                  </form>
                )}

                <div>
                  <h3 className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-600">
                    Activity Timeline
                  </h3>
                  <ul className="space-y-2 text-xs">
                    {customerDetailQuery.data.timeline.map((item) => (
                      <li key={item.id} className="rounded border border-slate-200 p-2">
                        <div className="font-medium text-slate-800">{item.summary}</div>
                        <div className="text-slate-500">
                          {item.interaction_type} · {new Date(item.created_at).toLocaleString()}
                        </div>
                      </li>
                    ))}
                  </ul>
                </div>
              </div>
            ) : null}
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          {canWrite && (
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <h2 className="mb-3 text-sm font-semibold text-slate-900">
                Schedule Follow-up Task
              </h2>
              <form
                className="grid gap-3 md:grid-cols-4"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!taskTitle.trim()) return;
                  createTaskMutation.mutate();
                }}
              >
                <Input
                  label="Task title"
                  placeholder="Follow-up action..."
                  value={taskTitle}
                  onChange={(e) => setTaskTitle(e.target.value)}
                  required
                />
                <div className="space-y-1">
                  <label htmlFor="task-customer-select" className="block text-sm font-medium text-slate-700">
                    Customer
                  </label>
                  <select
                    id="task-customer-select"
                    aria-label="Task customer"
                    value={taskCustomerId}
                    onChange={(e) => setTaskCustomerId(e.target.value)}
                    className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                  >
                    <option value="">Optional customer...</option>
                    {customers.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.full_name}
                      </option>
                    ))}
                  </select>
                </div>
                <Input
                  label="Due date"
                  type="datetime-local"
                  value={taskDueAt}
                  onChange={(e) => setTaskDueAt(e.target.value)}
                />
                <div className="flex items-end">
                  <Button
                    type="submit"
                    disabled={createTaskMutation.isPending}
                    className="w-full"
                  >
                    <Plus className="mr-1.5 h-4 w-4" /> Add Task
                  </Button>
                </div>
              </form>
            </div>
          )}

          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-semibold text-slate-900">Follow-up Queue</h2>
              <select
                id="crm-task-status-filter"
                name="taskStatus"
                aria-label="Filter tasks by status"
                value={taskStatusFilter}
                onChange={(e) => setTaskStatusFilter(e.target.value)}
                className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs"
              >
                <option value="">All</option>
                <option value="open">Open</option>
                <option value="in_progress">In Progress</option>
                <option value="completed">Completed</option>
              </select>
            </div>
            {tasks.length === 0 ? (
              <p className="py-6 text-center text-sm text-slate-500">
                No follow-up tasks match the selected filter.
              </p>
            ) : (
              <div className="divide-y divide-slate-200">
                {tasks.map((t) => {
                  const isOverdue =
                    Boolean(t.due_at) &&
                    t.status !== "completed" &&
                    new Date(t.due_at!).getTime() < nowMs;
                  return (
                    <div key={t.id} className="flex items-center justify-between py-3">
                      <div>
                        <div className="flex items-center gap-2 font-medium text-slate-900">
                          <span>{t.title}</span>
                          {isOverdue && <Badge tone="warning">Overdue</Badge>}
                          <Badge tone={t.status === "completed" ? "success" : "neutral"}>
                            {t.status}
                          </Badge>
                        </div>
                        <div className="text-xs text-slate-500">
                          {t.due_at ? `Due ${new Date(t.due_at).toLocaleString()}` : "No due date"}
                        </div>
                      </div>
                      {canWrite && t.status !== "completed" && (
                        <Button
                          variant="secondary"
                          onClick={() =>
                            updateTaskMutation.mutate({ taskId: t.id, status: "completed" })
                          }
                        >
                          <CheckCircle2 className="mr-1.5 h-3.5 w-3.5" /> Complete
                        </Button>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
