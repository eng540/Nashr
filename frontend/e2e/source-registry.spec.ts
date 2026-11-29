import { test, expect } from "@playwright/test";

const row = (o: Record<string, unknown>) => ({
  id: "r1", connector_kind: "rss", locator: "https://example.org/feed", display_name: "مدونة الاقتصاد الرقمي",
  active: true, last_sync_status: "NEVER_RUN", last_sync_at: null, last_error: null, last_error_message: null,
  consecutive_failures: 0, item_count: 0, missing_upstream_count: 0, ...o,
});

test("source registry shows per-source status, failures and actions", async ({ page }, info) => {
  let rows: Record<string, unknown>[] = [];
  const writes: string[] = [];
  await page.route("**/api/source-registrations**", async (route) => {
    const req = route.request();
    const p = new URL(req.url()).pathname;
    if (req.method() === "GET") return route.fulfill({ json: rows });
    writes.push(`${req.method()} ${p}`);
    if (p === "/api/source-registrations") {
      const body = req.postDataJSON();
      if (body.locator.includes("localhost")) return route.fulfill({ status: 422, json: { detail: { code: "URL_NOT_ALLOWED", message: "The address is not a public http(s) address that can be fetched." } } });
      rows = [row({ display_name: body.display_name || body.locator, locator: body.locator })];
      return route.fulfill({ status: 201, json: rows[0] });
    }
    if (p.endsWith("/sync")) {
      rows = [row({ last_sync_status: "SUCCESS", last_sync_at: "2026-11-29T13:50:00Z", item_count: 2, missing_upstream_count: 1 })];
      return route.fulfill({ json: { counts: { NEW: 2 }, ...rows[0] } });
    }
    throw Error("unexpected " + p);
  });
  await page.goto("/source-registry");
  await expect(page.getByText("لا توجد مصادر متصلة بعد.")).toBeVisible();
  await page.screenshot({ path: info.outputPath("source-registry-empty-desktop.png"), fullPage: true });

  await page.getByLabel("الرابط العام").fill("http://localhost/feed");
  await page.getByRole("button", { name: "تسجيل المصدر" }).click();
  await expect(page.getByRole("alert")).toContainText("ليس عنوان http(s) عامًّا");
  await expect(page.getByRole("alert")).not.toContainText("The address");

  await page.getByLabel("الرابط العام").fill("https://example.org/feed");
  await page.getByLabel("الاسم المعروض").fill("مدونة الاقتصاد الرقمي");
  await page.getByRole("button", { name: "تسجيل المصدر" }).click();
  const card = page.getByTestId("source-row-r1");
  await expect(card).toContainText("لم تُشغَّل بعد");

  await card.getByRole("button", { name: "مزامنة الآن" }).click();
  await expect(card).toContainText("نجحت آخر مزامنة");
  await expect(card).toContainText("اختفت من المصدر");
  await expect(card).toContainText("تبقى محفوظة ومعلَّمة");
  await page.screenshot({ path: info.outputPath("source-registry-success-desktop.png"), fullPage: true });

  // failed state keeps old items and shows the static reason, never raw text
  rows = [row({ last_sync_status: "FAILED", last_error: "FETCH_TIMEOUT", last_error_message: "The source took too long to respond.", consecutive_failures: 2, item_count: 2, last_sync_at: "2026-11-29T14:10:00Z" })];
  await page.reload();
  await expect(page.getByTestId("source-row-r1").getByRole("alert")).toContainText("العناصر المحفوظة سابقًا لم تتغيّر");
  await expect(page.getByTestId("source-row-r1").getByRole("alert")).toContainText("استغرق المصدر وقتًا طويلًا");
  await expect(page.getByTestId("source-row-r1")).not.toContainText("took too long");
  await expect(page.getByTestId("source-row-r1")).toContainText("فشلت آخر مزامنة");
  expect(writes).toEqual(["POST /api/source-registrations", "POST /api/source-registrations", "POST /api/source-registrations/r1/sync"]);

  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: info.outputPath("source-registry-desktop.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.screenshot({ path: info.outputPath("source-registry-mobile.png"), fullPage: true });
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth > document.documentElement.clientWidth + 1);
  expect(overflow).toBe(false);
});

test("file source upload shows server error without crashing", async ({ page }) => {
  await page.route("**/api/source-registrations**", async (route) => {
    const req = route.request();
    if (req.method() === "GET") return route.fulfill({ json: [row({ id: "t1", connector_kind: "text", locator: "note-1", display_name: "ملاحظة" })] });
    return route.fulfill({ status: 422, json: { detail: { code: "ENCODING_UNSUPPORTED", message: "The text encoding is unsupported or was not declared." } } });
  });
  await page.goto("/source-registry");
  await expect(page.getByText("اختيار ملف ورفعه")).toBeVisible();
  await page.getByLabel("رفع ملف لـ ملاحظة").setInputFiles({ name: "n.txt", mimeType: "text/plain", buffer: Buffer.from("نص") });
  await expect(page.getByTestId("source-row-t1").getByRole("alert")).toContainText("ترميز النص غير مدعوم أو لم يُحدَّد");
});

test("busy source (409 SOURCE_BUSY) shows Arabic wait message, not the 'already registered' text", async ({ page }) => {
  await page.route("**/api/source-registrations**", async (route) => {
    const req = route.request();
    if (req.method() === "GET") return route.fulfill({ json: [row({ id: "t1", connector_kind: "text", locator: "note-1", display_name: "ملاحظة" })] });
    return route.fulfill({ status: 409, json: { detail: { code: "SOURCE_BUSY" } } });
  });
  await page.goto("/source-registry");
  await page.getByLabel("رفع ملف لـ ملاحظة").setInputFiles({ name: "n.txt", mimeType: "text/plain", buffer: Buffer.from("نص") });
  const alert = page.getByTestId("source-row-t1").getByRole("alert");
  await expect(alert).toContainText("تجري مزامنة أو رفع لهذا المصدر الآن");
  await expect(alert).not.toContainText("مسجّل مسبقًا");
  await expect(alert).not.toContainText("SOURCE_BUSY");
});

test("transcript (SRT/VTT) source: Arabic label, encoding choice, upload and server reason code", async ({ page }) => {
  let uploaded = 0;
  await page.route("**/api/source-registrations**", async (route) => {
    const req = route.request();
    if (req.method() === "GET") return route.fulfill({ json: [row({ id: "v1", connector_kind: "transcript", locator: "lesson-1", display_name: "درس" })] });
    uploaded++;
    return route.fulfill({ status: 422, json: { detail: { code: "CONTENT_UNREADABLE" } } });
  });
  await page.goto("/source-registry");
  const card = page.getByTestId("source-row-v1");
  await expect(card).toContainText("ترجمة أو تفريغ صوت/فيديو (SRT/VTT)");
  await expect(card.getByLabel("الترميز")).toBeVisible();
  await page.getByLabel("رفع ملف لـ درس").setInputFiles({ name: "a.srt", mimeType: "text/plain", buffer: Buffer.from("x") });
  await expect(card.getByRole("alert")).toContainText("تعذّرت قراءة المحتوى");
  expect(uploaded).toBe(1);
});
