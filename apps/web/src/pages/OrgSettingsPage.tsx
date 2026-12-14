import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Building2 } from "lucide-react";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import {
  applyOrgTemplate,
  getActiveOrganization,
  getActiveOrgTemplate,
  listIndustryTemplates,
  updateActiveOrganization,
} from "../api/endpoints";
import { Alert } from "../components/ui/Alert";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { LoadingState } from "../components/ui/LoadingState";
import { PageHeader } from "../components/ui/PageHeader";
import { Link } from "react-router-dom";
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
  const [templateSaved, setTemplateSaved] = useState<string | null>(null);
  const [selectedSlug, setSelectedSlug] = useState("");
  const [preserveOverrides, setPreserveOverrides] = useState(true);

  const orgQuery = useQuery({
    queryKey: ["org", orgId, "profile"],
    queryFn: getActiveOrganization,
    enabled: Boolean(orgId),
  });

  const templatesQuery = useQuery({
    queryKey: ["industry-templates"],
    queryFn: listIndustryTemplates,
    enabled: Boolean(orgId),
  });

  const orgTemplateQuery = useQuery({
    queryKey: ["org", orgId, "template"],
    queryFn: getActiveOrgTemplate,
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

  const [prevOrgId, setPrevOrgId] = useState(orgId);
  if (prevOrgId !== orgId) {
    setPrevOrgId(orgId);
    setSaved(false);
    setTemplateSaved(null);
  }

  const templateSlugFromServer = orgTemplateQuery.data?.template_slug ?? null;
  const [prevTemplateSlug, setPrevTemplateSlug] = useState(templateSlugFromServer);
  if (prevTemplateSlug !== templateSlugFromServer) {
    setPrevTemplateSlug(templateSlugFromServer);
    if (templateSlugFromServer) {
      setSelectedSlug(templateSlugFromServer);
    }
  }

  const updateMutation = useMutation({
    mutationFn: updateActiveOrganization,
    onSuccess: async () => {
      setSaved(true);
      await queryClient.invalidateQueries({ queryKey: ["org", orgId, "profile"] });
      await queryClient.invalidateQueries({ queryKey: ["user", user?.user_id, "orgs"] });
    },
  });

  const applyTemplateMutation = useMutation({
    mutationFn: applyOrgTemplate,
    onSuccess: async (updated) => {
      setTemplateSaved(`${updated.template_slug} v${updated.template_version}`);
      await queryClient.invalidateQueries({ queryKey: ["org", orgId, "template"] });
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
      <PageHeader
        eyebrow="Workspace Governance"
        title="Organization Settings"
        subtitle="Configure organization details scoped to the active tenant."
        icon={Building2}
        tone="plum"
        breadcrumbs={[{ label: "Workspace", to: "/dashboard" }, { label: "Organization" }]}
        badges={
          orgQuery.data ? (
            <div className="flex items-center gap-2">
              <Badge tone="teal">{orgQuery.data.status}</Badge>
              <Badge tone="plum">Plan: {orgQuery.data.plan}</Badge>
            </div>
          ) : null
        }
      />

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
        className="space-y-4 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs"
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
          <p className="text-xs text-[#554c66]">
            Read-only access: only owners or admins can update organization profile fields.
          </p>
        )}
      </form>

      <section
        aria-label="Industry Template Configuration"
        className="space-y-4 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-lg font-bold text-[#1c1726]">
              Industry Template &amp; Snapshot
            </h2>
            <p className="mt-1 text-xs text-[#554c66]">
              Tenant settings store an isolated snapshot copied from the global catalogue.
            </p>
          </div>
          {orgTemplateQuery.data ? (
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone="brand">
                {orgTemplateQuery.data.effective_template.name} (v
                {orgTemplateQuery.data.template_version})
              </Badge>
              <Badge
                tone={
                  orgTemplateQuery.data.effective_template.support_class === "class_a"
                    ? "success"
                    : "neutral"
                }
              >
                {orgTemplateQuery.data.effective_template.support_class === "class_a"
                  ? "Class A — Full"
                  : "Class B — Seeded"}
              </Badge>
              {orgTemplateQuery.data.upgrade_available ? (
                <Badge tone="warning">
                  Upgrade available: v{orgTemplateQuery.data.latest_available_version}
                </Badge>
              ) : null}
            </div>
          ) : null}
        </div>

        {orgTemplateQuery.isLoading ? (
          <LoadingState label="Loading active industry template..." />
        ) : null}
        {orgTemplateQuery.error ? (
          <Alert error={orgTemplateQuery.error} onRetry={() => void orgTemplateQuery.refetch()} />
        ) : null}
        {templatesQuery.error ? <Alert error={templatesQuery.error} /> : null}
        {applyTemplateMutation.error ? <Alert error={applyTemplateMutation.error} /> : null}

        {templateSaved ? (
          <Alert variant="success" title="Industry template applied">
            Active tenant snapshot updated to {templateSaved}.
          </Alert>
        ) : null}

        {orgTemplateQuery.data?.effective_template.compliance_notice ? (
          <Alert variant="warning" title="Regulated Vertical Notice">
            {orgTemplateQuery.data.effective_template.compliance_notice}
          </Alert>
        ) : null}

        {orgTemplateQuery.data?.effective_template.disclaimers.length ? (
          <div className="space-y-2" aria-label="Active Template Disclaimers">
            {orgTemplateQuery.data.effective_template.disclaimers.map((item) => (
              <Alert
                key={item.code}
                variant={item.severity === "compliance" || item.severity === "warning" ? "warning" : "info"}
                title={`Disclaimer (${item.code})`}
              >
                {item.text}
              </Alert>
            ))}
          </div>
        ) : null}

        {templatesQuery.data && orgTemplateQuery.data ? (
          <div className="space-y-4">
            <div className="grid gap-3 md:grid-cols-2">
              <div>
                <label className="block text-sm font-semibold text-[#221933]">
                  <span>Industry template selector</span>
                  <select
                    id="org-template-selector"
                    name="templateSlug"
                    aria-label="Industry template selector"
                    className="mt-1 block w-full rounded-lg border border-[#d4cab9] bg-[#fffdf9] px-3 py-2 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9] disabled:bg-[#f3efe8]"
                    disabled={!canEdit || applyTemplateMutation.isPending}
                    value={selectedSlug || orgTemplateQuery.data.template_slug}
                    onChange={(e) => {
                      setTemplateSaved(null);
                      setSelectedSlug(e.target.value);
                    }}
                  >
                    {templatesQuery.data.map((tpl) => (
                      <option key={`${tpl.slug}-${tpl.version}`} value={tpl.slug}>
                        {tpl.name} ({tpl.support_class === "class_a" ? "Class A" : "Class B"} — v
                        {tpl.version}, {tpl.product_field_count} fields)
                      </option>
                    ))}
                  </select>
                </label>
                {(() => {
                  const activeSelection = templatesQuery.data.find(
                    (item) => item.slug === (selectedSlug || orgTemplateQuery.data.template_slug),
                  );
                  if (!activeSelection) {
                    return null;
                  }
                  return (
                    <div className="mt-2 space-y-1 text-xs text-[#554c66]">
                      <p>{activeSelection.description}</p>
                      {activeSelection.compliance_notice ? (
                        <p className="font-medium text-[#b45309]">
                          Compliance Notice: {activeSelection.compliance_notice}
                        </p>
                      ) : null}
                    </div>
                  );
                })()}
              </div>

              <div className="flex flex-col justify-end gap-2">
                <label className="inline-flex items-center gap-2 text-xs text-[#3c344a]">
                  <input
                    id="org-preserve-overrides"
                    name="preserveOverrides"
                    type="checkbox"
                    checked={preserveOverrides}
                    disabled={!canEdit || applyTemplateMutation.isPending}
                    onChange={(e) => setPreserveOverrides(e.target.checked)}
                    className="h-4 w-4 rounded border-[#d4cab9] accent-[#6d28d9]"
                  />
                  Preserve existing custom overrides when applying/upgrading
                </label>
                {canEdit ? (
                  <div className="flex flex-wrap gap-2">
                    <Button
                      type="button"
                      isLoading={applyTemplateMutation.isPending}
                      onClick={() => {
                        setTemplateSaved(null);
                        applyTemplateMutation.mutate({
                          slug: selectedSlug || orgTemplateQuery.data.template_slug,
                          preserve_overrides: preserveOverrides,
                        });
                      }}
                    >
                      Apply industry template
                    </Button>
                    {orgTemplateQuery.data.upgrade_available ? (
                      <Button
                        type="button"
                        variant="secondary"
                        isLoading={applyTemplateMutation.isPending}
                        onClick={() => {
                          setTemplateSaved(null);
                          applyTemplateMutation.mutate({
                            slug: orgTemplateQuery.data.template_slug,
                            version: orgTemplateQuery.data.latest_available_version,
                            preserve_overrides: true,
                          });
                        }}
                      >
                        Upgrade snapshot to v{orgTemplateQuery.data.latest_available_version}
                      </Button>
                    ) : null}
                  </div>
                ) : (
                  <p className="text-xs text-[#554c66]">
                    Read-only access: only owners or admins can apply or upgrade industry templates.
                  </p>
                )}
              </div>
            </div>

            <div>
              <h3 className="text-sm font-bold text-[#221933]">
                Active Product Schema Preview (
                {Object.keys(orgTemplateQuery.data.effective_product_schema.properties).length}{" "}
                fields)
              </h3>
              <ul className="mt-2 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                {Object.entries(orgTemplateQuery.data.effective_product_schema.properties).map(
                  ([key, prop]) => {
                    const isRequired =
                      orgTemplateQuery.data.effective_product_schema.required.includes(key);
                    return (
                      <li
                        key={key}
                        className="rounded-xl border border-[#e5ded1] bg-[#faf8f5] px-3 py-2 text-xs"
                      >
                        <div className="flex items-center justify-between gap-2 font-semibold text-[#1c1726]">
                          <span>{prop.title || key}</span>
                          <span className="text-[11px] uppercase text-[#554c66]">
                            {prop.type}
                            {isRequired ? " • required" : ""}
                          </span>
                        </div>
                        {prop.enum?.length ? (
                          <p className="mt-1 text-[11px] text-[#554c66]">
                            Options: {prop.enum.join(", ")}
                          </p>
                        ) : null}
                      </li>
                    );
                  },
                )}
              </ul>
            </div>

            <div className="flex flex-wrap gap-3 rounded-xl border border-[#e5ded1] bg-[#faf8f5] px-3 py-2.5 text-xs text-[#3c344a]">
              <Link to="/onboarding" className="font-semibold text-[#6d28d9] hover:text-[#5b21b6] hover:underline">
                Open 7-Step Business Onboarding Wizard
              </Link>
              <span>•</span>
              <Link to="/products" className="font-semibold text-[#6d28d9] hover:text-[#5b21b6] hover:underline">
                Open Products &amp; Offers Catalogue
              </Link>
            </div>
          </div>
        ) : null}
      </section>
    </div>
  );
}
