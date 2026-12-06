import { type FormEvent, useState } from "react";
import { Link } from "react-router-dom";
import { z } from "zod";
import { registerAccount } from "../api/endpoints";
import { Alert } from "../components/ui/Alert";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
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

export function RegisterPage() {
  const [organizationName, setOrganizationName] = useState("");
  const [industry, setIndustry] = useState("general");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [submitError, setSubmitError] = useState<unknown>(null);
  const [confirmationMessage, setConfirmationMessage] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setSubmitError(null);
    const parsed = registerSchema.safeParse({
      organizationName,
      industry,
      email,
      password,
      confirmPassword,
    });
    if (!parsed.success) {
      const nextErrors: Record<string, string> = {};
      for (const issue of parsed.error.issues) {
        const key = String(issue.path[0] ?? "form");
        if (!nextErrors[key]) nextErrors[key] = issue.message;
      }
      setFieldErrors(nextErrors);
      return;
    }
    setFieldErrors({});
    setIsSubmitting(true);
    try {
      const res = await registerAccount({
        email: parsed.data.email,
        password: parsed.data.password,
        organization_name: parsed.data.organizationName,
        industry: parsed.data.industry || "general",
      });
      setConfirmationMessage(res.message);
    } catch (err) {
      setSubmitError(err);
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <AuthLayout
      title="Create your organization"
      subtitle="Start your CONVORA AI workspace with isolated tenant security."
      footer={
        <span>
          Already have an account?{" "}
          <Link to="/login" className="font-semibold text-indigo-600 hover:text-indigo-700">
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
          <p className="text-sm text-slate-600">
            Open the verification link sent to your inbox before signing in.
          </p>
          <Link
            to="/login"
            className="inline-flex w-full items-center justify-center rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
          >
            Go to sign in
          </Link>
        </div>
      ) : (
        <form onSubmit={(e) => void handleSubmit(e)} noValidate className="space-y-4">
          {submitError ? <Alert error={submitError} /> : null}
          <Input
            label="Organization name"
            name="organizationName"
            placeholder="Acme Revenue Inc."
            value={organizationName}
            onChange={(e) => setOrganizationName(e.target.value)}
            error={fieldErrors.organizationName}
          />
          <Input
            label="Industry"
            name="industry"
            placeholder="saas"
            value={industry}
            onChange={(e) => setIndustry(e.target.value)}
            error={fieldErrors.industry}
          />
          <Input
            label="Work email"
            type="email"
            name="email"
            autoComplete="email"
            placeholder="owner@company.com"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            error={fieldErrors.email}
          />
          <Input
            label="Password"
            type="password"
            name="password"
            autoComplete="new-password"
            hint="Use at least 12 characters with mixed character types."
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            error={fieldErrors.password}
          />
          <Input
            label="Confirm password"
            type="password"
            name="confirmPassword"
            autoComplete="new-password"
            value={confirmPassword}
            onChange={(e) => setConfirmPassword(e.target.value)}
            error={fieldErrors.confirmPassword}
          />
          <Button type="submit" isLoading={isSubmitting} className="w-full">
            Create workspace
          </Button>
        </form>
      )}
    </AuthLayout>
  );
}
