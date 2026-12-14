import { useMutation } from "@tanstack/react-query";
import { AlertTriangle, Bot, CheckCircle2, Send, ShieldAlert } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { askAssistant, createTicket } from "../../api/endpoints";
import type { AssistantAskOut, KnowledgeKind, SupportTicketOut } from "../../api/types";
import { Alert } from "../../components/ui/Alert";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { EmptyState } from "../../components/ui/LoadingState";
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
      <div>
        <h1 className="flex items-center gap-2 text-2xl font-bold text-slate-900">
          <Bot className="h-6 w-6 text-indigo-600" />
          AI Customer Assistant Console
        </h1>
        <p className="mt-1 text-sm text-slate-600">
          Test grounded Q&amp;A against your organization&apos;s knowledge base and verified product
          catalogue. No outbound message is sent without human confirmation.
        </p>
      </div>

      {bannerError ? <Alert variant="error" error={bannerError} /> : null}

      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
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
          <div className="space-y-1">
            <label htmlFor="assistant-question" className="block text-sm font-medium text-slate-700">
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
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none"
            />
          </div>

          <div className="flex flex-wrap items-end justify-between gap-3">
            <div className="space-y-1">
              <label htmlFor="assistant-kind" className="block text-xs font-medium text-slate-600">
                Document scope
              </label>
              <select
                id="assistant-kind"
                value={kindFilter}
                onChange={(e) => setKindFilter(e.target.value as "" | KnowledgeKind)}
                className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800"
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
              <Send className="mr-1.5 h-4 w-4" />
              Ask Assistant
            </Button>
          </div>
        </form>
      </section>

      {turns.length === 0 ? (
        <EmptyState
          title="No assistant queries yet"
          description="Submit a customer question above to inspect citations, relevance gating, and escalation drafts."
          action={
            <div className="flex flex-wrap justify-center gap-2">
              {STARTER_QUESTIONS.map((sample) => (
                <button
                  key={sample}
                  type="button"
                  onClick={() => setQuestion(sample)}
                  className="rounded-full border border-indigo-200 bg-indigo-50 px-3 py-1 text-xs font-medium text-indigo-800 hover:bg-indigo-100"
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
            );
            return (
              <article
                key={turn.id}
                className="space-y-3 rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-2">
                  <p className="text-sm font-semibold text-slate-900">Q: {turn.question}</p>
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone={turn.response.refused ? "warning" : "success"}>
                      {turn.response.refused ? "Refused / Escalate" : "Grounded"}
                    </Badge>
                    <Badge tone={provenanceInfo.tone}>
                      {provenanceInfo.label} · {turn.response.provenance.tier} (
                      {Math.round(turn.response.confidence * 100)}%)
                    </Badge>
                    {turn.response.injection_flagged ? (
                      <Badge tone="warning">
                        <ShieldAlert className="mr-1 inline h-3 w-3" />
                        Injection Guard Active
                      </Badge>
                    ) : null}
                  </div>
                </div>

              <div className="rounded-lg bg-slate-50 p-3 text-sm whitespace-pre-wrap text-slate-800">
                {turn.response.text}
              </div>

              {turn.response.sources.length > 0 ? (
                <div className="space-y-2">
                  <p className="text-xs font-semibold tracking-wider text-slate-500 uppercase">
                    Verified Sources ({turn.response.sources.length})
                  </p>
                  <div className="grid gap-2 sm:grid-cols-2">
                    {turn.response.sources.map((src) => (
                      <div
                        key={src.id}
                        className="rounded-lg border border-slate-200 bg-white p-3 text-xs"
                      >
                        <div className="flex items-center justify-between gap-2 font-medium text-slate-900">
                          <span>{src.title}</span>
                          <Badge tone="brand">{src.source_type}</Badge>
                        </div>
                        {src.section ? (
                          <p className="mt-0.5 text-[11px] text-slate-500">Section: {src.section}</p>
                        ) : null}
                        <p className="mt-1 text-slate-700">{src.snippet}</p>
                      </div>
                    ))}
                  </div>
                </div>
              ) : null}

              <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
                <span className="text-xs text-slate-500">
                  Draft-only response — human confirmation required before contacting customer.
                </span>

                {turn.escalatedTicket ? (
                  <div className="flex items-center gap-2 text-xs font-medium text-emerald-700">
                    <CheckCircle2 className="h-4 w-4" />
                    <span>Draft ticket created ({turn.escalatedTicket.status})</span>
                    <Link to="/tickets" className="text-indigo-600 underline">
                      Review in Support Queue
                    </Link>
                  </div>
                ) : canCreateTicket ? (
                  <Button
                    variant={turn.response.escalation_recommended ? "primary" : "secondary"}
                    isLoading={escalatingTurnId === turn.id && escalateMutation.isPending}
                    onClick={() => escalateMutation.mutate(turn)}
                  >
                    <AlertTriangle className="mr-1.5 h-4 w-4" />
                    Escalate to Ticket Draft
                  </Button>
                ) : null}
              </div>
              <p className="text-[11px] text-slate-600">{provenanceInfo.description}</p>
            </article>
            );
          })}
        </div>
      )}
    </div>
  );
}
