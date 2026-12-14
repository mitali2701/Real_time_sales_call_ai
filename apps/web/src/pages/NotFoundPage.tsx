import { Link } from "react-router-dom";

export function NotFoundPage() {
  return (
    <div className="flex min-h-screen flex-col items-center justify-center bg-[#faf8f5] px-4">
      <div className="w-full max-w-md rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-8 text-center shadow-xs">
        <p className="text-xs font-semibold tracking-wider text-[#6d28d9] uppercase">HTTP 404</p>
        <h1 className="mt-1 text-2xl font-bold tracking-tight text-[#1c1726]">Page not found</h1>
        <p className="mt-2 text-sm text-[#574f66]">
          The page you requested does not exist in CONVORA AI.
        </p>
        <div className="mt-6 flex justify-center gap-3">
          <Link
            to="/dashboard"
            className="inline-flex items-center rounded-lg bg-[#6d28d9] px-4 py-2 text-sm font-semibold text-white shadow-xs transition-colors hover:bg-[#5b21b6]"
          >
            Go to dashboard
          </Link>
        </div>
      </div>
    </div>
  );
}
