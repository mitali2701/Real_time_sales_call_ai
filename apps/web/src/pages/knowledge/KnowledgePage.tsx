import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { RefreshCw, Search, Trash2, UploadCloud } from "lucide-react";
import { useEffect, useState } from "react";
import {
  deleteKnowledgeDocument,
  getJobStatus,
  getKnowledgeDocumentDetail,
  listKnowledgeDocuments,
  reindexKnowledgeDocument,
  searchKnowledgeBase,
  uploadKnowledgeDocument,
} from "../../api/endpoints";
import type {
  KnowledgeDocumentOut,
  KnowledgeKind,
  KnowledgeSearchOut,
} from "../../api/types";
import { Alert } from "../../components/ui/Alert";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { Input } from "../../components/ui/Input";
import { EmptyState, LoadingState } from "../../components/ui/LoadingState";
import { useAuth } from "../../features/auth/auth-context";
import { hasPermission } from "../../lib/permissions";

const STATUS_BADGE: Record<string, "success" | "warning" | "neutral"> = {
  indexed: "success",
  ready: "success",
  processing: "warning",
  pending: "neutral",
  failed: "warning",
};

export function KnowledgePage() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const orgId = user?.active_org_id ?? "";
  const canWrite = hasPermission(user?.role, "kb:write");

  const docsQuery = useQuery({
    queryKey: ["org", orgId, "knowledge", "documents"],
    queryFn: listKnowledgeDocuments,
    enabled: Boolean(orgId),
  });

  const [selectedDocId, setSelectedDocId] = useState<string | null>(null);
  const [confirmDeleteDoc, setConfirmDeleteDoc] = useState<KnowledgeDocumentOut | null>(null);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);

  const [title, setTitle] = useState("");
  const [kind, setKind] = useState<KnowledgeKind>("faq");
  const [language, setLanguage] = useState("en");
  const [pickedFile, setPickedFile] = useState<File | null>(null);
  const [dragActive, setDragActive] = useState(false);

  const [searchQuery, setSearchQuery] = useState("");
  const [searchKind, setSearchKind] = useState<string>("");
  const [searchResult, setSearchResult] = useState<KnowledgeSearchOut | null>(null);

  const detailQuery = useQuery({
    queryKey: ["org", orgId, "knowledge", "detail", selectedDocId],
    queryFn: () => getKnowledgeDocumentDetail(selectedDocId ?? ""),
    enabled: Boolean(orgId && selectedDocId),
  });

  const jobQuery = useQuery({
    queryKey: ["org", orgId, "jobs", activeJobId],
    queryFn: () => getJobStatus(activeJobId ?? ""),
    enabled: Boolean(orgId && activeJobId),
    refetchInterval: (query) => {
      const state = query.state.data?.state;
      if (state === "succeeded" || state === "failed" || state === "dead_letter") {
        return false;
      }
      return 1200;
    },
  });

  useEffect(() => {
    const state = jobQuery.data?.state;
    if (state === "succeeded" || state === "failed" || state === "dead_letter") {
      void queryClient.invalidateQueries({ queryKey: ["org", orgId, "knowledge"] });
    }
  }, [jobQuery.data?.state, orgId, queryClient]);

  const uploadMutation = useMutation({
    mutationFn: uploadKnowledgeDocument,
    onSuccess: async (res) => {
      setTitle("");
      setPickedFile(null);
      setSelectedDocId(res.document.id);
      if (res.job.state === "queued" || res.job.state === "running") {
        setActiveJobId(res.job.id);
      } else {
        setActiveJobId(null);
      }
      await queryClient.invalidateQueries({ queryKey: ["org", orgId, "knowledge"] });
    },
  });

  const reindexMutation = useMutation({
    mutationFn: reindexKnowledgeDocument,
    onSuccess: async (job) => {
      setActiveJobId(job.id);
      await queryClient.invalidateQueries({ queryKey: ["org", orgId, "knowledge"] });
    },
  });

  const deleteMutation = useMutation({
    mutationFn: deleteKnowledgeDocument,
    onSuccess: async (_void, deletedId) => {
      setConfirmDeleteDoc(null);
      if (selectedDocId === deletedId) {
        setSelectedDocId(null);
      }
      await queryClient.invalidateQueries({ queryKey: ["org", orgId, "knowledge"] });
    },
  });

  const searchMutation = useMutation({
    mutationFn: searchKnowledgeBase,
    onSuccess: (res) => {
      setSearchResult(res);
    },
  });

  if (docsQuery.isLoading) {
    return <LoadingState label="Loading knowledge base..." />;
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Knowledge Base</h1>
          <p className="mt-1 text-sm text-slate-600">
            Upload, inspect versioned documents, monitor indexing jobs, and test hybrid RAG search.
          </p>
        </div>
        <Badge tone="brand">{docsQuery.data?.length ?? 0} documents</Badge>
      </div>

      {docsQuery.error ? (
        <Alert error={docsQuery.error} onRetry={() => void docsQuery.refetch()} />
      ) : null}

      {canWrite ? (
        <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
          <h2 className="text-base font-semibold text-slate-900">Upload Knowledge Document</h2>
          {uploadMutation.error ? <Alert error={uploadMutation.error} /> : null}
          {jobQuery.data ? (
            <Alert
              variant={
                jobQuery.data.state === "failed" || jobQuery.data.state === "dead_letter"
                  ? "error"
                  : jobQuery.data.state === "succeeded"
                    ? "success"
                    : "info"
              }
              title={`Indexing job: ${jobQuery.data.state}`}
            >
              {jobQuery.data.last_error
                ? jobQuery.data.last_error
                : `Attempts: ${jobQuery.data.attempts}/${jobQuery.data.max_attempts}`}
            </Alert>
          ) : null}

          <div
            onDragOver={(e) => {
              e.preventDefault();
              setDragActive(true);
            }}
            onDragLeave={() => setDragActive(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragActive(false);
              const dropped = e.dataTransfer.files?.[0] ?? null;
              if (dropped) {
                setPickedFile(dropped);
                if (!title) {
                  setTitle(dropped.name.replace(/\.[^.]+$/, ""));
                }
              }
            }}
            className={`rounded-xl border-2 border-dashed p-5 text-center transition ${
              dragActive ? "border-indigo-500 bg-indigo-50/70" : "border-slate-300 bg-slate-50"
            }`}
          >
            <UploadCloud className="mx-auto h-7 w-7 text-slate-400" aria-hidden="true" />
            <p className="mt-2 text-sm text-slate-700">
              Drag and drop <code>.pdf</code>, <code>.txt</code>, <code>.docx</code>, or{" "}
              <code>.csv</code> documents here, or pick a file below.
            </p>
            <input
              id="kb-upload-file"
              aria-label="Knowledge document file"
              type="file"
              accept=".pdf,.txt,.docx,.csv"
              className="mt-3 text-xs text-slate-700"
              onChange={(e) => {
                const f = e.target.files?.[0] ?? null;
                setPickedFile(f);
                if (f && !title) {
                  setTitle(f.name.replace(/\.[^.]+$/, ""));
                }
              }}
            />
          </div>

          <div className="grid gap-3 sm:grid-cols-4 items-end">
            <Input
              id="kb-upload-title"
              label="Document Title"
              placeholder="Warranty & Service Policy"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
            />
            <div>
              <label htmlFor="kb-upload-kind" className="block text-sm font-medium text-slate-700 mb-1">
                Kind
              </label>
              <select
                id="kb-upload-kind"
                value={kind}
                onChange={(e) => setKind(e.target.value as KnowledgeKind)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
              >
                <option value="faq">FAQ</option>
                <option value="policy">Policy</option>
                <option value="catalog">Catalog</option>
                <option value="manual">Manual</option>
              </select>
            </div>
            <Input
              id="kb-upload-lang"
              label="Language"
              value={language}
              onChange={(e) => setLanguage(e.target.value)}
            />
            <Button
              type="button"
              disabled={!pickedFile || title.trim().length < 2 || uploadMutation.isPending}
              onClick={() => {
                if (pickedFile) {
                  uploadMutation.mutate({
                    file: pickedFile,
                    title: title.trim(),
                    kind,
                    language: language.trim() || "en",
                  });
                }
              }}
            >
              {uploadMutation.isPending ? "Uploading..." : "Upload & Index"}
            </Button>
          </div>
        </section>
      ) : null}

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
          <h2 className="text-base font-semibold text-slate-900">Indexed Documents</h2>
          {reindexMutation.error ? <Alert error={reindexMutation.error} /> : null}
          {deleteMutation.error ? <Alert error={deleteMutation.error} /> : null}

          {!docsQuery.data?.length ? (
            <EmptyState
              title="No knowledge documents yet"
              description="Upload PDF, TXT, DOCX, or CSV files above to start building your grounded knowledge base."
            />
          ) : (
            <ul className="space-y-3">
              {docsQuery.data.map((doc) => (
                <li
                  key={doc.id}
                  className={`rounded-lg border p-3 text-sm transition ${
                    selectedDocId === doc.id
                      ? "border-indigo-500 bg-indigo-50/40"
                      : "border-slate-200 bg-white"
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <button
                      type="button"
                      onClick={() => setSelectedDocId(doc.id)}
                      className="text-left font-semibold text-slate-900 hover:text-indigo-700"
                    >
                      {doc.title}
                    </button>
                    <div className="flex items-center gap-1.5">
                      <Badge tone="neutral">{doc.kind}</Badge>
                      <Badge tone={STATUS_BADGE[doc.status] ?? "neutral"}>{doc.status}</Badge>
                    </div>
                  </div>
                  {doc.warning_flags.length > 0 ? (
                    <p className="mt-1 text-xs text-amber-700">
                      Warnings: {doc.warning_flags.join(", ")}
                    </p>
                  ) : null}
                  {doc.failure_reason ? (
                    <p className="mt-1 text-xs text-red-700">Error: {doc.failure_reason}</p>
                  ) : null}
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <Button
                      type="button"
                      variant="secondary"
                      onClick={() => setSelectedDocId(doc.id)}
                    >
                      Versions
                    </Button>
                    {canWrite ? (
                      <>
                        <Button
                          type="button"
                          variant="secondary"
                          disabled={reindexMutation.isPending}
                          onClick={() => reindexMutation.mutate(doc.id)}
                        >
                          <RefreshCw className="mr-1 h-3.5 w-3.5" aria-hidden="true" />
                          Reindex
                        </Button>
                        <Button
                          type="button"
                          variant="ghost"
                          aria-label={`Delete ${doc.title}`}
                          onClick={() => setConfirmDeleteDoc(doc)}
                        >
                          <Trash2 className="mr-1 h-3.5 w-3.5 text-red-600" aria-hidden="true" />
                          Delete
                        </Button>
                      </>
                    ) : null}
                  </div>
                </li>
              ))}
            </ul>
          )}

          {selectedDocId && detailQuery.data ? (
            <div className="border-t border-slate-200 pt-4 space-y-2">
              <h3 className="text-sm font-semibold text-slate-900">
                Version History — {detailQuery.data.document.title}
              </h3>
              <ul className="space-y-1.5 text-xs">
                {detailQuery.data.versions.map((ver) => (
                  <li
                    key={ver.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-200 bg-slate-50 px-3 py-2"
                  >
                    <span>
                      v{ver.version_number} • {ver.chunk_count} chunks
                      {ver.page_count ? ` • ${ver.page_count} pages` : ""}
                    </span>
                    <div className="flex items-center gap-1.5">
                      {ver.is_active ? <Badge tone="success">Active</Badge> : null}
                      <Badge tone={STATUS_BADGE[ver.status] ?? "neutral"}>{ver.status}</Badge>
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-6 space-y-4">
          <h2 className="text-base font-semibold text-slate-900">Hybrid Retrieval Tester</h2>
          {searchMutation.error ? <Alert error={searchMutation.error} /> : null}
          <form
            className="space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              if (searchQuery.trim().length >= 2) {
                searchMutation.mutate({
                  query: searchQuery.trim(),
                  kind: searchKind ? (searchKind as KnowledgeKind) : undefined,
                  top_k: 8,
                });
              }
            }}
          >
            <div className="grid gap-3 sm:grid-cols-3 items-end">
              <div className="sm:col-span-2">
                <Input
                  id="kb-search-query"
                  label="Test Question / Query"
                  placeholder="What does the extended warranty cover?"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                />
              </div>
              <div>
                <label htmlFor="kb-search-kind" className="block text-sm font-medium text-slate-700 mb-1">
                  Filter Kind
                </label>
                <select
                  id="kb-search-kind"
                  value={searchKind}
                  onChange={(e) => setSearchKind(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                >
                  <option value="">All kinds</option>
                  <option value="faq">FAQ</option>
                  <option value="policy">Policy</option>
                  <option value="catalog">Catalog</option>
                  <option value="manual">Manual</option>
                </select>
              </div>
            </div>
            <Button
              type="submit"
              disabled={searchQuery.trim().length < 2 || searchMutation.isPending}
            >
              <Search className="mr-1.5 h-4 w-4" aria-hidden="true" />
              {searchMutation.isPending ? "Searching..." : "Test Retrieval"}
            </Button>
          </form>

          {searchResult ? (
            <div className="space-y-3 pt-2">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
                <span>
                  Candidates: {searchResult.vector_candidates} vector /{" "}
                  {searchResult.keyword_candidates} keyword
                </span>
                <span>Gate threshold: {searchResult.threshold_applied}</span>
              </div>

              {searchResult.abstained ? (
                <Alert variant="warning" title="Abstained (Below Relevance Gate)">
                  {searchResult.message ?? "Not found in your knowledge base."}
                </Alert>
              ) : (
                <ul className="space-y-3">
                  {searchResult.hits.map((hit) => (
                    <li
                      key={hit.chunk_id}
                      className="rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs space-y-1.5"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-semibold text-slate-900">
                          {hit.document_title} (v{hit.version_number})
                          {hit.section ? ` — ${hit.section}` : ""}
                        </span>
                        <Badge tone="brand">
                          RRF {hit.rrf_score.toFixed(4)} • Signal {hit.signal_score.toFixed(2)}
                        </Badge>
                      </div>
                      <p className="text-[11px] text-slate-500">
                        Vector: {hit.vector_score !== null ? hit.vector_score.toFixed(3) : "—"} |
                        Keyword: {hit.keyword_score !== null ? hit.keyword_score.toFixed(3) : "—"}
                        {hit.page_number ? ` | Page ${hit.page_number}` : ""}
                      </p>
                      <pre className="whitespace-pre-wrap break-words rounded bg-white p-2 font-sans text-xs text-slate-800 border border-slate-200">
                        {hit.content}
                      </pre>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ) : null}
        </section>
      </div>

      {confirmDeleteDoc ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="kb-delete-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4"
        >
          <div className="w-full max-w-md rounded-xl bg-white p-6 shadow-xl space-y-4">
            <h2 id="kb-delete-title" className="text-lg font-bold text-slate-900">
              Confirm Knowledge Deletion
            </h2>
            <p className="text-sm text-slate-700">
              Permanently delete <strong>{confirmDeleteDoc.title}</strong>, all immutable versions,
              vector chunks, and private stored files? This action cannot be undone.
            </p>
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="secondary"
                disabled={deleteMutation.isPending}
                onClick={() => setConfirmDeleteDoc(null)}
              >
                Cancel
              </Button>
              <Button
                type="button"
                disabled={deleteMutation.isPending}
                onClick={() => deleteMutation.mutate(confirmDeleteDoc.id)}
              >
                {deleteMutation.isPending ? "Deleting..." : "Confirm Delete"}
              </Button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
