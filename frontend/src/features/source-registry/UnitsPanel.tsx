import { useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { sourceRegistryApi, type SourceOpen, type UnitRow } from "./sourceRegistryApi";

export const UNIT_TYPE_LABELS: Record<string, string> = {
  fact: "حقيقة", concept: "مفهوم", argument: "حجة", evidence: "دليل", example: "مثال", quote: "اقتباس", question: "سؤال",
};
export function unitTypeLabel(t: string): string {
  return UNIT_TYPE_LABELS[t] ?? t;
}
export const STATE_LABELS: Record<string, string> = {
  ok: "المصدر مطابق", source_changed: "تغيّر المصدر بعد حفظ الوحدة", source_missing: "المصدر غير موجود",
};
export function stateLabel(s: string): string {
  return STATE_LABELS[s] ?? "حالة غير معروفة";
}

function OpenedSource({ o }: { o: SourceOpen }) {
  return (
    <div className="mt-2 rounded border bg-slate-50 p-3 text-sm" data-testid="opened-source">
      <p className="text-xs text-slate-500">المصدر: {o.source_name ?? "غير معروف"} · {o.title}</p>
      {o.context ? (
        <p className="mt-2 whitespace-pre-wrap break-words leading-7" data-testid="opened-context">
          {o.context.truncated_before ? "… " : ""}{o.context.before}<mark className="rounded bg-amber-200 px-0.5">{o.context.span}</mark>{o.context.after}{o.context.truncated_after ? " …" : ""}
        </p>
      ) : (
        <div role="status" className="mt-2 space-y-1">
          <p className="text-rose-700">{o.state === "source_missing" ? "المصدر الأصلي لم يعد موجودًا، فلا يمكن عرض موضع الوحدة." : "تغيّر نص المصدر بعد حفظ الوحدة، فلا يُعرض موضعها في النص الجديد حتى لا يُظن أنها ما تزال مطابقة."}</p>
          <p className="text-xs text-slate-500">النص المحفوظ للوحدة:</p>
          <p className="whitespace-pre-wrap break-words rounded bg-white p-2" data-testid="saved-text">{o.saved_text}</p>
        </div>
      )}
    </div>
  );
}

function UnitCard({ u }: { u: UnitRow }) {
  const [open, setOpen] = useState(false);
  const q = useQuery({ queryKey: ["source-open", u.id], queryFn: () => sourceRegistryApi.openSource(u.id), enabled: open, staleTime: 0 });
  return (
    <li className="rounded-lg border bg-white p-3 text-sm" data-testid="unit-card">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-semibold">{unitTypeLabel(u.unit_type)}</span>
        <span className={`text-xs font-semibold ${u.state === "ok" ? "text-emerald-700" : "text-rose-700"}`}>{stateLabel(u.state)}</span>
      </div>
      <p className="mt-2 whitespace-pre-wrap break-words">{u.text}{u.text_truncated ? "…" : ""}</p>
      {u.text_truncated ? <p className="mt-1 text-xs text-slate-500">النص مقتطع في القائمة. افتح المصدر لرؤية السياق.</p> : null}
      <p className="mt-1 text-xs text-slate-500">المصدر: {u.source_name ?? "غير موجود"}</p>
      <button type="button" aria-expanded={open} onClick={() => (open ? setOpen(false) : setOpen(true))} className="mt-2 rounded-lg border px-3 py-2 text-xs font-semibold">
        {open ? "إخفاء المصدر" : "فتح المصدر"}
      </button>
      {open && q.isFetching ? <p role="status" className="mt-2 text-xs text-slate-500">جارٍ فتح المصدر...</p> : null}
      {open && q.isError ? <p role="alert" className="mt-2 text-xs text-rose-700">{(q.error as Error).message}</p> : null}
      {open && q.data ? <OpenedSource o={q.data} /> : null}
    </li>
  );
}

export function UnitsPanel() {
  const q = useQuery({ queryKey: ["source-units"], queryFn: sourceRegistryApi.units, staleTime: 0 });
  return (
    <section className="workspace-surface space-y-3 p-4" aria-labelledby="units-title">
      <h2 id="units-title" className="text-base font-semibold">وحدات معرفية محفوظة</h2>
      <p className="text-sm text-slate-600">مقاطع محفوظة من المصادر، لكل منها مرجع يفتح موضعها في مصدرها. لإنشاء وحدة جديدة استخدم القسم السابق.</p>
      {q.isError ? <p role="alert" className="text-sm text-rose-700">{(q.error as Error).message}</p> : null}
      {q.data && q.data.units.length === 0 ? <p className="text-sm text-slate-600">لا توجد وحدات محفوظة بعد.</p> : null}
      {q.data && q.data.truncated ? <p role="status" className="text-xs text-slate-500">يعرض أحدث {q.data.limit} وحدة فقط.</p> : null}
      <ul className="space-y-3">{q.data?.units.map((u) => <UnitCard key={u.id} u={u} />)}</ul>
    </section>
  );
}
