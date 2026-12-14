import type { ReactNode } from "react";
import { ApiError } from "../../api/client";
import { formatFriendlyError, formatRetryAfterText } from "../../lib/aiErrors";

type AlertVariant = "error" | "success" | "info" | "warning";

const VARIANT_CLASSES: Record<AlertVariant, string> = {
  error: "border-red-200 bg-red-50 text-red-900",
  success: "border-emerald-200 bg-emerald-50 text-emerald-900",
  info: "border-indigo-200 bg-indigo-50 text-indigo-900",
  warning: "border-amber-200 bg-amber-50 text-amber-900",
};

interface AlertProps {
  variant?: AlertVariant;
  title?: string;
  children?: ReactNode;
  error?: unknown;
  onRetry?: () => void;
}

export function Alert({ variant = "info", title, children, error, onRetry }: AlertProps) {
  let resolvedVariant = variant;
  let resolvedTitle = title;
  let detailNode: ReactNode = children;
  let guidance: string | undefined;
  let requestId: string | undefined;
  let retryAfter: string | null | undefined;

  if (error) {
    resolvedVariant = "error";
    const friendly = formatFriendlyError(error);
    if (error instanceof ApiError) {
      resolvedTitle = resolvedTitle ?? friendly.title;
      detailNode = detailNode ?? friendly.detail;
      guidance = friendly.guidance;
      requestId = friendly.requestId;
      retryAfter = friendly.retryAfter;
    } else {
      resolvedTitle = resolvedTitle ?? friendly.title;
      detailNode = detailNode ?? friendly.detail;
      guidance = friendly.guidance;
    }
  }

  const formattedRetryAfter = formatRetryAfterText(retryAfter);

  return (
    <div
      role={resolvedVariant === "error" ? "alert" : "status"}
      className={`rounded-xl border px-4 py-3 text-sm shadow-2xs ${VARIANT_CLASSES[resolvedVariant]}`}
    >
      {resolvedTitle ? <p className="font-semibold">{resolvedTitle}</p> : null}
      {detailNode ? <div className="mt-0.5 leading-relaxed">{detailNode}</div> : null}
      {guidance ? <p className="mt-1 text-xs leading-relaxed opacity-90">{guidance}</p> : null}
      {formattedRetryAfter ? (
        <p className="mt-1 text-xs opacity-85">
          Please wait {formattedRetryAfter} before retrying.
        </p>
      ) : null}
      {requestId || onRetry ? (
        <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
          {requestId ? (
            <p className="font-mono text-xs opacity-75">Request ID: {requestId}</p>
          ) : (
            <span />
          )}
          {onRetry ? (
            <button
              type="button"
              onClick={onRetry}
              className="rounded-md border border-current/30 bg-white/70 px-2.5 py-1 text-xs font-semibold transition hover:bg-white"
            >
              Retry
            </button>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
