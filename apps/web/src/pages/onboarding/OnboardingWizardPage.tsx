import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Circle, Sparkles, UploadCloud } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  createOrgBranch,
  createOrgInvitation,
  createProduct,
  getActiveOrgTemplate,
  getOrgSetupState,
  listIndustryTemplates,
  listKnowledgeDocuments,
  listOrgBranches,
  listProducts,
  saveOrgSetupStep,
  uploadKnowledgeDocument,
} from "../../api/endpoints";
import type {
  AiToneName,
  KnowledgeKind,
  OnboardingStepName,
  ProductPropertySchemaSpec,
  SystemRole,
} from "../../api/types";
import { Alert } from "../../components/ui/Alert";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { LoadingState } from "../../components/ui/LoadingState";
import { PageHeader } from "../../components/ui/PageHeader";
import { useAuth } from "../../features/auth/auth-context";
import { hasPermission } from "../../lib/permissions";

const STEP_META: readonly { key: OnboardingStepName; title: string; summary: string }[] = [
  { key: "organization", title: "Organization", summary: "Name & industry template" },
  { key: "business_profile", title: "Business Profile", summary: "Timezone, hours & branches" },
  { key: "products", title: "Products", summary: "Authoritative catalog items" },
  { key: "knowledge", title: "Knowledge Base", summary: "Upload policy & FAQ files" },
  { key: "team", title: "Team", summary: "Invite reps & managers" },
  { key: "ai_settings", title: "AI Setup", summary: "Tone, escalations & cloud gate" },
  { key: "privacy", title: "Privacy", summary: "Retention bounds & consent copy" },
];

const INVITE_ROLES: readonly SystemRole[] = [
  "admin",
  "manager",
  "sales",
  "support",
  "analyst",
  "read_only",
];

function parseWizardAttributeInput(
  spec: ProductPropertySchemaSpec,
  rawVal: unknown,
): string | number | boolean | string[] | undefined {
  if (spec.type === "boolean") {
    return Boolean(rawVal);
  }
  const text = String(rawVal ?? "").trim();
  if (!text) {
    return undefined;
  }
  if (spec.type === "integer") {
    const num = Number.parseInt(text, 10);
    return Number.isNaN(num) ? undefined : num;
  }
  if (spec.type === "number") {
    const num = Number.parseFloat(text);
    return Number.isNaN(num) ? undefined : num;
  }
  if (spec.type === "array") {
    return text
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
  }
  return text;
}

export function OnboardingWizardPage() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const orgId = user?.active_org_id ?? "";
  const canEditOrg = hasPermission(user?.role, "org:write");
  const canWriteCatalog = hasPermission(user?.role, "catalog:write");
  const canWriteKb = hasPermission(user?.role, "kb:write");
  const canInviteTeam = hasPermission(user?.role, "users:write");

  const setupQuery = useQuery({
    queryKey: ["org", orgId, "setup"],
    queryFn: getOrgSetupState,
    enabled: Boolean(orgId),
  });

  const templatesQuery = useQuery({
    queryKey: ["industry-templates"],
    queryFn: listIndustryTemplates,
    enabled: Boolean(orgId),
  });

  const branchesQuery = useQuery({
    queryKey: ["org", orgId, "branches"],
    queryFn: listOrgBranches,
    enabled: Boolean(orgId),
  });

  const productsQuery = useQuery({
    queryKey: ["org", orgId, "products", "onboarding"],
    queryFn: () => listProducts({ limit: 5 }),
    enabled: Boolean(orgId) && hasPermission(user?.role, "catalog:read"),
  });

  const docsQuery = useQuery({
    queryKey: ["org", orgId, "knowledge", "documents"],
    queryFn: listKnowledgeDocuments,
    enabled: Boolean(orgId) && hasPermission(user?.role, "kb:read"),
  });

  const orgTemplateQuery = useQuery({
    queryKey: ["org", orgId, "template"],
    queryFn: getActiveOrgTemplate,
    enabled: Boolean(orgId) && hasPermission(user?.role, "org:read"),
  });

  const wizSchemaProps = orgTemplateQuery.data?.effective_product_schema.properties ?? {};
  const wizRequiredAttrs = orgTemplateQuery.data?.effective_product_schema.required ?? [];

  const [activeStep, setActiveStep] = useState<OnboardingStepName>("organization");
  const [stepNotice, setStepNotice] = useState<string | null>(null);
  const [localError, setLocalError] = useState<string | null>(null);

  // Step 1
  const [orgName, setOrgName] = useState("");
  const [templateSlug, setTemplateSlug] = useState("general");
  const [preserveOverrides, setPreserveOverrides] = useState(true);

  // Step 2
  const [timezone, setTimezone] = useState("UTC");
  const [defaultLanguage, setDefaultLanguage] = useState("en");
  const [phoneFormat, setPhoneFormat] = useState("+1");
  const [websiteUrl, setWebsiteUrl] = useState("");
  const [businessDesc, setBusinessDesc] = useState("");
  const [monFriHours, setMonFriHours] = useState("09:00-18:00");
  const [branchName, setBranchName] = useState("");
  const [branchCity, setBranchCity] = useState("");
  const [branchPhone, setBranchPhone] = useState("");

  // Step 3
  const [prodSku, setProdSku] = useState("");
  const [prodName, setProdName] = useState("");
  const [prodPrice, setProdPrice] = useState("100");
  const [prodAttributes, setProdAttributes] = useState<Record<string, unknown>>({});

  // Step 4
  const [kbTitle, setKbTitle] = useState("");
  const [kbKind, setKbKind] = useState<KnowledgeKind>("faq");
  const [kbFile, setKbFile] = useState<File | null>(null);
  const [dragActive, setDragActive] = useState(false);

  // Step 5
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<SystemRole>("sales");

  // Step 6
  const [aiTone, setAiTone] = useState<AiToneName>("professional");
  const [aiLanguage, setAiLanguage] = useState("en");
  const [escalationText, setEscalationText] = useState("");
  const [cloudOptIn, setCloudOptIn] = useState(false);
  const [cloudConfirmPhrase, setCloudConfirmPhrase] = useState("");

  // Step 7
  const [transcriptDays, setTranscriptDays] = useState(365);
  const [auditDays, setAuditDays] = useState(730);
  const [audioRetentionEnabled, setAudioRetentionEnabled] = useState(false);
  const [audioDays, setAudioDays] = useState(30);
  const [consentNotice, setConsentNotice] = useState("");

  const activeOrgRef = useRef(orgId);
  useEffect(() => {
    activeOrgRef.current = orgId;
  }, [orgId]);
  const prevOrgRef = useRef(orgId);
  const initializedForOrgRef = useRef("");
  const pendingStepOrgRef = useRef(orgId);
  const pendingBranchOrgRef = useRef(orgId);
  const pendingProductOrgRef = useRef(orgId);
  const pendingUploadOrgRef = useRef(orgId);
  const pendingInviteOrgRef = useRef(orgId);

  const stepMutation = useMutation({
    mutationFn: (payload: Parameters<typeof saveOrgSetupStep>[0]) => {
      pendingStepOrgRef.current = orgId;
      return saveOrgSetupStep(payload);
    },
    onSuccess: async (updated, vars) => {
      const requestOrgId = pendingStepOrgRef.current;
      await queryClient.invalidateQueries({ queryKey: ["org", requestOrgId, "setup"] });
      await queryClient.invalidateQueries({ queryKey: ["org", requestOrgId, "profile"] });
      await queryClient.invalidateQueries({ queryKey: ["org", requestOrgId, "template"] });
      await queryClient.invalidateQueries({ queryKey: ["user", user?.user_id, "orgs"] });

      if (activeOrgRef.current !== requestOrgId) {
        return;
      }
      setLocalError(null);
      const currentIdx = STEP_META.findIndex((s) => s.key === vars.step);
      if (currentIdx >= 0 && currentIdx < STEP_META.length - 1) {
        setActiveStep(STEP_META[currentIdx + 1].key);
        setStepNotice(`Saved step "${STEP_META[currentIdx].title}".`);
      } else {
        setStepNotice(
          updated.is_completed
            ? "All 7 onboarding steps completed cleanly."
            : `Saved step "${vars.step}".`,
        );
      }
    },
  });

  const branchMutation = useMutation({
    mutationFn: (payload: Parameters<typeof createOrgBranch>[0]) => {
      pendingBranchOrgRef.current = orgId;
      return createOrgBranch(payload);
    },
    onSuccess: async () => {
      const requestOrgId = pendingBranchOrgRef.current;
      await queryClient.invalidateQueries({ queryKey: ["org", requestOrgId, "branches"] });
      await queryClient.invalidateQueries({ queryKey: ["org", requestOrgId, "setup"] });
      if (activeOrgRef.current !== requestOrgId) {
        return;
      }
      setBranchName("");
      setBranchCity("");
      setBranchPhone("");
      setLocalError(null);
    },
  });

  const productMutation = useMutation({
    mutationFn: (payload: Parameters<typeof createProduct>[0]) => {
      pendingProductOrgRef.current = orgId;
      return createProduct(payload);
    },
    onSuccess: async () => {
      const requestOrgId = pendingProductOrgRef.current;
      await queryClient.invalidateQueries({ queryKey: ["org", requestOrgId, "products"] });
      await queryClient.invalidateQueries({ queryKey: ["org", requestOrgId, "setup"] });
      if (activeOrgRef.current !== requestOrgId) {
        return;
      }
      setProdSku("");
      setProdName("");
      setProdAttributes({});
      setLocalError(null);
    },
  });

  const uploadMutation = useMutation({
    mutationFn: (payload: Parameters<typeof uploadKnowledgeDocument>[0]) => {
      pendingUploadOrgRef.current = orgId;
      return uploadKnowledgeDocument(payload);
    },
    onSuccess: async () => {
      const requestOrgId = pendingUploadOrgRef.current;
      await queryClient.invalidateQueries({ queryKey: ["org", requestOrgId, "knowledge"] });
      await queryClient.invalidateQueries({ queryKey: ["org", requestOrgId, "setup"] });
      if (activeOrgRef.current !== requestOrgId) {
        return;
      }
      setKbTitle("");
      setKbFile(null);
      setLocalError(null);
    },
  });

  const inviteMutation = useMutation({
    mutationFn: (payload: Parameters<typeof createOrgInvitation>[0]) => {
      pendingInviteOrgRef.current = orgId;
      return createOrgInvitation(payload);
    },
    onSuccess: async () => {
      const requestOrgId = pendingInviteOrgRef.current;
      await queryClient.invalidateQueries({ queryKey: ["org", requestOrgId, "setup"] });
      await queryClient.invalidateQueries({ queryKey: ["org", requestOrgId, "invitations"] });
      if (activeOrgRef.current !== requestOrgId) {
        return;
      }
      setInviteEmail("");
      setLocalError(null);
    },
  });

  const { reset: resetStepMut } = stepMutation;
  const { reset: resetBranchMut } = branchMutation;
  const { reset: resetProductMut } = productMutation;
  const { reset: resetUploadMut } = uploadMutation;
  const { reset: resetInviteMut } = inviteMutation;

  useEffect(() => {
    if (prevOrgRef.current !== orgId) {
      prevOrgRef.current = orgId;
      initializedForOrgRef.current = "";
      setStepNotice(null);
      setLocalError(null);
      setBranchName("");
      setBranchCity("");
      setBranchPhone("");
      setProdSku("");
      setProdName("");
      setProdPrice("100");
      setProdAttributes({});
      setKbTitle("");
      setKbKind("faq");
      setKbFile(null);
      setDragActive(false);
      setInviteEmail("");
      setInviteRole("sales");
      setCloudConfirmPhrase("");
      resetStepMut();
      resetBranchMut();
      resetProductMut();
      resetUploadMut();
      resetInviteMut();
    }

    const data = setupQuery.data;
    if (!data || data.org_id !== orgId || initializedForOrgRef.current === data.org_id) {
      return;
    }
    initializedForOrgRef.current = data.org_id;
    setActiveStep(data.next_step ?? "organization");
    setOrgName(data.organization_name);
    setTemplateSlug(data.template_slug);

    const bp = data.business_profile ?? {};
    setTimezone(typeof bp.timezone === "string" && bp.timezone ? bp.timezone : "UTC");
    setDefaultLanguage(
      typeof bp.default_language === "string" && bp.default_language ? bp.default_language : "en",
    );
    setPhoneFormat(
      typeof bp.phone_format === "string" && bp.phone_format ? bp.phone_format : "+1",
    );
    setWebsiteUrl(typeof bp.website_url === "string" ? bp.website_url : "");
    setBusinessDesc(typeof bp.description === "string" ? bp.description : "");
    const hours = bp.operating_hours as Record<string, string> | undefined;
    setMonFriHours(hours?.mon || "09:00-18:00");

    setAiTone((data.ai_settings.tone as AiToneName) || "professional");
    setAiLanguage(data.ai_settings.response_language || "en");
    setEscalationText((data.ai_settings.escalation_rules || []).join("\n"));
    setCloudOptIn(Boolean(data.ai_settings.cloud_opt_in));
    setCloudConfirmPhrase(
      data.ai_settings.cloud_opt_in
        ? (data.ai_settings.required_confirmation_phrase ?? "ENABLE CLOUD INFERENCE")
        : "",
    );

    setTranscriptDays(data.retention.transcript_days);
    setAuditDays(data.retention.audit_days);
    setAudioRetentionEnabled(Boolean(data.retention.audio_retention_enabled));
    setAudioDays(data.retention.audio_days);
    setConsentNotice(data.retention.consent_notice);
  }, [
    orgId,
    setupQuery.data,
    resetStepMut,
    resetBranchMut,
    resetProductMut,
    resetUploadMut,
    resetInviteMut,
  ]);

  if (setupQuery.isLoading) {
    return <LoadingState label="Loading 7-step onboarding wizard..." />;
  }

  const setup = setupQuery.data;
  const activeIndex = STEP_META.findIndex((s) => s.key === activeStep);
  const completedSet = new Set(setup?.completed_steps ?? []);

  function goPrevious() {
    if (activeIndex > 0) {
      setStepNotice(null);
      setLocalError(null);
      setActiveStep(STEP_META[activeIndex - 1].key);
    }
  }

  function handleSaveCurrentStep() {
    setLocalError(null);
    setStepNotice(null);

    if (activeStep === "organization") {
      if (orgName.trim().length < 2 || orgName.trim().length > 120) {
        setLocalError("Company name must be between 2 and 120 characters.");
        return;
      }
      stepMutation.mutate({
        step: "organization",
        organization_name: orgName.trim(),
        template_slug: templateSlug,
        preserve_overrides: preserveOverrides,
      });
      return;
    }

    if (activeStep === "business_profile") {
      if (!timezone.trim()) {
        setLocalError("Timezone is required (for example UTC or Asia/Kolkata).");
        return;
      }
      if (websiteUrl.trim() && !websiteUrl.trim().startsWith("https://")) {
        setLocalError("Website URL must begin with https:// when provided.");
        return;
      }
      stepMutation.mutate({
        step: "business_profile",
        business_profile: {
          timezone: timezone.trim(),
          default_language: defaultLanguage.trim() || "en",
          supported_languages: [defaultLanguage.trim() || "en"],
          phone_format: phoneFormat.trim() || "+1",
          description: businessDesc.trim(),
          website_url: websiteUrl.trim(),
          operating_hours: monFriHours.trim()
            ? {
                mon: monFriHours.trim(),
                tue: monFriHours.trim(),
                wed: monFriHours.trim(),
                thu: monFriHours.trim(),
                fri: monFriHours.trim(),
              }
            : {},
        },
      });
      return;
    }

    if (activeStep === "products" || activeStep === "knowledge" || activeStep === "team") {
      stepMutation.mutate({ step: activeStep });
      return;
    }

    if (activeStep === "ai_settings") {
      const phrase = setup?.ai_settings.required_confirmation_phrase ?? "ENABLE CLOUD INFERENCE";
      if (cloudOptIn && cloudConfirmPhrase.trim() !== phrase) {
        setLocalError(`Enabling cloud inference requires typing "${phrase}".`);
        return;
      }
      const rules = escalationText
        .split("\n")
        .map((line) => line.trim())
        .filter(Boolean);
      stepMutation.mutate({
        step: "ai_settings",
        ai_settings: {
          tone: aiTone,
          response_language: aiLanguage.trim() || "en",
          escalation_rules: rules,
          cloud_opt_in: cloudOptIn,
          cloud_opt_in_confirmation: cloudOptIn ? cloudConfirmPhrase.trim() : null,
        },
      });
      return;
    }

    if (activeStep === "privacy") {
      if (consentNotice.trim().length < 10) {
        setLocalError("Caller consent notice must be at least 10 characters.");
        return;
      }
      if (!Number.isFinite(transcriptDays) || transcriptDays < 7 || transcriptDays > 3650) {
        setLocalError("Transcript retention must be between 7 and 3650 days.");
        return;
      }
      if (!Number.isFinite(auditDays) || auditDays < 30 || auditDays > 3650) {
        setLocalError("Audit log retention must be between 30 and 3650 days.");
        return;
      }
      if (
        audioRetentionEnabled &&
        (!Number.isFinite(audioDays) || audioDays < 1 || audioDays > 365)
      ) {
        setLocalError("Audio retention must be between 1 and 365 days.");
        return;
      }
      stepMutation.mutate({
        step: "privacy",
        retention: {
          transcript_days: Math.trunc(transcriptDays),
          audit_days: Math.trunc(auditDays),
          audio_retention_enabled: audioRetentionEnabled,
          audio_days: Math.trunc(audioDays),
          consent_notice: consentNotice.trim(),
        },
      });
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Workspace Setup"
        title="Organization Onboarding Wizard"
        subtitle={`Resumable 7-step configuration for ${setup?.organization_name ?? "your workspace"}.`}
        icon={Sparkles}
        tone="amber"
        breadcrumbs={[{ label: "Workspace", to: "/dashboard" }, { label: "Onboarding Wizard" }]}
        badges={
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={setup?.is_completed ? "teal" : "brand"}>
              {setup?.completed_steps.length ?? 0} / {STEP_META.length} completed
            </Badge>
            {setup?.is_completed ? <Badge tone="teal">Setup Complete</Badge> : null}
          </div>
        }
      />

      {setupQuery.error ? (
        <Alert error={setupQuery.error} onRetry={() => void setupQuery.refetch()} />
      ) : null}

      <nav aria-label="Onboarding steps" className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-7">
        {STEP_META.map((step, index) => {
          const isCurrent = step.key === activeStep;
          const isDone = completedSet.has(step.key);
          return (
            <button
              key={step.key}
              type="button"
              aria-current={isCurrent ? "step" : undefined}
              onClick={() => {
                setStepNotice(null);
                setLocalError(null);
                setActiveStep(step.key);
              }}
              className={`flex flex-col rounded-2xl border p-3.5 text-left transition focus:outline-none focus:ring-2 focus:ring-[#6d28d9] ${
                isCurrent
                  ? "border-[#6d28d9] bg-[#f4efff] shadow-xs"
                  : isDone
                    ? "border-[#a7e9d7] bg-[#e9fbf6]/55 hover:bg-[#e9fbf6]"
                    : "border-[#e5ded1] bg-[#fffdf9] hover:bg-[#f3efe8]"
              }`}
            >
              <div className="flex items-center justify-between gap-2 text-xs font-bold">
                <span className={isCurrent ? "text-[#5b21b6]" : isDone ? "text-[#0f766e]" : "text-[#716784]"}>
                  Step {index + 1}
                </span>
                {isDone ? (
                  <CheckCircle2 className="h-4 w-4 text-[#0f766e]" aria-hidden="true" />
                ) : (
                  <Circle
                    className={`h-4 w-4 ${isCurrent ? "text-[#6d28d9]" : "text-[#d4cab9]"}`}
                    aria-hidden="true"
                  />
                )}
              </div>
              <span className="mt-1.5 text-sm font-bold text-[#1c1726]">{step.title}</span>
              <span className="mt-0.5 text-[11px] leading-snug text-[#554c66]">{step.summary}</span>
            </button>
          );
        })}
      </nav>

      {stepNotice ? (
        <Alert variant="success" title="Progress saved">
          {stepNotice}
        </Alert>
      ) : null}
      {localError ? (
        <Alert variant="error" title="Validation error">
          {localError}
        </Alert>
      ) : null}
      {stepMutation.error ? <Alert error={stepMutation.error} /> : null}

      <section className="space-y-5 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs">
        {activeStep === "organization" ? (
          <div className="space-y-4">
            <h2 className="text-lg font-bold text-[#1c1726]">
              Step 1 — Organization &amp; Industry Template
            </h2>
            <Input
              id="wiz-org-name"
              label="Company / Organization Name (2–120 chars)"
              value={orgName}
              onChange={(e) => setOrgName(e.target.value)}
              disabled={!canEditOrg}
            />
            <div>
              <label
                htmlFor="wiz-template"
                className="mb-1.5 block text-sm font-semibold text-[#221933]"
              >
                Industry Template
              </label>
              <select
                id="wiz-template"
                value={templateSlug}
                onChange={(e) => setTemplateSlug(e.target.value)}
                disabled={!canEditOrg}
                className="w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9] disabled:bg-[#f3efe8]"
              >
                {(templatesQuery.data ?? []).map((tpl) => (
                  <option key={tpl.slug} value={tpl.slug}>
                    {tpl.name} (v{tpl.version} —{" "}
                    {tpl.support_class === "class_a" ? "Full Class A" : "Seeded Class B"})
                  </option>
                ))}
              </select>
            </div>
            <label className="flex items-center gap-2 text-sm text-[#3c344a]">
              <input
                id="wiz-preserve-overrides"
                name="preserveOverrides"
                type="checkbox"
                checked={preserveOverrides}
                onChange={(e) => setPreserveOverrides(e.target.checked)}
                disabled={!canEditOrg}
                className="h-4 w-4 rounded border-[#d4cab9] accent-[#6d28d9]"
              />
              Preserve existing organization custom attribute overrides
            </label>
          </div>
        ) : null}

        {activeStep === "business_profile" ? (
          <div className="space-y-5">
            <h2 className="text-lg font-bold text-[#1c1726]">
              Step 2 — Business Profile &amp; Branches
            </h2>
            <div className="grid gap-4 sm:grid-cols-2">
              <Input
                id="wiz-timezone"
                label="IANA Timezone"
                placeholder="Asia/Kolkata"
                value={timezone}
                onChange={(e) => setTimezone(e.target.value)}
                disabled={!canEditOrg}
              />
              <Input
                id="wiz-lang"
                label="Default Language"
                placeholder="en"
                value={defaultLanguage}
                onChange={(e) => setDefaultLanguage(e.target.value)}
                disabled={!canEditOrg}
              />
              <Input
                id="wiz-phone-fmt"
                label="Phone Prefix / Format"
                placeholder="+1"
                value={phoneFormat}
                onChange={(e) => setPhoneFormat(e.target.value)}
                disabled={!canEditOrg}
              />
              <Input
                id="wiz-website"
                label="Website URL (https://)"
                placeholder="https://example.com"
                value={websiteUrl}
                onChange={(e) => setWebsiteUrl(e.target.value)}
                disabled={!canEditOrg}
              />
              <Input
                id="wiz-hours"
                label="Weekday Hours (Mon–Fri)"
                placeholder="09:00-18:00"
                value={monFriHours}
                onChange={(e) => setMonFriHours(e.target.value)}
                disabled={!canEditOrg}
              />
              <Input
                id="wiz-desc"
                label="Short Business Summary"
                value={businessDesc}
                onChange={(e) => setBusinessDesc(e.target.value)}
                disabled={!canEditOrg}
              />
            </div>

            <div className="space-y-3 border-t border-[#efe8dc] pt-4">
              <h3 className="text-sm font-bold text-[#1c1726]">
                Branches ({branchesQuery.data?.length ?? setup?.branches_count ?? 0})
              </h3>
              {branchMutation.error ? <Alert error={branchMutation.error} /> : null}
              <div className="grid gap-3 sm:grid-cols-4 items-end">
                <Input
                  id="wiz-branch-name"
                  label="Branch Name"
                  placeholder="Downtown Showroom"
                  value={branchName}
                  onChange={(e) => setBranchName(e.target.value)}
                  disabled={!canEditOrg}
                />
                <Input
                  id="wiz-branch-city"
                  label="City"
                  placeholder="Austin"
                  value={branchCity}
                  onChange={(e) => setBranchCity(e.target.value)}
                  disabled={!canEditOrg}
                />
                <Input
                  id="wiz-branch-phone"
                  label="Phone"
                  placeholder="+1-512-555-0100"
                  value={branchPhone}
                  onChange={(e) => setBranchPhone(e.target.value)}
                  disabled={!canEditOrg}
                />
                <Button
                  type="button"
                  variant="secondary"
                  disabled={!canEditOrg || branchMutation.isPending || branchName.trim().length < 2}
                  onClick={() =>
                    branchMutation.mutate({
                      name: branchName.trim(),
                      city: branchCity.trim(),
                      phone: branchPhone.trim(),
                    })
                  }
                >
                  Add Branch
                </Button>
              </div>
              {branchesQuery.data?.length ? (
                <ul className="grid gap-2 sm:grid-cols-2">
                  {branchesQuery.data.map((br) => (
                    <li
                      key={br.id}
                      className="rounded-xl border border-[#e5ded1] bg-[#faf8f5] px-3 py-2 text-xs text-[#3c344a]"
                    >
                      <span className="font-semibold text-[#1c1726]">{br.name}</span>
                      {br.city ? ` • ${br.city}` : ""} {br.phone ? `(${br.phone})` : ""}
                    </li>
                  ))}
                </ul>
              ) : null}
            </div>
          </div>
        ) : null}

        {activeStep === "products" ? (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-lg font-bold text-[#1c1726]">
                Step 3 — Products &amp; Services ({setup?.products_count ?? 0})
              </h2>
              <Link to="/products" className="text-sm font-semibold text-[#6d28d9] hover:text-[#5b21b6] hover:underline">
                Open Full Catalogue
              </Link>
            </div>
            {productMutation.error ? <Alert error={productMutation.error} /> : null}
            {canWriteCatalog ? (
              <div className="grid gap-3 sm:grid-cols-4 items-end">
                <Input
                  id="wiz-prod-sku"
                  label="SKU"
                  placeholder="SKU-001"
                  value={prodSku}
                  onChange={(e) => setProdSku(e.target.value)}
                />
                <Input
                  id="wiz-prod-name"
                  label="Product / Service Name"
                  placeholder="Standard Package"
                  value={prodName}
                  onChange={(e) => setProdName(e.target.value)}
                />
                <Input
                  id="wiz-prod-price"
                  label="Price"
                  type="number"
                  step="0.01"
                  value={prodPrice}
                  onChange={(e) => setProdPrice(e.target.value)}
                />
                <Button
                  type="button"
                  variant="secondary"
                  disabled={
                    productMutation.isPending ||
                    !prodSku.trim() ||
                    prodName.trim().length < 2
                  }
                  onClick={() => {
                    const typedAttrs: Record<string, unknown> = {};
                    for (const [attrKey, attrSpec] of Object.entries(wizSchemaProps)) {
                      const parsed = parseWizardAttributeInput(attrSpec, prodAttributes[attrKey]);
                      if (parsed !== undefined) {
                        typedAttrs[attrKey] = parsed;
                      }
                    }
                    productMutation.mutate({
                      kind: "product",
                      sku: prodSku.trim(),
                      name: prodName.trim(),
                      price: Number(prodPrice) || 0,
                      currency: "USD",
                      attributes: typedAttrs,
                    });
                  }}
                >
                  Quick Add Item
                </Button>
              </div>
            ) : null}
            {canWriteCatalog && Object.keys(wizSchemaProps).length > 0 ? (
              <div className="grid gap-3 rounded-xl border border-[#e5ded1] bg-[#faf8f5] p-3.5 sm:grid-cols-2 lg:grid-cols-3">
                {Object.entries(wizSchemaProps).map(([attrKey, attrSpec]) => {
                  const isReq = wizRequiredAttrs.includes(attrKey);
                  const rawVal = prodAttributes[attrKey];
                  if (attrSpec.enum?.length) {
                    return (
                      <label key={attrKey} className="block text-xs font-semibold text-[#221933]">
                        <span>
                          {attrSpec.title}
                          {isReq ? " *" : ""}
                        </span>
                        <select
                          id={`wiz-attr-${attrKey}`}
                          name={`wiz-attr-${attrKey}`}
                          aria-label={attrSpec.title}
                          value={String(rawVal ?? "")}
                          onChange={(e) =>
                            setProdAttributes((prev) => ({ ...prev, [attrKey]: e.target.value }))
                          }
                          className="mt-1 block w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-2.5 py-2 text-xs text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
                        >
                          <option value="">Select {attrSpec.title}...</option>
                          {attrSpec.enum.map((opt) => (
                            <option key={opt} value={opt}>
                              {opt}
                            </option>
                          ))}
                        </select>
                      </label>
                    );
                  }
                  if (attrSpec.type === "boolean") {
                    return (
                      <label
                        key={attrKey}
                        className="flex items-center gap-2 pt-4 text-xs font-medium text-[#3c344a]"
                      >
                        <input
                          id={`wiz-attr-${attrKey}`}
                          name={`wiz-attr-${attrKey}`}
                          type="checkbox"
                          checked={Boolean(rawVal)}
                          onChange={(e) =>
                            setProdAttributes((prev) => ({ ...prev, [attrKey]: e.target.checked }))
                          }
                          className="h-4 w-4 rounded border-[#d4cab9] accent-[#6d28d9]"
                        />
                        <span>
                          {attrSpec.title}
                          {isReq ? " *" : ""}
                        </span>
                      </label>
                    );
                  }
                  return (
                    <Input
                      key={attrKey}
                      id={`wiz-attr-${attrKey}`}
                      label={`${attrSpec.title}${isReq ? " *" : ""}`}
                      type={attrSpec.type === "integer" || attrSpec.type === "number" ? "number" : "text"}
                      value={Array.isArray(rawVal) ? rawVal.join(", ") : String(rawVal ?? "")}
                      onChange={(e) =>
                        setProdAttributes((prev) => ({ ...prev, [attrKey]: e.target.value }))
                      }
                    />
                  );
                })}
              </div>
            ) : null}
            {productsQuery.data?.items.length ? (
              <ul className="space-y-1.5 text-xs text-[#3c344a]">
                {productsQuery.data.items.map((p) => (
                  <li key={p.id} className="rounded-xl border border-[#e5ded1] bg-[#faf8f5] px-3 py-2">
                    <strong className="text-[#1c1726]">{p.sku}</strong> — {p.name} ({p.currency} {p.price})
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-xs text-[#554c66]">
                No catalogue entries added yet. Add an item above or click Save &amp; Continue.
              </p>
            )}
          </div>
        ) : null}

        {activeStep === "knowledge" ? (
          <div className="space-y-4">
            <h2 className="text-lg font-bold text-[#1c1726]">
              Step 4 — Knowledge Base Documents ({setup?.knowledge_documents_count ?? 0})
            </h2>
            {uploadMutation.error ? <Alert error={uploadMutation.error} /> : null}
            {uploadMutation.isSuccess ? (
              <Alert variant="success" title="Document uploaded">
                {`Uploaded "${uploadMutation.data.document.title}" (status: ${uploadMutation.data.document.status}).`}
              </Alert>
            ) : null}
            {canWriteKb ? (
              <div className="space-y-3">
                <div
                  onDragOver={(e) => {
                    e.preventDefault();
                    setDragActive(true);
                  }}
                  onDragLeave={() => setDragActive(false)}
                  onDrop={(e) => {
                    e.preventDefault();
                    setDragActive(false);
                    const dropped = e.dataTransfer.files?.[0];
                    if (dropped) {
                      if (!/\.(pdf|txt|docx|csv)$/i.test(dropped.name) || dropped.size === 0 || dropped.size > 10 * 1024 * 1024) {
                        setLocalError("Choose a non-empty .pdf, .txt, .docx, or .csv file up to 10 MB.");
                        return;
                      }
                      setLocalError(null);
                      setKbFile(dropped);
                      if (!kbTitle) {
                        setKbTitle(dropped.name.replace(/\.[^.]+$/, ""));
                      }
                    }
                  }}
                  className={`rounded-2xl border-2 border-dashed p-5 text-center transition ${
                    dragActive ? "border-[#6d28d9] bg-[#f4efff]/75" : "border-[#d4cab9] bg-[#faf8f5]"
                  }`}
                >
                  <UploadCloud className="mx-auto h-7 w-7 text-[#6d28d9]" aria-hidden="true" />
                  <p className="mt-2 text-sm text-[#3c344a]">
                    Drag and drop a <code>.pdf</code>, <code>.txt</code>, <code>.docx</code>, or{" "}
                    <code>.csv</code> knowledge file here, or choose a file below.
                  </p>
                  <input
                    key={orgId}
                    id="wiz-kb-file"
                    aria-label="Choose knowledge document file"
                    type="file"
                    accept=".pdf,.txt,.docx,.csv"
                    className="mt-3 text-xs text-[#3c344a]"
                    onChange={(e) => {
                      const picked = e.target.files?.[0] ?? null;
                      if (
                        picked &&
                        (!/\.(pdf|txt|docx|csv)$/i.test(picked.name) ||
                          picked.size === 0 ||
                          picked.size > 10 * 1024 * 1024)
                      ) {
                        setLocalError("Choose a non-empty .pdf, .txt, .docx, or .csv file up to 10 MB.");
                        e.target.value = "";
                        setKbFile(null);
                        return;
                      }
                      setLocalError(null);
                      setKbFile(picked);
                      if (picked && !kbTitle) {
                        setKbTitle(picked.name.replace(/\.[^.]+$/, ""));
                      }
                    }}
                  />
                </div>
                <div className="grid gap-3 sm:grid-cols-3 items-end">
                  <Input
                    id="wiz-kb-title"
                    label="Document Title"
                    placeholder="Warranty & Service Policy"
                    value={kbTitle}
                    onChange={(e) => setKbTitle(e.target.value)}
                  />
                  <div>
                    <label htmlFor="wiz-kb-kind" className="mb-1.5 block text-sm font-semibold text-[#221933]">
                      Document Kind
                    </label>
                    <select
                      id="wiz-kb-kind"
                      value={kbKind}
                      onChange={(e) => setKbKind(e.target.value as KnowledgeKind)}
                      className="w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
                    >
                      <option value="faq">FAQ</option>
                      <option value="policy">Policy</option>
                      <option value="catalog">Catalog</option>
                      <option value="manual">Manual</option>
                    </select>
                  </div>
                  <Button
                    type="button"
                    variant="secondary"
                    isLoading={uploadMutation.isPending}
                    disabled={!kbFile || kbTitle.trim().length < 2 || uploadMutation.isPending}
                    onClick={() => {
                      if (kbFile) {
                        uploadMutation.mutate({
                          file: kbFile,
                          title: kbTitle.trim(),
                          kind: kbKind,
                        });
                      }
                    }}
                  >
                    Upload Document
                  </Button>
                </div>
              </div>
            ) : null}
            {docsQuery.data?.length ? (
              <ul className="space-y-1 text-xs">
                {docsQuery.data.map((doc) => (
                  <li
                    key={doc.id}
                    className="flex items-center justify-between rounded-xl border border-[#e5ded1] bg-[#faf8f5] px-3 py-2"
                  >
                    <span className="font-semibold text-[#1c1726]">{doc.title}</span>
                    <Badge tone={doc.status === "indexed" ? "teal" : "neutral"}>
                      {doc.status}
                    </Badge>
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}

        {activeStep === "team" ? (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-lg font-bold text-[#1c1726]">
                Step 5 — Team Members &amp; Invitations ({setup?.members_and_invites_count ?? 1})
              </h2>
              <Link
                to="/settings/team"
                className="text-sm font-semibold text-[#6d28d9] hover:text-[#5b21b6] hover:underline"
              >
                Open Full Team Console
              </Link>
            </div>
            {inviteMutation.error ? <Alert error={inviteMutation.error} /> : null}
            {inviteMutation.isSuccess ? (
              <Alert variant="success" title="Invitation sent">
                {`Invited ${inviteMutation.data.email} (${inviteMutation.data.role}).`}
              </Alert>
            ) : null}
            <p className="text-xs text-[#554c66]">
              During Free Public Beta, invitation emails use Resend sandbox (
              <code>onboarding@resend.dev</code>) and only reach permitted test addresses. If
              external delivery is unavailable, no invitation is created or sent.
            </p>
            {canInviteTeam ? (
              <div className="grid gap-3 sm:grid-cols-3 items-end">
                <Input
                  id="wiz-invite-email"
                  label="Colleague Email"
                  type="email"
                  placeholder="rep@company.example"
                  value={inviteEmail}
                  onChange={(e) => setInviteEmail(e.target.value)}
                />
                <div>
                  <label
                    htmlFor="wiz-invite-role"
                    className="mb-1.5 block text-sm font-semibold text-[#221933]"
                  >
                    Role
                  </label>
                  <select
                    id="wiz-invite-role"
                    value={inviteRole}
                    onChange={(e) => setInviteRole(e.target.value as SystemRole)}
                    className="w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
                  >
                    {INVITE_ROLES.map((r) => (
                      <option key={r} value={r}>
                        {r}
                      </option>
                    ))}
                  </select>
                </div>
                <Button
                  type="button"
                  variant="secondary"
                  disabled={!inviteEmail.trim() || inviteMutation.isPending}
                  onClick={() =>
                    inviteMutation.mutate({ email: inviteEmail.trim(), role: inviteRole })
                  }
                >
                  Send Invite
                </Button>
              </div>
            ) : null}
          </div>
        ) : null}

        {activeStep === "ai_settings" ? (
          <div className="space-y-4">
            <h2 className="text-lg font-bold text-[#1c1726]">
              Step 6 — AI Assistant &amp; Cloud Opt-In Policy
            </h2>
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label htmlFor="wiz-ai-tone" className="mb-1.5 block text-sm font-semibold text-[#221933]">
                  Assistant Tone
                </label>
                <select
                  id="wiz-ai-tone"
                  value={aiTone}
                  onChange={(e) => setAiTone(e.target.value as AiToneName)}
                  disabled={!canEditOrg}
                  className="w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9] disabled:bg-[#f3efe8]"
                >
                  <option value="professional">Professional</option>
                  <option value="friendly">Friendly</option>
                  <option value="concise">Concise</option>
                  <option value="consultative">Consultative</option>
                </select>
              </div>
              <Input
                id="wiz-ai-lang"
                label="Response Language"
                value={aiLanguage}
                onChange={(e) => setAiLanguage(e.target.value)}
                disabled={!canEditOrg}
              />
            </div>
            <div>
              <label htmlFor="wiz-ai-rules" className="mb-1.5 block text-sm font-semibold text-[#221933]">
                Human Escalation Rules (one per line)
              </label>
              <textarea
                id="wiz-ai-rules"
                rows={3}
                value={escalationText}
                onChange={(e) => setEscalationText(e.target.value)}
                disabled={!canEditOrg}
                placeholder="Customer asks for a supervisor&#10;Custom bulk discount request"
                className="w-full rounded-xl border border-[#d4cab9] bg-[#faf8f5] px-3.5 py-2.5 text-sm text-[#1c1726] placeholder:text-[#716784] focus:border-[#6d28d9] focus:bg-[#fffdf9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9] disabled:bg-[#f3efe8]"
              />
            </div>

            <div className="space-y-3 rounded-xl border border-[#f7dca2] bg-[#fef6e4] p-4">
              <label className="flex items-start gap-2.5 text-sm font-semibold text-[#78350f]">
                <input
                  id="wiz-cloud-optin"
                  type="checkbox"
                  checked={cloudOptIn}
                  disabled={!canEditOrg}
                  onChange={(e) => {
                    setCloudOptIn(e.target.checked);
                    if (!e.target.checked) {
                      setCloudConfirmPhrase("");
                    }
                  }}
                  className="mt-1 h-4 w-4 rounded border-[#d97706] accent-[#b45309]"
                />
                <span>
                  Enable optional Cloud LLM Fallback (required for Google Gemini and
                  configured cloud AI providers)
                </span>
              </label>
              {cloudOptIn ? (
                <Input
                  id="wiz-cloud-confirm"
                  label={`Type "${setup?.ai_settings.required_confirmation_phrase ?? "ENABLE CLOUD INFERENCE"}" to confirm`}
                  placeholder="ENABLE CLOUD INFERENCE"
                  value={cloudConfirmPhrase}
                  onChange={(e) => setCloudConfirmPhrase(e.target.value)}
                  disabled={!canEditOrg}
                />
              ) : (
                <p className="text-xs text-[#92400e]">
                  Cloud AI opt-in is unchecked; opt in above and enter the confirmation phrase to
                  permit workspace cloud model requests.
                </p>
              )}
            </div>
          </div>
        ) : null}

        {activeStep === "privacy" ? (
          <div className="space-y-4">
            <h2 className="text-lg font-bold text-[#1c1726]">
              Step 7 — Privacy, Data Retention &amp; Consent Copy
            </h2>
            {!canEditOrg ? (
              <Alert variant="info" title="Owner or Admin permission required">
                Permission <code>org:write</code> is required to modify retention bounds and consent
                settings.
              </Alert>
            ) : null}
            <div className="grid gap-4 sm:grid-cols-3">
              <Input
                id="wiz-ret-transcript"
                label="Transcript Retention (7–3650 days)"
                type="number"
                value={String(transcriptDays)}
                onChange={(e) => setTranscriptDays(Number(e.target.value))}
                disabled={!canEditOrg}
              />
              <Input
                id="wiz-ret-audit"
                label="Audit Log Retention (30–3650 days)"
                type="number"
                value={String(auditDays)}
                onChange={(e) => setAuditDays(Number(e.target.value))}
                disabled={!canEditOrg}
              />
              <Input
                id="wiz-ret-audio-days"
                label="Audio Retention (1–365 days)"
                type="number"
                value={String(audioDays)}
                onChange={(e) => setAudioDays(Number(e.target.value))}
                disabled={!canEditOrg || !audioRetentionEnabled}
              />
            </div>
            <label className="flex items-center gap-2 text-sm text-[#1c1726]">
              <input
                id="wiz-audio-retention"
                type="checkbox"
                checked={audioRetentionEnabled}
                onChange={(e) => setAudioRetentionEnabled(e.target.checked)}
                disabled={!canEditOrg}
                className="h-4 w-4 rounded border-[#d4cab9] accent-[#6d28d9]"
              />
              Retain call audio recordings (disabled by default)
            </label>
            <div>
              <label htmlFor="wiz-consent-copy" className="mb-1.5 block text-sm font-semibold text-[#221933]">
                Caller Disclosure / Consent Notice
              </label>
              <textarea
                id="wiz-consent-copy"
                rows={3}
                value={consentNotice}
                onChange={(e) => setConsentNotice(e.target.value)}
                disabled={!canEditOrg}
                className="w-full rounded-xl border border-[#d4cab9] bg-[#faf8f5] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:bg-[#fffdf9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9] disabled:bg-[#f3efe8]"
              />
            </div>
          </div>
        ) : null}

        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#efe8dc] pt-4">
          <Button
            type="button"
            variant="secondary"
            disabled={activeIndex <= 0 || stepMutation.isPending}
            onClick={goPrevious}
          >
            Back
          </Button>
          <Button
            type="button"
            isLoading={stepMutation.isPending}
            disabled={stepMutation.isPending || !canEditOrg}
            onClick={handleSaveCurrentStep}
          >
            {activeIndex === STEP_META.length - 1 ? "Complete Setup" : "Save & Continue"}
          </Button>
        </div>
      </section>
    </div>
  );
}
