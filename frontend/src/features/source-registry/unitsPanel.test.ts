import { describe, expect, it } from "vitest";
import { STATE_LABELS, UNIT_TYPE_LABELS, stateLabel, unitTypeLabel } from "./UnitsPanel";

describe("units panel labels", () => {
  it("covers the 7 base unit types and 3 reference states in Arabic, with safe fallbacks", () => {
    expect(Object.keys(UNIT_TYPE_LABELS).sort()).toEqual(["argument", "concept", "evidence", "example", "fact", "question", "quote"]);
    for (const l of [...Object.values(UNIT_TYPE_LABELS), ...Object.values(STATE_LABELS)]) expect(l).toMatch(/[\u0600-\u06FF]/);
    expect(Object.keys(STATE_LABELS).sort()).toEqual(["ok", "source_changed", "source_missing"]);
    expect(unitTypeLabel("custom_type")).toBe("custom_type");
    expect(stateLabel("zzz")).toBe("حالة غير معروفة");
  });
});
