import AxeBuilder from "@axe-core/playwright";
import { createHash, randomUUID } from "node:crypto";
import { spawnSync } from "node:child_process";
import { readFile } from "node:fs/promises";
import { resolve } from "node:path";
import { expect, test, type Locator, type Page } from "@playwright/test";

const webBase = process.env.PLAYWRIGHT_BASE_URL ?? "http://localhost:3100";
const apiBase = process.env.API_BASE_URL ?? "http://localhost:8100/api/v1";
const repoRoot = resolve(process.cwd(), "../..");
const pdfFixture = resolve(repoRoot, "apps/web/e2e/fixtures/synthetic-resume.pdf");
const composeProject = process.env.E2E_PROJECT_NAME;

test("Cowork user journey, owner isolation, PDF and browser accessibility", async ({ page, browser }) => {
  const email = `cowork-e2e-${randomUUID()}@example.test`;
  const password = `E2E-only-${randomUUID()}-safe`;
  const registration = await page.request.post(`${apiBase}/auth/register`, {
    data: { email, password },
  });
  expect(registration.status()).toBe(201);

  let accessToken: string | undefined;
  page.on("request", (request) => {
    const authorization = request.headers().authorization;
    if (!accessToken && authorization?.startsWith("Bearer ")) {
      accessToken = authorization.slice("Bearer ".length);
    }
  });

  await page.goto(`${webBase}/login`);
  await expect(page.getByRole("heading", { name: "Sign in to your workspace" })).toBeVisible();
  await inspectResponsiveAccessibility(page);

  await page.keyboard.press("Tab");
  await expect(page.getByLabel("Email")).toBeFocused();
  await page.keyboard.type(email);
  await page.keyboard.press("Tab");
  await expect(page.getByLabel("Password")).toBeFocused();
  await page.keyboard.type(password);
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/cowork$/);
  await expect(page.getByRole("heading", { name: /Shape your resume/ })).toBeVisible();

  await inspectResponsiveAccessibility(page);
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to main content" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator("main")).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.getByLabel("Resume", { exact: true })).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.getByLabel("Find a job description")).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.getByLabel("Select a job")).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.getByLabel("Upload a resume")).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("button", { name: "Upload PDF or DOCX" })).toBeFocused();

  const fixtureBytes = await readFile(pdfFixture);
  const originalFileHash = createHash("sha256").update(fixtureBytes).digest("hex");
  await page.getByLabel("Upload a resume").setInputFiles(pdfFixture);
  await activateWithKeyboard(page.getByRole("button", { name: "Upload PDF or DOCX" }));
  await expect(page.getByRole("status")).toContainText("being parsed", { timeout: 20_000 });
  await expect
    .poll(async () => {
      const response = await page.request.get(`${apiBase}/resumes`, {
        headers: { Authorization: `Bearer ${accessToken}` },
      });
      const resumes = (await response.json()) as Array<{ id: string; filename: string; status: string }>;
      return resumes.find((resume) => resume.filename === "synthetic-resume.pdf")?.status ?? null;
    }, { timeout: 120_000 })
    .toBe("parsed");
  const resumesResponse = await page.request.get(`${apiBase}/resumes`, {
    headers: { Authorization: `Bearer ${accessToken}` },
  });
  const resumes = (await resumesResponse.json()) as Array<{ id: string; filename: string; status: string }>;
  const resume = resumes.find((item) => item.filename === "synthetic-resume.pdf");
  expect(resume).toBeDefined();
  if (!resume) throw new Error("Synthetic resume did not appear in the owner resume list");

  const resumeDetailResponse = await page.request.get(`${apiBase}/resumes/${resume.id}`, {
    headers: { Authorization: `Bearer ${accessToken}` },
  });
  expect(resumeDetailResponse.ok()).toBeTruthy();
  const originalText = (await resumeDetailResponse.json() as { text: string }).text;
  const originalTextHash = createHash("sha256").update(originalText, "utf8").digest("hex");

  await page.getByLabel("Resume", { exact: true }).selectOption(resume.id);
  const jobOption = page.getByLabel("Select a job").locator("option").filter({ hasText: "E2E Data Engineer" });
  await expect(jobOption).toHaveCount(1);
  const jobId = await jobOption.getAttribute("value");
  expect(jobId).toBeTruthy();
  await page.getByLabel("Select a job").selectOption(jobId!);
  await activateWithKeyboard(page.getByRole("button", { name: "Compare resume" }));
  await expect(page).toHaveURL(/\/cowork\/[0-9a-f-]+$/);
  await expect(page.getByRole("heading", { name: "E2E Data Engineer" })).toBeVisible();
  await expect(page.getByText("succeeded", { exact: true })).toBeVisible({ timeout: 120_000 });
  await expect(page.getByText("Python", { exact: true }).first()).toBeVisible();
  // The deterministic extractor canonicalizes the job phrase to the skill label "Spark";
  // the requirement evidence panel retains the source wording "Apache Spark".
  await expect(page.getByText("Spark", { exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Overall resume match" })).toBeVisible();
  await expect(page.getByLabel(/Overall match score \d+(\.\d+)? percent/)).toBeVisible();
  await expect(page.getByText(/parsed resume directly demonstrates Python/)).toBeVisible();
  const missingSpark = page.getByText(/No sufficient evidence for Spark/).locator("xpath=ancestor::li[1]");
  await expect(missingSpark).toBeVisible();
  await expect(missingSpark.getByText("Job description evidence")).toBeVisible();
  await expect(missingSpark.getByText("Resume evidence")).toHaveCount(0);

  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Skip to main content" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator("main")).toBeFocused();
  const exportButton = page.getByRole("button", { name: "Export PDF" });
  let exportReached = false;
  for (let tab = 0; tab < 30 && !exportReached; tab += 1) {
    await page.keyboard.press("Tab");
    exportReached = await exportButton.evaluate((element) => element === document.activeElement);
  }
  expect(exportReached).toBe(true);

  await inspectResponsiveAccessibility(page);

  const consent = page.getByLabel(/I agree to send selected/);
  await expect(consent).not.toBeChecked();
  await consent.focus();
  await page.keyboard.press("Space");
  await activateWithKeyboard(page.getByRole("button", { name: "Save consent" }));
  await activateWithKeyboard(page.getByRole("button", { name: "Generate suggestions" }));
  const suggestionPanel = page.getByRole("complementary", { name: "Suggestions and review" });
  const suggestionCards = suggestionPanel.locator("li").filter({ hasText: "CURRENT WORDING" });
  await expect(suggestionCards).toHaveCount(3, { timeout: 120_000 });

  await inspectResponsiveAccessibility(page);

  await activateWithKeyboard(suggestionCards.nth(0).getByRole("button", { name: "Accept" }));
  await expect(page.getByRole("status")).toContainText("Suggestion accepted");
  await activateWithKeyboard(suggestionCards.nth(1).getByRole("button", { name: "Reject" }));
  await expect(page.getByRole("status")).toContainText("Suggestion rejected");
  const editedText = suggestionCards.nth(2).getByRole("textbox");
  const generatedText = await editedText.inputValue();
  await editedText.fill(`With ${generatedText.replace(/^In\s+/, "")}`);
  await activateWithKeyboard(suggestionCards.nth(2).getByRole("button", { name: "Save edit" }));
  await expect(page.getByRole("status")).toContainText("Suggestion edited");

  const history = page.getByRole("list", { name: "Resume version history" });
  await expect(history.getByRole("listitem")).toHaveCount(3);
  const revisionOne = history.getByRole("listitem").filter({ hasText: "Revision 1" });
  await activateWithKeyboard(revisionOne.getByRole("button", { name: "Compare" }));
  await expect(page.getByRole("region", { name: "Before and after comparison" })).toBeVisible();
  await activateWithKeyboard(revisionOne.getByRole("button", { name: "Restore" }));
  await expect(page.getByRole("status")).toContainText("restored as a new version");
  await expect(history.getByText("Revision 4")).toBeVisible();
  await inspectResponsiveAccessibility(page);

  const downloadPromise = page.waitForEvent("download");
  await activateWithKeyboard(page.getByRole("button", { name: "Export PDF" }));
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toBe("resume.pdf");
  const downloadPath = await download.path();
  expect(downloadPath).toBeTruthy();
  if (!downloadPath) throw new Error("PDF download did not produce a file");
  const pdfText = extractPdfText(downloadPath);
  expect(pdfText).toContain("Built ETL pipelines with Python");
  expect(pdfText).not.toContain("With Built data pipelines");
  await inspectResponsiveAccessibility(page);

  const finalResumeResponse = await page.request.get(`${apiBase}/resumes/${resume.id}`, {
    headers: { Authorization: `Bearer ${accessToken}` },
  });
  const finalResume = (await finalResumeResponse.json()) as { text: string };
  expect(finalResume.text).toBe(originalText);
  verifySourceHashes(resume.id, originalFileHash, originalTextHash);

  const otherEmail = `cowork-e2e-other-${randomUUID()}@example.test`;
  const otherRegistration = await page.request.post(`${apiBase}/auth/register`, {
    data: { email: otherEmail, password },
  });
  expect(otherRegistration.status()).toBe(201);
  const otherContext = await browser.newContext();
  const otherPage = await otherContext.newPage();
  await otherPage.goto(`${webBase}/login`);
  await otherPage.getByLabel("Email").fill(otherEmail);
  await otherPage.getByLabel("Password").fill(password);
  await otherPage.getByRole("button", { name: "Sign in" }).click();
  await expect(otherPage).toHaveURL(/\/cowork$/);
  const sessionId = new URL(page.url()).pathname.split("/").at(-1);
  await otherPage.goto(`${webBase}/cowork/${sessionId}`);
  await expect(otherPage.getByRole("heading", { name: "Comparison unavailable" })).toBeVisible();
  await otherContext.close();

  await page.getByRole("button", { name: "Revoke consent" }).click();
  const blockedSuggestions = await page.request.post(`${apiBase}/cowork/sessions/${sessionId}/suggestions`, {
    headers: { Authorization: `Bearer ${accessToken}` },
  });
  expect(blockedSuggestions.status()).toBe(409);
});

function extractPdfText(pdfPath: string): string {
  const python = process.env.PYTHON_FOR_E2E ?? process.env.PYTHON ?? "python";
  const result = spawnSync(
    python,
    ["-c", "import pymupdf,sys; d=pymupdf.open(sys.argv[1]); print('\\n'.join(p.get_text() for p in d))", pdfPath],
    { cwd: repoRoot, encoding: "utf8" },
  );
  expect(result.status, result.stderr).toBe(0);
  return result.stdout;
}

async function activateWithKeyboard(control: Locator): Promise<void> {
  await expect(control).toBeEnabled();
  await control.focus();
  await expect(control).toBeFocused();
  await expect(control).toBeVisible();
  await control.press("Enter");
}

async function inspectResponsiveAccessibility(page: Page): Promise<void> {
  for (const viewport of [{ width: 390, height: 844 }, { width: 768, height: 1024 }, { width: 1280, height: 900 }]) {
    await page.setViewportSize(viewport);
    await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    const result = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
      .analyze();
    expect(result.violations, `Axe violations at ${viewport.width}px`).toEqual([]);
  }
  await page.setViewportSize({ width: 1280, height: 900 });
}

function verifySourceHashes(resumeId: string, contentHash: string, textHash: string): void {
  if (!composeProject) throw new Error("E2E_PROJECT_NAME is required for isolated source verification");
  const result = spawnSync(
    "docker",
    [
      "compose", "-f", "docker-compose.yml", "-f", "docker-compose.e2e.yml",
      "--project-name", composeProject, "exec", "-T", "api", "python", "/e2e/verify_resume.py",
      resumeId, contentHash, textHash,
    ],
    { cwd: repoRoot, encoding: "utf8", env: process.env },
  );
  expect(result.status, result.stderr).toBe(0);
  expect(result.stdout).toContain("Original resume byte and parsed-text hashes are unchanged.");
}
