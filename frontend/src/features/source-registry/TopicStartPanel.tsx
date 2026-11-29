import { useState } from "react";
import { useMutation } from "@tanstack/react-query";

import { sourceRegistryApi } from "./sourceRegistryApi";

const MAX_TOPIC = 500;

/** The UI owns the Arabic text; only the blocker code is read from the server, never its message. */
export function blockerText(code: string | undefined): string {
  if (code === "bad_topic") return "الموضوع فارغ أو طويل جدًا.";
  if (code === "provider_not_configured") return "مزود الاكتشاف غير مفعّل.";
  if (code === "provider_timeout") return "انتهت مهلة مزود الاكتشاف.";
  if (code === "provider_unavailable") return "مزود الاكتشاف غير متاح حاليًا.";
  if (code && code.startsWith("provider_invalid_")) return "رد المزود لا يطابق العقد المطلوب، فلم يُعرض.";
  return "تعذر تنفيذ البحث الآن.";
}

/** M3 topic start. Review-only: the sources are what a provider returned and are NOT verified here. */
export function TopicStartPanel() {
  const [topic, setTopic] = useState("");
  const run = useMutation({ mutationFn: () => sourceRegistryApi.topicStart(topic.trim()) });
  const blocked = run.data?.status === "blocked";
  return (
    <section className="workspace-surface space-y-3 p-4" aria-labelledby="topic-start-title">
      <h2 id="topic-start-title" className="text-base font-semibold">البدء من موضوع</h2>
      <p className="text-sm text-slate-600">اكتب موضوعًا لاقتراح خمسة أسئلة أو فرص مع مصادر خارجية. الاقتراحات للمراجعة فقط، والمصادر لم يتحقق منها Nashr.</p>
      <label htmlFor="topic-input" className="block text-sm">الموضوع</label>
      <input id="topic-input" value={topic} maxLength={MAX_TOPIC} onChange={(e) => setTopic(e.target.value)} className="w-full rounded-lg border px-3 py-2 text-sm" />
      <button type="button" disabled={topic.trim().length === 0 || run.isPending} onClick={() => run.mutate()} className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">
        {run.isPending ? "جارٍ البحث..." : "اقترح فرصًا"}
      </button>
      {run.isError ? <p role="alert" className="text-sm text-rose-700">{(run.error as Error).message}</p> : null}
      {blocked ? (
        <p role="alert" className="rounded border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900" data-testid="topic-blocker">
          {blockerText(run.data?.blocker?.code)} لا يتأثر الاستيراد ولا بنك المصادر.
        </p>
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
          <li className="text-xs text-slate-500">مصادر هذه الاقتراحات لم يتحقق منها. راجعها قبل الاعتماد.</li>
        </ol>
      ) : null}
    </section>
  );
}
