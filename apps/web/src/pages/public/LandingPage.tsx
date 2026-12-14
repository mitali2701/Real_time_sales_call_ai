import {
  ArrowRight,
  AudioLines,
  BarChart3,
  Bot,
  Building2,
  CheckCircle2,
  ChevronDown,
  Database,
  FileSearch,
  Lock,
  Mic,
  ShieldCheck,
  Sparkles,
  Users,
} from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { useAuth } from "../../features/auth/auth-context";
import { usePageMetadata } from "../../lib/usePageMetadata";
import { PublicLayout } from "./PublicLayout";

type PreviewTab = "dashboard" | "intelligence" | "copilot" | "crm";

const FAQ_ITEMS: readonly { q: string; a: ReactNode }[] = [
  {
    q: "How can I try CONVORA AI without setting up an account first?",
    a: (
      <>
        Open our{" "}
        <Link to="/demo" className="font-semibold text-indigo-700 hover:underline">
          Interactive Product Demo
        </Link>
        . Visitors, evaluators, and prospective teams can explore call insights, Sales Copilot
        guidance, Assistant Q&amp;A, CRM pipelines, and analytics using realistic sample data — with
        no sign-in required and zero access to private customer workspaces.
      </>
    ),
  },
  {
    q: "How does CONVORA AI keep each organization's data separate and secure?",
    a: "Every workspace runs inside its own isolated organization boundary. Access is protected by role-based team permissions, secure sign-in sessions, optional two-factor verification, and activity history so your calls, documents, and customer records stay private to your company.",
  },
  {
    q: "How does CONVORA AI keep AI suggestions accurate and on-brand?",
    a: "The Sales Copilot and Assistant answer questions strictly from the product details and company documents you approve and upload. When a question isn't backed by your own material, the system avoids guessing and prepares a draft for human review.",
  },
  {
    q: "Does the AI ever reply to customers or update CRM deals automatically?",
    a: "No. Every suggested reply, follow-up lead, and support escalation remains a draft until a person on your team reviews and approves it.",
  },
  {
    q: "How do call recording consent and data deletion work?",
    a: "Live audio capture and file uploads remain locked until your team confirms customer consent. If consent is later withdrawn, saved audio recordings and transcripts can be deleted directly from the conversation view.",
  },
  {
    q: "What should I know about the Free Public Beta?",
    a: "The public beta runs on free starter hosting, so the app may take 30–50 seconds to wake up after periods of inactivity. AI requests follow shared usage limits (with automatic fallback summaries if busy), and signup verification emails currently reach approved beta test addresses while custom email domain setup is pending.",
  },
];

export function LandingPage() {
  const { isAuthenticated } = useAuth();
  const { hash } = useLocation();
  const [previewTab, setPreviewTab] = useState<PreviewTab>("dashboard");
  const [openFaq, setOpenFaq] = useState<number | null>(0);

  usePageMetadata({
    title: "CONVORA AI — Every Conversation. Smarter Decisions.",
    description:
      "CONVORA AI turns consented sales and support calls into structured transcripts, grounded reply guidance, CRM follow-ups, and clear team analytics.",
  });

  useEffect(() => {
    if (!hash) {
      return;
    }
    const target = document.getElementById(hash.slice(1));
    if (target && typeof target.scrollIntoView === "function") {
      const prefersReduced =
        typeof window !== "undefined" &&
        typeof window.matchMedia === "function" &&
        window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      target.scrollIntoView({ behavior: prefersReduced ? "auto" : "smooth" });
    }
  }, [hash]);

  return (
    <PublicLayout>
      {/* 1 & 2. Hero + Primary CTAs */}
      <section className="relative overflow-hidden border-b border-slate-200 bg-gradient-to-b from-white via-indigo-50/35 to-slate-50">
        <div className="mx-auto max-w-7xl px-4 py-14 sm:px-6 sm:py-20 lg:px-8">
          <div className="grid items-center gap-12 lg:grid-cols-12">
            <div className="space-y-6 lg:col-span-6">
              <div className="inline-flex flex-wrap items-center gap-2 rounded-full border border-indigo-200 bg-white px-3.5 py-1 text-xs font-semibold text-indigo-800 shadow-xs">
                <Sparkles className="h-3.5 w-3.5 text-indigo-600" aria-hidden="true" />
                <span>Free Public Beta · AI Conversation Intelligence</span>
              </div>

              <h1 className="text-4xl font-bold tracking-tight text-slate-900 sm:text-5xl">
                Every Conversation. <span className="text-indigo-700">Smarter Decisions.</span>
              </h1>

              <p className="max-w-xl text-base leading-relaxed text-slate-700 sm:text-lg">
                Turn consented sales and support calls into clear transcripts, grounded team reply
                guidance, CRM follow-ups, and measurable pipeline insights — with strict privacy
                controls for every organization.
              </p>

              <div className="flex flex-wrap items-center gap-3 pt-1">
                <Link
                  to="/demo"
                  className="inline-flex items-center gap-2 rounded-xl bg-indigo-600 px-5 py-3 text-sm font-semibold text-white shadow-sm transition hover:bg-indigo-700 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-600"
                >
                  Explore Interactive Demo
                  <ArrowRight className="h-4 w-4" aria-hidden="true" />
                </Link>
                {isAuthenticated ? (
                  <Link
                    to="/dashboard"
                    className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-5 py-3 text-sm font-semibold text-slate-900 shadow-xs transition hover:bg-slate-50"
                  >
                    Open Your Workspace
                  </Link>
                ) : (
                  <Link
                    to="/register"
                    className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-5 py-3 text-sm font-semibold text-slate-900 shadow-xs transition hover:bg-slate-50"
                  >
                    Get Started
                  </Link>
                )}
              </div>

              <div className="grid gap-3 pt-2 sm:grid-cols-3">
                {[
                  { label: "Workspace Privacy", value: "Per-Org Data Isolation" },
                  { label: "Speech & AI", value: "Transcription + Grounded Drafts" },
                  { label: "Human Control", value: "Team Approval Required" },
                ].map((item) => (
                  <div
                    key={item.label}
                    className="rounded-xl border border-slate-200 bg-white/90 px-3.5 py-2.5"
                  >
                    <p className="text-[11px] font-semibold tracking-wider text-slate-500 uppercase">
                      {item.label}
                    </p>
                    <p className="mt-0.5 text-xs font-semibold text-slate-900">{item.value}</p>
                  </div>
                ))}
              </div>
            </div>

            {/* 3. Interactive Product Preview */}
            <div className="lg:col-span-6">
              <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-md sm:p-5">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-3">
                  <div>
                    <p className="text-xs font-semibold text-slate-900">
                      CONVORA AI Workspace Preview
                    </p>
                    <p className="text-[11px] text-slate-500">
                      Illustrative sample view · No private customer records
                    </p>
                  </div>
                  <div
                    role="tablist"
                    aria-label="Product preview views"
                    className="flex flex-wrap gap-1"
                  >
                    {(
                      [
                        { id: "dashboard", label: "Dashboard" },
                        { id: "intelligence", label: "Analysis" },
                        { id: "copilot", label: "Copilot" },
                        { id: "crm", label: "CRM" },
                      ] as const
                    ).map((tab, idx, arr) => {
                      const selected = previewTab === tab.id;
                      return (
                        <button
                          key={tab.id}
                          id={`preview-tab-${tab.id}`}
                          role="tab"
                          type="button"
                          aria-selected={selected}
                          aria-controls={`preview-panel-${tab.id}`}
                          tabIndex={selected ? 0 : -1}
                          onClick={() => setPreviewTab(tab.id)}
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
                              setPreviewTab(nextTab.id);
                              document.getElementById(`preview-tab-${nextTab.id}`)?.focus();
                            }
                          }}
                          className={`rounded-lg px-2.5 py-1 text-xs font-medium transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-600 ${
                            selected
                              ? "bg-indigo-600 text-white"
                              : "bg-slate-100 text-slate-700 hover:bg-slate-200"
                          }`}
                        >
                          {tab.label}
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div
                  role="tabpanel"
                  id={`preview-panel-${previewTab}`}
                  aria-labelledby={`preview-tab-${previewTab}`}
                >
                  {previewTab === "dashboard" ? (
                  <div className="mt-4 space-y-4">
                    <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                      {[
                        { name: "Calls (Sample)", val: "18" },
                        { name: "Leads (Sample)", val: "11" },
                        { name: "Open Tasks", val: "6" },
                        { name: "Tickets", val: "2" },
                      ].map((stat) => (
                        <div key={stat.name} className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                          <p className="text-[11px] font-medium text-slate-600">{stat.name}</p>
                          <p className="mt-1 text-xl font-bold text-slate-900">{stat.val}</p>
                        </div>
                      ))}
                    </div>
                    <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                      <p className="text-xs font-semibold text-slate-800">
                        Pipeline Stage Distribution (Sample Data)
                      </p>
                      <div className="mt-3 space-y-2">
                        {[
                          { label: "New", pct: 27 },
                          { label: "Qualified", pct: 36 },
                          { label: "Proposal", pct: 18 },
                          { label: "Won", pct: 19 },
                        ].map((bar) => (
                          <div key={bar.label} className="flex items-center gap-3 text-xs">
                            <span className="w-16 text-slate-600">{bar.label}</span>
                            <svg
                              viewBox="0 0 100 6"
                              preserveAspectRatio="none"
                              aria-hidden="true"
                              className="h-2 flex-1 rounded-full bg-slate-200"
                            >
                              <rect x="0" y="0" width={bar.pct} height="6" rx="3" className="fill-indigo-600" />
                            </svg>
                            <span className="w-8 text-right font-semibold text-slate-800">
                              {bar.pct}%
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  </div>
                ) : null}

                {previewTab === "intelligence" ? (
                  <div className="mt-4 space-y-3 text-xs">
                    <div className="flex items-center justify-between rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-emerald-900">
                      <span className="font-semibold">Consent Recorded · Customer Affirmative</span>
                      <span>Sample Preview</span>
                    </div>
                    <div className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                      <p className="font-semibold text-slate-900">Detected Customer Intent</p>
                      <p className="mt-1 text-slate-700">
                        Comparing automatic hybrid SUV trims under USD 32,000 with extended battery
                        warranty confirmation.
                      </p>
                    </div>
                    <div className="rounded-xl border border-slate-200 p-3">
                      <p className="font-semibold text-slate-900">Role-Labeled Transcript Turn</p>
                      <p className="mt-1 text-slate-700">
                        <span className="font-semibold text-indigo-700">[Customer]</span> &ldquo;Is
                        the hybrid battery covered beyond 5 years?&rdquo;
                      </p>
                    </div>
                  </div>
                ) : null}

                {previewTab === "copilot" ? (
                  <div className="mt-4 space-y-3 text-xs">
                    <div className="rounded-xl border border-indigo-200 bg-indigo-50/70 p-3.5">
                      <p className="font-semibold text-indigo-950">
                        Grounded Copilot Suggestion (Draft Only)
                      </p>
                      <p className="mt-1 leading-relaxed text-indigo-900">
                        &ldquo;Cruiser Hybrid Touring carries 5-year powertrain coverage plus
                        optional 8-year CarePlus Battery Shield. Would Saturday 11:00 AM suit a test
                        drive?&rdquo;
                      </p>
                    </div>
                    <div className="flex items-center justify-between rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
                      <span className="text-slate-700">Human confirmation required before CRM save</span>
                      <Link to="/demo" className="font-semibold text-indigo-700 hover:underline">
                        Try in /demo
                      </Link>
                    </div>
                  </div>
                ) : null}

                {previewTab === "crm" ? (
                  <div className="mt-4 space-y-2.5 text-xs">
                    {[
                      { name: "Maya Patel (Sample)", stage: "qualified", score: 82 },
                      { name: "Arjun Nair (Sample)", stage: "proposal", score: 76 },
                      { name: "Elena Brooks (Sample)", stage: "negotiation", score: 88 },
                    ].map((row) => (
                      <div
                        key={row.name}
                        className="flex items-center justify-between rounded-lg border border-slate-200 bg-slate-50 px-3 py-2.5"
                      >
                        <div>
                          <p className="font-semibold text-slate-900">{row.name}</p>
                          <p className="text-slate-600">AI Copilot Source · Follow-up ready</p>
                        </div>
                        <span className="rounded-full bg-indigo-100 px-2.5 py-0.5 font-semibold text-indigo-800">
                          {row.stage} · {row.score}
                        </span>
                      </div>
                    ))}
                  </div>
                ) : null}
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* 4, 5, 6, 7. Platform Capabilities */}
      <section id="features" className="mx-auto max-w-7xl px-4 py-16 sm:px-6 lg:px-8">
        <div className="mx-auto max-w-2xl text-center">
          <p className="text-xs font-semibold tracking-wider text-indigo-700 uppercase">
            End-to-End Platform
          </p>
          <h2 className="mt-2 text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
            Four Integrated Pillars Built for Real Sales &amp; Support Teams
          </h2>
        </div>

        <div className="mt-10 grid gap-6 md:grid-cols-2">
          {/* 4. AI Conversation Intelligence */}
          <article className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
            <div className="inline-flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-50 text-indigo-700">
              <FileSearch className="h-5 w-5" aria-hidden="true" />
            </div>
            <h3 className="mt-4 text-lg font-semibold text-slate-900">
              AI Conversation Intelligence
            </h3>
            <p className="mt-2 text-sm leading-relaxed text-slate-600">
              Extract structured intent, buyer objections, sentiment, and concrete follow-up action
              items from every call. Assign or correct speaker roles (customer vs staff) and flag
              human handoff reviews when nuance matters.
            </p>
          </article>

          {/* 5. Sales Copilot Capabilities */}
          <article className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
            <div className="inline-flex h-10 w-10 items-center justify-center rounded-xl bg-emerald-50 text-emerald-700">
              <Bot className="h-5 w-5" aria-hidden="true" />
            </div>
            <h3 className="mt-4 text-lg font-semibold text-slate-900">
              Grounded Sales Copilot &amp; Assistant
            </h3>
            <p className="mt-2 text-sm leading-relaxed text-slate-600">
              Guidance stays grounded in your organization&apos;s verified product catalog and
              uploaded business documents (PDF, TXT, DOCX, CSV). Built-in safeguards route
              unsupported questions to human support drafts instead of guessing.
            </p>
          </article>

          {/* 6. CRM & Analytics Capabilities */}
          <article className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
            <div className="inline-flex h-10 w-10 items-center justify-center rounded-xl bg-amber-50 text-amber-700">
              <BarChart3 className="h-5 w-5" aria-hidden="true" />
            </div>
            <h3 className="mt-4 text-lg font-semibold text-slate-900">
              CRM Pipeline, Approvals &amp; Analytics
            </h3>
            <p className="mt-2 text-sm leading-relaxed text-slate-600">
              Turn conversation insights into CRM leads with explicit team confirmation, track
              follow-up tasks, use manager stage-change approvals, and export clean team performance
              reports.
            </p>
          </article>

          {/* 7. Speech-to-Text Capabilities */}
          <article className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
            <div className="inline-flex h-10 w-10 items-center justify-center rounded-xl bg-sky-50 text-sky-700">
              <AudioLines className="h-5 w-5" aria-hidden="true" />
            </div>
            <h3 className="mt-4 text-lg font-semibold text-slate-900">
              Consented Speech-to-Text Capture &amp; Upload
            </h3>
            <p className="mt-2 text-sm leading-relaxed text-slate-600">
              Capture live browser audio cleanly or upload WAV, MP3, M4A, and WebM recordings up to
              50 MB. Powered by automatic speech recognition with explicit customer consent required
              before recording or uploading begins.
            </p>
          </article>
        </div>
      </section>

      {/* 8. Multi-Industry Use Cases */}
      <section className="border-y border-slate-200 bg-white py-16">
        <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <div>
              <p className="text-xs font-semibold tracking-wider text-indigo-700 uppercase">
                Multi-Industry Ready
              </p>
              <h2 className="mt-2 text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
                Configurable Templates &amp; Custom Catalog Schemas
              </h2>
            </div>
            <Link to="/demo" className="text-sm font-semibold text-indigo-700 hover:underline">
              Inspect multi-industry samples in Demo
            </Link>
          </div>

          <div className="mt-8 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
            {[
              {
                icon: Building2,
                title: "Automotive Showrooms",
                desc: "Model-year, fuel type, transmission, and ex-showroom pricing attributes with test-drive lead capture.",
              },
              {
                icon: Users,
                title: "Software & Subscriptions",
                desc: "Plan comparisons, multi-branch seat renewals, security policy Q&A, and approval workflows.",
              },
              {
                icon: ShieldCheck,
                title: "Financial & Advisory",
                desc: "Strict policy grounding, audit logs with Request IDs, and mandatory human escalation on sensitive terms.",
              },
              {
                icon: Mic,
                title: "General Retail & Services",
                desc: "Flexible product catalogs, warranty FAQ grounding, customer follow-up tasks, and support ticketing.",
              },
            ].map((uc) => {
              const Icon = uc.icon;
              return (
                <div
                  key={uc.title}
                  className="rounded-xl border border-slate-200 bg-slate-50 p-5"
                >
                  <Icon className="h-5 w-5 text-indigo-600" aria-hidden="true" />
                  <h3 className="mt-3 text-base font-semibold text-slate-900">{uc.title}</h3>
                  <p className="mt-1.5 text-sm leading-relaxed text-slate-600">{uc.desc}</p>
                </div>
              );
            })}
          </div>
        </div>
      </section>

      {/* 9. How It Works */}
      <section id="how-it-works" className="mx-auto max-w-7xl px-4 py-16 sm:px-6 lg:px-8">
        <div className="mx-auto max-w-2xl text-center">
          <p className="text-xs font-semibold tracking-wider text-indigo-700 uppercase">
            How It Works
          </p>
          <h2 className="mt-2 text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
            From Onboarding to Actionable Pipeline in Four Clear Steps
          </h2>
        </div>

        <ol className="mt-10 grid gap-5 md:grid-cols-4">
          {[
            {
              step: "01",
              title: "Configure Workspace",
              body: "Complete the 7-step Onboarding Wizard: choose an industry template, add catalog products, and index policy PDF/TXT/DOCX/CSV documents.",
            },
            {
              step: "02",
              title: "Record with Consent",
              body: "Log explicit customer recording consent, then upload an audio file or record live browser audio chunks safely.",
            },
            {
              step: "03",
              title: "Analyze & Ground",
              body: "Review speaker-labeled transcripts, extracted objections, and Sales Copilot guidance backed only by your catalog and help docs.",
            },
            {
              step: "04",
              title: "Confirm & Measure",
              body: "Approve CRM lead drafts, track follow-up tasks, review team activity history, and export clear performance reports.",
            },
          ].map((item) => (
            <li
              key={item.step}
              className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs"
            >
              <span className="inline-flex rounded-lg bg-indigo-50 px-2.5 py-1 font-mono text-xs font-bold text-indigo-700">
                STEP {item.step}
              </span>
              <h3 className="mt-3 text-base font-semibold text-slate-900">{item.title}</h3>
              <p className="mt-1.5 text-sm leading-relaxed text-slate-600">{item.body}</p>
            </li>
          ))}
        </ol>
      </section>

      {/* 10. Security & Privacy */}
      <section id="security" className="border-y border-slate-200 bg-slate-900 py-16 text-white">
        <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
          <div className="grid gap-10 lg:grid-cols-12 lg:items-center">
            <div className="space-y-4 lg:col-span-5">
              <p className="text-xs font-semibold tracking-wider text-indigo-300 uppercase">
                Security &amp; Privacy
              </p>
              <h2 className="text-2xl font-bold tracking-tight sm:text-3xl">
                Built With Privacy &amp; Clear Controls First
              </h2>
              <p className="text-sm leading-relaxed text-slate-300">
                Every organization operates inside its own protected workspace with role-based
                access controls, consent-first recording workflows, and transparent privacy terms.
              </p>
              <div className="flex flex-wrap gap-3 pt-2">
                <Link
                  to="/privacy"
                  className="rounded-lg bg-white px-4 py-2 text-xs font-semibold text-slate-900 hover:bg-slate-100"
                >
                  Read Privacy Policy
                </Link>
                <Link
                  to="/terms"
                  className="rounded-lg border border-slate-600 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800"
                >
                  Read Terms of Service
                </Link>
              </div>
            </div>

            <div className="grid gap-4 sm:grid-cols-2 lg:col-span-7">
              {[
                {
                  icon: Database,
                  title: "Organization Data Isolation",
                  text: "Each organization's calls, documents, and leads remain strictly separated from every other workspace.",
                },
                {
                  icon: Lock,
                  title: "Protected Sign-In & Two-Factor Auth",
                  text: "Session cookies, role-based team permissions, and optional authenticator app verification protect account access.",
                },
                {
                  icon: ShieldCheck,
                  title: "Consent-Before-Audio Gate",
                  text: "Recording and uploads stay locked until customer consent is recorded; withdrawing consent removes stored audio and transcripts.",
                },
                {
                  icon: CheckCircle2,
                  title: "Workspace Activity History",
                  text: "Important workspace and security events are logged chronologically so managers can review changes anytime.",
                },
              ].map((card) => {
                const Icon = card.icon;
                return (
                  <div
                    key={card.title}
                    className="rounded-xl border border-slate-700 bg-slate-800/80 p-4"
                  >
                    <Icon className="h-5 w-5 text-indigo-300" aria-hidden="true" />
                    <h3 className="mt-2.5 text-sm font-semibold text-white">{card.title}</h3>
                    <p className="mt-1 text-xs leading-relaxed text-slate-300">{card.text}</p>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      </section>

      {/* 11. Free Beta Announcement */}
      <section className="mx-auto max-w-7xl px-4 py-16 sm:px-6 lg:px-8">
        <div className="rounded-2xl border border-indigo-200 bg-gradient-to-br from-indigo-50 via-white to-slate-50 p-8 shadow-xs">
          <div className="grid gap-6 lg:grid-cols-3 lg:items-center">
            <div className="space-y-2 lg:col-span-2">
              <span className="inline-flex rounded-full border border-indigo-200 bg-white px-3 py-0.5 text-xs font-semibold text-indigo-800">
                Free Public Beta
              </span>
              <h2 className="text-2xl font-bold text-slate-900">
                Try CONVORA AI Free During Public Beta
              </h2>
              <p className="text-sm leading-relaxed text-slate-700">
                Explore the interactive product demo immediately or create a free workspace. Because
                the public beta runs on free starter hosting, the app may take 30–50 seconds to
                wake up after idle periods, AI features respect shared usage limits, and signup
                verification emails are currently limited to pre-approved beta addresses while custom
                email domain setup is completed.
              </p>
            </div>
            <div className="flex flex-col gap-3">
              <Link
                to="/demo"
                className="inline-flex items-center justify-center gap-2 rounded-xl bg-indigo-600 px-5 py-3 text-sm font-semibold text-white hover:bg-indigo-700"
              >
                Explore Interactive Demo
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
              <Link
                to="/register"
                className="inline-flex items-center justify-center rounded-xl border border-slate-300 bg-white px-5 py-3 text-sm font-semibold text-slate-900 hover:bg-slate-50"
              >
                Create Beta Workspace
              </Link>
            </div>
          </div>
        </div>
      </section>

      {/* 12. FAQ */}
      <section id="faq" className="border-t border-slate-200 bg-white py-16">
        <div className="mx-auto max-w-4xl px-4 sm:px-6 lg:px-8">
          <h2 className="text-center text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl">
            Frequently Asked Questions
          </h2>
          <div className="mt-8 divide-y divide-slate-200 rounded-2xl border border-slate-200 bg-slate-50/50">
            {FAQ_ITEMS.map((item, idx) => {
              const isOpen = openFaq === idx;
              return (
                <div key={item.q} className="p-5">
                  <button
                    type="button"
                    aria-expanded={isOpen}
                    onClick={() => setOpenFaq(isOpen ? null : idx)}
                    className="flex w-full items-center justify-between gap-4 text-left text-sm font-semibold text-slate-900 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-indigo-600 rounded"
                  >
                    <span>{item.q}</span>
                    <ChevronDown
                      className={`h-4 w-4 shrink-0 text-slate-500 transition-transform ${
                        isOpen ? "rotate-180" : ""
                      }`}
                      aria-hidden="true"
                    />
                  </button>
                  {isOpen ? (
                    <p className="mt-2.5 text-sm leading-relaxed text-slate-600">{item.a}</p>
                  ) : null}
                </div>
              );
            })}
          </div>
        </div>
      </section>
    </PublicLayout>
  );
}
