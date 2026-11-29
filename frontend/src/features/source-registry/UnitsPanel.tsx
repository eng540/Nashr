import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";

import { MAX_COMPOSE_UNITS, RELATION_KIND_LABELS, sourceRegistryApi, type SourceOpen, type UnitRow } from "./sourceRegistryApi";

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

function UnitCard({ u, order, onToggle, canAdd }: { u: UnitRow; order: number; onToggle: () => void; canAdd: boolean }) {
  const [open, setOpen] = useState(false);
  const q = useQuery({ queryKey: ["source-open", u.id], queryFn: () => sourceRegistryApi.openSource(u.id), enabled: open, staleTime: 0 });
  return (
    <li className="rounded-lg border bg-white p-3 text-sm" data-testid="unit-card">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-semibold">{unitTypeLabel(u.unit_type)}</span>
        <span className={`text-xs font-semibold ${u.state === "ok" ? "text-emerald-700" : "text-rose-700"}`}>{stateLabel(u.state)}</span>
      </div>
      <label className="mt-2 flex items-center gap-2 text-xs">
        <input type="checkbox" checked={order > 0} disabled={order === 0 && !canAdd} onChange={onToggle} />
        {order > 0 ? `محددة للتركيب أو الربط (رقم ${order})` : "تحديد للتركيب أو الربط"}
      </label>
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

function ComposeRelatePanel({ ids }: { ids: string[] }) {
  const [kind, setKind] = useState("supports");
  const compose = useMutation({ mutationFn: () => sourceRegistryApi.compose(ids) });
  const relate = useMutation({ mutationFn: () => sourceRegistryApi.relate({ from_unit_id: ids[0], to_unit_id: ids[1], kind }) });
  return (
    <div className="space-y-3 rounded-lg border bg-slate-50 p-3 text-sm" data-testid="compose-relate">
      <p>المحدد: {ids.length} من {MAX_COMPOSE_UNITS}. الترتيب هو ترتيب التحديد.</p>
      <div className="flex flex-wrap gap-2">
        <button type="button" disabled={ids.length < 3 || compose.isPending} onClick={() => compose.mutate()} className="rounded-lg border bg-white px-3 py-2 text-xs font-semibold disabled:opacity-50">تركيب مقتطف من ٣ وحدات أو أكثر</button>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <label className="text-xs" htmlFor="relation-kind">نوع العلاقة (من الأولى إلى الثانية)</label>
        <select id="relation-kind" value={kind} onChange={(e) => setKind(e.target.value)} className="rounded-lg border bg-white px-2 py-2 text-xs">
          {Object.entries(RELATION_KIND_LABELS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
        <button type="button" disabled={ids.length !== 2 || relate.isPending} onClick={() => relate.mutate()} className="rounded-lg border bg-white px-3 py-2 text-xs font-semibold disabled:opacity-50">حفظ العلاقة</button>
      </div>
      {relate.isError ? <p role="alert" className="text-xs text-rose-700">{(relate.error as Error).message}</p> : null}
      {relate.data ? <p role="status" className="text-xs text-emerald-700">حُفظت العلاقة{relate.data.cross_source ? " (بين مصدرين مختلفين)" : " (داخل المصدر نفسه)"}.</p> : null}
      {compose.isError ? <p role="alert" className="text-xs text-rose-700">{(compose.error as Error).message}</p> : null}
      {compose.data ? (
        <div className="space-y-2" data-testid="compose-result">
          <p className="text-xs text-slate-500">تركيب اقتباسي: نصوص الوحدات المحفوظة كما هي، دون توليد. {compose.data.unit_count} وحدات من {compose.data.source_count} مصادر.</p>
          <p className="whitespace-pre-wrap break-words rounded bg-white p-2 leading-7" data-testid="compose-answer">{compose.data.answer}</p>
          <ol className="space-y-1 text-xs text-slate-600">{compose.data.pieces.map((p) => <li key={p.unit_id}>[{p.n}] {p.reference.title}، من الحرف {p.reference.span_start} إلى {p.reference.span_end}</li>)}</ol>
        </div>
      ) : null}
    </div>
  );
}

export function UnitsPanel() {
  const [picked, setPicked] = useState<string[]>([]);
  const toggle = (id: string) => setPicked((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : cur.length < MAX_COMPOSE_UNITS ? [...cur, id] : cur));
  const q = useQuery({ queryKey: ["source-units"], queryFn: sourceRegistryApi.units, staleTime: 0 });
  return (
    <section className="workspace-surface space-y-3 p-4" aria-labelledby="units-title">
      <h2 id="units-title" className="text-base font-semibold">وحدات معرفية محفوظة</h2>
      <p className="text-sm text-slate-600">مقاطع محفوظة من المصادر، لكل منها مرجع يفتح موضعها في مصدرها. لإنشاء وحدة جديدة استخدم القسم السابق.</p>
      {q.isError ? <p role="alert" className="text-sm text-rose-700">{(q.error as Error).message}</p> : null}
      {q.data && q.data.units.length === 0 ? <p className="text-sm text-slate-600">لا توجد وحدات محفوظة بعد.</p> : null}
      {q.data && q.data.truncated ? <p role="status" className="text-xs text-slate-500">يعرض أحدث {q.data.limit} وحدة فقط.</p> : null}
      {picked.length > 0 ? <ComposeRelatePanel key={picked.join(",")} ids={picked} /> : null}
      <ul className="space-y-3">{q.data?.units.map((u) => <UnitCard key={u.id} u={u} order={picked.indexOf(u.id) + 1} onToggle={() => toggle(u.id)} canAdd={picked.length < MAX_COMPOSE_UNITS} />)}</ul>
    </section>
  );
}
