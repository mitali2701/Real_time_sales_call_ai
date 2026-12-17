import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Copy, PlusCircle, Sparkles } from "lucide-react";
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
import { useToast } from "../../components/ui/toast-context";
import { useAuth } from "../../features/auth/auth-context";
import { describeProvenanceTier, isTransientTimeoutOrGatewayError } from "../../lib/aiErrors";
import { hasPermission } from "../../lib/permissions";

interface SalesCopilotPanelProps {
  conversationId: string;
  customerId?: string | null;
  hasContext?: boolean;
  retryDelayMs?: (attemptIndex: number) => number;
}

export function SalesCopilotPanel({
  conversationId,
  customerId,
  hasContext = true,
  retryDelayMs,
}: SalesCopilotPanelProps) {
  const { user } = useAuth();
  const toast = useToast();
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
  const retryInFlightRef = useRef(false);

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
    queryFn: ({ signal }) => getConversationSuggestions(conversationId, { signal }),
    enabled: Boolean(orgId && conversationId && hasContext),
    retry: (failureCount, error) => failureCount < 1 && isTransientTimeoutOrGatewayError(error),
    retryDelay: (attemptIndex) => {
      if (retryDelayMs) {
        return retryDelayMs(attemptIndex);
      }
      const base = Math.min(4_000, 1_200 * 2 ** attemptIndex);
      const jitter = Math.floor(Math.random() * 400);
      return base + jitter;
    },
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
        void queryClient.invalidateQueries({ queryKey: ["crm", orgId, "customers"] });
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
      toast.success("CRM Lead created", lead.title);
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
        className="rounded-2xl border border-[#d9c7ff] bg-[#f7f4fc] p-5 text-sm text-[#554c66]"
      >
        <div className="flex items-center gap-2.5 font-bold text-[#1c1726]">
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-[#6d28d9] text-white">
            <Sparkles className="h-4 w-4" />
          </span>
          <h2>Sales Copilot</h2>
        </div>
        <p className="mt-2 text-xs leading-relaxed text-[#554c66]">
          Record or upload consented audio to generate grounded Sales Copilot suggestions and lead
          drafts.
        </p>
      </section>
    );
  }

  if (suggestionsQuery.error) {
    return (
      <Alert
        title="Sales Copilot error"
        error={suggestionsQuery.error}
        retrying={suggestionsQuery.isFetching}
        onRetry={() => {
          if (suggestionsQuery.isFetching || retryInFlightRef.current) {
            return;
          }
          retryInFlightRef.current = true;
          void suggestionsQuery.refetch({ cancelRefetch: false }).finally(() => {
            retryInFlightRef.current = false;
          });
        }}
      />
    );
  }

  if (suggestionsQuery.isLoading) {
    return (
      <LoadingState
        label={
          suggestionsQuery.failureCount > 0
            ? "Backend waking or upstream AI delayed — retrying Sales Copilot..."
            : "Generating grounded Sales Copilot suggestions..."
        }
      />
    );
  }

  const data = suggestionsQuery.data;
  if (!data) {
    return null;
  }

  const { suggestions, lead_draft: draft, provenance } = data;
  const provenanceInfo = describeProvenanceTier(
    provenance.tier,
    provenance.model,
    provenance.provider,
  );
  const hasAnySuggestion =
    Boolean(suggestions.ai_reply.trim()) ||
    suggestions.next_questions.length > 0 ||
    Boolean(suggestions.objection_handling.trim()) ||
    suggestions.product_recommendation.length > 0;

  return (
    <section
      aria-label="Sales Copilot"
      className="space-y-5 rounded-2xl border border-[#d9c7ff] bg-[#fffdf9] p-5 shadow-xs sm:p-6"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#efe8dc] pb-4">
        <div className="flex flex-wrap items-center gap-2.5">
          <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#f4efff] text-[#6d28d9] ring-1 ring-[#d9c7ff]">
            <Sparkles className="h-4 w-4" aria-hidden="true" />
          </span>
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-base font-bold text-[#1c1726]">Sales Copilot</h2>
              <Badge tone={provenanceInfo.tone}>
                {provenanceInfo.label} · {provenance.tier}
              </Badge>
            </div>
            <p className="text-xs text-[#716784]">
              {provenance.provider ? `${provenance.provider} · ` : ""}Model: {provenance.model}
            </p>
          </div>
        </div>
        {canCreateLead && !createdLead && (
          <Button
            variant="teal"
            onClick={() => {
              setLeadTitle(`Lead: ${draft.intent}`);
              setIdempotencyKey((prev) => prev || crypto.randomUUID());
              setConfirmOpen((v) => !v);
            }}
          >
            <PlusCircle className="h-4 w-4" /> Create Lead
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
        <div className="space-y-4 rounded-2xl border border-[#d9c7ff] bg-[#f4efff]/60 p-4 sm:p-5">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-bold text-[#221933]">
              Confirm Lead Creation (Explicit Approval Required)
            </h3>
            <Badge tone="brand">Human Approval</Badge>
          </div>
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
            <div className="space-y-1.5">
              <label
                htmlFor="copilot-customer-select"
                className="block text-sm font-semibold text-[#221933]"
              >
                Existing Customer
              </label>
              <select
                id="copilot-customer-select"
                aria-label="Existing Customer"
                value={selectedCustomerId}
                onChange={(e) => setSelectedCustomerId(e.target.value)}
                className="w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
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

          <p className="text-xs text-[#554c66]">
            Intent: <strong>{draft.intent}</strong>
            {draft.budget_detected ? ` · Budget detected: ${draft.budget_detected}` : ""} ·
            Idempotency Key: <span className="break-all font-mono">{idempotencyKey}</span>
          </p>

          <div className="flex flex-wrap gap-2">
            <Button
              variant="primary"
              onClick={() => createLeadMutation.mutate()}
              disabled={createLeadMutation.isPending}
            >
              Confirm &amp; Create Lead
            </Button>
            <Button variant="secondary" onClick={() => setConfirmOpen(false)}>
              Cancel
            </Button>
          </div>
        </div>
      )}

      {!hasAnySuggestion ? (
        <p className="text-sm text-[#716784]">No grounded suggestion available.</p>
      ) : (
        <div className="grid gap-5 md:grid-cols-2">
          <div className="min-w-0 space-y-4">
            <div className="rounded-xl border border-[#efe8dc] bg-[#faf8f5] p-4">
              <h3 className="text-xs font-bold tracking-wider text-[#5b21b6] uppercase">
                Suggested Next Questions
              </h3>
              <ul className="mt-2 list-disc space-y-1.5 pl-4 text-sm leading-relaxed text-[#1c1726]">
                {suggestions.next_questions.map((q, idx) => (
                  <li key={idx}>{q}</li>
                ))}
              </ul>
            </div>

            {suggestions.objection_handling && (
              <div className="rounded-xl border border-[#f7dca2] bg-[#fef6e4]/65 p-4">
                <h3 className="text-xs font-bold tracking-wider text-[#b45309] uppercase">
                  Objection Help
                </h3>
                <p className="mt-1.5 text-sm leading-relaxed text-[#4a2604]">
                  {suggestions.objection_handling}
                </p>
              </div>
            )}

            {suggestions.ai_reply && (
              <div className="rounded-xl border border-[#d9c7ff] bg-[#f7f4fc] p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-xs font-bold tracking-wider text-[#5b21b6] uppercase">
                    Reply Draft
                  </h3>
                  <Button
                    variant="secondary"
                    className="px-2.5 py-1 text-xs"
                    onClick={() => {
                      if (!navigator.clipboard?.writeText) return;
                      void navigator.clipboard
                        .writeText(suggestions.ai_reply)
                        .then(() => {
                          setCopiedReply(true);
                          toast.info("Suggested reply copied");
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
                        <Check className="h-3.5 w-3.5 text-[#0f766e]" /> Copied
                      </>
                    ) : (
                      <>
                        <Copy className="h-3.5 w-3.5 text-[#6d28d9]" /> Copy Draft
                      </>
                    )}
                  </Button>
                </div>
                <p className="mt-2 text-sm leading-relaxed text-[#1c1726]">
                  {suggestions.ai_reply}
                </p>
              </div>
            )}
          </div>

          <div className="min-w-0 space-y-3">
            <h3 className="text-xs font-bold tracking-wider text-[#0f766e] uppercase">
              Recommended Products &amp; Sources
            </h3>
            {suggestions.product_recommendation.length === 0 ? (
              <div className="rounded-xl border border-dashed border-[#d4cab9] bg-[#faf8f5] p-4 text-sm text-[#554c66]">
                {suggestions.escalation_note || "No matching catalogue products."}
              </div>
            ) : (
              <div className="min-w-0 space-y-3">
                {suggestions.product_recommendation.map((prod) => (
                  <div
                    key={prod.product_id}
                    className="rounded-xl border border-[#b4ebd9] bg-[#e9fbf6]/45 p-4 text-sm"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="font-bold text-[#1c1726]">{prod.name}</span>
                      {prod.verified_price ? (
                        <Badge tone="teal">{prod.verified_price}</Badge>
                      ) : null}
                    </div>
                    <p className="mt-1.5 text-xs leading-relaxed text-[#3c344a]">{prod.reason}</p>
                    <div className="mt-2.5 flex flex-wrap gap-1.5">
                      {prod.sources.map((src) => (
                        <Badge key={src} tone="plum">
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
