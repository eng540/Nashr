import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { sourceRegistryApi, type SourceRegistration } from "./sourceRegistryApi";
import { codePointLength, spanFromSelection, type SpanPick } from "./spanSelection";
import { UNIT_TYPE_LABELS } from "./UnitsPanel";

/** Pick text inside a stored item and save it as a typed unit. The unit is created only from an explicit selection by a person. */
export function CreateUnitPanel({ registrations }: { registrations: SourceRegistration[] }) {
  const qc = useQueryClient();
  const [regId, setRegId] = useState("");
  const [itemId, setItemId] = useState("");
  const [offset, setOffset] = useState(0);
  const [type, setType] = useState("fact");
  const [pick, setPick] = useState<SpanPick | null>(null);
  const [saved, setSaved] = useState(false);
  const box = useRef<HTMLParagraphElement>(null);
  const items = useQuery({ queryKey: ["source-items", regId], queryFn: () => sourceRegistryApi.items(regId), enabled: !!regId, staleTime: 0 });
  const win = useQuery({ queryKey: ["source-window", itemId, offset], queryFn: () => sourceRegistryApi.itemWindow(itemId, offset), enabled: !!itemId, staleTime: 0 });
  const save = useMutation({
    mutationFn: () => {
      if (!win.data || !pick || "error" in pick) throw new Error("حدّد مقطعًا أولًا.");
      return sourceRegistryApi.createUnit({ item_id: itemId, unit_type: type, span_start: pick.start, span_end: pick.end, expected_sha256: win.data.content_sha256 });
    },
    onSuccess: () => { setSaved(true); setPick(null); qc.invalidateQueries({ queryKey: ["source-units"] }); },
  });

  function readSelection() {
    setSaved(false); save.reset();
    const sel = window.getSelection(); const el = box.current;
    if (!sel || sel.rangeCount === 0 || !el || !win.data || sel.isCollapsed) { setPick(null); return; }
    const r = sel.getRangeAt(0);
    if (!el.contains(r.startContainer) || !el.contains(r.endContainer)) { setPick(null); return; }
    const pre = document.createRange(); pre.selectNodeContents(el); pre.setEnd(r.startContainer, r.startOffset);
    const s = pre.toString().length;
    const e = s + r.toString().length;
    setPick(spanFromSelection(win.data.text, s, e, win.data.offset, win.data.max_unit_chars));
  }
  const reset = () => { setPick(null); setSaved(false); save.reset(); };
  const ok = pick && !("error" in pick) ? pick : null;
  return (
    <section className="workspace-surface space-y-3 p-4" aria-labelledby="create-unit-title">
      <h2 id="create-unit-title" className="text-base font-semibold">إنشاء وحدة من نص مصدر</h2>
      <p className="text-sm text-slate-600">اختر مصدرًا ومادة، ثم حدّد مقطعًا من النص بالمؤشر واحفظه بنوعه. لا تُنشأ الوحدات تلقائيًا، وتبقى كل وحدة مرتبطة بموضعها في مصدرها.</p>
      <label className="block text-sm">المصدر
        <select value={regId} onChange={(e) => { setRegId(e.target.value); setItemId(""); setOffset(0); reset(); }} className="mt-1 w-full rounded-lg border bg-white p-2">
          <option value="">اختر مصدرًا</option>
          {registrations.map((r) => <option key={r.id} value={r.id}>{r.display_name || r.locator}</option>)}
        </select>
      </label>
      {items.isError ? <p role="alert" className="text-sm text-rose-700">{(items.error as Error).message}</p> : null}
      {regId && items.data && items.data.items.length === 0 ? <p className="text-sm text-slate-600">لا توجد مواد محفوظة في هذا المصدر بعد.</p> : null}
      {items.data && items.data.items.length > 0 ? (
        <label className="block text-sm">المادة
          <select value={itemId} onChange={(e) => { setItemId(e.target.value); setOffset(0); reset(); }} className="mt-1 w-full rounded-lg border bg-white p-2">
            <option value="">اختر مادة</option>
            {items.data.items.map((i) => <option key={i.id} value={i.id}>{i.title || i.external_id}{i.missing_upstream ? " (اختفت من المصدر)" : ""}</option>)}
          </select>
        </label>
      ) : null}
      {win.isError ? <p role="alert" className="text-sm text-rose-700">{(win.error as Error).message}</p> : null}
      {win.data ? (
        <div className="space-y-2">
          {win.data.missing_upstream ? <p role="status" className="text-sm text-rose-700">هذه المادة اختفت من المصدر، فلا يمكن حفظ وحدات جديدة منها.</p> : null}
          <p className="text-xs text-slate-500">الأحرف {win.data.offset + 1} إلى {win.data.offset + codePointLength(win.data.text)} من {win.data.total}.</p>
          <p ref={box} onMouseUp={readSelection} onKeyUp={readSelection} onTouchEnd={() => setTimeout(readSelection, 50)} tabIndex={0} data-testid="item-window"
            className="max-h-72 overflow-auto whitespace-pre-wrap break-words rounded border bg-white p-3 text-sm leading-7">{win.data.text}</p>
          <div className="flex gap-2">
            <button type="button" disabled={!win.data.has_previous} onClick={() => { setOffset(Math.max(0, offset - 4000)); reset(); }} className="rounded-lg border px-3 py-2 text-xs font-semibold disabled:opacity-50">الجزء السابق</button>
            <button type="button" disabled={!win.data.has_more} onClick={() => { setOffset(offset + 4000); reset(); }} className="rounded-lg border px-3 py-2 text-xs font-semibold disabled:opacity-50">الجزء التالي</button>
          </div>
          {pick && "error" in pick ? <p role="alert" className="text-sm text-rose-700">{pick.error === "empty" ? "المقطع المحدد فارغ." : `المقطع أطول من ${win.data.max_unit_chars} حرفًا. حدّد مقطعًا أقصر.`}</p> : null}
          {ok ? <p className="rounded bg-amber-50 p-2 text-sm" data-testid="picked-text">المقطع المحدد ({ok.end - ok.start} حرفًا): {ok.text}</p> : null}
          <label className="block text-sm">نوع الوحدة
            <select value={type} onChange={(e) => setType(e.target.value)} className="mt-1 w-full rounded-lg border bg-white p-2">
              {Object.entries(UNIT_TYPE_LABELS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </select>
          </label>
          <button type="button" disabled={!ok || save.isPending || win.data.missing_upstream} onClick={() => save.mutate()}
            className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">{save.isPending ? "جارٍ الحفظ..." : "حفظ كوحدة"}</button>
          {save.isError ? <p role="alert" className="text-sm text-rose-700">{(save.error as Error).message}</p> : null}
          {saved ? <p role="status" className="text-sm text-emerald-700">حُفظت الوحدة، وتظهر في قائمة الوحدات.</p> : null}
        </div>
      ) : null}
    </section>
  );
}
