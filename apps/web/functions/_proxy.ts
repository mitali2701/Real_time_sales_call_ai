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

export async function proxyToApi(context: ProxyContext): Promise<Response> {
  const origin = resolveAllowedOrigin(context.env.API_ORIGIN);
  if (origin === null) {
    return new Response(
      JSON.stringify({
        type: "https://api.convora.example/problems/configuration-error",
        title: "API proxy misconfigured",
        status: 503,
        detail: "API_ORIGIN is missing or not an HTTPS backend origin.",
      }),
      {
        status: 503,
        headers: { "content-type": "application/problem+json" },
      },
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
    if (!HOP_BY_HOP_HEADERS.has(key.toLowerCase())) {
      upstreamHeaders.set(key, value);
    }
  });
  upstreamHeaders.set("x-forwarded-host", incomingUrl.host);
  upstreamHeaders.set("x-forwarded-proto", incomingUrl.protocol.replace(":", ""));

  const method = context.request.method.toUpperCase();
  const hasBody = method !== "GET" && method !== "HEAD";
  const upstreamResponse = await fetch(targetUrl.toString(), {
    method,
    headers: upstreamHeaders,
    body: hasBody ? context.request.body : undefined,
    redirect: "manual",
  });

  const responseHeaders = new Headers();
  upstreamResponse.headers.forEach((value, key) => {
    const lower = key.toLowerCase();
    if (!HOP_BY_HOP_HEADERS.has(lower) && lower !== "set-cookie") {
      responseHeaders.set(key, value);
    }
  });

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
