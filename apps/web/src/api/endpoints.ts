import { clearCsrfToken, setCsrfToken } from "../lib/csrf";
import { apiDownloadText, apiRequest, buildApiUrl } from "./client";
import type {
  AiHealthOut,
  AiSettingsOut,
  AiSettingsUpdateIn,
  AnalyticsMetric,
  AnalyticsSeriesOut,
  AnalyticsSummaryOut,
  ExportCreateIn,
  ExportJobOut,
  ApprovalOut,
  AssistantAskIn,
  AssistantAskOut,
  AuditPageOut,
  AuditResult,
  BranchCreateIn,
  BranchOut,
  ConfirmTicketPayload,
  CreateTicketPayload,
  CustomerPatchIn,
  IndustryTemplateDetailOut,
  IndustryTemplateSummaryOut,
  InvitationAcceptIn,
  InvitationCreateIn,
  InvitationOut,
  InvitationRejectIn,
  JobOut,
  KnowledgeDocumentDetailOut,
  KnowledgeDocumentOut,
  KnowledgeKind,
  KnowledgeSearchIn,
  KnowledgeSearchOut,
  KnowledgeUploadOut,
  AudioUploadOut,
  AuthProvidersOut,
  ConsentDecisionIn,
  ConsentOut,
  ConsentStateOut,
  ConversationAnalysisV1Out,
  ConversationCreateIn,
  ConversationDetailOut,
  ConversationOut,
  CreateCustomerPayload,
  CreateLeadPayload,
  CreateTaskPayload,
  CrmCustomer,
  CrmCustomerDetail,
  CrmLead,
  CrmTag,
  MeExportOut,
  MeOAuthOut,
  NotificationOut,
  PasswordChangeIn,
  PrivacyDeleteOut,
  PrivacyExportOut,
  RetentionPolicyOut,
  RetentionPolicyUpdateIn,
  RetentionPurgeOut,
  CrmTask,
  HandoffIn,
  LiveGateOut,
  SalesCopilotOut,
  SpeakersResponseOut,
  SpeakersUpdateIn,
  SupportTicketOut,
  UpdateLeadPayload,
  UpdateTaskPayload,
  UpdateTicketPayload,
  LoginIn,
  MemberOut,
  MemberUpdateIn,
  MeOut,
  MessageOut,
  MfaEnrollOut,
  MfaRecoveryCodesOut,
  MfaStatusOut,
  OfferCreateIn,
  OfferOut,
  OfferUpdateIn,
  OrgCreateIn,
  OrgMembershipSummaryOut,
  OrgOut,
  OrgSetupStateOut,
  OrgSetupStepIn,
  OrgTemplateApplyIn,
  OrgTemplateStateOut,
  OrgUpdateIn,
  PasswordResetConfirmIn,
  PasswordResetRequestIn,
  ProductCreateIn,
  ProductKind,
  ProductOut,
  ProductPageOut,
  ProductSort,
  ProductStatus,
  ProductUpdateIn,
  RegisterIn,
  ResendVerificationIn,
  ReadyStatusOut,
  SessionOut,
  SttHealthOut,
  WorkflowExecutionOut,
  WorkflowIn,
  WorkflowOut,
} from "./types";

export async function registerAccount(payload: RegisterIn): Promise<MessageOut> {
  return apiRequest<MessageOut>("/auth/register", { method: "POST", body: payload });
}

export async function resendVerificationEmail(
  payload: ResendVerificationIn,
): Promise<MessageOut> {
  return apiRequest<MessageOut>("/auth/verify/resend", { method: "POST", body: payload });
}

export async function verifyEmailToken(token: string): Promise<void> {
  await apiRequest<void>("/auth/verify", { method: "GET", query: { token } });
}

export async function loginWithPassword(payload: LoginIn): Promise<SessionOut> {
  const session = await apiRequest<SessionOut>("/auth/login", { method: "POST", body: payload });
  setCsrfToken(session.csrf_token);
  return session;
}

export async function logoutSession(): Promise<void> {
  try {
    await apiRequest<void>("/auth/logout", { method: "POST" });
  } finally {
    clearCsrfToken();
  }
}

export async function logoutAllSessions(): Promise<void> {
  try {
    await apiRequest<void>("/auth/logout-all", { method: "POST" });
  } finally {
    clearCsrfToken();
  }
}

export async function requestPasswordReset(payload: PasswordResetRequestIn): Promise<MessageOut> {
  return apiRequest<MessageOut>("/auth/password-reset/request", {
    method: "POST",
    body: payload,
  });
}

export async function confirmPasswordReset(payload: PasswordResetConfirmIn): Promise<void> {
  await apiRequest<void>("/auth/password-reset/confirm", {
    method: "POST",
    body: payload,
  });
}

export async function fetchCurrentUser(): Promise<MeOut> {
  const me = await apiRequest<MeOut>("/me", { method: "GET" });
  setCsrfToken(me.csrf_token);
  return me;
}

export const OAUTH_ERROR_MESSAGES: Record<string, string> = {
  oauth_not_configured: "GitHub sign-in is not enabled on this environment yet.",
  oauth_state_invalid: "Your GitHub sign-in session expired or did not match. Please start again.",
  access_denied: "GitHub authorization was cancelled before completion.",
  github_email_unverified:
    "Your GitHub account needs a verified primary email address to sign in to CONVORA AI.",
  account_exists_use_password:
    "An account with that email already exists. Sign in with your password first, then link GitHub in Security Settings.",
  account_already_linked:
    "This GitHub identity is already linked to a different CONVORA AI account.",
  link_session_mismatch:
    "Your sign-in session changed while linking GitHub. Refresh Security Settings and try again.",
  oauth_provider_failed: "GitHub could not verify your identity right now. Please try again.",
};

export function getOAuthErrorMessage(code: string | null): string | null {
  if (!code) return null;
  return OAUTH_ERROR_MESSAGES[code] ?? OAUTH_ERROR_MESSAGES.oauth_provider_failed;
}

export async function getMfaSessionChallenge(): Promise<SessionOut> {
  const session = await apiRequest<SessionOut>("/auth/mfa/session", { method: "GET" });
  setCsrfToken(session.csrf_token);
  return session;
}

export async function getAuthProviders(): Promise<AuthProvidersOut> {
  return apiRequest<AuthProvidersOut>("/auth/providers", { method: "GET" });
}

export async function getMyOAuthLinks(): Promise<MeOAuthOut> {
  return apiRequest<MeOAuthOut>("/me/oauth", { method: "GET" });
}

export function buildGitHubOAuthStartUrl(options?: {
  next?: string;
  mode?: "login" | "link";
}): string {
  const params = new URLSearchParams();
  if (options?.next) {
    params.set("next", options.next);
  }
  if (options?.mode) {
    params.set("mode", options.mode);
  }
  const qs = params.toString();
  return buildApiUrl(qs ? `/auth/github/start?${qs}` : "/auth/github/start");
}

export async function switchActiveOrg(orgId: string): Promise<SessionOut> {
  const session = await apiRequest<SessionOut>("/auth/switch-org", {
    method: "POST",
    body: { org_id: orgId },
  });
  setCsrfToken(session.csrf_token);
  return session;
}

export async function listUserOrganizations(): Promise<OrgMembershipSummaryOut[]> {
  return apiRequest<OrgMembershipSummaryOut[]>("/orgs", { method: "GET" });
}

export async function createOrganization(payload: OrgCreateIn): Promise<OrgOut> {
  return apiRequest<OrgOut>("/orgs", { method: "POST", body: payload });
}

export async function getActiveOrganization(): Promise<OrgOut> {
  return apiRequest<OrgOut>("/org", { method: "GET" });
}

export async function updateActiveOrganization(payload: OrgUpdateIn): Promise<OrgOut> {
  return apiRequest<OrgOut>("/org", { method: "PUT", body: payload });
}

export async function listOrgMembers(): Promise<MemberOut[]> {
  return apiRequest<MemberOut[]>("/org/members", { method: "GET" });
}

export async function updateOrgMember(memberId: string, payload: MemberUpdateIn): Promise<MemberOut> {
  return apiRequest<MemberOut>(`/org/members/${memberId}`, { method: "PATCH", body: payload });
}

export async function removeOrgMember(memberId: string): Promise<void> {
  await apiRequest<void>(`/org/members/${memberId}`, { method: "DELETE" });
}

export async function listOrgInvitations(): Promise<InvitationOut[]> {
  return apiRequest<InvitationOut[]>("/org/invitations", { method: "GET" });
}

export async function createOrgInvitation(payload: InvitationCreateIn): Promise<InvitationOut> {
  return apiRequest<InvitationOut>("/org/invitations", { method: "POST", body: payload });
}

export async function revokeOrgInvitation(invitationId: string): Promise<void> {
  await apiRequest<void>(`/org/invitations/${invitationId}`, { method: "DELETE" });
}

export async function acceptOrgInvitation(payload: InvitationAcceptIn): Promise<SessionOut> {
  const session = await apiRequest<SessionOut>("/invitations/accept", {
    method: "POST",
    body: payload,
  });
  setCsrfToken(session.csrf_token);
  return session;
}

export async function rejectOrgInvitation(payload: InvitationRejectIn): Promise<void> {
  await apiRequest<void>("/invitations/reject", { method: "POST", body: payload });
}

export async function listAuditLogs(params: {
  action?: string;
  result?: AuditResult;
  before_id?: number;
  limit?: number;
}): Promise<AuditPageOut> {
  return apiRequest<AuditPageOut>("/audit-logs", {
    method: "GET",
    query: params,
  });
}

export async function verifyMfaChallenge(code: string): Promise<SessionOut> {
  const session = await apiRequest<SessionOut>("/auth/mfa/verify", {
    method: "POST",
    body: { code },
  });
  setCsrfToken(session.csrf_token);
  return session;
}

export async function getMfaStatus(): Promise<MfaStatusOut> {
  return apiRequest<MfaStatusOut>("/me/mfa", { method: "GET" });
}

export async function enrollMfa(): Promise<MfaEnrollOut> {
  return apiRequest<MfaEnrollOut>("/me/mfa/enroll", { method: "POST" });
}

export async function confirmMfa(code: string): Promise<MfaRecoveryCodesOut> {
  return apiRequest<MfaRecoveryCodesOut>("/me/mfa/confirm", {
    method: "POST",
    body: { code },
  });
}

export async function stepUpMfa(code: string): Promise<MessageOut> {
  return apiRequest<MessageOut>("/me/mfa/step-up", {
    method: "POST",
    body: { code },
  });
}

export async function regenerateRecoveryCodes(): Promise<MfaRecoveryCodesOut> {
  return apiRequest<MfaRecoveryCodesOut>("/me/mfa/recovery-codes/regenerate", {
    method: "POST",
  });
}

export async function disableMfa(): Promise<MessageOut> {
  return apiRequest<MessageOut>("/me/mfa/disable", { method: "POST" });
}

export async function listIndustryTemplates(): Promise<IndustryTemplateSummaryOut[]> {
  return apiRequest<IndustryTemplateSummaryOut[]>("/industry-templates", { method: "GET" });
}

export async function getIndustryTemplate(
  slug: string,
  version?: string,
): Promise<IndustryTemplateDetailOut> {
  return apiRequest<IndustryTemplateDetailOut>(`/industry-templates/${encodeURIComponent(slug)}`, {
    method: "GET",
    query: version ? { version } : undefined,
  });
}

export async function getActiveOrgTemplate(): Promise<OrgTemplateStateOut> {
  return apiRequest<OrgTemplateStateOut>("/org/template", { method: "GET" });
}

export async function applyOrgTemplate(payload: OrgTemplateApplyIn): Promise<OrgTemplateStateOut> {
  return apiRequest<OrgTemplateStateOut>("/org/template/apply", {
    method: "POST",
    body: payload,
  });
}

export async function listProducts(params?: {
  q?: string;
  kind?: ProductKind;
  status?: ProductStatus;
  sort?: ProductSort;
  limit?: number;
  offset?: number;
}): Promise<ProductPageOut> {
  return apiRequest<ProductPageOut>("/products", { method: "GET", query: params });
}

export async function createProduct(payload: ProductCreateIn): Promise<ProductOut> {
  return apiRequest<ProductOut>("/products", { method: "POST", body: payload });
}

export async function updateProduct(
  productId: string,
  payload: ProductUpdateIn,
): Promise<ProductOut> {
  return apiRequest<ProductOut>(`/products/${encodeURIComponent(productId)}`, {
    method: "PATCH",
    body: payload,
  });
}

export async function deleteProduct(productId: string): Promise<void> {
  await apiRequest<void>(`/products/${encodeURIComponent(productId)}`, { method: "DELETE" });
}

export async function listOffers(params?: {
  product_id?: string;
  active_only?: boolean;
}): Promise<OfferOut[]> {
  return apiRequest<OfferOut[]>("/offers", { method: "GET", query: params });
}

export async function createOffer(payload: OfferCreateIn): Promise<OfferOut> {
  return apiRequest<OfferOut>("/offers", { method: "POST", body: payload });
}

export async function updateOffer(offerId: string, payload: OfferUpdateIn): Promise<OfferOut> {
  return apiRequest<OfferOut>(`/offers/${encodeURIComponent(offerId)}`, {
    method: "PATCH",
    body: payload,
  });
}

export async function deleteOffer(offerId: string): Promise<void> {
  await apiRequest<void>(`/offers/${encodeURIComponent(offerId)}`, { method: "DELETE" });
}

export async function getOrgSetupState(): Promise<OrgSetupStateOut> {
  return apiRequest<OrgSetupStateOut>("/org/setup", { method: "GET" });
}

export async function saveOrgSetupStep(payload: OrgSetupStepIn): Promise<OrgSetupStateOut> {
  return apiRequest<OrgSetupStateOut>("/org/setup", {
    method: "PUT",
    body: payload,
  });
}

export async function listOrgBranches(): Promise<BranchOut[]> {
  return apiRequest<BranchOut[]>("/org/branches", { method: "GET" });
}

export async function createOrgBranch(payload: BranchCreateIn): Promise<BranchOut> {
  return apiRequest<BranchOut>("/org/branches", {
    method: "POST",
    body: payload,
  });
}

export async function listKnowledgeDocuments(): Promise<KnowledgeDocumentOut[]> {
  return apiRequest<KnowledgeDocumentOut[]>("/knowledge/documents", {
    method: "GET",
  });
}

export async function uploadKnowledgeDocument(params: {
  file: File;
  title: string;
  kind: KnowledgeKind;
  language?: string;
  documentId?: string;
}): Promise<KnowledgeUploadOut> {
  const formData = new FormData();
  formData.append("file", params.file);
  formData.append("title", params.title);
  formData.append("kind", params.kind);
  formData.append("language", params.language ?? "en");
  if (params.documentId) {
    formData.append("document_id", params.documentId);
  }
  return apiRequest<KnowledgeUploadOut>("/knowledge/documents", {
    method: "POST",
    body: formData,
  });
}

export async function getKnowledgeDocumentDetail(
  documentId: string,
): Promise<KnowledgeDocumentDetailOut> {
  return apiRequest<KnowledgeDocumentDetailOut>(
    `/knowledge/documents/${encodeURIComponent(documentId)}`,
    { method: "GET" },
  );
}

export async function reindexKnowledgeDocument(documentId: string): Promise<JobOut> {
  return apiRequest<JobOut>(`/knowledge/documents/${encodeURIComponent(documentId)}/reindex`, {
    method: "POST",
  });
}

export async function deleteKnowledgeDocument(documentId: string): Promise<void> {
  await apiRequest<void>(`/knowledge/documents/${encodeURIComponent(documentId)}`, {
    method: "DELETE",
  });
}

export async function getJobStatus(jobId: string): Promise<JobOut> {
  return apiRequest<JobOut>(`/jobs/${encodeURIComponent(jobId)}`, { method: "GET" });
}

export async function searchKnowledgeBase(payload: KnowledgeSearchIn): Promise<KnowledgeSearchOut> {
  return apiRequest<KnowledgeSearchOut>("/knowledge/search", {
    method: "POST",
    body: payload,
  });
}

export async function listConversations(params?: {
  status?: string;
  q?: string;
  limit?: number;
  offset?: number;
}): Promise<ConversationOut[]> {
  return apiRequest<ConversationOut[]>("/conversations", {
    method: "GET",
    query: params,
  });
}

export async function createConversation(payload: ConversationCreateIn): Promise<ConversationOut> {
  return apiRequest<ConversationOut>("/conversations", {
    method: "POST",
    body: payload,
  });
}

export async function getConversationDetail(
  conversationId: string,
): Promise<ConversationDetailOut> {
  return apiRequest<ConversationDetailOut>(`/conversations/${encodeURIComponent(conversationId)}`, {
    method: "GET",
  });
}

export async function deleteConversation(conversationId: string): Promise<void> {
  await apiRequest<void>(`/conversations/${encodeURIComponent(conversationId)}`, {
    method: "DELETE",
  });
}

export async function getConversationConsent(conversationId: string): Promise<ConsentStateOut> {
  return apiRequest<ConsentStateOut>(
    `/conversations/${encodeURIComponent(conversationId)}/consent`,
    { method: "GET" },
  );
}

export async function recordConversationConsent(
  conversationId: string,
  payload: ConsentDecisionIn,
): Promise<ConsentOut> {
  return apiRequest<ConsentOut>(`/conversations/${encodeURIComponent(conversationId)}/consent`, {
    method: "POST",
    body: payload,
  });
}

export async function checkLiveCaptureGate(conversationId: string): Promise<LiveGateOut> {
  return apiRequest<LiveGateOut>(
    `/conversations/${encodeURIComponent(conversationId)}/live-gate`,
    { method: "POST" },
  );
}

export async function uploadConversationAudio(params: {
  conversationId: string;
  file: Blob;
  filename: string;
  language?: string;
  isChunk?: boolean;
  chunkIndex?: number;
}): Promise<AudioUploadOut> {
  const formData = new FormData();
  formData.append("file", params.file, params.filename);
  if (params.language) {
    formData.append("language", params.language);
  }
  formData.append("is_chunk", params.isChunk ? "true" : "false");
  formData.append("chunk_index", String(params.chunkIndex ?? 0));
  return apiRequest<AudioUploadOut>(
    `/conversations/${encodeURIComponent(params.conversationId)}/audio`,
    {
      method: "POST",
      body: formData,
    },
  );
}

export async function listConversationSpeakers(
  conversationId: string,
): Promise<SpeakersResponseOut> {
  return apiRequest<SpeakersResponseOut>(
    `/conversations/${encodeURIComponent(conversationId)}/speakers`,
    { method: "GET" },
  );
}

export async function updateConversationSpeakers(
  conversationId: string,
  payload: SpeakersUpdateIn,
): Promise<SpeakersResponseOut> {
  return apiRequest<SpeakersResponseOut>(
    `/conversations/${encodeURIComponent(conversationId)}/speakers`,
    {
      method: "PATCH",
      body: payload,
    },
  );
}

export async function analyzeConversation(
  conversationId: string,
): Promise<ConversationAnalysisV1Out> {
  return apiRequest<ConversationAnalysisV1Out>(
    `/conversations/${encodeURIComponent(conversationId)}/analyze`,
    { method: "POST" },
  );
}

export async function flagConversationHandoff(
  conversationId: string,
  payload: HandoffIn,
): Promise<ConversationOut> {
  return apiRequest<ConversationOut>(
    `/conversations/${encodeURIComponent(conversationId)}/handoff`,
    {
      method: "POST",
      body: payload,
    },
  );
}

export async function getCrmStages(): Promise<string[]> {
  return apiRequest<string[]>("/crm/stages", { method: "GET" });
}

export async function listCustomers(q?: string): Promise<CrmCustomer[]> {
  const qs = q?.trim() ? `?q=${encodeURIComponent(q.trim())}` : "";
  return apiRequest<CrmCustomer[]>(`/customers${qs}`, { method: "GET" });
}

export async function createCustomer(payload: CreateCustomerPayload): Promise<CrmCustomer> {
  return apiRequest<CrmCustomer>("/customers", {
    method: "POST",
    body: payload,
  });
}

export async function getCustomerDetail(customerId: string): Promise<CrmCustomerDetail> {
  return apiRequest<CrmCustomerDetail>(`/customers/${encodeURIComponent(customerId)}`, {
    method: "GET",
  });
}

export async function listLeads(params?: {
  stage?: string;
  customer_id?: string;
}): Promise<CrmLead[]> {
  const qs = new URLSearchParams();
  if (params?.stage) qs.set("stage", params.stage);
  if (params?.customer_id) qs.set("customer_id", params.customer_id);
  const query = qs.toString() ? `?${qs.toString()}` : "";
  return apiRequest<CrmLead[]>(`/leads${query}`, { method: "GET" });
}

export async function createLead(
  payload: CreateLeadPayload,
  idempotencyKey?: string,
): Promise<CrmLead> {
  return apiRequest<CrmLead>("/leads", {
    method: "POST",
    body: idempotencyKey ? { ...payload, idempotency_key: idempotencyKey } : payload,
  });
}

export async function updateLead(leadId: string, payload: UpdateLeadPayload): Promise<CrmLead> {
  return apiRequest<CrmLead>(`/leads/${encodeURIComponent(leadId)}`, {
    method: "PATCH",
    body: payload,
  });
}

export async function listTasks(params?: { status?: string }): Promise<CrmTask[]> {
  const qs = params?.status ? `?status=${encodeURIComponent(params.status)}` : "";
  return apiRequest<CrmTask[]>(`/tasks${qs}`, { method: "GET" });
}

export async function createTask(payload: CreateTaskPayload): Promise<CrmTask> {
  return apiRequest<CrmTask>("/tasks", {
    method: "POST",
    body: payload,
  });
}

export async function updateTask(taskId: string, payload: UpdateTaskPayload): Promise<CrmTask> {
  return apiRequest<CrmTask>(`/tasks/${encodeURIComponent(taskId)}`, {
    method: "PATCH",
    body: payload,
  });
}

export async function listTags(): Promise<CrmTag[]> {
  return apiRequest<CrmTag[]>("/tags", { method: "GET" });
}

export async function createTag(name: string, color = "slate"): Promise<CrmTag> {
  return apiRequest<CrmTag>("/tags", {
    method: "POST",
    body: { name, color },
  });
}

export async function attachTag(payload: {
  tag_id: string;
  entity_type: "customer" | "lead" | "conversation";
  entity_id: string;
}): Promise<void> {
  await apiRequest<void>("/tags/attach", {
    method: "POST",
    body: payload,
  });
}

export async function getAnalyticsSummary(params?: {
  from_date?: string;
  to_date?: string;
  branch_id?: string;
}): Promise<AnalyticsSummaryOut> {
  return apiRequest<AnalyticsSummaryOut>("/analytics/summary", {
    method: "GET",
    query: params,
  });
}

export async function getConversationSuggestions(
  conversationId: string,
  options?: { signal?: AbortSignal; timeoutMs?: number },
): Promise<SalesCopilotOut> {
  return apiRequest<SalesCopilotOut>(
    `/conversations/${encodeURIComponent(conversationId)}/suggestions`,
    {
      method: "GET",
      signal: options?.signal,
      timeoutMs: options?.timeoutMs,
    },
  );
}

export async function listTickets(params?: {
  status?: string;
  assigned_to?: string;
}): Promise<SupportTicketOut[]> {
  return apiRequest<SupportTicketOut[]>("/tickets", {
    method: "GET",
    query: params,
  });
}

export async function createTicket(payload: CreateTicketPayload): Promise<SupportTicketOut> {
  return apiRequest<SupportTicketOut>("/tickets", {
    method: "POST",
    body: payload,
  });
}

export async function confirmTicketDraft(
  ticketId: string,
  payload: ConfirmTicketPayload = {},
): Promise<SupportTicketOut> {
  return apiRequest<SupportTicketOut>(`/tickets/${encodeURIComponent(ticketId)}/confirm`, {
    method: "POST",
    body: payload,
  });
}

export async function updateTicket(
  ticketId: string,
  payload: UpdateTicketPayload,
): Promise<SupportTicketOut> {
  return apiRequest<SupportTicketOut>(`/tickets/${encodeURIComponent(ticketId)}`, {
    method: "PATCH",
    body: payload,
  });
}

export async function askAssistant(payload: AssistantAskIn): Promise<AssistantAskOut> {
  return apiRequest<AssistantAskOut>("/assistant/ask", {
    method: "POST",
    body: payload,
  });
}

export async function getAnalyticsSeries(
  metric: AnalyticsMetric,
  params?: {
    from_date?: string;
    to_date?: string;
    branch_id?: string;
  },
): Promise<AnalyticsSeriesOut> {
  return apiRequest<AnalyticsSeriesOut>(`/analytics/${encodeURIComponent(metric)}`, {
    method: "GET",
    query: params,
  });
}

export async function createAnalyticsExport(payload: ExportCreateIn): Promise<ExportJobOut> {
  return apiRequest<ExportJobOut>("/exports", {
    method: "POST",
    body: payload,
  });
}

export async function downloadAnalyticsExportCsv(exportId: string): Promise<string> {
  return apiDownloadText(`/exports/${encodeURIComponent(exportId)}/download`);
}

export async function listWorkflows(triggerEvent?: string): Promise<WorkflowOut[]> {
  return apiRequest<WorkflowOut[]>("/workflows", {
    method: "GET",
    query: triggerEvent ? { trigger_event: triggerEvent } : undefined,
  });
}

export async function createWorkflow(payload: WorkflowIn): Promise<WorkflowOut> {
  return apiRequest<WorkflowOut>("/workflows", { method: "POST", body: payload });
}

export async function updateWorkflow(
  workflowId: string,
  payload: { is_enabled?: boolean; retry_max?: number },
): Promise<WorkflowOut> {
  return apiRequest<WorkflowOut>(`/workflows/${encodeURIComponent(workflowId)}`, {
    method: "PATCH",
    body: payload,
  });
}

export async function listWorkflowExecutions(workflowId: string): Promise<WorkflowExecutionOut[]> {
  return apiRequest<WorkflowExecutionOut[]>(
    `/workflows/${encodeURIComponent(workflowId)}/executions`,
    { method: "GET" },
  );
}

export async function listApprovals(statusFilter?: string): Promise<ApprovalOut[]> {
  return apiRequest<ApprovalOut[]>("/approvals", {
    method: "GET",
    query: statusFilter ? { status: statusFilter } : undefined,
  });
}

export async function decideApproval(
  approvalId: string,
  payload: { decision: "approve" | "reject"; reason?: string },
): Promise<ApprovalOut> {
  return apiRequest<ApprovalOut>(`/approvals/${encodeURIComponent(approvalId)}/decision`, {
    method: "POST",
    body: payload,
  });
}

export async function getReadyStatus(signal?: AbortSignal): Promise<ReadyStatusOut | null> {
  try {
    const base = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? "/api/v1";
    const trimmed = base.replace(/\/$/, "");
    const res = await fetch(`${trimmed}/ready`, {
      method: "GET",
      credentials: "same-origin",
      signal,
    });
    const text = await res.text();
    if (!text) {
      return null;
    }
    const parsed = JSON.parse(text) as Partial<ReadyStatusOut>;
    if (typeof parsed.status !== "string" || typeof parsed.model_adapter !== "string") {
      return null;
    }
    return {
      status: parsed.status,
      database: typeof parsed.database === "string" ? parsed.database : "unknown",
      model_adapter: parsed.model_adapter,
    };
  } catch {
    return null;
  }
}

export async function getSpeechHealth(): Promise<SttHealthOut | null> {
  try {
    return await apiRequest<SttHealthOut>("/speech/health", { method: "GET" });
  } catch {
    return null;
  }
}

export async function getAiHealth(): Promise<AiHealthOut | null> {
  try {
    return await apiRequest<AiHealthOut>("/ai/health", { method: "GET" });
  } catch {
    return null;
  }
}

export async function changeMyPassword(payload: PasswordChangeIn): Promise<MessageOut> {
  return apiRequest<MessageOut>("/me/password", {
    method: "POST",
    body: payload,
  });
}

export async function exportMyData(): Promise<MeExportOut> {
  return apiRequest<MeExportOut>("/me/export", { method: "GET" });
}

export async function updateCustomer(
  customerId: string,
  payload: CustomerPatchIn,
): Promise<CrmCustomer> {
  return apiRequest<CrmCustomer>(`/customers/${encodeURIComponent(customerId)}`, {
    method: "PATCH",
    body: payload,
  });
}

export async function deleteCustomerPrivacy(customerId: string): Promise<PrivacyDeleteOut> {
  return apiRequest<PrivacyDeleteOut>("/privacy/delete", {
    method: "POST",
    body: { customer_id: customerId },
  });
}

export async function exportCustomerPrivacy(customerId: string): Promise<PrivacyExportOut> {
  return apiRequest<PrivacyExportOut>("/privacy/export", {
    method: "GET",
    query: { customer_id: customerId },
  });
}

export async function getOrgAiSettings(): Promise<AiSettingsOut> {
  return apiRequest<AiSettingsOut>("/org/ai-settings", { method: "GET" });
}

export async function updateOrgAiSettings(payload: AiSettingsUpdateIn): Promise<AiSettingsOut> {
  return apiRequest<AiSettingsOut>("/org/ai-settings", {
    method: "PUT",
    body: payload,
  });
}

export async function getOrgRetentionPolicy(): Promise<RetentionPolicyOut> {
  return apiRequest<RetentionPolicyOut>("/org/retention", { method: "GET" });
}

export async function updateOrgRetentionPolicy(
  payload: RetentionPolicyUpdateIn,
): Promise<RetentionPolicyOut> {
  return apiRequest<RetentionPolicyOut>("/org/retention", {
    method: "PUT",
    body: payload,
  });
}

export async function runOrgRetentionPurge(): Promise<RetentionPurgeOut> {
  return apiRequest<RetentionPurgeOut>("/org/retention/purge", { method: "POST" });
}

export async function listNotifications(unreadOnly = false): Promise<NotificationOut[]> {
  return apiRequest<NotificationOut[]>("/notifications", {
    method: "GET",
    query: unreadOnly ? { unread_only: true } : undefined,
  });
}

export async function markNotificationRead(notificationId: string): Promise<NotificationOut> {
  return apiRequest<NotificationOut>(
    `/notifications/${encodeURIComponent(notificationId)}/read`,
    { method: "POST" },
  );
}




