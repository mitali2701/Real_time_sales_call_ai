import { zodResolver } from "@hookform/resolvers/zod";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Copy, Link2, Mail, Users } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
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
import { ConfirmDialog } from "../components/ui/ConfirmDialog";
import { Input } from "../components/ui/Input";
import { EmptyState, LoadingState } from "../components/ui/LoadingState";
import { PageHeader } from "../components/ui/PageHeader";
import { useAuth } from "../features/auth/auth-context";
import { hasPermission } from "../lib/permissions";

const ADMIN_ASSIGNABLE_ROLES: SystemRole[] = [
  "admin",
  "manager",
  "sales",
  "support",
  "analyst",
  "read_only",
];

const OWNER_ASSIGNABLE_ROLES: SystemRole[] = ["owner", ...ADMIN_ASSIGNABLE_ROLES];

const inviteSchema = z.object({
  email: z.string().trim().email("Enter a valid teammate email address."),
  role: z.enum(["owner", "admin", "manager", "sales", "support", "analyst", "read_only"]),
});

type InviteFormValues = z.infer<typeof inviteSchema>;

export function TeamSettingsPage() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const orgId = user?.active_org_id ?? "";
  const canWriteUsers = hasPermission(user?.role, "users:write");
  const isOwner = user?.role === "owner";
  const assignableRoles = isOwner ? OWNER_ASSIGNABLE_ROLES : ADMIN_ASSIGNABLE_ROLES;

  const [actionError, setActionError] = useState<unknown>(null);
  const [inviteSuccessMessage, setInviteSuccessMessage] = useState<string | null>(null);
  const [deliveryMode, setDeliveryMode] = useState<"email" | "link">("email");
  const [generatedInviteUrl, setGeneratedInviteUrl] = useState<string | null>(null);
  const [copiedInviteUrl, setCopiedInviteUrl] = useState(false);
  const [confirmRemoveMember, setConfirmRemoveMember] = useState<{
    id: string;
    email: string;
  } | null>(null);
  const [confirmRevokeInvite, setConfirmRevokeInvite] = useState<{
    id: string;
    email: string;
  } | null>(null);

  const {
    register,
    reset,
    handleSubmit,
    formState: { errors },
  } = useForm<InviteFormValues>({
    resolver: zodResolver(inviteSchema),
    defaultValues: { email: "", role: "sales" },
  });

  const membersQuery = useQuery({
    queryKey: ["org", orgId, "members"],
    queryFn: listOrgMembers,
    enabled: Boolean(orgId),
  });

  const invitationsQuery = useQuery({
    queryKey: ["org", orgId, "invitations"],
    queryFn: listOrgInvitations,
    enabled: Boolean(orgId) && canWriteUsers,
  });

  const inviteMutation = useMutation({
    mutationFn: createOrgInvitation,
    onSuccess: async (invitation) => {
      reset({ email: "", role: "sales" });
      setActionError(null);
      setCopiedInviteUrl(false);
      if (invitation.invite_url) {
        setGeneratedInviteUrl(invitation.invite_url);
        setInviteSuccessMessage(
          `Single-use invite link generated for ${invitation.email} (${invitation.role}). Copy it now — it will not be shown again.`,
        );
      } else {
        setGeneratedInviteUrl(null);
        setInviteSuccessMessage(
          `Invitation email sent to ${invitation.email} (${invitation.role}).`,
        );
      }
      await queryClient.invalidateQueries({ queryKey: ["org", orgId, "invitations"] });
    },
    onError: (err) => {
      setInviteSuccessMessage(null);
      setGeneratedInviteUrl(null);
      setActionError(err);
    },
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

  function onInviteSubmit(values: InviteFormValues) {
    setActionError(null);
    setInviteSuccessMessage(null);
    setGeneratedInviteUrl(null);
    setCopiedInviteUrl(false);
    inviteMutation.mutate({
      email: values.email,
      role: values.role,
      delivery_mode: deliveryMode,
    });
  }

  async function handleCopyInviteUrl() {
    if (!generatedInviteUrl) return;
    try {
      await navigator.clipboard.writeText(generatedInviteUrl);
      setCopiedInviteUrl(true);
    } catch {
      setCopiedInviteUrl(false);
    }
  }

  if (membersQuery.isLoading || (canWriteUsers && invitationsQuery.isLoading)) {
    return <LoadingState label="Loading organization members..." />;
  }

  const activeOwnerCount = (membersQuery.data ?? []).filter(
    (m) => m.role === "owner" && m.status === "active",
  ).length;

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Access Control"
        title="Team & Invitations"
        subtitle="Manage active memberships and single-use invitations for this organization."
        icon={Users}
        tone="teal"
        breadcrumbs={[{ label: "Workspace", to: "/dashboard" }, { label: "Team & Invitations" }]}
      />

      {actionError ? <Alert error={actionError} /> : null}
      {membersQuery.error ? (
        <Alert error={membersQuery.error} onRetry={() => void membersQuery.refetch()} />
      ) : null}
      {invitationsQuery.error ? (
        <Alert error={invitationsQuery.error} onRetry={() => void invitationsQuery.refetch()} />
      ) : null}

      {canWriteUsers ? (
        <section className="rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-base font-bold text-[#1c1726]">Invite a team member</h2>
            <div
              className="inline-flex rounded-xl border border-[#e5ded1] bg-[#faf8f5] p-1"
              role="group"
              aria-label="Invitation delivery method"
            >
              <button
                type="button"
                onClick={() => {
                  setDeliveryMode("email");
                  setGeneratedInviteUrl(null);
                }}
                aria-pressed={deliveryMode === "email"}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                  deliveryMode === "email"
                    ? "bg-[#221933] text-white shadow-2xs"
                    : "text-[#554c66] hover:text-[#1c1726]"
                }`}
              >
                <Mail className="h-3.5 w-3.5" aria-hidden="true" /> Email invite
              </button>
              <button
                type="button"
                onClick={() => setDeliveryMode("link")}
                aria-pressed={deliveryMode === "link"}
                className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition ${
                  deliveryMode === "link"
                    ? "bg-[#6d28d9] text-white shadow-2xs"
                    : "text-[#554c66] hover:text-[#1c1726]"
                }`}
              >
                <Link2 className="h-3.5 w-3.5" aria-hidden="true" /> Shareable invite link
              </button>
            </div>
          </div>
          <div className="mt-3 space-y-3">
            {deliveryMode === "link" ? (
              <Alert variant="warning" title="Share invitation links securely">
                One-time link tokens are shown once after creation, expire automatically, and bind
                strictly to this organization and selected role. Share only over an encrypted channel
                — recipients can accept using their verified GitHub identity or account password.
              </Alert>
            ) : (
              <Alert variant="info" title="Free Beta invitation email scope">
                Email invites dispatch through Resend sandbox (<code>onboarding@resend.dev</code>)
                to permitted test recipients only. Switch to{" "}
                <strong>Shareable invite link</strong> for any teammate outside the email sandbox.
              </Alert>
            )}
            {inviteSuccessMessage ? (
              <Alert
                variant="success"
                title={generatedInviteUrl ? "One-time invite link ready" : "Invitation sent"}
              >
                <div className="space-y-2">
                  <p>{inviteSuccessMessage}</p>
                  {generatedInviteUrl ? (
                    <div className="flex flex-wrap items-center gap-2 rounded-xl border border-[#b4ebd9] bg-[#fffdf9] p-2.5">
                      <input
                        id="generated-invite-url"
                        name="generated_invite_url"
                        type="text"
                        readOnly
                        aria-label="Generated one-time invitation URL"
                        value={generatedInviteUrl}
                        className="min-w-0 flex-1 bg-transparent font-mono text-xs text-[#1c1726] focus:outline-none"
                      />
                      <Button
                        type="button"
                        variant="secondary"
                        className="px-2.5 py-1.5 text-xs"
                        onClick={() => void handleCopyInviteUrl()}
                      >
                        {copiedInviteUrl ? (
                          <>
                            <Check className="h-3.5 w-3.5 text-[#0f766e]" aria-hidden="true" /> Copied
                          </>
                        ) : (
                          <>
                            <Copy className="h-3.5 w-3.5" aria-hidden="true" /> Copy link
                          </>
                        )}
                      </Button>
                    </div>
                  ) : null}
                </div>
              </Alert>
            ) : null}
          </div>
          <form
            onSubmit={(e) => void handleSubmit(onInviteSubmit)(e)}
            noValidate
            className="mt-4 grid gap-4 sm:grid-cols-[1fr_180px_auto] sm:items-start"
          >
            <Input
              label="Teammate email"
              type="email"
              autoComplete="email"
              placeholder="teammate@company.com"
              error={errors.email?.message}
              {...register("email")}
            />
            <div className="space-y-1.5">
              <label htmlFor="invite-role" className="block text-sm font-semibold text-[#221933]">
                Role
              </label>
              <select
                id="invite-role"
                {...register("role")}
                className="block w-full rounded-lg border border-[#d4cab9] bg-[#fffdf9] px-3 py-2 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
              >
                {assignableRoles.map((r) => (
                  <option key={r} value={r}>
                    {r}
                  </option>
                ))}
              </select>
            </div>
            <div className="sm:pt-6">
              <Button type="submit" isLoading={inviteMutation.isPending}>
                {deliveryMode === "link" ? "Generate invite link" : "Send invite"}
              </Button>
            </div>
          </form>
        </section>
      ) : null}

      <section className="rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs">
        <h2 className="text-base font-bold text-[#1c1726]">Members</h2>
        <div className="mt-4 divide-y divide-[#efe8dc]">
          {(membersQuery.data ?? []).map((member) => {
            const canModifyTarget = canWriteUsers && (isOwner || member.role !== "owner");
            const isSoleActiveOwner =
              member.role === "owner" && member.status === "active" && activeOwnerCount <= 1;
            return (
              <div
                key={member.id}
                className="flex flex-wrap items-center justify-between gap-4 py-3 text-sm"
              >
                <div>
                  <p className="font-semibold text-[#1c1726]">{member.email}</p>
                  <div className="mt-1 flex items-center gap-2">
                    <Badge tone="brand">{member.role}</Badge>
                    <Badge tone={member.status === "active" ? "teal" : "warning"}>
                      {member.status}
                    </Badge>
                    {isSoleActiveOwner ? <Badge tone="neutral">Last owner</Badge> : null}
                  </div>
                </div>
                {canModifyTarget ? (
                  <div className="flex items-center gap-2">
                    <select
                      id={`member-role-${member.id}`}
                      name={`memberRole-${member.id}`}
                      aria-label={`Role for ${member.email}`}
                      value={member.role}
                      disabled={isSoleActiveOwner}
                      onChange={(e) =>
                        updateMemberMutation.mutate({
                          id: member.id,
                          role: e.target.value as SystemRole,
                        })
                      }
                      className="rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-2.5 py-1.5 text-xs font-medium text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9] disabled:bg-[#f3efe8] disabled:text-[#716784]"
                    >
                      {assignableRoles.map((r) => (
                        <option key={r} value={r}>
                          {r}
                        </option>
                      ))}
                    </select>
                    <Button
                      variant="secondary"
                      disabled={isSoleActiveOwner || removeMemberMutation.isPending}
                      onClick={() => setConfirmRemoveMember({ id: member.id, email: member.email })}
                      className="border-[#f5c2ba] px-3 py-1.5 text-xs text-[#b93829] hover:bg-[#fff0ed]"
                    >
                      Remove
                    </Button>
                  </div>
                ) : null}
              </div>
            );
          })}
        </div>
      </section>

      {canWriteUsers ? (
        <section className="rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs">
          <h2 className="text-base font-bold text-[#1c1726]">Invitations</h2>
          {(invitationsQuery.data ?? []).length === 0 ? (
            <div className="mt-4">
              <EmptyState
                headingLevel="h3"
                title="No invitations yet"
                description="Pending and completed invitations for this organization will appear here."
              />
            </div>
          ) : (
            <div className="mt-4 divide-y divide-[#efe8dc]">
              {(invitationsQuery.data ?? []).map((inv) => (
                <div
                  key={inv.id}
                  className="flex flex-wrap items-center justify-between gap-4 py-3 text-sm"
                >
                  <div>
                    <p className="font-semibold text-[#1c1726]">{inv.email}</p>
                    <div className="mt-1 flex items-center gap-2">
                      <Badge tone="brand">{inv.role}</Badge>
                      <Badge tone={inv.status === "pending" ? "warning" : "neutral"}>
                        {inv.status}
                      </Badge>
                    </div>
                  </div>
                  {inv.status === "pending" ? (
                    <Button
                      variant="secondary"
                      disabled={revokeMutation.isPending}
                      onClick={() => setConfirmRevokeInvite({ id: inv.id, email: inv.email })}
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
      ) : null}

      <ConfirmDialog
        open={confirmRemoveMember !== null}
        title="Remove Team Member?"
        description={
          confirmRemoveMember
            ? `Remove ${confirmRemoveMember.email} from this workspace and revoke their active organization sessions?`
            : ""
        }
        confirmLabel="Remove member"
        variant="danger"
        isBusy={removeMemberMutation.isPending}
        onCancel={() => setConfirmRemoveMember(null)}
        onConfirm={() => {
          if (confirmRemoveMember) {
            removeMemberMutation.mutate(confirmRemoveMember.id, {
              onSettled: () => setConfirmRemoveMember(null),
            });
          }
        }}
      />

      <ConfirmDialog
        open={confirmRevokeInvite !== null}
        title="Revoke Pending Invitation?"
        description={
          confirmRevokeInvite
            ? `Revoke the pending workspace invitation for ${confirmRevokeInvite.email}? The invite link will no longer work.`
            : ""
        }
        confirmLabel="Revoke invitation"
        variant="danger"
        isBusy={revokeMutation.isPending}
        onCancel={() => setConfirmRevokeInvite(null)}
        onConfirm={() => {
          if (confirmRevokeInvite) {
            revokeMutation.mutate(confirmRevokeInvite.id, {
              onSettled: () => setConfirmRevokeInvite(null),
            });
          }
        }}
      />
    </div>
  );
}
