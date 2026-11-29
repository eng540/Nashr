import { test, expect } from "@playwright/test";

// Real backend journey (REAL_BACKEND_URL; isolated SQLite harness, FIXTURE text): save units over HTTP, open their
// source in the UI at 390px, then change the source and see the unit flagged instead of followed.
const BASE = process.env.REAL_BACKEND_URL;
test.skip(!BASE, "REAL_BACKEND_URL not set");
test.use({ baseURL: BASE });

test("units: open source with highlighted passage, then stale source is flagged", async ({ browser }) => {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, baseURL: BASE });
  const p = await ctx.newPage();
  const H = { origin: BASE! };
  const text = "مقدمة قصيرة عن الطاقة. الطاقة الشمسية تنمو بسرعة في المنطقة. خاتمة قصيرة بعد ذلك.";
  const reg = await (await ctx.request.post("/api/source-registrations", { headers: H, data: { connector_kind: "text", locator: "units-doc", display_name: "وثيقة الوحدات (تجريبية)" } })).json();
  const up = (body: string) => ctx.request.post(`/api/source-registrations/${reg.id}/upload`, { headers: H, multipart: { file: { name: "a.txt", mimeType: "text/plain", buffer: Buffer.from(body, "utf-8") } } });
  expect((await up(text)).status()).toBe(200);
  const items = await (await ctx.request.get("/__harness/items")).json();   // harness-only route
  const itemId = items.find((i: { external_id: string }) => i.external_id === "units-doc")?.id;
  expect(itemId).toBeTruthy();
  const s0 = text.indexOf("الطاقة الشمسية"), s1 = s0 + "الطاقة الشمسية تنمو بسرعة في المنطقة".length;
  const created = await ctx.request.post("/api/source-units", { headers: H, data: { item_id: itemId, unit_type: "fact", span_start: s0, span_end: s1 } });
  expect(created.status()).toBe(201);
  await p.goto("/source-registry");
  const card = p.getByTestId("unit-card").first();
  await expect(card).toContainText("حقيقة");
  await expect(card).toContainText("المصدر مطابق");
  await card.getByRole("button", { name: "فتح المصدر" }).click();
  const mark = p.getByTestId("opened-context").locator("mark");
  await expect(mark).toHaveText("الطاقة الشمسية تنمو بسرعة في المنطقة");
  await card.scrollIntoViewIfNeeded();
  await p.screenshot({ path: "/downloads/nashr-review/ui/real-units-open-source-mobile-390.png" });
  // the source changes: the unit is flagged, the new text is not followed
  expect((await up("نص جديد مختلف تماما عن السابق.")).status()).toBe(200);
  await p.reload();
  const card2 = p.getByTestId("unit-card").first();
  await expect(card2).toContainText("تغيّر المصدر بعد حفظ الوحدة");
  await card2.getByRole("button", { name: "فتح المصدر" }).click();
  await expect(p.getByTestId("saved-text")).toHaveText("الطاقة الشمسية تنمو بسرعة في المنطقة");
  await expect(p.getByTestId("opened-source")).not.toContainText("نص جديد");
  await card2.scrollIntoViewIfNeeded();
  await p.screenshot({ path: "/downloads/nashr-review/ui/real-units-stale-source-mobile-390.png" });
  await ctx.close();
});
