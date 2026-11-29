import { test, expect } from "@playwright/test";

// Real app on a DISPOSABLE PostgreSQL 14 (migrated to head by alembic), auth gate ON with a throwaway credential,
// real Chromium 390px, FIXTURE text. Proves: unauthenticated API and page are refused; after login, an 8000-code-point item
// is read in two windows (exact-end has_more=false), a unit is saved at the very end, listed, and its source opens.
const BASE = process.env.REAL_BACKEND_URL, PW = process.env.JOURNEY_AUTH_PW;
test.skip(!BASE || !PW, "REAL_BACKEND_URL / JOURNEY_AUTH_PW not set");
test.use({ baseURL: BASE });

test("auth-on + PG: refused when signed out, multi-window read to exact end, unit saved and source opened", async ({ browser }) => {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, baseURL: BASE });
  const p = await ctx.newPage();
  const H = { origin: BASE! };
  expect((await ctx.request.get("/api/source-items?registration_id=00000000-0000-0000-0000-000000000000")).status()).toBe(401);
  expect((await ctx.request.post("/api/source-units", { headers: H, data: {} })).status()).toBe(401);
  await p.goto("/source-registry");
  await expect(p).toHaveURL(/\/login/);
  // The session cookie is Secure (correct for the https deployment); Chromium will not store it from this plain-http
  // loopback server, so the harness logs in over HTTP and installs the same cookie value for the test origin.
  const login = await ctx.request.post("/api/auth/login", { form: { username: "admin", password: PW! }, maxRedirects: 0 });
  expect(login.status()).toBe(303);
  const wrong = await ctx.request.post("/api/auth/login", { form: { username: "admin", password: "wrong" }, maxRedirects: 0 });
  expect(wrong.status()).toBe(401);
  const sc = login.headersArray().find((h) => h.name.toLowerCase() === "set-cookie")!.value;
  const [nv] = sc.split(";"); const eq = nv.indexOf("=");
  await ctx.addCookies([{ name: nv.slice(0, eq), value: nv.slice(eq + 1), url: BASE! }]);
  const marker = "نهاية الوثيقة التجريبية.";
  const body = "😀" + "ن".repeat(8000 - 1 - [...marker].length) + marker;   // exactly 8000 code points
  expect([...body].length).toBe(8000);
  const reg = await (await ctx.request.post("/api/source-registrations", { headers: H, data: { connector_kind: "text", locator: "pg-doc", display_name: "وثيقة PG (تجريبية)" } })).json();
  const up = await ctx.request.post(`/api/source-registrations/${reg.id}/upload`, { headers: H, multipart: { file: { name: "a.txt", mimeType: "text/plain", buffer: Buffer.from(body, "utf-8") } } });
  expect(up.status()).toBe(200);
  const items = await (await ctx.request.get(`/api/source-items?registration_id=${reg.id}`)).json();
  expect(items.items[0].length).toBe(8000);   // SQL length(): characters on a UTF8 database (bytes on SQL_ASCII)
  await p.goto("/source-registry");
  const panel = p.getByRole("region", { name: "إنشاء وحدة من نص مصدر" });
  await panel.getByLabel("المصدر").selectOption({ label: "وثيقة PG (تجريبية)" });
  await panel.getByLabel("المادة").selectOption({ label: "وثيقة PG (تجريبية)" });
  await expect(panel).toContainText("الأحرف 1 إلى 4000 من 8000");
  await expect(panel.getByRole("button", { name: "الجزء السابق" })).toBeDisabled();
  await panel.getByRole("button", { name: "الجزء التالي" }).click();
  await expect(panel).toContainText("الأحرف 4001 إلى 8000 من 8000");
  await expect(panel.getByRole("button", { name: "الجزء التالي" })).toBeDisabled();   // exact end: has_more false
  await p.getByTestId("item-window").evaluate((el, n) => {
    const node = el.firstChild as Text; const i = node.data.indexOf(n);
    const r = document.createRange(); r.setStart(node, i); r.setEnd(node, i + n.length);
    const s = window.getSelection()!; s.removeAllRanges(); s.addRange(r);
    el.dispatchEvent(new MouseEvent("mouseup", { bubbles: true }));
  }, marker);
  await panel.getByLabel("نوع الوحدة").selectOption("evidence");
  await panel.getByRole("button", { name: "حفظ كوحدة" }).click();
  await expect(panel.getByRole("status").filter({ hasText: "حُفظت الوحدة" })).toBeVisible();
  const card = p.getByTestId("unit-card").first();
  await expect(card).toContainText(marker);
  await card.getByRole("button", { name: "فتح المصدر" }).click();
  await expect(p.getByTestId("opened-context")).toContainText(marker);
  await card.scrollIntoViewIfNeeded();
  await p.screenshot({ path: "/downloads/nashr-review/ui/real-pg-authon-end-window-390.png" });
});
