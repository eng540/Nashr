import { expect, test } from "@playwright/test";

const topic = "شراء أرض للبناء";
const ideas = { topic, coverage_in_bank: 0.3, dropped_duplicates: 2, persisted: false, ideas: [{
  title: "ما الوثائق المطلوبة قبل شراء الأرض؟", engine: "questions", engine_label: "الأسئلة",
  audience: "buyer", level: "مبتدئ", novelty: { verdict: "NEW" }, needs_sources: true,
  idea_fields: { decision_criterion: "قارن البدائل", reason: "فهم المتطلبات", mistake_avoided: "الشراء قبل التحقق", question_before_deciding: "ماذا أراجع أولًا؟" },
}] };
const series = { central_idea: topic, episode_count: 1, dropped_duplicates: 0, persisted: false,
  branches: [{ branch: "before_decision", label: "قبل القرار", episodes: [{ title: "مراجعة وثائق الأرض", novelty: "NEW", opens_questions: ["من أين أطلب الوثائق؟"], needs_sources: true }] }],
};

test("renders both previews in RTL without any write request", async ({ page }, info) => {
  const requests: { path: string; body: unknown }[] = [];
  const unexpected: string[] = [];
  await page.route("**/*", route => {
    const path = new URL(route.request().url()).pathname;
    if (route.request().method() === "GET") return route.continue();
    if (route.request().method() === "POST" && ["/api/publisher/ideas/preview", "/api/publisher/series/preview"].includes(path)) {
      requests.push({ path, body: route.request().postDataJSON() });
      return route.fulfill({ json: path.includes("ideas") ? ideas : series });
    }
    unexpected.push(path);
    return route.abort();
  });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/publisher/preview");
  await expect(page.getByRole("heading", { name: "معاينة الأفكار والسلاسل" })).toBeVisible();
  expect(requests).toEqual([]);
  await expect(page.getByRole("button", { name: "حفظ كمسودة" })).toBeDisabled();
  await expect(page.getByRole("button", { name: "معاينة الأفكار" })).toBeDisabled();
  await page.getByRole("textbox", { name: "الموضوع" }).fill(topic);
  await page.getByLabel("الجمهور").selectOption("buyer");
  await page.getByLabel("محرك الأفكار").selectOption("questions");
  await page.getByRole("button", { name: "معاينة الأفكار" }).click();
  await expect(page.getByRole("region", { name: "نتائج الأفكار" })).toContainText("قارن البدائل");
  await expect(page.getByText("تحتاج مصدرًا رسميًا", { exact: true })).toBeVisible();
  await expect(page.getByText("الأفكار المكررة المستبعدة: 2", { exact: false })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBeTruthy();
  if (process.env.NASHR_PREVIEW_SCREENSHOTS) await page.screenshot({ path: info.outputPath("ideas-mobile.png"), fullPage: true });

  await page.setViewportSize({ width: 1280, height: 900 });
  await page.getByLabel("نوع المعاينة").selectOption("series");
  await expect(page.getByRole("region", { name: "نتائج الأفكار" })).toHaveCount(0);
  await page.getByLabel("فرع السلسلة").selectOption("before_decision");
  await page.getByRole("button", { name: "معاينة السلسلة" }).click();
  await expect(page.getByRole("region", { name: "نتائج السلسلة" })).toContainText("من أين أطلب الوثائق؟");
  await expect(page.getByRole("button", { name: "حفظ كمسودة" })).toBeDisabled();
  expect(requests).toEqual([
    { path: "/api/publisher/ideas/preview", body: { topic, audiences: ["buyer"], engines: ["questions"] } },
    { path: "/api/publisher/series/preview", body: { central_idea: topic, audience: "owner", branches: ["before_decision"] } },
  ]);
  expect(unexpected).toEqual([]);
  if (process.env.NASHR_PREVIEW_SCREENSHOTS) await page.screenshot({ path: info.outputPath("series-desktop.png"), fullPage: true });
});

test("handles an expired session and a preview with no matching ideas", async ({ page }) => {
  let expired = true;
  await page.route("**/api/publisher/ideas/preview", route => expired ? route.fulfill({ status: 401, json: {} }) :
    route.fulfill({ json: { ...ideas, ideas: [] } }));
  await page.goto("/publisher/preview");
  await page.getByRole("textbox", { name: "الموضوع" }).fill(topic);
  const preview = page.getByRole("button", { name: "معاينة الأفكار" });
  await preview.click();
  await expect(page.getByRole("alert").getByRole("link", { name: "سجّل الدخول" })).toHaveAttribute("href", "/login");
  await expect(page.getByRole("region", { name: "نتائج الأفكار" })).toHaveCount(0);
  expired = false;
  await preview.click();
  await expect(page.getByText("لا توجد أفكار مطابقة. جرّب خيارات أخرى.")).toBeVisible();
});

test("source suggestions are explicit, read-only and offer no attach", async ({ page }) => {
  const posts: string[] = [];
  await page.route("**/*", route => {
    const req = route.request(); const path = new URL(req.url()).pathname;
    if (req.method() === "GET") return route.continue();
    posts.push(path);
    if (path === "/api/publisher/ideas/preview") return route.fulfill({ json: { ...ideas, ideas: [{ ...ideas.ideas[0], novelty: { verdict: "NOVEL" } }] } });
    if (path === "/api/publisher/sources/suggest") return route.fulfill({ json: { persisted: false, results: [{ query: "q", suggestions: [
      { name: "الهيئة العامة للإحصاء", url: "https://www.gastat.gov.sa/x", excerpt: "رخص البناء", score: 0.9, matched_terms: ["رخص"] }] }] } });
    return route.abort();
  });
  await page.goto("/publisher/preview");
  await page.getByRole("textbox", { name: "الموضوع" }).fill(topic);
  await page.getByRole("button", { name: "معاينة الأفكار" }).click();
  await expect(page.getByText("جديدة", { exact: false })).toBeVisible();
  expect(posts).toEqual(["/api/publisher/ideas/preview"]);
  await page.getByRole("button", { name: "اقتراح مصادر رسمية" }).click();
  await expect(page.getByRole("list", { name: "مصادر رسمية مقترحة" })).toContainText("الهيئة العامة للإحصاء");
  await expect(page.getByRole("link", { name: "الهيئة العامة للإحصاء" })).toHaveAttribute("href", "https://www.gastat.gov.sa/x");
  await expect(page.getByRole("button", { name: /إرفاق|اعتماد/ })).toHaveCount(0);
  expect(posts).toEqual(["/api/publisher/ideas/preview", "/api/publisher/sources/suggest"]);
});
