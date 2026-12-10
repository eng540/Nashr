import { useState, type FormEvent } from "react";
import { ApiError, post } from "../../shared/api/client";

const audiences: Record<string, string> = {
  owner: "مالك المشروع", contractor: "المقاول", site_engineer: "مهندس الموقع",
  student: "طالب الهندسة", buyer: "مشتري العقار",
};
const engines = {
  questions: "الأسئلة", risks: "المخاطر", comparison: "المقارنة", scenarios: "السيناريوهات",
  decisions: "التفكير", gaps: "الفجوات", problems: "المشكلات", opportunities: "الفرص",
};
const branches = {
  before_decision: "قبل القرار", decision_thinking: "التفكير في القرار",
  finding_mistakes: "اكتشاف الأخطاء", case_studies: "دراسة الحالات",
};
const noveltyLabel = (v: string) => novelty[v] ?? "غير محدد";
const novelty: Record<string, string> = { NOVEL: "جديدة", NEW: "جديدة", REWORK: "معالجة مختلفة", EXTENDS: "تكمّل محتوى سابقًا", DUPLICATE: "مكررة" };

type Idea = {
  title: string; engine: string; engine_label: string; audience: string; level: string;
  novelty: { verdict: string }; needs_sources: boolean;
  idea_fields: { decision_criterion: string; reason: string; mistake_avoided: string; question_before_deciding: string };
};
type Ideas = { topic: string; coverage_in_bank: number; dropped_duplicates: number; persisted: false; ideas: Idea[] };
type Episode = { title: string; novelty: string; opens_questions: string[]; needs_sources: boolean };
type Series = { central_idea: string; episode_count: number; dropped_duplicates: number; persisted: false;
  branches: { branch: string; label: string; episodes: Episode[] }[] };
type Result = { kind: "ideas"; data: Ideas } | { kind: "series"; data: Series };

type Suggestion = { name: string; url: string; excerpt: string; matched_terms: string[] };

// Read-only: asks for official-source suggestions on click. Nothing is attached or saved from here.
function SourceSuggestions({ query }: { query: string }) {
  const [state, setState] = useState<"idle" | "busy" | "failed" | "done">("idle");
  const [items, setItems] = useState<Suggestion[]>([]);
  async function load() {
    setState("busy");
    try {
      const data = await post<{ persisted: false; results: { suggestions: Suggestion[] }[] }>(
        "/api/publisher/sources/suggest", { queries: [query] });
      setItems(data.results[0]?.suggestions ?? []);
      setState("done");
    } catch { setState("failed"); }
  }
  return <div className="space-y-2 text-sm">
    <button type="button" disabled={state === "busy"} onClick={load} className="rounded-lg border border-slate-300 px-3 py-1">اقتراح مصادر رسمية</button>
    {state === "failed" && <p role="alert">تعذّر جلب الاقتراحات. لم يُحفظ شيء.</p>}
    {state === "done" && !items.length && <p>لا توجد مصادر رسمية مطابقة بين المصادر المزامنة. تبقى «تحتاج مصدرًا رسميًا».</p>}
    {state === "done" && !!items.length && <ul className="space-y-2" aria-label="مصادر رسمية مقترحة">{items.map(item => <li key={item.url}>
      <a className="break-all underline" href={item.url} target="_blank" rel="noreferrer noopener">{item.name}</a>
      <p className="text-slate-600">{item.excerpt}</p>
      <p className="text-slate-600">اقتراح للترتيب فقط وليس تحققًا؛ راجع المصدر قبل الاعتماد عليه.</p>
    </li>)}</ul>}
  </div>;
}

function Options({ values }: { values: Record<string, string> }) {
  return Object.entries(values).map(([value, label]) => <option key={value} value={value}>{label}</option>);
}

const fieldClass = "mt-1 w-full rounded-lg border border-slate-300 bg-white p-2 text-slate-900";

export function PublisherPreviewPage() {
  const [kind, setKind] = useState<"ideas" | "series">("ideas");
  const [topic, setTopic] = useState("");
  const [ideaAudience, setIdeaAudience] = useState("");
  const [seriesAudience, setSeriesAudience] = useState("owner");
  const [engine, setEngine] = useState("");
  const [branch, setBranch] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<"auth" | "invalid" | "failed" | null>(null);
  const [result, setResult] = useState<Result | null>(null);

  function clear() { setResult(null); setError(null); }

  async function preview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = topic.trim();
    if (!text || busy) return;
    clear();
    setBusy(true);
    try {
      if (kind === "ideas") {
        const data = await post<Ideas>("/api/publisher/ideas/preview", {
          topic: text, ...(ideaAudience && { audiences: [ideaAudience] }), ...(engine && { engines: [engine] }),
        });
        if (data.persisted !== false) throw new Error("Unexpected preview response");
        setResult({ kind, data });
      } else {
        const data = await post<Series>("/api/publisher/series/preview", {
          central_idea: text, audience: seriesAudience, ...(branch && { branches: [branch] }),
        });
        if (data.persisted !== false) throw new Error("Unexpected preview response");
        setResult({ kind, data });
      }
    } catch (cause) {
      setError(cause instanceof ApiError && cause.status === 401 ? "auth" :
        cause instanceof ApiError && cause.status === 422 ? "invalid" : "failed");
    } finally {
      setBusy(false);
    }
  }

  return <div className="space-y-5" dir="rtl">
    <section className="workspace-surface space-y-2 p-4 sm:p-6">
      <p className="text-sm text-slate-600">وكيل ناشر · معاينة فقط</p>
      <h1 className="text-2xl font-bold">معاينة الأفكار والسلاسل</h1>
      <p>استكشف أفكارًا أو خطّط لسلسلة. المعاينة لا تحفظ مسودة ولا تنشر شيئًا.</p>
    </section>
    <form onSubmit={preview} className="workspace-surface space-y-4 p-4 sm:p-6">
      <fieldset disabled={busy} className="grid min-w-0 gap-4 sm:grid-cols-2">
        <label>نوع المعاينة<select className={fieldClass} value={kind} onChange={e => { setKind(e.target.value === "series" ? "series" : "ideas"); clear(); }}>
          <option value="ideas">أفكار</option><option value="series">سلسلة</option>
        </select></label>
        <label>{kind === "ideas" ? "الموضوع" : "الفكرة المركزية"}<input className={fieldClass} value={topic} required maxLength={200}
          onChange={e => { setTopic(e.target.value); clear(); }} placeholder="مثال: شراء أرض للبناء" /></label>
        {kind === "ideas" ? <>
          <label>الجمهور<select className={fieldClass} value={ideaAudience} onChange={e => { setIdeaAudience(e.target.value); clear(); }}>
            <option value="">كل الجماهير</option><Options values={audiences} />
          </select></label>
          <label>محرك الأفكار<select className={fieldClass} value={engine} onChange={e => { setEngine(e.target.value); clear(); }}>
            <option value="">كل المحركات</option><Options values={engines} />
          </select></label>
        </> : <>
          <label>الجمهور<select className={fieldClass} value={seriesAudience} onChange={e => { setSeriesAudience(e.target.value); clear(); }}>
            <Options values={audiences} />
          </select></label>
          <label>فرع السلسلة<select className={fieldClass} value={branch} onChange={e => { setBranch(e.target.value); clear(); }}>
            <option value="">كل الفروع</option><Options values={branches} />
          </select></label>
        </>}
      </fieldset>
      <div className="flex flex-wrap gap-3">
        <button type="submit" disabled={busy || !topic.trim()} className="rounded-lg bg-emerald-800 px-4 py-2 text-white disabled:opacity-50">
          {kind === "ideas" ? "معاينة الأفكار" : "معاينة السلسلة"}
        </button>
        <button type="button" disabled aria-describedby="draft-disabled" className="cursor-not-allowed rounded-lg border border-slate-300 bg-slate-100 px-4 py-2 text-slate-600">حفظ كمسودة</button>
      </div>
      <p id="draft-disabled" className="text-sm text-slate-600">حفظ المسودات غير متاح من هذه الصفحة.</p>
    </form>
    {error && <p role="alert" className="workspace-surface p-4">{error === "auth" ? <>انتهت جلسة الدخول. <a className="underline" href="/login">سجّل الدخول</a> ثم أعد فتح المعاينة.</> :
      error === "invalid" ? "تعذر قبول المدخلات. راجع الموضوع والخيارات، ثم حاول مجددًا." : "تعذّر تحميل المعاينة. لم يُحفظ شيء. أعد المحاولة."}</p>}
    <div role="status" aria-live="polite">{busy ? "جارٍ إعداد المعاينة…" : result ? "المعاينة جاهزة. لم يُحفظ شيء." : ""}</div>
    {result?.kind === "ideas" && <section aria-label="نتائج الأفكار" className="space-y-3">
      <h2 className="break-words text-xl font-bold">أفكار: {result.data.topic}</h2>
      <p>مؤشر التغطية في البنك: {new Intl.NumberFormat("ar-SA", { style: "percent" }).format(result.data.coverage_in_bank)} · الأفكار المكررة المستبعدة: {result.data.dropped_duplicates}</p>
      {!result.data.ideas.length && <p className="workspace-surface p-4">لا توجد أفكار مطابقة. جرّب خيارات أخرى.</p>}
      <div className="grid gap-3 lg:grid-cols-2">{result.data.ideas.map((idea, index) => <article key={index} className="workspace-surface min-w-0 space-y-3 break-words p-4">
        <h3 className="font-bold">{idea.title}</h3>
        <p className="text-sm">{idea.engine_label} · {audiences[idea.audience] ?? idea.audience} · {idea.level} · {noveltyLabel(idea.novelty.verdict)}</p>
        <dl className="space-y-2 text-sm">
          <div><dt className="font-bold">معيار القرار</dt><dd>{idea.idea_fields.decision_criterion}</dd></div>
          <div><dt className="font-bold">لماذا تهم الفكرة؟</dt><dd>{idea.idea_fields.reason}</dd></div>
          <div><dt className="font-bold">الخطأ الذي تتجنبه</dt><dd>{idea.idea_fields.mistake_avoided}</dd></div>
          <div><dt className="font-bold">السؤال قبل اتخاذ القرار</dt><dd>{idea.idea_fields.question_before_deciding}</dd></div>
        </dl>
        {idea.needs_sources && <p className="text-sm text-amber-900">تحتاج مصدرًا رسميًا</p>}
        <SourceSuggestions query={idea.title} />
      </article>)}</div>
    </section>}
    {result?.kind === "series" && <section aria-label="نتائج السلسلة" className="space-y-3">
      <h2 className="break-words text-xl font-bold">سلسلة: {result.data.central_idea}</h2>
      <p>عدد الحلقات: {result.data.episode_count} · الحلقات المكررة المستبعدة: {result.data.dropped_duplicates}</p>
      {result.data.branches.map(item => <article key={item.branch} className="workspace-surface min-w-0 space-y-3 break-words p-4">
        <h3 className="text-lg font-bold">{item.label}</h3>
        {!item.episodes.length && <p>لا توجد حلقات جديدة في هذا الفرع.</p>}
        <ol className="list-decimal space-y-4 ps-5">{item.episodes.map((ep, index) => <li key={index}>
          <h4 className="font-bold">{ep.title}</h4>
          <p className="text-sm">{noveltyLabel(ep.novelty)}{ep.needs_sources ? " · تحتاج مصدرًا رسميًا" : ""}</p>
          <p className="mt-1 text-sm font-bold">أسئلة متابعة</p>
          <ul className="list-disc ps-5 text-sm">{ep.opens_questions.map((question, n) => <li key={n}>{question}</li>)}</ul>
        </li>)}</ol>
      </article>)}
    </section>}
  </div>;
}
