import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useEffect, useState } from "react";
import { getActiveOrganization, updateActiveOrganization } from "../api/endpoints";
import { Alert } from "../components/ui/Alert";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { LoadingState } from "../components/ui/LoadingState";
import { useAuth } from "../features/auth/auth-context";
import { hasPermission } from "../lib/permissions";

export function OrgSettingsPage() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const orgId = user?.active_org_id ?? "";
  const canEdit = hasPermission(user?.role, "org:write");

  const orgQuery = useQuery({
    queryKey: ["org", orgId, "profile"],
    queryFn: getActiveOrganization,
    enabled: Boolean(orgId),
  });

  const [name, setName] = useState("");
  const [industry, setIndustry] = useState("");
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    if (orgQuery.data) {
      setName(orgQuery.data.name);
      setIndustry(orgQuery.data.industry);
    }
  }, [orgQuery.data]);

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

  function handleSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setSaved(false);
    updateMutation.mutate({ name: name.trim(), industry: industry.trim() });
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

      {orgQuery.error ? <Alert error={orgQuery.error} /> : null}
      {updateMutation.error ? <Alert error={updateMutation.error} /> : null}
      {saved ? (
        <Alert variant="success" title="Organization updated">
          Your changes have been saved.
        </Alert>
      ) : null}

      <form
        onSubmit={handleSubmit}
        className="space-y-4 rounded-xl border border-slate-200 bg-white p-6"
      >
        <Input
          label="Organization name"
          value={name}
          disabled={!canEdit}
          onChange={(e) => setName(e.target.value)}
        />
        <Input
          label="Industry"
          value={industry}
          disabled={!canEdit}
          onChange={(e) => setIndustry(e.target.value)}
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
