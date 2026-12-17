import { ApiError } from "../api/client";

export type FriendlyErrorCategory =
  | "rate_limit"
  | "quota_exceeded"
  | "timeout"
  | "email_unavailable"
  | "provider_unavailable"
  | "network"
  | "auth"
  | "generic";

export interface FriendlyErrorInfo {
  title: string;
  detail: string;
  guidance?: string;
  requestId?: string;
  retryAfter?: string | null;
  category: FriendlyErrorCategory;
}

export function formatRetryAfterText(retryAfter: string | null | undefined): string | null {
  if (!retryAfter) {
    return null;
  }
  const trimmed = retryAfter.trim();
  if (!trimmed) {
    return null;
  }
  return /^\d+$/.test(trimmed) ? `${trimmed} seconds` : trimmed;
}

export function isTransientTimeoutOrGatewayError(error: unknown): boolean {
  if (!(error instanceof ApiError)) {
    return false;
  }
  return error.status === 504 || error.status === 502 || error.status === 0;
}

export function formatFriendlyError(
  error: unknown,
  fallbackTitle = "Something went wrong",
): FriendlyErrorInfo {
  if (error instanceof ApiError) {
    const lowerType = (error.problemType ?? "").toLowerCase();
    const lowerTitle = (error.title ?? "").toLowerCase();
    const lowerDetail = (error.detail ?? "").toLowerCase();
    const combined = `${lowerType} ${lowerTitle} ${lowerDetail}`;

    if (error.status === 429) {
      const isQuota = combined.includes("quota");
      return {
        title: error.title || (isQuota ? "Daily AI quota exceeded" : "Rate limit reached"),
        detail:
          error.detail ||
          "Free-tier AI capacity reached for this moment. Please pause briefly and try once more.",
        guidance: isQuota
          ? "Your organization's daily AI request quota has been reached, or upstream free-tier limits are active. Manual CRM and knowledge workflows remain available."
          : "Upstream AI free-tier request limits are active. Avoid rapid repeated clicks and retry after the wait window.",
        requestId: error.requestId,
        retryAfter: error.retryAfter,
        category: isQuota ? "quota_exceeded" : "rate_limit",
      };
    }

    if (error.status === 504 || combined.includes("timeout") || combined.includes("timed out")) {
      const isGatewayTimeout = error.status === 504;
      return {
        title: error.title || "Request timed out",
        detail: error.detail || "The server or AI provider took too long to respond.",
        guidance: isGatewayTimeout
          ? "Free-tier backend hosting may be waking from sleep (30–50s) or upstream AI latency spiked. Retry once in a few seconds."
          : "The upstream AI model took too long to finish. Retry once in a few seconds.",
        requestId: error.requestId,
        retryAfter: error.retryAfter,
        category: "timeout",
      };
    }

    if (lowerType.includes("email-sandbox-restricted")) {
      return {
        title: error.title || "External email delivery unavailable",
        detail:
          error.detail ||
          "Automated outbound emails are limited to approved sandbox addresses during Free Public Beta.",
        guidance:
          "No email was sent because custom domain verification is pending on Resend free sandbox mode. Existing verified accounts work normally, or you can explore the interactive Demo without signing up.",
        requestId: error.requestId,
        retryAfter: error.retryAfter,
        category: "email_unavailable",
      };
    }

    if (
      lowerType.includes("email-delivery-failed") ||
      lowerType.includes("email") ||
      (error.status === 503 && combined.includes("email"))
    ) {
      return {
        title: error.title || "Email delivery unavailable",
        detail: error.detail || "Unable to dispatch the requested email right now.",
        guidance:
          "No email was sent. During Free Public Beta, automated email delivery uses Resend sandbox mode (approved test recipients only).",
        requestId: error.requestId,
        retryAfter: error.retryAfter,
        category: "email_unavailable",
      };
    }

    if (lowerType.includes("ai/provider-unavailable")) {
      return {
        title: error.title || "AI provider unavailable",
        detail:
          error.detail ||
          "All configured live AI providers are currently unavailable or quota-exhausted.",
        guidance:
          "No synthetic AI response was substituted. Wait briefly for free-tier quota or provider connectivity to recover, then retry once.",
        requestId: error.requestId,
        retryAfter: error.retryAfter,
        category: "provider_unavailable",
      };
    }

    if (error.status === 502 || error.status === 503) {
      return {
        title: error.title || "Service temporarily unavailable",
        detail: error.detail || "Backend or upstream AI service is temporarily unreachable.",
        guidance:
          "Wait a few seconds for free-tier infrastructure or upstream AI connectivity to recover, then retry once.",
        requestId: error.requestId,
        retryAfter: error.retryAfter,
        category: "provider_unavailable",
      };
    }

    if (error.status === 0) {
      return {
        title: error.title || "Network error",
        detail: error.detail || "Unable to reach the CONVORA AI API.",
        guidance:
          "Check your internet connection or wait 30–50 seconds if the free-tier backend is waking up.",
        requestId: error.requestId,
        retryAfter: error.retryAfter,
        category: "network",
      };
    }

    if (error.status === 401 || error.status === 403) {
      return {
        title: error.title || fallbackTitle,
        detail: error.detail || "You do not have permission for this action.",
        requestId: error.requestId,
        retryAfter: error.retryAfter,
        category: "auth",
      };
    }

    return {
      title: error.title || fallbackTitle,
      detail: error.detail || `Request failed with status ${error.status}.`,
      requestId: error.requestId,
      retryAfter: error.retryAfter,
      category: "generic",
    };
  }

  if (error instanceof Error) {
    const isTimeout = error.message.toLowerCase().includes("timeout");
    return {
      title: isTimeout ? "Request timed out" : fallbackTitle,
      detail: error.message,
      category: isTimeout ? "timeout" : "generic",
    };
  }

  return {
    title: fallbackTitle,
    detail: typeof error === "string" ? error : String(error),
    category: "generic",
  };
}

export interface ProvenanceDisplay {
  label: string;
  description: string;
  tone: "success" | "brand" | "warning" | "neutral";
}

export function describeProvenanceTier(
  tier: string | undefined,
  model?: string,
  provider?: string,
): ProvenanceDisplay {
  const cleanProvider = provider?.trim();
  const providerLabel =
    cleanProvider === "gemini"
      ? "Gemini"
      : cleanProvider === "ollama"
        ? "Ollama"
        : cleanProvider === "openai_compatible"
          ? "OpenAI-Compatible"
          : cleanProvider || "";
  const modelDesc =
    providerLabel && model
      ? `${providerLabel} (${model})`
      : model
        ? model
        : providerLabel || "";

  switch (tier) {
    case "primary":
      return {
        label: providerLabel ? `${providerLabel} Primary` : "Live AI Model",
        description: modelDesc ? `Generated by ${modelDesc}` : "Primary configured LLM active",
        tone: "success",
      };
    case "secondary":
      return {
        label: providerLabel ? `${providerLabel} Fallback` : "Secondary AI Model",
        description: modelDesc ? `Generated by fallback model ${modelDesc}` : "Secondary LLM active",
        tone: "brand",
      };
    case "fallback":
      return {
        label: "Secondary Tier",
        description: modelDesc
          ? `Generated via fallback provider ${modelDesc}.`
          : "Secondary AI tier processed.",
        tone: "warning",
      };
    case "escalation":
      return {
        label: "Human Review Required",
        description: "AI declined or lacked verified sources; human escalation recommended.",
        tone: "warning",
      };
    default:
      return {
        label: tier || "Processed",
        description: modelDesc || "Workspace AI pipeline",
        tone: "neutral",
      };
  }
}
