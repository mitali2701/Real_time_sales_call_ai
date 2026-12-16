import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Download } from "lucide-react";
import QRCode from "qrcode";
import { type FormEvent, useState } from "react";
import {
  confirmMfa,
  disableMfa,
  enrollMfa,
  getMfaStatus,
  regenerateRecoveryCodes,
  stepUpMfa,
} from "../../api/endpoints";
import type { MfaEnrollOut } from "../../api/types";
import { Alert } from "../../components/ui/Alert";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { ConfirmDialog } from "../../components/ui/ConfirmDialog";
import { Input } from "../../components/ui/Input";
import { LoadingState } from "../../components/ui/LoadingState";
import { useAuth } from "../auth/auth-context";

export function MfaSettingsPanel() {
  const { user } = useAuth();
  const mfaStatusKey = ["user", user?.user_id ?? "anon", "mfa-status"] as const;
  const queryClient = useQueryClient();
  const [enrollment, setEnrollment] = useState<MfaEnrollOut | null>(null);
  const [qrDataUrl, setQrDataUrl] = useState<string | null>(null);
  const [confirmCode, setConfirmCode] = useState("");
  const [confirmFieldError, setConfirmFieldError] = useState<string | undefined>(undefined);
  const [stepUpCode, setStepUpCode] = useState("");
  const [stepUpFieldError, setStepUpFieldError] = useState<string | undefined>(undefined);
  const [recoveryCodes, setRecoveryCodes] = useState<string[] | null>(null);
  const [confirmAction, setConfirmAction] = useState<"regen" | "disable" | null>(null);
  const [copiedCodes, setCopiedCodes] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const statusQuery = useQuery({
    queryKey: mfaStatusKey,
    queryFn: getMfaStatus,
    enabled: Boolean(user?.user_id),
  });

  const enrollMutation = useMutation({
    mutationFn: enrollMfa,
    onSuccess: async (data) => {
      setError(null);
      setNotice(null);
      setEnrollment(data);
      try {
        const uri = await QRCode.toDataURL(data.otpauth_uri, { width: 176, margin: 1 });
        setQrDataUrl(uri);
      } catch {
        setQrDataUrl(null);
      }
    },
    onError: (err) => setError(err),
  });

  const confirmMutation = useMutation({
    mutationFn: (code: string) => confirmMfa(code),
    onSuccess: async (res) => {
      setError(null);
      setConfirmFieldError(undefined);
      setEnrollment(null);
      setQrDataUrl(null);
      setConfirmCode("");
      setRecoveryCodes(res.recovery_codes);
      setNotice("Two-factor authentication is now enabled. Save your recovery codes securely.");
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: mfaStatusKey }),
        queryClient.invalidateQueries({ queryKey: ["auth", "me"] }),
      ]);
    },
    onError: (err) => setError(err),
  });

  const stepUpMutation = useMutation({
    mutationFn: (code: string) => stepUpMfa(code),
    onSuccess: async (res) => {
      setError(null);
      setStepUpFieldError(undefined);
      setStepUpCode("");
      setNotice(res.message);
      await queryClient.invalidateQueries({ queryKey: mfaStatusKey });
    },
    onError: (err) => setError(err),
  });

  const regenMutation = useMutation({
    mutationFn: regenerateRecoveryCodes,
    onSuccess: async (res) => {
      setError(null);
      setRecoveryCodes(res.recovery_codes);
      setNotice("Recovery codes regenerated. Previous codes are invalidated.");
      await queryClient.invalidateQueries({ queryKey: mfaStatusKey });
    },
    onError: (err) => setError(err),
  });

  const disableMutation = useMutation({
    mutationFn: disableMfa,
    onSuccess: async (res) => {
      setError(null);
      setRecoveryCodes(null);
      setNotice(res.message);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: mfaStatusKey }),
        queryClient.invalidateQueries({ queryKey: ["auth", "me"] }),
      ]);
    },
    onError: (err) => setError(err),
  });

  if (statusQuery.isLoading) {
    return <LoadingState label="Loading multi-factor security status..." />;
  }

  const mfa = statusQuery.data;

  function handleConfirm(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const trimmed = confirmCode.trim();
    if (trimmed.length < 6) {
      setConfirmFieldError("Enter your 6-digit authenticator verification code.");
      return;
    }
    setConfirmFieldError(undefined);
    confirmMutation.mutate(trimmed);
  }

  function handleStepUp(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const trimmed = stepUpCode.trim();
    if (trimmed.length < 4) {
      setStepUpFieldError("Enter your 6-digit authenticator code or recovery code.");
      return;
    }
    setStepUpFieldError(undefined);
    stepUpMutation.mutate(trimmed);
  }

  return (
    <div className="space-y-6 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-bold text-[#1c1726]">
            Authenticator App (TOTP MFA)
          </h2>
          <p className="mt-1 text-sm text-[#554c66]">
            Protect your account with a time-based 6-digit code and single-use recovery codes.
          </p>
        </div>
        <Badge tone={mfa?.enabled ? "teal" : "neutral"}>
          {mfa?.enabled ? "Enabled" : "Not enabled"}
        </Badge>
      </div>

      {error ? <Alert error={error} /> : null}
      {statusQuery.error ? (
        <Alert error={statusQuery.error} onRetry={() => void statusQuery.refetch()} />
      ) : null}
      {notice ? (
        <Alert variant="success" title="Security updated">
          {notice}
        </Alert>
      ) : null}

      {recoveryCodes ? (
        <div className="rounded-xl border border-[#f7dca2] bg-[#fef6e4] p-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <p className="text-sm font-bold text-[#92400e]">
                Single-use recovery codes (shown once)
              </p>
              <p className="mt-1 text-xs text-[#92400e]">
                Store these codes safely offline. Each code works only one time.
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                variant="secondary"
                onClick={() => {
                  if (navigator.clipboard?.writeText) {
                    void navigator.clipboard.writeText(recoveryCodes.join("\n"));
                    setCopiedCodes(true);
                  }
                }}
              >
                <Copy className="h-3.5 w-3.5" aria-hidden="true" />{" "}
                {copiedCodes ? "Copied" : "Copy codes"}
              </Button>
              <Button
                type="button"
                variant="secondary"
                onClick={() => {
                  const blob = new Blob([recoveryCodes.join("\n") + "\n"], { type: "text/plain" });
                  const url = URL.createObjectURL(blob);
                  const anchor = document.createElement("a");
                  anchor.href = url;
                  anchor.download = "convora-recovery-codes.txt";
                  anchor.click();
                  URL.revokeObjectURL(url);
                }}
              >
                <Download className="h-3.5 w-3.5" aria-hidden="true" /> Download .txt
              </Button>
            </div>
          </div>
          <ul className="mt-3 grid grid-cols-2 gap-2 font-mono text-xs text-[#1c1726] sm:grid-cols-5">
            {recoveryCodes.map((code) => (
              <li key={code} className="rounded-lg border border-[#f7dca2] bg-[#fffdf9] px-2 py-1 text-center shadow-2xs">
                {code}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {!mfa?.enabled ? (
        <div className="space-y-4">
          {!enrollment ? (
            <Button onClick={() => enrollMutation.mutate()} isLoading={enrollMutation.isPending}>
              Set up authenticator app
            </Button>
          ) : (
            <div className="space-y-4 rounded-xl border border-[#e5ded1] bg-[#faf8f5] p-4">
              <p className="text-sm font-semibold text-[#1c1726]">
                1. Scan this QR code or enter the setup key in your authenticator app
              </p>
              {qrDataUrl ? (
                <div
                  data-testid="mfa-qr-code"
                  className="inline-block rounded-xl border border-[#e5ded1] bg-white p-3 shadow-2xs"
                >
                  <img
                    src={qrDataUrl}
                    alt="Authenticator TOTP QR code"
                    width={176}
                    height={176}
                    className="h-44 w-44"
                  />
                </div>
              ) : null}
              <p className="font-mono text-sm font-semibold break-all text-[#5b21b6]">
                {enrollment.secret}
              </p>
              <p className="font-mono text-xs break-all text-[#554c66]">
                {enrollment.otpauth_uri}
              </p>
              <form onSubmit={handleConfirm} className="flex flex-wrap items-end gap-3">
                <div className="min-w-48 flex-1">
                  <Input
                    label="2. Enter 6-digit verification code"
                    placeholder="123456"
                    value={confirmCode}
                    error={confirmFieldError}
                    onChange={(e) => setConfirmCode(e.target.value)}
                  />
                </div>
                <Button type="submit" isLoading={confirmMutation.isPending}>
                  Verify &amp; enable MFA
                </Button>
              </form>
            </div>
          )}
        </div>
      ) : (
        <div className="space-y-5">
          <div className="flex flex-wrap items-center gap-4 text-sm text-[#554c66]">
            <span>
              Remaining recovery codes:{" "}
              <strong className="font-semibold text-[#1c1726]">
                {mfa.recovery_codes_remaining}
              </strong>
            </span>
            <Badge tone={mfa.step_up_verified ? "teal" : "warning"}>
              {mfa.step_up_verified ? "Step-up verified" : "Step-up needed for sensitive actions"}
            </Badge>
          </div>

          {!mfa.step_up_verified ? (
            <form onSubmit={handleStepUp} className="flex flex-wrap items-end gap-3">
              <div className="min-w-48 flex-1">
                <Input
                  label="Verify code for step-up access"
                  placeholder="6-digit code or XXXX-XXXX recovery code"
                  value={stepUpCode}
                  error={stepUpFieldError}
                  onChange={(e) => setStepUpCode(e.target.value)}
                />
              </div>
              <Button type="submit" isLoading={stepUpMutation.isPending}>
                Confirm step-up
              </Button>
            </form>
          ) : null}

          <div className="flex flex-wrap gap-3">
            <Button
              variant="secondary"
              onClick={() => setConfirmAction("regen")}
              isLoading={regenMutation.isPending}
              disabled={!mfa.step_up_verified}
            >
              Regenerate recovery codes
            </Button>
            <Button
              variant="danger"
              onClick={() => setConfirmAction("disable")}
              isLoading={disableMutation.isPending}
              disabled={!mfa.step_up_verified}
            >
              Disable MFA
            </Button>
          </div>
        </div>
      )}

      <ConfirmDialog
        open={confirmAction !== null}
        title={
          confirmAction === "disable"
            ? "Disable Two-Factor Authentication?"
            : "Regenerate Recovery Codes?"
        }
        description={
          confirmAction === "disable"
            ? "Disabling authenticator MFA lowers account security and removes all stored recovery codes."
            : "All unused recovery codes will be permanently invalidated and replaced by 10 new single-use codes."
        }
        confirmLabel={confirmAction === "disable" ? "Disable MFA" : "Regenerate codes"}
        variant={confirmAction === "disable" ? "danger" : "primary"}
        isBusy={regenMutation.isPending || disableMutation.isPending}
        onCancel={() => setConfirmAction(null)}
        onConfirm={() => {
          if (confirmAction === "disable") {
            disableMutation.mutate(undefined, { onSettled: () => setConfirmAction(null) });
          } else if (confirmAction === "regen") {
            setCopiedCodes(false);
            regenMutation.mutate(undefined, { onSettled: () => setConfirmAction(null) });
          }
        }}
      />
    </div>
  );
}
