import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Briefcase,
  CalendarClock,
  CheckCircle2,
  Download,
  Pencil,
  Plus,
  RefreshCw,
  Tags,
  Trash2,
  UserPlus,
  Users,
} from "lucide-react";
import { useState } from "react";
import { ApiError } from "../../api/client";
import {
  attachTag,
  createCustomer,
  createLead,
  createTag,
  createTask,
  deleteCustomerPrivacy,
  exportCustomerPrivacy,
  getCrmStages,
  getCustomerDetail,
  listCustomers,
  listLeads,
  listTasks,
  updateCustomer,
  updateLead,
  updateTask,
} from "../../api/endpoints";
import type { CrmLead, CrmTask } from "../../api/types";
import { Alert } from "../../components/ui/Alert";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { Input } from "../../components/ui/Input";
import { EmptyState, LoadingState } from "../../components/ui/LoadingState";
import { PageHeader } from "../../components/ui/PageHeader";
import { useAuth } from "../../features/auth/auth-context";
import { hasPermission } from "../../lib/permissions";

type CrmTab = "leads" | "customers" | "tasks";

const STAGE_ACCENTS: Record<
  string,
  { border: string; headerBg: string; badgeTone: "plum" | "brand" | "teal" | "warning" | "success" | "coral" }
> = {
  new: { border: "border-t-[#6d28d9]", headerBg: "bg-[#f4efff]/55", badgeTone: "brand" },
  qualified: { border: "border-t-[#0f766e]", headerBg: "bg-[#e9fbf6]/60", badgeTone: "teal" },
  proposal: { border: "border-t-[#d97706]", headerBg: "bg-[#fef6e4]/65", badgeTone: "warning" },
  negotiation: { border: "border-t-[#463666]", headerBg: "bg-[#efeaf7]/60", badgeTone: "plum" },
  won: { border: "border-t-[#059669]", headerBg: "bg-[#e9fbf6]/70", badgeTone: "success" },
  lost: { border: "border-t-[#dc4a38]", headerBg: "bg-[#fff0ed]/70", badgeTone: "coral" },
};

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
  const canManagePrivacy = hasPermission(user?.role, "privacy:manage");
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

  // Tag form & customer edit / GDPR privacy state
  const [tagName, setTagName] = useState("");
  const [editingCustomer, setEditingCustomer] = useState(false);
  const [editCustName, setEditCustName] = useState("");
  const [editCustEmail, setEditCustEmail] = useState("");
  const [editCustPhone, setEditCustPhone] = useState("");
  const [privacyNotice, setPrivacyNotice] = useState<string | null>(null);
  const [confirmPrivacyDelete, setConfirmPrivacyDelete] = useState(false);
  const [exportingPrivacy, setExportingPrivacy] = useState(false);

  const [nowMs] = useState(() => Date.now());
  const [prevOrgId, setPrevOrgId] = useState(orgId);
  if (prevOrgId !== orgId) {
    setPrevOrgId(orgId);
    setSelectedCustomerId(null);
    setPendingStageLead(null);
    setActionError(null);
    setPrivacyNotice(null);
    setEditingCustomer(false);
    setConfirmPrivacyDelete(false);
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

  const updateCustomerMutation = useMutation({
    mutationFn: () => {
      if (!selectedCustomerId) throw new Error("Customer required");
      return updateCustomer(selectedCustomerId, {
        full_name: editCustName.trim(),
        email: editCustEmail.trim(),
        phone: editCustPhone.trim(),
      });
    },
    onSuccess: () => {
      setActionError(null);
      setEditingCustomer(false);
      void queryClient.invalidateQueries({ queryKey: ["crm", orgId] });
    },
    onError: (err) => setActionError(formatError(err)),
  });

  const privacyDeleteMutation = useMutation({
    mutationFn: (customerId: string) => deleteCustomerPrivacy(customerId),
    onSuccess: (summary) => {
      setActionError(null);
      setConfirmPrivacyDelete(false);
      setSelectedCustomerId(null);
      setEditingCustomer(false);
      setPrivacyNotice(
        `Cascade deleted customer: ${summary.conversations_deleted} conversation(s) and ${summary.audio_blobs_removed} audio object(s) removed.`,
      );
      void queryClient.invalidateQueries({ queryKey: ["crm", orgId] });
    },
    onError: (err) => setActionError(formatError(err)),
  });

  async function handleExportCustomerPrivacy(customerId: string) {
    setActionError(null);
    setExportingPrivacy(true);
    try {
      const bundle = await exportCustomerPrivacy(customerId);
      const blob = new Blob([JSON.stringify(bundle, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `customer-${customerId}-export.json`;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setActionError(formatError(err));
    } finally {
      setExportingPrivacy(false);
    }
  }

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

  const isLoading =
    stagesQuery.isLoading ||
    leadsQuery.isLoading ||
    customersQuery.isLoading ||
    (tab === "tasks" && tasksQuery.isLoading);
  const activeQueryError =
    stagesQuery.error ?? leadsQuery.error ?? customersQuery.error ?? tasksQuery.error;
  const stageSet = new Set(stages);
  const extraLeadStages = Array.from(
    new Set(leads.map((l) => l.stage).filter((stage) => !stageSet.has(stage))),
  );
  const boardStages = [...stages, ...extraLeadStages];

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Revenue Operations"
        title="CRM & Pipeline"
        subtitle="Manage customers, template-driven lead stages, activity timelines, and follow-up tasks."
        icon={Briefcase}
        tone="teal"
        breadcrumbs={[{ label: "Workspace", to: "/dashboard" }, { label: "CRM & Leads" }]}
      />

      {privacyNotice && (
        <Alert variant="success" title="Privacy action completed">
          {privacyNotice}
        </Alert>
      )}

      {actionError && (
        <Alert variant="error" title="CRM action failed">
          <p>{actionError.message}</p>
          {actionError.requestId && (
            <p className="mt-1 font-mono text-xs opacity-75">Request ID: {actionError.requestId}</p>
          )}
        </Alert>
      )}

      {activeQueryError && (
        <Alert variant="error" title="Failed to load CRM data">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <p>{formatError(activeQueryError).message}</p>
              {formatError(activeQueryError).requestId && (
                <p className="mt-1 font-mono text-xs opacity-75">
                  Request ID: {formatError(activeQueryError).requestId}
                </p>
              )}
            </div>
            <Button
              variant="secondary"
              onClick={() => void queryClient.invalidateQueries({ queryKey: ["crm", orgId] })}
            >
              <RefreshCw className="h-3.5 w-3.5" /> Retry
            </Button>
          </div>
        </Alert>
      )}

      <div className="flex flex-wrap gap-2 border-b border-[#e5ded1] pb-3.5">
        <Button
          aria-pressed={tab === "leads"}
          variant={tab === "leads" ? "primary" : "secondary"}
          onClick={() => setTab("leads")}
        >
          Leads Pipeline ({leads.length})
        </Button>
        <Button
          aria-pressed={tab === "customers"}
          variant={tab === "customers" ? "primary" : "secondary"}
          onClick={() => setTab("customers")}
        >
          <Users className="h-3.5 w-3.5" /> Customers ({customers.length})
        </Button>
        <Button
          aria-pressed={tab === "tasks"}
          variant={tab === "tasks" ? "primary" : "secondary"}
          onClick={() => setTab("tasks")}
        >
          <CalendarClock className="h-3.5 w-3.5" /> Follow-up Tasks ({tasks.length})
        </Button>
      </div>

      {isLoading ? (
        <LoadingState label="Loading CRM workspace..." />
      ) : tab === "leads" ? (
        <div className="space-y-6">
          {canWrite && (
            <div className="rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-5 shadow-2xs">
              <h2 className="mb-3 text-sm font-bold text-[#1c1726]">Create Lead</h2>
              <form
                className="grid gap-3 md:grid-cols-5"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (!leadCustomerId || !leadTitle.trim()) return;
                  createLeadMutation.mutate();
                }}
              >
                <div className="space-y-1.5">
                  <label htmlFor="lead-customer-select" className="block text-sm font-semibold text-[#221933]">
                    Customer
                  </label>
                  <select
                    id="lead-customer-select"
                    aria-label="Lead customer"
                    value={leadCustomerId}
                    onChange={(e) => setLeadCustomerId(e.target.value)}
                    className="w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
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
                <div className="space-y-1.5">
                  <label htmlFor="lead-stage-select" className="block text-sm font-semibold text-[#221933]">
                    Stage
                  </label>
                  <select
                    id="lead-stage-select"
                    aria-label="Lead stage"
                    value={leadStage || stages[0]}
                    onChange={(e) => setLeadStage(e.target.value)}
                    className="w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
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
                    variant="teal"
                    disabled={createLeadMutation.isPending || !leadCustomerId}
                    className="w-full"
                  >
                    <Plus className="h-4 w-4" /> Add Lead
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
            <EmptyState
              icon={Briefcase}
              title="No leads yet"
              description="Create a customer first, then add a lead or confirm one from Sales Copilot."
            />
          ) : (
            <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
              {boardStages.map((stage) => {
                const stageLeads = leads.filter((l) => l.stage === stage);
                const style = STAGE_ACCENTS[stage] ?? {
                  border: "border-t-[#6d28d9]",
                  headerBg: "bg-[#f3efe8]",
                  badgeTone: "neutral" as const,
                };
                return (
                  <div
                    key={stage}
                    className={`min-w-0 overflow-hidden rounded-2xl border border-t-4 border-[#e5ded1] ${style.border} bg-[#fffdf9] shadow-2xs`}
                  >
                    <div className={`flex items-center justify-between border-b border-[#efe8dc] px-3.5 py-2.5 ${style.headerBg}`}>
                      <span className="text-xs font-bold tracking-wider text-[#1c1726] uppercase">
                        {stage}
                      </span>
                      <Badge tone={style.badgeTone}>{stageLeads.length}</Badge>
                    </div>
                    <div className="space-y-2.5 p-3">
                      {stageLeads.length === 0 ? (
                        <p className="py-4 text-center text-xs font-medium text-[#574f66]">
                          No deals in {stage}
                        </p>
                      ) : (
                        stageLeads.map((lead) => (
                          <div
                            key={lead.id}
                            className="rounded-xl border border-[#e5ded1] bg-[#faf8f5] p-3 text-sm transition hover:border-[#d4cab9]"
                          >
                            <div className="font-bold text-[#1c1726]">{lead.title}</div>
                            <div className="mt-1 text-xs font-medium text-[#554c66]">
                              {lead.customer_name || "Customer"} · Score {lead.score}
                            </div>
                            {canWrite && (
                              <div className="mt-2.5">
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
                                  className="w-full rounded-lg border border-[#d4cab9] bg-[#fffdf9] px-2.5 py-1.5 text-xs font-medium text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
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
                        ))
                      )}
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
              <div className="rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-5 shadow-2xs">
                <h2 className="mb-3 text-sm font-bold text-[#1c1726]">Add Customer</h2>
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
                      variant="teal"
                      disabled={createCustomerMutation.isPending}
                      className="w-full"
                    >
                      <UserPlus className="h-4 w-4" /> Save
                    </Button>
                  </div>
                </form>
              </div>
            )}

            <div className="rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-5 shadow-2xs">
              <div className="mb-3">
                <Input
                  label="Search customers"
                  placeholder="Search by name, email, or phone..."
                  value={customerSearch}
                  onChange={(e) => setCustomerSearch(e.target.value)}
                />
              </div>
              {customers.length === 0 ? (
                <p className="py-6 text-center text-sm text-[#716784]">
                  No customers found. Add a customer to start tracking leads and interactions.
                </p>
              ) : (
                <div className="divide-y divide-[#efe8dc]">
                  {customers.map((c) => (
                    <button
                      key={c.id}
                      type="button"
                      onClick={() => setSelectedCustomerId(c.id)}
                      className={`flex w-full items-center justify-between gap-2 rounded-xl py-3 text-left transition hover:bg-[#faf8f5] ${
                        selectedCustomerId === c.id ? "bg-[#f4efff] px-3" : "px-2"
                      }`}
                    >
                      <div className="min-w-0">
                        <div className="font-bold text-[#1c1726]">{c.full_name}</div>
                        <div className="truncate text-xs text-[#554c66]">
                          {c.email || "No email"} · {c.phone || "No phone"}
                        </div>
                      </div>
                      <div className="flex shrink-0 flex-wrap gap-1">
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

          <div className="rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-5 shadow-2xs">
            <h2 className="mb-3 text-sm font-bold text-[#1c1726]">
              Customer Profile &amp; Timeline
            </h2>
            {!selectedCustomerId ? (
              <p className="text-sm text-[#716784]">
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
                <div className="rounded-xl bg-[#faf8f5] p-3.5">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="text-base font-bold text-[#1c1726]">
                        {customerDetailQuery.data.customer.full_name}
                      </div>
                      <div className="mt-0.5 text-xs text-[#554c66]">
                        {customerDetailQuery.data.customer.email || "No email"} ·{" "}
                        {customerDetailQuery.data.customer.phone || "No phone"}
                      </div>
                    </div>
                    {canWrite && (
                      <Button
                        type="button"
                        variant="ghost"
                        aria-label="Edit customer"
                        onClick={() => {
                          setEditCustName(customerDetailQuery.data.customer.full_name);
                          setEditCustEmail(customerDetailQuery.data.customer.email);
                          setEditCustPhone(customerDetailQuery.data.customer.phone);
                          setEditingCustomer((prev) => !prev);
                        }}
                      >
                        <Pencil className="h-3.5 w-3.5" aria-hidden="true" />
                      </Button>
                    )}
                  </div>
                  {editingCustomer && canWrite ? (
                    <form
                      aria-label="Edit customer form"
                      className="mt-3 space-y-2 border-t border-[#e5ded1] pt-3"
                      onSubmit={(e) => {
                        e.preventDefault();
                        if (!editCustName.trim()) return;
                        updateCustomerMutation.mutate();
                      }}
                    >
                      <Input
                        label="Edit full name"
                        value={editCustName}
                        onChange={(e) => setEditCustName(e.target.value)}
                        required
                      />
                      <Input
                        label="Edit email"
                        type="email"
                        value={editCustEmail}
                        onChange={(e) => setEditCustEmail(e.target.value)}
                      />
                      <Input
                        label="Edit phone"
                        value={editCustPhone}
                        onChange={(e) => setEditCustPhone(e.target.value)}
                      />
                      <div className="flex gap-2">
                        <Button type="submit" isLoading={updateCustomerMutation.isPending}>
                          Save changes
                        </Button>
                        <Button
                          type="button"
                          variant="secondary"
                          onClick={() => setEditingCustomer(false)}
                        >
                          Cancel
                        </Button>
                      </div>
                    </form>
                  ) : null}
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
                      <Tags className="h-3.5 w-3.5" /> Tag
                    </Button>
                  </form>
                )}

                <div>
                  <h3 className="mb-2 text-xs font-bold tracking-wider text-[#5b21b6] uppercase">
                    Linked Leads ({customerDetailQuery.data.leads.length})
                  </h3>
                  {customerDetailQuery.data.leads.length === 0 ? (
                    <p className="text-xs text-[#716784]">No linked leads yet.</p>
                  ) : (
                    <ul className="space-y-1.5 text-xs">
                      {customerDetailQuery.data.leads.map((l) => (
                        <li
                          key={l.id}
                          className="flex items-center justify-between gap-2 rounded-xl border border-[#e5ded1] bg-[#faf8f5] px-2.5 py-1.5"
                        >
                          <span className="truncate font-semibold text-[#1c1726]">{l.title}</span>
                          <Badge tone="brand">{l.stage}</Badge>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                <div>
                  <h3 className="mb-2 text-xs font-bold tracking-wider text-[#0f766e] uppercase">
                    Follow-up Tasks ({customerDetailQuery.data.tasks.length})
                  </h3>
                  {customerDetailQuery.data.tasks.length === 0 ? (
                    <p className="text-xs text-[#716784]">No tasks linked to this customer.</p>
                  ) : (
                    <ul className="space-y-1.5 text-xs">
                      {customerDetailQuery.data.tasks.map((t) => (
                        <li
                          key={t.id}
                          className="flex items-center justify-between gap-2 rounded-xl border border-[#e5ded1] bg-[#faf8f5] px-2.5 py-1.5"
                        >
                          <span className="truncate font-semibold text-[#1c1726]">{t.title}</span>
                          <Badge tone={t.status === "completed" ? "success" : "neutral"}>
                            {t.status}
                          </Badge>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                <div>
                  <h3 className="mb-2 text-xs font-bold tracking-wider text-[#5b21b6] uppercase">
                    Activity Timeline
                  </h3>
                  {customerDetailQuery.data.timeline.length === 0 ? (
                    <p className="text-xs text-[#716784]">No activity events recorded yet.</p>
                  ) : (
                    <ul className="space-y-2 text-xs">
                      {customerDetailQuery.data.timeline.map((item) => (
                        <li
                          key={item.id}
                          className="rounded-xl border border-[#e5ded1] bg-[#faf8f5] p-2.5"
                        >
                          <div className="font-semibold text-[#1c1726]">{item.summary}</div>
                          <div className="mt-0.5 text-[#716784]">
                            {item.interaction_type} · {new Date(item.created_at).toLocaleString()}
                          </div>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>

                {canManagePrivacy && (
                  <div className="space-y-2 border-t border-[#e5ded1] pt-3">
                    <p className="text-xs font-bold tracking-wider text-[#dc4a38] uppercase">
                      Owner GDPR Privacy Controls
                    </p>
                    <div className="flex flex-wrap gap-2">
                      <Button
                        type="button"
                        variant="secondary"
                        isLoading={exportingPrivacy}
                        onClick={() =>
                          void handleExportCustomerPrivacy(customerDetailQuery.data.customer.id)
                        }
                      >
                        <Download className="h-3.5 w-3.5" aria-hidden="true" /> Export data JSON
                      </Button>
                      <Button
                        type="button"
                        variant="danger"
                        onClick={() => setConfirmPrivacyDelete(true)}
                      >
                        <Trash2 className="h-3.5 w-3.5" aria-hidden="true" /> Delete customer &amp; calls
                      </Button>
                    </div>
                  </div>
                )}

                <ConfirmDialog
                  open={confirmPrivacyDelete}
                  title={`Cascade Delete ${customerDetailQuery.data.customer.full_name}?`}
                  description="This permanently removes this customer record, all linked conversations, transcript segments, consent trails, and stored audio objects."
                  confirmLabel="Permanently delete"
                  variant="danger"
                  isBusy={privacyDeleteMutation.isPending}
                  onCancel={() => setConfirmPrivacyDelete(false)}
                  onConfirm={() => {
                    if (customerDetailQuery.data?.customer.id) {
                      privacyDeleteMutation.mutate(customerDetailQuery.data.customer.id);
                    }
                  }}
                />
              </div>
            ) : null}
          </div>
        </div>
      ) : (
        <div className="space-y-4">
          {canWrite && (
            <div className="rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-5 shadow-2xs">
              <h2 className="mb-3 text-sm font-bold text-[#1c1726]">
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
                <div className="space-y-1.5">
                  <label htmlFor="task-customer-select" className="block text-sm font-semibold text-[#221933]">
                    Customer
                  </label>
                  <select
                    id="task-customer-select"
                    aria-label="Task customer"
                    value={taskCustomerId}
                    onChange={(e) => setTaskCustomerId(e.target.value)}
                    className="w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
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
                    <Plus className="h-4 w-4" /> Add Task
                  </Button>
                </div>
              </form>
            </div>
          )}

          <div className="rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-5 shadow-2xs">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-bold text-[#1c1726]">Follow-up Queue</h2>
              <select
                id="crm-task-status-filter"
                name="taskStatus"
                aria-label="Filter tasks by status"
                value={taskStatusFilter}
                onChange={(e) => setTaskStatusFilter(e.target.value)}
                className="rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3 py-1.5 text-xs font-medium text-[#1c1726]"
              >
                <option value="">All</option>
                <option value="open">Open</option>
                <option value="in_progress">In Progress</option>
                <option value="completed">Completed</option>
              </select>
            </div>
            {tasks.length === 0 ? (
              <p className="py-6 text-center text-sm text-[#716784]">
                No follow-up tasks match the selected filter.
              </p>
            ) : (
              <div className="divide-y divide-[#efe8dc]">
                {tasks.map((t) => {
                  const isOverdue =
                    Boolean(t.due_at) &&
                    t.status !== "completed" &&
                    new Date(t.due_at!).getTime() < nowMs;
                  return (
                    <div key={t.id} className="flex flex-wrap items-center justify-between gap-3 py-3.5">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2 font-semibold text-[#1c1726]">
                          <span>{t.title}</span>
                          {isOverdue && <Badge tone="coral">Overdue</Badge>}
                          <Badge
                            tone={
                              t.status === "completed"
                                ? "teal"
                                : t.status === "open"
                                  ? "warning"
                                  : "neutral"
                            }
                          >
                            {t.status}
                          </Badge>
                        </div>
                        <div className="mt-0.5 text-xs text-[#716784]">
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
                          <CheckCircle2 className="h-3.5 w-3.5 text-[#0f766e]" /> Complete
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
