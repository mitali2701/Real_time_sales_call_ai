import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Copy, PlusCircle, RefreshCw, Sparkles } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "../../api/client";
import {
  createCustomer,
  createLead,
  getConversationSuggestions,
  listCustomers,
} from "../../api/endpoints";
import type { CrmLead } from "../../api/types";
import { Alert } from "../../components/ui/Alert";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { LoadingState } from "../../components/ui/LoadingState";
import { useAuth } from "../../features/auth/auth-context";
import { hasPermission } from "../../lib/permissions";

interface SalesCopilotPanelProps {
  conversationId: string;
  customerId?: string | null;
  hasContext?: boolean;
}

export function SalesCopilotPanel({
  conversationId,
  customerId,
  hasContext = true,
}: SalesCopilotPanelProps) {
  const { user } = useAuth();
  const orgId = user?.active_org_id ?? null;
  const canCreateLead = hasPermission(user?.role, "crm:write");
  const queryClient = useQueryClient();

  const [copiedReply, setCopiedReply] = useState(false);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [leadTitle, setLeadTitle] = useState("");
  const [selectedCustomerId, setSelectedCustomerId] = useState(customerId ?? "");
  const [quickCustName, setQuickCustName] = useState("");
  const [quickCustEmail, setQuickCustEmail] = useState("");
  const [idempotencyKey, setIdempotencyKey] = useState("");
  const [createdLead, setCreatedLead] = useState<CrmLead | null>(null);
  const [leadError, setLeadError] = useState<string | null>(null);
  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current) {
        clearTimeout(copyTimerRef.current);
        copyTimerRef.current = null;
      }
    };
  }, []);

  const contextKey = `${orgId ?? ""}:${conversationId}:${customerId ?? ""}`;
  const [prevContextKey, setPrevContextKey] = useState(contextKey);
  if (prevContextKey !== contextKey) {
    setPrevContextKey(contextKey);
    setConfirmOpen(false);
    setCreatedLead(null);
    setLeadError(null);
    setLeadTitle("");
    setQuickCustName("");
    setQuickCustEmail("");
    setSelectedCustomerId(customerId ?? "");
    setIdempotencyKey("");
    setCopiedReply(false);
  }

  const suggestionsQuery = useQuery({
    queryKey: ["conversations", orgId, conversationId, "suggestions"],
    queryFn: () => getConversationSuggestions(conversationId),
    enabled: Boolean(orgId && conversationId && hasContext),
  });

  const customersQuery = useQuery({
    queryKey: ["crm", orgId, "customers", "copilot-select"],
    queryFn: () => listCustomers(),
    enabled: Boolean(orgId && canCreateLead && confirmOpen),
  });

  const createLeadMutation = useMutation({
    mutationFn: async () => {
      const data = suggestionsQuery.data;
      if (!data) {
        throw new Error("Suggestions are not loaded yet.");
      }
      let targetCustomerId = selectedCustomerId.trim();
      if (!targetCustomerId) {
        if (!quickCustName.trim()) {
          throw new Error("Select an existing customer or enter a new customer name.");
        }
        const createdCustomer = await createCustomer({
          full_name: quickCustName.trim(),
          email: quickCustEmail.trim(),
          source: "ai_copilot",
        });
        targetCustomerId = createdCustomer.id;
        setSelectedCustomerId(targetCustomerId);
      }
      const key = idempotencyKey || crypto.randomUUID();
      if (!idempotencyKey) {
        setIdempotencyKey(key);
      }
      return createLead(
        {
          customer_id: targetCustomerId,
          title: leadTitle.trim() || `Deal from ${data.lead_draft.intent}`,
          source: "ai_copilot",
          confirmed: true,
          interested_product_ids: data.lead_draft.recommended_product_ids,
          created_from_conversation: conversationId,
          idempotency_key: key,
          notes: data.lead_draft.notes,
        },
        key,
      );
    },
    onSuccess: (lead) => {
      setLeadError(null);
      setCreatedLead(lead);
      setConfirmOpen(false);
      void queryClient.invalidateQueries({ queryKey: ["crm", orgId] });
    },
    onError: (err) => {
      setLeadError(err instanceof ApiError ? err.detail || err.message : String(err));
    },
  });

  if (!hasContext) {
    return (
      <section
        aria-label="Sales Copilot"
        className="rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm text-slate-600"
      >
        <div className="flex items-center gap-2 font-semibold text-slate-900">
          <Sparkles className="h-4 w-4 text-indigo-600" />
          <h2>Sales Copilot</h2>
        </div>
        <p className="mt-1 text-xs text-slate-600">
          Record or upload consented audio to generate grounded Sales Copilot suggestions and lead
          drafts.
        </p>
      </section>
    );
  }

  if (suggestionsQuery.isLoading) {
    return <LoadingState label="Generating grounded Sales Copilot suggestions..." />;
  }

  if (suggestionsQuery.error) {
    const err = suggestionsQuery.error;
    const msg = err instanceof ApiError ? err.detail || err.message : "Copilot unavailable.";
    const reqId = err instanceof ApiError ? err.requestId : undefined;
    return (
      <Alert variant="error" title="Sales Copilot error">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <p>{msg}</p>
            {reqId && <p className="mt-1 text-xs opacity-75">Request ID: {reqId}</p>}
          </div>
          <Button variant="secondary" onClick={() => void suggestionsQuery.refetch()}>
            <RefreshCw className="mr-1.5 h-3.5 w-3.5" /> Retry
          </Button>
        </div>
      </Alert>
    );
  }

  const data = suggestionsQuery.data;
  if (!data) {
    return null;
  }

  const { suggestions, lead_draft: draft, provenance } = data;
  const hasAnySuggestion =
    Boolean(suggestions.ai_reply.trim()) ||
    suggestions.next_questions.length > 0 ||
    Boolean(suggestions.objection_handling.trim()) ||
    suggestions.product_recommendation.length > 0;

  return (
    <section
      aria-label="Sales Copilot"
      className="space-y-4 rounded-xl border border-indigo-200 bg-white p-5"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Sparkles className="h-4 w-4 text-indigo-600" />
          <h2 className="text-base font-semibold text-slate-900">Sales Copilot</h2>
          <Badge tone="brand">{provenance.tier}</Badge>
          <span className="text-xs text-slate-500">{provenance.model}</span>
        </div>
        {canCreateLead && !createdLead && (
          <Button
            variant="primary"
            onClick={() => {
              setLeadTitle(`Lead: ${draft.intent}`);
              setIdempotencyKey((prev) => prev || crypto.randomUUID());
              setConfirmOpen((v) => !v);
            }}
          >
            <PlusCircle className="mr-1.5 h-4 w-4" /> Create Lead
          </Button>
        )}
      </div>

      {createdLead && (
        <Alert variant="success" title="Lead created in CRM">
          <p>
            Lead <strong>{createdLead.title}</strong> ({createdLead.stage}) saved.{" "}
            <Link to="/crm" className="font-semibold underline">
              View in CRM
            </Link>
          </p>
        </Alert>
      )}

      {confirmOpen && canCreateLead && (
        <div className="space-y-3 rounded-lg border border-indigo-200 bg-indigo-50/50 p-4">
          <h3 className="text-sm font-semibold text-slate-900">
            Confirm Lead Creation (Explicit Approval Required)
          </h3>
          {leadError && (
            <Alert variant="error" title="Could not create lead">
              <p>{leadError}</p>
            </Alert>
          )}
          <div className="grid gap-3 md:grid-cols-2">
            <Input
              label="Lead title"
              value={leadTitle}
              onChange={(e) => setLeadTitle(e.target.value)}
              required
            />
            <div className="space-y-1">
              <label
                htmlFor="copilot-customer-select"
                className="block text-sm font-medium text-slate-700"
              >
                Existing Customer
              </label>
              <select
                id="copilot-customer-select"
                aria-label="Existing Customer"
                value={selectedCustomerId}
                onChange={(e) => setSelectedCustomerId(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
              >
                <option value="">Create new customer below...</option>
                {(customersQuery.data ?? []).map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.full_name}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {!selectedCustomerId && (
            <div className="grid gap-3 md:grid-cols-2">
              <Input
                label="New customer name"
                placeholder="Customer full name"
                value={quickCustName}
                onChange={(e) => setQuickCustName(e.target.value)}
              />
              <Input
                label="New customer email"
                type="email"
                placeholder="customer@example.com"
                value={quickCustEmail}
                onChange={(e) => setQuickCustEmail(e.target.value)}
              />
            </div>
          )}

          <p className="text-xs text-slate-600">
            Intent: {draft.intent}
            {draft.budget_detected ? ` · Budget detected: ${draft.budget_detected}` : ""} ·
            Idempotency Key: {idempotencyKey}
          </p>

          <div className="flex gap-2">
            <Button
              onClick={() => createLeadMutation.mutate()}
              disabled={createLeadMutation.isPending}
            >
              Confirm & Create Lead
            </Button>
            <Button variant="secondary" onClick={() => setConfirmOpen(false)}>
              Cancel
            </Button>
          </div>
        </div>
      )}

      {!hasAnySuggestion ? (
        <p className="text-sm text-slate-500">No grounded suggestion available.</p>
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="space-y-3">
            <div>
              <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-600">
                Suggested Next Questions
              </h3>
              <ul className="mt-1.5 list-disc space-y-1 pl-4 text-sm text-slate-800">
                {suggestions.next_questions.map((q, idx) => (
                  <li key={idx}>{q}</li>
                ))}
              </ul>
            </div>

            {suggestions.objection_handling && (
              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-600">
                  Objection Help
                </h3>
                <p className="mt-1 rounded-lg bg-slate-50 p-2.5 text-sm text-slate-800">
                  {suggestions.objection_handling}
                </p>
              </div>
            )}

            {suggestions.ai_reply && (
              <div>
                <div className="flex items-center justify-between">
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-600">
                    Reply Draft
                  </h3>
                  <Button
                    variant="ghost"
                    onClick={() => {
                      if (!navigator.clipboard?.writeText) return;
                      void navigator.clipboard
                        .writeText(suggestions.ai_reply)
                        .then(() => {
                          setCopiedReply(true);
                          if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
                          copyTimerRef.current = setTimeout(() => {
                            setCopiedReply(false);
                            copyTimerRef.current = null;
                          }, 1500);
                        })
                        .catch(() => {
                          setCopiedReply(false);
                        });
                    }}
                  >
                    {copiedReply ? (
                      <>
                        <Check className="mr-1 h-3.5 w-3.5" /> Copied
                      </>
                    ) : (
                      <>
                        <Copy className="mr-1 h-3.5 w-3.5" /> Copy Draft
                      </>
                    )}
                  </Button>
                </div>
                <p className="mt-1 rounded-lg border border-slate-200 bg-slate-50 p-2.5 text-sm text-slate-800">
                  {suggestions.ai_reply}
                </p>
              </div>
            )}
          </div>

          <div className="space-y-3">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-600">
              Recommended Products & Sources
            </h3>
            {suggestions.product_recommendation.length === 0 ? (
              <p className="text-sm text-slate-500">
                {suggestions.escalation_note || "No matching catalogue products."}
              </p>
            ) : (
              <div className="space-y-2">
                {suggestions.product_recommendation.map((prod) => (
                  <div
                    key={prod.product_id}
                    className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-sm"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-slate-900">{prod.name}</span>
                      {prod.verified_price ? (
                        <Badge tone="success">{prod.verified_price}</Badge>
                      ) : null}
                    </div>
                    <p className="mt-1 text-xs text-slate-600">{prod.reason}</p>
                    <div className="mt-2 flex flex-wrap gap-1">
                      {prod.sources.map((src) => (
                        <Badge key={src} tone="neutral">
                          {src}
                        </Badge>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
