import { useQuery } from "@tanstack/react-query";
import { Download, KeyRound, Link2, Lock } from "lucide-react";
import { type FormEvent, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import {
  buildGitHubOAuthStartUrl,
  changeMyPassword,
  exportMyData,
  getAuthProviders,
  getMyOAuthLinks,
  getOAuthErrorMessage,
} from "../api/endpoints";
import { Alert } from "../components/ui/Alert";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { PageHeader } from "../components/ui/PageHeader";
import { useAuth } from "../features/auth/auth-context";
import { MfaSettingsPanel } from "../features/security/MfaSettingsPanel";

export function SecurityPage() {
  const { user, logoutAll } = useAuth();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const oauthStatus = searchParams.get("oauth");
  const oauthErrorMessage = getOAuthErrorMessage(searchParams.get("oauth_error"));
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [pwError, setPwError] = useState<unknown>(null);
  const [pwNotice, setPwNotice] = useState<string | null>(null);
  const [pwBusy, setPwBusy] = useState(false);
  const [exportError, setExportError] = useState<unknown>(null);
  const [exportBusy, setExportBusy] = useState(false);

  const providersQuery = useQuery({
    queryKey: ["auth", "providers"],
    queryFn: () => getAuthProviders(),
    retry: false,
    staleTime: 60_000,
  });
  const oauthLinksQuery = useQuery({
    queryKey: ["user", user?.user_id, "oauth-links"],
    queryFn: () => getMyOAuthLinks(),
    enabled: Boolean(user),
    retry: false,
    staleTime: 30_000,
  });
  const linkedGitHub = (oauthLinksQuery.data?.identities ?? []).find(
    (item) => item.provider === "github",
  );

  async function handleLogoutAll() {
    try {
      await logoutAll();
    } finally {
      navigate("/login", { replace: true });
    }
  }

  async function handlePasswordChange(e: FormEvent) {
    e.preventDefault();
    setPwError(null);
    setPwNotice(null);
    if (!currentPassword) {
      setPwError(new Error("Enter your current password."));
      return;
    }
    if (newPassword.length < 12) {
      setPwError(new Error("New password must be at least 12 characters long."));
      return;
    }
    if (newPassword !== confirmPassword) {
      setPwError(new Error("New password and confirmation do not match."));
      return;
    }
    setPwBusy(true);
    try {
      const res = await changeMyPassword({
        current_password: currentPassword,
        new_password: newPassword,
      });
      setPwNotice(res.message);
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      navigate("/login", { replace: true });
    } catch (err) {
      setPwError(err);
    } finally {
      setPwBusy(false);
    }
  }

  async function handleExportMyData() {
    setExportError(null);
    setExportBusy(true);
    try {
      const bundle = await exportMyData();
      const blob = new Blob([JSON.stringify(bundle, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = "convora-my-account-export.json";
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setExportError(err);
    } finally {
      setExportBusy(false);
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Account Protection"
        title="Account Security & MFA"
        subtitle="Manage your active sessions, password updates, authenticator MFA, and personal data export."
        icon={Lock}
        tone="coral"
        breadcrumbs={[{ label: "Workspace", to: "/dashboard" }, { label: "Security & MFA" }]}
      />

      {oauthStatus === "github_linked" ? (
        <Alert variant="success" title="GitHub account linked">
          Your GitHub identity has been verified and connected to your CONVORA AI account.
        </Alert>
      ) : null}
      {oauthErrorMessage ? (
        <Alert variant="warning" title="GitHub linking notice">
          {oauthErrorMessage}
        </Alert>
      ) : null}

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

      <section className="space-y-4 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-base font-bold text-[#1c1726]">
              <KeyRound className="h-4 w-4 text-[#6d28d9]" aria-hidden="true" />
              Change Password
            </h2>
            <p className="mt-1 text-sm text-[#554c66]">
              Updating your password immediately revokes all active workspace sessions.
            </p>
          </div>
          <Link
            to="/forgot-password"
            className="inline-flex items-center rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-4 py-2 text-sm font-semibold text-[#1c1726] shadow-2xs transition hover:bg-[#f3efe8]"
          >
            Request password reset
          </Link>
        </div>

        {pwError ? <Alert error={pwError} /> : null}
        {pwNotice ? (
          <Alert variant="success" title="Password updated">
            {pwNotice}
          </Alert>
        ) : null}

        {oauthLinksQuery.data && !oauthLinksQuery.data.has_password ? (
          <Alert variant="info" title="OAuth-managed credentials">
            This account signs in via GitHub OAuth without a local password. Manage credentials and
            recovery through your GitHub account, and enable authenticator TOTP MFA below for extra
            session protection.
          </Alert>
        ) : (
          <form onSubmit={(e) => void handlePasswordChange(e)} className="grid gap-3 md:grid-cols-4">
            <Input
              label="Current password"
              type="password"
              autoComplete="current-password"
              value={currentPassword}
              onChange={(e) => setCurrentPassword(e.target.value)}
              required
            />
            <Input
              label="New password (min 12 chars)"
              type="password"
              autoComplete="new-password"
              value={newPassword}
              onChange={(e) => setNewPassword(e.target.value)}
              required
            />
            <Input
              label="Confirm new password"
              type="password"
              autoComplete="new-password"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              required
            />
            <div className="flex items-end">
              <Button type="submit" isLoading={pwBusy} className="w-full">
                Update password
              </Button>
            </div>
          </form>
        )}
      </section>

      <MfaSettingsPanel />

      <section className="space-y-4 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Link2 className="h-4 w-4 text-[#6d28d9]" aria-hidden="true" />
            <h2 className="text-base font-bold text-[#1c1726]">Connected OAuth Identity & Recovery</h2>
          </div>
          {linkedGitHub ? (
            <Badge tone="success">GitHub Linked</Badge>
          ) : (
            <Badge tone="neutral">Not Linked</Badge>
          )}
        </div>
        {linkedGitHub ? (
          <div className="rounded-xl border border-[#b4ebd9] bg-[#e9fbf6]/60 p-3 text-sm text-[#1c1726]">
            <p className="font-semibold">
              GitHub account connected{linkedGitHub.provider_login ? ` (@${linkedGitHub.provider_login})` : ""}
            </p>
            <p className="mt-1 text-xs text-[#3c344a]">
              Verified email: <span className="font-medium">{linkedGitHub.verified_email || user?.email}</span>.
              Account recovery for OAuth sign-in is handled through GitHub account security and
              your verified primary GitHub email; optional local TOTP MFA still protects CONVORA AI
              sessions when enabled above.
            </p>
          </div>
        ) : (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="max-w-xl text-sm text-[#554c66]">
              Link your GitHub account explicitly to sign in without relying on password-reset emails.
              Existing email/password users must sign in first before linking GitHub.
            </p>
            {providersQuery.data?.github_oauth_enabled ? (
              <a
                href={buildGitHubOAuthStartUrl({ next: "/settings/security", mode: "link" })}
                className="inline-flex items-center gap-2 rounded-xl border border-[#221933] bg-[#221933] px-4 py-2 text-xs font-semibold text-white shadow-2xs transition hover:bg-[#312549]"
              >
                Link GitHub account
              </a>
            ) : (
              <span className="text-xs font-medium text-[#716784]">
                GitHub OAuth not configured on this environment.
              </span>
            )}
          </div>
        )}
      </section>

      <section className="space-y-3 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-bold text-[#1c1726]">Personal Account Data Export</h2>
            <p className="mt-1 text-sm text-[#554c66]">
              Download a portable JSON copy of your profile and organization memberships (excludes secrets and hashes).
            </p>
          </div>
          <Button
            variant="secondary"
            isLoading={exportBusy}
            onClick={() => void handleExportMyData()}
          >
            <Download className="h-4 w-4" aria-hidden="true" /> Export my account data
          </Button>
        </div>
        {exportError ? <Alert error={exportError} /> : null}
      </section>
    </div>
  );
}
