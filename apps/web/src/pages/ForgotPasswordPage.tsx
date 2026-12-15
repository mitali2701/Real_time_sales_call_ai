import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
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

type ForgotFormValues = z.infer<typeof forgotSchema>;

export function ForgotPasswordPage() {
  const [submitError, setSubmitError] = useState<unknown>(null);
  const [sentMessage, setSentMessage] = useState<string | null>(null);

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<ForgotFormValues>({
    resolver: zodResolver(forgotSchema),
    defaultValues: { email: "" },
  });

  async function onSubmit(values: ForgotFormValues) {
    setSubmitError(null);
    try {
      const res = await requestPasswordReset({ email: values.email });
      setSentMessage(res.message);
    } catch (err) {
      setSubmitError(err);
    }
  }

  return (
    <AuthLayout
      title="Reset your password"
      subtitle="Enter your email address and we will send reset instructions if eligible."
      footer={
        <Link to="/login" className="font-semibold text-[#6d28d9] hover:text-[#5b21b6] hover:underline">
          Back to sign in
        </Link>
      }
    >
      {sentMessage ? (
        <Alert variant="success" title="Reset instructions requested">
          {sentMessage}
        </Alert>
      ) : (
        <form onSubmit={(e) => void handleSubmit(onSubmit)(e)} noValidate className="space-y-4">
          <p className="text-xs text-[#554c66]">
            During Free Public Beta, password reset emails use Resend sandbox delivery and reach
            permitted test addresses only.
          </p>
          {submitError ? <Alert error={submitError} /> : null}
          <Input
            label="Work email"
            type="email"
            autoComplete="email"
            placeholder="you@company.com"
            error={errors.email?.message}
            {...register("email")}
          />
          <Button type="submit" isLoading={isSubmitting} className="w-full">
            Send reset link
          </Button>
        </form>
      )}
    </AuthLayout>
  );
}
