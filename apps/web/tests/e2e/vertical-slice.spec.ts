import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

async function expectAxeClean(page: Page, contextLabel: string): Promise<void> {
  const results = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  const blocking = results.violations.filter(
    (v) => v.impact === "serious" || v.impact === "critical",
  );
  expect(
    blocking,
    `Axe serious/critical violations on ${contextLabel}: ${JSON.stringify(blocking, null, 2)}`,
  ).toEqual([]);
}

function makeSyntheticWavBuffer(): Buffer {
  // Synthetic 16 kHz mono 16-bit PCM silence WAV — zero real human voice/audio
  const sampleRate = 16000;
  const numSamples = 3200;
  const dataSize = numSamples * 2;
  const buf = Buffer.alloc(44 + dataSize);
  buf.write("RIFF", 0);
  buf.writeUInt32LE(36 + dataSize, 4);
  buf.write("WAVE", 8);
  buf.write("fmt ", 12);
  buf.writeUInt32LE(16, 16);
  buf.writeUInt16LE(1, 20);
  buf.writeUInt16LE(1, 22);
  buf.writeUInt32LE(sampleRate, 24);
  buf.writeUInt32LE(sampleRate * 2, 28);
  buf.writeUInt16LE(2, 32);
  buf.writeUInt16LE(16, 34);
  buf.write("data", 36);
  buf.writeUInt32LE(dataSize, 40);
  return buf;
}

function resolveVerificationPathFromOutbox(outboxFile: string, targetEmail: string): string {
  if (!fs.existsSync(outboxFile)) {
    return "";
  }
  const lines = fs
    .readFileSync(outboxFile, "utf8")
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);

  for (let i = lines.length - 1; i >= 0; i -= 1) {
    try {
      const record = JSON.parse(lines[i]) as {
        kind?: string;
        to_email?: string;
        url?: string;
      };
      if (
        record.kind === "verify_email" &&
        record.to_email?.toLowerCase() === targetEmail.toLowerCase() &&
        record.url
      ) {
        const parsed = new URL(record.url);
        return `${parsed.pathname}${parsed.search}`;
      }
    } catch {
      // ignore malformed lines
    }
  }
  return "";
}

test.describe("CONVORA AI Vertical Slice E2E (CNV-035 / AC-18)", () => {
  test("register, verify, onboard, add product, upload knowledge, upload consented audio, view analysis, create lead, and verify dashboard", async ({
    page,
  }) => {
    const uniqueSuffix = Date.now();
    const email = `e2e-${uniqueSuffix}@convora.example`;
    const password = "CorrectHorseBattery!2026";
    const orgName = `E2E Showroom ${uniqueSuffix}`;
    const outboxFile =
      process.env.E2E_OUTBOX_FILE ?? path.join(os.tmpdir(), "convora-e2e-outbox.jsonl");

    // 1. Register new organization & owner (+ F-08 Axe scan on /register)
    await page.goto("/register");
    await expectAxeClean(page, "/register");
    await page.getByLabel("Organization name").fill(orgName);
    await page.getByLabel("Work email").fill(email);
    await page.getByLabel("Password", { exact: true }).fill(password);
    await page.getByLabel("Confirm password", { exact: true }).fill(password);
    await page.getByRole("button", { name: "Create workspace" }).click();
    await expect(page.getByText("Verify your email", { exact: true })).toBeVisible();

    // 2. Verify email using the single-use verification link from the console outbox
    await expect
      .poll(() => resolveVerificationPathFromOutbox(outboxFile, email), {
        message: `Expected verification email for ${email} in ${outboxFile}`,
      })
      .toMatch(/^\/verify-email\?token=/);
    const verifyPath = resolveVerificationPathFromOutbox(outboxFile, email);
    await page.goto(verifyPath);
    await expect(page.getByText("Email verified", { exact: true })).toBeVisible();

    // 3. Sign in & confirm initial honest zero-count Dashboard (+ F-08 / F-10)
    await page.getByRole("link", { name: "Continue to sign in" }).click();
    await expect(page).toHaveURL(/\/login$/);
    await expectAxeClean(page, "/login");
    await page.getByLabel("Work email").fill(email);
    await page.getByLabel("Password").fill(password);
    await page.getByRole("button", { name: "Sign in" }).click();
    await expect(page).toHaveURL(/\/dashboard$/);
    await expect(page.getByTestId("count-conversations")).toHaveText("0");
    await expect(page.getByTestId("count-leads")).toHaveText("0");
    await expect(page.getByText("No data yet", { exact: true })).toBeVisible();
    // F-10: Disabled 'Not yet available' roadmap items are visible and non-interactive
    await expect(page.getByText("Not yet available").first()).toBeVisible();
    await expectAxeClean(page, "/dashboard");

    // 4. Onboarding Wizard — keyboard-accessible flow & template save (F-08, F-09)
    await page.getByRole("link", { name: "Onboarding Wizard" }).click();
    await expect(page).toHaveURL(/\/onboarding$/);
    await expect(
      page.getByRole("heading", { name: "Organization Onboarding Wizard" }),
    ).toBeVisible();
    await expectAxeClean(page, "/onboarding");
    const wizOrgInput = page.getByLabel("Company / Organization Name (2–120 chars)");
    await wizOrgInput.focus();
    await wizOrgInput.fill(orgName);
    // F-09: Tab through onboarding controls and trigger Save & Continue via keyboard
    await page.keyboard.press("Tab");
    const focusedTag = await page.evaluate(() => document.activeElement?.tagName ?? "");
    expect(["SELECT", "INPUT", "BUTTON"]).toContain(focusedTag);
    await page.getByLabel("Industry Template").selectOption("car_showroom");
    const saveContinueBtn = page.getByRole("button", { name: "Save & Continue" });
    await saveContinueBtn.focus();
    await page.keyboard.press("Enter");
    await expect(page.getByText("Progress saved", { exact: true })).toBeVisible();
    await expect(page.getByText(/1 \/ 7 completed/)).toBeVisible();

    // 5. Add Product in Catalogue using the applied Car Showroom template schema
    await page.getByRole("link", { name: "Products & Offers" }).click();
    await expect(page).toHaveURL(/\/products$/);
    await expectAxeClean(page, "/products");
    await page.getByLabel("SKU (unique per org)").fill("SUV-100");
    await page.getByLabel("Product / service name").fill("E2E Cruiser SUV");
    await page.getByLabel("Price", { exact: true }).fill("25000.00");
    await page.getByLabel("Make *").fill("Convora Motors");
    await page.getByLabel("Model *").fill("Cruiser");
    await page.getByLabel("Variant *").fill("AWD Touring");
    await page.getByLabel("Fuel Type").selectOption("hybrid");
    await page.getByLabel("Transmission").selectOption("automatic");
    await page.getByLabel("Body Type").selectOption("suv");
    await page.getByLabel("Seats *").fill("7");
    await page.getByLabel("Ex-Showroom Price *").fill("25000");
    await page.getByRole("button", { name: "Create catalogue item" }).click();
    await expect(page.getByText("E2E Cruiser SUV").first()).toBeVisible();

    // 6. Upload Knowledge Base document
    await page.getByRole("link", { name: "Knowledge Base" }).click();
    await expect(page).toHaveURL(/\/knowledge$/);
    await expectAxeClean(page, "/knowledge");
    await page.getByLabel("Knowledge document file").setInputFiles({
      name: "warranty.txt",
      mimeType: "text/plain",
      buffer: Buffer.from(
        "The E2E Cruiser SUV includes a 5-year comprehensive powertrain warranty and roadside assistance.",
      ),
    });
    await page.getByLabel("Document Title").fill("Cruiser Warranty Policy");
    await page.getByLabel("Kind", { exact: true }).selectOption("policy");
    await page.getByRole("button", { name: "Upload & Index" }).click();
    await expect(
      page.getByRole("button", { name: "Cruiser Warranty Policy", exact: true }),
    ).toBeVisible();

    // 7. Create Conversation, enforce & grant consent, upload synthetic WAV, and run analysis
    await page.getByRole("link", { name: "Conversations" }).click();
    await expect(page).toHaveURL(/\/conversations$/);
    await page.getByRole("button", { name: "New Conversation" }).click();
    await page.getByLabel("Conversation Title").fill("E2E Discovery Call");
    await page.getByLabel("Capture Mode").selectOption("upload");
    await page.getByRole("button", { name: "Create & Open" }).click();

    await expect(page).toHaveURL(/\/conversations\/[0-9a-f-]+$/i);
    await expect(page.getByRole("heading", { name: "E2E Discovery Call" })).toBeVisible();
    await expectAxeClean(page, "/conversations/:id");
    // Consent gate blocks audio upload before explicit consent
    await expect(page.getByLabel("Audio file")).toBeDisabled();
    await page.getByRole("button", { name: "Grant Consent" }).click();
    await expect(
      page.getByRole("heading", { name: "Recording & Transcription Consent Active" }),
    ).toBeVisible();
    await expect(page.getByLabel("Audio file")).toBeEnabled();

    await page.getByLabel("Audio file").setInputFiles({
      name: "synthetic-call.wav",
      mimeType: "audio/wav",
      buffer: makeSyntheticWavBuffer(),
    });
    await page.getByRole("button", { name: "Upload Audio" }).click();
    await expect(page.getByText(/automatic SUV under USD 30000/i).first()).toBeVisible();

    // Run Conversation Analysis
    await page.getByRole("button", { name: "Run Analysis" }).click();
    await expect(page.getByText(/Intent:/i).first()).toBeVisible();

    // 8. Sales Copilot grounded recommendation & confirm-to-create-lead
    const copilotSection = page.getByRole("region", { name: "Sales Copilot" });
    await expect(copilotSection).toBeVisible();
    await expect(copilotSection.getByText("E2E Cruiser SUV", { exact: true })).toBeVisible();
    await copilotSection.getByRole("button", { name: "Create Lead" }).click();
    await copilotSection.getByLabel("New customer name").fill("E2E Buyer");
    await copilotSection.getByLabel("New customer email").fill(`buyer-${uniqueSuffix}@example.com`);
    await copilotSection.getByRole("button", { name: "Confirm & Create Lead" }).click();
    await expect(copilotSection.getByText("Lead created in CRM")).toBeVisible();

    // Verify lead appears in CRM pipeline
    await copilotSection.getByRole("link", { name: "View in CRM" }).click();
    await expect(page).toHaveURL(/\/crm$/);
    await expect(page.getByText(/E2E Buyer · Score/)).toBeVisible();
    await expectAxeClean(page, "/crm");

    // 9. Verify Dashboard Overview reflects real SQL database counts (1 conversation, 1 lead)
    await page.getByRole("link", { name: "Dashboard" }).click();
    await expect(page).toHaveURL(/\/dashboard$/);
    await expect(page.getByTestId("count-conversations")).toHaveText("1");
    await expect(page.getByTestId("count-leads")).toHaveText("1");
    await expect(page.getByText("No data yet")).toHaveCount(0);
  });
});
