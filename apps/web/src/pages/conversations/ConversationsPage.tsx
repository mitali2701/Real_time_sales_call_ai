import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Mic, Plus, Search, Trash2, Upload } from "lucide-react";
import { type FormEvent, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ApiError } from "../../api/client";
import { createConversation, deleteConversation, listConversations } from "../../api/endpoints";
import type { ConversationOut } from "../../api/types";
import { Alert } from "../../components/ui/Alert";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { EmptyState, LoadingState } from "../../components/ui/LoadingState";
import { PageHeader } from "../../components/ui/PageHeader";
import { useAuth } from "../../features/auth/auth-context";
import { hasPermission } from "../../lib/permissions";

const STATUS_BADGE: Record<string, "teal" | "warning" | "neutral" | "coral"> = {
  analyzed: "teal",
  transcribed: "teal",
  processing: "warning",
  handoff: "warning",
  failed: "coral",
  created: "neutral",
};

export function ConversationsPage() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const orgId = user?.active_org_id ?? "";
  const canWrite = hasPermission(user?.role, "conv:write");
  const canDelete = hasPermission(user?.role, "conv:delete");

  const [searchInput, setSearchInput] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [showCreate, setShowCreate] = useState(false);
  const [newTitle, setNewTitle] = useState("");
  const [newChannel, setNewChannel] = useState<"live" | "upload">("live");
  const [newLanguage, setNewLanguage] = useState("en");
  const [confirmDelete, setConfirmDelete] = useState<ConversationOut | null>(null);
  const [bannerError, setBannerError] = useState<string | null>(null);

  const [prevOrgId, setPrevOrgId] = useState(orgId);
  if (prevOrgId !== orgId) {
    setPrevOrgId(orgId);
    setSearchInput("");
    setStatusFilter("");
    setShowCreate(false);
    setNewTitle("");
    setConfirmDelete(null);
    setBannerError(null);
  }

  const conversationsQuery = useQuery({
    queryKey: ["org", orgId, "conversations", { status: statusFilter, q: searchInput }],
    queryFn: () =>
      listConversations({
        status: statusFilter || undefined,
        q: searchInput.trim() || undefined,
        limit: 50,
      }),
    enabled: Boolean(orgId),
  });

  const createMutation = useMutation({
    mutationFn: () =>
      createConversation({
        title: newTitle.trim() || "Sales Call",
        channel: newChannel,
        language: newLanguage.trim() || "en",
      }),
    onSuccess: async (created) => {
      setBannerError(null);
      setShowCreate(false);
      setNewTitle("");
      await queryClient.invalidateQueries({ queryKey: ["org", orgId, "conversations"] });
      navigate(`/conversations/${encodeURIComponent(created.id)}`);
    },
    onError: (err) => {
      setBannerError(err instanceof ApiError ? err.detail : "Failed to create conversation.");
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (conversationId: string) => deleteConversation(conversationId),
    onSuccess: async () => {
      setConfirmDelete(null);
      setBannerError(null);
      await queryClient.invalidateQueries({ queryKey: ["org", orgId, "conversations"] });
    },
    onError: (err) => {
      setBannerError(err instanceof ApiError ? err.detail : "Failed to delete conversation.");
    },
  });

  useEffect(() => {
    if (!confirmDelete) return;
    function onKeyDown(evt: KeyboardEvent) {
      if (evt.key === "Escape" && !deleteMutation.isPending) {
        setConfirmDelete(null);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [confirmDelete, deleteMutation.isPending]);

  function handleCreateSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    createMutation.mutate();
  }

  const items = conversationsQuery.data ?? [];

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Call Intelligence"
        title="Conversations"
        subtitle="Consented live browser capture, audio upload, speaker-labelled transcripts, and analysis."
        icon={Mic}
        tone="plum"
        breadcrumbs={[{ label: "Workspace", to: "/dashboard" }, { label: "Conversations" }]}
        actions={
          canWrite ? (
            <Button onClick={() => setShowCreate((prev) => !prev)}>
              <Plus className="h-4 w-4" />
              New Conversation
            </Button>
          ) : null
        }
      />

      {bannerError ? <Alert variant="error" title={bannerError} /> : null}

      {showCreate && canWrite ? (
        <form
          onSubmit={handleCreateSubmit}
          className="rounded-2xl border border-[#d9c7ff] bg-[#fffdf9] p-5 shadow-xs sm:p-6"
        >
          <h2 className="text-base font-bold text-[#1c1726]">Start a Conversation</h2>
          <div className="mt-4 grid gap-4 sm:grid-cols-3">
            <Input
              label="Conversation Title"
              value={newTitle}
              onChange={(e) => setNewTitle(e.target.value)}
              placeholder="e.g. Discovery call with Acme"
              maxLength={200}
            />
            <div className="space-y-1.5">
              <label
                htmlFor="conv-channel"
                className="block text-sm font-semibold text-[#221933]"
              >
                Capture Mode
              </label>
              <select
                id="conv-channel"
                value={newChannel}
                onChange={(e) => setNewChannel(e.target.value as "live" | "upload")}
                className="w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
              >
                <option value="live">Live Microphone (Browser)</option>
                <option value="upload">Audio File Upload</option>
              </select>
            </div>
            <Input
              label="Language"
              value={newLanguage}
              onChange={(e) => setNewLanguage(e.target.value)}
              placeholder="en"
              maxLength={16}
            />
          </div>
          <div className="mt-4 flex flex-wrap justify-end gap-2">
            <Button type="button" variant="secondary" onClick={() => setShowCreate(false)}>
              Cancel
            </Button>
            <Button type="submit" isLoading={createMutation.isPending}>
              Create &amp; Open
            </Button>
          </div>
        </form>
      ) : null}

      <div className="flex flex-wrap items-center gap-3 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-4 shadow-2xs">
        <div className="relative min-w-[200px] flex-1">
          <Search className="pointer-events-none absolute top-3 left-3.5 h-4 w-4 text-[#716784]" />
          <input
            id="conversations-search"
            name="search"
            type="search"
            aria-label="Search conversations"
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            placeholder="Search by conversation title..."
            className="w-full rounded-xl border border-[#d4cab9] bg-[#faf8f5] py-2 pr-3 pl-10 text-sm text-[#1c1726] placeholder:text-[#716784] focus:border-[#6d28d9] focus:bg-[#fffdf9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
          />
        </div>
        <select
          id="conversations-status-filter"
          name="status"
          aria-label="Filter by status"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2 text-sm font-medium text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
        >
          <option value="">All statuses</option>
          <option value="created">Created</option>
          <option value="processing">Processing</option>
          <option value="transcribed">Transcribed</option>
          <option value="analyzed">Analyzed</option>
          <option value="failed">Failed</option>
        </select>
      </div>

      {conversationsQuery.isLoading ? (
        <LoadingState label="Loading conversations..." />
      ) : conversationsQuery.isError ? (
        <Alert
          variant="error"
          title={
            conversationsQuery.error instanceof ApiError
              ? conversationsQuery.error.detail
              : "Failed to load conversations."
          }
        />
      ) : items.length === 0 ? (
        <EmptyState
          icon={Mic}
          title="No conversations yet"
          description="Create a conversation to capture consented live audio or upload a call recording."
        />
      ) : (
        <div
          tabIndex={0}
          role="region"
          aria-label="Conversations table"
          className="overflow-x-auto rounded-2xl border border-[#e5ded1] bg-[#fffdf9] shadow-2xs focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#6d28d9]"
        >
          <table className="min-w-full divide-y divide-[#e5ded1] text-left text-sm">
            <thead className="bg-[#f3efe8] text-xs font-bold tracking-wider text-[#4e465c] uppercase">
              <tr>
                <th className="px-4 py-3.5">Conversation</th>
                <th className="px-4 py-3.5">Channel</th>
                <th className="px-4 py-3.5">Status</th>
                <th className="px-4 py-3.5">Duration</th>
                <th className="px-4 py-3.5">Updated</th>
                <th className="px-4 py-3.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#efe8dc]">
              {items.map((conv) => (
                <tr key={conv.id} className="transition hover:bg-[#faf8f5]">
                  <td className="px-4 py-3.5 font-semibold text-[#1c1726]">
                    <Link
                      to={`/conversations/${encodeURIComponent(conv.id)}`}
                      className="text-[#5b21b6] hover:text-[#6d28d9] hover:underline"
                    >
                      {conv.title || "Untitled Conversation"}
                    </Link>
                    {conv.handoff_required ? (
                      <span className="ml-2">
                        <Badge tone="coral">Handoff</Badge>
                      </span>
                    ) : null}
                  </td>
                  <td className="px-4 py-3.5 text-[#4e465c]">
                    <span className="inline-flex items-center gap-1.5 font-medium">
                      {conv.channel === "live" ? (
                        <Mic className="h-3.5 w-3.5 text-[#6d28d9]" />
                      ) : (
                        <Upload className="h-3.5 w-3.5 text-[#0f766e]" />
                      )}
                      {conv.channel}
                    </span>
                  </td>
                  <td className="px-4 py-3.5">
                    <Badge tone={STATUS_BADGE[conv.status] ?? "neutral"}>{conv.status}</Badge>
                  </td>
                  <td className="px-4 py-3.5 text-[#4e465c] tabular-nums">
                    {conv.duration_seconds !== null ? `${conv.duration_seconds}s` : "—"}
                  </td>
                  <td className="px-4 py-3.5 text-xs text-[#716784]">
                    {new Date(conv.updated_at).toLocaleString()}
                  </td>
                  <td className="px-4 py-3.5 text-right">
                    <div className="flex justify-end gap-2">
                      <Link
                        to={`/conversations/${encodeURIComponent(conv.id)}`}
                        className="rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3 py-1.5 text-xs font-semibold text-[#1c1726] transition hover:bg-[#f3efe8]"
                      >
                        Open
                      </Link>
                      {canDelete ? (
                        <button
                          type="button"
                          onClick={() => setConfirmDelete(conv)}
                          aria-label={`Delete ${conv.title}`}
                          className="rounded-xl border border-[#fbc6be] bg-[#fff0ed] px-2.5 py-1.5 text-xs font-semibold text-[#b93829] transition hover:bg-[#ffdcd5]"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      ) : null}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {confirmDelete ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="delete-conv-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-[#181224]/60 p-4 backdrop-blur-xs"
        >
          <div className="max-h-[90vh] w-full max-w-md overflow-y-auto rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xl">
            <h2 id="delete-conv-title" className="text-lg font-bold text-[#1c1726]">
              Delete conversation?
            </h2>
            <p className="mt-2 text-sm leading-relaxed text-[#554c66]">
              This permanently removes &ldquo;{confirmDelete.title}&rdquo;, its transcript segments,
              analysis, and temporary audio blobs.
            </p>
            {deleteMutation.error ? (
              <div className="mt-3">
                <Alert error={deleteMutation.error} />
              </div>
            ) : null}
            <div className="mt-5 flex flex-wrap justify-end gap-2">
              <Button
                variant="secondary"
                disabled={deleteMutation.isPending}
                onClick={() => {
                  deleteMutation.reset();
                  setConfirmDelete(null);
                }}
              >
                Cancel
              </Button>
              <Button
                variant="danger"
                isLoading={deleteMutation.isPending}
                onClick={() => deleteMutation.mutate(confirmDelete.id)}
              >
                Confirm Delete
              </Button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
