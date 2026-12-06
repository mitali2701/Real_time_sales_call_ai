import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { verifyEmailToken } from "../api/endpoints";
import { Alert } from "../components/ui/Alert";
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
            className="inline-flex w-full items-center justify-center rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
          >
            Continue to sign in
          </Link>
        </div>
      ) : null}
      {status === "error" ? (
        <div className="space-y-4">
          <Alert error={error} />
          <div className="flex justify-between text-sm">
            <Link to="/register" className="font-medium text-indigo-600 hover:text-indigo-700">
              Register a new workspace
            </Link>
            <Link to="/login" className="font-medium text-slate-600 hover:text-slate-900">
              Back to sign in
            </Link>
          </div>
        </div>
      ) : null}
    </AuthLayout>
  );
}
