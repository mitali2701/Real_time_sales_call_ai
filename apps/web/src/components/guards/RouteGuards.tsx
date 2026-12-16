import { Navigate, Outlet, useLocation } from "react-router-dom";
import { LoadingState } from "../ui/LoadingState";
import { useAuth } from "../../features/auth/auth-context";
import { hasPermission, type Permission } from "../../lib/permissions";
import { ForbiddenPage } from "../../pages/ForbiddenPage";

export function RequireAuth() {
  const { isLoading, isAuthenticated } = useAuth();
  const location = useLocation();

  if (isLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#faf8f5] p-6">
        <div className="w-full max-w-md">
          <LoadingState label="Verifying CONVORA AI session..." />
        </div>
      </div>
    );
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  }

  return <Outlet />;
}

export function RequirePermission({ permission }: { permission: Permission }) {
  const { user } = useAuth();

  if (!hasPermission(user?.role, permission)) {
    return <ForbiddenPage permission={permission} />;
  }

  return <Outlet />;
}

export function PublicOnlyRoute() {
  const { isLoading, isAuthenticated } = useAuth();

  if (isLoading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#faf8f5] p-6">
        <div className="w-full max-w-md">
          <LoadingState label="Checking workspace session..." />
        </div>
      </div>
    );
  }

  if (isAuthenticated) {
    return <Navigate to="/dashboard" replace />;
  }

  return <Outlet />;
}
