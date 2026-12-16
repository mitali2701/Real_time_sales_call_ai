import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthContext, type AuthContextValue } from "../../features/auth/auth-context";
import { ConversationDetailPage } from "./ConversationDetailPage";
import { ConversationsPage } from "./ConversationsPage";

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function makeAuthContext(overrides: Partial<AuthContextValue> = {}): AuthContextValue {
  return {
    user: {
      user_id: "u-1",
      email: "rep@convora.ai",
      active_org_id: "org-1",
      role: "sales",
      csrf_token: "csrf-1",
      email_verified_at: "2026-01-01T00:00:00Z",
      expires_at: "2026-01-08T00:00:00Z",
      mfa_enabled: false,
      mfa_verified: false,
    },
    isLoading: false,
    isAuthenticated: true,
    login: vi.fn(),
    verifyMfa: vi.fn(),
    logout: vi.fn(),
    logoutAll: vi.fn(),
    switchOrganization: vi.fn(),
    refreshUser: vi.fn(),
    ...overrides,
  };
}

function renderWithProviders(ui: React.ReactElement, initialPath = "/conversations") {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <AuthContext.Provider value={makeAuthContext()}>
        <MemoryRouter initialEntries={[initialPath]}>{ui}</MemoryRouter>
      </AuthContext.Provider>
    </QueryClientProvider>,
  );
}

describe("Conversations API & UI (CNV-031)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders conversation list, filters, and supports creating a conversation", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";
      if (url.includes("/api/v1/conversations") && method === "GET") {
        return jsonResponse([
          {
            id: "conv-1",
            org_id: "org-1",
            customer_id: null,
            branch_id: null,
            owner_user_id: "u-1",
            channel: "live",
            title: "Acme Discovery",
            language: "en",
            duration_seconds: 42,
            status: "transcribed",
            handoff_required: false,
            handoff_reason: "",
            started_at: "2026-12-11T10:00:00Z",
            expires_at: null,
            created_at: "2026-12-11T10:00:00Z",
            updated_at: "2026-12-11T10:01:00Z",
          },
        ]);
      }
      if (url.endsWith("/api/v1/conversations") && method === "POST") {
        return jsonResponse(
          {
            id: "conv-2",
            org_id: "org-1",
            customer_id: null,
            branch_id: null,
            owner_user_id: "u-1",
            channel: "live",
            title: "Beta Demo",
            language: "en",
            duration_seconds: null,
            status: "created",
            handoff_required: false,
            handoff_reason: "",
            started_at: "2026-12-11T10:05:00Z",
            expires_at: null,
            created_at: "2026-12-11T10:05:00Z",
            updated_at: "2026-12-11T10:05:00Z",
          },
          201,
        );
      }
      return jsonResponse({}, 404);
    });

    renderWithProviders(
      <Routes>
        <Route path="/conversations" element={<ConversationsPage />} />
        <Route path="/conversations/:conversationId" element={<div>Detail View</div>} />
      </Routes>,
    );

    expect(await screen.findByText("Acme Discovery")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /New Conversation/i }));
    await user.type(screen.getByLabelText(/Conversation Title/i), "Beta Demo");
    await user.click(screen.getByRole("button", { name: /Create & Open/i }));
    expect(await screen.findByText("Detail View")).toBeInTheDocument();
  });

  it("enforces consent gate, shows mic-denied fallback (F-06), polls jobs, renders XSS-safe transcript (F-04), and updates speaker roles (AC-10)", async () => {
    const user = userEvent.setup();
    let consentGranted = false;
    let jobPollCount = 0;
    let speakerPatched: unknown = null;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/v1/conversations/conv-1/consent") && method === "GET") {
        return jsonResponse({
          conversation_id: "conv-1",
          effective: consentGranted ? { recording: true, transcription: true } : {},
          history: [],
        });
      }
      if (url.endsWith("/api/v1/conversations/conv-1/consent") && method === "POST") {
        consentGranted = true;
        return jsonResponse(
          {
            id: "con-1",
            org_id: "org-1",
            conversation_id: "conv-1",
            customer_id: null,
            consent_type: "recording",
            granted: true,
            notice_version: "v1",
            notice_text: "Notice",
            lawful_basis: "customer_affirmative",
            captured_by: "u-1",
            captured_at: "2026-12-11T10:00:00Z",
            withdrawn_at: null,
            derived_data_deleted: false,
          },
          201,
        );
      }
      if (url.endsWith("/api/v1/conversations/conv-1/live-gate") && method === "POST") {
        return jsonResponse({
          conversation_id: "conv-1",
          allowed: true,
          effective: { recording: true, transcription: true },
        });
      }
      if (url.endsWith("/api/v1/conversations/conv-1/audio") && method === "POST") {
        return jsonResponse(
          {
            conversation_id: "conv-1",
            job: {
              id: "job-1",
              org_id: "org-1",
              job_type: "audio_transcribe",
              resource_type: "conversation",
              resource_id: "conv-1",
              state: "queued",
              attempts: 0,
              max_attempts: 2,
              last_error: null,
              created_at: "2026-12-11T10:01:00Z",
              updated_at: "2026-12-11T10:01:00Z",
              finished_at: null,
            },
            segments: [],
          },
          202,
        );
      }
      if (url.endsWith("/api/v1/jobs/job-1") && method === "GET") {
        jobPollCount += 1;
        return jsonResponse({
          id: "job-1",
          org_id: "org-1",
          job_type: "audio_transcribe",
          resource_type: "conversation",
          resource_id: "conv-1",
          state: "succeeded",
          attempts: 1,
          max_attempts: 2,
          last_error: null,
          created_at: "2026-12-11T10:01:00Z",
          updated_at: "2026-12-11T10:01:02Z",
          finished_at: "2026-12-11T10:01:02Z",
        });
      }
      if (url.endsWith("/api/v1/conversations/conv-1/speakers") && method === "GET") {
        return jsonResponse({
          conversation_id: "conv-1",
          participants: [
            {
              id: "part-1",
              conversation_id: "conv-1",
              speaker_label: "SPEAKER_00",
              role: "salesperson",
              confidence: 0.9,
              is_user_confirmed: false,
              mapped_user_id: null,
              mapped_customer_id: null,
              updated_at: "2026-12-11T10:01:02Z",
            },
          ],
          customer_utterance_count: 0,
        });
      }
      if (url.endsWith("/api/v1/conversations/conv-1/speakers") && method === "PATCH") {
        speakerPatched = JSON.parse(String(init?.body ?? "{}"));
        return jsonResponse({
          conversation_id: "conv-1",
          participants: [],
          customer_utterance_count: 1,
        });
      }
      if (url.endsWith("/api/v1/conversations/conv-1") && method === "GET") {
        return jsonResponse({
          conversation: {
            id: "conv-1",
            org_id: "org-1",
            customer_id: null,
            branch_id: null,
            owner_user_id: "u-1",
            channel: "live",
            title: "Call With XSS Payload",
            language: "en",
            duration_seconds: 10,
            status: "transcribed",
            handoff_required: false,
            handoff_reason: "",
            started_at: "2026-12-11T10:00:00Z",
            expires_at: null,
            created_at: "2026-12-11T10:00:00Z",
            updated_at: "2026-12-11T10:01:02Z",
          },
          segments: [
            {
              id: "seg-1",
              conversation_id: "conv-1",
              segment_index: 0,
              speaker_label: "SPEAKER_00",
              speaker_role: "salesperson",
              start_ms: 0,
              end_ms: 2500,
              text: '<img src=x onerror="alert(1)"> Hello buyer',
              confidence: 0.95,
              words: [],
              created_at: "2026-12-11T10:01:02Z",
            },
          ],
          analysis: null,
        });
      }
      return jsonResponse({}, 404);
    });

    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true,
      value: {
        getUserMedia: vi.fn().mockRejectedValue(new DOMException("Denied", "NotAllowedError")),
      },
    });
    vi.stubGlobal(
      "MediaRecorder",
      class {
        static isTypeSupported() {
          return true;
        }
      },
    );

    const { container } = renderWithProviders(
      <Routes>
        <Route path="/conversations/:conversationId" element={<ConversationDetailPage />} />
      </Routes>,
      "/conversations/conv-1",
    );

    expect(await screen.findByText("Call With XSS Payload")).toBeInTheDocument();

    // Consent gate blocks Start Recording until consent is granted
    const startBtn = screen.getByRole("button", { name: /Start Recording/i });
    expect(startBtn).toBeDisabled();

    // F-04: XSS payload rendered strictly as plain text, zero <img> elements
    expect(screen.getByText('<img src=x onerror="alert(1)"> Hello buyer')).toBeInTheDocument();
    expect(container.querySelectorAll("img").length).toBe(0);

    // Grant consent -> unlocks recording & upload
    await user.click(screen.getByRole("button", { name: /Grant Consent/i }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Start Recording/i })).toBeEnabled();
    });

    // F-06: Mic permission denied shows help text + upload alternative
    await user.click(screen.getByRole("button", { name: /Start Recording/i }));
    expect(
      await screen.findByText(/Microphone permission was denied/i),
    ).toBeInTheDocument();

    // Audio upload + job polling to terminal state
    const fileInput = screen.getByLabelText(/Audio file/i);
    const wavFile = new File([new Uint8Array([82, 73, 70, 70, 0, 0, 0, 0, 87, 65, 86, 69])], "call.wav", {
      type: "audio/wav",
    });
    await user.upload(fileInput, wavFile);
    await user.click(screen.getByRole("button", { name: /Upload Audio/i }));
    await waitFor(() => {
      expect(jobPollCount).toBeGreaterThanOrEqual(1);
    });

    // AC-10: Speaker role correction
    await user.selectOptions(screen.getByLabelText(/Role for SPEAKER_00/i), "customer");
    await user.click(screen.getByRole("button", { name: /Save Speaker Roles/i }));
    await waitFor(() => {
      expect(speakerPatched).toEqual({
        speakers: [{ speaker_label: "SPEAKER_00", role: "customer" }],
      });
    });
  });

  it("streams MediaRecorder chunks with retry on transient 500, supports handoff, and enforces read-only analyst UI", async () => {
    const user = userEvent.setup();
    const uploadedChunks: Array<{ isChunk: string | null; chunkIndex: string | null }> = [];
    let chunk0Attempts = 0;
    let handoffBody: unknown = null;

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/v1/conversations/conv-2/consent") && method === "GET") {
        return jsonResponse({
          conversation_id: "conv-2",
          effective: { recording: true, transcription: true },
          history: [],
        });
      }
      if (url.endsWith("/api/v1/conversations/conv-2/live-gate") && method === "POST") {
        return jsonResponse({
          conversation_id: "conv-2",
          allowed: true,
          effective: { recording: true, transcription: true },
        });
      }
      if (url.endsWith("/api/v1/conversations/conv-2/audio") && method === "POST") {
        const fd = init?.body as FormData;
        const idx = String(fd.get("chunk_index"));
        if (idx === "0" && chunk0Attempts === 0) {
          chunk0Attempts += 1;
          return jsonResponse({ detail: "Transient error" }, 500);
        }
        uploadedChunks.push({
          isChunk: String(fd.get("is_chunk")),
          chunkIndex: idx,
        });
        return jsonResponse(
          {
            conversation_id: "conv-2",
            job: {
              id: `job-${idx}`,
              org_id: "org-1",
              job_type: "audio_transcribe",
              resource_type: "conversation",
              resource_id: "conv-2",
              state: "succeeded",
              attempts: 1,
              max_attempts: 2,
              last_error: null,
              created_at: "2026-12-11T10:01:00Z",
              updated_at: "2026-12-11T10:01:00Z",
              finished_at: "2026-12-11T10:01:00Z",
            },
            segments: [],
          },
          202,
        );
      }
      if (url.endsWith("/api/v1/conversations/conv-2/speakers") && method === "GET") {
        return jsonResponse({
          conversation_id: "conv-2",
          participants: [],
          customer_utterance_count: 0,
        });
      }
      if (url.endsWith("/api/v1/conversations/conv-2/handoff") && method === "POST") {
        handoffBody = JSON.parse(String(init?.body ?? "{}"));
        return jsonResponse({
          id: "conv-2",
          org_id: "org-1",
          customer_id: null,
          branch_id: null,
          owner_user_id: "u-1",
          channel: "live",
          title: "Live Call",
          language: "en",
          duration_seconds: 8,
          status: "transcribed",
          handoff_required: true,
          handoff_reason: "Needs manager pricing approval",
          started_at: "2026-12-11T10:00:00Z",
          expires_at: null,
          created_at: "2026-12-11T10:00:00Z",
          updated_at: "2026-12-11T10:02:00Z",
        });
      }
      if (url.endsWith("/api/v1/conversations/conv-2") && method === "GET") {
        return jsonResponse({
          conversation: {
            id: "conv-2",
            org_id: "org-1",
            customer_id: null,
            branch_id: null,
            owner_user_id: "u-1",
            channel: "live",
            title: "Live Call",
            language: "en",
            duration_seconds: 8,
            status: "transcribed",
            handoff_required: false,
            handoff_reason: "",
            started_at: "2026-12-11T10:00:00Z",
            expires_at: null,
            created_at: "2026-12-11T10:00:00Z",
            updated_at: "2026-12-11T10:01:00Z",
          },
          segments: [],
          analysis: null,
        });
      }
      return jsonResponse({}, 404);
    });

    const stopTrack = vi.fn();
    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true,
      value: {
        getUserMedia: vi.fn().mockResolvedValue({
          getTracks: () => [{ stop: stopTrack }],
        }),
      },
    });

    let recorderInstance: {
      state: string;
      ondataavailable: ((evt: { data: Blob }) => void) | null;
      onstop: (() => void) | null;
      start: (timeslice?: number) => void;
      stop: () => void;
    } | null = null;

    vi.stubGlobal(
      "MediaRecorder",
      class {
        static isTypeSupported() {
          return true;
        }
        state = "inactive";
        ondataavailable: ((evt: { data: Blob }) => void) | null = null;
        onstop: (() => void) | null = null;
        constructor() {
          // eslint-disable-next-line @typescript-eslint/no-this-alias
          recorderInstance = this;
        }
        start() {
          this.state = "recording";
          this.ondataavailable?.({ data: new Blob(["chunk0"], { type: "audio/webm" }) });
          this.ondataavailable?.({ data: new Blob(["chunk1"], { type: "audio/webm" }) });
        }
        stop() {
          this.state = "inactive";
          this.onstop?.();
        }
      },
    );

    const firstRender = renderWithProviders(
      <Routes>
        <Route path="/conversations/:conversationId" element={<ConversationDetailPage />} />
      </Routes>,
      "/conversations/conv-2",
    );

    expect(await screen.findByText("Live Call")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Start Recording/i }));
    await waitFor(() => {
      expect(uploadedChunks).toEqual([
        { isChunk: "true", chunkIndex: "0" },
        { isChunk: "true", chunkIndex: "1" },
      ]);
    });
    expect(recorderInstance).not.toBeNull();
    await user.click(screen.getByRole("button", { name: /Stop Recording/i }));
    expect(stopTrack).toHaveBeenCalled();

    // Flag for human handoff
    await user.type(screen.getByLabelText(/Escalation reason/i), "Needs manager pricing approval");
    await user.click(screen.getByRole("button", { name: /Flag for Handoff/i }));
    await waitFor(() => {
      expect(handoffBody).toEqual({ reason: "Needs manager pricing approval" });
    });

    // Read-only analyst hides mutating controls
    firstRender.unmount();
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <AuthContext.Provider
          value={makeAuthContext({
            user: {
              ...makeAuthContext().user!,
              role: "analyst",
            },
          })}
        >
          <MemoryRouter initialEntries={["/conversations/conv-2"]}>
            <Routes>
              <Route path="/conversations/:conversationId" element={<ConversationDetailPage />} />
            </Routes>
          </MemoryRouter>
        </AuthContext.Provider>
      </QueryClientProvider>,
    );
    expect(await screen.findByText("Live Call")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Flag for Handoff/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Run Analysis/i })).not.toBeInTheDocument();
  });

  it("surfaces honest error and never false success when cloud Whisper upload fails or exceeds 25 MB", async () => {
    const user = userEvent.setup();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = init?.method ?? "GET";
      if (url.endsWith("/api/v1/conversations/conv-cloud") && method === "GET") {
        return jsonResponse({
          conversation: {
            id: "conv-cloud",
            org_id: "org-1",
            customer_id: null,
            branch_id: null,
            owner_user_id: "u-1",
            channel: "upload",
            title: "Cloud Limit Call",
            language: "en",
            duration_seconds: null,
            status: "created",
            handoff_required: false,
            handoff_reason: "",
            started_at: "2026-12-16T10:00:00Z",
            expires_at: null,
            created_at: "2026-12-16T10:00:00Z",
            updated_at: "2026-12-16T10:00:00Z",
          },
          segments: [],
          analysis: null,
        });
      }
      if (url.endsWith("/consent")) {
        return jsonResponse({
          conversation_id: "conv-cloud",
          effective: { recording: true, transcription: true },
          history: [],
        });
      }
      if (url.endsWith("/speakers")) {
        return jsonResponse({ conversation_id: "conv-cloud", participants: [] });
      }
      if (url.endsWith("/api/v1/speech/health")) {
        return jsonResponse({
          backend: "http_whisper",
          is_stub: false,
          ready: true,
          model: "whisper-large-v3-turbo",
          max_audio_bytes: 52428800,
          max_audio_minutes: 45,
          ffmpeg_available: true,
          max_cloud_audio_bytes: 26214400,
          detail: "Configured for OpenAI-compatible HTTPS Whisper transcription.",
        });
      }
      if (url.endsWith("/audio") && method === "POST") {
        return jsonResponse(
          {
            conversation_id: "conv-cloud",
            job: {
              id: "job-fail-25mb",
              org_id: "org-1",
              job_type: "speech.transcribe",
              resource_type: "conversation",
              resource_id: "conv-cloud",
              state: "failed",
              attempts: 1,
              max_attempts: 2,
              last_error:
                "Normalized audio exceeds 25 MB cloud Whisper upload limit; upload a shorter clip or split into chunks.",
              created_at: "2026-12-16T10:01:00Z",
              updated_at: "2026-12-16T10:01:01Z",
              finished_at: "2026-12-16T10:01:01Z",
            },
            segments: [],
          },
          202,
        );
      }
      return jsonResponse({}, 404);
    });

    renderWithProviders(
      <Routes>
        <Route path="/conversations/:conversationId" element={<ConversationDetailPage />} />
      </Routes>,
      "/conversations/conv-cloud",
    );

    expect(await screen.findByText(/Cloud Whisper accepts up to 25 MB normalized WAV/i)).toBeInTheDocument();

    const oversizedWav = new File(["tiny-header"], "oversized-call.wav", { type: "audio/wav" });
    Object.defineProperty(oversizedWav, "size", { value: 25 * 1024 * 1024 + 10 });
    const fileInput = screen.getByLabelText("Audio file");
    await user.upload(fileInput, oversizedWav);
    expect(
      await screen.findByText(/WAV file .*exceeds the 25 MB \(~13 min\) cloud Whisper upload limit/i),
    ).toBeInTheDocument();

    const mp3Clip = new File(["ID3demo"], "long-compressed.mp3", { type: "audio/mpeg" });
    await user.upload(fileInput, mp3Clip);
    await user.click(screen.getByRole("button", { name: /Upload Audio/i }));
    expect(
      (await screen.findAllByText(/Normalized audio exceeds 25 MB cloud Whisper upload limit/i)).length,
    ).toBeGreaterThan(0);
    expect(screen.queryByText(/Audio uploaded and processed/i)).not.toBeInTheDocument();
  });
});
