import { describe, expect, it } from "vitest";
import { errorText } from "./sourceRegistryApi";
import { statusLabel } from "./SourceRegistryPage";

describe("source registry helpers", () => {
  it("reads string, object and fallback error details", () => {
    expect(errorText(409, { detail: "مسجّل مسبقًا" })).toBe("مسجّل مسبقًا");
    expect(errorText(422, { detail: { code: "URL_NOT_ALLOWED", message: "عنوان غير مسموح" } })).toBe("عنوان غير مسموح");
    expect(errorText(422, { detail: [{ loc: ["body"], msg: "x" }] })).toBe("تعذر تنفيذ العملية.");
    expect(errorText(503, null)).toContain("المصادقة");
    expect(errorText(401, null)).toContain("الجلسة");
  });
  it("labels statuses without raw codes", () => {
    expect(statusLabel({ last_sync_status: "NEVER_RUN" })).toBe("لم تُشغَّل بعد");
    expect(statusLabel({ last_sync_status: "FAILED" })).toBe("فشلت آخر مزامنة");
    expect(statusLabel({ last_sync_status: "SUCCESS" })).toBe("نجحت آخر مزامنة");
  });
});
