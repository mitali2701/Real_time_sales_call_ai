import { type FormEvent, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { z } from "zod";
import { Alert } from "../components/ui/Alert";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { useAuth } from "../features/auth/auth-context";
import { AuthLayout } from "./AuthLayout";

const loginSchema = z.object({
  email: z.string().trim().email("Enter a valid work email address."),
  password: z.string().min(1, "Enter your password."),
});

const mfaCodeSchema = z.object({
  code: z.string().trim().min(4, "Enter a 6-digit authenticator code or recovery code."),
});

export function LoginPage() {
  const { login, verifyMfa } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const redirectTarget =
    (location.state as { from?: string } | null)?.from ?? "/dashboard";

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [mfaStep, setMfaStep] = useState(false);
  const [mfaCode, setMfaCode] = useState("");
  const [fieldErrors, setFieldErrors] = useState<{
    email?: string;
    password?: string;
    code?: string;
  }>({});
  const [submitError, setSubmitError] = useState<unknown>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setSubmitError(null);
    const parsed = loginSchema.safeParse({ email, password });
    if (!parsed.success) {
      const nextErrors: { email?: string; password?: string } = {};
      for (const issue of parsed.error.issues) {
        if (issue.path[0] === "email") nextErrors.email = issue.message;
        if (issue.path[0] === "password") nextErrors.password = issue.message;
      }
      setFieldErrors(nextErrors);
      return;
    }
    setFieldErrors({});
    setIsSubmitting(true);
    try {
      const session = await login({ email: parsed.data.email, password: parsed.data.password });
      if (session.mfa_required) {
        setMfaStep(true);
        return;
      }
      navigate(redirectTarget, { replace: true });
    } catch (err) {
      setSubmitError(err);
    } finally {
      setIsSubmitting(false);
    }
  }

  async function handleMfaSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setSubmitError(null);
    const parsed = mfaCodeSchema.safeParse({ code: mfaCode });
    if (!parsed.success) {
      setFieldErrors({ code: parsed.error.issues[0]?.message });
      return;
    }
    setFieldErrors({});
    setIsSubmitting(true);
    try {
      await verifyMfa(parsed.data.code);
      navigate(redirectTarget, { replace: true });
    } catch (err) {
      setSubmitError(err);
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <AuthLayout
      title={mfaStep ? "Two-factor verification" : "Sign in to your workspace"}
      subtitle={
        mfaStep
          ? "Enter your 6-digit authenticator code or a single-use recovery code."
          : "Access your organization's conversation workspace."
      }
      footer={
        <span>
          New to CONVORA AI?{" "}
          <Link to="/register" className="font-semibold text-indigo-600 hover:text-indigo-700">
            Create an organization account
          </Link>
        </span>
      }
    >
      {mfaStep ? (
        <form onSubmit={(e) => void handleMfaSubmit(e)} noValidate className="space-y-4">
          {submitError ? <Alert error={submitError} /> : null}
          <Input
            label="Verification or recovery code"
            name="mfaCode"
            autoComplete="one-time-code"
            placeholder="123456 or ABCD-EFGH"
            value={mfaCode}
            onChange={(e) => setMfaCode(e.target.value)}
            error={fieldErrors.code}
          />
          <Button type="submit" isLoading={isSubmitting} className="w-full">
            Verify &amp; continue
          </Button>
          <Button
            variant="ghost"
            onClick={() => {
              setMfaStep(false);
              setMfaCode("");
              setSubmitError(null);
            }}
            className="w-full"
          >
            Back to password sign in
          </Button>
        </form>
      ) : (
        <form onSubmit={(e) => void handleSubmit(e)} noValidate className="space-y-4">
          {submitError ? <Alert error={submitError} /> : null}
          <Input
            label="Work email"
            type="email"
            name="email"
            autoComplete="email"
            placeholder="you@company.com"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            error={fieldErrors.email}
          />
          <Input
            label="Password"
            type="password"
            name="password"
            autoComplete="current-password"
            placeholder="Enter your password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            error={fieldErrors.password}
          />
          <div className="flex items-center justify-end">
            <Link
              to="/forgot-password"
              className="text-xs font-medium text-indigo-600 hover:text-indigo-700"
            >
              Forgot password?
            </Link>
          </div>
          <Button type="submit" isLoading={isSubmitting} className="w-full">
            Sign in
          </Button>
        </form>
      )}
    </AuthLayout>
  );
}
