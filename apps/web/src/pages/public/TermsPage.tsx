import { AlertTriangle, FileCheck2 } from "lucide-react";
import { Link } from "react-router-dom";
import { PublicLayout } from "./PublicLayout";

export function TermsPage() {
  return (
    <PublicLayout>
      <div className="mx-auto max-w-4xl space-y-8 px-4 py-12 sm:px-6 lg:px-8">
        <div className="space-y-3">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-indigo-200 bg-indigo-50 px-3 py-1 text-xs font-semibold text-indigo-800">
            <FileCheck2 className="h-3.5 w-3.5" aria-hidden="true" />
            CONVORA AI · Free Public Beta
          </span>
          <h1 className="text-3xl font-bold tracking-tight text-slate-900 sm:text-4xl">
            Terms of Service
          </h1>
          <p className="text-sm text-slate-600">
            Free Public Beta Terms · Last updated December 2026
          </p>
        </div>

        <aside
          aria-label="Legal review disclosure"
          className="rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950"
        >
          <div className="flex items-start gap-3">
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-700" aria-hidden="true" />
            <div>
              <p className="font-semibold">Pre-Commercial Engineering Terms</p>
              <p className="mt-1 leading-relaxed text-amber-900">
                CONVORA AI is provided &ldquo;as is&rdquo; for demonstration, portfolio evaluation,
                and controlled Free Public Beta use under the MIT open-source license. Review with
                qualified legal counsel before relying on these terms for paid commercial contracts.
              </p>
            </div>
          </div>
        </aside>

        <section className="space-y-3 rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
          <h2 className="text-lg font-semibold text-slate-900">1. Beta Scope &amp; Availability</h2>
          <p className="text-sm leading-relaxed text-slate-700">
            The hosted Free Public Beta runs on free-tier infrastructure (Cloudflare Pages, Render
            Free, Neon, and Groq Free quotas). Service availability is best-effort with zero uptime
            SLA guarantees. Services may cold-start after idle periods or temporarily throttle when
            upstream free-tier AI quotas are exhausted.
          </p>
        </section>

        <section className="space-y-3 rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
          <h2 className="text-lg font-semibold text-slate-900">
            2. Lawful Call Recording &amp; Customer Consent
          </h2>
          <p className="text-sm leading-relaxed text-slate-700">
            You are solely responsible for obtaining all legally required two-party or multi-party
            recording notices and consents before capturing live browser audio or uploading sales call
            recordings to CONVORA AI. Do not upload sensitive personal payment data, medical records,
            or unauthorized third-party private recordings.
          </p>
        </section>

        <section className="space-y-3 rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
          <h2 className="text-lg font-semibold text-slate-900">
            3. AI Limitations &amp; Human Review Requirement
          </h2>
          <p className="text-sm leading-relaxed text-slate-700">
            AI transcripts, intent summaries, Sales Copilot suggestions, and Assistant answers are
            decision-support drafts grounded in your catalog and uploaded documents. Model outputs
            can occasionally contain inaccuracies or fall back to deterministic rules when LLM
            quotas are unavailable. Human staff must review all suggested replies, pricing quotes,
            CRM leads, and support escalations before acting or contacting customers.
          </p>
        </section>

        <section className="space-y-3 rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
          <h2 className="text-lg font-semibold text-slate-900">
            4. Acceptable Use &amp; Account Email Verification
          </h2>
          <ul className="list-disc space-y-2 pl-5 text-sm leading-relaxed text-slate-700">
            <li>Do not attempt prompt injection, cross-tenant probing, or automated abuse.</li>
            <li>
              During the current Free Beta, outbound verification/reset emails use Resend&apos;s
              sandbox sender (<code>onboarding@resend.dev</code>), restricting delivery to permitted
              test recipient addresses. Evaluators without an invited email can explore the full UI
              workflow via the{" "}
              <Link to="/demo" className="font-semibold text-indigo-700 hover:underline">
                Synthetic Interactive Demo
              </Link>
              .
            </li>
          </ul>
        </section>

        <section className="space-y-3 rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
          <h2 className="text-lg font-semibold text-slate-900">5. Ownership &amp; Data Rights</h2>
          <p className="text-sm leading-relaxed text-slate-700">
            You retain rights to all business catalogs, knowledge documents, leads, and recordings
            you submit to your workspace. Software source code is licensed under the repository MIT
            License. See our{" "}
            <Link to="/privacy" className="font-semibold text-indigo-700 hover:underline">
              Privacy Policy
            </Link>{" "}
            for consent withdrawal and deletion behavior.
          </p>
        </section>
      </div>
    </PublicLayout>
  );
}
