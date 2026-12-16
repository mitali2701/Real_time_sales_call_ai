import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { z } from "zod";
import { buildGitHubOAuthStartUrl, getAuthProviders } from "../api/endpoints";
import { Alert } from "../components/ui/Alert";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { useAuth } from "../features/auth/auth-context";
import { AuthLayout } from "./AuthLayout";

const OAUTH_ERROR_MESSAGES: Record<string, string> = {
  oauth_unconfigured: "GitHub sign-in is not enabled on this environment yet.",
  invalid_state: "Your GitHub sign-in session expired or did not match. Please start again.",
  access_denied: "GitHub authorization was cancelled before completion.",
  unverified_email:
    "Your GitHub account needs a verified primary email address to sign in to CONVORA AI.",
  account_exists_use_password:
    "An account with that email already exists. Sign in with your password first, then link GitHub in Security Settings.",
  account_inactive: "This user account is currently inactive. Contact your organization owner.",
  account_mismatch: "This GitHub identity is already linked to a different CONVORA AI account.",
  oauth_failed: "GitHub sign-in could not be completed. Please try again.",
};

function sanitizeNextPath(raw: string | null): string | null {
  if (!raw) return null;
  if (!raw.startsWith("/") || raw.startsWith("//")) return null;
  return raw;
}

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
  const [searchParams] = useSearchParams();
  const safeNextParam = sanitizeNextPath(searchParams.get("next"));
  const redirectTarget =
    (location.state as { from?: string } | null)?.from ?? safeNextParam ?? "/dashboard";

  const oauthErrorCode = searchParams.get("oauth_error");
  const oauthErrorMessage = oauthErrorCode
    ? OAUTH_ERROR_MESSAGES[oauthErrorCode] ?? OAUTH_ERROR_MESSAGES.oauth_failed
    : null;
  const oauthMfaRequired = searchParams.get("mfa") === "required";

  const [mfaStep, setMfaStep] = useState(oauthMfaRequired);
  const [submitError, setSubmitError] = useState<unknown>(null);

  const providersQuery = useQuery({
    queryKey: ["auth", "providers"],
    queryFn: () => getAuthProviders(),
    retry: false,
    staleTime: 60_000,
  });
  const githubEnabled = Boolean(providersQuery.data?.github_oauth_enabled);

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
        <div className="space-y-4">
          {oauthErrorMessage ? (
            <Alert variant="warning" title="GitHub sign-in notice">
              {oauthErrorMessage}
            </Alert>
          ) : null}
          {githubEnabled ? (
            <>
              <a
                href={buildGitHubOAuthStartUrl({ next: redirectTarget, mode: "login" })}
                className="flex w-full items-center justify-center gap-2.5 rounded-xl border border-[#221933] bg-[#221933] px-4 py-2.5 text-sm font-semibold text-white shadow-2xs transition hover:bg-[#312549] focus:outline-2 focus:outline-offset-2 focus:outline-[#6d28d9]"
              >
                <svg className="h-4 w-4 shrink-0 fill-current" viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12" />
                </svg>
                Continue with GitHub
              </a>
              <div className="relative flex items-center py-1">
                <div className="grow border-t border-[#e5ded1]" />
                <span className="mx-3 shrink-0 text-[11px] font-semibold tracking-wider text-[#716784] uppercase">
                  or sign in with email
                </span>
                <div className="grow border-t border-[#e5ded1]" />
              </div>
            </>
          ) : null}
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
        </div>
      )}
    </AuthLayout>
  );
}
