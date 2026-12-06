import { type FormEvent, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { acceptOrgInvitation, rejectOrgInvitation } from "../api/endpoints";
import { Alert } from "../components/ui/Alert";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { useAuth } from "../features/auth/auth-context";
import { AuthLayout } from "./AuthLayout";

export function AcceptInvitePage() {
  const [searchParams] = useSearchParams();
  const token = (searchParams.get("token") ?? "").trim();
  const navigate = useNavigate();
  const { isAuthenticated, refreshUser } = useAuth();

  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [declined, setDeclined] = useState(false);
  const [isBusy, setIsBusy] = useState(false);

  async function handleAccept(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setError(null);
    if (!token) {
      setError(new Error("Missing invitation token in URL."));
      return;
    }
    setIsBusy(true);
    try {
      await acceptOrgInvitation({
        token,
        password: password.trim().length > 0 ? password : undefined,
      });
      await refreshUser();
      navigate("/dashboard", { replace: true });
    } catch (err) {
      setError(err);
    } finally {
      setIsBusy(false);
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
      title="Organization invitation"
      subtitle="Accept or decline access to a CONVORA AI organization."
    >
      {declined ? (
        <div className="space-y-4">
          <Alert variant="info" title="Invitation declined">
            The invitation has been declined and cannot be reused.
          </Alert>
          <Link to="/login" className="text-sm font-medium text-indigo-600 hover:text-indigo-700">
            Return to sign in
          </Link>
        </div>
      ) : (
        <form onSubmit={(e) => void handleAccept(e)} className="space-y-4">
          {error ? <Alert error={error} /> : null}
          <Input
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
