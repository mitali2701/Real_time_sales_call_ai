import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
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

type LoginFormValues = z.infer<typeof loginSchema>;
type MfaFormValues = z.infer<typeof mfaCodeSchema>;

export function LoginPage() {
  const { login, verifyMfa } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const redirectTarget =
    (location.state as { from?: string } | null)?.from ?? "/dashboard";

  const [mfaStep, setMfaStep] = useState(false);
  const [submitError, setSubmitError] = useState<unknown>(null);

  const loginForm = useForm<LoginFormValues>({
    resolver: zodResolver(loginSchema),
    defaultValues: { email: "", password: "" },
  });

  const mfaForm = useForm<MfaFormValues>({
    resolver: zodResolver(mfaCodeSchema),
    defaultValues: { code: "" },
  });

  async function onLoginSubmit(values: LoginFormValues) {
    setSubmitError(null);
    try {
      const session = await login({ email: values.email, password: values.password });
      if (session.mfa_required) {
        setMfaStep(true);
        return;
      }
      navigate(redirectTarget, { replace: true });
    } catch (err) {
      setSubmitError(err);
    }
  }

  async function onMfaSubmit(values: MfaFormValues) {
    setSubmitError(null);
    try {
      await verifyMfa(values.code);
      navigate(redirectTarget, { replace: true });
    } catch (err) {
      setSubmitError(err);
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
          <Link to="/register" className="font-semibold text-[#6d28d9] hover:text-[#5b21b6] hover:underline">
            Create an organization account
          </Link>
        </span>
      }
    >
      {mfaStep ? (
        <form onSubmit={(e) => void mfaForm.handleSubmit(onMfaSubmit)(e)} noValidate className="space-y-4">
          {submitError ? <Alert error={submitError} /> : null}
          <Input
            key="mfa-code-input"
            label="Verification or recovery code"
            autoComplete="one-time-code"
            placeholder="123456 or ABCD-EFGH"
            error={mfaForm.formState.errors.code?.message}
            {...mfaForm.register("code")}
          />
          <Button type="submit" isLoading={mfaForm.formState.isSubmitting} className="w-full">
            Verify &amp; continue
          </Button>
          <Button
            variant="ghost"
            onClick={() => {
              setMfaStep(false);
              mfaForm.reset();
              setSubmitError(null);
            }}
            className="w-full"
          >
            Back to password sign in
          </Button>
        </form>
      ) : (
        <form onSubmit={(e) => void loginForm.handleSubmit(onLoginSubmit)(e)} noValidate className="space-y-4">
          {submitError ? <Alert error={submitError} /> : null}
          <Input
            key="login-email-input"
            label="Work email"
            type="email"
            autoComplete="email"
            placeholder="you@company.com"
            error={loginForm.formState.errors.email?.message}
            {...loginForm.register("email")}
          />
          <Input
            label="Password"
            type="password"
            autoComplete="current-password"
            placeholder="Enter your password"
            error={loginForm.formState.errors.password?.message}
            {...loginForm.register("password")}
          />
          <div className="flex items-center justify-end">
            <Link
              to="/forgot-password"
              className="text-xs font-semibold text-[#6d28d9] hover:text-[#5b21b6] hover:underline"
            >
              Forgot password?
            </Link>
          </div>
          <Button type="submit" isLoading={loginForm.formState.isSubmitting} className="w-full">
            Sign in
          </Button>
        </form>
      )}
    </AuthLayout>
  );
}
