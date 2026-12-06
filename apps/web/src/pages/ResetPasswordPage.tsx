import { type FormEvent, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { z } from "zod";
import { confirmPasswordReset } from "../api/endpoints";
import { Alert } from "../components/ui/Alert";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { AuthLayout } from "./AuthLayout";

const resetSchema = z
  .object({
    password: z
      .string()
      .min(12, "Password must be at least 12 characters.")
      .max(128, "Password must be at most 128 characters."),
    confirmPassword: z.string(),
  })
  .refine((v) => v.password === v.confirmPassword, {
    message: "Passwords do not match.",
    path: ["confirmPassword"],
  });

export function ResetPasswordPage() {
  const [searchParams] = useSearchParams();
  const token = (searchParams.get("token") ?? "").trim();

  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [submitError, setSubmitError] = useState<unknown>(null);
  const [doneMessage, setDoneMessage] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setSubmitError(null);
    if (!token) {
      setSubmitError(new Error("Missing password reset token in URL."));
      return;
    }
    const parsed = resetSchema.safeParse({ password, confirmPassword });
    if (!parsed.success) {
      const next: Record<string, string> = {};
      for (const issue of parsed.error.issues) {
        const key = String(issue.path[0] ?? "form");
        if (!next[key]) next[key] = issue.message;
      }
      setFieldErrors(next);
      return;
    }
    setFieldErrors({});
    setIsSubmitting(true);
    try {
      const res = await confirmPasswordReset({
        token,
        new_password: parsed.data.password,
      });
      setDoneMessage(res.message);
    } catch (err) {
      setSubmitError(err);
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <AuthLayout
      title="Choose a new password"
      subtitle="All active sessions will be signed out after your password is updated."
    >
      {doneMessage ? (
        <div className="space-y-4">
          <Alert variant="success" title="Password updated">
            {doneMessage}
          </Alert>
          <Link
            to="/login"
            className="inline-flex w-full items-center justify-center rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
          >
            Sign in with new password
          </Link>
        </div>
      ) : (
        <form onSubmit={(e) => void handleSubmit(e)} noValidate className="space-y-4">
          {!token ? (
            <Alert variant="warning" title="Missing token">
              The reset link is incomplete. Request a new password reset email.
            </Alert>
          ) : null}
          {submitError ? <Alert error={submitError} /> : null}
          <Input
            label="New password"
            type="password"
            name="password"
            autoComplete="new-password"
            hint="Use at least 12 characters."
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            error={fieldErrors.password}
          />
          <Input
            label="Confirm new password"
            type="password"
            name="confirmPassword"
            autoComplete="new-password"
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
            error={fieldErrors.confirmPassword}
          />
          <Button type="submit" isLoading={isSubmitting} disabled={!token} className="w-full">
            Update password
          </Button>
        </form>
      )}
    </AuthLayout>
  );
}
