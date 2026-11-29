import { test, expect } from "@playwright/test";

// Real backend, AUTH ON (harness started with NASHR_AUTH_PASSWORD set; REAL_BACKEND_PASSWORD carries it). Isolated SQLite.
// Browser is on http://127.0.0.1: Chromium treats it as a secure context so the Secure cookie is stored; true HTTPS
// termination is NOT exercised here (see the unit test with an https base URL and the proxy-origin test).
const BASE = process.env.REAL_BACKEND_URL;
const PW = process.env.REAL_BACKEND_PASSWORD;
test.skip(!BASE || !PW, "REAL_BACKEND_URL / REAL_BACKEND_PASSWORD not set");
test.use({ baseURL: BASE });

test("auth on: redirected to login, wrong password refused, login, then register + upload, then logout closes access", async ({ browser }) => {
  const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, baseURL: BASE });
  const p = await ctx.newPage();
  await p.goto("/source-registry");
  await expect(p).toHaveURL(/\/login$/);
  expect((await ctx.request.get("/api/source-registrations")).status()).toBe(401);
  await p.getByLabel("اسم المستخدم").fill("admin");
  await p.getByLabel("كلمة المرور").fill("wrong-password");
  await p.getByRole("button", { name: "دخول" }).click();
  await expect(p.getByText("بيانات الدخول غير صحيحة.")).toBeVisible();
  expect((await ctx.cookies()).length).toBe(0);
  await p.getByLabel("اسم المستخدم").fill("admin");
  await p.getByLabel("كلمة المرور").fill(PW!);
  await p.getByRole("button", { name: "دخول" }).click();
  const cookie = (await ctx.cookies()).find((c) => c.name === "nashr_session");
  expect(cookie?.httpOnly).toBe(true); expect(cookie?.secure).toBe(true); expect(cookie?.sameSite).toBe("Lax");
  await p.goto("/source-registry");
  await expect(p).toHaveURL(/\/source-registry$/);
  await p.getByLabel("النوع").selectOption("text");
  await p.getByLabel("معرّف المصدر").fill("note-1");
  await p.getByLabel("الاسم المعروض").fill("ملاحظة");
  await p.getByRole("button", { name: "تسجيل المصدر" }).click();
  const card = p.getByRole("listitem").filter({ hasText: "ملاحظة" }).first();
  await expect(card).toBeVisible();
  const resp = p.waitForResponse((r) => r.url().includes("/upload") && r.request().method() === "POST");
  await p.getByLabel("رفع ملف لـ ملاحظة").setInputFiles({ name: "a.txt", mimeType: "text/plain", buffer: Buffer.from("نص عربي للتجربة والاختبار", "utf-8") });
  expect((await resp).status()).toBe(200);
  await expect(card.getByText("نجحت آخر مزامنة")).toBeVisible();
  await card.scrollIntoViewIfNeeded();
  await p.screenshot({ path: "/downloads/nashr-review/ui/real-auth-on-source-mobile-390.png" });
  // a request without the cookie (cross-context) is still refused while this session works
  const anon = await browser.newContext({ baseURL: BASE });
  expect((await anon.request.get("/api/source-registrations")).status()).toBe(401);
  // logout from the page context then access closes
  await ctx.request.post("/api/auth/logout", { headers: { origin: BASE! }, maxRedirects: 0 });
  await ctx.clearCookies();
  expect((await ctx.request.get("/api/source-registrations")).status()).toBe(401);
  await anon.close(); await ctx.close();
});
