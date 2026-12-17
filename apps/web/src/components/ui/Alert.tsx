import { AlertTriangle, CheckCircle2, Info, XCircle } from "lucide-react";
import type { ReactNode } from "react";
import { ApiError } from "../../api/client";
import { formatFriendlyError, formatRetryAfterText } from "../../lib/aiErrors";

type AlertVariant = "error" | "success" | "info" | "warning";

const VARIANT_CLASSES: Record<AlertVariant, string> = {
  error: "border-[#f8c2ba] bg-[#fff0ed] text-[#6d1f16]",
  success: "border-[#a7e9d7] bg-[#e9fbf6] text-[#0c4a42]",
  info: "border-[#d9c7ff] bg-[#f4efff] text-[#311766]",
  warning: "border-[#f7dca2] bg-[#fef6e4] text-[#663607]",
};

const VARIANT_ICONS: Record<AlertVariant, typeof Info> = {
  error: XCircle,
  success: CheckCircle2,
  info: Info,
  warning: AlertTriangle,
};

const ICON_COLOR: Record<AlertVariant, string> = {
  error: "text-[#dc4a38]",
  success: "text-[#0f766e]",
  info: "text-[#6d28d9]",
  warning: "text-[#d97706]",
};

interface AlertProps {
  variant?: AlertVariant;
  title?: string;
  children?: ReactNode;
  error?: unknown;
  onRetry?: () => void;
  retrying?: boolean;
}

export function Alert({
  variant = "info",
  title,
  children,
  error,
  onRetry,
  retrying = false,
}: AlertProps) {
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
  const Icon = VARIANT_ICONS[resolvedVariant];

  return (
    <div
      role={resolvedVariant === "error" ? "alert" : "status"}
      className={`rounded-2xl border px-4 py-3.5 text-sm shadow-2xs ${VARIANT_CLASSES[resolvedVariant]}`}
    >
      <div className="flex items-start gap-3">
        <Icon className={`mt-0.5 h-4 w-4 shrink-0 ${ICON_COLOR[resolvedVariant]}`} aria-hidden="true" />
        <div className="min-w-0 flex-1">
          {resolvedTitle ? <p className="font-semibold">{resolvedTitle}</p> : null}
          {detailNode ? <div className="mt-0.5 leading-relaxed">{detailNode}</div> : null}
          {guidance ? <p className="mt-1 text-xs leading-relaxed opacity-90">{guidance}</p> : null}
          {formattedRetryAfter ? (
            <p className="mt-1 text-xs font-medium opacity-90">
              Please wait {formattedRetryAfter} before retrying.
            </p>
          ) : null}
          {requestId || onRetry ? (
            <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
              {requestId ? (
                <p className="font-mono text-xs opacity-95">Request ID: {requestId}</p>
              ) : (
                <span />
              )}
              {onRetry ? (
                <button
                  type="button"
                  onClick={onRetry}
                  disabled={retrying}
                  aria-busy={retrying || undefined}
                  className="rounded-lg border border-current/25 bg-white/85 px-3 py-1 text-xs font-semibold shadow-2xs transition hover:bg-white disabled:cursor-not-allowed disabled:opacity-60"
                >
                  {retrying ? "Retrying..." : "Retry"}
                </button>
              ) : null}
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
