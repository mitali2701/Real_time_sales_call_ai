import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Mic,
  MicOff,
  ShieldCheck,
  Sparkles,
  UploadCloud,
} from "lucide-react";
import { type ChangeEvent, type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ApiError } from "../../api/client";
import {
  analyzeConversation,
  checkLiveCaptureGate,
  flagConversationHandoff,
  getConversationConsent,
  getConversationDetail,
  getJobStatus,
  getSpeechHealth,
  listConversationSpeakers,
  recordConversationConsent,
  updateConversationSpeakers,
  uploadConversationAudio,
} from "../../api/endpoints";
import type { LawfulBasis, SpeakerRole } from "../../api/types";
import { Alert } from "../../components/ui/Alert";
import { Badge } from "../../components/ui/Badge";
import { Button } from "../../components/ui/Button";
import { SalesCopilotPanel } from "../../features/copilot/SalesCopilotPanel";
import { Input } from "../../components/ui/Input";
import { EmptyState, LoadingState } from "../../components/ui/LoadingState";
import { useToast } from "../../components/ui/toast-context";
import { useAuth } from "../../features/auth/auth-context";
import { hasPermission } from "../../lib/permissions";

const ALLOWED_AUDIO_EXTENSIONS = [".wav", ".mp3", ".m4a", ".webm"];
const MAX_AUDIO_BYTES = 50 * 1024 * 1024;
const MAX_JOB_POLL_ATTEMPTS = 20;
const LIVE_CHUNK_ROTATION_MS = 4000;

function extensionForAudioMime(mime: string | undefined): string {
  const lower = (mime ?? "").toLowerCase();
  if (lower.includes("mp4") || lower.includes("m4a") || lower.includes("aac")) {
    return ".m4a";
  }
  if (lower.includes("mpeg") || lower.includes("mp3")) {
    return ".mp3";
  }
  if (lower.includes("wav")) {
    return ".wav";
  }
  return ".webm";
}

function validateClientAudioFile(
  file: File,
  maxAudioBytes = MAX_AUDIO_BYTES,
  maxCloudAudioBytes?: number | null,
): string | null {
  const lower = file.name.trim().toLowerCase();
  if (!ALLOWED_AUDIO_EXTENSIONS.some((ext) => lower.endsWith(ext))) {
    return `Unsupported audio format for "${file.name}". Allowed: WAV, MP3, M4A, WebM.`;
  }
  if (file.size <= 0) {
    return `"${file.name}" is empty (0 bytes).`;
  }
  if (lower.endsWith(".wav") && maxCloudAudioBytes && file.size > maxCloudAudioBytes) {
    const cloudMb = Math.max(1, Math.round(maxCloudAudioBytes / (1024 * 1024)));
    return `WAV file "${file.name}" exceeds the ${cloudMb} MB (~13 min) cloud Whisper upload limit; upload a shorter clip or split into chunks.`;
  }
  if (file.size > maxAudioBytes) {
    const mb = Math.max(1, Math.round(maxAudioBytes / (1024 * 1024)));
    return `"${file.name}" exceeds the ${mb} MB upload limit.`;
  }
  return null;
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export function ConversationDetailPage() {
  const { conversationId = "" } = useParams<{ conversationId: string }>();
  const { user } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();
  const orgId = user?.active_org_id ?? "";
  const canWrite = hasPermission(user?.role, "conv:write");
  const canDelete = hasPermission(user?.role, "conv:delete");

  const [lawfulBasis, setLawfulBasis] = useState<LawfulBasis>("customer_affirmative");
  const [bannerError, setBannerError] = useState<unknown>(null);
  const [bannerSuccess, setBannerSuccess] = useState<string | null>(null);
  const [confirmWithdrawDelete, setConfirmWithdrawDelete] = useState(false);

  const [isRecording, setIsRecording] = useState(false);
  const [recordingSeconds, setRecordingSeconds] = useState(0);
  const [micPermissionHelp, setMicPermissionHelp] = useState<string | null>(null);
  const [chunkStatus, setChunkStatus] = useState<string | null>(null);

  const [pickedAudio, setPickedAudio] = useState<File | null>(null);
  const [audioValidationErr, setAudioValidationErr] = useState<string | null>(null);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [activeJobState, setActiveJobState] = useState<string | null>(null);
  const [activeJobError, setActiveJobError] = useState<string | null>(null);

  const [roleDrafts, setRoleDrafts] = useState<Record<string, SpeakerRole>>({});
  const [handoffReason, setHandoffReason] = useState("");

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const chunkQueueRef = useRef<Promise<void>>(Promise.resolve());
  const chunkCounterRef = useRef<number>(0);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const rotationTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const isRecordingRef = useRef(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const mountedRef = useRef(true);

  const activeContextRef = useRef({ orgId, conversationId });
  useEffect(() => {
    activeContextRef.current = { orgId, conversationId };
  }, [orgId, conversationId]);

  const stopActiveCapture = useCallback(() => {
    isRecordingRef.current = false;
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (rotationTimerRef.current) {
      clearInterval(rotationTimerRef.current);
      rotationTimerRef.current = null;
    }
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== "inactive") {
      mediaRecorderRef.current.onstop = null;
      mediaRecorderRef.current.ondataavailable = null;
      mediaRecorderRef.current.stop();
    }
    mediaRecorderRef.current = null;
    mediaStreamRef.current?.getTracks().forEach((t) => t.stop());
    mediaStreamRef.current = null;
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      stopActiveCapture();
    };
  }, [stopActiveCapture]);

  const contextKey = `${orgId ?? ""}:${conversationId}`;
  const [prevContextKey, setPrevContextKey] = useState(contextKey);
  if (prevContextKey !== contextKey) {
    setPrevContextKey(contextKey);
    setIsRecording(false);
    setRecordingSeconds(0);
    setBannerError(null);
    setBannerSuccess(null);
    setMicPermissionHelp(null);
    setChunkStatus(null);
    setPickedAudio(null);
    setAudioValidationErr(null);
    setActiveJobId(null);
    setActiveJobState(null);
    setActiveJobError(null);
    setRoleDrafts({});
    setHandoffReason("");
    setConfirmWithdrawDelete(false);
  }

  useEffect(() => {
    stopActiveCapture();
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  }, [orgId, conversationId, stopActiveCapture]);

  const detailQuery = useQuery({
    queryKey: ["org", orgId, "conversations", conversationId, "detail"],
    queryFn: () => getConversationDetail(conversationId),
    enabled: Boolean(orgId && conversationId),
  });

  const consentQuery = useQuery({
    queryKey: ["org", orgId, "conversations", conversationId, "consent"],
    queryFn: () => getConversationConsent(conversationId),
    enabled: Boolean(orgId && conversationId),
  });

  const speakersQuery = useQuery({
    queryKey: ["org", orgId, "conversations", conversationId, "speakers"],
    queryFn: () => listConversationSpeakers(conversationId),
    enabled: Boolean(orgId && conversationId),
  });

  const refreshAll = useCallback(async () => {
    await Promise.all([
      queryClient.invalidateQueries({
        queryKey: ["org", orgId, "conversations", conversationId, "detail"],
      }),
      queryClient.invalidateQueries({
        queryKey: ["org", orgId, "conversations", conversationId, "consent"],
      }),
      queryClient.invalidateQueries({
        queryKey: ["org", orgId, "conversations", conversationId, "speakers"],
      }),
      queryClient.invalidateQueries({
        queryKey: ["conversations", orgId, conversationId, "suggestions"],
      }),
    ]);
  }, [queryClient, orgId, conversationId]);

  // Bounded exponential backoff job polling with clean termination
  useEffect(() => {
    if (!activeJobId) return;
    let cancelled = false;
    async function poll() {
      let delayMs = 1000;
      for (let attempt = 0; attempt < MAX_JOB_POLL_ATTEMPTS; attempt += 1) {
        if (cancelled) return;
        try {
          const job = await getJobStatus(activeJobId!);
          if (cancelled) return;
          setActiveJobState(job.state);
          if (job.state === "succeeded" || job.state === "completed") {
            setActiveJobError(null);
            await refreshAll();
            return;
          }
          if (job.state === "failed" || job.state === "dead_letter") {
            setActiveJobError(job.last_error || "Audio transcription job failed.");
            return;
          }
        } catch (err) {
          if (cancelled) return;
          setActiveJobError(
            err instanceof ApiError ? err.detail : "Unable to poll transcription job status.",
          );
          return;
        }
        await sleep(delayMs);
        delayMs = Math.min(5000, Math.round(delayMs * 1.5));
      }
      if (!cancelled) {
        setActiveJobError("Job polling timed out; refresh to check latest status.");
      }
    }
    void poll();
    return () => {
      cancelled = true;
    };
  }, [activeJobId, refreshAll]);

  const sttHealthQuery = useQuery({
    queryKey: ["speech", orgId, "health"],
    queryFn: getSpeechHealth,
    enabled: Boolean(orgId),
    retry: false,
  });

  const effectiveConsent = consentQuery.data?.effective ?? {};
  const hasRequiredConsent = Boolean(
    effectiveConsent.recording && effectiveConsent.transcription,
  );

  const grantConsentMutation = useMutation({
    mutationFn: async () => {
      await recordConversationConsent(conversationId, {
        consent_type: "recording",
        granted: true,
        lawful_basis: lawfulBasis,
      });
      await recordConversationConsent(conversationId, {
        consent_type: "transcription",
        granted: true,
        lawful_basis: lawfulBasis,
      });
    },
    onSuccess: async () => {
      setBannerError(null);
      setBannerSuccess("Recording and transcription consent recorded.");
      toast.success("Consent recorded", "Audio capture and upload are now enabled.");
      await refreshAll();
    },
    onError: (err) => {
      setBannerError(err);
    },
  });

  const withdrawConsentMutation = useMutation({
    mutationFn: async (deleteDerived: boolean) => {
      stopActiveCapture();
      setIsRecording(false);
      // Withdraw transcription first (non-destructive), then recording with optional derived purge
      // so both append-only withdrawal records commit cleanly without a 404 on the second request.
      await recordConversationConsent(conversationId, {
        consent_type: "transcription",
        granted: false,
        lawful_basis: lawfulBasis,
        delete_derived_data: false,
      });
      await recordConversationConsent(conversationId, {
        consent_type: "recording",
        granted: false,
        lawful_basis: lawfulBasis,
        delete_derived_data: deleteDerived,
      });
    },
    onSuccess: async (_data, deleteDerived) => {
      setConfirmWithdrawDelete(false);
      setBannerError(null);
      setBannerSuccess(
        deleteDerived
          ? "Consent withdrawn and derived transcript/analysis deleted."
          : "Consent withdrawn. Capture and upload are now blocked.",
      );
      await Promise.all([
        refreshAll(),
        queryClient.invalidateQueries({ queryKey: ["org", orgId, "conversations"] }),
      ]);
    },
    onError: (err) => {
      setConfirmWithdrawDelete(false);
      setBannerError(err);
    },
  });

  useEffect(() => {
    if (!confirmWithdrawDelete) return;
    function onKeyDown(evt: KeyboardEvent) {
      if (evt.key === "Escape" && !withdrawConsentMutation.isPending) {
        setConfirmWithdrawDelete(false);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [confirmWithdrawDelete, withdrawConsentMutation.isPending]);

  const uploadAudioMutation = useMutation({
    mutationFn: async (file: File) =>
      uploadConversationAudio({
        conversationId,
        file,
        filename: file.name,
        language: detailQuery.data?.conversation.language,
        isChunk: false,
        chunkIndex: 0,
      }),
    onSuccess: async (res) => {
      setPickedAudio(null);
      if (fileInputRef.current) {
        fileInputRef.current.value = "";
      }
      setActiveJobState(res.job.state);
      if (res.job.state === "failed") {
        const failureMsg =
          res.job.last_error ||
          "Audio upload was stored, but speech transcription failed.";
        setActiveJobId(null);
        setBannerSuccess(null);
        setActiveJobError(failureMsg);
        setBannerError(failureMsg);
        toast.error("Transcription failed", failureMsg);
        await refreshAll();
        return;
      }
      setBannerError(null);
      setActiveJobError(null);
      if (res.job.state !== "succeeded" && res.job.state !== "completed") {
        setActiveJobId(res.job.id);
        setBannerSuccess("Audio uploaded; transcript processing started.");
        toast.success("Audio uploaded", "Transcript processing started.");
      } else {
        setActiveJobId(null);
        setBannerSuccess("Audio uploaded and transcribed.");
        toast.success("Audio transcribed", "Transcript segments are ready.");
      }
      await refreshAll();
    },
    onError: (err) => {
      setBannerError(err);
    },
  });

  const updateSpeakersMutation = useMutation({
    mutationFn: async (speakers: Array<{ speaker_label: string; role: SpeakerRole }>) =>
      updateConversationSpeakers(conversationId, { speakers }),
    onSuccess: async () => {
      setBannerError(null);
      setBannerSuccess("Speaker roles updated.");
      toast.success("Speaker roles updated");
      await refreshAll();
    },
    onError: (err) => {
      setBannerError(err);
    },
  });

  const analyzeMutation = useMutation({
    mutationFn: () => analyzeConversation(conversationId),
    onSuccess: async () => {
      setBannerError(null);
      setBannerSuccess("Conversation analysis complete.");
      toast.success("Conversation analysis complete");
      await refreshAll();
    },
    onError: (err) => {
      setBannerError(err);
    },
  });

  const handoffMutation = useMutation({
    mutationFn: () => flagConversationHandoff(conversationId, { reason: handoffReason.trim() }),
    onSuccess: async () => {
      setBannerError(null);
      setHandoffReason("");
      setBannerSuccess("Conversation flagged for human handoff.");
      toast.warning("Human handoff flagged");
      await refreshAll();
    },
    onError: (err) => {
      setBannerError(err);
    },
  });

  async function uploadChunkWithRetry(
    blob: Blob,
    idx: number,
    mimeHint: string | undefined,
    captureOrgId: string,
    captureConversationId: string,
  ) {
    const ext = extensionForAudioMime(blob.type || mimeHint);
    let delayMs = 600;
    for (let attempt = 0; attempt < 3; attempt += 1) {
      if (
        !mountedRef.current ||
        activeContextRef.current.orgId !== captureOrgId ||
        activeContextRef.current.conversationId !== captureConversationId
      ) {
        return;
      }
      try {
        await uploadConversationAudio({
          conversationId: captureConversationId,
          file: blob,
          filename: `chunk-${idx}${ext}`,
          language: detailQuery.data?.conversation.language,
          isChunk: true,
          chunkIndex: idx,
        });
        if (
          mountedRef.current &&
          activeContextRef.current.orgId === captureOrgId &&
          activeContextRef.current.conversationId === captureConversationId
        ) {
          setChunkStatus(`Uploaded chunk #${idx + 1}`);
        }
        return;
      } catch (err) {
        const retryable = !(err instanceof ApiError) || err.status === 0 || err.status >= 500;
        if (!retryable || attempt === 2) {
          if (
            mountedRef.current &&
            activeContextRef.current.orgId === captureOrgId &&
            activeContextRef.current.conversationId === captureConversationId
          ) {
            setBannerError(
              err instanceof ApiError ? err : `Chunk #${idx + 1} upload failed after retries.`,
            );
          }
          return;
        }
        await sleep(delayMs);
        delayMs *= 2;
      }
    }
  }

  async function handleStartRecording() {
    setBannerError(null);
    setMicPermissionHelp(null);
    setChunkStatus(null);

    if (!hasRequiredConsent) {
      setBannerError("Grant recording and transcription consent before starting capture.");
      return;
    }

    const startOrgId = orgId;
    const startConversationId = conversationId;
    const isStillActiveContext = () =>
      mountedRef.current &&
      activeContextRef.current.orgId === startOrgId &&
      activeContextRef.current.conversationId === startConversationId;

    try {
      await checkLiveCaptureGate(startConversationId);
    } catch (err) {
      if (isStillActiveContext()) {
        setBannerError(err instanceof ApiError ? err : "Consent gate blocked live recording.");
      }
      return;
    }

    if (!isStillActiveContext()) {
      return;
    }

    if (
      typeof navigator === "undefined" ||
      !navigator.mediaDevices?.getUserMedia ||
      typeof MediaRecorder === "undefined"
    ) {
      setMicPermissionHelp(
        "Browser microphone recording (MediaRecorder) is unavailable in this browser. Use the Audio File Upload section below as an alternative.",
      );
      return;
    }

    let stream: MediaStream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch (err) {
      if (!isStillActiveContext()) {
        return;
      }
      const name =
        err && typeof err === "object" && "name" in err ? String((err as { name?: unknown }).name) : "";
      if (name === "NotAllowedError" || name === "PermissionDeniedError") {
        setMicPermissionHelp(
          "Microphone permission was denied. Enable microphone access in your browser site settings and retry, or upload a recorded audio file below.",
        );
      } else {
        setMicPermissionHelp(
          "No accessible microphone was detected. Connect a microphone or upload an audio file below.",
        );
      }
      return;
    }

    if (!isStillActiveContext()) {
      stream.getTracks().forEach((t) => t.stop());
      return;
    }

    mediaStreamRef.current = stream;
    chunkCounterRef.current = 0;
    chunkQueueRef.current = Promise.resolve();
    isRecordingRef.current = true;

    const preferredMime = MediaRecorder.isTypeSupported?.("audio/webm;codecs=opus")
      ? "audio/webm;codecs=opus"
      : MediaRecorder.isTypeSupported?.("audio/webm")
        ? "audio/webm"
        : MediaRecorder.isTypeSupported?.("audio/mp4")
          ? "audio/mp4"
          : undefined;

    const startRecorderSegment = () => {
      const recorder = preferredMime
        ? new MediaRecorder(stream, { mimeType: preferredMime })
        : new MediaRecorder(stream);

      recorder.ondataavailable = (evt: BlobEvent) => {
        if (!evt.data || evt.data.size === 0 || !isStillActiveContext()) return;
        const idx = chunkCounterRef.current;
        chunkCounterRef.current += 1;
        chunkQueueRef.current = chunkQueueRef.current.then(() =>
          uploadChunkWithRetry(evt.data, idx, preferredMime, startOrgId, startConversationId),
        );
      };

      recorder.onerror = () => {
        stopActiveCapture();
        if (isStillActiveContext()) {
          setIsRecording(false);
          setBannerError(
            "Browser audio recording encountered an error; use Audio File Upload below.",
          );
        }
      };

      recorder.onstop = () => {
        // Only tear down the shared MediaStream and refresh when the user stops recording,
        // NOT during periodic self-contained segment rotations.
        if (isRecordingRef.current && mediaRecorderRef.current !== recorder) {
          return;
        }
        stream.getTracks().forEach((t) => t.stop());
        if (mediaStreamRef.current === stream) {
          mediaStreamRef.current = null;
        }
        if (timerRef.current) {
          clearInterval(timerRef.current);
          timerRef.current = null;
        }
        if (rotationTimerRef.current) {
          clearInterval(rotationTimerRef.current);
          rotationTimerRef.current = null;
        }
        void chunkQueueRef.current.then(() => {
          if (isStillActiveContext()) {
            return refreshAll();
          }
          return undefined;
        });
      };

      mediaRecorderRef.current = recorder;
      // Start without timeslice and rotate fresh MediaRecorder segments every 4s so every
      // uploaded chunk carries a complete container header (WebM EBML / MP4 ftyp) for validation.
      recorder.start();
    };

    setRecordingSeconds(0);
    setIsRecording(true);
    timerRef.current = setInterval(() => {
      if (isStillActiveContext()) {
        setRecordingSeconds((prev) => prev + 1);
      }
    }, 1000);
    startRecorderSegment();
    rotationTimerRef.current = setInterval(() => {
      if (!isRecordingRef.current || !isStillActiveContext()) {
        return;
      }
      const previous = mediaRecorderRef.current;
      startRecorderSegment();
      if (previous && previous.state !== "inactive") {
        previous.stop();
      }
    }, LIVE_CHUNK_ROTATION_MS);
  }

  function handleStopRecording() {
    isRecordingRef.current = false;
    setIsRecording(false);
    if (rotationTimerRef.current) {
      clearInterval(rotationTimerRef.current);
      rotationTimerRef.current = null;
    }
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (mediaRecorderRef.current && mediaRecorderRef.current.state !== "inactive") {
      mediaRecorderRef.current.stop();
    } else {
      mediaStreamRef.current?.getTracks().forEach((t) => t.stop());
      mediaStreamRef.current = null;
    }
  }

  function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0] ?? null;
    if (!file) {
      setPickedAudio(null);
      setAudioValidationErr(null);
      return;
    }
    const err = validateClientAudioFile(
      file,
      sttHealthQuery.data?.max_audio_bytes ?? MAX_AUDIO_BYTES,
      sttHealthQuery.data?.backend === "http_whisper"
        ? sttHealthQuery.data.max_cloud_audio_bytes
        : null,
    );
    setAudioValidationErr(err);
    setPickedAudio(err ? null : file);
  }

  function handleUploadSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!pickedAudio || audioValidationErr) return;
    uploadAudioMutation.mutate(pickedAudio);
  }

  if (detailQuery.isLoading) {
    return <LoadingState label="Loading conversation..." />;
  }

  if (detailQuery.isError || !detailQuery.data) {
    return (
      <div className="space-y-4">
        <Link
          to="/conversations"
          className="inline-flex items-center gap-1.5 text-sm font-medium text-[#6d28d9] hover:underline"
        >
          <ArrowLeft className="h-4 w-4" /> Back to Conversations
        </Link>
        <Alert
          variant="error"
          title={
            detailQuery.error instanceof ApiError
              ? detailQuery.error.detail
              : "Conversation could not be loaded."
          }
        />
      </div>
    );
  }

  const { conversation, segments, analysis } = detailQuery.data;
  const participants = speakersQuery.data?.participants ?? [];
  const speakerLabels = Array.from(
    new Set([
      ...participants.map((p) => p.speaker_label),
      ...segments.map((s) => s.speaker_label),
    ]),
  );

  function getRoleForLabel(label: string): SpeakerRole {
    if (roleDrafts[label]) return roleDrafts[label];
    const part = participants.find((p) => p.speaker_label === label);
    if (part) return part.role;
    const seg = segments.find((s) => s.speaker_label === label);
    return seg?.speaker_role ?? "unknown";
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="min-w-0">
          <Link
            to="/conversations"
            className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#6d28d9] hover:text-[#5b21b6] hover:underline"
          >
            <ArrowLeft className="h-3.5 w-3.5" /> Back to Conversations
          </Link>
          <h1 className="mt-1.5 text-2xl font-bold tracking-tight text-[#1c1726]">
            {conversation.title}
          </h1>
          <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-[#554c66]">
            <Badge tone="plum">{conversation.channel}</Badge>
            <Badge tone="teal">{conversation.status}</Badge>
            {conversation.handoff_required ? <Badge tone="coral">Handoff Flagged</Badge> : null}
            <span className="rounded-full bg-[#f3efe8] px-2.5 py-0.5 font-medium text-[#3c344a]">
              Language: {conversation.language}
            </span>
          </div>
          {conversation.handoff_required && conversation.handoff_reason ? (
            <p className="mt-2 rounded-xl border border-[#fbc6be] bg-[#fff0ed] px-3 py-1.5 text-xs font-medium text-[#9f2b1c]">
              Handoff reason: {conversation.handoff_reason}
            </p>
          ) : null}
        </div>
        {canWrite ? (
          <Button
            onClick={() => analyzeMutation.mutate()}
            isLoading={analyzeMutation.isPending}
            disabled={segments.length === 0}
          >
            <Sparkles className="h-4 w-4" />
            Run Analysis
          </Button>
        ) : null}
      </div>

      {bannerError ? <Alert error={bannerError} /> : null}
      {bannerSuccess ? <Alert variant="success" title={bannerSuccess} /> : null}
      {sttHealthQuery.data?.is_stub ? (
        <Alert variant="info" title="Speech-to-Text Stub Mode Active">
          {sttHealthQuery.data.detail}
        </Alert>
      ) : sttHealthQuery.data && !sttHealthQuery.data.ready ? (
        <Alert variant="warning" title="Speech-to-Text Unavailable">
          {sttHealthQuery.data.detail}
        </Alert>
      ) : null}

      {sttHealthQuery.data && sttHealthQuery.data.ffmpeg_available === false ? (
        <Alert variant="warning" title="WAV Upload Recommended (FFmpeg unavailable)">
          This runtime does not have FFmpeg installed; compressed formats (MP3, M4A, WebM) may fail normalization, while uncompressed 16 kHz mono WAV works directly.
        </Alert>
      ) : null}

      {/* Mandatory Consent Gate Banner */}
      <section
        aria-label="Consent Gate"
        className={`rounded-2xl border p-5 shadow-2xs ${
          hasRequiredConsent
            ? "border-[#a7e9d7] bg-[#e9fbf6]/75"
            : "border-[#f7dca2] bg-[#fef6e4]"
        }`}
      >
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="space-y-1">
            <div className="flex items-center gap-2.5">
              <span
                className={`flex h-8 w-8 items-center justify-center rounded-xl ${
                  hasRequiredConsent
                    ? "bg-[#0f766e] text-white"
                    : "bg-[#d97706] text-white"
                }`}
                aria-hidden="true"
              >
                <ShieldCheck className="h-4 w-4" />
              </span>
              <h2 className="text-base font-bold text-[#1c1726]">
                {hasRequiredConsent
                  ? "Recording & Transcription Consent Active"
                  : "Consent Required Before Capture or Upload"}
              </h2>
            </div>
            <p className="text-sm leading-relaxed text-[#3c344a]">
              Recording and audio upload remain blocked until explicit recording and transcription
              consent are granted.
            </p>
            <div className="flex flex-wrap gap-2 pt-1">
              <Badge tone={effectiveConsent.recording ? "teal" : "warning"}>
                recording: {effectiveConsent.recording ? "granted" : "missing"}
              </Badge>
              <Badge tone={effectiveConsent.transcription ? "teal" : "warning"}>
                transcription: {effectiveConsent.transcription ? "granted" : "missing"}
              </Badge>
            </div>
          </div>

          {canWrite ? (
            <div className="flex flex-wrap items-center gap-2">
              <select
                id="conv-lawful-basis"
                name="lawfulBasis"
                aria-label="Lawful basis"
                value={lawfulBasis}
                onChange={(e) => setLawfulBasis(e.target.value as LawfulBasis)}
                className="rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3 py-2 text-xs font-medium text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
              >
                <option value="customer_affirmative">Customer Affirmative</option>
                <option value="contractual_notice">Contractual Notice</option>
                <option value="uploader_attestation">Uploader Attestation</option>
              </select>
              {!hasRequiredConsent ? (
                <Button
                  variant="teal"
                  onClick={() => grantConsentMutation.mutate()}
                  isLoading={grantConsentMutation.isPending}
                >
                  <CheckCircle2 className="h-4 w-4" />
                  Grant Consent
                </Button>
              ) : (
                <>
                  <Button
                    variant="secondary"
                    onClick={() => withdrawConsentMutation.mutate(false)}
                    isLoading={withdrawConsentMutation.isPending}
                  >
                    Withdraw Consent
                  </Button>
                  {canDelete ? (
                    <Button
                      variant="danger"
                      onClick={() => setConfirmWithdrawDelete(true)}
                      isLoading={withdrawConsentMutation.isPending}
                    >
                      Withdraw &amp; Delete Data
                    </Button>
                  ) : null}
                </>
              )}
            </div>
          ) : null}
        </div>
      </section>

      {/* Live Browser Capture & Audio Upload */}
      <div className="grid gap-6 lg:grid-cols-2">
        <section className="rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-5 shadow-2xs">
          <h2 className="text-base font-bold text-[#1c1726]">Live Browser Capture</h2>
          <p className="mt-1 text-sm text-[#554c66]">
            Streams consented microphone chunks via MediaRecorder with automatic retry.
          </p>

          {micPermissionHelp ? (
            <div className="mt-3">
              <Alert variant="warning" title={micPermissionHelp} />
            </div>
          ) : null}

          <div className="mt-4 flex flex-wrap items-center gap-3">
            {!isRecording ? (
              <Button
                onClick={() => void handleStartRecording()}
                disabled={!canWrite || !hasRequiredConsent}
              >
                <Mic className="h-4 w-4" />
                Start Recording
              </Button>
            ) : (
              <Button variant="danger" onClick={handleStopRecording}>
                <MicOff className="h-4 w-4" />
                Stop Recording ({recordingSeconds}s)
              </Button>
            )}
            {chunkStatus ? <span className="text-xs font-medium text-[#554c66]">{chunkStatus}</span> : null}
          </div>
        </section>

        <section className="rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-5 shadow-2xs">
          <h2 className="text-base font-bold text-[#1c1726]">Audio File Upload</h2>
          <p className="mt-1 text-sm text-[#554c66]">
            Upload WAV, MP3, M4A, or WebM recordings (validated by server magic bytes &amp; consent).
            {sttHealthQuery.data?.backend === "http_whisper" && sttHealthQuery.data.max_cloud_audio_bytes
              ? ` Cloud Whisper accepts up to ${Math.round(sttHealthQuery.data.max_cloud_audio_bytes / (1024 * 1024))} MB normalized WAV per clip (~13 min).`
              : ""}
          </p>
          <form onSubmit={handleUploadSubmit} className="mt-4 space-y-3">
            <input
              id="conv-audio-file"
              name="audioFile"
              ref={fileInputRef}
              type="file"
              aria-label="Audio file"
              accept=".wav,.mp3,.m4a,.webm,audio/*"
              onChange={handleFileChange}
              disabled={!canWrite || !hasRequiredConsent}
              className="block w-full text-sm text-[#3c344a] file:mr-4 file:rounded-xl file:border-0 file:bg-[#f4efff] file:px-3.5 file:py-2 file:text-xs file:font-semibold file:text-[#5b21b6] hover:file:bg-[#e7dcff]"
            />
            {audioValidationErr ? <Alert variant="error" title={audioValidationErr} /> : null}
            {activeJobState ? (
              <div className="text-xs text-[#554c66]">
                Transcription Job Status: <Badge tone="brand">{activeJobState}</Badge>
              </div>
            ) : null}
            {activeJobError ? <Alert variant="error" title={activeJobError} /> : null}
            <Button
              type="submit"
              disabled={
                !canWrite ||
                !hasRequiredConsent ||
                !pickedAudio ||
                Boolean(audioValidationErr) ||
                activeJobState === "queued" ||
                activeJobState === "running"
              }
              isLoading={uploadAudioMutation.isPending}
            >
              <UploadCloud className="h-4 w-4" />
              Upload Audio
            </Button>
          </form>
        </section>
      </div>

      {/* Transcript, Sales Copilot & Side Tools */}
      <div className="grid gap-6 lg:grid-cols-3">
        <div className="min-w-0 space-y-6 lg:col-span-2">
          <section className="rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-5 shadow-2xs sm:p-6">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-base font-bold text-[#1c1726]">Transcript</h2>
              {segments.length > 0 ? <Badge tone="neutral">{segments.length} segments</Badge> : null}
            </div>
            {segments.length === 0 ? (
              <div className="mt-4">
                <EmptyState
                  headingLevel="h3"
                  title="No transcript segments yet"
                  description="Grant consent and record live audio or upload an audio file to generate a transcript."
                />
              </div>
            ) : (
              <ol className="mt-4 space-y-3">
                {segments.map((seg) => (
                  <li
                    key={seg.id}
                    className={`rounded-xl border p-3.5 ${
                      seg.speaker_role === "customer"
                        ? "border-[#b4ebd9] bg-[#e9fbf6]/55"
                        : "border-[#e5ded1] bg-[#faf8f5]"
                    }`}
                  >
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-[#716784]">
                      <div className="flex items-center gap-2">
                        <span className="font-bold text-[#1c1726]">{seg.speaker_label}</span>
                        <Badge tone={seg.speaker_role === "customer" ? "teal" : "plum"}>
                          {seg.speaker_role}
                        </Badge>
                      </div>
                      <span className="font-mono text-[11px] tabular-nums">
                        {(seg.start_ms / 1000).toFixed(1)}s – {(seg.end_ms / 1000).toFixed(1)}s
                      </span>
                    </div>
                    {/* Plain React text node prevents XSS (F-04) */}
                    <p className="mt-1.5 text-sm leading-relaxed whitespace-pre-wrap text-[#1c1726]">
                      {seg.text}
                    </p>
                  </li>
                ))}
              </ol>
            )}
          </section>

          <SalesCopilotPanel
            conversationId={conversation.id}
            customerId={conversation.customer_id}
            hasContext={segments.length > 0 || Boolean(analysis)}
          />
        </div>

        <div className="min-w-0 space-y-6">
          <section className="rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-5 shadow-2xs">
            <h2 className="text-base font-bold text-[#1c1726]">Speaker Role Correction</h2>
            <p className="mt-1 text-xs leading-relaxed text-[#554c66]">
              Confirm or reassign detected speakers between salesperson and customer.
            </p>
            {speakerLabels.length === 0 ? (
              <p className="mt-3 text-sm text-[#716784]">No speakers detected yet.</p>
            ) : (
              <div className="mt-3 space-y-3">
                {speakerLabels.map((label) => (
                  <div key={label} className="flex items-center justify-between gap-2">
                    <span className="text-sm font-semibold text-[#1c1726]">{label}</span>
                    <select
                      id={`speaker-role-${label.toLowerCase().replace(/[^a-z0-9_-]+/g, "-")}`}
                      name={`speakerRole-${label.toLowerCase().replace(/[^a-z0-9_-]+/g, "-")}`}
                      aria-label={`Role for ${label}`}
                      value={getRoleForLabel(label)}
                      disabled={!canWrite}
                      onChange={(e) =>
                        setRoleDrafts((prev) => ({
                          ...prev,
                          [label]: e.target.value as SpeakerRole,
                        }))
                      }
                      className="rounded-xl border border-[#d4cab9] bg-[#fffdf9] px-3 py-1.5 text-xs font-medium text-[#1c1726] focus:border-[#6d28d9] focus:outline-2 focus:outline-offset-0 focus:outline-[#6d28d9]"
                    >
                      <option value="salesperson">Salesperson</option>
                      <option value="customer">Customer</option>
                      <option value="unknown">Unknown</option>
                    </select>
                  </div>
                ))}
                {canWrite ? (
                  <Button
                    isLoading={updateSpeakersMutation.isPending}
                    onClick={() =>
                      updateSpeakersMutation.mutate(
                        speakerLabels.map((label) => ({
                          speaker_label: label,
                          role: getRoleForLabel(label),
                        })),
                      )
                    }
                    className="w-full"
                  >
                    Save Speaker Roles
                  </Button>
                ) : null}
              </div>
            )}
          </section>

          <section className="rounded-2xl border border-[#d9c7ff] bg-[#fffdf9] p-5 shadow-2xs">
            <div className="flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-[#6d28d9]" />
              <h2 className="text-base font-bold text-[#1c1726]">Analysis</h2>
            </div>
            {analysis ? (
              <div className="mt-3 space-y-3 text-sm text-[#3c344a]">
                <div className="flex flex-wrap gap-2">
                  <Badge tone="plum">Intent: {analysis.intent}</Badge>
                  <Badge tone="teal">
                    Sentiment: {analysis.sentiment.label} ({analysis.sentiment.score.toFixed(2)})
                  </Badge>
                </div>
                <p className="text-sm leading-relaxed text-[#1c1726]">{analysis.summary}</p>
                {analysis.next_questions.length > 0 ? (
                  <div className="rounded-xl bg-[#faf8f5] p-3">
                    <p className="text-[11px] font-bold tracking-wider text-[#5b21b6] uppercase">
                      Next Questions
                    </p>
                    <ul className="mt-1.5 list-disc space-y-1 pl-4 text-xs text-[#3c344a]">
                      {analysis.next_questions.map((q, idx) => (
                        <li key={`${idx}-${q}`}>{q}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </div>
            ) : (
              <p className="mt-2 text-sm text-[#716784]">
                Run analysis after transcription to view intent, sentiment, and summary.
              </p>
            )}
          </section>

          {canWrite ? (
            <section className="rounded-2xl border border-[#fbc6be] bg-[#fffdf9] p-5 shadow-2xs">
              <h2 className="flex items-center gap-2 text-base font-bold text-[#1c1726]">
                <AlertTriangle className="h-4 w-4 text-[#dc4a38]" />
                Human Handoff
              </h2>
              <form
                className="mt-3 space-y-3"
                onSubmit={(e) => {
                  e.preventDefault();
                  if (handoffReason.trim().length >= 2) handoffMutation.mutate();
                }}
              >
                <Input
                  label="Escalation reason"
                  value={handoffReason}
                  onChange={(e) => setHandoffReason(e.target.value)}
                  placeholder="e.g. Customer requested custom enterprise quote"
                  maxLength={500}
                />
                <Button
                  type="submit"
                  variant="secondary"
                  isLoading={handoffMutation.isPending}
                  disabled={handoffReason.trim().length < 2}
                  className="w-full"
                >
                  Flag for Handoff
                </Button>
              </form>
            </section>
          ) : null}
        </div>
      </div>

      {confirmWithdrawDelete ? (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="withdraw-delete-title"
          className="fixed inset-0 z-50 flex items-center justify-center bg-[#181224]/60 p-4 backdrop-blur-xs"
        >
          <div className="max-h-[90vh] w-full max-w-md space-y-4 overflow-y-auto rounded-2xl border border-[#e5ded1] bg-[#fffdf9] p-6 shadow-2xl">
            <h2 id="withdraw-delete-title" className="text-lg font-bold text-[#1c1726]">
              Withdraw consent and delete derived data?
            </h2>
            <p className="text-sm leading-relaxed text-[#554c66]">
              This withdraws recording and transcription consent and permanently deletes uploaded
              audio, transcript segments, speaker mappings, and AI analysis while retaining the
              append-only consent record for compliance.
            </p>
            <div className="flex flex-wrap justify-end gap-2">
              <Button
                variant="secondary"
                disabled={withdrawConsentMutation.isPending}
                onClick={() => setConfirmWithdrawDelete(false)}
              >
                Cancel
              </Button>
              <Button
                variant="danger"
                isLoading={withdrawConsentMutation.isPending}
                onClick={() => withdrawConsentMutation.mutate(true)}
              >
                Confirm Withdraw &amp; Delete
              </Button>
            </div>
          </div>
        </div>
      ) : null}
    </div>
  );
}
