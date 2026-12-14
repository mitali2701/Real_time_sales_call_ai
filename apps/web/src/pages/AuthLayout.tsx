import type { ReactNode } from "react";
import { Link } from "react-router-dom";

interface AuthLayoutProps {
  title: string;
  subtitle: string;
  children: ReactNode;
  footer?: ReactNode;
}

export function AuthLayout({ title, subtitle, children, footer }: AuthLayoutProps) {
  return (
    <main className="relative flex min-h-screen flex-col justify-center overflow-x-hidden bg-gradient-to-br from-[#faf8f5] via-[#f4effa] to-[#e9fbf6]/60 px-4 py-10 sm:px-6 lg:px-8">
      <div
        className="pointer-events-none fixed inset-x-0 top-0 h-1.5 bg-gradient-to-r from-[#221933] via-[#6d28d9] to-[#0f766e]"
        aria-hidden="true"
      />
      <div className="mx-auto w-full max-w-md">
        <div className="text-center">
          <Link to="/" className="inline-flex items-center gap-3 rounded-xl">
            <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-gradient-to-br from-[#221933] via-[#5b21b6] to-[#6d28d9] text-lg font-bold text-white shadow-md ring-1 ring-[#7c3aed]/30">
              C
            </span>
            <span className="text-left">
              <span className="block text-xl font-bold tracking-tight text-[#1c1726]">
                CONVORA AI
              </span>
              <span className="block text-xs font-medium text-[#554c66]">
                Every Conversation. Smarter Decisions.
              </span>
            </span>
          </Link>
        </div>

        <div className="mt-7 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-md sm:p-8">
          <h1 className="text-xl font-bold tracking-tight text-[#1c1726]">{title}</h1>
          <p className="mt-1.5 text-sm leading-relaxed text-[#554c66]">{subtitle}</p>
          <div className="mt-6">{children}</div>
        </div>

        {footer ? <div className="mt-6 text-center text-sm text-[#554c66]">{footer}</div> : null}

        <div className="mt-6 flex flex-wrap items-center justify-center gap-4 text-xs text-[#554c66]">
          <Link to="/demo" className="font-semibold text-[#6d28d9] hover:text-[#5b21b6] hover:underline">
            Explore Interactive Demo
          </Link>
          <span aria-hidden="true">·</span>
          <Link to="/privacy" className="hover:text-[#1c1726] hover:underline">
            Privacy Policy
          </Link>
          <span aria-hidden="true">·</span>
          <Link to="/terms" className="hover:text-[#1c1726] hover:underline">
            Terms of Service
          </Link>
        </div>
      </div>
    </main>
  );
}
