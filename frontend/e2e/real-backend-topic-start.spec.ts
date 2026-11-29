import { test, expect } from "@playwright/test";

// Real backend (REAL_BACKEND_URL, harness started with HARNESS_FAKE_TOPIC_PROVIDER=1): the provider is a FIXTURE, no network, no key.
// Shows five opportunities with sources, then a provider outage as an Arabic blocker with no internal detail.
const BASE = process.env.REAL_BACKEND_URL;
test.skip(!BASE, "REAL_BACKEND_URL not set");
test.use({ baseURL: BASE });

test("topic start: five fixture opportunities, then an outage blocker", async ({ browser }) => {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, baseURL: BASE });
  const p = await ctx.newPage();
  await p.goto("/source-registry");
  const panel = p.getByRole("region", { name: "البدء من موضوع" });
  await expect(panel.getByRole("button", { name: "اقترح فرصًا" })).toBeDisabled();
  await panel.getByLabel("الموضوع").fill("الطاقة المتجددة");
  await panel.getByRole("button", { name: "اقترح فرصًا" }).click();
  const res = p.getByTestId("topic-results");
  await expect(res.locator(":scope > li")).toHaveCount(6);   // 5 opportunities + the unverified-sources note
  await expect(res).toContainText("لم يتحقق منها");
  await res.scrollIntoViewIfNeeded();
  await p.screenshot({ path: "/downloads/nashr-review/ui/real-topic-start-390.png" });
  await panel.getByLabel("الموضوع").fill("تعطل");
  await panel.getByRole("button", { name: "اقترح فرصًا" }).click();
  const b = p.getByTestId("topic-blocker");
  await expect(b).toContainText("غير متاح حاليًا");
  await expect(b).not.toContainText("internal detail");
  await expect(p.getByTestId("topic-results")).toHaveCount(0);   // the blocker replaces the earlier results
  await b.scrollIntoViewIfNeeded();
  await p.screenshot({ path: "/downloads/nashr-review/ui/real-topic-blocker-390.png" });
});
