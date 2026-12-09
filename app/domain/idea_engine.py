"""Idea generation engine (phase 2a of the publisher-agent vision).

Pure logic, no I/O, no paid services, no persistence. Given a topic it
decomposes the topic along audience / need / angle / level, keeps only the
combinations a rule table marks as meaningful (never a blind cross product),
and emits idea CANDIDATES. A candidate is a skeleton, not a claim:

- it carries the four engineer questions (decision, reason, mistake avoided,
  question before deciding) in neutral wording that asserts no fact;
- ``needs_sources`` is always True: an official source must be attached by a
  research step before it may become a DRAFT, and no regulatory or numeric
  statement is produced here;
- each candidate is checked against the existing bank and against the
  candidates already kept, using the phase 1 novelty check; DUPLICATE is
  dropped, REWORK / EXTENDS are kept with the verdict attached.

Sub-engines implemented now (8 of the 12 in the reference doc): questions,
risks, comparison, scenarios, decisions, gaps, problems, opportunities.
Not yet implemented: events, connections, experiments, knowledge.
"""
from dataclasses import dataclass, field

from app.domain.novelty import NoveltyVerdict, assess_novelty

AUDIENCES: dict[str, str] = {
    "owner": "مالك المشروع",
    "contractor": "المقاول",
    "site_engineer": "مهندس الموقع",
    "student": "طالب الهندسة",
    "buyer": "مشتري العقار",
}

LEVELS: tuple[str, ...] = ("مبتدئ", "متوسط", "متقدم")

# engine -> (Arabic label, weight, allowed audiences, level, title template,
#            reason template, mistake template, question template)
# Templates contain the topic only; they never state a fact about it.
_ENGINES: dict[str, dict] = {
    "questions": dict(
        label="الأسئلة", weight=1.0, level="مبتدئ",
        audiences=("owner", "buyer", "student", "contractor", "site_engineer"),
        title="ما الأسئلة التي يجب أن يطرحها {aud} قبل أي قرار في «{topic}»؟",
        reason="قرار متكرر عند {aud} في «{topic}» ويُتخذ غالباً دون أسئلة مرتبة.",
        mistake="اتخاذ القرار قبل معرفة ما يجب السؤال عنه.",
        question="ما أول سؤال لو أُجيب عنه تغيّر القرار في «{topic}»؟",
    ),
    "risks": dict(
        label="المخاطر", weight=1.1, level="متوسط",
        audiences=("owner", "contractor", "site_engineer", "buyer"),
        title="ما أكثر الأخطاء كلفةً التي يقع فيها {aud} في «{topic}» وكيف تُكتشف مبكراً؟",
        reason="كشف الخطأ قبل وقوعه أقل كلفة من إصلاحه عند {aud}؛ يلزم مصدر رسمي لكل خطأ يُذكر.",
        mistake="الاكتشاف المتأخر لخطأ في «{topic}».",
        question="ما العلامة المبكرة على أن «{topic}» يسير في الاتجاه الخاطئ؟",
    ),
    "comparison": dict(
        label="المقارنة", weight=0.9, level="متوسط",
        audiences=("owner", "contractor", "buyer", "student"),
        title="كيف يقارن {aud} بين الخيارات المتاحة في «{topic}» بمعيار واضح؟",
        reason="الاختيار بين بدائل في «{topic}» يحتاج معيار قرار معلناً عند {aud}.",
        mistake="المقارنة بمعيار غير معلن أو بمعلومة غير موثقة.",
        question="ما المعيار الذي سأحكم به قبل النظر في الخيارات؟",
    ),
    "scenarios": dict(
        label="السيناريوهات", weight=0.9, level="متقدم",
        audiences=("site_engineer", "contractor", "student"),
        title="ماذا يحدث لو تغيّر شرط واحد في «{topic}»؟ سيناريو يتتبعه {aud} خطوة بخطوة",
        reason="تتبع سيناريو يُظهر تفكير المهندس لا المعلومة وحدها؛ الأرقام تُؤخذ من مصدر رسمي.",
        mistake="تعميم حالة واحدة على كل الحالات في «{topic}».",
        question="ما الشرط الذي إن تغيّر انقلب القرار في «{topic}»؟",
    ),
    "decisions": dict(
        label="التفكير", weight=1.2, level="متوسط",
        audiences=("owner", "contractor", "site_engineer", "buyer"),
        title="كيف يفكر المهندس قبل أن يقرر في «{topic}»؟ القرار وسببه والخطأ الذي يتجنبه",
        reason="الفكرة المعتمدة تعرض القرار وسببه لا المعلومة فقط (هوية الناشر المعتمدة).",
        mistake="تقليد قرار دون فهم سببه في «{topic}».",
        question="لماذا اختار المهندس هذا القرار وما البديل الذي رفضه؟",
    ),
    "gaps": dict(
        label="الفجوات", weight=1.3, level="متوسط",
        audiences=("owner", "contractor", "site_engineer", "buyer", "student"),
        title="ما الذي لا يعرفه {aud} عن «{topic}» ولا يغطيه المحتوى الحالي؟",
        reason="موضوع ضعيف التغطية في بنك المحتوى الحالي؛ يحتاج بحثاً في مصدر رسمي قبل الإنتاج.",
        mistake="افتراض أن الموضوع مفهوم لأن أحداً لم يسأل عنه.",
        question="ما السؤال المتكرر في «{topic}» الذي لا جواب موثقاً له عندنا؟",
    ),
    "problems": dict(
        label="المشكلات", weight=1.0, level="متوسط",
        audiences=("owner", "contractor", "site_engineer"),
        title="ما المشكلة التي تظهر عادةً في «{topic}» وكيف يتعامل معها {aud}؟",
        reason="مشكلة متكررة عند {aud} تحتاج خطوات معالجة موثقة بمصدر.",
        mistake="معالجة العَرَض دون سببه في «{topic}».",
        question="ما سبب المشكلة قبل الحل في «{topic}»؟",
    ),
    "opportunities": dict(
        label="الفرص", weight=0.8, level="متقدم",
        audiences=("owner", "buyer", "contractor"),
        title="ما الفرصة التي قد يفوّتها {aud} في «{topic}» لأنه لم يسأل عنها؟",
        reason="فرصة معرفية غير مطروحة؛ لا يُذكر عائد أو رقم إلا بمصدر رسمي.",
        mistake="الاكتفاء بالمعتاد في «{topic}».",
        question="ما الخيار الذي لم أنظر فيه في «{topic}»؟",
    ),
}

ENGINE_NAMES: tuple[str, ...] = tuple(_ENGINES)
MAX_TOPIC_CHARS = 200
MAX_LIMIT = 40


@dataclass(frozen=True)
class IdeaCandidate:
    title: str
    engine: str
    engine_label: str
    audience: str
    level: str
    decision: str
    reason: str
    mistake_avoided: str
    question_before_deciding: str
    score: float
    novelty: dict = field(default_factory=dict)
    needs_sources: bool = True

    def as_dict(self) -> dict:
        return {
            "title": self.title, "engine": self.engine, "engine_label": self.engine_label,
            "audience": self.audience, "level": self.level,
            "idea_fields": {
                "reason": self.reason,
                "decision_criterion": self.decision,
                "mistake_avoided": self.mistake_avoided,
                "question_before_deciding": self.question_before_deciding,
            },
            "score": round(self.score, 3), "novelty": self.novelty,
            "needs_sources": self.needs_sources,
        }


def _clean_topic(topic: str) -> str:
    if not isinstance(topic, str) or not topic.strip():
        raise ValueError("الموضوع فارغ؛ أدخل موضوعاً لتوليد الأفكار.")
    topic = " ".join(topic.split())
    if len(topic) > MAX_TOPIC_CHARS:
        raise ValueError(f"الموضوع أطول من {MAX_TOPIC_CHARS} حرفاً.")
    return topic


def coverage(topic: str, corpus: list[tuple[str, str]]) -> float:
    """Share of corpus items that mention at least one topic word (0..1).
    Low coverage raises the score of the ``gaps`` engine."""
    words = [w for w in topic.split() if len(w) > 2]
    if not words or not corpus:
        return 0.0
    hits = sum(1 for _, t in corpus if any(w in (t or "") for w in words))
    return min(1.0, hits / max(5, len(corpus) * 0.05))


def _verdict_dict(v: NoveltyVerdict) -> dict:
    return {
        "verdict": v.verdict, "nearest_id": v.nearest_id, "scores": dict(v.scores),
        "note": v.note,
    }


def generate_ideas(
    topic: str,
    corpus: list[tuple[str, str]] | None = None,
    audiences: list[str] | None = None,
    engines: list[str] | None = None,
    limit: int = 12,
) -> dict:
    """Return ranked, de-duplicated idea candidates for a topic. Pure."""
    topic = _clean_topic(topic)
    corpus = list(corpus or [])
    limit = max(1, min(int(limit), MAX_LIMIT))
    aud_keys = list(audiences) if audiences else list(AUDIENCES)
    eng_keys = list(engines) if engines else list(ENGINE_NAMES)
    bad = [a for a in aud_keys if a not in AUDIENCES] + [e for e in eng_keys if e not in _ENGINES]
    if bad:
        raise ValueError("قيمة غير معروفة: " + "، ".join(bad))

    cov = coverage(topic, corpus)
    pool: list[IdeaCandidate] = []
    for ek in eng_keys:
        spec = _ENGINES[ek]
        for ak in aud_keys:
            if ak not in spec["audiences"]:
                continue  # not a meaningful combination
            fmt = dict(aud=AUDIENCES[ak], topic=topic)
            score = spec["weight"] + (0.5 * (1.0 - cov) if ek == "gaps" else 0.0)
            pool.append(IdeaCandidate(
                title=spec["title"].format(**fmt), engine=ek, engine_label=spec["label"],
                audience=ak, level=spec["level"],
                decision=f"قرار {AUDIENCES[ak]} في «{topic}»: " + spec["question"].format(**fmt),
                reason=spec["reason"].format(**fmt),
                mistake_avoided=spec["mistake"].format(**fmt),
                question_before_deciding=spec["question"].format(**fmt),
                score=score,
            ))
    considered = len(pool)
    pool.sort(key=lambda c: (-c.score, c.engine, c.audience))

    kept: list[IdeaCandidate] = []
    kept_texts: list[tuple[str, str]] = []
    dropped_duplicates = 0
    # Diversity: first pass allows one idea per engine, later passes relax the
    # cap, so the list is never eight variants of the top-scoring engine.
    per_engine: dict[str, int] = {}
    taken: set[int] = set()
    for cap in range(1, len(aud_keys) + 1):
        for idx, cand in enumerate(pool):
            if len(kept) >= limit:
                break
            if idx in taken or per_engine.get(cand.engine, 0) >= cap:
                continue
            taken.add(idx)
            text = f"{cand.title}\n{cand.question_before_deciding}"
            verdict = assess_novelty(text, corpus + kept_texts)
            if verdict.blocking:
                dropped_duplicates += 1
                continue
            per_engine[cand.engine] = per_engine.get(cand.engine, 0) + 1
            kept.append(IdeaCandidate(**{**cand.__dict__, "novelty": _verdict_dict(verdict)}))
            kept_texts.append((f"candidate:{len(kept)}", text))
    kept.sort(key=lambda c: -c.score)
    return {
        "topic": topic,
        "coverage_in_bank": round(cov, 3),
        "considered": considered,
        "dropped_duplicates": dropped_duplicates,
        "ideas": [c.as_dict() for c in kept],
        "persisted": False,
        "note": "مرشحات فقط: لا حفظ ولا نشر، وكل فكرة تحتاج مصدراً رسمياً قبل أن تصير مسودة.",
    }
