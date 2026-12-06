import { type FormEvent, useState } from "react";
import { useNavigate } from "react-router-dom";
import { z } from "zod";
import { createOrganization } from "../api/endpoints";
import { Alert } from "../components/ui/Alert";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { useAuth } from "../features/auth/auth-context";

const createOrgSchema = z.object({
  name: z.string().trim().min(2, "Organization name must be at least 2 characters.").max(120),
  industry: z.string().trim().max(80).optional(),
});

export function CreateOrgPage() {
  const { switchOrganization } = useAuth();
  const navigate = useNavigate();

  const [name, setName] = useState("");
  const [industry, setIndustry] = useState("general");
  const [fieldError, setFieldError] = useState<string | undefined>();
  const [submitError, setSubmitError] = useState<unknown>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setSubmitError(null);
    const parsed = createOrgSchema.safeParse({ name, industry });
    if (!parsed.success) {
      setFieldError(parsed.error.issues[0]?.message);
      return;
    }
    setFieldError(undefined);
    setIsSubmitting(true);
    try {
      const org = await createOrganization({
        name: parsed.data.name,
        industry: parsed.data.industry || "general",
      });
      await switchOrganization(org.id);
      navigate("/dashboard", { replace: true });
    } catch (err) {
      setSubmitError(err);
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <div className="mx-auto max-w-lg space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-900">Create Organization</h1>
        <p className="mt-1 text-sm text-slate-600">
          Provision a separate tenant workspace where you become the initial owner.
        </p>
      </div>
      <form
        onSubmit={(e) => void handleSubmit(e)}
        className="space-y-4 rounded-xl border border-slate-200 bg-white p-6"
      >
        {submitError ? <Alert error={submitError} /> : null}
        <Input
          label="Organization name"
          value={name}
          onChange={(e) => setName(e.target.value)}
          error={fieldError}
        />
        <Input
          label="Industry"
          value={industry}
          onChange={(e) => setIndustry(e.target.value)}
        />
        <Button type="submit" isLoading={isSubmitting}>
          Create and switch workspace
        </Button>
      </form>
    </div>
  );
}
