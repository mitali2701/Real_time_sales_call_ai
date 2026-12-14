import { useEffect, useState } from "react";
import { getReadyStatus } from "../../api/endpoints";
import type { ReadyStatusOut } from "../../api/types";

export interface DemoStatusBannerProps {
  demoMode?: boolean;
  initialStatus?: ReadyStatusOut | null;
  retryIntervalMs?: number;
}

const MAX_COLD_START_READY_RETRIES = 3;
const DEFAULT_READY_RETRY_MS = 6_000;

function describeAiMode(modelAdapter: string): string {
  switch (modelAdapter) {
    case "ollama_primary":
      return "AI mode: Primary local/tunneled model active";
    case "ollama_secondary":
      return "AI mode: Secondary fallback model active";
    case "openai_compatible_primary":
      return "AI mode: Cloud OpenAI-compatible model active";
    case "openai_compatible_secondary":
      return "AI mode: Cloud secondary fallback model active";
    case "deterministic_fallback":
      return "AI mode: Deterministic rule-based fallback active (Ollama offline)";
    case "not_configured":
      return "AI mode: Standby (database not yet connected)";
    default:
      return "AI mode: Checking readiness";
  }
}

export function DemoStatusBanner({
  demoMode = import.meta.env.VITE_DEMO_MODE === "true",
  initialStatus,
  retryIntervalMs = DEFAULT_READY_RETRY_MS,
}: DemoStatusBannerProps) {
  const [readyStatus, setReadyStatus] = useState<ReadyStatusOut | null>(initialStatus ?? null);

  useEffect(() => {
    if (initialStatus !== undefined) {
      return;
    }
    const controller = new AbortController();
    let timerId: ReturnType<typeof setTimeout> | null = null;
    let attempts = 0;

    async function probe(): Promise<void> {
      const result = await getReadyStatus(controller.signal);
      if (controller.signal.aborted) {
        return;
      }
      if (result !== null) {
        setReadyStatus(result);
        return;
      }
      if (demoMode && attempts < MAX_COLD_START_READY_RETRIES) {
        attempts += 1;
        timerId = setTimeout(() => {
          void probe();
        }, retryIntervalMs);
      }
    }

    void probe();
    return () => {
      controller.abort();
      if (timerId !== null) {
        clearTimeout(timerId);
      }
    };
  }, [demoMode, initialStatus, retryIntervalMs]);

  const effectiveStatus = initialStatus !== undefined ? initialStatus : readyStatus;

  const isFallbackOrDegraded =
    effectiveStatus !== null &&
    (effectiveStatus.model_adapter === "deterministic_fallback" ||
      effectiveStatus.model_adapter === "ollama_secondary" ||
      effectiveStatus.model_adapter === "openai_compatible_secondary" ||
      effectiveStatus.status !== "ready");

  if (!demoMode && !isFallbackOrDegraded) {
    return null;
  }

  const aiLabel = effectiveStatus
    ? describeAiMode(effectiveStatus.model_adapter)
    : "AI mode: Waking free-tier backend";

  const isHealthyPrimary =
    effectiveStatus !== null &&
    effectiveStatus.status === "ready" &&
    !isFallbackOrDegraded;

  const bannerClasses = isHealthyPrimary
    ? "border-b border-indigo-200 bg-indigo-50/90 px-4 py-2 text-xs text-indigo-950"
    : "border-b border-amber-200 bg-amber-50 px-4 py-2 text-xs text-amber-950";

  const pillClasses = isHealthyPrimary
    ? "rounded bg-indigo-100 px-2 py-0.5 font-mono text-[11px] text-indigo-900"
    : "rounded bg-amber-100 px-2 py-0.5 font-mono text-[11px] text-amber-900";

  return (
    <aside aria-label="Environment status notice" className={bannerClasses}>
      <div
        role="status"
        aria-live="polite"
        className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-2"
      >
        <div className="flex flex-wrap items-center gap-2">
          {demoMode ? (
            <span>
              <strong>Demo environment:</strong> Hosted on free-tier infrastructure that may sleep
              when idle (first request can take 30–50s to wake).
            </span>
          ) : null}
          <span>{aiLabel}.</span>
        </div>
        {effectiveStatus ? (
          <span className={pillClasses}>
            /ready: {effectiveStatus.status} · db: {effectiveStatus.database}
          </span>
        ) : null}
      </div>
    </aside>
  );
}
