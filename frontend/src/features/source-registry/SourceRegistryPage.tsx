import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { PageHeader } from "../../shared/components/ui";
import { UnitsPanel } from "./UnitsPanel";
import { CreateUnitPanel } from "./CreateUnitPanel";
import { TopicStartPanel } from "./TopicStartPanel";
import { FILE_KINDS, URL_KINDS, reasonText, sourceRegistryApi, type SourceRegistration, type UnitCandidate, type CandidatesResponse } from "./sourceRegistryApi";

const KIND_LABELS: Record<string, string> = {
  rss: "تغذية RSS/Atom", web: "صفحة ويب", text: "ملف نصي", docx: "ملف Word", epub: "كتاب EPUB", transcript: "ترجمة أو تفريغ صوت/فيديو (SRT/VTT)",
};
const CHARSETS = [["", "UTF-8 (تلقائي)"], ["windows-1256", "Windows-1256 (عربي)"], ["iso8859-6", "ISO-8859-6 (عربي)"], ["utf-16", "UTF-16"]];

export function statusLabel(row: Pick<SourceRegistration, "last_sync_status">): string {
  if (row.last_sync_status === "SUCCESS") return "نجحت آخر مزامنة";
  if (row.last_sync_status === "FAILED") return "فشلت آخر مزامنة";
  return "لم تُشغَّل بعد";
}

/** Every label says "possible": these are unverified heuristic candidates for human review. */
export const CANDIDATE_LABELS: Record<string, string> = {
  duplicates: "تطابق شبه كامل محتمل",
  contradicts: "تعارض محتمل",
  extends: "امتداد محتمل",
  possibly_related: "ارتباط محتمل",
  polarity_conflict: "صياغة شبه متطابقة مع اختلاف في النفي",
};
export function candidateLabel(kind: string): string {
  return CANDIDATE_LABELS[kind] ?? "علاقة محتملة";
}

export const FINDING_LABELS: Record<string, string> = {
  recurring_question: "سؤال متكرر محتمل",
  question_needs_answer_review: "سؤال يحتاج مراجعة الإجابة (لم تُفحص الإجابة)",
};

function FindingsList({ d, names }: { d: NonNullable<CandidatesResponse["discovery"]>; names: Record<string, string> }) {
  return (
    <div className="space-y-2" data-testid="findings">
      <h3 className="text-sm font-semibold">أسئلة مرشحة للمراجعة</h3>
      <p role="status" className="text-sm text-slate-500">
        {d.findings.length === 0 ? "لا توجد أسئلة مرشحة ضمن ما فُحص." : `يعرض ${d.findings.length} عنصرًا للمراجعة من أصل ${d.coverage.findings_found} عنصرًا (السؤال الواحد قد يظهر مرتين: كسؤال متكرر وكسؤال يحتاج مراجعة)، مستخرجة من ${d.coverage.questions_used} سؤالًا فُحصت فقط. لم تُفحص الإجابات إطلاقًا، فلا يُستنتج أن سؤالًا بلا إجابة.`}
        {d.limits.units_capped || d.limits.questions_capped || d.limits.findings_capped ? " الفحص مقيّد بحدود للحماية، فقد لا يكون شاملًا." : ""}
      </p>
      <ul className="space-y-2">
        {d.findings.map((f) => (
          <li key={`${f.category}|${f.evidence.map((e) => e.unit_id).join(",")}`} className="rounded-lg border bg-white p-3 text-sm" data-testid="finding">
            <p className="font-semibold">{FINDING_LABELS[f.category] ?? "عنصر للمراجعة"}</p>
            <p className="mt-1">{f.summary}</p>
            <p className="mt-1 text-xs text-slate-500">
              المصادر: {Array.from(new Set(f.evidence.map((e) => names[e.registration_id] ?? "مصدر محذوف"))).join("، ")}
            </p>
          </li>
        ))}
      </ul>
    </div>
  );
}

function CandidatesPanel({ names }: { names: Record<string, string> }) {
  const [enabled, setEnabled] = useState(false);
  const q = useQuery({ queryKey: ["source-candidates"], queryFn: sourceRegistryApi.candidates, enabled, staleTime: 0 });
  return (
    <section className="workspace-surface space-y-3 p-4" aria-labelledby="source-candidates-title">
      <h2 id="source-candidates-title" className="text-base font-semibold">مرشحات للمراجعة البشرية</h2>
      <p className="text-sm text-slate-600">
        علاقات محتملة بين جمل من مصادر مختلفة، يولّدها تقدير آلي بسيط لم يُتحقق من دقته. كلها غير مؤكدة، ولا يُدمج أو يُنشر شيء تلقائيًا، وقد تظهر إنذارات كاذبة وتفوت علاقات حقيقية.
      </p>
      <button type="button" onClick={() => (enabled ? q.refetch() : setEnabled(true))} disabled={q.isFetching}
        className="rounded-lg border px-4 py-2 text-sm font-semibold disabled:opacity-50">
        {q.isFetching ? "جارٍ الفحص..." : enabled ? "إعادة الفحص" : "عرض المرشحات"}
      </button>
      {q.isError ? <p role="alert" className="text-sm text-rose-700">{(q.error as Error).message}</p> : null}
      {q.data ? (
        <div className="space-y-3">
          <p role="status" className="text-sm text-slate-500">
            {q.data.candidates.length === 0 ? "لا توجد مرشحات بين المصادر الحالية." : `يعرض ${q.data.candidates.length} مرشحًا. وُجد ${q.data.coverage.candidates_found} ضمن الأزواج التي فُحصت فقط (${q.data.unit_count} جملة)، وليس كل الاحتمالات.`}
            {q.data.truncated ? " الفحص مقيّد بحدود للحماية (عدد العناصر أو الجمل أو الأزواج أو النتائج)، فقد لا يكون شاملًا، وقد لا تُفحص كل المصادر." : ""}
          </p>
          <ul className="space-y-3">
            {q.data.candidates.slice(0, 50).map((c: UnitCandidate) => (
              <li key={`${c.evidence[0].unit_id}|${c.evidence[1].unit_id}`} className="rounded-lg border bg-white p-3 text-sm" data-testid="candidate">
                <p className="font-semibold">{candidateLabel(c.kind)} <span className="font-normal text-slate-500">· تشابه {Math.round(c.similarity * 100)}%</span></p>
                <div className="mt-2 grid gap-2 sm:grid-cols-2">
                  {c.evidence.map((e) => (
                    <blockquote key={e.unit_id} className="rounded border-r-4 border-slate-300 bg-slate-50 p-2">
                      <p>{e.text}</p>
                      <footer className="mt-1 text-xs text-slate-500">المصدر: {names[e.registration_id] ?? "مصدر محذوف"}</footer>
                    </blockquote>
                  ))}
                </div>
              </li>
            ))}
          </ul>
          {q.data.discovery ? <FindingsList d={q.data.discovery} names={names} /> : null}
        </div>
      ) : null}
    </section>
  );
}

function formatDate(value: string | null): string {
  if (!value) return "لم تُشغَّل";
  return new Intl.DateTimeFormat("ar-SA-u-nu-latn", { dateStyle: "medium", timeStyle: "short" }).format(new Date(value));
}

function Row({ row }: { row: SourceRegistration }) {
  const queryClient = useQueryClient();
  const fileInput = useRef<HTMLInputElement>(null);
  const [charset, setCharset] = useState("");
  const isUrl = (URL_KINDS as readonly string[]).includes(row.connector_kind);
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["source-registry"] });
  const sync = useMutation({ mutationFn: () => sourceRegistryApi.sync(row.id), onSettled: refresh });
  const upload = useMutation({
    mutationFn: (file: File) => sourceRegistryApi.upload(row.id, file, charset || undefined),
    onSettled: () => { refresh(); if (fileInput.current) fileInput.current.value = ""; },
  });
  const busy = sync.isPending || upload.isPending;
  const failed = row.last_sync_status === "FAILED";
  const requestError = (sync.error ?? upload.error) as Error | null;
  return (
    <li className="rounded-xl border bg-white p-4" data-testid={`source-row-${row.id}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h3 className="font-bold text-slate-900 break-words">{row.display_name}</h3>
          <p className="text-xs text-slate-500" dir="ltr" style={{ textAlign: "start", overflowWrap: "anywhere" }}>{row.locator}</p>
          <p className="mt-1 text-xs text-slate-500">{KIND_LABELS[row.connector_kind] ?? row.connector_kind}</p>
        </div>
        <span className={`rounded-full px-3 py-1 text-xs font-semibold ${failed ? "bg-rose-100 text-rose-800" : row.last_sync_status === "SUCCESS" ? "bg-emerald-100 text-emerald-800" : "bg-slate-100 text-slate-700"}`}>
          {statusLabel(row)}
        </span>
      </div>
      <dl className="mt-3 grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
        <div><dt className="text-xs text-slate-500">آخر مزامنة</dt><dd>{formatDate(row.last_sync_at)}</dd></div>
        <div><dt className="text-xs text-slate-500">العناصر المحفوظة</dt><dd>{row.item_count}</dd></div>
        <div><dt className="text-xs text-slate-500">اختفت من المصدر</dt><dd>{row.missing_upstream_count}</dd></div>
        <div><dt className="text-xs text-slate-500">إخفاقات متتالية</dt><dd>{row.consecutive_failures}</dd></div>
      </dl>
      {failed ? <p role="alert" className="mt-3 text-sm text-rose-700">{reasonText(row.last_error)} العناصر المحفوظة سابقًا لم تتغيّر.</p> : null}
      {row.missing_upstream_count > 0 ? <p className="mt-2 text-xs text-slate-600">العناصر التي اختفت من المصدر تبقى محفوظة ومعلَّمة، ولا تُحذف.</p> : null}
      {requestError ? <p role="alert" className="mt-3 text-sm text-rose-700">{requestError.message}</p> : null}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {isUrl ? (
          <button type="button" disabled={busy} onClick={() => sync.mutate()} className="rounded-lg border px-3 py-2 text-sm font-semibold disabled:opacity-50">
            {sync.isPending ? "جارٍ المزامنة..." : "مزامنة الآن"}
          </button>
        ) : (
          <>
            {row.connector_kind === "text" || row.connector_kind === "transcript" ? (
              <label className="text-sm">الترميز
                <select value={charset} onChange={(e) => setCharset(e.target.value)} className="mr-2 rounded-lg border bg-white p-2">
                  {CHARSETS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                </select>
              </label>
            ) : null}
            <label className={`cursor-pointer rounded-lg border px-3 py-2 text-sm font-semibold ${busy ? "opacity-50" : ""}`}>
              {upload.isPending ? "جارٍ الرفع..." : "اختيار ملف ورفعه"}
              <input ref={fileInput} type="file" aria-label={`رفع ملف لـ ${row.display_name}`} disabled={busy} className="sr-only"
                onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate(f); }} />
            </label>
          </>
        )}
      </div>
    </li>
  );
}

export function SourceRegistryPage() {
  const queryClient = useQueryClient();
  const [kind, setKind] = useState<string>("rss");
  const [locator, setLocator] = useState("");
  const [name, setName] = useState("");
  const list = useQuery({ queryKey: ["source-registry"], queryFn: sourceRegistryApi.list });
  const register = useMutation({
    mutationFn: () => sourceRegistryApi.register({ connector_kind: kind, locator: locator.trim(), display_name: name.trim() }),
    onSuccess: () => { setLocator(""); setName(""); queryClient.invalidateQueries({ queryKey: ["source-registry"] }); },
  });
  const isUrl = (URL_KINDS as readonly string[]).includes(kind);
  return (
    <section className="space-y-6" aria-labelledby="source-registry-title">
      <PageHeader eyebrow="المصادر" title="المصادر المتصلة"
        description="سجّل تغذية أو صفحة أو ملفًا، وتابع حالة كل مزامنة. لا يُنشر شيء من هذه الصفحة، والمزامنة يدوية فقط." />
      <form className="workspace-surface grid gap-3 p-4 sm:grid-cols-4" onSubmit={(e) => { e.preventDefault(); if (locator.trim()) register.mutate(); }}>
        <label className="text-sm">النوع
          <select value={kind} onChange={(e) => setKind(e.target.value)} className="mt-1 w-full rounded-lg border bg-white p-2">
            {[...URL_KINDS, ...FILE_KINDS].map((k) => <option key={k} value={k}>{KIND_LABELS[k]}</option>)}
          </select>
        </label>
        <label className="text-sm sm:col-span-2">{isUrl ? "الرابط العام" : "معرّف المصدر"}
          <input value={locator} onChange={(e) => setLocator(e.target.value)} dir={isUrl ? "ltr" : "auto"} required maxLength={2000}
            placeholder={isUrl ? "https://example.org/feed" : "اسم قصير ثابت للملف"} className="mt-1 w-full rounded-lg border bg-white p-2" />
        </label>
        <label className="text-sm">الاسم المعروض
          <input value={name} onChange={(e) => setName(e.target.value)} maxLength={300} className="mt-1 w-full rounded-lg border bg-white p-2" />
        </label>
        <div className="sm:col-span-4 flex flex-wrap items-center gap-3">
          <button type="submit" disabled={register.isPending || !locator.trim()} className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">
            {register.isPending ? "جارٍ التسجيل..." : "تسجيل المصدر"}
          </button>
          {register.isError ? <p role="alert" className="text-sm text-rose-700">{(register.error as Error).message}</p> : null}
        </div>
      </form>
      {list.isLoading ? <p role="status" className="text-sm text-slate-500">جارٍ تحميل المصادر...</p> : null}
      {list.isError ? (
        <div role="alert" className="text-sm text-rose-700">{(list.error as Error).message}
          <button type="button" onClick={() => list.refetch()} className="mr-3 rounded-lg border px-3 py-2">إعادة المحاولة</button></div>
      ) : null}
      {list.data && list.data.length === 0 ? <p className="text-sm text-slate-600">لا توجد مصادر متصلة بعد.</p> : null}
      <ul className="space-y-3">{list.data?.map((row) => <Row key={row.id} row={row} />)}</ul>
      {list.data && list.data.length > 0 ? <CreateUnitPanel registrations={list.data} /> : null}
      <UnitsPanel />
      <TopicStartPanel registrations={list.data ?? []} />
      {list.data && list.data.length > 0 ? (
        <CandidatesPanel names={Object.fromEntries(list.data.map((r) => [r.id, r.display_name]))} />
      ) : null}
    </section>
  );
}
