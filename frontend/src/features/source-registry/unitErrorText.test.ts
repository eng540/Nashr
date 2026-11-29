import { describe, expect, it } from "vitest";
import { unitErrorText } from "./sourceRegistryApi";

describe("unitErrorText", () => {
  it("shows the server's Arabic message", () => {
    expect(unitErrorText(422, { detail: { code: "X", message: "التركيب يحتاج مصدرين مختلفين." } })).toBe("التركيب يحتاج مصدرين مختلفين.");
  });
  it("never shows English or raw detail text", () => {
    expect(unitErrorText(500, { detail: { message: "Traceback: boom" } })).toBe("تعذر تنفيذ العملية.");
    expect(unitErrorText(422, { detail: [{ msg: "field required" }] })).toBe("تعذر تنفيذ العملية.");
    expect(unitErrorText(500, null)).toBe("تعذر تنفيذ العملية.");
  });
  it("maps auth and gate statuses to Arabic", () => {
    expect(unitErrorText(401, null)).toMatch(/[\u0600-\u06FF]/);
    expect(unitErrorText(403, null)).toMatch(/[\u0600-\u06FF]/);
    expect(unitErrorText(503, null)).toMatch(/[\u0600-\u06FF]/);
  });
});
