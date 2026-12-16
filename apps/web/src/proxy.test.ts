import { afterEach, describe, expect, it, vi } from "vitest";
import { proxyToApi, UPSTREAM_TIMEOUT_MS } from "../functions/_proxy";

describe("Cloudflare Pages API Proxy (functions/_proxy.ts)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("strips spoofable headers, forwards cf-connecting-ip, rewrites Set-Cookie Domain, and sets HSTS", async () => {
    let forwardedHeaders: Headers | null = null;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (_url, init) => {
      forwardedHeaders = new Headers(init?.headers);
      const respHeaders = new Headers({
        "content-type": "application/json",
        "set-cookie": "__Host-convora_sid=abc123; Path=/; Domain=convora-api.onrender.com; HttpOnly; Secure; SameSite=Lax",
      });
      return new Response(JSON.stringify({ status: "ok" }), {
        status: 200,
        headers: respHeaders,
      });
    });

    const req = new Request("https://convora.pages.dev/api/v1/health?probe=1", {
      method: "GET",
      headers: {
        "cdn-loop": "cloudflare",
        "cf-ray": "abc-123",
        "cf-connecting-ip": "203.0.113.42",
        "x-forwarded-for": "1.2.3.4",
        "x-real-ip": "1.2.3.4",
        "x-org-id": "spoofed-tenant",
        "x-tenant-id": "spoofed-tenant-alt",
        accept: "application/json",
      },
    });

    const res = await proxyToApi({
      request: req,
      env: { API_ORIGIN: "https://convora-api.onrender.com" },
    });

    expect(res.status).toBe(200);
    expect(UPSTREAM_TIMEOUT_MS).toBeGreaterThanOrEqual(50_000);
    expect(res.headers.get("strict-transport-security")).toContain("max-age=31536000");
    expect(res.headers.get("set-cookie")).toContain("__Host-convora_sid=abc123");
    expect(res.headers.get("set-cookie")?.toLowerCase()).not.toContain("domain=");

    expect(forwardedHeaders).not.toBeNull();
    expect(forwardedHeaders!.get("cdn-loop")).toBeNull();
    expect(forwardedHeaders!.get("cf-ray")).toBeNull();
    expect(forwardedHeaders!.get("x-real-ip")).toBeNull();
    expect(forwardedHeaders!.get("x-org-id")).toBeNull();
    expect(forwardedHeaders!.get("x-tenant-id")).toBeNull();
    expect(forwardedHeaders!.get("x-forwarded-for")).toBe("203.0.113.42");
    expect(forwardedHeaders!.get("x-forwarded-host")).toBe("convora.pages.dev");
    expect(forwardedHeaders!.get("x-forwarded-proto")).toBe("https");
  });

  it("returns RFC 9457 503 when API_ORIGIN is missing/invalid, 403 on disallowed paths, and 502/504 on upstream errors", async () => {
    const misconfigured = await proxyToApi({
      request: new Request("https://convora.pages.dev/api/v1/health"),
      env: { API_ORIGIN: "http://evil.example.com" },
    });
    expect(misconfigured.status).toBe(503);
    expect(misconfigured.headers.get("content-type")).toBe("application/problem+json");

    const forbidden = await proxyToApi({
      request: new Request("https://convora.pages.dev/admin/secret"),
      env: { API_ORIGIN: "https://convora-api.onrender.com" },
    });
    expect(forbidden.status).toBe(403);

    vi.spyOn(globalThis, "fetch").mockRejectedValueOnce(new TypeError("connect failed"));
    const badGateway = await proxyToApi({
      request: new Request("https://convora.pages.dev/ready"),
      env: { API_ORIGIN: "https://convora-api.onrender.com" },
    });
    expect(badGateway.status).toBe(502);
    expect(badGateway.headers.get("content-type")).toBe("application/problem+json");

    vi.spyOn(globalThis, "fetch").mockRejectedValueOnce(new DOMException("timed out", "TimeoutError"));
    const gatewayTimeout = await proxyToApi({
      request: new Request("https://convora.pages.dev/ready"),
      env: { API_ORIGIN: "https://convora-api.onrender.com" },
    });
    expect(gatewayTimeout.status).toBe(504);
    expect(gatewayTimeout.headers.get("content-type")).toBe("application/problem+json");
  });
});
