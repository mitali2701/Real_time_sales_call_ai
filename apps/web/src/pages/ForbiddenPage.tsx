import { Link } from "react-router-dom";
import type { Permission } from "../lib/permissions";

interface ForbiddenPageProps {
  permission?: Permission;
}

export function ForbiddenPage({ permission }: ForbiddenPageProps) {
  return (
    <div className="mx-auto max-w-lg rounded-2xl border border-[#f5c2ba] bg-[#fffdf9] p-8 text-center shadow-xs">
      <p className="text-xs font-semibold tracking-wider text-[#b93829] uppercase">HTTP 403</p>
      <h1 className="mt-1 text-2xl font-bold tracking-tight text-[#1c1726]">Access denied</h1>
      <p className="mt-2 text-sm text-[#574f66]">
        Your active organization role does not have permission to view this page.
      </p>
      {permission ? (
        <p className="mt-3 inline-block rounded-lg border border-[#f5c2ba] bg-[#fff0ed] px-3 py-1.5 font-mono text-xs font-semibold text-[#982c20]">
          Missing permission: {permission}
        </p>
      ) : null}
      <div className="mt-6">
        <Link
          to="/dashboard"
          className="inline-flex items-center rounded-lg bg-[#6d28d9] px-4 py-2 text-sm font-semibold text-white shadow-xs transition-colors hover:bg-[#5b21b6]"
        >
          Back to workspace dashboard
        </Link>
      </div>
    </div>
  );
}
