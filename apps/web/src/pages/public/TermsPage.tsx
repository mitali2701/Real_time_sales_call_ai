import { AlertTriangle, FileCheck2 } from "lucide-react";
import { Link } from "react-router-dom";
import { usePageMetadata } from "../../lib/usePageMetadata";
import { PublicLayout } from "./PublicLayout";

export function TermsPage() {
  usePageMetadata({
    title: "Terms of Service — CONVORA AI",
    description:
      "Read the Free Public Beta Terms of Service for CONVORA AI, including recording consent obligations, AI review limits, and beta email restrictions.",
  });
  return (
    <PublicLayout>
      <div className="mx-auto max-w-4xl space-y-8 px-4 py-12 sm:px-6 lg:px-8">
        <div className="space-y-3">
          <span className="inline-flex items-center gap-1.5 rounded-full border border-[#d9c7ff] bg-[#f4efff] px-3 py-1 text-xs font-semibold text-[#5b21b6]">
            <FileCheck2 className="h-3.5 w-3.5" aria-hidden="true" />
            CONVORA AI · Free Public Beta
          </span>
          <h1 className="text-3xl font-bold tracking-tight text-[#1c1726] sm:text-4xl">
            Terms of Service
          </h1>
          <p className="text-sm text-[#554c66]">
            Free Public Beta Terms · Last updated December 2026
          </p>
        </div>

        <aside
          aria-label="Legal review disclosure"
          className="rounded-2xl border border-[#f7dca2] bg-[#fef6e4] p-4 text-sm text-[#663607]"
        >
          <div className="flex items-start gap-3">
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-[#b45309]" aria-hidden="true" />
            <div>
              <p className="font-bold text-[#92400e]">Beta Service Terms — Legal Review Recommended</p>
              <p className="mt-1 leading-relaxed text-[#78350f]">
                CONVORA AI is provided &ldquo;as is&rdquo; for product evaluation and Free Public
                Beta exploration. Consult qualified legal counsel before relying on these terms for
                commercial customer agreements.
              </p>
            </div>
          </div>
        </aside>

        <section className="space-y-3 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs">
          <h2 className="text-lg font-bold text-[#1c1726]">1. Beta Scope &amp; Availability</h2>
          <p className="text-sm leading-relaxed text-[#4e465c]">
            The Free Public Beta runs on starter cloud hosting and shared free-tier AI quotas.
            Availability is best-effort with no uptime guarantees. Idle workspaces may take 30–50
            seconds to wake up, and AI requests may slow down or pause briefly if shared limits are
            reached.
          </p>
        </section>

        <section className="space-y-3 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs">
          <h2 className="text-lg font-bold text-[#1c1726]">
            2. Call Recording &amp; Customer Consent
          </h2>
          <p className="text-sm leading-relaxed text-[#4e465c]">
            You are responsible for providing any legally required notices and obtaining valid
            customer consent before recording live audio or uploading conversation recordings to
            CONVORA AI. Do not upload sensitive financial card details, medical records, or
            unauthorized private conversations.
          </p>
        </section>

        <section className="space-y-3 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs">
          <h2 className="text-lg font-bold text-[#1c1726]">
            3. AI Limitations &amp; Human Review
          </h2>
          <p className="text-sm leading-relaxed text-[#4e465c]">
            Transcripts, call summaries, Sales Copilot drafts, and Assistant replies are advisory
            aids grounded in the documents and catalog details you provide. AI outputs may contain
            errors or be temporarily unavailable when free-tier upstream provider limits are
            reached. Because free-tier upstream providers such as the Google Gemini API Free Tier
            may use submitted inputs and outputs for product improvement, do not submit confidential
            or regulated customer data during the Free Public Beta. Human staff must review and
            approve all customer replies, quotes, leads, and escalations before acting.
          </p>
        </section>

        <section className="space-y-3 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs">
          <h2 className="text-lg font-bold text-[#1c1726]">
            4. Acceptable Use &amp; Email Verification Limits
          </h2>
          <ul className="list-disc space-y-2 pl-5 text-sm leading-relaxed text-[#4e465c]">
            <li>
              Do not attempt automated abuse, unauthorized access across workspaces, or prompt
              manipulation.
            </li>
            <li>
              During the Free Public Beta, automated verification and reset emails use a test
              sandbox sender (<code>onboarding@resend.dev</code>), restricting delivery to permitted
              test addresses. Visitors without an invited beta address can explore workflows via the{" "}
              <Link to="/demo" className="font-semibold text-[#6d28d9] hover:text-[#5b21b6] hover:underline">
                Interactive Product Demo
              </Link>
              .
            </li>
          </ul>
        </section>

        <section className="space-y-3 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs">
          <h2 className="text-lg font-bold text-[#1c1726]">5. Your Content &amp; Rights</h2>
          <p className="text-sm leading-relaxed text-[#4e465c]">
            You retain ownership of all catalogs, uploaded documents, customer notes, and recordings
            you submit to your workspace. Please review our{" "}
            <Link to="/privacy" className="font-semibold text-[#6d28d9] hover:text-[#5b21b6] hover:underline">
              Privacy Policy
            </Link>{" "}
            for details on consent withdrawal and data deletion.
          </p>
        </section>
      </div>
    </PublicLayout>
  );
}
