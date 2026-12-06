import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { getActiveOrganization, updateActiveOrganization } from "../api/endpoints";
import { Alert } from "../components/ui/Alert";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { LoadingState } from "../components/ui/LoadingState";
import { useAuth } from "../features/auth/auth-context";
import { hasPermission } from "../lib/permissions";

const orgUpdateSchema = z.object({
  name: z.string().trim().min(2, "Organization name must be at least 2 characters.").max(200),
  industry: z.string().trim().min(2, "Industry must be at least 2 characters.").max(100),
});

type OrgUpdateValues = z.infer<typeof orgUpdateSchema>;

export function OrgSettingsPage() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const orgId = user?.active_org_id ?? "";
  const canEdit = hasPermission(user?.role, "org:write");
  const [saved, setSaved] = useState(false);

  const orgQuery = useQuery({
    queryKey: ["org", orgId, "profile"],
    queryFn: getActiveOrganization,
    enabled: Boolean(orgId),
  });

  const {
    register,
    reset,
    handleSubmit,
    formState: { errors },
  } = useForm<OrgUpdateValues>({
    resolver: zodResolver(orgUpdateSchema),
    defaultValues: { name: "", industry: "" },
  });

  useEffect(() => {
    if (orgQuery.data) {
      reset({ name: orgQuery.data.name, industry: orgQuery.data.industry });
    }
  }, [orgQuery.data, reset]);

  const updateMutation = useMutation({
    mutationFn: updateActiveOrganization,
    onSuccess: async () => {
      setSaved(true);
      await queryClient.invalidateQueries({ queryKey: ["org", orgId, "profile"] });
      await queryClient.invalidateQueries({ queryKey: ["user", user?.user_id, "orgs"] });
    },
  });

  if (orgQuery.isLoading) {
    return <LoadingState label="Loading organization profile..." />;
  }

  function onSubmit(values: OrgUpdateValues) {
    setSaved(false);
    updateMutation.mutate({ name: values.name, industry: values.industry });
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-xl font-bold text-slate-900">Organization Settings</h1>
          <p className="mt-1 text-sm text-slate-600">
            Configure organization details scoped to the active tenant.
          </p>
        </div>
        {orgQuery.data ? (
          <div className="flex items-center gap-2">
            <Badge tone="success">{orgQuery.data.status}</Badge>
            <Badge tone="neutral">Plan: {orgQuery.data.plan}</Badge>
          </div>
        ) : null}
      </div>

      {orgQuery.error ? (
        <Alert error={orgQuery.error} onRetry={() => void orgQuery.refetch()} />
      ) : null}
      {updateMutation.error ? <Alert error={updateMutation.error} /> : null}
      {saved ? (
        <Alert variant="success" title="Organization updated">
          Your changes have been saved.
        </Alert>
      ) : null}

      <form
        onSubmit={(e) => void handleSubmit(onSubmit)(e)}
        noValidate
        className="space-y-4 rounded-xl border border-slate-200 bg-white p-6"
      >
        <Input
          label="Organization name"
          disabled={!canEdit}
          error={errors.name?.message}
          {...register("name")}
        />
        <Input
          label="Industry"
          disabled={!canEdit}
          error={errors.industry?.message}
          {...register("industry")}
        />
        {canEdit ? (
          <Button type="submit" isLoading={updateMutation.isPending}>
            Save settings
          </Button>
        ) : (
          <p className="text-xs text-slate-500">
            Read-only access: only owners or admins can update organization profile fields.
          </p>
        )}
      </form>
    </div>
  );
}
