import { Link } from "react-router-dom";
import type { Permission } from "../lib/permissions";

interface ForbiddenPageProps {
  permission?: Permission;
}

export function ForbiddenPage({ permission }: ForbiddenPageProps) {
  return (
    <div className="mx-auto max-w-lg rounded-xl border border-red-200 bg-white p-8 text-center">
      <p className="text-xs font-semibold tracking-wider text-red-600 uppercase">HTTP 403</p>
      <h1 className="mt-1 text-2xl font-bold text-slate-900">Access denied</h1>
      <p className="mt-2 text-sm text-slate-600">
        Your active organization role does not have permission to view this page.
      </p>
      {permission ? (
        <p className="mt-3 inline-block rounded-lg border border-red-200 bg-red-50 px-3 py-1.5 font-mono text-xs font-semibold text-red-900">
          Missing permission: {permission}
        </p>
      ) : null}
      <div className="mt-6">
        <Link
          to="/dashboard"
          className="inline-flex items-center rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
        >
          Back to workspace dashboard
        </Link>
      </div>
    </div>
  );
}
