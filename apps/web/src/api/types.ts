export type SystemRole =
  | "owner"
  | "admin"
  | "manager"
  | "sales"
  | "support"
  | "analyst"
  | "read_only";

export type OrgStatus = "active" | "suspended";
export type MembershipStatus = "active" | "suspended";
export type InvitationStatus = "pending" | "accepted" | "revoked" | "rejected";
export type AuditResult = "success" | "failure" | "denied";

export interface ProblemDetail {
  type: string;
  title: string;
  status: number;
  detail: string;
  instance?: string;
  request_id?: string;
}

export interface MessageOut {
  message: string;
}

export interface SessionOut {
  user_id: string;
  email: string;
  active_org_id: string | null;
  role: string | null;
  csrf_token: string;
  expires_at: string;
  mfa_required?: boolean;
  mfa_verified?: boolean;
}

export interface MeOut {
  user_id: string;
  email: string;
  active_org_id: string | null;
  role: string | null;
  csrf_token: string;
  email_verified_at: string;
  expires_at: string;
  mfa_enabled?: boolean;
  mfa_verified?: boolean;
}

export interface MfaStatusOut {
  enabled: boolean;
  recovery_codes_remaining: number;
  step_up_verified: boolean;
}

export interface MfaEnrollOut {
  secret: string;
  otpauth_uri: string;
  key_id: string;
}

export interface MfaRecoveryCodesOut {
  recovery_codes: string[];
}

export interface RegisterIn {
  email: string;
  password: string;
  organization_name: string;
  industry?: string;
}

export interface LoginIn {
  email: string;
  password: string;
}

export interface PasswordResetRequestIn {
  email: string;
}

export interface PasswordResetConfirmIn {
  token: string;
  new_password: string;
}

export interface OrgOut {
  id: string;
  name: string;
  industry: string;
  status: OrgStatus;
  plan: string;
  role: string | null;
  created_at: string;
  updated_at: string;
}

export interface OrgMembershipSummaryOut {
  id: string;
  name: string;
  industry: string;
  status: OrgStatus;
  plan: string;
  role: SystemRole;
  membership_status: MembershipStatus;
  created_at: string;
  updated_at: string;
}

export interface OrgCreateIn {
  name: string;
  industry?: string;
}

export interface OrgUpdateIn {
  name?: string;
  industry?: string;
  status?: OrgStatus;
}

export interface MemberOut {
  id: string;
  org_id: string;
  user_id: string;
  email: string;
  role: SystemRole;
  status: MembershipStatus;
  created_at: string;
  updated_at: string;
}

export interface MemberUpdateIn {
  role?: SystemRole;
  status?: MembershipStatus;
}

export interface InvitationOut {
  id: string;
  org_id: string;
  email: string;
  role: SystemRole;
  status: InvitationStatus;
  expires_at: string;
  accepted_at: string | null;
  created_at: string;
}

export interface InvitationCreateIn {
  email: string;
  role: SystemRole;
}

export interface InvitationAcceptIn {
  token: string;
  password?: string;
}

export interface InvitationRejectIn {
  token: string;
}

export interface AuditLogOut {
  id: number;
  org_id: string | null;
  actor_user_id: string | null;
  action: string;
  target_type: string;
  target_id: string | null;
  result: AuditResult;
  request_id: string;
  diff_summary: Record<string, unknown>;
  created_at: string;
}

export interface AuditPageOut {
  items: AuditLogOut[];
  next_cursor: number | null;
}

export type TemplateSupportClass = "class_a" | "class_b";

export interface IndustryTemplateSummaryOut {
  id: string;
  slug: string;
  version: string;
  name: string;
  description: string;
  support_class: TemplateSupportClass;
  schema_version: string;
  intent_count: number;
  product_field_count: number;
  compliance_notice?: string | null;
}

export interface ProductPropertySchemaSpec {
  type: "string" | "number" | "integer" | "boolean" | "array";
  title: string;
  description?: string;
  enum?: string[];
  minimum?: number;
  maximum?: number;
  minLength?: number;
  items_type?: "string" | "number";
}

export interface EffectiveProductSchema {
  $schema?: string;
  type: string;
  properties: Record<string, ProductPropertySchemaSpec>;
  required: string[];
  additionalProperties?: boolean;
}

export interface TemplateDisclaimerOut {
  code: string;
  severity: "info" | "warning" | "compliance";
  text: string;
}

export interface IndustryTemplateDefinitionOut {
  schema_version: string;
  slug: string;
  version: string;
  name: string;
  description: string;
  support_class: TemplateSupportClass;
  compliance_notice?: string | null;
  intents: Array<{ code: string; label: string; description: string; category: string }>;
  product_schema: EffectiveProductSchema;
  entity_types: Array<{ name: string; label: string; value_type: string; required_for_summary: boolean }>;
  pipeline_stages: Array<{ key: string; label: string; order: number; terminal: boolean }>;
  disclaimers: TemplateDisclaimerOut[];
}

export interface IndustryTemplateDetailOut {
  id: string;
  slug: string;
  version: string;
  name: string;
  description: string;
  support_class: TemplateSupportClass;
  schema_version: string;
  definition: IndustryTemplateDefinitionOut;
  json_schema?: Record<string, unknown> | null;
}

export interface OrgTemplateApplyIn {
  slug: string;
  version?: string;
  preserve_overrides?: boolean;
  custom_overrides?: Record<string, unknown>;
}

export interface OrgTemplateStateOut {
  org_id: string;
  template_slug: string;
  template_version: string;
  latest_available_version: string;
  upgrade_available: boolean;
  template_snapshot: IndustryTemplateDefinitionOut;
  effective_template: IndustryTemplateDefinitionOut;
  effective_product_schema: EffectiveProductSchema;
  custom_overrides: Record<string, unknown>;
  updated_at: string;
}

export type ProductKind = "product" | "service";
export type ProductStatus = "active" | "draft" | "archived";
export type DiscountType = "percent" | "fixed_amount" | "bundle";
export type ProductSort = "newest" | "name_asc" | "price_asc" | "price_desc";

export interface ProductCreateIn {
  kind: ProductKind;
  sku: string;
  name: string;
  description?: string;
  attributes: Record<string, unknown>;
  price: number;
  currency?: string;
  status?: ProductStatus;
}

export interface ProductUpdateIn {
  kind?: ProductKind;
  sku?: string;
  name?: string;
  description?: string;
  attributes?: Record<string, unknown>;
  price?: number;
  currency?: string;
  status?: ProductStatus;
}

export interface ProductOut {
  id: string;
  org_id: string;
  kind: ProductKind;
  sku: string;
  name: string;
  description: string;
  attributes: Record<string, unknown>;
  price: number;
  currency: string;
  status: ProductStatus;
  created_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface ProductPageOut {
  items: ProductOut[];
  total: number;
  limit: number;
  offset: number;
}

export interface OfferCreateIn {
  product_id?: string | null;
  title: string;
  description?: string;
  discount_type: DiscountType;
  discount_value: number;
  valid_from: string;
  valid_until: string;
  conditions?: Record<string, unknown>;
  is_active?: boolean;
}

export interface OfferUpdateIn {
  title?: string;
  description?: string;
  discount_type?: DiscountType;
  discount_value?: number;
  valid_from?: string;
  valid_until?: string;
  conditions?: Record<string, unknown>;
  is_active?: boolean;
}

export interface OfferOut {
  id: string;
  org_id: string;
  product_id: string | null;
  title: string;
  description: string;
  discount_type: DiscountType;
  discount_value: number;
  valid_from: string;
  valid_until: string;
  conditions: Record<string, unknown>;
  is_active: boolean;
  is_currently_valid: boolean;
  created_at: string;
  updated_at: string;
}

export type OnboardingStepName =
  | "organization"
  | "business_profile"
  | "products"
  | "knowledge"
  | "team"
  | "ai_settings"
  | "privacy";

export type AiToneName = "professional" | "friendly" | "concise" | "consultative";

export interface BusinessProfileIn {
  timezone: string;
  default_language?: string;
  supported_languages?: string[];
  phone_format?: string;
  description?: string;
  website_url?: string;
  operating_hours?: Record<string, string>;
}

export interface BranchOut {
  id: string;
  org_id: string;
  name: string;
  city: string;
  address: string;
  phone: string;
  operating_hours: Record<string, string>;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface BranchCreateIn {
  name: string;
  city?: string;
  address?: string;
  phone?: string;
  operating_hours?: Record<string, string>;
  is_active?: boolean;
}

export interface AiSettingsOut {
  tone: string;
  response_language: string;
  escalation_rules: string[];
  cloud_opt_in: boolean;
  required_confirmation_phrase: string;
}

export interface AiSettingsUpdateIn {
  tone: AiToneName;
  response_language: string;
  escalation_rules: string[];
  cloud_opt_in: boolean;
  cloud_opt_in_confirmation?: string | null;
}

export interface RetentionPolicyOut {
  transcript_days: number;
  audit_days: number;
  audio_retention_enabled: boolean;
  audio_days: number;
  consent_notice: string;
  updated_at: string;
}

export interface RetentionPolicyUpdateIn {
  transcript_days: number;
  audit_days: number;
  audio_retention_enabled: boolean;
  audio_days: number;
  consent_notice: string;
}

export interface OrgSetupStepIn {
  step: OnboardingStepName;
  organization_name?: string;
  template_slug?: string;
  preserve_overrides?: boolean;
  business_profile?: BusinessProfileIn;
  ai_settings?: AiSettingsUpdateIn;
  retention?: RetentionPolicyUpdateIn;
}

export interface OrgSetupStateOut {
  org_id: string;
  organization_name: string;
  industry: string;
  template_slug: string;
  template_version: string;
  completed_steps: OnboardingStepName[];
  next_step: OnboardingStepName | null;
  is_completed: boolean;
  business_profile: Record<string, unknown>;
  ai_settings: AiSettingsOut;
  retention: RetentionPolicyOut;
  branches_count: number;
  products_count: number;
  knowledge_documents_count: number;
  members_and_invites_count: number;
  updated_at: string;
}

export type KnowledgeKind = "faq" | "policy" | "catalog" | "manual";

export interface KnowledgeDocumentOut {
  id: string;
  org_id: string;
  title: string;
  kind: string;
  language: string;
  branch_id: string | null;
  active_version_id: string | null;
  status: string;
  failure_reason: string | null;
  warning_flags: string[];
  created_at: string;
  updated_at: string;
}

export interface KnowledgeVersionOut {
  id: string;
  version_number: number;
  status: string;
  is_active: boolean;
  failure_reason: string | null;
  warning_flags: string[];
  page_count: number | null;
  chunk_count: number;
  created_at: string;
  activated_at: string | null;
}

export interface JobOut {
  id: string;
  org_id: string;
  job_type: string;
  resource_type: string;
  resource_id: string;
  state: string;
  attempts: number;
  max_attempts: number;
  last_error: string | null;
  created_at: string;
  updated_at: string;
  finished_at: string | null;
}

export interface KnowledgeUploadOut {
  document: KnowledgeDocumentOut;
  version: KnowledgeVersionOut;
  job: JobOut;
  warnings: string[];
}

export interface KnowledgeDocumentDetailOut {
  document: KnowledgeDocumentOut;
  versions: KnowledgeVersionOut[];
}

export interface KnowledgeSearchIn {
  query: string;
  kind?: KnowledgeKind | null;
  branch_id?: string | null;
  language?: string | null;
  top_k?: number;
}

export interface KnowledgeSearchHitOut {
  chunk_id: string;
  document_id: string;
  document_title: string;
  version_number: number;
  kind: string;
  section: string | null;
  page_number: number | null;
  language: string;
  branch_id: string | null;
  content: string;
  rrf_score: number;
  vector_score: number | null;
  keyword_score: number | null;
  signal_score: number;
  untrusted_data: boolean;
}

export interface KnowledgeSearchOut {
  query: string;
  abstained: boolean;
  message: string | null;
  hits: KnowledgeSearchHitOut[];
  vector_candidates: number;
  keyword_candidates: number;
  threshold_applied: number;
}


