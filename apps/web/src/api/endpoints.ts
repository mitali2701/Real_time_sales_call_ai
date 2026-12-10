import { clearCsrfToken, setCsrfToken } from "../lib/csrf";
import { apiRequest } from "./client";
import type {
  AuditPageOut,
  AuditResult,
  IndustryTemplateDetailOut,
  IndustryTemplateSummaryOut,
  InvitationAcceptIn,
  InvitationCreateIn,
  InvitationOut,
  InvitationRejectIn,
  LoginIn,
  MemberOut,
  MemberUpdateIn,
  MeOut,
  MessageOut,
  MfaEnrollOut,
  MfaRecoveryCodesOut,
  MfaStatusOut,
  OrgCreateIn,
  OrgMembershipSummaryOut,
  OrgOut,
  OrgTemplateApplyIn,
  OrgTemplateStateOut,
  OrgUpdateIn,
  PasswordResetConfirmIn,
  PasswordResetRequestIn,
  RegisterIn,
  SessionOut,
} from "./types";

export async function registerAccount(payload: RegisterIn): Promise<MessageOut> {
  return apiRequest<MessageOut>("/auth/register", { method: "POST", body: payload });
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

