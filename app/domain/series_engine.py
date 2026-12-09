"""Branching knowledge series (phase 2b of the publisher-agent vision).

Pure logic, no I/O, no persistence. One central idea becomes a tree:
central idea -> branches (series) -> episodes -> follow-up questions that
can seed new series. The four branches follow the reference doc's example
(before the decision, how to think about it, finding mistakes, case studies).

Guarantees:
- depth is capped (MAX_DEPTH = 3: idea, series, episode);
- episodes are checked against the bank AND each other with the phase 1
  novelty check; DUPLICATE episodes are dropped, never silently kept;
- episodes are skeletons: ``needs_sources`` is True and no fact is stated.
"""
from app.domain.idea_engine import AUDIENCES, _clean_topic
from app.domain.novelty import assess_novelty

MAX_DEPTH = 3
MAX_EPISODES_PER_BRANCH = 6

BRANCHES: dict[str, dict] = {
    "before_decision": dict(
        label="قبل القرار",
        episodes=(
            "ما الذي يجب معرفته قبل أي خطوة في «{topic}»؟",
            "ما الأسئلة التي تُطرح قبل التعاقد أو الشراء في «{topic}»؟",
            "ما الوثائق التي تُطلب وممن في «{topic}»؟",
        ),
    ),
    "decision_thinking": dict(
        label="التفكير في القرار",
        episodes=(
            "كيف يوازن المهندس بين الخيارات في «{topic}»؟",
            "ما معيار القرار الذي يُعلن قبل المقارنة في «{topic}»؟",
            "متى يكون التأجيل هو القرار الصحيح في «{topic}»؟",
        ),
    ),
    "finding_mistakes": dict(
        label="اكتشاف الأخطاء",
        episodes=(
            "ما العلامات المبكرة لخطأ في «{topic}»؟",
            "ما الخطأ الأكثر كلفة في «{topic}» ومن أين يبدأ؟",
            "كيف تراجع عملاً منجزاً في «{topic}» دون أن تعيده كله؟",
        ),
    ),
    "case_studies": dict(
        label="دراسة الحالات",
        episodes=(
            "حالة تُتبع خطوة بخطوة في «{topic}»: ما القرار وسببه؟",
            "حالة اختلف فيها قرار عن المعتاد في «{topic}»: لماذا؟",
            "ما الذي يتعلمه {aud} من حالة تعثرت في «{topic}»؟",
        ),
    ),
}
BRANCH_NAMES: tuple[str, ...] = tuple(BRANCHES)


def _followups(episode_title: str, topic: str) -> list[str]:
    """Each episode opens questions that can become new series."""
    return [
        f"ما الخطوة التالية بعد «{episode_title}»؟",
        f"ما الاستثناءات التي تغيّر الجواب في «{topic}»؟",
    ]


def build_series(
    central_idea: str,
    corpus: list[tuple[str, str]] | None = None,
    branches: list[str] | None = None,
    audience: str = "owner",
    episodes_per_branch: int = 3,
) -> dict:
    topic = _clean_topic(central_idea)
    if audience not in AUDIENCES:
        raise ValueError("جمهور غير معروف: " + str(audience))
    names = list(branches) if branches else list(BRANCH_NAMES)
    bad = [b for b in names if b not in BRANCHES]
    if bad:
        raise ValueError("فرع غير معروف: " + "، ".join(bad))
    per = max(1, min(int(episodes_per_branch), MAX_EPISODES_PER_BRANCH))
    corpus = list(corpus or [])
    kept_texts: list[tuple[str, str]] = []
    dropped = 0
    out_branches = []
    for name in names:
        spec = BRANCHES[name]
        eps = []
        for tpl in spec["episodes"][:per]:
            title = tpl.format(topic=topic, aud=AUDIENCES[audience])
            verdict = assess_novelty(title, corpus + kept_texts)
            if verdict.blocking:
                dropped += 1
                continue
            kept_texts.append((f"ep:{len(kept_texts)}", title))
            eps.append({
                "title": title, "novelty": verdict.verdict,
                "nearest_id": verdict.nearest_id,
                "opens_questions": _followups(title, topic),
                "needs_sources": True,
            })
        out_branches.append({"branch": name, "label": spec["label"], "episodes": eps})
    return {
        "central_idea": topic, "audience": audience, "depth": MAX_DEPTH,
        "branches": out_branches,
        "episode_count": sum(len(b["episodes"]) for b in out_branches),
        "dropped_duplicates": dropped, "persisted": False,
        "note": "خطة سلسلة فقط: لا حفظ ولا نشر؛ كل حلقة تحتاج مصدراً رسمياً قبل أن تصير مسودة.",
    }
