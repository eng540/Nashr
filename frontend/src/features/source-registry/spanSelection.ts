/** Server spans count characters as Unicode code points; the DOM counts UTF-16 units. Convert, never mix. */
export function codePointLength(s: string): number {
  let n = 0;
  for (const _ of s) n += 1;   // eslint-disable-line @typescript-eslint/no-unused-vars
  return n;
}

export type SpanPick = { start: number; end: number; text: string } | { error: "empty" | "too_long" };

/** utf16Start/utf16End are offsets inside the shown window text; windowOffset is the window's code-point offset in the item. */
export function spanFromSelection(windowText: string, utf16Start: number, utf16End: number, windowOffset: number, maxChars: number): SpanPick {
  const a = Math.max(0, Math.min(utf16Start, utf16End)), b = Math.min(windowText.length, Math.max(utf16Start, utf16End));
  const text = windowText.slice(a, b);
  if (!text.trim()) return { error: "empty" };
  const start = windowOffset + codePointLength(windowText.slice(0, a));
  const end = start + codePointLength(text);
  if (end - start > maxChars) return { error: "too_long" };
  return { start, end, text };
}
