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
    <main className="flex min-h-screen flex-col justify-center bg-gradient-to-b from-indigo-50/40 via-slate-50 to-slate-100 px-4 py-10 sm:px-6 lg:px-8">
      <div className="mx-auto w-full max-w-md">
        <div className="text-center">
          <Link to="/" className="inline-flex items-center gap-2.5">
            <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-600 to-indigo-800 text-lg font-bold text-white shadow-sm">
              C
            </span>
            <span className="text-xl font-bold tracking-tight text-slate-900">CONVORA AI</span>
          </Link>
          <p className="mt-1 text-xs font-medium text-slate-600">
            Every Conversation. Smarter Decisions.
          </p>
        </div>

        <div className="mt-6 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-8">
          <h1 className="text-xl font-semibold text-slate-900">{title}</h1>
          <p className="mt-1 text-sm text-slate-600">{subtitle}</p>
          <div className="mt-6">{children}</div>
        </div>

        {footer ? <div className="mt-6 text-center text-sm text-slate-600">{footer}</div> : null}

        <div className="mt-6 flex flex-wrap items-center justify-center gap-4 text-xs text-slate-600">
          <Link to="/demo" className="font-medium text-indigo-700 hover:underline">
            Explore Interactive Demo
          </Link>
          <span aria-hidden="true">·</span>
          <Link to="/privacy" className="hover:underline">
            Privacy Policy
          </Link>
          <span aria-hidden="true">·</span>
          <Link to="/terms" className="hover:underline">
            Terms of Service
          </Link>
        </div>
      </div>
    </main>
  );
}
