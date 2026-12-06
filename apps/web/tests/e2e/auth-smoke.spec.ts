import { expect, test } from "@playwright/test";

test.describe("CONVORA AI Web Auth Smoke", () => {
  test("serves strict production CSP headers without unsafe-inline or localhost connect-src", async ({
    request,
  }) => {
    const response = await request.get("/");
    expect(response.ok()).toBeTruthy();

    const headers = response.headers();
    const csp = headers["content-security-policy"] ?? "";
    expect(csp).toContain("default-src 'self'");
    expect(csp).toContain("script-src 'self'");
    expect(csp).toContain("style-src 'self'");
    expect(csp).toContain("frame-ancestors 'none'");
    expect(csp).not.toContain("unsafe-inline");
    expect(csp).not.toContain("127.0.0.1:8000");
    expect(headers["x-content-type-options"]).toBe("nosniff");
    expect(headers["x-frame-options"]).toBe("DENY");
  });

  test("redirects unauthenticated dashboard traffic to login, signs in, and switches orgs", async ({
    page,
  }) => {
    let signedIn = false;
    let currentOrgId = "org-1";

    await page.route("**/api/v1/**", async (route) => {
      const request = route.request();
      const url = new URL(request.url());

      if (url.pathname === "/api/v1/me" && request.method() === "GET") {
        if (!signedIn) {
          await route.fulfill({
            status: 401,
            contentType: "application/json",
            body: JSON.stringify({
              type: "about:blank",
              title: "Unauthorized",
              status: 401,
              detail: "Authentication required",
            }),
          });
          return;
        }
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            user_id: "user-1",
            email: "owner@convora.example",
            active_org_id: currentOrgId,
            role: currentOrgId === "org-1" ? "owner" : "admin",
            csrf_token: "csrf-token-1",
            email_verified_at: "2026-01-01T00:00:00Z",
            expires_at: "2026-01-08T00:00:00Z",
          }),
        });
        return;
      }

      if (url.pathname === "/api/v1/auth/login" && request.method() === "POST") {
        signedIn = true;
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            user_id: "user-1",
            email: "owner@convora.example",
            active_org_id: currentOrgId,
            role: "owner",
            csrf_token: "csrf-token-1",
            expires_at: "2026-01-08T00:00:00Z",
          }),
        });
        return;
      }

      if (url.pathname === "/api/v1/orgs" && request.method() === "GET") {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify([
            {
              id: "org-1",
              name: "Acme Revenue",
              industry: "saas",
              plan: "starter",
              status: "active",
              role: "owner",
              membership_status: "active",
              created_at: "2026-01-01T00:00:00Z",
              updated_at: "2026-01-01T00:00:00Z",
            },
            {
              id: "org-2",
              name: "Beta Enterprise",
              industry: "fintech",
              plan: "growth",
              status: "active",
              role: "admin",
              membership_status: "active",
              created_at: "2026-01-01T00:00:00Z",
              updated_at: "2026-01-01T00:00:00Z",
            },
          ]),
        });
        return;
      }

      if (url.pathname === "/api/v1/auth/switch-org" && request.method() === "POST") {
        const body = request.postDataJSON() as { org_id?: string };
        currentOrgId = body.org_id ?? currentOrgId;
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            user_id: "user-1",
            email: "owner@convora.example",
            active_org_id: currentOrgId,
            role: "admin",
            csrf_token: "csrf-token-2",
            expires_at: "2026-01-08T00:00:00Z",
          }),
        });
        return;
      }

      await route.fulfill({ status: 404, body: "{}" });
    });

    await page.goto("/dashboard");
    await expect(page).toHaveURL(/\/login$/);
    await expect(page.getByRole("heading", { name: /Sign in to your workspace/i })).toBeVisible();

    await page.getByLabel("Work email").fill("owner@convora.example");
    await page.getByLabel("Password").fill("CorrectHorseBatteryStaple!23");
    await page.getByRole("button", { name: "Sign in" }).click();

    await expect(page).toHaveURL(/\/dashboard$/);
    await expect(page.getByText("owner@convora.example").first()).toBeVisible();

    await page.getByLabel("Active organization").selectOption("org-2");
    await expect(page.getByLabel("Active organization")).toHaveValue("org-2");
  });

  test("renders 404 page for unknown paths and password strength meter on register", async ({
    page,
  }) => {
    await page.route("**/api/v1/me", async (route) => {
      await route.fulfill({
        status: 401,
        contentType: "application/json",
        body: JSON.stringify({
          type: "about:blank",
          title: "Unauthorized",
          status: 401,
          detail: "Unauthorized",
        }),
      });
    });

    await page.goto("/nonexistent-route");
    await expect(page.getByRole("heading", { name: /Page not found/i })).toBeVisible();

    await page.goto("/register");
    await page.getByLabel("Password", { exact: true }).fill("StrongPass!2026");
    await expect(page.getByText(/Password strength:/i)).toBeVisible();
  });
});
