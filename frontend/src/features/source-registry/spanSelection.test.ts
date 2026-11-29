import { describe, expect, it } from "vitest";
import { codePointLength, spanFromSelection } from "./spanSelection";

describe("spanFromSelection", () => {
  it("counts code points, not UTF-16 units (emoji before the selection)", () => {
    const t = "😀 نص مهم هنا";
    expect(codePointLength("😀")).toBe(1);
    const a = t.indexOf("نص");
    const r = spanFromSelection(t, a, t.length, 100, 4000);
    expect(r).toEqual({ start: 100 + 2, end: 100 + 2 + codePointLength("نص مهم هنا"), text: "نص مهم هنا" });
  });
  it("accepts reversed offsets and clamps", () => {
    const r = spanFromSelection("abcdef", 4, 1, 0, 10);
    expect(r).toEqual({ start: 1, end: 4, text: "bcd" });
    expect(spanFromSelection("abc", 0, 99, 0, 10)).toEqual({ start: 0, end: 3, text: "abc" });
  });
  it("rejects empty or whitespace-only and over-long selections", () => {
    expect(spanFromSelection("abc   def", 3, 6, 0, 10)).toEqual({ error: "empty" });
    expect(spanFromSelection("abc", 1, 1, 0, 10)).toEqual({ error: "empty" });
    expect(spanFromSelection("x".repeat(20), 0, 20, 0, 19)).toEqual({ error: "too_long" });
    expect("start" in spanFromSelection("x".repeat(20), 0, 20, 0, 20)).toBe(true);
  });
});
