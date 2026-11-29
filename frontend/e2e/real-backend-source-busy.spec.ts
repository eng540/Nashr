import { test, expect } from "@playwright/test";

// Real backend journey (REAL_BACKEND_URL, server started with REAL_BACKEND_SLOW_FETCH=2.5): two browser pages
// press "sync" on the same source at the same time; the second must get SOURCE_BUSY, then recover.
const BASE = process.env.REAL_BACKEND_URL;
test.skip(!BASE, "REAL_BACKEND_URL not set");
test.use({ baseURL: BASE });

test("concurrent sync of one source: second page shows busy message, then recovers (real HTTP, real backend)", async ({ browser }) => {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, baseURL: BASE });
  const a = await ctx.newPage();
  const b = await ctx.newPage();
  await a.goto("/source-registry");
  await a.getByLabel("النوع").selectOption("rss");
  await a.getByLabel("الرابط العام").fill("https://example.org/feed.xml");
  await a.getByLabel("الاسم المعروض").fill("تغذية");
  await a.getByRole("button", { name: "تسجيل المصدر" }).click();
  await expect(a.getByRole("listitem").filter({ hasText: "تغذية" }).first()).toBeVisible();
  await b.goto("/source-registry");
  const cardB = b.getByRole("listitem").filter({ hasText: "تغذية" }).first();
  await expect(cardB).toBeVisible();
  const statuses: number[] = [];
  for (const p of [a, b]) p.on("response", (r) => { if (r.url().endsWith("/sync")) statuses.push(r.status()); });
  await a.getByRole("listitem").filter({ hasText: "تغذية" }).first().getByRole("button", { name: "مزامنة الآن" }).click();
  await expect(a.getByRole("button", { name: "جارٍ المزامنة..." })).toBeVisible();
  await cardB.getByRole("button", { name: "مزامنة الآن" }).click();
  await expect(cardB.getByRole("alert")).toContainText("تجري مزامنة أو رفع لهذا المصدر الآن");
  await expect(cardB.getByRole("alert")).not.toContainText("SOURCE_BUSY");
  await b.screenshot({ path: "/downloads/nashr-review/ui/real-source-busy-mobile-390.png" });   // viewport only
  await expect(a.getByText("نجحت آخر مزامنة")).toBeVisible({ timeout: 15000 });
  expect(statuses.sort()).toEqual([200, 409]);
  // recovery: the same source can be synced again from the page that was refused
  await cardB.getByRole("button", { name: "مزامنة الآن" }).click();
  await expect(b.getByRole("listitem").filter({ hasText: "تغذية" }).first().getByText("نجحت آخر مزامنة")).toBeVisible({ timeout: 15000 });
  expect(statuses.sort()).toEqual([200, 200, 409]);
  await ctx.close();
});
