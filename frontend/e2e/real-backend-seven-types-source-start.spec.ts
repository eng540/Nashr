import { test, expect } from "@playwright/test";

// Real backend (REAL_BACKEND_URL, harness with HARNESS_FAKE_TOPIC_PROVIDER=1: FIXTURE provider, no network, no key), real Chromium 390px, FIXTURE text.
// 1) every one of the 7 unit types is saved through the UI and listed with its Arabic label and opened to its source.
// 2) source-start: the seed shown is the stored snapshot excerpt of the newest units; the source changing afterwards does not change it.
const BASE = process.env.REAL_BACKEND_URL;
test.skip(!BASE, "REAL_BACKEND_URL not set");
test.use({ baseURL: BASE });

const TYPES: [string, string, string][] = [
  ["fact", "حقيقة", "جملة رقم واحد عن الطاقة."], ["concept", "مفهوم", "جملة رقم اثنين عن الشبكة."], ["argument", "حجة", "جملة رقم ثلاثة عن التكلفة."],
  ["evidence", "دليل", "جملة رقم أربعة عن البيانات."], ["example", "مثال", "جملة رقم خمسة عن المنزل."], ["quote", "اقتباس", "جملة رقم ستة عن الخبير."], ["question", "سؤال", "جملة رقم سبعة عن المستقبل."],
];

test("seven unit types through the UI, then source-start shows the saved snapshot seed", async ({ browser }) => {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, baseURL: BASE });
  const p = await ctx.newPage();
  const H = { origin: BASE! };
  const text = "😀 " + TYPES.map((t) => t[2]).join(" ");
  const reg = await (await ctx.request.post("/api/source-registrations", { headers: H, data: { connector_kind: "text", locator: "seven-doc", display_name: "وثيقة الأنواع (تجريبية)" } })).json();
  const up = await ctx.request.post(`/api/source-registrations/${reg.id}/upload`, { headers: H, multipart: { file: { name: "a.txt", mimeType: "text/plain", buffer: Buffer.from(text, "utf-8") } } });
  expect(up.status()).toBe(200);
  await p.goto("/source-registry");
  const panel = p.getByRole("region", { name: "إنشاء وحدة من نص مصدر" });
  await panel.getByLabel("المصدر").selectOption({ label: "وثيقة الأنواع (تجريبية)" });
  await panel.getByLabel("المادة").selectOption({ label: "وثيقة الأنواع (تجريبية)" });
  await expect(p.getByTestId("item-window")).toContainText("جملة رقم سبعة");
  for (const [key, label, sentence] of TYPES) {
    await p.getByTestId("item-window").evaluate((el, n) => {
      const node = el.firstChild as Text; const i = node.data.indexOf(n);
      const r = document.createRange(); r.setStart(node, i); r.setEnd(node, i + n.length);
      const s = window.getSelection()!; s.removeAllRanges(); s.addRange(r);
      el.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
    }, sentence);
    await expect(p.getByTestId("picked-text")).toContainText(sentence);
    await panel.getByLabel("نوع الوحدة").selectOption(key);
    await panel.getByRole("button", { name: "حفظ كوحدة" }).click();
    await expect(panel.getByRole("status").filter({ hasText: "حُفظت الوحدة" })).toBeVisible();
    const card = p.getByTestId("unit-card").filter({ hasText: sentence });
    await expect(card).toHaveCount(1);
    await expect(card).toContainText(label);
    await p.waitForTimeout(1100);   // the SQLite harness stamps created_at to the second; newest-first order needs distinct stamps (PG now() has microseconds)
  }
  await expect(p.getByTestId("unit-card")).toHaveCount(7);
  const first = p.getByTestId("unit-card").filter({ hasText: TYPES[6][2] });
  await first.getByRole("button", { name: "فتح المصدر" }).click();
  await expect(p.getByTestId("opened-context")).toContainText(TYPES[6][2]);

  const start = p.getByTestId("source-start");
  await start.getByLabel("أو ابدأ من مصدر محفوظ").selectOption({ label: "وثيقة الأنواع (تجريبية)" });
  await expect(start).toContainText("لا يُرسل شيء خارج Nashr حاليًا");
  await start.getByRole("button", { name: "اقترح من المصدر" }).click();
  const seed = p.getByTestId("source-seed");
  await expect(seed).toContainText("وثيقة الأنواع");
  await expect(p.getByTestId("topic-results").locator(":scope > li")).toHaveCount(6);
  const seedText = (await seed.textContent())!;
  expect((seedText.match(/ \| /g) ?? []).length).toBe(4);            // five units, not seven
  expect(seedText).not.toContain("جملة رقم واحد");                   // the two oldest units are out
  expect(seedText).toContain("جملة رقم سبعة");
  // the source changes afterwards: the saved snapshot excerpt (and so the seed) is what the user sees, not the new text
  const changed = await ctx.request.post(`/api/source-registrations/${reg.id}/upload`, { headers: H, multipart: { file: { name: "a.txt", mimeType: "text/plain", buffer: Buffer.from("نص مختلف تماما بعد التغيير", "utf-8") } } });
  expect(changed.status()).toBe(200);
  await start.getByRole("button", { name: "اقترح من المصدر" }).click();
  await expect(p.getByTestId("source-seed")).toContainText("جملة رقم سبعة");
  await expect(p.getByTestId("source-seed")).not.toContainText("نص مختلف");
  // changing the source choice clears the previous results, so they cannot be read as belonging to another source
  await start.getByLabel("أو ابدأ من مصدر محفوظ").selectOption("");
  await expect(p.getByTestId("topic-results")).toHaveCount(0);
  await expect(p.getByTestId("source-seed")).toHaveCount(0);
  await start.getByLabel("أو ابدأ من مصدر محفوظ").selectOption({ label: "وثيقة الأنواع (تجريبية)" });
  await start.getByRole("button", { name: "اقترح من المصدر" }).click();
  await expect(p.getByTestId("source-seed")).toContainText("جملة رقم سبعة");
  await p.getByTestId("source-seed").scrollIntoViewIfNeeded();
  await p.screenshot({ path: "/downloads/nashr-review/ui/real-source-start-390.png" });
  await p.getByTestId("unit-card").first().scrollIntoViewIfNeeded();
  await p.screenshot({ path: "/downloads/nashr-review/ui/real-seven-types-390.png" });
});
