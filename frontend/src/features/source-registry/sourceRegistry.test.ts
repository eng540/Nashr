import { describe, expect, it } from "vitest";
import { CODE_MESSAGES, errorText, reasonText } from "./sourceRegistryApi";
import { CANDIDATE_LABELS, candidateLabel, statusLabel } from "./SourceRegistryPage";

describe("source registry helpers", () => {
  it("always returns Arabic and never shows backend English or other-page wording", () => {
    expect(errorText(401, { detail: "يلزم تسجيل دخول Nashr لتغيير الربط." })).toContain("الجلسة");
    expect(errorText(403, { detail: "الطلب يجب أن يبدأ من Nashr نفسه." })).toContain("Nashr");
    expect(errorText(409, { detail: { code: "SOURCE_BUSY" } })).toContain("تجري مزامنة");
    expect(errorText(409, { detail: "this source is already registered" })).toContain("مسجّل مسبقًا");
    expect(errorText(503, { detail: "source ingest is disabled until authentication is configured" })).toContain("المصادقة");
    expect(errorText(422, { detail: { code: "URL_NOT_ALLOWED", message: "english" } })).toContain("http(s)");
    expect(errorText(422, { detail: "unsupported connector_kind; supported: []" })).toContain("المدخلات");
    expect(errorText(413, null)).toContain("20");
    for (const code of Object.keys(CODE_MESSAGES)) expect(reasonText(code)).toMatch(/[\u0600-\u06FF]/);
    expect(reasonText("UNKNOWN_X")).toBe(CODE_MESSAGES.INTERNAL_ERROR);
  });
  it("labels statuses without raw codes", () => {
    expect(statusLabel({ last_sync_status: "NEVER_RUN" })).toBe("لم تُشغَّل بعد");
    expect(statusLabel({ last_sync_status: "FAILED" })).toBe("فشلت آخر مزامنة");
    expect(statusLabel({ last_sync_status: "SUCCESS" })).toBe("نجحت آخر مزامنة");
  });
  it("labels every candidate kind as a possibility, in Arabic, with a safe fallback", () => {
    for (const k of ["duplicates", "contradicts", "extends", "possibly_related", "polarity_conflict"]) {
      expect(CANDIDATE_LABELS[k]).toMatch(/[\u0600-\u06FF]/);
      expect(CANDIDATE_LABELS[k]).toMatch(/محتمل|اختلاف|شبه/);
    }
    expect(candidateLabel("brand_new_kind")).toBe("علاقة محتملة");
  });
});
