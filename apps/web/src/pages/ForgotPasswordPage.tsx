import { type FormEvent, useState } from "react";
import { Link } from "react-router-dom";
import { z } from "zod";
import { requestPasswordReset } from "../api/endpoints";
import { Alert } from "../components/ui/Alert";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { AuthLayout } from "./AuthLayout";

const forgotSchema = z.object({
  email: z.string().trim().email("Enter a valid work email address."),
});

export function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const [emailError, setEmailError] = useState<string | undefined>();
  const [submitError, setSubmitError] = useState<unknown>(null);
  const [sentMessage, setSentMessage] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setSubmitError(null);
    const parsed = forgotSchema.safeParse({ email });
    if (!parsed.success) {
      setEmailError(parsed.error.issues[0]?.message);
      return;
    }
    setEmailError(undefined);
    setIsSubmitting(true);
    try {
      const res = await requestPasswordReset({ email: parsed.data.email });
      setSentMessage(res.message);
    } catch (err) {
      setSubmitError(err);
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <AuthLayout
      title="Reset your password"
      subtitle="Enter your email address and we will send reset instructions if eligible."
      footer={
        <Link to="/login" className="font-semibold text-indigo-600 hover:text-indigo-700">
          Back to sign in
        </Link>
      }
    >
      {sentMessage ? (
        <Alert variant="success" title="Reset instructions sent">
          {sentMessage}
        </Alert>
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
            error={emailError}
          />
          <Button type="submit" isLoading={isSubmitting} className="w-full">
            Send reset link
          </Button>
        </form>
      )}
    </AuthLayout>
  );
}
