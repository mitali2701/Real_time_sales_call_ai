import { clearCsrfToken, getCsrfToken } from "../lib/csrf";
import type { ProblemDetail } from "./types";

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "/api/v1";
const MUTATING_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);
export const DEFAULT_API_TIMEOUT_MS = 60_000;

type UnauthorizedListener = () => void;
const unauthorizedListeners = new Set<UnauthorizedListener>();

export function subscribeUnauthorized(listener: UnauthorizedListener): () => void {
  unauthorizedListeners.add(listener);
  return () => {
    unauthorizedListeners.delete(listener);
  };
}

function notifyUnauthorized(): void {
  for (const listener of unauthorizedListeners) {
    listener();
  }
}

function shouldBroadcastUnauthorized(path: string): boolean {
  const normalized = path.startsWith("/") ? path : `/${path}`;
  return (
    !normalized.startsWith("/auth/login") &&
    !normalized.startsWith("/auth/mfa/verify") &&
    !normalized.startsWith("/auth/password-reset") &&
    !normalized.startsWith("/auth/register")
  );
}

function isAbortError(err: unknown): boolean {
  return (
    (typeof DOMException !== "undefined" && err instanceof DOMException && err.name === "AbortError") ||
    (err instanceof Error && err.name === "AbortError")
  );
}

export function buildApiUrl(
  path: string,
  apiBase: string = API_BASE,
  query?: Record<string, string | number | boolean | undefined | null>,
): string {
  const normalizedBase = apiBase.replace(/\/+$/, "");
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  const isAbsoluteBase = /^https?:\/\//i.test(normalizedBase);
  const url = new URL(`${normalizedBase}${normalizedPath}`, window.location.origin);

  if (query) {
    for (const [key, val] of Object.entries(query)) {
      if (val !== undefined && val !== null && String(val).length > 0) {
        url.searchParams.set(key, String(val));
      }
    }
  }

  return isAbsoluteBase ? url.toString() : url.pathname + url.search;
}

export class ApiError extends Error {
  readonly status: number;
  readonly problemType: string;
  readonly title: string;
  readonly detail: string;
  readonly requestId?: string;
  readonly retryAfter?: string | null;

  constructor(problem: ProblemDetail, retryAfter?: string | null) {
    super(problem.detail || problem.title || "Request failed");
    this.name = "ApiError";
    this.status = problem.status;
    this.problemType = problem.type;
    this.title = problem.title;
    this.detail = problem.detail;
    this.requestId = problem.request_id;
    this.retryAfter = retryAfter;
  }
}

export async function apiRequest<T>(
  path: string,
  options: {
    method?: string;
    body?: unknown;
    query?: Record<string, string | number | boolean | undefined | null>;
    signal?: AbortSignal;
    timeoutMs?: number;
  } = {},
): Promise<T> {
  const method = (options.method ?? "GET").toUpperCase();
  const targetUrl = buildApiUrl(path, API_BASE, options.query);

  const headers = new Headers();
  headers.set("Accept", "application/json, application/problem+json");
  const isFormData = typeof FormData !== "undefined" && options.body instanceof FormData;
  if (options.body !== undefined && !isFormData) {
    headers.set("Content-Type", "application/json");
  }
  if (MUTATING_METHODS.has(method)) {
    const csrf = getCsrfToken();
    if (csrf) {
      headers.set("X-CSRF-Token", csrf);
    }
  }

  const effectiveTimeoutMs = options.timeoutMs ?? DEFAULT_API_TIMEOUT_MS;
  const timeoutController =
    typeof AbortController !== "undefined" && effectiveTimeoutMs > 0
      ? new AbortController()
      : null;
  let timedOut = false;
  let timeoutId: ReturnType<typeof setTimeout> | null = null;
  const callerSignal = options.signal;
  const onCallerAbort = () => {
    timeoutController?.abort(callerSignal?.reason);
  };
  if (timeoutController) {
    if (callerSignal) {
      if (callerSignal.aborted) {
        timeoutController.abort(callerSignal.reason);
      } else {
        callerSignal.addEventListener("abort", onCallerAbort, { once: true });
      }
    }
    timeoutId = setTimeout(() => {
      timedOut = true;
      timeoutController.abort();
    }, effectiveTimeoutMs);
  }

  let response: Response;
  try {
    response = await fetch(targetUrl, {
      method,
      headers,
      credentials: "include",
      body:
        options.body === undefined
          ? undefined
          : isFormData
            ? (options.body as FormData)
            : JSON.stringify(options.body),
      signal: timeoutController ? timeoutController.signal : callerSignal,
    });
  } catch (err) {
    if (timedOut && !callerSignal?.aborted) {
      throw new ApiError({
        type: "https://api.convora.example/problems/client-timeout",
        title: "Request timed out",
        status: 504,
        detail: "The CONVORA AI backend took too long to respond. Retry shortly.",
      });
    }
    if (callerSignal?.aborted && !timedOut) {
      throw err;
    }
    if (isAbortError(err)) {
      throw err;
    }
    throw new ApiError({
      type: "about:blank",
      title: "Network error",
      status: 0,
      detail: err instanceof Error ? err.message : "Unable to reach the CONVORA AI API.",
    });
  } finally {
    if (timeoutId !== null) {
      clearTimeout(timeoutId);
    }
    callerSignal?.removeEventListener("abort", onCallerAbort);
  }

  const reqHeader = response.headers.get("X-Request-ID") ?? undefined;

  if (!response.ok) {
    if (response.status === 401) {
      clearCsrfToken();
      if (shouldBroadcastUnauthorized(path)) {
        notifyUnauthorized();
      }
    }
    let parsed: Partial<ProblemDetail> = {};
    try {
      const text = await response.text();
      if (text) {
        parsed = JSON.parse(text) as Partial<ProblemDetail>;
      }
    } catch {
      parsed = {};
    }
    throw new ApiError(
      {
        type: parsed.type ?? "about:blank",
        title: parsed.title ?? response.statusText ?? "Request failed",
        status: parsed.status ?? response.status,
        detail: parsed.detail ?? `Request failed with status ${response.status}.`,
        request_id: parsed.request_id ?? reqHeader,
      },
      response.headers.get("Retry-After"),
    );
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const contentType = response.headers.get("Content-Type") ?? "";
  if (!contentType.includes("json")) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export async function apiDownloadText(path: string): Promise<string> {
  const targetUrl = buildApiUrl(path);
  let response: Response;
  try {
    response = await fetch(targetUrl, {
      method: "GET",
      credentials: "include",
    });
  } catch (err) {
    if (isAbortError(err)) {
      throw err;
    }
    throw new ApiError({
      type: "about:blank",
      title: "Network error",
      status: 0,
      detail: err instanceof Error ? err.message : "Unable to download export from CONVORA AI API.",
    });
  }
  const reqHeader = response.headers.get("X-Request-ID") ?? undefined;
  if (!response.ok) {
    if (response.status === 401) {
      clearCsrfToken();
      if (shouldBroadcastUnauthorized(path)) {
        notifyUnauthorized();
      }
    }
    let parsed: Partial<ProblemDetail> = {};
    try {
      const text = await response.text();
      if (text) {
        parsed = JSON.parse(text) as Partial<ProblemDetail>;
      }
    } catch {
      parsed = {};
    }
    throw new ApiError(
      {
        type: parsed.type ?? "about:blank",
        title: parsed.title ?? response.statusText ?? "Download failed",
        status: parsed.status ?? response.status,
        detail: parsed.detail ?? `Download failed with status ${response.status}.`,
        request_id: parsed.request_id ?? reqHeader,
      },
      response.headers.get("Retry-After"),
    );
  }
  return response.text();
}
