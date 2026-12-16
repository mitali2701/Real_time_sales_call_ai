import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { Link } from "react-router-dom";
import { z } from "zod";
import {
  buildGitHubOAuthStartUrl,
  getAuthProviders,
  registerAccount,
  resendVerificationEmail,
} from "../api/endpoints";
import { Alert } from "../components/ui/Alert";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { PasswordStrengthMeter } from "../components/ui/PasswordStrengthMeter";
import { formatFriendlyError } from "../lib/aiErrors";
import { AuthLayout } from "./AuthLayout";

const registerSchema = z
  .object({
    organizationName: z
      .string()
      .trim()
      .min(2, "Organization name must be at least 2 characters.")
      .max(120, "Organization name must be under 120 characters."),
    industry: z.string().trim().max(80).optional(),
    email: z.string().trim().email("Enter a valid work email address."),
    password: z
      .string()
      .min(12, "Password must be at least 12 characters.")
      .max(128, "Password must be at most 128 characters."),
    confirmPassword: z.string(),
  })
  .refine((data) => data.password === data.confirmPassword, {
    message: "Passwords do not match.",
    path: ["confirmPassword"],
  });

type RegisterFormValues = z.infer<typeof registerSchema>;

export function RegisterPage() {
  const [submitError, setSubmitError] = useState<unknown>(null);
  const [confirmationMessage, setConfirmationMessage] = useState<string | null>(null);
  const [registeredEmail, setRegisteredEmail] = useState<string>("");
  const [resendBusy, setResendBusy] = useState(false);

  const providersQuery = useQuery({
    queryKey: ["auth", "providers"],
    queryFn: () => getAuthProviders(),
    retry: false,
    staleTime: 60_000,
  });
  const githubEnabled = Boolean(providersQuery.data?.github_oauth_enabled);
  const [resendError, setResendError] = useState<unknown>(null);
  const [resendMessage, setResendMessage] = useState<string | null>(null);

  const {
    register,
    control,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<RegisterFormValues>({
    resolver: zodResolver(registerSchema),
    defaultValues: {
      organizationName: "",
      industry: "general",
      email: "",
      password: "",
      confirmPassword: "",
    },
  });

  const watchedPassword = useWatch({ control, name: "password", defaultValue: "" });

  async function onSubmit(values: RegisterFormValues) {
    setSubmitError(null);
    try {
      const res = await registerAccount({
        email: values.email,
        password: values.password,
        organization_name: values.organizationName,
        industry: values.industry || "general",
      });
      setRegisteredEmail(values.email.trim());
      setConfirmationMessage(res.message);
    } catch (err) {
      setSubmitError(err);
    }
  }

  async function onResendClick() {
    if (!registeredEmail) {
      return;
    }
    setResendBusy(true);
    setResendError(null);
    setResendMessage(null);
    try {
      const res = await resendVerificationEmail({ email: registeredEmail });
      setResendMessage(res.message);
    } catch (err) {
      setResendError(err);
    } finally {
      setResendBusy(false);
    }
  }

  return (
    <AuthLayout
      title="Create your organization"
      subtitle="Start your CONVORA AI workspace with isolated tenant security."
      footer={
        <span>
          Already have an account?{" "}
          <Link to="/login" className="font-semibold text-[#6d28d9] hover:text-[#5b21b6] hover:underline">
            Sign in
          </Link>
        </span>
      }
    >
      {confirmationMessage ? (
        <div className="space-y-4">
          <Alert variant="success" title="Verify your email">
            {confirmationMessage}
          </Alert>
          <p className="text-sm text-[#554c66]">
            Open the verification link sent to your inbox before signing in.
          </p>
          <Alert variant="info" title="Free Beta email scope">
            During Free Public Beta, automated emails dispatch through Resend sandbox
            (<code>onboarding@resend.dev</code>), limited to permitted test recipients. Evaluators
            can also inspect workflows immediately via the{" "}
            <Link to="/demo" className="font-semibold underline">
              read-only Demo
            </Link>
            .
          </Alert>
          {resendError ? <Alert error={resendError} /> : null}
          {resendMessage ? (
            <Alert variant="info" title="Verification link resent">
              {resendMessage}
            </Alert>
          ) : null}
          <Button
            type="button"
            variant="secondary"
            isLoading={resendBusy}
            onClick={() => void onResendClick()}
            className="w-full"
          >
            Resend verification email
          </Button>
          <Link
            to="/login"
            className="inline-flex w-full items-center justify-center rounded-xl bg-[#6d28d9] px-4 py-2.5 text-sm font-semibold text-white shadow-xs transition hover:bg-[#5b21b6]"
          >
            Go to sign in
          </Link>
        </div>
      ) : (
        <div className="space-y-4">
          {githubEnabled ? (
            <div className="space-y-3 rounded-2xl border border-[#d9c7ff] bg-[#f4efff]/70 p-4">
              <div>
                <p className="text-xs font-bold tracking-wider text-[#5b21b6] uppercase">
                  Instant Zero-Cost Onboarding
                </p>
                <p className="mt-1 text-xs leading-relaxed text-[#3c344a]">
                  Continue with your verified GitHub primary email to skip Resend sandbox email
                  restrictions, then create your workspace inside.
                </p>
              </div>
              <a
                href={buildGitHubOAuthStartUrl({ next: "/dashboard", mode: "login" })}
                className="flex w-full items-center justify-center gap-2.5 rounded-xl border border-[#221933] bg-[#221933] px-4 py-2.5 text-sm font-semibold text-white shadow-2xs transition hover:bg-[#312549] focus:outline-2 focus:outline-offset-2 focus:outline-[#6d28d9]"
              >
                <svg className="h-4 w-4 shrink-0 fill-current" viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.084-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.605-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.645 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5.373-12-12-12" />
                </svg>
                Sign up with GitHub
              </a>
            </div>
          ) : null}
          <form onSubmit={(e) => void handleSubmit(onSubmit)(e)} noValidate className="space-y-4">
            <Alert variant="info" title="Free Public Beta email notice">
            Signup verification currently dispatches via Resend sandbox (
            <code>onboarding@resend.dev</code>) to permitted test addresses only.{" "}
            <Link to="/demo" className="font-semibold underline">
              Explore the interactive Demo
            </Link>{" "}
            anytime with no email verification required.
          </Alert>
          {submitError ? (
            <div className="space-y-2">
              <Alert error={submitError} />
              {formatFriendlyError(submitError).category === "email_unavailable" ? (
                <p className="text-xs text-[#554c66]">
                  Want to evaluate CONVORA AI right away?{" "}
                  <Link
                    to="/demo"
                    className="font-semibold text-[#6d28d9] hover:text-[#5b21b6] hover:underline"
                  >
                    Open the no-signup Interactive Demo
                  </Link>
                  .
                </p>
              ) : null}
            </div>
          ) : null}
          <Input
            label="Organization name"
            autoComplete="organization"
            placeholder="Acme Revenue Inc."
            error={errors.organizationName?.message}
            {...register("organizationName")}
          />
          <Input
            label="Industry"
            autoComplete="off"
            placeholder="saas"
            error={errors.industry?.message}
            {...register("industry")}
          />
          <Input
            label="Work email"
            type="email"
            autoComplete="email"
            placeholder="owner@company.com"
            error={errors.email?.message}
            {...register("email")}
          />
          <div className="space-y-2">
            <Input
              label="Password"
              type="password"
              autoComplete="new-password"
              hint="Use at least 12 characters with mixed character types."
              error={errors.password?.message}
              {...register("password")}
            />
            <PasswordStrengthMeter password={watchedPassword} />
          </div>
          <Input
            label="Confirm password"
            type="password"
            autoComplete="new-password"
            error={errors.confirmPassword?.message}
            {...register("confirmPassword")}
          />
            <Button type="submit" isLoading={isSubmitting} className="w-full">
              Create workspace
            </Button>
          </form>
        </div>
      )}
    </AuthLayout>
  );
}
