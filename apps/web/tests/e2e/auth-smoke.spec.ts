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

  test("completes MFA login challenge and renders local QR data URL under strict CSP", async ({
    page,
  }) => {
    const cspErrors: string[] = [];
    page.on("pageerror", (err) => cspErrors.push(err.message));

    let mfaDone = false;
    await page.route("**/api/v1/**", async (route) => {
      const request = route.request();
      const url = new URL(request.url());

      if (url.pathname === "/api/v1/me") {
        if (!mfaDone) {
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
          return;
        }
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            user_id: "user-mfa",
            email: "mfa@convora.example",
            active_org_id: "org-1",
            role: "owner",
            csrf_token: "verified-csrf",
            email_verified_at: "2026-01-01T00:00:00Z",
            expires_at: "2026-01-08T00:00:00Z",
            mfa_enabled: false,
            mfa_verified: true,
          }),
        });
        return;
      }

      if (url.pathname === "/api/v1/auth/login" && request.method() === "POST") {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            user_id: "user-mfa",
            email: "mfa@convora.example",
            active_org_id: "org-1",
            role: "owner",
            csrf_token: "pending-csrf",
            expires_at: "2026-01-08T00:00:00Z",
            mfa_required: true,
            mfa_verified: false,
          }),
        });
        return;
      }

      if (url.pathname === "/api/v1/auth/mfa/verify" && request.method() === "POST") {
        mfaDone = true;
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            user_id: "user-mfa",
            email: "mfa@convora.example",
            active_org_id: "org-1",
            role: "owner",
            csrf_token: "verified-csrf",
            expires_at: "2026-01-08T00:00:00Z",
            mfa_required: false,
            mfa_verified: true,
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
              name: "Acme MFA",
              industry: "saas",
              plan: "starter",
              status: "active",
              role: "owner",
              membership_status: "active",
              created_at: "2026-01-01T00:00:00Z",
              updated_at: "2026-01-01T00:00:00Z",
            },
          ]),
        });
        return;
      }

      if (url.pathname === "/api/v1/me/mfa" && request.method() === "GET") {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            enabled: false,
            recovery_codes_remaining: 0,
            step_up_verified: false,
          }),
        });
        return;
      }

      if (url.pathname === "/api/v1/me/mfa/enroll" && request.method() === "POST") {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            secret: "JBSWY3DPEHPK3PXP",
            otpauth_uri: "otpauth://totp/CONVORA:mfa@convora.example?secret=JBSWY3DPEHPK3PXP",
            key_id: "dek-v1",
          }),
        });
        return;
      }

      await route.fulfill({ status: 404, body: "{}" });
    });

    await page.goto("/login");
    await page.getByLabel("Work email").fill("mfa@convora.example");
    await page.getByLabel("Password").fill("StrongPass!2026");
    await page.getByRole("button", { name: "Sign in" }).click();

    await page.getByLabel(/Verification or recovery code/i).fill("123456");
    await page.getByRole("button", { name: /Verify & continue/i }).click();

    await expect(page).toHaveURL(/\/dashboard$/);
    await page.getByRole("link", { name: /Security & MFA/i }).click();
    await page.getByRole("button", { name: /Set up authenticator app/i }).click();

    const qrImg = page.getByAltText("Authenticator TOTP QR code");
    await expect(qrImg).toBeVisible();
    await expect(qrImg).toHaveAttribute("src", /^data:image\/png;base64,/);
    expect(cspErrors).toEqual([]);
  });

  test("navigates 7-step Onboarding Wizard cleanly under strict CSP (F-09 / AC-05)", async ({
    page,
  }) => {
    const cspErrors: string[] = [];
    page.on("pageerror", (err) => cspErrors.push(err.message));

    const completed: string[] = [];
    await page.route("**/api/v1/**", async (route) => {
      const request = route.request();
      const url = new URL(request.url());
      const method = request.method();

      if (url.pathname === "/api/v1/me" && method === "GET") {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            user_id: "u-e2e-wiz",
            email: "owner@convora.example",
            active_org_id: "org-e2e-wiz",
            role: "owner",
            csrf_token: "csrf-e2e-wiz",
            email_verified_at: "2026-01-01T00:00:00Z",
            expires_at: "2026-12-30T00:00:00Z",
          }),
        });
        return;
      }
      if (url.pathname === "/api/v1/orgs" && method === "GET") {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify([
            {
              id: "org-e2e-wiz",
              name: "Wizard Motors",
              industry: "car_showroom",
              plan: "free",
              status: "active",
              role: "owner",
              membership_status: "active",
              created_at: "2026-12-01T00:00:00Z",
              updated_at: "2026-12-01T00:00:00Z",
            },
          ]),
        });
        return;
      }
      if (url.pathname === "/api/v1/industry-templates" && method === "GET") {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify([
            {
              slug: "car_showroom",
              version: "1.0.0",
              name: "Car Showroom",
              description: "Automotive",
              support_class: "class_a",
              schema_version: "2026-01",
              is_active: true,
            },
          ]),
        });
        return;
      }
      if (url.pathname === "/api/v1/org/branches" && method === "GET") {
        await route.fulfill({ status: 200, contentType: "application/json", body: "[]" });
        return;
      }
      if (url.pathname === "/api/v1/products" && method === "GET") {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({ items: [], total: 0, limit: 5, offset: 0 }),
        });
        return;
      }
      if (url.pathname === "/api/v1/knowledge/documents" && method === "GET") {
        await route.fulfill({ status: 200, contentType: "application/json", body: "[]" });
        return;
      }
      if (url.pathname === "/api/v1/org/setup") {
        if (method === "PUT") {
          const payload = request.postDataJSON() as { step: string };
          if (!completed.includes(payload.step)) {
            completed.push(payload.step);
          }
        }
        const steps = [
          "organization",
          "business_profile",
          "products",
          "knowledge",
          "team",
          "ai_settings",
          "privacy",
        ];
        const nextStep = steps.find((s) => !completed.includes(s)) ?? null;
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            org_id: "org-e2e-wiz",
            organization_name: "Wizard Motors",
            industry: "car_showroom",
            template_slug: "car_showroom",
            template_version: "1.0.0",
            completed_steps: completed,
            next_step: nextStep,
            is_completed: nextStep === null,
            business_profile: { timezone: "UTC", default_language: "en" },
            ai_settings: {
              tone: "professional",
              response_language: "en",
              escalation_rules: [],
              cloud_opt_in: false,
              required_confirmation_phrase: "ENABLE CLOUD INFERENCE",
            },
            retention: {
              transcript_days: 365,
              audit_days: 730,
              audio_retention_enabled: false,
              audio_days: 30,
              consent_notice: "Calls may be transcribed with notice.",
              updated_at: "2026-12-01T00:00:00Z",
            },
            branches_count: 0,
            products_count: 0,
            knowledge_documents_count: 0,
            members_and_invites_count: 1,
            updated_at: "2026-12-01T00:00:00Z",
          }),
        });
        return;
      }
      await route.fulfill({ status: 404, body: "{}" });
    });

    await page.goto("/onboarding");
    await expect(page.getByRole("heading", { name: /Organization Onboarding Wizard/i })).toBeVisible();
    await page.getByRole("button", { name: /Save & Continue/i }).press("Enter");
    await expect(page.getByRole("heading", { name: /Step 2 — Business Profile/i })).toBeVisible();
    expect(cspErrors).toEqual([]);
  });

  test("manages documents and tests retrieval safely on /knowledge under strict CSP (CNV-021)", async ({
    page,
  }) => {
    const cspErrors: string[] = [];
    page.on("pageerror", (err) => cspErrors.push(err.message));

    const docs: Record<string, unknown>[] = [
      {
        id: "doc-e2e-1",
        org_id: "org-e2e-kb",
        title: "Warranty Sheet",
        kind: "policy",
        language: "en",
        branch_id: null,
        active_version_id: "ver-e2e-1",
        status: "indexed",
        failure_reason: null,
        warning_flags: [],
        created_at: "2026-12-10T00:00:00Z",
        updated_at: "2026-12-10T00:00:00Z",
      },
    ];

    await page.route("**/api/v1/**", async (route) => {
      const req = route.request();
      const url = new URL(req.url());
      if (url.pathname === "/api/v1/me") {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            user_id: "u-e2e-kb",
            email: "admin@convora.example",
            active_org_id: "org-e2e-kb",
            role: "admin",
            csrf_token: "csrf-e2e-kb",
            email_verified_at: "2026-01-01T00:00:00Z",
            expires_at: "2026-12-30T00:00:00Z",
          }),
        });
        return;
      }
      if (url.pathname === "/api/v1/orgs") {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify([
            {
              id: "org-e2e-kb",
              name: "Knowledge Corp",
              industry: "general",
              plan: "free",
              status: "active",
              role: "admin",
              membership_status: "active",
              created_at: "2026-12-01T00:00:00Z",
              updated_at: "2026-12-01T00:00:00Z",
            },
          ]),
        });
        return;
      }
      if (url.pathname === "/api/v1/knowledge/documents" && req.method() === "GET") {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify(docs),
        });
        return;
      }
      if (url.pathname === "/api/v1/knowledge/search" && req.method() === "POST") {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            query: "warranty",
            abstained: false,
            message: null,
            hits: [
              {
                chunk_id: "c-e2e-1",
                document_id: "doc-e2e-1",
                document_title: "Warranty Sheet",
                version_number: 1,
                kind: "policy",
                section: "Coverage",
                page_number: 1,
                language: "en",
                branch_id: null,
                content: "Standard warranty lasts 5 years. <img src=x onerror=alert(1)>",
                rrf_score: 0.0328,
                vector_score: 0.82,
                keyword_score: 0.71,
                signal_score: 0.82,
                untrusted_data: true,
              },
            ],
            vector_candidates: 1,
            keyword_candidates: 1,
            threshold_applied: 0.24,
          }),
        });
        return;
      }
      if (url.pathname === "/api/v1/knowledge/documents/doc-e2e-1" && req.method() === "DELETE") {
        docs.length = 0;
        await route.fulfill({ status: 204 });
        return;
      }
      await route.fulfill({ status: 404, body: "{}" });
    });

    await page.goto("/knowledge");
    await expect(page.getByRole("heading", { name: /Knowledge Base/i })).toBeVisible();
    await page.getByLabel("Test Question / Query").fill("warranty");
    await page.getByRole("button", { name: /Test Retrieval/i }).click();
    await expect(page.getByText(/RRF 0\.0328/i)).toBeVisible();
    await expect(page.getByText(/<img src=x onerror=alert\(1\)>/i)).toBeVisible();

    await page.getByRole("button", { name: /Delete Warranty Sheet/i }).click();
    await page.getByRole("button", { name: /Confirm Delete/i }).click();
    await expect(page.getByText(/No knowledge documents yet/i)).toBeVisible();
    expect(cspErrors).toEqual([]);
  });

  test("supports keyboard-only focus from Audit Logs result filter directly into scrollable table region on desktop and mobile", async ({
    page,
  }) => {
    await page.route("**/api/v1/**", async (route) => {
      const req = route.request();
      const url = new URL(req.url());
      if (url.pathname === "/api/v1/me") {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            user_id: "user-audit",
            email: "owner@convora.example",
            active_org_id: "org-1",
            role: "owner",
            csrf_token: "csrf-audit",
            email_verified_at: "2026-01-01T00:00:00Z",
            expires_at: "2026-01-08T00:00:00Z",
          }),
        });
        return;
      }
      if (url.pathname === "/api/v1/orgs") {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify([
            {
              id: "org-1",
              name: "Audit Org",
              industry: "general",
              role: "owner",
              membership_status: "active",
            },
          ]),
        });
        return;
      }
      if (url.pathname === "/api/v1/audit-logs") {
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            items: [
              {
                id: 101,
                org_id: "org-1",
                actor_user_id: "user-audit",
                action: "assistant.ask",
                result: "success",
                target_type: "assistant",
                target_id: "7fa4681b-0000-0000-0000-000000000001",
                request_id: "req-audit-a11y-1",
                diff_summary: { tier: "primary", citation_count: 1 },
                created_at: "2026-12-17T10:00:00Z",
              },
            ],
            next_cursor: 90,
          }),
        });
        return;
      }
      if (url.pathname === "/api/v1/notifications") {
        await route.fulfill({ status: 200, contentType: "application/json", body: "[]" });
        return;
      }
      await route.fulfill({ status: 200, contentType: "application/json", body: "{}" });
    });

    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/settings/audit");
    const tableRegion = page.getByRole("region", { name: "Audit logs table" });
    await expect(tableRegion).toBeVisible();

    const resultSelect = page.getByLabel("Filter by result");
    await resultSelect.focus();
    await resultSelect.selectOption("success");
    await expect(resultSelect).toBeFocused();
    await page.keyboard.press("Tab");
    await expect(tableRegion).toBeFocused();
    await page.keyboard.press("Tab");
    await expect(page.getByRole("button", { name: "Load older" })).toBeFocused();

    await page.setViewportSize({ width: 375, height: 812 });
    await resultSelect.focus();
    await page.keyboard.press("Tab");
    await expect(tableRegion).toBeFocused();
    const canScroll = await tableRegion.evaluate((el) => el.scrollWidth > el.clientWidth);
    expect(canScroll).toBe(true);
    await page.keyboard.press("ArrowRight");
    await expect.poll(() => tableRegion.evaluate((el) => el.scrollLeft)).toBeGreaterThan(0);
  });
});
