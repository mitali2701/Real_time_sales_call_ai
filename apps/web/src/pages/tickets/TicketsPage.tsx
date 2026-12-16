import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, LifeBuoy, Plus, RefreshCw } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "../../api/client";
import {
  confirmTicketDraft,
  createTicket,
  listOrgMembers,
  listTickets,
  updateTicket,
} from "../../api/endpoints";
import type { EscalationReason, TicketPriority, TicketStatus } from "../../api/types";
import { Alert } from "../../components/ui/Alert";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { EmptyState, LoadingState } from "../../components/ui/LoadingState";
import { PageHeader } from "../../components/ui/PageHeader";
import { useAuth } from "../../features/auth/auth-context";
import { hasPermission } from "../../lib/permissions";

const STATUS_FILTERS: Array<{ value: "" | TicketStatus; label: string }> = [
  { value: "", label: "All" },
  { value: "draft", label: "Draft Escalations" },
  { value: "open", label: "Open" },
  { value: "in_progress", label: "In Progress" },
  { value: "resolved", label: "Resolved" },
  { value: "closed", label: "Closed" },
];

const REASON_LABELS: Record<EscalationReason, string> = {
  customer_request: "Customer Request",
  low_confidence: "Low AI Confidence",
  policy_question: "Policy Clarification",
  pricing_question: "Pricing Clarification",
  complaint: "Complaint",
  technical_issue: "Technical Issue",
  other: "Other",
};

function priorityTone(p: TicketPriority): "muted" | "neutral" | "warning" | "coral" {
  if (p === "urgent") return "coral";
  if (p === "high") return "warning";
  if (p === "normal") return "neutral";
  return "muted";
}

function statusTone(s: TicketStatus): "muted" | "neutral" | "warning" | "brand" | "teal" {
  if (s === "draft") return "warning";
  if (s === "open") return "brand";
  if (s === "in_progress") return "neutral";
  if (s === "resolved") return "teal";
  return "muted";
}

export function TicketsPage() {
  const { user } = useAuth();
  const orgId = user?.active_org_id ?? null;
  const queryClient = useQueryClient();

  const canWrite = hasPermission(user?.role, "support:write");
  const canReadMembers = hasPermission(user?.role, "users:read");

  const [statusFilter, setStatusFilter] = useState<"" | TicketStatus>("");
  const [showCreate, setShowCreate] = useState(false);
  const [subject, setSubject] = useState("");
  const [description, setDescription] = useState("");
  const [priority, setPriority] = useState<TicketPriority>("normal");
  const [reason, setReason] = useState<EscalationReason>("customer_request");
  const [actionError, setActionError] = useState<unknown>(null);
  const [draftOverrides, setDraftOverrides] = useState<
    Record<string, { priority?: TicketPriority; assignedTo?: string | null }>
  >({});

  const [prevOrgId, setPrevOrgId] = useState(orgId);
  if (prevOrgId !== orgId) {
    setPrevOrgId(orgId);
    setStatusFilter("");
    setShowCreate(false);
    setSubject("");
    setDescription("");
    setActionError(null);
    setDraftOverrides({});
  }

  const ticketsQuery = useQuery({
    queryKey: ["support", orgId, "tickets", statusFilter],
    queryFn: () => listTickets(statusFilter ? { status: statusFilter } : undefined),
    enabled: Boolean(orgId),
  });

  const membersQuery = useQuery({
    queryKey: ["org", orgId, "members"],
    queryFn: listOrgMembers,
    enabled: Boolean(orgId && canReadMembers),
  });

  async function invalidateTickets() {
    await queryClient.invalidateQueries({ queryKey: ["support", orgId, "tickets"] });
    await queryClient.invalidateQueries({ queryKey: ["analytics", orgId] });
  }

  const createMutation = useMutation({
    mutationFn: () =>
      createTicket({
        subject: subject.trim(),
        description: description.trim(),
        priority,
        escalation_reason: reason,
        source: "manual",
      }),
    onSuccess: async () => {
      setActionError(null);
      setSubject("");
      setDescription("");
      setShowCreate(false);
      await invalidateTickets();
    },
    onError: (err) => {
      setActionError(err);
    },
  });

  const confirmMutation = useMutation({
    mutationFn: ({
      ticketId,
      priority: overridePriority,
      assignedTo,
    }: {
      ticketId: string;
      priority?: TicketPriority;
      assignedTo?: string | null;
    }) =>
      confirmTicketDraft(ticketId, {
        ...(overridePriority ? { priority: overridePriority } : {}),
        ...(assignedTo !== undefined ? { assigned_to: assignedTo } : {}),
      }),
    onSuccess: async () => {
      setActionError(null);
      await invalidateTickets();
    },
    onError: (err) => {
      setActionError(err);
    },
  });

  const updateMutation = useMutation({
    mutationFn: ({
      ticketId,
      status,
      assignedTo,
    }: {
      ticketId: string;
      status?: "open" | "in_progress" | "resolved" | "closed";
      assignedTo?: string | null;
    }) => updateTicket(ticketId, { status, assigned_to: assignedTo }),
    onSuccess: async () => {
      setActionError(null);
      await invalidateTickets();
    },
    onError: (err) => {
      setActionError(err);
    },
  });

  const members = (membersQuery.data ?? []).filter((m) => m.status === "active");

  if (ticketsQuery.isLoading) {
    return <LoadingState label="Loading support ticket queue..." />;
  }

  if (ticketsQuery.error) {
    const err = ticketsQuery.error;
    const detail = err instanceof ApiError ? err.detail || err.message : "Failed to load tickets.";
    const requestId = err instanceof ApiError ? err.requestId : undefined;
    return (
      <Alert variant="error" title="Could not load support tickets">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <p>{detail}</p>
            {requestId ? <p className="mt-1 text-xs opacity-75">Request ID: {requestId}</p> : null}
          </div>
          <Button variant="secondary" onClick={() => void ticketsQuery.refetch()}>
            <RefreshCw className="mr-1.5 h-3.5 w-3.5" /> Retry
          </Button>
        </div>
      </Alert>
    );
  }

  const tickets = ticketsQuery.data ?? [];

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Customer Support & Escalations"
        title="Support Tickets & Escalations"
        subtitle="Review AI escalation drafts, confirm human handoffs, and manage resolution status."
        icon={LifeBuoy}
        tone="coral"
        breadcrumbs={[{ label: "Workspace", to: "/dashboard" }, { label: "Support Tickets" }]}
        actions={
          canWrite ? (
            <Button onClick={() => setShowCreate((prev) => !prev)}>
              <Plus className="h-4 w-4" />
              New Ticket
            </Button>
          ) : null
        }
      />

      {actionError ? <Alert variant="error" error={actionError} /> : null}

      {showCreate && canWrite ? (
        <section className="rounded-2xl border border-[#fbc6be] bg-[#fffdf9] p-5 shadow-xs sm:p-6">
          <h2 className="text-base font-bold text-[#1c1726]">Create Support Ticket</h2>
          <form
            className="mt-4 space-y-4"
            onSubmit={(e) => {
              e.preventDefault();
              if (subject.trim().length >= 2) createMutation.mutate();
            }}
          >
            <Input
              label="Subject"
              value={subject}
              onChange={(e) => setSubject(e.target.value)}
              placeholder="Summary of issue or escalation"
              required
              minLength={2}
              maxLength={200}
            />
            <div className="space-y-1.5">
              <label htmlFor="ticket-description" className="block text-sm font-semibold text-[#221933]">
                Details
              </label>
              <textarea
                id="ticket-description"
                rows={3}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                maxLength={5000}
                placeholder="Customer context, policy question, or requested follow-up"
                className="w-full rounded-xl border border-[#d4cab9] bg-[#faf8f5] px-3.5 py-2.5 text-sm text-[#1c1726] placeholder:text-[#716784] focus:border-[#6d28d9] focus:bg-[#fffdf9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
              />
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <label htmlFor="ticket-priority" className="block text-sm font-semibold text-[#221933]">
                  Priority
                </label>
                <select
                  id="ticket-priority"
                  value={priority}
                  onChange={(e) => setPriority(e.target.value as TicketPriority)}
                  className="w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
                >
                  <option value="low">Low</option>
                  <option value="normal">Normal</option>
                  <option value="high">High</option>
                  <option value="urgent">Urgent</option>
                </select>
              </div>
              <div className="space-y-1.5">
                <label htmlFor="ticket-reason" className="block text-sm font-semibold text-[#221933]">
                  Escalation reason
                </label>
                <select
                  id="ticket-reason"
                  value={reason}
                  onChange={(e) => setReason(e.target.value as EscalationReason)}
                  className="w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
                >
                  {Object.entries(REASON_LABELS).map(([k, lbl]) => (
                    <option key={k} value={k}>
                      {lbl}
                    </option>
                  ))}
                </select>
              </div>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button type="submit" isLoading={createMutation.isPending}>
                Create Ticket
              </Button>
              <Button type="button" variant="secondary" onClick={() => setShowCreate(false)}>
                Cancel
              </Button>
            </div>
          </form>
        </section>
      ) : null}

      <div className="flex flex-wrap gap-2" role="group" aria-label="Ticket status filter">
        {STATUS_FILTERS.map((f) => (
          <button
            key={f.value || "all"}
            type="button"
            aria-pressed={statusFilter === f.value}
            onClick={() => setStatusFilter(f.value)}
            className={`rounded-xl px-3.5 py-2 text-xs font-semibold transition ${
              statusFilter === f.value
                ? "bg-[#221933] text-white shadow-xs"
                : "border border-[#d4cab9] bg-[#fffdf9] text-[#3c344a] hover:bg-[#f3efe8]"
            }`}
          >
            {f.label}
          </button>
        ))}
      </div>

      {tickets.length === 0 ? (
        <EmptyState
          icon={LifeBuoy}
          title="No support tickets"
          description="Escalations from conversations or the AI Customer Assistant will appear here for human review."
          action={
            canWrite ? (
              <Button onClick={() => setShowCreate(true)}>Create Ticket</Button>
            ) : undefined
          }
        />
      ) : (
        <div className="space-y-3">
          {tickets.map((ticket) => (
            <article
              key={ticket.id}
              className={`rounded-2xl border bg-[#fffdf9] p-5 shadow-2xs transition hover:border-[#d4cab9] ${
                ticket.status === "draft"
                  ? "border-[#f7dca2]"
                  : ticket.priority === "urgent"
                    ? "border-[#fbc6be]"
                    : "border-[#e5ded1]"
              }`}
            >
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="min-w-0 flex-1 space-y-1.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <h2 className="text-base font-bold text-[#1c1726]">{ticket.subject}</h2>
                    <Badge tone={statusTone(ticket.status)}>{ticket.status}</Badge>
                    <Badge tone={priorityTone(ticket.priority)}>{ticket.priority}</Badge>
                    <Badge tone="plum">{ticket.escalation_reason}</Badge>
                    <Badge tone="muted">source: {ticket.source}</Badge>
                  </div>
                  {ticket.description ? (
                    <p className="text-sm leading-relaxed whitespace-pre-wrap text-[#3c344a]">
                      {ticket.description}
                    </p>
                  ) : null}
                  <div className="flex flex-wrap gap-3 pt-1 text-xs text-[#716784]">
                    <span>Created {new Date(ticket.created_at).toLocaleString()}</span>
                    {ticket.conversation_id ? (
                      <Link
                        to={`/conversations/${ticket.conversation_id}`}
                        className="font-semibold text-[#6d28d9] hover:underline"
                      >
                        View Conversation
                      </Link>
                    ) : null}
                  </div>
                </div>

                {canWrite ? (
                  <div className="flex flex-wrap items-center gap-2">
                    {ticket.status === "draft" ? (
                      <div className="flex flex-wrap items-center gap-2">
                        <select
                          aria-label={`Draft priority for ${ticket.subject}`}
                          value={draftOverrides[ticket.id]?.priority ?? ticket.priority}
                          onChange={(e) =>
                            setDraftOverrides((prev) => ({
                              ...prev,
                              [ticket.id]: {
                                ...prev[ticket.id],
                                priority: e.target.value as TicketPriority,
                              },
                            }))
                          }
                          className="rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-2.5 py-1.5 text-xs font-medium text-[#1c1726]"
                        >
                          <option value="low">Low</option>
                          <option value="normal">Normal</option>
                          <option value="high">High</option>
                          <option value="urgent">Urgent</option>
                        </select>
                        {canReadMembers && members.length > 0 ? (
                          <select
                            aria-label={`Draft assignee for ${ticket.subject}`}
                            value={draftOverrides[ticket.id]?.assignedTo ?? (ticket.assigned_to ?? "")}
                            onChange={(e) =>
                              setDraftOverrides((prev) => ({
                                ...prev,
                                [ticket.id]: {
                                  ...prev[ticket.id],
                                  assignedTo: e.target.value || null,
                                },
                              }))
                            }
                            className="max-w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-2.5 py-1.5 text-xs font-medium text-[#1c1726]"
                          >
                            <option value="">Unassigned</option>
                            {members.map((m) => (
                              <option key={m.user_id} value={m.user_id}>
                                {m.email} ({m.role})
                              </option>
                            ))}
                          </select>
                        ) : null}
                        <Button
                          isLoading={confirmMutation.isPending}
                          onClick={() =>
                            confirmMutation.mutate({
                              ticketId: ticket.id,
                              priority: draftOverrides[ticket.id]?.priority,
                              assignedTo: draftOverrides[ticket.id]?.assignedTo,
                            })
                          }
                        >
                          <CheckCircle2 className="h-4 w-4" />
                          Confirm &amp; Open Ticket
                        </Button>
                      </div>
                    ) : (
                      <>
                        {canReadMembers && members.length > 0 ? (
                          <select
                            id={`ticket-assignee-${ticket.id}`}
                            name={`ticketAssignee-${ticket.id}`}
                            aria-label={`Assignee for ${ticket.subject}`}
                            value={ticket.assigned_to ?? ""}
                            onChange={(e) =>
                              updateMutation.mutate({
                                ticketId: ticket.id,
                                assignedTo: e.target.value || null,
                              })
                            }
                            className="max-w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3 py-1.5 text-xs font-medium text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
                          >
                            <option value="">Unassigned</option>
                            {members.map((m) => (
                              <option key={m.user_id} value={m.user_id}>
                                {m.email} ({m.role})
                              </option>
                            ))}
                          </select>
                        ) : null}
                        <select
                          id={`ticket-status-${ticket.id}`}
                          name={`ticketStatus-${ticket.id}`}
                          aria-label={`Status for ${ticket.subject}`}
                          value={ticket.status}
                          onChange={(e) =>
                            updateMutation.mutate({
                              ticketId: ticket.id,
                              status: e.target.value as "open" | "in_progress" | "resolved" | "closed",
                            })
                          }
                          className="rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3 py-1.5 text-xs font-medium text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
                        >
                          <option value="open">Open</option>
                          <option value="in_progress">In Progress</option>
                          <option value="resolved">Resolved</option>
                          <option value="closed">Closed</option>
                        </select>
                      </>
                    )}
                  </div>
                ) : null}
              </div>
            </article>
          ))}
        </div>
      )}
    </div>
  );
}
