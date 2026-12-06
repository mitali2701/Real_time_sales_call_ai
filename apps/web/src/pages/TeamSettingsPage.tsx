import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import {
  createOrgInvitation,
  listOrgInvitations,
  listOrgMembers,
  removeOrgMember,
  revokeOrgInvitation,
  updateOrgMember,
} from "../api/endpoints";
import type { SystemRole } from "../api/types";
import { Alert } from "../components/ui/Alert";
import { Badge } from "../components/ui/Badge";
import { Button } from "../components/ui/Button";
import { Input } from "../components/ui/Input";
import { EmptyState, LoadingState } from "../components/ui/LoadingState";
import { useAuth } from "../features/auth/auth-context";
import { hasPermission } from "../lib/permissions";

const ASSIGNABLE_ROLES: SystemRole[] = [
  "admin",
  "manager",
  "sales",
  "support",
  "analyst",
  "read_only",
];

export function TeamSettingsPage() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const orgId = user?.active_org_id ?? "";
  const canWriteUsers = hasPermission(user?.role, "users:write");

  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState<SystemRole>("sales");
  const [actionError, setActionError] = useState<unknown>(null);

  const membersQuery = useQuery({
    queryKey: ["org", orgId, "members"],
    queryFn: listOrgMembers,
    enabled: Boolean(orgId),
  });

  const invitationsQuery = useQuery({
    queryKey: ["org", orgId, "invitations"],
    queryFn: listOrgInvitations,
    enabled: Boolean(orgId),
  });

  const inviteMutation = useMutation({
    mutationFn: createOrgInvitation,
    onSuccess: async () => {
      setInviteEmail("");
      setActionError(null);
      await queryClient.invalidateQueries({ queryKey: ["org", orgId, "invitations"] });
    },
    onError: (err) => setActionError(err),
  });

  const updateMemberMutation = useMutation({
    mutationFn: ({ id, role }: { id: string; role: SystemRole }) => updateOrgMember(id, { role }),
    onSuccess: async () => {
      setActionError(null);
      await queryClient.invalidateQueries({ queryKey: ["org", orgId, "members"] });
    },
    onError: (err) => setActionError(err),
  });

  const removeMemberMutation = useMutation({
    mutationFn: removeOrgMember,
    onSuccess: async () => {
      setActionError(null);
      await queryClient.invalidateQueries({ queryKey: ["org", orgId, "members"] });
    },
    onError: (err) => setActionError(err),
  });

  const revokeMutation = useMutation({
    mutationFn: revokeOrgInvitation,
    onSuccess: async () => {
      setActionError(null);
      await queryClient.invalidateQueries({ queryKey: ["org", orgId, "invitations"] });
    },
    onError: (err) => setActionError(err),
  });

  function handleInviteSubmit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (!inviteEmail.trim()) return;
    inviteMutation.mutate({ email: inviteEmail.trim(), role: inviteRole });
  }

  if (membersQuery.isLoading || invitationsQuery.isLoading) {
    return <LoadingState label="Loading organization members..." />;
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-900">Team &amp; Invitations</h1>
        <p className="mt-1 text-sm text-slate-600">
          Manage active memberships and single-use invitations for this organization.
        </p>
      </div>

      {actionError ? <Alert error={actionError} /> : null}
      {membersQuery.error ? <Alert error={membersQuery.error} /> : null}
      {invitationsQuery.error ? <Alert error={invitationsQuery.error} /> : null}

      {canWriteUsers ? (
        <section className="rounded-xl border border-slate-200 bg-white p-6">
          <h2 className="text-base font-semibold text-slate-900">Invite a team member</h2>
          <form
            onSubmit={handleInviteSubmit}
            className="mt-4 grid gap-4 sm:grid-cols-[1fr_180px_auto] sm:items-end"
          >
            <Input
              label="Teammate email"
              type="email"
              placeholder="teammate@company.com"
              value={inviteEmail}
              onChange={(e) => setInviteEmail(e.target.value)}
            />
            <div className="space-y-1.5">
              <label htmlFor="invite-role" className="block text-sm font-medium text-slate-800">
                Role
              </label>
              <select
                id="invite-role"
                value={inviteRole}
                onChange={(e) => setInviteRole(e.target.value as SystemRole)}
                className="block w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none"
              >
                {ASSIGNABLE_ROLES.map((r) => (
                  <option key={r} value={r}>
                    {r}
                  </option>
                ))}
              </select>
            </div>
            <Button type="submit" isLoading={inviteMutation.isPending}>
              Send invite
            </Button>
          </form>
        </section>
      ) : null}

      <section className="rounded-xl border border-slate-200 bg-white p-6">
        <h2 className="text-base font-semibold text-slate-900">Members</h2>
        <div className="mt-4 divide-y divide-slate-200">
          {(membersQuery.data ?? []).map((member) => (
            <div
              key={member.id}
              className="flex flex-wrap items-center justify-between gap-4 py-3 text-sm"
            >
              <div>
                <p className="font-medium text-slate-900">{member.email}</p>
                <div className="mt-1 flex items-center gap-2">
                  <Badge tone="brand">{member.role}</Badge>
                  <Badge tone={member.status === "active" ? "success" : "warning"}>
                    {member.status}
                  </Badge>
                </div>
              </div>
              {canWriteUsers && member.role !== "owner" ? (
                <div className="flex items-center gap-2">
                  <select
                    aria-label={`Role for ${member.email}`}
                    value={member.role}
                    onChange={(e) =>
                      updateMemberMutation.mutate({
                        id: member.id,
                        role: e.target.value as SystemRole,
                      })
                    }
                    className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-800"
                  >
                    {ASSIGNABLE_ROLES.map((r) => (
                      <option key={r} value={r}>
                        {r}
                      </option>
                    ))}
                  </select>
                  <Button
                    variant="secondary"
                    onClick={() => removeMemberMutation.mutate(member.id)}
                    className="px-3 py-1.5 text-xs text-red-700"
                  >
                    Remove
                  </Button>
                </div>
              ) : null}
            </div>
          ))}
        </div>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-6">
        <h2 className="text-base font-semibold text-slate-900">Invitations</h2>
        {(invitationsQuery.data ?? []).length === 0 ? (
          <div className="mt-4">
            <EmptyState
              title="No invitations yet"
              description="Pending and completed invitations for this organization will appear here."
            />
          </div>
        ) : (
          <div className="mt-4 divide-y divide-slate-200">
            {(invitationsQuery.data ?? []).map((inv) => (
              <div
                key={inv.id}
                className="flex flex-wrap items-center justify-between gap-4 py-3 text-sm"
              >
                <div>
                  <p className="font-medium text-slate-900">{inv.email}</p>
                  <div className="mt-1 flex items-center gap-2">
                    <Badge tone="brand">{inv.role}</Badge>
                    <Badge tone={inv.status === "pending" ? "warning" : "neutral"}>
                      {inv.status}
                    </Badge>
                  </div>
                </div>
                {canWriteUsers && inv.status === "pending" ? (
                  <Button
                    variant="secondary"
                    onClick={() => revokeMutation.mutate(inv.id)}
                    className="px-3 py-1.5 text-xs"
                  >
                    Revoke
                  </Button>
                ) : null}
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
