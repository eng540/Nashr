import { test, expect } from "@playwright/test";

// Real backend journey (REAL_BACKEND_URL; isolated SQLite harness): register a transcript source, upload a real SRT,
// see the server-side result. No provider call, no transcription.
const BASE = process.env.REAL_BACKEND_URL;
test.skip(!BASE, "REAL_BACKEND_URL not set");
test.use({ baseURL: BASE });

test("transcript source: upload SRT through real HTTP and real backend", async ({ browser }) => {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, baseURL: BASE });
  const p = await ctx.newPage();
  await p.goto("/source-registry");
  await p.getByLabel("النوع").selectOption("transcript");
  await p.getByLabel("معرّف المصدر").fill("lesson-1");
  await p.getByLabel("الاسم المعروض").fill("درس مفرغ");
  await p.getByRole("button", { name: "تسجيل المصدر" }).click();
  const card = p.getByRole("listitem").filter({ hasText: "درس مفرغ" }).first();
  await expect(card).toBeVisible();
  const srt = "1\n00:00:01,000 --> 00:00:03,000\nمرحبا بكم في\n\n2\n00:00:03,000 --> 00:00:05,000\nدرس اليوم عن النشر.\n";
  const resp = p.waitForResponse((r) => r.url().includes("upload") && r.request().method() === "POST");
  await p.getByLabel("رفع ملف لـ درس مفرغ").setInputFiles({ name: "lesson.srt", mimeType: "text/plain", buffer: Buffer.from(srt, "utf-8") });
  const r = await resp;
  console.log("upload status", r.status());
  await p.waitForTimeout(800);
  await card.scrollIntoViewIfNeeded();
  await p.screenshot({ path: "/downloads/nashr-review/ui/real-transcript-mobile-390.png" });
  expect(r.status()).toBe(200);
  await ctx.close();
});
