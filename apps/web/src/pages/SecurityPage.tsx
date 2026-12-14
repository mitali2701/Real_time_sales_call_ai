import { Lock } from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { Button } from "../components/ui/Button";
import { PageHeader } from "../components/ui/PageHeader";
import { useAuth } from "../features/auth/auth-context";
import { MfaSettingsPanel } from "../features/security/MfaSettingsPanel";

export function SecurityPage() {
  const { user, logoutAll } = useAuth();
  const navigate = useNavigate();

  async function handleLogoutAll() {
    try {
      await logoutAll();
    } finally {
      navigate("/login", { replace: true });
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Account Protection"
        title="Account Security & MFA"
        subtitle="Manage your active sessions, password recovery, authenticator MFA, and step-up status."
        icon={Lock}
        tone="coral"
        breadcrumbs={[{ label: "Workspace", to: "/dashboard" }, { label: "Security & MFA" }]}
      />

      <section className="rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-[#1c1726]">Active Sessions</h2>
            <p className="mt-1 text-sm text-[#554c66]">
              Current session expires at{" "}
              <span className="font-semibold text-[#1c1726]">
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

      <section className="rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-[#1c1726]">Password</h2>
            <p className="mt-1 text-sm text-[#554c66]">
              Resetting your password immediately revokes all existing workspace sessions.
            </p>
          </div>
          <Link
            to="/forgot-password"
            className="inline-flex items-center rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-4 py-2 text-sm font-semibold text-[#1c1726] shadow-2xs transition hover:bg-[#f3efe8]"
          >
            Request password reset
          </Link>
        </div>
      </section>

      <MfaSettingsPanel />
    </div>
  );
}
