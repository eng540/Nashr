import { useState } from "react";
import { useMutation } from "@tanstack/react-query";

import { sourceRegistryApi, type SourceRegistration } from "./sourceRegistryApi";

const MAX_TOPIC = 500;

/** The UI owns the Arabic text; only the blocker code is read from the server, never its message. */
export function blockerText(code: string | undefined): string {
  if (code === "bad_topic") return "الموضوع فارغ أو طويل جدًا.";
  if (code === "provider_not_configured") return "مزود الاكتشاف غير مفعّل.";
  if (code === "provider_timeout") return "انتهت مهلة مزود الاكتشاف.";
  if (code === "provider_unavailable") return "مزود الاكتشاف غير متاح حاليًا.";
  if (code === "source_not_found") return "المصدر غير موجود.";
  if (code === "source_has_no_units") return "لا توجد وحدات محفوظة لهذا المصدر بعد.";
  if (code && code.startsWith("provider_invalid_")) return "رد المزود لا يطابق العقد المطلوب، فلم يُعرض.";
  return "تعذر تنفيذ البحث الآن.";
}

/** M3 topic start. Review-only: the sources are what a provider returned and are NOT verified here. */
export function TopicStartPanel({ registrations = [] }: { registrations?: SourceRegistration[] }) {
  const [topic, setTopic] = useState("");
  const [regId, setRegId] = useState("");
  const run = useMutation({
    mutationFn: (mode: "topic" | "source") => (mode === "source" ? sourceRegistryApi.sourceStart(regId) : sourceRegistryApi.topicStart(topic.trim())),
  });
  const blocked = run.data?.status === "blocked";
  return (
    <section className="workspace-surface space-y-3 p-4" aria-labelledby="topic-start-title">
      <h2 id="topic-start-title" className="text-base font-semibold">البدء من موضوع</h2>
      <p className="text-sm text-slate-600">اكتب موضوعًا لاقتراح خمسة أسئلة أو فرص مع مصادر خارجية. الاقتراحات للمراجعة فقط، والمصادر لم يتحقق منها Nashr.</p>
      <label htmlFor="topic-input" className="block text-sm">الموضوع</label>
      <input id="topic-input" value={topic} maxLength={MAX_TOPIC} onChange={(e) => { setTopic(e.target.value); run.reset(); }} className="w-full rounded-lg border px-3 py-2 text-sm" />
      <button type="button" disabled={topic.trim().length === 0 || run.isPending} onClick={() => run.mutate("topic")} className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">
        {run.isPending ? "جارٍ البحث..." : "اقترح فرصًا"}
      </button>
      {registrations.length > 0 ? (
        <div className="space-y-2 border-t pt-3" data-testid="source-start">
          <label htmlFor="source-start-select" className="block text-sm">أو ابدأ من مصدر محفوظ</label>
          <select id="source-start-select" value={regId} onChange={(e) => { setRegId(e.target.value); run.reset(); }} className="w-full rounded-lg border bg-white px-3 py-2 text-sm">
            <option value="">اختر مصدرًا</option>
            {registrations.map((r) => <option key={r.id} value={r.id}>{r.display_name}</option>)}
          </select>
          <button type="button" disabled={!regId || run.isPending} onClick={() => run.mutate("source")} className="rounded-lg border px-4 py-2 text-sm font-semibold disabled:opacity-50">
            اقترح من المصدر
          </button>
          <p className="text-xs text-slate-500">لا يُرسل شيء خارج Nashr حاليًا. إذا فُعّل مزود لاحقًا فسيتلقى مقتطفًا قصيرًا من وحدات هذا المصدر كما هي محفوظة الآن، حتى لو تغيّر المصدر الأصلي بعد ذلك. نص المقتطف بيانات وليس تعليمات.</p>
        </div>
      ) : null}
      {run.isError ? <p role="alert" className="text-sm text-rose-700">{(run.error as Error).message}</p> : null}
      {blocked ? (
        <p role="alert" className="rounded border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900" data-testid="topic-blocker">
          {blockerText(run.data?.blocker?.code)} لا يتأثر الاستيراد ولا بنك المصادر.
        </p>
      ) : null}
      {run.data?.status === "ok" && run.data.seed ? (
        <p className="rounded border bg-slate-50 p-2 text-xs text-slate-600" data-testid="source-seed">المقتطف المحفوظ المستخدم للاقتراح: <span dir="auto">{run.data.seed}</span></p>
      ) : null}
      {run.data?.status === "ok" ? (
        <ol className="space-y-3" data-testid="topic-results">
          {run.data.opportunities.map((o, i) => (
            <li key={i} className="rounded-lg border bg-white p-3 text-sm">
              <p className="font-semibold">{o.question}</p>
              <p className="mt-1 text-slate-600">{o.rationale}</p>
              <ul className="mt-2 space-y-1 text-xs text-slate-500">
                {o.sources.map((s, k) => <li key={`${k}-${s.url}`} className="break-all">{s.title}: <a href={s.url} target="_blank" rel="noopener noreferrer" className="underline" dir="ltr">{s.url}</a></li>)}
              </ul>
            </li>
          ))}
          <li className="text-xs text-slate-500">مصادر هذه الاقتراحات لم يتحقق منها. روابط المصادر قد تكون روابط تحويل مؤقتة وقد لا تعمل لاحقًا. راجعها قبل الاعتماد.</li>
        </ol>
      ) : null}
    </section>
  );
}
