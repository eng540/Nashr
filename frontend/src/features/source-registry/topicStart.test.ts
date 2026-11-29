import { describe, expect, it } from "vitest";
import { blockerText } from "./TopicStartPanel";

describe("blockerText", () => {
  it("maps every known code to Arabic and ignores anything else", () => {
    for (const c of ["bad_topic", "provider_not_configured", "provider_timeout", "provider_unavailable", "provider_invalid_wrong_count", undefined, "x"]) {
      expect(blockerText(c)).toMatch(/[\u0600-\u06FF]/);
      expect(blockerText(c)).not.toMatch(/[A-Za-z]/);
    }
  });
});
