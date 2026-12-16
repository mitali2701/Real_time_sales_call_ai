import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { resendVerificationEmail, verifyEmailToken } from "../api/endpoints";
import { Alert } from "../components/ui/Alert";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { LoadingState } from "../components/ui/LoadingState";
import { AuthLayout } from "./AuthLayout";

export function VerifyEmailPage() {
  const [searchParams] = useSearchParams();
  const token = (searchParams.get("token") ?? "").trim();
  const hasTriggered = useRef(false);

  const [status, setStatus] = useState<"loading" | "success" | "error">(
    token ? "loading" : "error",
  );
  const [error, setError] = useState<unknown>(
    token ? null : new Error("Missing verification token in URL."),
  );
  const [resendEmail, setResendEmail] = useState("");
  const [resendBusy, setResendBusy] = useState(false);
  const [resendError, setResendError] = useState<unknown>(null);
  const [resendMessage, setResendMessage] = useState<string | null>(null);

  useEffect(() => {
    if (!token || hasTriggered.current) {
      return;
    }
    hasTriggered.current = true;
    void (async () => {
      try {
        await verifyEmailToken(token);
        setStatus("success");
      } catch (err) {
        setError(err);
        setStatus("error");
      }
    })();
  }, [token]);

  async function onResendSubmit(e: FormEvent) {
    e.preventDefault();
    const cleaned = resendEmail.trim();
    if (!cleaned || !cleaned.includes("@")) {
      setResendError(new Error("Enter a valid work email address."));
      return;
    }
    setResendBusy(true);
    setResendError(null);
    setResendMessage(null);
    try {
      const res = await resendVerificationEmail({ email: cleaned });
      setResendMessage(res.message);
    } catch (err) {
      setResendError(err);
    } finally {
      setResendBusy(false);
    }
  }

  return (
    <AuthLayout
      title="Email verification"
      subtitle="Confirming your verification link with CONVORA AI."
    >
      {status === "loading" ? <LoadingState label="Verifying your email..." /> : null}
      {status === "success" ? (
        <div className="space-y-4">
          <Alert variant="success" title="Email verified">
            Your email address has been verified. You can now sign in to your workspace.
          </Alert>
          <Link
            to="/login"
            className="inline-flex w-full items-center justify-center rounded-xl bg-[#6d28d9] px-4 py-2.5 text-sm font-semibold text-white shadow-xs transition hover:bg-[#5b21b6]"
          >
            Continue to sign in
          </Link>
        </div>
      ) : null}
      {status === "error" ? (
        <div className="space-y-4">
          <Alert error={error} />
          <form onSubmit={(e) => void onResendSubmit(e)} noValidate className="space-y-3 border-t border-[#e5ded1] pt-4">
            <p className="text-xs font-semibold text-[#221933]">
              Need a new verification link?
            </p>
            <p className="text-xs text-[#554c66]">
              Note: During Free Public Beta, Resend sandbox mode restricts outbound delivery to
              permitted test addresses.
            </p>
            {resendError ? <Alert error={resendError} /> : null}
            {resendMessage ? (
              <Alert variant="success" title="Verification link requested">
                {resendMessage}
              </Alert>
            ) : null}
            <Input
              label="Work email"
              type="email"
              autoComplete="email"
              placeholder="owner@company.com"
              value={resendEmail}
              onChange={(e) => setResendEmail(e.target.value)}
            />
            <Button type="submit" variant="secondary" isLoading={resendBusy} className="w-full">
              Resend verification email
            </Button>
          </form>
          <div className="flex justify-between text-sm">
            <Link to="/register" className="font-semibold text-[#6d28d9] hover:text-[#5b21b6] hover:underline">
              Register a new workspace
            </Link>
            <Link to="/login" className="font-medium text-[#554c66] hover:text-[#1c1726] hover:underline">
              Back to sign in
            </Link>
          </div>
        </div>
      ) : null}
    </AuthLayout>
  );
}
