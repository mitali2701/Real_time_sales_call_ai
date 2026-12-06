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
}

export function Alert({ variant = "info", title, children, error }: AlertProps) {
  let resolvedVariant = variant;
  let resolvedTitle = title;
  let detailNode: ReactNode = children;
  let requestId: string | undefined;

  if (error) {
    resolvedVariant = "error";
    if (error instanceof ApiError) {
      resolvedTitle = resolvedTitle ?? error.title;
      detailNode = detailNode ?? error.detail;
      requestId = error.requestId;
    } else if (error instanceof Error) {
      resolvedTitle = resolvedTitle ?? "Something went wrong";
      detailNode = detailNode ?? error.message;
    }
  }

  return (
    <div
      role={resolvedVariant === "error" ? "alert" : "status"}
      className={`rounded-lg border px-4 py-3 text-sm ${VARIANT_CLASSES[resolvedVariant]}`}
    >
      {resolvedTitle ? <p className="font-semibold">{resolvedTitle}</p> : null}
      {detailNode ? <div className="mt-0.5 leading-relaxed">{detailNode}</div> : null}
      {requestId ? (
        <p className="mt-1.5 font-mono text-xs opacity-75">Request ID: {requestId}</p>
      ) : null}
    </div>
  );
}
