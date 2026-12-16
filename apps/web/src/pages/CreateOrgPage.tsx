import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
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

type CreateOrgValues = z.infer<typeof createOrgSchema>;

export function CreateOrgPage() {
  const { switchOrganization } = useAuth();
  const navigate = useNavigate();
  const [submitError, setSubmitError] = useState<unknown>(null);

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<CreateOrgValues>({
    resolver: zodResolver(createOrgSchema),
    defaultValues: { name: "", industry: "general" },
  });

  async function onSubmit(values: CreateOrgValues) {
    setSubmitError(null);
    try {
      const org = await createOrganization({
        name: values.name,
        industry: values.industry || "general",
      });
      await switchOrganization(org.id);
      navigate("/dashboard", { replace: true });
    } catch (err) {
      setSubmitError(err);
    }
  }

  return (
    <div className="mx-auto max-w-lg space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-[#1c1726]">Create Organization</h1>
        <p className="mt-1 text-sm text-[#574f66]">
          Provision a separate tenant workspace where you become the initial owner.
        </p>
      </div>
      <form
        onSubmit={(e) => void handleSubmit(onSubmit)(e)}
        noValidate
        className="space-y-4 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs"
      >
        {submitError ? <Alert error={submitError} /> : null}
        <Input
          label="Organization name"
          error={errors.name?.message}
          {...register("name")}
        />
        <Input
          label="Industry"
          error={errors.industry?.message}
          {...register("industry")}
        />
        <Button type="submit" isLoading={isSubmitting}>
          Create and switch workspace
        </Button>
      </form>
    </div>
  );
}
