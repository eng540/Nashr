import { test, expect } from "@playwright/test";

// Real backend journey (REAL_BACKEND_URL; isolated SQLite harness, FIXTURE text, real HTTP, real Chromium 390px):
// pick a span in a stored item (text starts with an emoji to prove code-point offsets), save it as a unit, see it
// listed and open its source; then change the source under an open selection and see the save refused.
const BASE = process.env.REAL_BACKEND_URL;
test.skip(!BASE, "REAL_BACKEND_URL not set");
test.use({ baseURL: BASE });

async function selectText(p: import("@playwright/test").Page, needle: string) {
  await p.getByTestId("item-window").evaluate((el, n) => {
    const node = el.firstChild as Text; const i = node.data.indexOf(n);
    const r = document.createRange(); r.setStart(node, i); r.setEnd(node, i + n.length);
    const s = window.getSelection()!; s.removeAllRanges(); s.addRange(r);
    el.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
  }, needle);
}

test("create a unit by selecting text, then a changed source refuses the save", async ({ browser }) => {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, baseURL: BASE });
  const p = await ctx.newPage();
  const H = { origin: BASE! };
  const text = "😀 مقدمة قصيرة. الطاقة الشمسية تنمو بسرعة. خاتمة قصيرة.";
  const reg = await (await ctx.request.post("/api/source-registrations", { headers: H, data: { connector_kind: "text", locator: "create-doc", display_name: "وثيقة الإنشاء (تجريبية)" } })).json();
  const up = (body: string) => ctx.request.post(`/api/source-registrations/${reg.id}/upload`, { headers: H, multipart: { file: { name: "a.txt", mimeType: "text/plain", buffer: Buffer.from(body, "utf-8") } } });
  expect((await up(text)).status()).toBe(200);
  await p.goto("/source-registry");
  const panel = p.getByRole("region", { name: "إنشاء وحدة من نص مصدر" });
  await panel.getByLabel("المصدر").selectOption({ label: "وثيقة الإنشاء (تجريبية)" });
  await panel.getByLabel("المادة").selectOption({ label: "وثيقة الإنشاء (تجريبية)" });
  await expect(p.getByTestId("item-window")).toContainText("الطاقة الشمسية");
  await expect(panel).toContainText("الأحرف 1 إلى 54 من 54");   // code points, not UTF-16 units (emoji)
  await selectText(p, "الطاقة الشمسية تنمو بسرعة.");
  await expect(p.getByTestId("picked-text")).toContainText("الطاقة الشمسية تنمو بسرعة.");
  await panel.getByLabel("نوع الوحدة").selectOption("evidence");
  await panel.getByRole("button", { name: "حفظ كوحدة" }).click();
  await expect(panel.getByRole("status").filter({ hasText: "حُفظت الوحدة" })).toBeVisible();
  const card = p.getByTestId("unit-card").first();
  await expect(card).toContainText("دليل");
  await expect(card).toContainText("الطاقة الشمسية تنمو بسرعة.");
  await card.getByRole("button", { name: "فتح المصدر" }).click();
  await expect(p.getByTestId("opened-context").locator("mark")).toHaveText("الطاقة الشمسية تنمو بسرعة.");   // offsets are right past the emoji
  await panel.scrollIntoViewIfNeeded();
  await p.screenshot({ path: "/downloads/nashr-review/ui/real-unit-create-mobile-390.png" });
  // second selection, then the source changes before saving
  await selectText(p, "خاتمة قصيرة.");
  await expect(p.getByTestId("picked-text")).toContainText("خاتمة قصيرة.");
  expect((await up("😀 نص مختلف تماما. خاتمة قصيرة.")).status()).toBe(200);
  await panel.getByRole("button", { name: "حفظ كوحدة" }).click();
  await expect(panel.getByRole("alert")).toContainText("تغيّر نص المصدر منذ عرضه");
  await panel.scrollIntoViewIfNeeded();
  await p.screenshot({ path: "/downloads/nashr-review/ui/real-unit-create-refused-mobile-390.png" });
  const list = await (await ctx.request.get("/api/source-units")).json();
  expect(list.units.filter((u: { text: string }) => u.text === "خاتمة قصيرة.").length).toBe(0);
  await ctx.close();
});
