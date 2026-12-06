import { Link, useNavigate } from "react-router-dom";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { useAuth } from "../features/auth/auth-context";

export function SecurityPage() {
  const { user, logoutAll } = useAuth();
  const navigate = useNavigate();

  async function handleLogoutAll() {
    await logoutAll();
    navigate("/login", { replace: true });
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-900">Account Security</h1>
        <p className="mt-1 text-sm text-slate-600">
          Manage your active session, password recovery, and second-factor protections.
        </p>
      </div>

      <section className="rounded-xl border border-slate-200 bg-white p-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold text-slate-900">Active Sessions</h2>
            <p className="mt-1 text-sm text-slate-600">
              Current session expires at{" "}
              <span className="font-medium text-slate-900">
                {user?.expires_at ? new Date(user.expires_at).toLocaleString() : "Active cookie session"}
              </span>
              .
            </p>
          </div>
          <Button variant="secondary" onClick={() => void handleLogoutAll()}>
            Revoke all sessions
          </Button>
        </div>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold text-slate-900">Password</h2>
            <p className="mt-1 text-sm text-slate-600">
              Resetting your password immediately revokes all existing workspace sessions.
            </p>
          </div>
          <Link
            to="/forgot-password"
            className="inline-flex items-center rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-800 hover:bg-slate-50"
          >
            Request password reset
          </Link>
        </div>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-6">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold text-slate-900">
              Multi-Factor Authentication (TOTP MFA)
            </h2>
            <p className="mt-1 text-sm text-slate-600">
              Authenticator app enrollment and recovery codes activate in CNV-015.
            </p>
          </div>
          <Badge tone="muted">Not yet available</Badge>
        </div>
      </section>
    </div>
  );
}
