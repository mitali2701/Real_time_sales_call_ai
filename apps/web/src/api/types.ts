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


