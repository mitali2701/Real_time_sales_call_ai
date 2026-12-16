import { AlertTriangle, Lock, ShieldCheck } from "lucide-react";
import { useEffect } from "react";
import { Link, useLocation } from "react-router-dom";
import { usePageMetadata } from "../../lib/usePageMetadata";
import { PublicLayout } from "./PublicLayout";

export function PrivacyPage() {
  const { hash } = useLocation();

  usePageMetadata({
    title: "Privacy Policy & Data Handling — CONVORA AI",
    description:
      "Learn how CONVORA AI protects workspace data, enforces recording consent and deletion, and works with cloud infrastructure during the Free Public Beta.",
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
      <div className="mx-auto max-w-4xl space-y-8 px-4 py-12 sm:px-6 lg:px-8">
        <div className="space-y-3">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-[#d9c7ff] bg-[#f4efff] px-3 py-1 text-xs font-semibold text-[#5b21b6]">
            <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
            CONVORA AI · Free Public Beta
          </span>
          <h1 className="text-3xl font-bold tracking-tight text-[#1c1726] sm:text-4xl">
            Privacy Policy &amp; Data Handling
          </h1>
          <p className="text-sm text-[#554c66]">
            Effective for the Free Public Beta release · Last updated December 2026
          </p>
        </div>

        <aside
          aria-label="Legal review disclosure"
          className="rounded-2xl border border-[#f7dca2] bg-[#fef6e4] p-4 text-sm text-[#663607]"
        >
          <div className="flex items-start gap-3">
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-[#b45309]" aria-hidden="true" />
            <div>
              <p className="font-bold text-[#92400e]">Beta Transparency Notice — Legal Counsel Review Recommended</p>
              <p className="mt-1 leading-relaxed text-[#78350f]">
                This summary clearly describes how CONVORA AI handles workspace data during the Free
                Public Beta. Before adopting the platform for commercial production or regulated
                industries, consult qualified legal counsel regarding privacy and call-recording laws
                applicable to your region.
              </p>
            </div>
          </div>
        </aside>

        <section className="space-y-3 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs">
          <h2 className="text-lg font-bold text-[#1c1726]">1. Information We Process</h2>
          <ul className="list-disc space-y-2 pl-5 text-sm leading-relaxed text-[#4e465c]">
            <li>
              <strong>Account &amp; Workspace Details:</strong> Work email address, securely hashed
              credentials, organization name, industry settings, optional two-factor authentication
              preferences, and team role assignments.
            </li>
            <li>
              <strong>Business Catalog &amp; CRM Information:</strong> Product descriptions,
              uploaded reference files (PDF, TXT, DOCX, CSV), customer contact records, lead stages,
              follow-up tasks, and support tickets created by your team.
            </li>
            <li>
              <strong>Conversation Audio &amp; Transcripts:</strong> Uploaded audio recordings or
              live browser recordings, resulting transcripts, speaker role labels, and AI summaries.
            </li>
            <li>
              <strong>Activity &amp; Security History:</strong> Sign-in outcomes and important
              workspace events stored without exposing passwords or private secrets.
            </li>
          </ul>
        </section>

        <section className="space-y-3 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs">
          <h2 className="text-lg font-bold text-[#1c1726]">
            2. Recording Consent, Withdrawal &amp; Deletion
          </h2>
          <p className="text-sm leading-relaxed text-[#4e465c]">
            CONVORA AI locks audio recording and audio file uploads until your team selects a valid
            consent basis and confirms customer recording consent.
          </p>
          <p className="text-sm leading-relaxed text-[#4e465c]">
            Authorized team members can withdraw consent and trigger deletion directly from a
            conversation page, removing stored audio and transcript records while logging the action
            in organization history. Retention preferences can also be configured during onboarding.
          </p>
        </section>

        <section className="space-y-3 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs">
          <h2 className="text-lg font-bold text-[#1c1726]">
            3. Cloud Services, AI Processing &amp; Beta Limits
          </h2>
          <p className="text-sm leading-relaxed text-[#4e465c]">
            During the Free Public Beta, CONVORA AI works with trusted cloud service providers for
            web delivery, backend hosting, organization-isolated database storage, optional AI
            processing, and test verification emails:
          </p>
          <ul className="list-disc space-y-2 pl-5 text-sm leading-relaxed text-[#4e465c]">
            <li>
              <strong>Web Hosting &amp; Traffic Routing (Cloudflare):</strong> Serves the web
              application and securely routes workspace API requests to the backend service.
            </li>
            <li>
              <strong>Application Hosting (Render):</strong> Runs the CONVORA AI backend on
              free-tier cloud hosting. Services sleep after inactivity and may take 30–50 seconds to
              wake up on first load.
            </li>
            <li>
              <strong>Organization-Isolated Database Storage (Neon):</strong> Stores each
              company&apos;s conversations, reference documents, and customer leads inside
              dedicated organization boundaries.
            </li>
            <li>
              <strong>AI &amp; Speech Processing (Gemini / Optional Cloud Providers):</strong>{" "}
              When cloud AI inference is enabled, draft replies and call analysis are processed via
              configured providers (such as Google Gemini Developer API free-tier models or an
              optional private/tunneled Ollama host). Under Google&apos;s published Gemini API Free
              Tier terms, prompts and outputs submitted on the Free Tier may be used by Google to
              improve its products (including possible human review), so{" "}
              <strong>do not submit confidential, regulated, or sensitive personal customer data</strong>{" "}
              while evaluating the Free Public Beta. Speech transcription runs in placeholder{" "}
              <code>stub</code> mode on starter hosting unless an external OpenAI-compatible HTTPS
              Whisper endpoint (such as Groq Whisper free tier, subject to its data-retention and
              Zero Data Retention settings) is explicitly enabled. When all live AI providers are
              unavailable or quota-limited, CONVORA AI returns an honest unavailable notice rather
              than fabricating synthetic AI answers.
            </li>
            <li>
              <strong>Beta Verification Emails (Resend):</strong> Dispatches outbound signup and
              account recovery emails in sandbox test mode (via <code>onboarding@resend.dev</code>),
              which restricts delivery to approved beta test addresses until a custom verified domain
              is configured (whether using Resend or optional free-tier Brevo HTTPS delivery).
            </li>
          </ul>
        </section>

        <section className="space-y-3 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs">
          <h2 className="flex items-center gap-2 text-lg font-bold text-[#1c1726]">
            <Lock className="h-5 w-5 text-[#6d28d9]" aria-hidden="true" />
            4. Security Controls &amp; Honest Scope
          </h2>
          <p className="text-sm leading-relaxed text-[#4e465c]">
            CONVORA AI uses protected sign-in sessions, organization-level access permissions, role
            controls, optional two-factor authentication, and per-organization data isolation.
            CONVORA AI does <strong>not</strong> claim SOC 2, ISO 27001, or HIPAA certification during
            this Free Public Beta.
          </p>
        </section>

        <section
          id="beta-support"
          className="space-y-3 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs"
        >
          <h2 className="text-lg font-bold text-[#1c1726]">5. Beta Support &amp; Contact</h2>
          <p className="text-sm leading-relaxed text-[#4e465c]">
            Because the Free Public Beta does not yet operate a dedicated support desk or custom
            verified domain inbox, visitors, evaluators, and prospective teams can explore features
            immediately through the{" "}
            <Link to="/demo" className="font-semibold text-[#6d28d9] hover:text-[#5b21b6] hover:underline">
              Interactive Product Demo
            </Link>{" "}
            without creating an account. Feedback and issue reports can be logged through the
            project repository tracker.
          </p>
        </section>
      </div>
    </PublicLayout>
  );
}
