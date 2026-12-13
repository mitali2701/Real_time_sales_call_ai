import type { ReactNode } from "react";
import { ApiError } from "../../api/client";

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
  let requestId: string | undefined;
  let retryAfter: string | null | undefined;

  if (error) {
    resolvedVariant = "error";
    if (error instanceof ApiError) {
      resolvedTitle = resolvedTitle ?? error.title;
      detailNode = detailNode ?? error.detail;
      requestId = error.requestId;
      retryAfter = error.retryAfter;
    } else if (error instanceof Error) {
      resolvedTitle = resolvedTitle ?? "Something went wrong";
      detailNode = detailNode ?? error.message;
    } else if (typeof error === "string") {
      resolvedTitle = resolvedTitle ?? "Something went wrong";
      detailNode = detailNode ?? error;
    } else {
      resolvedTitle = resolvedTitle ?? "Something went wrong";
      detailNode = detailNode ?? String(error);
    }
  }

  return (
    <div
      role={resolvedVariant === "error" ? "alert" : "status"}
      className={`rounded-lg border px-4 py-3 text-sm ${VARIANT_CLASSES[resolvedVariant]}`}
    >
      {resolvedTitle ? <p className="font-semibold">{resolvedTitle}</p> : null}
      {detailNode ? <div className="mt-0.5 leading-relaxed">{detailNode}</div> : null}
      {retryAfter ? (
        <p className="mt-1 text-xs opacity-85">
          Please wait {/^\d+$/.test(retryAfter.trim()) ? `${retryAfter.trim()} seconds` : retryAfter} before retrying.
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
              className="rounded border border-current/30 bg-white/60 px-2.5 py-1 text-xs font-semibold hover:bg-white"
            >
              Retry
            </button>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
