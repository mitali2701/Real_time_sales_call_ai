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
import { useAuth } from "../../features/auth/auth-context";
import { hasPermission } from "../../lib/permissions";

const STATUS_BADGE: Record<string, "success" | "warning" | "neutral"> = {
  analyzed: "success",
  transcribed: "success",
  processing: "warning",
  handoff: "warning",
  failed: "warning",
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

  useEffect(() => {
    if (!confirmDelete) return;
    function onKeyDown(evt: KeyboardEvent) {
      if (evt.key === "Escape") {
        setConfirmDelete(null);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [confirmDelete]);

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

  function handleCreateSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    createMutation.mutate();
  }

  const items = conversationsQuery.data ?? [];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Conversations</h1>
          <p className="mt-1 text-sm text-slate-600">
            Consented live browser capture, audio upload, speaker-labelled transcripts, and analysis.
          </p>
        </div>
        {canWrite ? (
          <Button onClick={() => setShowCreate((prev) => !prev)}>
            <Plus className="h-4 w-4" />
            New Conversation
          </Button>
        ) : null}
      </div>

      {bannerError ? <Alert variant="error" title={bannerError} /> : null}

      {showCreate && canWrite ? (
        <form
          onSubmit={handleCreateSubmit}
          className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
        >
          <h2 className="text-base font-semibold text-slate-900">Start a Conversation</h2>
          <div className="mt-4 grid gap-4 sm:grid-cols-3">
            <Input
              label="Conversation Title"
              value={newTitle}
              onChange={(e) => setNewTitle(e.target.value)}
              placeholder="e.g. Discovery call with Acme"
              maxLength={200}
            />
            <div>
              <label
                htmlFor="conv-channel"
                className="mb-1 block text-sm font-medium text-slate-700"
              >
                Capture Mode
              </label>
              <select
                id="conv-channel"
                value={newChannel}
                onChange={(e) => setNewChannel(e.target.value as "live" | "upload")}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 focus:outline-none"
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
          <div className="mt-4 flex justify-end gap-2">
            <Button type="button" variant="secondary" onClick={() => setShowCreate(false)}>
              Cancel
            </Button>
            <Button type="submit" isLoading={createMutation.isPending}>
              Create &amp; Open
            </Button>
          </div>
        </form>
      ) : null}

      <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white p-4">
        <div className="relative min-w-[220px] flex-1">
          <Search className="pointer-events-none absolute top-2.5 left-3 h-4 w-4 text-slate-400" />
          <input
            id="conversations-search"
            name="search"
            type="search"
            aria-label="Search conversations"
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            placeholder="Search by conversation title..."
            className="w-full rounded-lg border border-slate-300 py-2 pr-3 pl-9 text-sm text-slate-900 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 focus:outline-none"
          />
        </div>
        <select
          id="conversations-status-filter"
          name="status"
          aria-label="Filter by status"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 focus:outline-none"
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
          title="No conversations yet"
          description="Create a conversation to capture consented live audio or upload a call recording."
        />
      ) : (
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white shadow-sm">
          <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
            <thead className="bg-slate-50 text-xs font-semibold tracking-wider text-slate-600 uppercase">
              <tr>
                <th className="px-4 py-3">Conversation</th>
                <th className="px-4 py-3">Channel</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Duration</th>
                <th className="px-4 py-3">Updated</th>
                <th className="px-4 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {items.map((conv) => (
                <tr key={conv.id} className="hover:bg-slate-50">
                  <td className="px-4 py-3 font-medium text-slate-900">
                    <Link
                      to={`/conversations/${encodeURIComponent(conv.id)}`}
                      className="text-indigo-700 hover:underline"
                    >
                      {conv.title || "Untitled Conversation"}
                    </Link>
                    {conv.handoff_required ? (
                      <span className="ml-2">
                        <Badge tone="warning">Handoff</Badge>
                      </span>
                    ) : null}
                  </td>
                  <td className="px-4 py-3 text-slate-600">
                    <span className="inline-flex items-center gap-1.5">
                      {conv.channel === "live" ? (
                        <Mic className="h-3.5 w-3.5 text-indigo-600" />
                      ) : (
                        <Upload className="h-3.5 w-3.5 text-slate-500" />
                      )}
                      {conv.channel}
                    </span>
                  </td>
                  <td className="px-4 py-3">
                    <Badge tone={STATUS_BADGE[conv.status] ?? "neutral"}>{conv.status}</Badge>
                  </td>
                  <td className="px-4 py-3 text-slate-600">
                    {conv.duration_seconds !== null ? `${conv.duration_seconds}s` : "—"}
                  </td>
                  <td className="px-4 py-3 text-slate-500">
                    {new Date(conv.updated_at).toLocaleString()}
                  </td>
                  <td className="px-4 py-3 text-right">
                    <div className="flex justify-end gap-2">
                      <Link
                        to={`/conversations/${encodeURIComponent(conv.id)}`}
                        className="rounded-lg border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100"
                      >
                        Open
                      </Link>
                      {canDelete ? (
                        <button
                          type="button"
                          onClick={() => setConfirmDelete(conv)}
                          aria-label={`Delete ${conv.title}`}
                          className="rounded-lg border border-rose-200 px-2 py-1 text-xs font-medium text-rose-700 hover:bg-rose-50"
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
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4"
        >
          <div className="w-full max-w-md rounded-xl bg-white p-6 shadow-xl">
            <h2 id="delete-conv-title" className="text-lg font-semibold text-slate-900">
              Delete conversation?
            </h2>
            <p className="mt-2 text-sm text-slate-600">
              This permanently removes &ldquo;{confirmDelete.title}&rdquo;, its transcript segments,
              analysis, and temporary audio blobs.
            </p>
            <div className="mt-5 flex justify-end gap-2">
              <Button variant="secondary" onClick={() => setConfirmDelete(null)}>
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
