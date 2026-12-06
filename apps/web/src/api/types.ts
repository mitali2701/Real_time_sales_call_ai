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
