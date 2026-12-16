import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, RefreshCw, Search, Trash2, UploadCloud } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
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
import { PageHeader } from "../../components/ui/PageHeader";
import { useAuth } from "../../features/auth/auth-context";
import { hasPermission } from "../../lib/permissions";

const STATUS_BADGE: Record<string, "teal" | "warning" | "neutral" | "coral"> = {
  indexed: "teal",
  ready: "teal",
  processing: "warning",
  pending: "neutral",
  failed: "coral",
  dead_letter: "coral",
};

const ALLOWED_KB_EXTENSIONS = [".pdf", ".txt", ".docx", ".csv"];
const MAX_KB_BYTES = 10 * 1024 * 1024;

function validateKnowledgeFile(file: File): string | null {
  const lower = file.name.trim().toLowerCase();
  const hasAllowedExt = ALLOWED_KB_EXTENSIONS.some((ext) => lower.endsWith(ext));
  if (!hasAllowedExt) {
    return `Unsupported file type for "${file.name}". Allowed formats: PDF, TXT, DOCX, CSV.`;
  }
  if (file.size <= 0) {
    return `"${file.name}" is empty (0 bytes) and cannot be indexed.`;
  }
  if (file.size > MAX_KB_BYTES) {
    return `"${file.name}" exceeds the 10 MB upload limit.`;
  }
  return null;
}

export function KnowledgePage() {
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const orgId = user?.active_org_id ?? "";
  const canWrite = hasPermission(user?.role, "kb:write");

  const docsQuery = useQuery({
    queryKey: ["org", orgId, "knowledge", "documents"],
    queryFn: listKnowledgeDocuments,
    enabled: Boolean(orgId),
    refetchInterval: (query) => {
      const hasInFlight = (query.state.data ?? []).some(
        (doc) => doc.status === "pending" || doc.status === "processing",
      );
      return hasInFlight ? 1500 : false;
    },
  });

  const [selectedDocId, setSelectedDocId] = useState<string | null>(null);
  const [confirmDeleteDoc, setConfirmDeleteDoc] = useState<KnowledgeDocumentOut | null>(null);
  const [activeJobIds, setActiveJobIds] = useState<string[]>([]);

  const [targetDocumentId, setTargetDocumentId] = useState<string>("");
  const [title, setTitle] = useState("");
  const [kind, setKind] = useState<KnowledgeKind>("faq");
  const [language, setLanguage] = useState("en");
  const [pickedFile, setPickedFile] = useState<File | null>(null);
  const [uploadValidationError, setUploadValidationError] = useState<string | null>(null);
  const [dragActive, setDragActive] = useState(false);

  const [searchQuery, setSearchQuery] = useState("");
  const [searchKind, setSearchKind] = useState<string>("");
  const [searchResult, setSearchResult] = useState<KnowledgeSearchOut | null>(null);

  const [prevOrgId, setPrevOrgId] = useState(orgId);
  if (prevOrgId !== orgId) {
    setPrevOrgId(orgId);
    setSelectedDocId(null);
    setConfirmDeleteDoc(null);
    setActiveJobIds([]);
    setTargetDocumentId("");
    setPickedFile(null);
    setUploadValidationError(null);
    setSearchResult(null);
  }

  const detailQuery = useQuery({
    queryKey: ["org", orgId, "knowledge", "detail", selectedDocId],
    queryFn: () => getKnowledgeDocumentDetail(selectedDocId ?? ""),
    enabled: Boolean(orgId && selectedDocId),
  });

  const jobQueries = useQueries({
    queries: activeJobIds.map((jobId) => ({
      queryKey: ["org", orgId, "jobs", jobId],
      queryFn: () => getJobStatus(jobId),
      enabled: Boolean(orgId && jobId),
      refetchInterval: (query: { state: { data?: { state?: string } } }) => {
        const state = query.state.data?.state;
        if (state === "succeeded" || state === "failed" || state === "dead_letter") {
          return false;
        }
        return 1200;
      },
    })),
  });

  const terminalJobsKey = useMemo(
    () =>
      jobQueries
        .map((q) => (q.data ? `${q.data.id}:${q.data.state}` : ""))
        .filter((item) =>
          item.endsWith(":succeeded") ||
          item.endsWith(":failed") ||
          item.endsWith(":dead_letter"),
        )
        .join("|"),
    [jobQueries],
  );

  useEffect(() => {
    if (terminalJobsKey) {
      void queryClient.invalidateQueries({ queryKey: ["org", orgId, "knowledge"] });
    }
  }, [terminalJobsKey, orgId, queryClient]);

  const handleFileSelection = (file: File | null) => {
    if (!file) {
      setPickedFile(null);
      setUploadValidationError(null);
      return;
    }
    const validationErr = validateKnowledgeFile(file);
    if (validationErr) {
      setPickedFile(null);
      setUploadValidationError(validationErr);
      return;
    }
    setUploadValidationError(null);
    setPickedFile(file);
    if (!title) {
      setTitle(file.name.replace(/\.[^.]+$/, ""));
    }
  };

  const uploadMutation = useMutation({
    mutationFn: uploadKnowledgeDocument,
    onSuccess: async (res) => {
      setTitle("");
      setPickedFile(null);
      setTargetDocumentId("");
      setUploadValidationError(null);
      setSelectedDocId(res.document.id);
      setActiveJobIds((prev) => (prev.includes(res.job.id) ? prev : [...prev, res.job.id]));
      await queryClient.invalidateQueries({ queryKey: ["org", orgId, "knowledge"] });
    },
  });

  const reindexMutation = useMutation({
    mutationFn: reindexKnowledgeDocument,
    onSuccess: async (job) => {
      setActiveJobIds((prev) => (prev.includes(job.id) ? prev : [...prev, job.id]));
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

  useEffect(() => {
    if (!confirmDeleteDoc) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !deleteMutation.isPending) {
        setConfirmDeleteDoc(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [confirmDeleteDoc, deleteMutation.isPending]);

  if (docsQuery.isLoading) {
    return <LoadingState label="Loading knowledge base..." />;
  }

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow="Grounded Corpus"
        title="Knowledge Base"
        subtitle="Upload, inspect versioned documents, monitor indexing jobs, and test hybrid RAG search."
        icon={BookOpen}
        tone="violet"
        breadcrumbs={[{ label: "Workspace", to: "/dashboard" }, { label: "Knowledge Base" }]}
        badges={<Badge tone="brand">{docsQuery.data?.length ?? 0} documents</Badge>}
      />

      {docsQuery.error ? (
        <Alert error={docsQuery.error} onRetry={() => void docsQuery.refetch()} />
      ) : null}

      {canWrite ? (
        <section className="space-y-4 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs">
          <h2 className="text-base font-bold text-[#1c1726]">Upload Knowledge Document</h2>
          {uploadMutation.error ? <Alert error={uploadMutation.error} /> : null}
          {uploadValidationError ? (
            <Alert variant="error" title="Invalid document file">
              {uploadValidationError}
            </Alert>
          ) : null}
          <div aria-live="polite" className="space-y-2">
            {jobQueries.map((q, idx) => {
              const job = q.data;
              const jid = activeJobIds[idx] ?? String(idx);
              if (q.error) {
                return <Alert key={jid} error={q.error} onRetry={() => void q.refetch()} />;
              }
              if (!job) {
                return null;
              }
              return (
                <Alert
                  key={job.id}
                  variant={
                    job.state === "failed" || job.state === "dead_letter"
                      ? "error"
                      : job.state === "succeeded"
                        ? "success"
                        : "info"
                  }
                  title={`Indexing job: ${job.state}`}
                >
                  {job.last_error
                    ? job.last_error
                    : `Attempts: ${job.attempts}/${job.max_attempts}`}
                </Alert>
              );
            })}
          </div>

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
              handleFileSelection(dropped);
            }}
            className={`rounded-2xl border-2 border-dashed p-6 text-center transition ${
              dragActive
                ? "border-[#6d28d9] bg-[#f4efff]"
                : "border-[#d4cab9] bg-[#faf8f5]"
            }`}
          >
            <UploadCloud className="mx-auto h-7 w-7 text-[#6d28d9]" aria-hidden="true" />
            <p className="mt-2 text-sm text-[#3c344a]">
              Drag and drop <code>.pdf</code>, <code>.txt</code>, <code>.docx</code>, or{" "}
              <code>.csv</code> documents here, or pick a file below.
            </p>
            <input
              id="kb-upload-file"
              aria-label="Knowledge document file"
              type="file"
              accept=".pdf,.txt,.docx,.csv"
              className="mt-3 text-xs text-[#3c344a]"
              onChange={(e) => {
                handleFileSelection(e.target.files?.[0] ?? null);
              }}
            />
          </div>

          {docsQuery.data?.length ? (
            <div>
              <label
                htmlFor="kb-upload-target-doc"
                className="mb-1.5 block text-sm font-semibold text-[#221933]"
              >
                Upload Mode (Optional New Version)
              </label>
              <select
                id="kb-upload-target-doc"
                value={targetDocumentId}
                onChange={(e) => {
                  const chosenId = e.target.value;
                  setTargetDocumentId(chosenId);
                  const existing = docsQuery.data?.find((d) => d.id === chosenId);
                  if (existing) {
                    setTitle(existing.title);
                    if (
                      existing.kind === "faq" ||
                      existing.kind === "policy" ||
                      existing.kind === "catalog" ||
                      existing.kind === "manual"
                    ) {
                      setKind(existing.kind);
                    }
                    setLanguage(existing.language);
                  }
                }}
                className="w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
              >
                <option value="">Create new document</option>
                {docsQuery.data.map((doc) => (
                  <option key={doc.id} value={doc.id}>
                    New version of: {doc.title} ({doc.kind})
                  </option>
                ))}
              </select>
            </div>
          ) : null}

          <div className="grid gap-3 sm:grid-cols-4 items-end">
            <Input
              id="kb-upload-title"
              label="Document Title"
              placeholder="Warranty & Service Policy"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
            />
            <div>
              <label htmlFor="kb-upload-kind" className="mb-1.5 block text-sm font-semibold text-[#221933]">
                Kind
              </label>
              <select
                id="kb-upload-kind"
                value={kind}
                onChange={(e) => setKind(e.target.value as KnowledgeKind)}
                className="w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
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
              disabled={
                !pickedFile ||
                Boolean(uploadValidationError) ||
                title.trim().length < 2 ||
                uploadMutation.isPending
              }
              onClick={() => {
                if (pickedFile && !uploadValidationError) {
                  uploadMutation.mutate({
                    file: pickedFile,
                    title: title.trim(),
                    kind,
                    language: language.trim() || "en",
                    documentId: targetDocumentId || undefined,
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
        <section className="space-y-4 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs">
          <h2 className="text-base font-bold text-[#1c1726]">Indexed Documents</h2>
          {reindexMutation.error ? <Alert error={reindexMutation.error} /> : null}
          {deleteMutation.error ? <Alert error={deleteMutation.error} /> : null}

          {!docsQuery.data?.length ? (
            <EmptyState
              headingLevel="h3"
              icon={BookOpen}
              title="No knowledge documents yet"
              description="Upload PDF, TXT, DOCX, or CSV files above to start building your grounded knowledge base."
            />
          ) : (
            <ul className="space-y-3">
              {docsQuery.data.map((doc) => (
                <li
                  key={doc.id}
                  className={`rounded-xl border p-4 text-sm transition ${
                    selectedDocId === doc.id
                      ? "border-[#6d28d9] bg-[#f4efff]/60"
                      : "border-[#e5ded1] bg-[#faf8f5]"
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <button
                      type="button"
                      onClick={() => setSelectedDocId(doc.id)}
                      className="text-left font-bold text-[#1c1726] hover:text-[#6d28d9]"
                    >
                      {doc.title}
                    </button>
                    <div className="flex items-center gap-1.5">
                      <Badge tone="plum">{doc.kind}</Badge>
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
                          <Trash2 className="mr-1 h-3.5 w-3.5 text-[#b93829]" aria-hidden="true" />
                          Delete
                        </Button>
                      </>
                    ) : null}
                  </div>
                </li>
              ))}
            </ul>
          )}

          {selectedDocId ? (
            <div className="space-y-2 border-t border-[#efe8dc] pt-4">
              {detailQuery.isLoading ? (
                <LoadingState label="Loading document versions..." />
              ) : detailQuery.error ? (
                <Alert error={detailQuery.error} onRetry={() => void detailQuery.refetch()} />
              ) : detailQuery.data ? (
                <>
                  <h3 className="text-sm font-bold text-[#1c1726]">
                    Version History — {detailQuery.data.document.title}
                  </h3>
                  <ul className="space-y-1.5 text-xs">
                    {detailQuery.data.versions.map((ver) => (
                      <li
                        key={ver.id}
                        className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-[#e5ded1] bg-[#faf8f5] px-3 py-2"
                      >
                        <span>
                          v{ver.version_number} • {ver.chunk_count} chunks
                          {ver.page_count ? ` • ${ver.page_count} pages` : ""}
                        </span>
                        <div className="flex items-center gap-1.5">
                          {ver.is_active ? <Badge tone="teal">Active</Badge> : null}
                          <Badge tone={STATUS_BADGE[ver.status] ?? "neutral"}>{ver.status}</Badge>
                        </div>
                      </li>
                    ))}
                  </ul>
                </>
              ) : null}
            </div>
          ) : null}
        </section>

        <section className="min-w-0 space-y-4 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xs">
          <h2 className="text-base font-bold text-[#1c1726]">Hybrid Retrieval Tester</h2>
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
                <label htmlFor="kb-search-kind" className="mb-1.5 block text-sm font-semibold text-[#221933]">
                  Filter Kind
                </label>
                <select
                  id="kb-search-kind"
                  value={searchKind}
                  onChange={(e) => setSearchKind(e.target.value)}
                  className="w-full rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3.5 py-2.5 text-sm text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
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
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[#554c66]">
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
                      className="space-y-1.5 rounded-xl border border-[#e5ded1] bg-[#faf8f5] p-3 text-xs"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-bold text-[#1c1726]">
                          {hit.document_title} (v{hit.version_number})
                          {hit.section ? ` — ${hit.section}` : ""}
                        </span>
                        <Badge tone="brand">
                          RRF {hit.rrf_score.toFixed(4)} • Signal {hit.signal_score.toFixed(2)}
                        </Badge>
                      </div>
                      <p className="text-[11px] text-[#554c66]">
                        Vector: {hit.vector_score !== null ? hit.vector_score.toFixed(3) : "—"} |
                        Keyword: {hit.keyword_score !== null ? hit.keyword_score.toFixed(3) : "—"}
                        {hit.page_number ? ` | Page ${hit.page_number}` : ""}
                      </p>
                      <pre className="min-w-0 overflow-x-auto whitespace-pre-wrap break-words rounded-lg border border-[#e5ded1] bg-[#fffdf9] p-2.5 font-sans text-xs text-[#1c1726]">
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
          className="fixed inset-0 z-50 flex items-center justify-center bg-[#181224]/60 p-4 backdrop-blur-xs"
        >
          <div className="w-full max-w-md space-y-4 rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-xl">
            <h2 id="kb-delete-title" className="text-lg font-bold text-[#1c1726]">
              Confirm Knowledge Deletion
            </h2>
            <p className="text-sm text-[#554c66]">
              Permanently delete <strong>{confirmDeleteDoc.title}</strong>, all immutable versions,
              vector chunks, and private stored files? This action cannot be undone.
            </p>
            {deleteMutation.error ? <Alert error={deleteMutation.error} /> : null}
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="secondary"
                disabled={deleteMutation.isPending}
                onClick={() => {
                  deleteMutation.reset();
                  setConfirmDeleteDoc(null);
                }}
              >
                Cancel
              </Button>
              <Button
                type="button"
                variant="danger"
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
