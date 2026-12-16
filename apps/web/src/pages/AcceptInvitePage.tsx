import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { z } from "zod";
import { acceptOrgInvitation, rejectOrgInvitation } from "../api/endpoints";
import { Alert } from "../components/ui/Alert";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { useAuth } from "../features/auth/auth-context";
import { AuthLayout } from "./AuthLayout";

const mfaSchema = z.object({
  code: z.string().trim().min(4, "Enter your 6-digit authenticator code or recovery code."),
});

type MfaFormValues = z.infer<typeof mfaSchema>;

export function AcceptInvitePage() {
  const [searchParams] = useSearchParams();
  const token = (searchParams.get("token") ?? "").trim();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const { isAuthenticated, refreshUser, verifyMfa } = useAuth();

  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [declined, setDeclined] = useState(false);
  const [isBusy, setIsBusy] = useState(false);
  const [mfaStep, setMfaStep] = useState(false);

  const mfaForm = useForm<MfaFormValues>({
    resolver: zodResolver(mfaSchema),
    defaultValues: { code: "" },
  });

  async function handleAccept(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    if (!token) {
      setError(new Error("Missing invitation token in URL."));
      return;
    }
    setIsBusy(true);
    try {
      const session = await acceptOrgInvitation({
        token,
        password: password.trim().length > 0 ? password : undefined,
      });
      if (session.mfa_required) {
        setMfaStep(true);
        return;
      }
      queryClient.removeQueries({
        predicate: (q) => !(q.queryKey.length === 2 && q.queryKey[0] === "auth" && q.queryKey[1] === "me"),
      });
      await refreshUser();
      await queryClient.invalidateQueries({ queryKey: ["user"] });
      navigate("/dashboard", { replace: true });
    } catch (err) {
      setError(err);
    } finally {
      setIsBusy(false);
    }
  }

  async function onMfaSubmit(values: MfaFormValues) {
    setError(null);
    try {
      await verifyMfa(values.code);
      navigate("/dashboard", { replace: true });
    } catch (err) {
      setError(err);
    }
  }

  async function handleDecline() {
    setError(null);
    if (!token) return;
    setIsBusy(true);
    try {
      await rejectOrgInvitation({ token });
      setDeclined(true);
    } catch (err) {
      setError(err);
    } finally {
      setIsBusy(false);
    }
  }

  return (
    <AuthLayout
      title={mfaStep ? "Two-factor verification" : "Organization invitation"}
      subtitle={
        mfaStep
          ? "Complete second-factor verification to activate your invited workspace session."
          : "Accept or decline access to a CONVORA AI organization."
      }
    >
      {declined ? (
        <div className="space-y-4">
          <Alert variant="info" title="Invitation declined">
            The invitation has been declined and cannot be reused.
          </Alert>
          <Link to="/login" className="text-sm font-semibold text-[#6d28d9] hover:text-[#5b21b6] hover:underline">
            Return to sign in
          </Link>
        </div>
      ) : mfaStep ? (
        <form
          onSubmit={(e) => void mfaForm.handleSubmit(onMfaSubmit)(e)}
          noValidate
          className="space-y-4"
        >
          {error ? <Alert error={error} /> : null}
          <Input
            key="invite-mfa-code"
            label="Verification or recovery code"
            autoComplete="one-time-code"
            placeholder="123456 or ABCD-EFGH"
            error={mfaForm.formState.errors.code?.message}
            {...mfaForm.register("code")}
          />
          <Button type="submit" isLoading={mfaForm.formState.isSubmitting} className="w-full">
            Verify &amp; enter workspace
          </Button>
        </form>
      ) : (
        <form onSubmit={(e) => void handleAccept(e)} className="space-y-4">
          {!token ? (
            <Alert variant="warning" title="Missing invitation link token">
              Open the full invitation link from your email, or request a new invite from your
              organization administrator.
            </Alert>
          ) : null}
          {error ? <Alert error={error} /> : null}
          <Input
            key="invite-password"
            label={isAuthenticated ? "Password (optional if already signed in)" : "Set account password"}
            type="password"
            name="password"
            autoComplete="new-password"
            hint="New accounts require at least 12 characters. Existing accounts enter their password."
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          <div className="flex gap-3">
            <Button type="submit" isLoading={isBusy} disabled={!token} className="flex-1">
              Accept invitation
            </Button>
            <Button
              variant="secondary"
              disabled={!token || isBusy}
              onClick={() => void handleDecline()}
            >
              Decline
            </Button>
          </div>
        </form>
      )}
    </AuthLayout>
  );
}
