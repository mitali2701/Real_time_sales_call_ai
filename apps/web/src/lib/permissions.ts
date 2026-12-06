import type { SystemRole } from "../api/types";

export type Permission =
  | "org:read"
  | "org:write"
  | "org:delete"
  | "users:read"
  | "users:write"
  | "catalog:read"
  | "catalog:write"
  | "kb:read"
  | "kb:write"
  | "conv:read"
  | "conv:read_all"
  | "conv:write"
  | "conv:delete"
  | "crm:read"
  | "crm:write"
  | "crm:delete"
  | "support:read"
  | "support:write"
  | "support:delete"
  | "wf:read"
  | "wf:write"
  | "approve"
  | "analytics:read"
  | "analytics:export"
  | "audit:read"
  | "assistant:use"
  | "privacy:manage";

const ALL_PERMISSIONS: readonly Permission[] = [
  "org:read",
  "org:write",
  "org:delete",
  "users:read",
  "users:write",
  "catalog:read",
  "catalog:write",
  "kb:read",
  "kb:write",
  "conv:read",
  "conv:read_all",
  "conv:write",
  "conv:delete",
  "crm:read",
  "crm:write",
  "crm:delete",
  "support:read",
  "support:write",
  "support:delete",
  "wf:read",
  "wf:write",
  "approve",
  "analytics:read",
  "analytics:export",
  "audit:read",
  "assistant:use",
  "privacy:manage",
];

const ROLE_PERMISSIONS: Record<SystemRole, ReadonlySet<Permission>> = {
  owner: new Set<Permission>(ALL_PERMISSIONS),
  admin: new Set<Permission>(
    ALL_PERMISSIONS.filter((p) => p !== "org:delete" && p !== "privacy:manage"),
  ),
  manager: new Set<Permission>([
    "org:read",
    "users:read",
    "catalog:read",
    "catalog:write",
    "kb:read",
    "kb:write",
    "conv:read",
    "conv:read_all",
    "conv:write",
    "conv:delete",
    "crm:read",
    "crm:write",
    "crm:delete",
    "support:read",
    "support:write",
    "support:delete",
    "wf:read",
    "wf:write",
    "approve",
    "analytics:read",
    "analytics:export",
    "assistant:use",
  ]),
  sales: new Set<Permission>([
    "catalog:read",
    "kb:read",
    "conv:read",
    "conv:write",
    "crm:read",
    "crm:write",
    "support:read",
    "analytics:read",
    "assistant:use",
  ]),
  support: new Set<Permission>([
    "catalog:read",
    "kb:read",
    "conv:read",
    "conv:write",
    "crm:read",
    "support:read",
    "support:write",
    "support:delete",
    "analytics:read",
    "assistant:use",
  ]),
  analyst: new Set<Permission>([
    "catalog:read",
    "kb:read",
    "conv:read",
    "conv:read_all",
    "crm:read",
    "support:read",
    "wf:read",
    "analytics:read",
    "analytics:export",
  ]),
  read_only: new Set<Permission>([
    "catalog:read",
    "kb:read",
    "conv:read",
    "conv:read_all",
    "crm:read",
    "support:read",
    "analytics:read",
  ]),
};

/** UI presentation helper only; authoritative authorization is enforced on the API server. */
export function hasPermission(role: string | null | undefined, permission: Permission): boolean {
  if (!role || !(role in ROLE_PERMISSIONS)) {
    return false;
  }
  return ROLE_PERMISSIONS[role as SystemRole].has(permission);
}

export function getPermissionsForRole(role: string | null | undefined): Permission[] {
  if (!role || !(role in ROLE_PERMISSIONS)) {
    return [];
  }
  return Array.from(ROLE_PERMISSIONS[role as SystemRole]);
}
