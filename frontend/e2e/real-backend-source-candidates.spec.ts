import { test, expect } from "@playwright/test";

// Real backend journey: needs REAL_BACKEND_URL (tests/harness/real_backend_sqlite.py serving the built SPA on isolated SQLite).
const BASE = process.env.REAL_BACKEND_URL;
test.skip(!BASE, "REAL_BACKEND_URL not set");
test.use({ baseURL: BASE });

const FILE_A = "الخرسانة المسلحة تحتاج معالجة بالماء لمدة سبعة ايام بعد الصب.\nأسعار النفط ترتفع قليلا في تعاملات اليوم مع توقعات بزيادة الطلب.\nكيف أسجل مصدرا جديدا للمزامنة الاسبوعية؟\n";
const FILE_B = "الخرسانة المسلحة لا تحتاج معالجة بالماء لمدة سبعة ايام بعد الصب.\nمحكمة التمييز الاردنية تصدق على حكم الاعدام بحق منفذي هجوم كنيسة حمود.\nكيف أسجل مصدرا جديدا للمزامنة الاسبوعية؟\n";

async function addSource(page: import("@playwright/test").Page, name: string, content: string) {
  await page.getByLabel("النوع").selectOption("text");
  await page.getByLabel("معرّف المصدر").fill(name);
  await page.getByLabel("الاسم المعروض").fill(name);
  await page.getByRole("button", { name: "تسجيل المصدر" }).click();
  const card = page.getByRole("listitem").filter({ hasText: name }).first();
  await expect(card).toBeVisible();
  await card.locator('input[type="file"]').setInputFiles({ name: `${name}.txt`, mimeType: "text/plain", buffer: Buffer.from(content, "utf8") });
  await expect(card.getByText("نجحت آخر مزامنة")).toBeVisible();
}

test("stored items -> candidates panel in the browser against the real backend", async ({ page }, info) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/source-registry");
  await addSource(page, "مصدر-أ", FILE_A);
  await addSource(page, "مصدر-ب", FILE_B);
  const calls: string[] = [];
  page.on("request", (r) => { if (r.url().includes("/api/source-registrations")) calls.push(`${r.method()} ${new URL(r.url()).pathname}`); });
  const panel = page.getByRole("region", { name: "مرشحات للمراجعة البشرية" });
  await panel.scrollIntoViewIfNeeded();
  await page.screenshot({ path: "/downloads/nashr-review/ui/real-candidates-mobile-1-before.png" });   // viewport only
  await panel.getByRole("button", { name: "عرض المرشحات" }).click();
  await expect(page.getByTestId("candidate").first()).toBeVisible();
  const texts = await page.getByTestId("candidate").allInnerTexts();
  expect(texts.some((t) => t.includes("صياغة شبه متطابقة مع اختلاف في النفي"))).toBeTruthy();
  const findings = await page.getByTestId("finding").allInnerTexts();
  expect(findings.some((t) => t.includes("سؤال متكرر محتمل") && t.includes("مصدر-أ") && t.includes("مصدر-ب"))).toBeTruthy();
  expect(findings.some((t) => t.includes("لم تُفحص الإجابة"))).toBeTruthy();
  await expect(page.getByText("لم تُفحص الإجابات إطلاقًا")).toBeVisible();
  expect(calls.every((c) => c.startsWith("GET ") || c === "GET /api/source-registrations/candidates")).toBeTruthy();
  await page.getByTestId("candidate").first().scrollIntoViewIfNeeded();
  await page.locator('input[type="file"]').last().focus();
  await page.keyboard.press("Tab");
  await page.screenshot({ path: "/downloads/nashr-review/ui/real-candidates-mobile-2-results-focus.png" }); // viewport only
  await page.getByTestId("findings").scrollIntoViewIfNeeded();
  await page.screenshot({ path: "/downloads/nashr-review/ui/real-findings-mobile-3.png" }); // viewport only
  console.log("CANDIDATES", JSON.stringify(texts.map((t) => t.split("\n")[0])));
});
