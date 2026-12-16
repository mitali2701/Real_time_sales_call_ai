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

export interface ResendVerificationIn {
  email: string;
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
  delivery_mode?: string;
  invite_url?: string | null;
}

export interface InvitationCreateIn {
  email: string;
  role: SystemRole;
  delivery_mode?: "email" | "link";
}

export interface AuthProvidersOut {
  github_oauth_enabled: boolean;
  max_orgs_per_user: number;
  invite_links_enabled: boolean;
}

export interface LinkedOAuthIdentityOut {
  provider: string;
  provider_login: string;
  verified_email: string;
  linked_at: string;
}

export interface MeOAuthOut {
  github_oauth_enabled: boolean;
  has_password: boolean;
  identities: LinkedOAuthIdentityOut[];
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

export type ConsentType = "recording" | "transcription" | "ai_analysis";
export type LawfulBasis =
  | "customer_affirmative"
  | "contractual_notice"
  | "uploader_attestation";
export type SpeakerRole = "salesperson" | "customer" | "unknown";

export interface ConversationCreateIn {
  customer_id?: string | null;
  branch_id?: string | null;
  channel?: "upload" | "live" | "phone" | "web";
  title?: string;
  language?: string;
}

export interface ConversationOut {
  id: string;
  org_id: string;
  customer_id: string | null;
  branch_id: string | null;
  owner_user_id: string | null;
  channel: string;
  title: string;
  language: string;
  duration_seconds: number | null;
  status: string;
  handoff_required: boolean;
  handoff_reason: string;
  started_at: string;
  expires_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ConsentDecisionIn {
  consent_type: ConsentType;
  granted: boolean;
  lawful_basis?: LawfulBasis;
  notice_version?: string;
  delete_derived_data?: boolean;
}

export interface ConsentOut {
  id: string;
  org_id: string;
  conversation_id: string;
  customer_id: string | null;
  consent_type: string;
  granted: boolean;
  notice_version: string;
  notice_text: string;
  lawful_basis: string;
  captured_by: string | null;
  captured_at: string;
  withdrawn_at: string | null;
  derived_data_deleted: boolean;
}

export interface ConsentStateOut {
  conversation_id: string;
  effective: Record<string, boolean>;
  history: ConsentOut[];
}

export interface LiveGateOut {
  conversation_id: string;
  allowed: boolean;
  effective: Record<string, boolean>;
}

export interface TranscriptWordOut {
  word: string;
  start_ms?: number;
  end_ms?: number;
  probability?: number;
}

export interface TranscriptSegmentOut {
  id: string;
  conversation_id: string;
  segment_index: number;
  speaker_label: string;
  speaker_role: SpeakerRole;
  start_ms: number;
  end_ms: number;
  text: string;
  confidence: number | null;
  words: TranscriptWordOut[];
  created_at: string;
}

export interface AudioUploadOut {
  conversation_id: string;
  job: JobOut;
  segments: TranscriptSegmentOut[];
}

export interface SpeakerAssignmentIn {
  speaker_label: string;
  role: SpeakerRole;
  mapped_user_id?: string | null;
  mapped_customer_id?: string | null;
}

export interface SpeakersUpdateIn {
  speakers: SpeakerAssignmentIn[];
}

export interface ParticipantOut {
  id: string;
  conversation_id: string;
  speaker_label: string;
  role: SpeakerRole;
  confidence: number | null;
  is_user_confirmed: boolean;
  mapped_user_id: string | null;
  mapped_customer_id: string | null;
  updated_at: string;
}

export interface SpeakersResponseOut {
  conversation_id: string;
  participants: ParticipantOut[];
  customer_utterance_count: number;
}

export interface ConversationAnalysisV1Out {
  schema_version: string;
  sentiment: { label: string; score: number };
  intent: string;
  entities: {
    product: string[];
    price: string[];
    feature: string[];
    budget: string | null;
    dates: string[];
  };
  requirements: string[];
  objections: string[];
  summary: string;
  ai_reply: string;
  next_questions: string[];
  objection_handling: string;
  product_recommendation: Array<Record<string, unknown>>;
  provenance: {
    model: string;
    digest: string;
    tier: string;
    latency_ms: number;
    provider?: string;
  };
}

export interface ConversationDetailOut {
  conversation: ConversationOut;
  segments: TranscriptSegmentOut[];
  analysis: ConversationAnalysisV1Out | null;
}

export interface HandoffIn {
  reason: string;
}

export interface CrmTag {
  id: string;
  org_id: string;
  name: string;
  color: string;
  created_at: string;
}

export interface CrmCustomer {
  id: string;
  org_id: string;
  full_name: string;
  email: string;
  phone: string;
  source: string;
  owner_user_id: string | null;
  preferences: Record<string, unknown>;
  tags: CrmTag[];
  created_at: string;
  updated_at: string;
}

export interface CrmInteraction {
  id: string;
  org_id: string;
  customer_id: string;
  lead_id: string | null;
  conversation_id: string | null;
  ticket_id: string | null;
  task_id: string | null;
  interaction_type: string;
  summary: string;
  actor_user_id: string | null;
  created_at: string;
}

export interface CrmLead {
  id: string;
  org_id: string;
  customer_id: string;
  customer_name: string | null;
  title: string;
  stage: string;
  score: number;
  source: string;
  assigned_to: string | null;
  interested_product_ids: string[];
  created_from_conversation: string | null;
  idempotency_key: string | null;
  notes: string;
  tags: CrmTag[];
  created_at: string;
  updated_at: string;
}

export type CrmTaskStatus = "open" | "in_progress" | "completed" | "cancelled";

export interface CrmTask {
  id: string;
  org_id: string;
  title: string;
  description: string;
  status: CrmTaskStatus;
  due_at: string | null;
  assigned_to: string | null;
  customer_id: string | null;
  lead_id: string | null;
  ticket_id: string | null;
  created_by: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface CrmCustomerDetail {
  customer: CrmCustomer;
  timeline: CrmInteraction[];
  leads: CrmLead[];
  tasks: CrmTask[];
}

export interface CreateCustomerPayload {
  full_name: string;
  email?: string;
  phone?: string;
  source?: string;
}

export interface CreateLeadPayload {
  customer_id: string;
  title: string;
  stage?: string;
  score?: number;
  source?: string;
  assigned_to?: string | null;
  interested_product_ids?: string[];
  created_from_conversation?: string | null;
  idempotency_key?: string;
  confirmed?: boolean;
  notes?: string;
}

export interface UpdateLeadPayload {
  title?: string;
  stage?: string;
  score?: number;
  assigned_to?: string | null;
  notes?: string;
}

export interface CreateTaskPayload {
  title: string;
  description?: string;
  due_at?: string | null;
  assigned_to?: string | null;
  customer_id?: string | null;
  lead_id?: string | null;
}

export interface UpdateTaskPayload {
  title?: string;
  status?: CrmTaskStatus;
  due_at?: string | null;
  assigned_to?: string | null;
}

export interface AnalyticsSummaryOut {
  org_id: string;
  from_date: string | null;
  to_date: string | null;
  branch_id: string | null;
  conversations_count: number;
  leads_count: number;
  open_tasks_count: number;
  overdue_tasks_count: number;
  tickets_count: number;
  leads_by_stage: Record<string, number>;
  has_any_data: boolean;
}

export type AnalyticsMetric =
  | "conversations"
  | "leads"
  | "tickets"
  | "intents"
  | "objections"
  | "popular_products";

export interface TimeSeriesPointOut {
  bucket: string;
  count: number;
}

export interface BreakdownItemOut {
  key: string;
  label: string;
  count: number;
}

export interface AnalyticsSeriesOut {
  org_id: string;
  metric: AnalyticsMetric;
  from_date: string | null;
  to_date: string | null;
  branch_id: string | null;
  total: number;
  series: TimeSeriesPointOut[];
  breakdown: BreakdownItemOut[];
}

export interface ExportCreateIn {
  metric: AnalyticsMetric;
  format?: "csv";
  from_date?: string | null;
  to_date?: string | null;
  branch_id?: string | null;
}

export interface ExportJobOut {
  id: string;
  org_id: string;
  metric: AnalyticsMetric;
  format: string;
  state: string;
  row_count: number;
  download_url: string;
  created_at: string;
  finished_at: string | null;
}

export interface ProductRecommendationOut {
  product_id: string;
  sku: string;
  name: string;
  verified_price: string;
  reason: string;
  sources: string[];
}

export interface CopilotSuggestionsOut {
  ai_reply: string;
  next_questions: string[];
  objection_handling: string;
  product_recommendation: ProductRecommendationOut[];
  escalation_note: string;
}

export interface LeadDraftOut {
  draft_only: true;
  conversation_id: string;
  intent: string;
  budget_detected: string | null;
  recommended_product_ids: string[];
  notes: string;
}

export interface SalesCopilotOut {
  conversation_id: string;
  suggestions: CopilotSuggestionsOut;
  provenance: {
    model: string;
    digest: string;
    tier: string;
    latency_ms: number;
    provider?: string;
  };
  sources: string[];
  lead_draft: LeadDraftOut;
}

export type TicketStatus = "draft" | "open" | "in_progress" | "resolved" | "closed";
export type TicketPriority = "low" | "normal" | "high" | "urgent";
export type TicketSource = "manual" | "assistant" | "conversation_handoff";
export type EscalationReason =
  | "customer_request"
  | "low_confidence"
  | "policy_question"
  | "pricing_question"
  | "complaint"
  | "technical_issue"
  | "other";

export interface SupportTicketOut {
  id: string;
  org_id: string;
  subject: string;
  description: string;
  status: TicketStatus;
  priority: TicketPriority;
  escalation_reason: string;
  source: TicketSource;
  assigned_to: string | null;
  customer_id: string | null;
  conversation_id: string | null;
  created_by: string | null;
  confirmed_by: string | null;
  confirmed_at: string | null;
  resolved_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface CreateTicketPayload {
  subject: string;
  description?: string;
  priority?: TicketPriority;
  escalation_reason?: EscalationReason;
  source?: TicketSource;
  assigned_to?: string | null;
  customer_id?: string | null;
  conversation_id?: string | null;
}

export interface UpdateTicketPayload {
  subject?: string;
  description?: string;
  status?: "open" | "in_progress" | "resolved" | "closed";
  priority?: TicketPriority;
  escalation_reason?: EscalationReason;
  assigned_to?: string | null;
}

export interface ConfirmTicketPayload {
  subject?: string;
  description?: string;
  priority?: TicketPriority;
  assigned_to?: string | null;
}

export interface AssistantAskIn {
  question: string;
  conversation_id?: string | null;
  branch_id?: string | null;
  kind?: KnowledgeKind | null;
}

export interface AssistantSourceOut {
  id: string;
  source_type: "knowledge" | "product";
  title: string;
  section: string | null;
  snippet: string;
  signal_score: number;
}

export interface EscalationTicketDraftOut {
  subject: string;
  description: string;
  priority: TicketPriority;
  escalation_reason: EscalationReason;
  source: "assistant";
  conversation_id: string | null;
}

export interface AssistantAskOut {
  text: string;
  citations: string[];
  sources: AssistantSourceOut[];
  confidence: number;
  refused: boolean;
  escalation_recommended: boolean;
  escalation_draft: EscalationTicketDraftOut;
  provenance: {
    model: string;
    digest: string;
    tier: string;
    latency_ms: number;
    provider?: string;
  };
  injection_flagged: boolean;
}

export type WorkflowTrigger = "lead.created" | "ticket.escalated";
export type WorkflowActionType =
  | "create_follow_up_task"
  | "notify_assignee"
  | "request_status_approval";

export interface WorkflowActionSpec {
  type: WorkflowActionType;
  title_template?: string;
  description_template?: string;
  due_in_hours?: number;
  target_stage?: string;
  approval_action?: string;
}

export interface WorkflowIn {
  name: string;
  trigger_event: WorkflowTrigger;
  conditions?: {
    min_score?: number | null;
    stages?: string[];
    priorities?: string[];
  };
  actions: WorkflowActionSpec[];
  is_enabled?: boolean;
  retry_max?: number;
}

export interface WorkflowOut {
  id: string;
  org_id: string;
  name: string;
  trigger_event: WorkflowTrigger;
  conditions: Record<string, unknown>;
  actions: Record<string, unknown>[];
  is_enabled: boolean;
  retry_max: number;
  created_by: string | null;
  created_at: string;
  updated_at: string;
}

export interface WorkflowExecutionOut {
  id: string;
  org_id: string;
  workflow_id: string;
  trigger_event: string;
  idempotency_key: string;
  status: string;
  attempts: number;
  max_attempts: number;
  last_error: string;
  context_json: Record<string, unknown>;
  result_json: Record<string, unknown>;
  finished_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface ApprovalOut {
  id: string;
  org_id: string;
  execution_id: string | null;
  action_type: string;
  target_type: string;
  target_id: string | null;
  requested_by: string;
  requested_by_user_id: string | null;
  payload_json: Record<string, unknown>;
  status: "pending" | "approved" | "rejected";
  decided_by: string | null;
  decision_reason: string;
  decided_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface NotificationOut {
  id: string;
  org_id: string;
  user_id: string | null;
  title: string;
  body: string;
  kind: string;
  resource_type: string;
  resource_id: string | null;
  is_read: boolean;
  created_at: string;
}

export interface ReadyStatusOut {
  status: string;
  database: string;
  model_adapter: string;
}

export interface SttHealthOut {
  backend: string;
  is_stub: boolean;
  ready: boolean;
  model: string;
  max_audio_bytes: number;
  max_audio_minutes: number;
  ffmpeg_available?: boolean;
  max_cloud_audio_bytes?: number | null;
  detail: string;
}

export interface AiHealthOut {
  status: string;
  provider: string;
  primary_model: string;
  secondary_model: string;
  fallback_model: string;
  primary_healthy: boolean;
  secondary_healthy: boolean;
  fallback_healthy: boolean;
  fallback_provider: string;
  fallback_active: boolean;
  latency_ms: number;
}

export interface PasswordChangeIn {
  current_password: string;
  new_password: string;
}

export interface MeExportMembershipOut {
  org_id: string;
  organization_name: string;
  industry: string;
  role: string;
  membership_status: string;
}

export interface MeExportOut {
  exported_at: string;
  user_id: string;
  email: string;
  email_verified_at: string | null;
  mfa_enabled: boolean;
  active_org_id: string | null;
  active_role: string | null;
  memberships: MeExportMembershipOut[];
}

export interface CustomerPatchIn {
  full_name?: string;
  email?: string;
  phone?: string;
  source?: string;
}

export interface RetentionPurgeOut {
  conversations_deleted: number;
  audio_blobs_removed: number;
}

export interface PrivacyDeleteOut {
  customer_id: string;
  conversations_deleted: number;
  audio_blobs_removed: number;
}

export interface PrivacyExportOut {
  exported_at: string;
  customer: {
    id: string;
    org_id: string;
    full_name: string;
    email: string;
    phone: string;
    source: string;
    created_at: string;
    updated_at: string;
  };
  conversations: Array<{
    conversation: ConversationOut;
    consent_history: ConsentOut[];
    segments: Array<{
      id: string;
      segment_index: number;
      speaker_label: string;
      speaker_role: string;
      start_ms: number;
      end_ms: number;
      text: string;
    }>;
  }>;
}




