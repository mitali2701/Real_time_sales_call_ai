import { ArrowRight, Lock, Menu, ShieldCheck, X } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { useAuth } from "../../features/auth/auth-context";

interface PublicLayoutProps {
  children: ReactNode;
}

export function ConvoraMark({ className = "h-9 w-9" }: { className?: string }) {
  return (
    <span
      className={`inline-flex items-center justify-center rounded-xl bg-gradient-to-br from-[#221933] via-[#5b21b6] to-[#6d28d9] text-white shadow-sm ring-1 ring-[#7c3aed]/30 ${className}`}
      aria-hidden="true"
    >
      <svg viewBox="0 0 24 24" className="h-5 w-5" fill="none">
        <path
          d="M5 10.5C5 7.46 7.46 5 10.5 5H15C17.21 5 19 6.79 19 9V11.5C19 14.54 16.54 17 13.5 17H10.5L6.5 19.5V15.8C5.56 14.5 5 12.62 5 10.5Z"
          stroke="currentColor"
          strokeWidth="1.9"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <path
          d="M9.5 11H14.5M9.5 8.5H12.5"
          stroke="currentColor"
          strokeWidth="1.9"
          strokeLinecap="round"
        />
      </svg>
    </span>
  );
}

const NAV_LINKS = [
  { label: "Features", to: "/#features" },
  { label: "How It Works", to: "/#how-it-works" },
  { label: "Interactive Demo", to: "/demo" },
  { label: "Security", to: "/#security" },
  { label: "FAQ", to: "/#faq" },
];

export function PublicLayout({ children }: PublicLayoutProps) {
  const { isAuthenticated } = useAuth();
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const menuButtonRef = useRef<HTMLButtonElement>(null);
  const location = useLocation();
  const routeKey = `${location.pathname}${location.hash}`;
  const [prevRouteKey, setPrevRouteKey] = useState(routeKey);

  if (prevRouteKey !== routeKey) {
    setPrevRouteKey(routeKey);
    if (mobileMenuOpen) {
      setMobileMenuOpen(false);
    }
  }

  useEffect(() => {
    if (!mobileMenuOpen) {
      return;
    }
    function onKeyDown(evt: KeyboardEvent) {
      if (evt.key === "Escape") {
        setMobileMenuOpen(false);
        menuButtonRef.current?.focus();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [mobileMenuOpen]);

  return (
    <div className="flex min-h-screen flex-col overflow-x-clip bg-[#faf8f5] text-[#1c1726]">
      <a
        href="#public-main"
        className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-xl focus:bg-[#6d28d9] focus:px-4 focus:py-2 focus:text-sm focus:font-semibold focus:text-white"
      >
        Skip to content
      </a>

      <header className="sticky top-0 z-30 border-b border-[#e5ded1] bg-[#fffdf9]/95 backdrop-blur-sm">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-3 px-4 py-3.5 sm:px-6 lg:px-8">
          <Link
            to="/"
            className="flex shrink-0 items-center gap-3 rounded-xl focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#6d28d9]"
          >
            <ConvoraMark />
            <div className="leading-tight">
              <div className="flex items-center gap-2">
                <span className="whitespace-nowrap text-base font-bold tracking-tight text-[#1c1726]">
                  CONVORA AI
                </span>
                <span className="hidden rounded-full border border-[#d9c7ff] bg-[#f4efff] px-2 py-0.5 text-[11px] font-semibold text-[#5b21b6] sm:inline-flex">
                  Free Beta
                </span>
              </div>
              <p className="hidden whitespace-nowrap text-xs text-[#716784] xl:block">
                Every Conversation. Smarter Decisions.
              </p>
            </div>
          </Link>

          <nav aria-label="Public navigation" className="hidden items-center gap-4 lg:flex xl:gap-6">
            {NAV_LINKS.map((item) => (
              <Link
                key={item.to}
                to={item.to}
                className={`whitespace-nowrap rounded-lg px-1 py-0.5 text-sm font-semibold transition hover:text-[#6d28d9] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#6d28d9] ${
                  location.pathname === item.to ? "text-[#6d28d9]" : "text-[#4e465c]"
                }`}
              >
                {item.label}
              </Link>
            ))}
          </nav>

          <div className="hidden shrink-0 items-center gap-2 lg:flex xl:gap-2.5">
            <Link
              to="/demo"
              className="whitespace-nowrap rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3 py-2 text-sm font-semibold text-[#1c1726] shadow-2xs transition hover:bg-[#f3efe8] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#6d28d9]"
            >
              Explore Interactive Demo
            </Link>
            {isAuthenticated ? (
              <Link
                to="/dashboard"
                className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-xl bg-[#6d28d9] px-4 py-2 text-sm font-semibold text-white shadow-xs transition hover:bg-[#5b21b6] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#6d28d9]"
              >
                Go to Workspace
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
            ) : (
              <>
                <Link
                  to="/login"
                  className="whitespace-nowrap rounded-xl px-3 py-2 text-sm font-semibold text-[#3c344a] transition hover:bg-[#f3efe8] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#6d28d9]"
                >
                  Sign in
                </Link>
                <Link
                  to="/register"
                  className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-xl bg-[#6d28d9] px-4 py-2 text-sm font-semibold text-white shadow-xs transition hover:bg-[#5b21b6] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#6d28d9]"
                >
                  Get Started
                  <ArrowRight className="h-4 w-4" aria-hidden="true" />
                </Link>
              </>
            )}
          </div>

          <button
            ref={menuButtonRef}
            type="button"
            className="inline-flex items-center justify-center rounded-xl border border-[#d4cab9] bg-[#fffdf9] p-2 text-[#3c344a] hover:bg-[#f3efe8] focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#6d28d9] lg:hidden"
            aria-label={mobileMenuOpen ? "Close public menu" : "Open public menu"}
            aria-expanded={mobileMenuOpen}
            aria-controls="public-mobile-nav"
            onClick={() => setMobileMenuOpen((v) => !v)}
          >
            {mobileMenuOpen ? <X className="h-5 w-5" /> : <Menu className="h-5 w-5" />}
          </button>
        </div>

        {mobileMenuOpen ? (
          <div id="public-mobile-nav" className="border-t border-[#e5ded1] bg-[#fffdf9] px-4 py-4 lg:hidden">
            <nav aria-label="Mobile public navigation" className="flex flex-col gap-1.5">
              {NAV_LINKS.map((item) => (
                <Link
                  key={item.to}
                  to={item.to}
                  className="rounded-xl px-3 py-2 text-sm font-semibold text-[#1c1726] hover:bg-[#f3efe8]"
                >
                  {item.label}
                </Link>
              ))}
              <div className="mt-2 flex flex-col gap-2 border-t border-[#e5ded1] pt-3">
                <Link
                  to="/demo"
                  className="inline-flex items-center justify-center rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-4 py-2.5 text-sm font-semibold text-[#1c1726]"
                >
                  Explore Interactive Demo
                </Link>
                {isAuthenticated ? (
                  <Link
                    to="/dashboard"
                    className="inline-flex items-center justify-center rounded-xl bg-[#6d28d9] px-4 py-2.5 text-sm font-semibold text-white"
                  >
                    Go to Workspace
                  </Link>
                ) : (
                  <>
                    <Link
                      to="/login"
                      className="inline-flex items-center justify-center rounded-xl border border-[#e5ded1] bg-[#f3efe8] px-4 py-2.5 text-sm font-semibold text-[#1c1726]"
                    >
                      Sign in
                    </Link>
                    <Link
                      to="/register"
                      className="inline-flex items-center justify-center rounded-xl bg-[#6d28d9] px-4 py-2.5 text-sm font-semibold text-white"
                    >
                      Get Started Free
                    </Link>
                  </>
                )}
              </div>
            </nav>
          </div>
        ) : null}
      </header>

      <main id="public-main" className="flex-1">
        {children}
      </main>

      <footer className="border-t border-[#312549] bg-[#181224] text-[#e5ddf2]">
        <div className="mx-auto max-w-7xl px-4 py-12 sm:px-6 lg:px-8">
          <div className="grid gap-8 md:grid-cols-4">
            <div className="md:col-span-2">
              <div className="flex items-center gap-2.5">
                <ConvoraMark className="h-8 w-8" />
                <span className="text-base font-bold tracking-tight text-white">CONVORA AI</span>
              </div>
              <p className="mt-2 max-w-md text-sm leading-relaxed text-[#c6badc]">
                Every Conversation. Smarter Decisions. Conversation intelligence, grounded sales
                guidance, CRM follow-ups, and team analytics with built-in organization privacy.
              </p>
              <div className="mt-4 flex flex-wrap gap-2.5 text-xs">
                <span className="inline-flex items-center gap-1.5 rounded-full border border-[#14b8a6]/30 bg-[#0f766e]/25 px-3 py-1 font-medium text-[#86efdb]">
                  <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                  Organization Data Isolation
                </span>
                <span className="inline-flex items-center gap-1.5 rounded-full border border-[#a78bfa]/30 bg-[#6d28d9]/25 px-3 py-1 font-medium text-[#e9d5ff]">
                  <Lock className="h-3.5 w-3.5" aria-hidden="true" />
                  Human-Approved Actions
                </span>
              </div>
            </div>

            <div>
              <h2 className="text-xs font-bold tracking-wider text-white uppercase">Product</h2>
              <ul className="mt-3 space-y-2 text-sm text-[#c6badc]">
                <li>
                  <Link to="/demo" className="transition hover:text-white">
                    Interactive Demo
                  </Link>
                </li>
                <li>
                  <Link to="/#features" className="transition hover:text-white">
                    Platform Capabilities
                  </Link>
                </li>
                <li>
                  <Link to="/#how-it-works" className="transition hover:text-white">
                    How It Works
                  </Link>
                </li>
                <li>
                  <Link to="/register" className="transition hover:text-white">
                    Create Free Beta Workspace
                  </Link>
                </li>
                <li>
                  <Link to="/login" className="transition hover:text-white">
                    Workspace Sign In
                  </Link>
                </li>
              </ul>
            </div>

            <div>
              <h2 className="text-xs font-bold tracking-wider text-white uppercase">
                Trust &amp; Legal
              </h2>
              <ul className="mt-3 space-y-2 text-sm text-[#c6badc]">
                <li>
                  <Link to="/privacy" className="transition hover:text-white">
                    Privacy Policy
                  </Link>
                </li>
                <li>
                  <Link to="/terms" className="transition hover:text-white">
                    Terms of Service
                  </Link>
                </li>
                <li>
                  <Link to="/privacy#beta-support" className="transition hover:text-white">
                    Free Beta Support &amp; Limits
                  </Link>
                </li>
                <li>
                  <Link to="/#security" className="transition hover:text-white">
                    Security &amp; Privacy
                  </Link>
                </li>
              </ul>
            </div>
          </div>

          <div className="mt-10 flex flex-col justify-between gap-3 border-t border-white/10 pt-6 text-xs text-[#b4a7cc] sm:flex-row sm:items-center">
            <p>
              CONVORA AI Free Public Beta · Conversation Intelligence for Growing Teams.
            </p>
            <p>
              Please review our{" "}
              <Link to="/privacy" className="font-semibold text-[#d8b4fe] hover:text-white hover:underline">
                Privacy Policy
              </Link>{" "}
              and{" "}
              <Link to="/terms" className="font-semibold text-[#d8b4fe] hover:text-white hover:underline">
                Terms of Service
              </Link>
              .
            </p>
          </div>
        </div>
      </footer>
    </div>
  );
}
