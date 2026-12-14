import { AlertTriangle, Lock, ShieldCheck } from "lucide-react";
import { Link } from "react-router-dom";
import { PublicLayout } from "./PublicLayout";

export function PrivacyPage() {
  return (
    <PublicLayout>
      <div className="mx-auto max-w-4xl space-y-8 px-4 py-12 sm:px-6 lg:px-8">
        <div className="space-y-3">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-indigo-200 bg-indigo-50 px-3 py-1 text-xs font-semibold text-indigo-800">
            <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
            CONVORA AI · Free Public Beta Disclosures
          </span>
          <h1 className="text-3xl font-bold tracking-tight text-slate-900 sm:text-4xl">
            Privacy Policy &amp; Data Handling
          </h1>
          <p className="text-sm text-slate-600">
            Effective for the Free Public Beta release · Last updated December 2026
          </p>
        </div>

        <aside
          aria-label="Legal review disclosure"
          className="rounded-xl border border-amber-300 bg-amber-50 p-4 text-sm text-amber-950"
        >
          <div className="flex items-start gap-3">
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-700" aria-hidden="true" />
            <div>
              <p className="font-semibold">Engineering Draft — Legal Counsel Review Recommended</p>
              <p className="mt-1 leading-relaxed text-amber-900">
                This notice accurately describes CONVORA AI&apos;s technical controls, storage, and
                subprocessors during the Free Public Beta. Before using CONVORA AI for commercial
                production or regulated workloads, have qualified legal counsel review compliance
                obligations (such as GDPR, CCPA, or local call-recording laws) in your jurisdiction.
              </p>
            </div>
          </div>
        </aside>

        <section className="space-y-3 rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
          <h2 className="text-lg font-semibold text-slate-900">1. Information We Process</h2>
          <ul className="list-disc space-y-2 pl-5 text-sm leading-relaxed text-slate-700">
            <li>
              <strong>Account &amp; Workspace Data:</strong> Work email address, password hashes
              (Argon2), organization name, industry template selection, optional MFA TOTP settings,
              and role assignments.
            </li>
            <li>
              <strong>Customer-Submitted Knowledge &amp; CRM Data:</strong> Product catalogues,
              uploaded knowledge-base files (PDF, TXT, DOCX, CSV), customer contact records, CRM
              pipeline stages, tasks, and support tickets you explicitly enter.
            </li>
            <li>
              <strong>Conversation Audio &amp; Transcripts:</strong> Uploaded recordings or
              live-captured browser audio chunks, associated speech-to-text transcripts, speaker role
              labels, and structured conversation analyses.
            </li>
            <li>
              <strong>Security &amp; Audit Logs:</strong> Request correlation IDs, authentication
              outcomes, and append-only tenant audit actions (without logging secrets or passwords).
            </li>
          </ul>
        </section>

        <section className="space-y-3 rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
          <h2 className="text-lg font-semibold text-slate-900">
            2. Explicit Audio Consent, Withdrawal &amp; Deletion
          </h2>
          <p className="text-sm leading-relaxed text-slate-700">
            CONVORA AI enforces an application-level consent gate before browser recording or audio
            upload is enabled on any conversation. Each organization must choose a lawful basis and
            confirm customer consent prior to capture.
          </p>
          <p className="text-sm leading-relaxed text-slate-700">
            Authorized users can withdraw consent and trigger deletion directly from a conversation
            detail view, removing stored audio/transcript artifacts and logging the action to the
            organization&apos;s audit stream. Organization retention windows are configurable in the
            Onboarding Privacy step.
          </p>
        </section>

        <section className="space-y-3 rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
          <h2 className="text-lg font-semibold text-slate-900">
            3. AI Processing &amp; Infrastructure Subprocessors
          </h2>
          <p className="text-sm leading-relaxed text-slate-700">
            Depending on active environment configuration, the Free Public Beta connects to the
            following infrastructure providers:
          </p>
          <ul className="list-disc space-y-2 pl-5 text-sm leading-relaxed text-slate-700">
            <li>
              <strong>Neon PostgreSQL 16 (+ pgvector):</strong> Multi-tenant database storage
              isolated via Row-Level Security (<code>FORCE ROW LEVEL SECURITY</code> and restricted{" "}
              <code>NOBYPASSRLS</code> application role).
            </li>
            <li>
              <strong>Cloudflare Pages &amp; Functions:</strong> Serves frontend static assets with
              strict Content Security Policy headers and proxies <code>/api</code> requests.
            </li>
            <li>
              <strong>Render:</strong> Hosts the FastAPI backend service. Free-tier instances sleep
              when idle and may take 30–50 seconds to wake on first request.
            </li>
            <li>
              <strong>Groq Cloud (Free Tier) &amp; Deterministic Fallback:</strong> Used for speech
              transcription (Whisper) and grounded text reasoning when configured and within
              free-tier quotas; falls back safely to deterministic rule logic or human escalation
              notices if quota/rate limits are reached.
            </li>
            <li>
              <strong>Resend (Free Sandbox Sender):</strong> Currently configured with{" "}
              <code>onboarding@resend.dev</code> in sandbox testing mode. External email delivery to
              unverified arbitrary addresses is restricted during Free Beta until a custom verified
              domain is configured.
            </li>
          </ul>
        </section>

        <section className="space-y-3 rounded-2xl border border-slate-200 bg-white p-6 shadow-xs">
          <h2 className="flex items-center gap-2 text-lg font-semibold text-slate-900">
            <Lock className="h-5 w-5 text-indigo-600" aria-hidden="true" />
            4. Security Controls &amp; Honest Scope
          </h2>
          <p className="text-sm leading-relaxed text-slate-700">
            CONVORA AI implements HttpOnly server-bound session cookies, double-submit CSRF tokens,
            Origin checks, role-based access control (RBAC), TOTP multi-factor authentication,
            XSS-safe React rendering, and PostgreSQL RLS. CONVORA AI does <strong>not</strong> claim
            SOC 2, ISO 27001, or HIPAA certification during this Free Public Beta.
          </p>
        </section>

        <section
          id="beta-support"
          className="space-y-3 rounded-2xl border border-slate-200 bg-white p-6 shadow-xs"
        >
          <h2 className="text-lg font-semibold text-slate-900">5. Beta Support &amp; Contact</h2>
          <p className="text-sm leading-relaxed text-slate-700">
            Because this Free Public Beta does not yet operate a paid support desk or custom verified
            domain inbox, recruiters and evaluators can inspect the product immediately using the{" "}
            <Link to="/demo" className="font-semibold text-indigo-700 hover:underline">
              read-only Synthetic Demo
            </Link>{" "}
            without creating an account. Bug reports and feedback can be submitted via the{" "}
            <code>mitali2701/Real_time_sales_call_ai</code> project issue tracker.
          </p>
        </section>
      </div>
    </PublicLayout>
  );
}
