import { test, expect } from "@playwright/test";

// Real backend journey (REAL_BACKEND_URL; isolated SQLite harness, FIXTURE text, real HTTP, real Chromium 390px):
// units from two sources (one over the 600-char list cap), select them, compose (extractive), refused compose
// (one source only), save a relation. Fixture content, no quality claim.
const BASE = process.env.REAL_BACKEND_URL;
test.skip(!BASE, "REAL_BACKEND_URL not set");
test.use({ baseURL: BASE });

test("select units, compose, refuse single-source compose, relate", async ({ browser }) => {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, baseURL: BASE });
  const p = await ctx.newPage();
  const H = { origin: BASE! };
  const PW = process.env.JOURNEY_AUTH_PW;   // optional: auth-on server; log in over HTTP and install the cookie (Secure cookie is not stored by Chromium on plain http)
  if (PW) {
    const login = await ctx.request.post("/api/auth/login", { form: { username: "admin", password: PW }, maxRedirects: 0 });
    expect(login.status()).toBe(303);
    const [nv] = login.headersArray().find((h) => h.name.toLowerCase() === "set-cookie")!.value.split(";"); const eq = nv.indexOf("=");
    await ctx.addCookies([{ name: nv.slice(0, eq), value: nv.slice(eq + 1), url: BASE! }]);
  }
  async function source(name: string, body: string) {
    const reg = await (await ctx.request.post("/api/source-registrations", { headers: H, data: { connector_kind: "text", locator: name, display_name: name } })).json();
    const up = await ctx.request.post(`/api/source-registrations/${reg.id}/upload`, { headers: H, multipart: { file: { name: "a.txt", mimeType: "text/plain", buffer: Buffer.from(body, "utf-8") } } });
    expect(up.status()).toBe(200);
    const items = await (await ctx.request.get(`/api/source-items?registration_id=${reg.id}`)).json();
    return items.items[0].id as string;
  }
  const long = "جملة طويلة للاختبار. ".repeat(40);           // > 600 chars
  const t2 = "الطاقة الشمسية تنمو. ", t3 = "الرياح تنمو ايضا.";
  const TB = "التخزين يحد من التذبذب. الشبكة تحتاج مرونة.", B1 = "التخزين يحد من التذبذب.";
  const a = await source("مصدر أ (تجريبي)", `${long}${t2}${t3}`);
  const b = await source("مصدر ب (تجريبي)", TB);
  const mk = async (item: string, s: number, e: number, t = "fact") => {
    const r = await ctx.request.post("/api/source-units", { headers: H, data: { item_id: item, unit_type: t, span_start: s, span_end: e } });
    if (r.status() !== 201) throw new Error("BODY " + s + "-" + e + " " + (await r.text()));
    await new Promise((r2) => setTimeout(r2, 1100));   // distinct created_at so the newest-first order is deterministic
  };
  const L = [...long].length, L2 = L + [...t2].length;
  await mk(a, 0, L); await mk(a, L, L2 - 1); await mk(a, L2, L2 + [...t3].length);
  await mk(b, 0, [...B1].length); await mk(b, [...B1].length + 1, [...TB].length, "evidence");
  await p.goto("/source-registry");
  const cards = p.getByTestId("unit-card");
  await expect(cards).toHaveCount(5);
  await expect(p.getByText("النص مقتطع في القائمة. افتح المصدر لرؤية السياق.")).toHaveCount(1);
  await cards.nth(4).scrollIntoViewIfNeeded();
  await p.screenshot({ path: "/downloads/nashr-review/ui/real-unit-list-truncated-390.png" });
  // list is newest first: 0,1 = source B; 2,3,4 = source A
  const boxes = p.getByRole("checkbox");
  await boxes.nth(2).check(); await boxes.nth(3).check();
  await expect(p.getByRole("button", { name: "تركيب مقتطف من ٣ وحدات أو أكثر" })).toBeDisabled();
  await boxes.nth(4).check();                                          // three units, one source -> refused
  await p.getByRole("button", { name: "تركيب مقتطف من ٣ وحدات أو أكثر" }).click();
  await expect(p.getByRole("alert").filter({ hasText: "مصدرين مختلفين" })).toBeVisible();
  await p.getByTestId("compose-relate").scrollIntoViewIfNeeded();
  await p.screenshot({ path: "/downloads/nashr-review/ui/real-unit-compose-refused-390.png" });
  await boxes.nth(4).uncheck(); await boxes.nth(0).check();            // A,A,B -> two sources
  await p.getByRole("button", { name: "تركيب مقتطف من ٣ وحدات أو أكثر" }).click();
  const ans = p.getByTestId("compose-answer");
  await expect(ans).toContainText("[1]"); await expect(ans).toContainText("[3]");
  await p.getByTestId("compose-relate").scrollIntoViewIfNeeded();
  await p.screenshot({ path: "/downloads/nashr-review/ui/real-unit-compose-390.png" });
  await boxes.nth(3).uncheck();                                        // two selected: relate first -> second
  await p.getByLabel("نوع العلاقة (من الأولى إلى الثانية)").selectOption("supports");
  await p.getByRole("button", { name: "حفظ العلاقة" }).click();
  await expect(p.getByRole("status").filter({ hasText: "حُفظت العلاقة" })).toBeVisible();
  await p.getByRole("button", { name: "حفظ العلاقة" }).click();       // duplicate -> Arabic refusal
  await expect(p.getByRole("alert").filter({ hasText: "العلاقة موجودة" })).toBeVisible();
  await p.getByTestId("compose-relate").scrollIntoViewIfNeeded();
  await p.screenshot({ path: "/downloads/nashr-review/ui/real-unit-relation-390.png" });
});
