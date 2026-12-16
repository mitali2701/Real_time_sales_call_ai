export interface PagesEnv {
  API_ORIGIN?: string;
}

export interface ProxyContext {
  request: Request;
  env: PagesEnv;
}

const HOP_BY_HOP_HEADERS = new Set([
  "connection",
  "keep-alive",
  "proxy-authenticate",
  "proxy-authorization",
  "te",
  "trailer",
  "transfer-encoding",
  "upgrade",
  "host",
  "content-length",
]);

const STRIPPED_REQUEST_HEADERS = new Set([
  ...HOP_BY_HOP_HEADERS,
  "cdn-loop",
  "x-forwarded-for",
  "x-forwarded-host",
  "x-forwarded-proto",
  "x-real-ip",
  "x-org-id",
  "x-tenant-id",
]);

// Render Free tier cold starts typically take 35-55s; waiting inside fetch() consumes 0 Worker CPU.
export const UPSTREAM_TIMEOUT_MS = 55_000;

function resolveAllowedOrigin(rawOrigin: string | undefined): URL | null {
  const cleaned = (rawOrigin ?? "").trim();
  if (!cleaned) {
    return null;
  }
  try {
    const parsed = new URL(cleaned);
    const isHttps = parsed.protocol === "https:";
    const isLocalLoopback =
      parsed.protocol === "http:" &&
      (parsed.hostname === "127.0.0.1" || parsed.hostname === "localhost");
    if (!isHttps && !isLocalLoopback) {
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

function rewriteSetCookieForFirstParty(cookieHeader: string): string {
  // Remove upstream Domain=... so __Host-convora_sid remains host-bound to the Pages origin.
  return cookieHeader
    .split(";")
    .filter((part) => !part.trim().toLowerCase().startsWith("domain="))
    .join(";");
}

function problemResponse(status: number, problemType: string, title: string, detail: string): Response {
  return new Response(
    JSON.stringify({
      type: problemType,
      title,
      status,
      detail,
    }),
    {
      status,
      headers: {
        "content-type": "application/problem+json",
        "cache-control": "no-store",
        "x-content-type-options": "nosniff",
        "x-frame-options": "DENY",
        "content-security-policy": "default-src 'none'; frame-ancestors 'none'",
      },
    },
  );
}

export async function proxyToApi(context: ProxyContext): Promise<Response> {
  const origin = resolveAllowedOrigin(context.env.API_ORIGIN);
  if (origin === null) {
    return problemResponse(
      503,
      "https://api.convora.example/problems/configuration-error",
      "API proxy misconfigured",
      "API_ORIGIN is missing or not an HTTPS backend origin.",
    );
  }

  const incomingUrl = new URL(context.request.url);
  const path = incomingUrl.pathname;
  const isAllowedPath =
    path === "/health" || path === "/ready" || path === "/api" || path.startsWith("/api/");
  if (!isAllowedPath) {
    return new Response("Forbidden proxy path", { status: 403 });
  }
  const targetUrl = new URL(`${path}${incomingUrl.search}`, origin.origin);

  const upstreamHeaders = new Headers();
  context.request.headers.forEach((value, key) => {
    const lower = key.toLowerCase();
    if (!STRIPPED_REQUEST_HEADERS.has(lower) && !lower.startsWith("cf-")) {
      upstreamHeaders.set(key, value);
    }
  });
  const cfIp = context.request.headers.get("cf-connecting-ip")?.trim();
  if (cfIp) {
    upstreamHeaders.set("x-forwarded-for", cfIp);
  }
  upstreamHeaders.set("x-forwarded-host", incomingUrl.host);
  upstreamHeaders.set("x-forwarded-proto", incomingUrl.protocol.replace(":", ""));

  const method = context.request.method.toUpperCase();
  const hasBody = method !== "GET" && method !== "HEAD";
  const timeoutSignal =
    typeof AbortSignal !== "undefined" && typeof AbortSignal.timeout === "function"
      ? AbortSignal.timeout(UPSTREAM_TIMEOUT_MS)
      : undefined;

  let upstreamResponse: Response;
  try {
    upstreamResponse = await fetch(targetUrl.toString(), {
      method,
      headers: upstreamHeaders,
      body: hasBody ? context.request.body : undefined,
      redirect: "manual",
      signal: timeoutSignal,
    });
  } catch (err) {
    const isTimeout =
      (typeof DOMException !== "undefined" &&
        err instanceof DOMException &&
        (err.name === "TimeoutError" || err.name === "AbortError")) ||
      (err instanceof Error && (err.name === "TimeoutError" || err.name === "AbortError"));
    if (isTimeout) {
      return problemResponse(
        504,
        "https://api.convora.example/problems/upstream-timeout",
        "Upstream API timeout",
        "The CONVORA AI backend took too long to respond. Retry shortly.",
      );
    }
    return problemResponse(
      502,
      "https://api.convora.example/problems/upstream-unavailable",
      "Upstream API unavailable",
      "Unable to reach the CONVORA AI backend origin.",
    );
  }

  const responseHeaders = new Headers();
  upstreamResponse.headers.forEach((value, key) => {
    const lower = key.toLowerCase();
    if (!HOP_BY_HOP_HEADERS.has(lower) && lower !== "set-cookie") {
      responseHeaders.set(key, value);
    }
  });

  if (incomingUrl.protocol === "https:" && !responseHeaders.has("strict-transport-security")) {
    responseHeaders.set("strict-transport-security", "max-age=31536000; includeSubDomains");
  }

  const headerWithCookies = upstreamResponse.headers as Headers & {
    getSetCookie?: () => string[];
  };
  const cookies =
    typeof headerWithCookies.getSetCookie === "function"
      ? headerWithCookies.getSetCookie()
      : upstreamResponse.headers.get("set-cookie")
        ? [upstreamResponse.headers.get("set-cookie") as string]
        : [];
  for (const rawCookie of cookies) {
    responseHeaders.append("set-cookie", rewriteSetCookieForFirstParty(rawCookie));
  }

  return new Response(upstreamResponse.body, {
    status: upstreamResponse.status,
    statusText: upstreamResponse.statusText,
    headers: responseHeaders,
  });
}
