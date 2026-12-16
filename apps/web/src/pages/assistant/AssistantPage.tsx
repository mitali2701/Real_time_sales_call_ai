import { useMutation } from "@tanstack/react-query";
import { AlertTriangle, Bot, CheckCircle2, Send, ShieldAlert, Sparkles } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { askAssistant, createTicket } from "../../api/endpoints";
import type { AssistantAskOut, KnowledgeKind, SupportTicketOut } from "../../api/types";
import { Alert } from "../../components/ui/Alert";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { EmptyState } from "../../components/ui/LoadingState";
import { PageHeader } from "../../components/ui/PageHeader";
import { useToast } from "../../components/ui/toast-context";
import { useAuth } from "../../features/auth/auth-context";
import { describeProvenanceTier } from "../../lib/aiErrors";
import { hasPermission } from "../../lib/permissions";

const STARTER_QUESTIONS = [
  "What warranty or return coverage applies to our products?",
  "What is our standard onboarding timeline?",
  "How should pricing exceptions be handled?",
] as const;

interface ConversationTurn {
  id: string;
  question: string;
  response: AssistantAskOut;
  escalatedTicket?: SupportTicketOut;
}

export function AssistantPage() {
  const { user } = useAuth();
  const toast = useToast();
  const orgId = user?.active_org_id ?? null;
  const canCreateTicket = hasPermission(user?.role, "support:write");

  const [question, setQuestion] = useState("");
  const [kindFilter, setKindFilter] = useState<"" | KnowledgeKind>("");
  const [turns, setTurns] = useState<ConversationTurn[]>([]);
  const [bannerError, setBannerError] = useState<unknown>(null);
  const [escalatingTurnId, setEscalatingTurnId] = useState<string | null>(null);

  const [prevOrgId, setPrevOrgId] = useState(orgId);
  if (prevOrgId !== orgId) {
    setPrevOrgId(orgId);
    setQuestion("");
    setKindFilter("");
    setTurns([]);
    setBannerError(null);
    setEscalatingTurnId(null);
  }

  const askMutation = useMutation({
    mutationFn: (qText: string) =>
      askAssistant({
        question: qText,
        kind: kindFilter || undefined,
      }),
    onSuccess: (response, qText) => {
      setBannerError(null);
      setQuestion("");
      setTurns((prev) => [
        {
          id: `${Date.now()}-${prev.length}`,
          question: qText,
          response,
        },
        ...prev,
      ]);
    },
    onError: (err) => {
      setBannerError(err);
    },
  });

  const escalateMutation = useMutation({
    mutationFn: async (turn: ConversationTurn) => {
      setEscalatingTurnId(turn.id);
      return createTicket({
        subject: turn.response.escalation_draft.subject,
        description: turn.response.escalation_draft.description,
        priority: turn.response.escalation_draft.priority,
        escalation_reason: turn.response.escalation_draft.escalation_reason,
        source: "assistant",
        conversation_id: turn.response.escalation_draft.conversation_id,
      });
    },
    onSuccess: (ticket, turn) => {
      setBannerError(null);
      setEscalatingTurnId(null);
      toast.success("Escalation ticket draft created", `Status: ${ticket.status}`);
      setTurns((prev) =>
        prev.map((t) => (t.id === turn.id ? { ...t, escalatedTicket: ticket } : t)),
      );
    },
    onError: (err) => {
      setEscalatingTurnId(null);
      setBannerError(err);
    },
  });

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Grounded AI Workspace"
        title="AI Customer Assistant Console"
        subtitle="Test grounded Q&A against your organization's knowledge base and verified product catalogue. No outbound message is sent without human confirmation."
        icon={Bot}
        tone="violet"
        breadcrumbs={[{ label: "Workspace", to: "/dashboard" }, { label: "AI Assistant" }]}
      />

      {bannerError ? <Alert variant="error" error={bannerError} /> : null}

      <section className="rounded-2xl border border-[#d9c7ff] bg-[#fffdf9] p-5 shadow-xs sm:p-6">
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            const cleaned = question.trim();
            if (cleaned.length >= 2) {
              askMutation.mutate(cleaned);
            }
          }}
        >
          <div className="space-y-1.5">
            <label htmlFor="assistant-question" className="block text-sm font-semibold text-[#221933]">
              Customer question
            </label>
            <textarea
              id="assistant-question"
              rows={3}
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="Ask about policies, pricing, warranty terms, or product features..."
              minLength={2}
              maxLength={1500}
              required
              className="w-full rounded-xl border border-[#d4cab9] bg-[#faf8f5] px-3.5 py-2.5 text-sm text-[#1c1726] placeholder:text-[#716784] focus:border-[#6d28d9] focus:bg-[#fffdf9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
            />
          </div>

          <div className="flex flex-wrap items-end justify-between gap-3">
            <div className="space-y-1.5">
              <label htmlFor="assistant-kind" className="block text-xs font-semibold text-[#554c66]">
                Document scope
              </label>
              <select
                id="assistant-kind"
                value={kindFilter}
                onChange={(e) => setKindFilter(e.target.value as "" | KnowledgeKind)}
                className="rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2 text-sm font-medium text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
              >
                <option value="">All knowledge &amp; catalogue</option>
                <option value="faq">FAQs</option>
                <option value="policy">Policies</option>
                <option value="catalog">Catalogue Docs</option>
                <option value="manual">Manuals</option>
              </select>
            </div>

            <Button
              type="submit"
              isLoading={askMutation.isPending}
              disabled={question.trim().length < 2}
            >
              <Send className="h-4 w-4" />
              Ask Assistant
            </Button>
          </div>
        </form>
      </section>

      {turns.length === 0 ? (
        <EmptyState
          icon={Sparkles}
          title="No assistant queries yet"
          description="Submit a customer question above to inspect citations, relevance gating, and escalation drafts."
          action={
            <div className="flex flex-wrap justify-center gap-2">
              {STARTER_QUESTIONS.map((sample) => (
                <button
                  key={sample}
                  type="button"
                  onClick={() => setQuestion(sample)}
                  className="rounded-full border border-[#d9c7ff] bg-[#f4efff] px-3.5 py-1.5 text-xs font-semibold text-[#5b21b6] shadow-2xs transition hover:border-[#6d28d9] hover:bg-[#e7dcff]"
                >
                  {sample}
                </button>
              ))}
            </div>
          }
        />
      ) : (
        <div className="space-y-4">
          {turns.map((turn) => {
            const provenanceInfo = describeProvenanceTier(
              turn.response.provenance.tier,
              turn.response.provenance.model,
              turn.response.provenance.provider,
            );
            return (
              <article
                key={turn.id}
                className={`space-y-4 rounded-2xl border bg-[#fffdf9] p-5 shadow-xs sm:p-6 ${
                  turn.response.refused ? "border-[#f7dca2]" : "border-[#e5ded1]"
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#efe8dc] pb-3">
                  <div className="flex min-w-0 items-start gap-2.5">
                    <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-[#221933] text-xs font-bold text-white">
                      Q
                    </span>
                    <p className="text-sm font-bold text-[#1c1726]">{turn.question}</p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone={turn.response.refused ? "warning" : "teal"}>
                      {turn.response.refused ? "Refused / Escalate" : "Grounded"}
                    </Badge>
                    <Badge tone={provenanceInfo.tone}>
                      {provenanceInfo.label} · {turn.response.provenance.tier} (
                      {Math.round(turn.response.confidence * 100)}%)
                    </Badge>
                    {turn.response.injection_flagged ? (
                      <Badge tone="coral">
                        <ShieldAlert className="h-3 w-3" />
                        Injection Guard Active
                      </Badge>
                    ) : null}
                  </div>
                </div>

                <div className="flex items-start gap-3">
                  <span
                    className={`mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl ${
                      turn.response.refused
                        ? "bg-[#fef6e4] text-[#b45309] ring-1 ring-[#f7dca2]"
                        : "bg-[#f4efff] text-[#6d28d9] ring-1 ring-[#d9c7ff]"
                    }`}
                    aria-hidden="true"
                  >
                    <Bot className="h-4 w-4" />
                  </span>
                  <div
                    className={`min-w-0 flex-1 rounded-2xl border p-4 text-sm leading-relaxed whitespace-pre-wrap ${
                      turn.response.refused
                        ? "border-[#f7dca2] bg-[#fef6e4]/60 text-[#4a2604]"
                        : "border-[#e7dcff] bg-[#f7f4fc] text-[#1c1726]"
                    }`}
                  >
                    {turn.response.text}
                  </div>
                </div>

                {turn.response.sources.length > 0 ? (
                  <div className="space-y-2.5">
                    <p className="text-[11px] font-bold tracking-wider text-[#716784] uppercase">
                      Verified Sources ({turn.response.sources.length})
                    </p>
                    <div className="grid gap-2.5 sm:grid-cols-2">
                      {turn.response.sources.map((src) => (
                        <div
                          key={src.id}
                          className="rounded-xl border border-[#b4ebd9] bg-[#e9fbf6]/45 p-3.5 text-xs"
                        >
                          <div className="flex items-center justify-between gap-2 font-semibold text-[#1c1726]">
                            <span className="truncate">{src.title}</span>
                            <Badge tone="teal">{src.source_type}</Badge>
                          </div>
                          {src.section ? (
                            <p className="mt-1 text-[11px] font-medium text-[#0f766e]">
                              Section: {src.section}
                            </p>
                          ) : null}
                          <p className="mt-1.5 leading-relaxed text-[#3c344a]">{src.snippet}</p>
                        </div>
                      ))}
                    </div>
                  </div>
                ) : null}

                <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#efe8dc] pt-3">
                  <span className="text-xs text-[#554c66]">
                    Draft-only response — human confirmation required before contacting customer.
                  </span>

                  {turn.escalatedTicket ? (
                    <div className="flex items-center gap-2 text-xs font-semibold text-[#0f766e]">
                      <CheckCircle2 className="h-4 w-4" />
                      <span>Draft ticket created ({turn.escalatedTicket.status})</span>
                      <Link to="/tickets" className="text-[#6d28d9] underline">
                        Review in Support Queue
                      </Link>
                    </div>
                  ) : canCreateTicket ? (
                    <Button
                      variant={turn.response.escalation_recommended ? "primary" : "secondary"}
                      isLoading={escalatingTurnId === turn.id && escalateMutation.isPending}
                      onClick={() => escalateMutation.mutate(turn)}
                    >
                      <AlertTriangle className="h-4 w-4" />
                      Escalate to Ticket Draft
                    </Button>
                  ) : null}
                </div>
                <p className="text-[11px] text-[#716784]">{provenanceInfo.description}</p>
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}
