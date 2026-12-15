import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { Link } from "react-router-dom";
import { z } from "zod";
import { registerAccount, resendVerificationEmail } from "../api/endpoints";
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
      )}
    </AuthLayout>
  );
}
