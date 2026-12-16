import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Building2, ShieldAlert, Sparkles, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import {
  applyOrgTemplate,
  getActiveOrganization,
  getActiveOrgTemplate,
  getAiHealth,
  getOrgAiSettings,
  getOrgRetentionPolicy,
  listIndustryTemplates,
  runOrgRetentionPurge,
  updateActiveOrganization,
  updateOrgAiSettings,
  updateOrgRetentionPolicy,
} from "../api/endpoints";
import type { AiToneName } from "../api/types";
import { Alert } from "../components/ui/Alert";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { ConfirmDialog } from "../components/ui/ConfirmDialog";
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
  const canManagePrivacy = hasPermission(user?.role, "privacy:manage");
  const [saved, setSaved] = useState(false);
  const [templateSaved, setTemplateSaved] = useState<string | null>(null);
  const [selectedSlug, setSelectedSlug] = useState("");
  const [preserveOverrides, setPreserveOverrides] = useState(true);

  const [aiTone, setAiTone] = useState<AiToneName>("professional");
  const [aiLang, setAiLang] = useState("en");
  const [aiRulesText, setAiRulesText] = useState("");
  const [cloudOptIn, setCloudOptIn] = useState(false);
  const [cloudPhrase, setCloudPhrase] = useState("");
  const [aiSavedNotice, setAiSavedNotice] = useState<string | null>(null);

  const [transcriptDays, setTranscriptDays] = useState(365);
  const [auditDays, setAuditDays] = useState(730);
  const [audioRetentionEnabled, setAudioRetentionEnabled] = useState(false);
  const [audioDays, setAudioDays] = useState(30);
  const [consentNotice, setConsentNotice] = useState("");
  const [retentionNotice, setRetentionNotice] = useState<string | null>(null);
  const [confirmPurgeOpen, setConfirmPurgeOpen] = useState(false);
  const [purgeResult, setPurgeResult] = useState<string | null>(null);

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

  const aiSettingsQuery = useQuery({
    queryKey: ["org", orgId, "ai-settings"],
    queryFn: getOrgAiSettings,
    enabled: Boolean(orgId),
    retry: false,
  });

  const aiHealthQuery = useQuery({
    queryKey: ["ai", "health"],
    queryFn: getAiHealth,
    enabled: Boolean(orgId),
    retry: false,
  });

  const retentionQuery = useQuery({
    queryKey: ["org", orgId, "retention"],
    queryFn: getOrgRetentionPolicy,
    enabled: Boolean(orgId),
    retry: false,
  });

  const [syncedAiData, setSyncedAiData] = useState<typeof aiSettingsQuery.data>(undefined);
  if (aiSettingsQuery.data && aiSettingsQuery.data !== syncedAiData) {
    setSyncedAiData(aiSettingsQuery.data);
    const a = aiSettingsQuery.data;
    setAiTone((a.tone as AiToneName) || "professional");
    setAiLang(a.response_language || "en");
    setAiRulesText(a.escalation_rules.join("\n"));
    setCloudOptIn(a.cloud_opt_in);
    setCloudPhrase(a.cloud_opt_in ? a.required_confirmation_phrase : "");
  }

  const [syncedRetentionData, setSyncedRetentionData] =
    useState<typeof retentionQuery.data>(undefined);
  if (retentionQuery.data && retentionQuery.data !== syncedRetentionData) {
    setSyncedRetentionData(retentionQuery.data);
    const r = retentionQuery.data;
    setTranscriptDays(r.transcript_days);
    setAuditDays(r.audit_days);
    setAudioRetentionEnabled(r.audio_retention_enabled);
    setAudioDays(r.audio_days);
    setConsentNotice(r.consent_notice);
  }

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

  const saveAiMutation = useMutation({
    mutationFn: () =>
      updateOrgAiSettings({
        tone: aiTone,
        response_language: aiLang.trim() || "en",
        escalation_rules: aiRulesText
          .split(/\r?\n/)
          .map((s) => s.trim())
          .filter(Boolean),
        cloud_opt_in: cloudOptIn,
        cloud_opt_in_confirmation: cloudOptIn ? cloudPhrase.trim() : null,
      }),
    onSuccess: async () => {
      setAiSavedNotice("AI policy & inference settings saved.");
      await queryClient.invalidateQueries({ queryKey: ["org", orgId, "ai-settings"] });
    },
  });

  const saveRetentionMutation = useMutation({
    mutationFn: () =>
      updateOrgRetentionPolicy({
        transcript_days: transcriptDays,
        audit_days: auditDays,
        audio_retention_enabled: audioRetentionEnabled,
        audio_days: audioDays,
        consent_notice: consentNotice.trim(),
      }),
    onSuccess: async () => {
      setRetentionNotice("Retention & call consent policy updated.");
      await queryClient.invalidateQueries({ queryKey: ["org", orgId, "retention"] });
    },
  });

  const purgeMutation = useMutation({
    mutationFn: runOrgRetentionPurge,
    onSuccess: (summary) => {
      setConfirmPurgeOpen(false);
      setPurgeResult(
        `Purge complete: ${summary.conversations_deleted} expired conversation(s) and ${summary.audio_blobs_removed} audio object(s) removed.`,
      );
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

      <section
        aria-label="AI Assistant and Cloud Inference Policy"
        className="space-y-4 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-bold text-[#1c1726]">
              <Sparkles className="h-4 w-4 text-[#6d28d9]" aria-hidden="true" />
              AI Policy &amp; Inference Provider
            </h2>
            <p className="mt-1 text-xs text-[#554c66]">
              Configure assistant tone, escalation triggers, and cloud inference consent for this workspace.
            </p>
          </div>
          {aiHealthQuery.data ? (
            <Badge tone={aiHealthQuery.data.primary_healthy ? "teal" : "warning"}>
              {aiHealthQuery.data.provider}: {aiHealthQuery.data.primary_model} (
              {aiHealthQuery.data.primary_healthy
                ? "healthy"
                : aiHealthQuery.data.secondary_healthy
                  ? "secondary active"
                  : "unavailable"}
              )
            </Badge>
          ) : null}
        </div>

        {aiSettingsQuery.error ? <Alert error={aiSettingsQuery.error} /> : null}
        {saveAiMutation.error ? <Alert error={saveAiMutation.error} /> : null}
        {aiSavedNotice ? (
          <Alert variant="success" title="AI settings updated">
            {aiSavedNotice}
          </Alert>
        ) : null}

        <div className="grid gap-4 md:grid-cols-2">
          <div className="space-y-1.5">
            <label htmlFor="org-ai-tone" className="block text-sm font-semibold text-[#221933]">
              Response tone
            </label>
            <select
              id="org-ai-tone"
              value={aiTone}
              disabled={!canEdit}
              onChange={(e) => setAiTone(e.target.value as AiToneName)}
              className="w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726]"
            >
              <option value="professional">Professional</option>
              <option value="friendly">Friendly</option>
              <option value="concise">Concise</option>
              <option value="consultative">Consultative</option>
            </select>
          </div>
          <Input
            label="Default response language"
            value={aiLang}
            disabled={!canEdit}
            onChange={(e) => setAiLang(e.target.value)}
          />
        </div>

        <div className="space-y-1.5">
          <label htmlFor="org-ai-rules" className="block text-sm font-semibold text-[#221933]">
            Escalation keywords / rules (one per line)
          </label>
          <textarea
            id="org-ai-rules"
            rows={3}
            disabled={!canEdit}
            value={aiRulesText}
            onChange={(e) => setAiRulesText(e.target.value)}
            className="w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726]"
          />
        </div>

        <div className="space-y-3 rounded-xl border border-[#e5ded1] bg-[#faf8f5] p-4">
          <label className="flex items-start gap-2.5 text-sm text-[#1c1726]">
            <input
              type="checkbox"
              checked={cloudOptIn}
              disabled={!canEdit}
              onChange={(e) => setCloudOptIn(e.target.checked)}
              className="mt-0.5 rounded border-[#d4cab9] text-[#6d28d9]"
            />
            <span>
              <strong>Enable Cloud AI Inference (Gemini Free Tier)</strong> — when disabled, live AI endpoints fail closed unless a self-hosted Ollama endpoint is active.
            </span>
          </label>
          {cloudOptIn ? (
            <Input
              label={`Confirmation phrase (${aiSettingsQuery.data?.required_confirmation_phrase ?? "ENABLE CLOUD INFERENCE"})`}
              value={cloudPhrase}
              disabled={!canEdit}
              onChange={(e) => setCloudPhrase(e.target.value)}
            />
          ) : null}
        </div>

        {canEdit ? (
          <Button
            type="button"
            isLoading={saveAiMutation.isPending}
            onClick={() => {
              setAiSavedNotice(null);
              saveAiMutation.mutate();
            }}
          >
            Save AI policy
          </Button>
        ) : null}
      </section>

      <section
        aria-label="Data Retention and Privacy Purge"
        className="space-y-4 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="flex items-center gap-2 text-lg font-bold text-[#1c1726]">
              <ShieldAlert className="h-4 w-4 text-[#0f766e]" aria-hidden="true" />
              Data Retention &amp; Consent Notice
            </h2>
            <p className="mt-1 text-xs text-[#554c66]">
              Configure transcript/audit retention windows and call consent notice wording.
            </p>
          </div>
          {canManagePrivacy ? (
            <Button
              type="button"
              variant="danger"
              onClick={() => {
                setPurgeResult(null);
                setConfirmPurgeOpen(true);
              }}
            >
              <Trash2 className="h-4 w-4" aria-hidden="true" /> Run retention purge now
            </Button>
          ) : null}
        </div>

        {retentionQuery.error ? <Alert error={retentionQuery.error} /> : null}
        {saveRetentionMutation.error ? <Alert error={saveRetentionMutation.error} /> : null}
        {purgeMutation.error ? <Alert error={purgeMutation.error} /> : null}
        {retentionNotice ? (
          <Alert variant="success" title="Retention policy saved">
            {retentionNotice}
          </Alert>
        ) : null}
        {purgeResult ? (
          <Alert variant="success" title="Retention cleanup finished">
            {purgeResult}
          </Alert>
        ) : null}

        <div className="grid gap-4 sm:grid-cols-3">
          <Input
            label="Transcript retention (days)"
            type="number"
            min={7}
            max={3650}
            disabled={!canEdit}
            value={String(transcriptDays)}
            onChange={(e) => {
              const n = Number(e.target.value);
              if (Number.isFinite(n)) setTranscriptDays(n);
            }}
          />
          <Input
            label="Audit log retention (days)"
            type="number"
            min={30}
            max={3650}
            disabled={!canEdit}
            value={String(auditDays)}
            onChange={(e) => {
              const n = Number(e.target.value);
              if (Number.isFinite(n)) setAuditDays(n);
            }}
          />
          <Input
            label="Audio retention (days)"
            type="number"
            min={1}
            max={365}
            disabled={!canEdit || !audioRetentionEnabled}
            value={String(audioDays)}
            onChange={(e) => {
              const n = Number(e.target.value);
              if (Number.isFinite(n)) setAudioDays(n);
            }}
          />
        </div>

        <label className="flex items-center gap-2 text-sm text-[#1c1726]">
          <input
            type="checkbox"
            checked={audioRetentionEnabled}
            disabled={!canEdit}
            onChange={(e) => setAudioRetentionEnabled(e.target.checked)}
            className="rounded border-[#d4cab9] text-[#6d28d9]"
          />
          Retain uploaded audio objects temporarily for configured audio retention days
        </label>

        <div className="space-y-1.5">
          <label htmlFor="org-consent-notice" className="block text-sm font-semibold text-[#221933]">
            Call consent disclosure notice
          </label>
          <textarea
            id="org-consent-notice"
            rows={2}
            disabled={!canEdit}
            value={consentNotice}
            onChange={(e) => setConsentNotice(e.target.value)}
            className="w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726]"
          />
        </div>

        {canEdit ? (
          <Button
            type="button"
            isLoading={saveRetentionMutation.isPending}
            onClick={() => {
              setRetentionNotice(null);
              saveRetentionMutation.mutate();
            }}
          >
            Save retention policy
          </Button>
        ) : null}
      </section>

      <ConfirmDialog
        open={confirmPurgeOpen}
        title="Run Immediate Retention Purge?"
        description="This permanently deletes expired conversations and temporary audio objects matching your organization's retention policy."
        confirmLabel="Purge expired data"
        variant="danger"
        isBusy={purgeMutation.isPending}
        onCancel={() => setConfirmPurgeOpen(false)}
        onConfirm={() => purgeMutation.mutate()}
      />
    </div>
  );
}
