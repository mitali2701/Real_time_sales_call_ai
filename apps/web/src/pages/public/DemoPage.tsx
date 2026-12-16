import {
  AlertTriangle,
  ArrowRight,
  BarChart3,
  Bot,
  Check,
  CheckCircle2,
  Copy,
  FileText,
  Info,
  Mic,
  ShieldCheck,
  Sparkles,
  Users,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Badge } from "../../components/ui/Badge";
import { usePageMetadata } from "../../lib/usePageMetadata";
import { PublicLayout } from "./PublicLayout";
import {
  SYNTHETIC_ASSISTANT_PRESETS,
  SYNTHETIC_CONVERSATIONS,
  SYNTHETIC_KB_DOCS,
  SYNTHETIC_LEADS,
  SYNTHETIC_OVERVIEW_KPIS,
} from "./syntheticDemoData";

type DemoTab = "overview" | "conversation" | "copilot" | "assistant" | "crm";

export function DemoPage() {
  usePageMetadata({
    title: "Interactive Product Demo — CONVORA AI",
    description:
      "Explore CONVORA AI workflows—call transcripts, recording consent controls, Sales Copilot, grounded AI Assistant, and CRM leads—using read-only sample data.",
  });

  const [activeTab, setActiveTab] = useState<DemoTab>("overview");
  const [selectedConvId, setSelectedConvId] = useState(SYNTHETIC_CONVERSATIONS[0].id);
  const [speakerFilter, setSpeakerFilter] = useState<"all" | "customer" | "staff">("all");
  const [consentPreviewOn, setConsentPreviewOn] = useState(true);
  const [copiedReply, setCopiedReply] = useState(false);
  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current) {
        clearTimeout(copyTimerRef.current);
      }
    };
  }, []);
  const [leadPreviewConfirmed, setLeadPreviewConfirmed] = useState(false);
  const [stageFilter, setStageFilter] = useState<string>("all");
  const [assistantInput, setAssistantInput] = useState("");
  const [assistantHint, setAssistantHint] = useState<string | null>(null);
  const [assistantTurns, setAssistantTurns] = useState(
    SYNTHETIC_ASSISTANT_PRESETS.slice(0, 2).map((q) => ({
      id: q.id,
      prompt: q.prompt,
      answer: q.answer,
      sourceTitle: q.sourceTitle,
      sourceType: q.sourceType,
      confidence: q.confidence,
      refused: q.refused,
    })),
  );

  const activeConv =
    SYNTHETIC_CONVERSATIONS.find((c) => c.id === selectedConvId) ?? SYNTHETIC_CONVERSATIONS[0];
  const filteredTranscript = activeConv.transcript.filter((t) =>
    speakerFilter === "all" ? true : t.speakerRole === speakerFilter,
  );
  const filteredLeads = SYNTHETIC_LEADS.filter((lead) =>
    stageFilter === "all" ? true : lead.stage === stageFilter,
  );

  function handlePresetAsk(preset: (typeof SYNTHETIC_ASSISTANT_PRESETS)[number]) {
    setAssistantTurns((prev) => [
      {
        id: `${preset.id}-${prev.length}`,
        prompt: preset.prompt,
        answer: preset.answer,
        sourceTitle: preset.sourceTitle,
        sourceType: preset.sourceType,
        confidence: preset.confidence,
        refused: preset.refused,
      },
      ...prev,
    ]);
  }

  function handleCustomDemoAsk(e: React.FormEvent) {
    e.preventDefault();
    const cleaned = assistantInput.trim();
    if (cleaned.length < 2) {
      setAssistantHint("Enter at least 2 characters to search the sample knowledge base.");
      return;
    }
    setAssistantHint(null);
    const lower = cleaned.toLowerCase();
    const match = SYNTHETIC_KB_DOCS.find((doc) =>
      doc.keywords.some((kw) => lower.includes(kw)),
    );
    setAssistantTurns((prev) => [
      match
        ? {
            id: `custom-${prev.length}`,
            prompt: cleaned,
            answer: `Sample preview match: ${match.snippet}`,
            sourceTitle: match.title,
            sourceType: match.kind,
            confidence: 0.88,
            refused: false,
          }
        : {
            id: `custom-${prev.length}`,
            prompt: cleaned,
            answer:
              "No verified match found in the two sample documents. In a live workspace, CONVORA AI declines ungrounded answers and prepares a draft for human review.",
            sourceTitle: "No matching sample document",
            sourceType: "policy",
            confidence: 0.18,
            refused: true,
          },
      ...prev,
    ]);
    setAssistantInput("");
  }

  return (
    <PublicLayout>
      <div className="mx-auto max-w-7xl space-y-6 px-4 py-8 sm:px-6 lg:px-8">
        <aside
          aria-label="Read-only product demo notice"
          className="rounded-2xl border border-[#d9c7ff] bg-[#f4efff] p-4 text-sm text-[#2e1065] shadow-2xs"
        >
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-start gap-3">
              <Info className="mt-0.5 h-5 w-5 shrink-0 text-[#6d28d9]" aria-hidden="true" />
              <div>
                <p className="font-bold">
                  Interactive Product Demo · Read-Only Sample Data
                </p>
                <p className="mt-0.5 text-xs leading-relaxed text-[#4e465c]">
                  No sign-in required. Explore all workflows using realistic sample data for
                  visitors, evaluators, and prospective teams. Actions here never access private
                  workspaces or change saved records.
                </p>
              </div>
            </div>
            <Link
              to="/register"
              className="inline-flex items-center gap-1.5 rounded-xl bg-[#6d28d9] px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-[#5b21b6]"
            >
              Create Free Workspace
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          </div>
        </aside>

        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-2xl font-bold tracking-tight text-[#1c1726] sm:text-3xl">
                Interactive Product Preview
              </h1>
              <Badge tone="brand">Sample Mode</Badge>
            </div>
            <p className="mt-1 text-sm text-[#554c66]">
              Explore CONVORA AI workflows safely across Dashboard, Conversation Intelligence,
              Grounded Copilot, Assistant Q&amp;A, and CRM Pipeline.
            </p>
          </div>
          <Link
            to="/login"
            className="text-sm font-bold text-[#6d28d9] hover:underline"
          >
            Already have a beta workspace? Sign in
          </Link>
        </div>

        <div
          role="tablist"
          aria-label="Demo workspace modules"
          className="flex flex-wrap gap-2 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-2 shadow-2xs"
        >
          {[
            { id: "overview", label: "Dashboard Overview", icon: BarChart3 },
            { id: "conversation", label: "Call Analysis & Consent", icon: Mic },
            { id: "copilot", label: "Sales Copilot", icon: Sparkles },
            { id: "assistant", label: "AI Assistant", icon: Bot },
            { id: "crm", label: "CRM & Knowledge", icon: Users },
          ].map((tab, idx, arr) => {
            const Icon = tab.icon;
            const selected = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                id={`demo-tab-${tab.id}`}
                role="tab"
                type="button"
                aria-selected={selected}
                aria-controls={`demo-panel-${tab.id}`}
                tabIndex={selected ? 0 : -1}
                onClick={() => setActiveTab(tab.id as DemoTab)}
                onKeyDown={(evt) => {
                  let nextIdx: number | null = null;
                  if (evt.key === "ArrowRight") nextIdx = (idx + 1) % arr.length;
                  else if (evt.key === "ArrowLeft")
                    nextIdx = (idx - 1 + arr.length) % arr.length;
                  else if (evt.key === "Home") nextIdx = 0;
                  else if (evt.key === "End") nextIdx = arr.length - 1;
                  if (nextIdx !== null) {
                    evt.preventDefault();
                    const nextTab = arr[nextIdx];
                    setActiveTab(nextTab.id as DemoTab);
                    document.getElementById(`demo-tab-${nextTab.id}`)?.focus();
                  }
                }}
                className={`inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-sm font-semibold transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#6d28d9] ${
                  selected
                    ? "bg-[#221933] text-white shadow-xs"
                    : "text-[#4e465c] hover:bg-[#f3efe8]"
                }`}
              >
                <Icon className="h-4 w-4" aria-hidden="true" />
                {tab.label}
              </button>
            );
          })}
        </div>

        {activeTab === "overview" ? (
          <section
            id="demo-panel-overview"
            role="tabpanel"
            aria-labelledby="demo-tab-overview"
            className="space-y-6"
          >
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              {[
                { label: "Sample Conversations", value: SYNTHETIC_OVERVIEW_KPIS.conversationsCount, hint: "Consented + analyzed" },
                { label: "Sample CRM Leads", value: SYNTHETIC_OVERVIEW_KPIS.leadsCount, hint: "Human-confirmed drafts" },
                { label: "Open Follow-up Tasks", value: SYNTHETIC_OVERVIEW_KPIS.openTasksCount, hint: "Scheduled callbacks" },
                { label: "Support Escalations", value: SYNTHETIC_OVERVIEW_KPIS.ticketsCount, hint: "Low-confidence handoffs" },
              ].map((kpi) => (
                <div
                  key={kpi.label}
                  className="rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-5 shadow-2xs"
                >
                  <div className="flex items-center justify-between gap-2">
                    <p className="text-xs font-bold tracking-wider text-[#554c66] uppercase">
                      {kpi.label}
                    </p>
                    <Badge tone="muted">Sample</Badge>
                  </div>
                  <p className="mt-2 text-3xl font-bold text-[#1c1726] tabular-nums">{kpi.value}</p>
                  <p className="mt-1 text-xs text-[#554c66]">{kpi.hint}</p>
                </div>
              ))}
            </div>

            <div className="grid gap-6 lg:grid-cols-2">
              <div className="min-w-0 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs">
                <div className="flex items-center justify-between gap-2">
                  <h2 className="text-base font-bold text-[#1c1726]">
                    Sample Pipeline Breakdown
                  </h2>
                  <Badge tone="brand">Sample Funnel</Badge>
                </div>
                <ul className="mt-5 space-y-3">
                  {SYNTHETIC_OVERVIEW_KPIS.leadsByStage.map((row) => (
                    <li key={row.key} className="space-y-1">
                      <div className="flex items-center justify-between text-xs font-medium text-[#4e465c]">
                        <span>{row.stage}</span>
                        <span className="font-semibold text-[#1c1726] tabular-nums">
                          {row.count} leads ({row.sharePct}%)
                        </span>
                      </div>
                      <svg
                        viewBox="0 0 100 8"
                        preserveAspectRatio="none"
                        aria-hidden="true"
                        className="h-2.5 w-full overflow-hidden rounded-full bg-[#efe8dc]"
                      >
                        <rect
                          x="0"
                          y="0"
                          width={row.sharePct}
                          height="8"
                          rx="4"
                          className="fill-[#6d28d9]"
                        />
                      </svg>
                    </li>
                  ))}
                </ul>
              </div>

              <div className="min-w-0 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs">
                <div className="flex items-center justify-between gap-2">
                  <h2 className="text-base font-bold text-[#1c1726]">
                    Weekly Call Activity (Sample)
                  </h2>
                  <Badge tone="teal">Preview Only</Badge>
                </div>
                <div className="mt-5 grid grid-cols-4 items-end gap-4 pt-4">
                  {SYNTHETIC_OVERVIEW_KPIS.dailyCalls.map((day) => (
                    <div key={day.day} className="flex flex-col items-center gap-2">
                      <span className="text-xs font-bold text-[#1c1726] tabular-nums">{day.count}</span>
                      <div className="flex h-28 w-full items-end justify-center rounded-xl bg-[#faf8f5] p-2">
                        <svg viewBox="0 0 40 100" className="h-full w-10" aria-hidden="true">
                          <rect
                            x="4"
                            y={100 - Math.round((day.count / 6) * 90)}
                            width="32"
                            height={Math.round((day.count / 6) * 90)}
                            rx="6"
                            className="fill-[#0d9488]"
                          />
                        </svg>
                      </div>
                      <span className="text-xs font-medium text-[#554c66]">{day.day}</span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </section>
        ) : null}

        {activeTab === "conversation" ? (
          <section
            id="demo-panel-conversation"
            role="tabpanel"
            aria-labelledby="demo-tab-conversation"
            className="space-y-5"
          >
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-4 shadow-2xs">
              <div className="flex flex-wrap gap-2">
                {SYNTHETIC_CONVERSATIONS.map((conv) => (
                  <button
                    key={conv.id}
                    type="button"
                    aria-pressed={selectedConvId === conv.id}
                    onClick={() => {
                      setSelectedConvId(conv.id);
                      setLeadPreviewConfirmed(false);
                    }}
                    className={`rounded-xl border px-3 py-2 text-left text-xs font-medium transition ${
                      selectedConvId === conv.id
                        ? "border-[#6d28d9] bg-[#f4efff] text-[#5b21b6]"
                        : "border-[#e5ded1] bg-[#faf8f5] text-[#3c344a] hover:bg-[#f3efe8]"
                    }`}
                  >
                    <span className="block font-semibold">{conv.customerLabel}</span>
                    <span className="block text-[11px] text-[#554c66]">{conv.industryLabel}</span>
                  </button>
                ))}
              </div>

              <button
                type="button"
                aria-pressed={consentPreviewOn}
                onClick={() => setConsentPreviewOn((v) => !v)}
                className="inline-flex items-center gap-2 rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3 py-2 text-xs font-semibold text-[#1c1726] shadow-2xs transition hover:bg-[#f3efe8]"
              >
                <ShieldCheck
                  className={`h-4 w-4 ${consentPreviewOn ? "text-[#0f766e]" : "text-[#d97706]"}`}
                  aria-hidden="true"
                />
                {consentPreviewOn
                  ? "Consent Gate: Active (Click to preview locked)"
                  : "Consent Gate: Locked (Click to restore)"}
              </button>
            </div>

            {!consentPreviewOn ? (
              <div className="rounded-xl border border-amber-300 bg-amber-50 p-6 text-sm text-amber-950">
                <p className="font-semibold">Audio Capture &amp; Upload Locked Until Consent Recorded</p>
                <p className="mt-1 text-xs leading-relaxed">
                  In the real application, microphone recording and file upload stay disabled until
                  a staff member logs lawful consent basis. Withdrawing consent removes stored audio
                  and transcript turns.
                </p>
              </div>
            ) : (
              <div className="grid gap-6 lg:grid-cols-5">
                <div className="min-w-0 space-y-4 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-5 shadow-2xs lg:col-span-3">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#efe8dc] pb-3">
                    <div>
                      <h2 className="text-base font-bold text-[#1c1726]">{activeConv.title}</h2>
                      <p className="text-xs text-[#554c66]">
                        Duration {activeConv.durationLabel} · {activeConv.consentBasis}
                      </p>
                    </div>
                    <div className="flex gap-1.5">
                      {(["all", "customer", "staff"] as const).map((role) => (
                        <button
                          key={role}
                          type="button"
                          aria-pressed={speakerFilter === role}
                          onClick={() => setSpeakerFilter(role)}
                          className={`rounded-lg px-2.5 py-1 text-xs font-semibold capitalize transition ${
                            speakerFilter === role
                              ? "bg-[#221933] text-white"
                              : "border border-[#e5ded1] bg-[#faf8f5] text-[#3c344a] hover:bg-[#f3efe8]"
                          }`}
                        >
                          {role}
                        </button>
                      ))}
                    </div>
                  </div>

                  <div className="space-y-3">
                    {filteredTranscript.map((turn) => (
                      <div
                        key={turn.id}
                        className={`rounded-xl border p-3.5 ${
                          turn.speakerRole === "customer"
                            ? "border-[#b4ebd9] bg-[#e9fbf6]/55"
                            : "border-[#e5ded1] bg-[#faf8f5]"
                        }`}
                      >
                        <div className="flex items-center justify-between text-xs">
                          <Badge tone={turn.speakerRole === "customer" ? "teal" : "plum"}>
                            {turn.speakerRole === "customer" ? "Customer" : "Sales Staff"}
                          </Badge>
                          <span className="font-mono text-[#554c66] tabular-nums">{turn.timestamp}</span>
                        </div>
                        <p className="mt-1.5 text-sm leading-relaxed text-[#1c1726]">{turn.text}</p>
                      </div>
                    ))}
                  </div>
                </div>

                <div className="min-w-0 space-y-4 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-5 shadow-2xs lg:col-span-2">
                  <div className="flex items-center justify-between gap-2">
                    <h2 className="text-base font-bold text-[#1c1726]">AI Call Analysis</h2>
                    <Badge tone="teal">{activeConv.sentiment}</Badge>
                  </div>
                  <p className="text-[11px] font-semibold text-[#5b21b6]">
                    {activeConv.modelProvenance}
                  </p>
                  <div className="rounded-xl border border-[#e5ded1] bg-[#faf8f5] p-3 text-xs text-[#1c1726]">
                    <p className="font-bold text-[#221933]">Detected Intent</p>
                    <p className="mt-1">{activeConv.intent}</p>
                  </div>
                  <div className="text-xs text-[#4e465c]">
                    <p className="font-bold text-[#1c1726]">Summary</p>
                    <p className="mt-1 leading-relaxed">{activeConv.summary}</p>
                  </div>
                  <div className="text-xs text-[#4e465c]">
                    <p className="font-bold text-[#1c1726]">Objections Detected</p>
                    <ul className="mt-1 list-disc space-y-1 pl-4">
                      {activeConv.objections.map((obj) => (
                        <li key={obj}>{obj}</li>
                      ))}
                    </ul>
                  </div>
                  <div className="text-xs text-[#4e465c]">
                    <p className="font-bold text-[#1c1726]">Suggested Next Steps</p>
                    <ul className="mt-1 list-disc space-y-1 pl-4">
                      {activeConv.actionItems.map((item) => (
                        <li key={item}>{item}</li>
                      ))}
                    </ul>
                  </div>
                </div>
              </div>
            )}
          </section>
        ) : null}

        {activeTab === "copilot" ? (
          <section
            id="demo-panel-copilot"
            role="tabpanel"
            aria-labelledby="demo-tab-copilot"
            className="space-y-4 rounded-2xl border border-[#d9c7ff] bg-[#fffdf9] p-6 shadow-2xs"
          >
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <Sparkles className="h-5 w-5 text-[#6d28d9]" aria-hidden="true" />
                <h2 className="text-lg font-bold text-[#1c1726]">
                  Sales Copilot Draft ({activeConv.customerLabel})
                </h2>
                <Badge tone="brand">Grounded Sample</Badge>
              </div>
              <button
                type="button"
                onClick={() => {
                  if (!navigator.clipboard?.writeText) {
                    return;
                  }
                  void navigator.clipboard
                    .writeText(activeConv.copilot.aiReply)
                    .then(() => {
                      setCopiedReply(true);
                      if (copyTimerRef.current) {
                        clearTimeout(copyTimerRef.current);
                      }
                      copyTimerRef.current = setTimeout(() => setCopiedReply(false), 1800);
                    })
                    .catch(() => {
                      setCopiedReply(false);
                    });
                }}
                className="inline-flex items-center gap-1.5 rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3 py-1.5 text-xs font-semibold text-[#1c1726] transition hover:bg-[#f3efe8]"
              >
                {copiedReply ? (
                  <>
                    <Check className="h-3.5 w-3.5 text-[#0f766e]" aria-hidden="true" />
                    Copied Draft
                  </>
                ) : (
                  <>
                    <Copy className="h-3.5 w-3.5 text-[#6d28d9]" aria-hidden="true" />
                    Copy Suggested Reply
                  </>
                )}
              </button>
            </div>

            <div className="rounded-xl border border-[#d9c7ff] bg-[#f7f4fc] p-4">
              <p className="text-xs font-bold tracking-wider text-[#5b21b6] uppercase">
                Draft Reply (Requires Human Review)
              </p>
              <p className="mt-1.5 text-sm leading-relaxed text-[#1c1726]">
                {activeConv.copilot.aiReply}
              </p>
            </div>

            <div className="grid gap-4 md:grid-cols-2">
              <div className="rounded-xl border border-[#f7dca2] bg-[#fef6e4]/65 p-4">
                <p className="text-xs font-bold tracking-wider text-[#b45309] uppercase">
                  Objection Handling Guidance
                </p>
                <p className="mt-1.5 text-sm text-[#4a2604]">
                  {activeConv.copilot.objectionHandling}
                </p>
              </div>
              <div className="rounded-xl border border-[#e5ded1] bg-[#faf8f5] p-4">
                <p className="text-xs font-bold tracking-wider text-[#0f766e] uppercase">
                  Next Discovery Questions
                </p>
                <ul className="mt-1.5 list-disc space-y-1 pl-4 text-sm text-[#1c1726]">
                  {activeConv.copilot.nextQuestions.map((q) => (
                    <li key={q}>{q}</li>
                  ))}
                </ul>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#e5ded1] bg-[#faf8f5] p-4">
              <div className="text-sm">
                <p className="font-bold text-[#1c1726]">Lead Draft Preview</p>
                <p className="text-xs text-[#554c66]">
                  {activeConv.copilot.leadTitle} · Suggested Stage:{" "}
                  <span className="font-semibold text-[#1c1726]">{activeConv.copilot.suggestedStage}</span>
                </p>
              </div>
              {leadPreviewConfirmed ? (
                <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#0f766e]">
                  <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
                  Sample confirmation shown (no real CRM record created)
                </span>
              ) : (
                <button
                  type="button"
                  onClick={() => setLeadPreviewConfirmed(true)}
                  className="rounded-xl bg-[#6d28d9] px-4 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-[#5b21b6]"
                >
                  Preview Lead Confirmation
                </button>
              )}
            </div>
          </section>
        ) : null}

        {activeTab === "assistant" ? (
          <section
            id="demo-panel-assistant"
            role="tabpanel"
            aria-labelledby="demo-tab-assistant"
            className="space-y-4"
          >
            <div className="rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-5 shadow-2xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-base font-bold text-[#1c1726]">
                  Grounded Knowledge Assistant (Interactive Sample Preview)
                </h2>
                <Badge tone="muted">Preview Mode</Badge>
              </div>
              <p className="mt-1 text-xs text-[#554c66]">
                Try preset questions or search terms like &ldquo;warranty&rdquo; or &ldquo;consent&rdquo;
                against the 2 sample documents. Unmatched requests show how the Assistant avoids guessing.
              </p>

              <div className="mt-3 flex flex-wrap gap-2">
                {SYNTHETIC_ASSISTANT_PRESETS.map((preset) => (
                  <button
                    key={preset.id}
                    type="button"
                    onClick={() => handlePresetAsk(preset)}
                    className="rounded-full border border-[#d9c7ff] bg-[#f4efff] px-3 py-1 text-xs font-semibold text-[#5b21b6] transition hover:bg-[#ebe1ff]"
                  >
                    {preset.prompt}
                  </button>
                ))}
              </div>

              <form onSubmit={handleCustomDemoAsk} className="mt-4 flex flex-col gap-2 sm:flex-row">
                <label htmlFor="demo-assistant-input" className="sr-only">
                  Try a sample question
                </label>
                <input
                  id="demo-assistant-input"
                  type="text"
                  value={assistantInput}
                  onChange={(e) => {
                    setAssistantInput(e.target.value);
                    if (assistantHint) setAssistantHint(null);
                  }}
                  placeholder="Try a sample question (e.g. battery warranty or custom discount)..."
                  className="flex-1 rounded-xl border border-[#d4cab9] bg-[#faf8f5] px-3.5 py-2 text-sm text-[#1c1726] placeholder:text-[#716784] focus:border-[#6d28d9] focus:bg-[#fffdf9] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#6d28d9]"
                />
                <button
                  type="submit"
                  className="rounded-xl bg-[#6d28d9] px-4 py-2 text-sm font-semibold text-white shadow-xs transition hover:bg-[#5b21b6]"
                >
                  Run Sample Query
                </button>
              </form>
              {assistantHint ? (
                <p role="alert" className="mt-2 text-xs font-medium text-[#b42318]">
                  {assistantHint}
                </p>
              ) : null}
            </div>

            <div className="space-y-3">
              {assistantTurns.map((turn) => (
                <article
                  key={turn.id}
                  className="space-y-2 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-4 shadow-2xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-sm font-bold text-[#1c1726]">Q: {turn.prompt}</p>
                    <div className="flex items-center gap-2">
                      <Badge tone={turn.refused ? "warning" : "teal"}>
                        {turn.refused ? "Refused / Escalate" : "Grounded"}
                      </Badge>
                      <Badge tone="neutral">
                        Sample ({Math.round(turn.confidence * 100)}%)
                      </Badge>
                    </div>
                  </div>
                  <p className="rounded-xl border border-[#efe8dc] bg-[#faf8f5] p-3 text-sm text-[#1c1726]">{turn.answer}</p>
                  <p className="flex items-center gap-1.5 text-xs text-[#554c66]">
                    {turn.refused ? (
                      <AlertTriangle className="h-3.5 w-3.5 text-[#b45309]" aria-hidden="true" />
                    ) : (
                      <FileText className="h-3.5 w-3.5 text-[#6d28d9]" aria-hidden="true" />
                    )}
                    Source check: {turn.sourceTitle} ({turn.sourceType})
                  </p>
                </article>
              ))}
            </div>
          </section>
        ) : null}

        {activeTab === "crm" ? (
          <section
            id="demo-panel-crm"
            role="tabpanel"
            aria-labelledby="demo-tab-crm"
            className="grid gap-6 lg:grid-cols-3"
          >
            <div className="min-w-0 space-y-4 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-5 shadow-2xs lg:col-span-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-base font-bold text-[#1c1726]">
                  Sample CRM Leads Pipeline
                </h2>
                <div className="flex flex-wrap gap-1.5">
                  {["all", "new", "qualified", "proposal", "negotiation", "won"].map((stage) => (
                    <button
                      key={stage}
                      type="button"
                      aria-pressed={stageFilter === stage}
                      onClick={() => setStageFilter(stage)}
                      className={`rounded-lg px-2.5 py-1 text-xs font-semibold capitalize transition ${
                        stageFilter === stage
                          ? "bg-[#6d28d9] text-white"
                          : "border border-[#e5ded1] bg-[#faf8f5] text-[#3c344a] hover:bg-[#f3efe8]"
                      }`}
                    >
                      {stage}
                    </button>
                  ))}
                </div>
              </div>

              <div className="divide-y divide-[#efe8dc]">
                {filteredLeads.map((lead) => (
                  <div
                    key={lead.id}
                    className="flex flex-wrap items-center justify-between gap-3 py-3"
                  >
                    <div className="min-w-0">
                      <p className="text-sm font-bold text-[#1c1726]">
                        {lead.customerName} · Score {lead.score}
                      </p>
                      <p className="text-xs text-[#554c66]">{lead.dealTitle}</p>
                      <p className="mt-0.5 text-xs text-[#554c66]">Next: {lead.nextTask}</p>
                    </div>
                    <div className="flex items-center gap-2">
                      <Badge tone="brand">{lead.stage}</Badge>
                      <Badge tone="muted">{lead.source}</Badge>
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div className="min-w-0 space-y-3 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-5 shadow-2xs">
              <h2 className="text-base font-bold text-[#1c1726]">Sample Knowledge Base</h2>
              <p className="text-xs text-[#554c66]">
                Only approved company documents and product catalogs guide AI suggestions.
              </p>
              <div className="space-y-3 pt-1">
                {SYNTHETIC_KB_DOCS.map((doc) => (
                  <div key={doc.id} className="rounded-xl border border-[#e5ded1] bg-[#faf8f5] p-3">
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-xs font-bold text-[#1c1726]">{doc.title}</p>
                      <Badge tone="neutral">{doc.kind}</Badge>
                    </div>
                    <p className="mt-1.5 text-xs leading-relaxed text-[#4e465c]">{doc.snippet}</p>
                  </div>
                ))}
              </div>
            </div>
          </section>
        ) : null}
      </div>
    </PublicLayout>
  );
}
