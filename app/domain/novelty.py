"""Semantic novelty check (phase 1 of the publisher-agent vision).

Before any content idea is approved, it is compared against the existing bank
on the five adopted dimensions: topic, question, angle, knowledge, value.
The dimensions are computed as documented text heuristics (no paid services,
no external calls):

- topic:     word-shingle Jaccard over the full normalized text.
- question:  Jaccard over question sentences only (sentences with "؟" or a
             leading Arabic question word) — do both pieces ask the same thing?
- angle:     Jaccard over the lead (first ~40 words) — same framing/opening?
- knowledge: Jaccard over factual tokens (digits, code references like SBC 304,
             measurements) — same facts, or new information?
- value:     Jaccard over advice sentences (imperative/warning markers) — same
             practical takeaway?

Verdicts: NOVEL, EXTENDS (one text subsumes the other), REWORK (same topic,
different angle — advisory), DUPLICATE (same topic and same question — blocks
approval). Only DUPLICATE blocks; the rest are recorded as advisory metadata.
Pure logic, no I/O.
"""
import re
from dataclasses import dataclass

from app.domain.knowledge_model import normalize, similarity

DIMENSIONS: tuple[str, ...] = ("topic", "question", "angle", "knowledge", "value")
VERDICTS: tuple[str, ...] = ("NOVEL", "EXTENDS", "REWORK", "DUPLICATE")

DUPLICATE_TOPIC_THRESHOLD = 0.9
DUPLICATE_QUESTION_THRESHOLD = 0.9
# Initial heuristic: same-topic/different-angle Arabic text typically scores
# 0.1-0.3 word-Jaccard; tune against the live bank before lowering further.
# REWORK is advisory only — the blocking gate stays at the DUPLICATE pair above.
REWORK_TOPIC_THRESHOLD = 0.12
EXTENDS_CONTAINMENT_THRESHOLD = 0.8

LEAD_WORDS = 40
NOVELTY_METADATA_KEY = "novelty"
NOVELTY_SCHEMA_VERSION = 1

_QUESTION_WORDS = ("كيف", "لماذا", "لماذ", "متى", "أين", "اين", "ماذا", "ما ", "هل", "كم ", "أي ", "اي ")
_FACTUAL_TOKEN = re.compile(r"\d|[A-Za-z]{2,}")
_ADVICE_MARKERS = ("تأكد", "تجنب", "لا ت", "افعل", "راجع", "اطلب", "احسب", "اقرأ", "انتبه", "اختبر", "وثّق", "وثق")


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"[.\n!؟?]+", text or "") if s.strip()]


def _question_text(text: str) -> str:
    out = []
    for s in _sentences(text):
        t = s.strip()
        if "؟" in s or "?" in s or any(t.startswith(w.strip()) for w in _QUESTION_WORDS):
            out.append(t)
    return " ".join(out)


def _lead_text(text: str) -> str:
    return " ".join((text or "").split()[:LEAD_WORDS])


def _factual_tokens(text: str) -> str:
    return " ".join(tok for tok in (text or "").split() if _FACTUAL_TOKEN.search(tok))


def _advice_text(text: str) -> str:
    return " ".join(s for s in _sentences(text) if any(m in s for m in _ADVICE_MARKERS))


def _jaccard(a: str, b: str) -> float:
    return similarity(a, b) if a.strip() and b.strip() else 0.0


def _containment(a: str, b: str) -> float:
    """Share of the smaller text's normalized words covered by the larger one."""
    wa, wb = set(normalize(a).split()), set(normalize(b).split())
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / min(len(wa), len(wb))


@dataclass(frozen=True)
class NoveltyVerdict:
    verdict: str
    scores: dict[str, float]
    nearest_id: str | None
    blocking: bool
    note: str

    def to_metadata(self, assessed_at: str) -> dict:
        return {
            "schema_version": NOVELTY_SCHEMA_VERSION,
            "verdict": self.verdict,
            "scores": self.scores,
            "nearest_id": self.nearest_id,
            "blocking": self.blocking,
            "note": self.note,
            "assessed_at": assessed_at,
        }


def _dimension_scores(candidate: str, existing: str) -> dict[str, float]:
    return {
        "topic": round(_jaccard(candidate, existing), 3),
        "question": round(_jaccard(_question_text(candidate), _question_text(existing)), 3),
        "angle": round(_jaccard(_lead_text(candidate), _lead_text(existing)), 3),
        "knowledge": round(_jaccard(_factual_tokens(candidate), _factual_tokens(existing)), 3),
        "value": round(_jaccard(_advice_text(candidate), _advice_text(existing)), 3),
    }


def assess_novelty(candidate_text: str, corpus: list[tuple[str, str]]) -> NoveltyVerdict:
    """Assess one candidate against (id, text) corpus entries. Pure, no I/O."""
    if not isinstance(candidate_text, str) or not candidate_text.strip():
        raise ValueError("النص المرشح فارغ؛ لا يمكن فحص الجِدة.")
    best_id: str | None = None
    best_topic = -1.0
    best_scores = {d: 0.0 for d in DIMENSIONS}
    best_containment = 0.0
    for item_id, text in corpus:
        if not isinstance(text, str) or not text.strip():
            continue
        scores = _dimension_scores(candidate_text, text)
        if scores["topic"] > best_topic:
            best_topic = scores["topic"]
            best_id = item_id
            best_scores = scores
            best_containment = _containment(candidate_text, text)
    if best_id is None:
        return NoveltyVerdict("NOVEL", best_scores, None, False, "لا يوجد محتوى قائم للمقارنة؛ الفكرة جديدة.")
    if best_scores["topic"] >= DUPLICATE_TOPIC_THRESHOLD and best_scores["question"] >= DUPLICATE_QUESTION_THRESHOLD:
        return NoveltyVerdict(
            "DUPLICATE", best_scores, best_id, True,
            "المادة تطابق مادة قائمة في الموضوع والسؤال؛ الاعتماد مرفوض حتى تغيير الزاوية أو إلغاء المكرر.",
        )
    if best_containment >= EXTENDS_CONTAINMENT_THRESHOLD and best_scores["topic"] >= REWORK_TOPIC_THRESHOLD:
        return NoveltyVerdict(
            "EXTENDS", best_scores, best_id, False,
            "المادة امتداد لمادة قائمة؛ تأكد أنها تضيف معرفة أو قيمة جديدة.",
        )
    if best_scores["topic"] >= REWORK_TOPIC_THRESHOLD:
        return NoveltyVerdict(
            "REWORK", best_scores, best_id, False,
            "نفس الموضوع بزاوية مختلفة؛ مقبول إن كانت الزاوية والقيمة مختلفتين فعلاً.",
        )
    return NoveltyVerdict("NOVEL", best_scores, best_id, False, "لا يوجد تشابه دلالي مؤثر مع المحتوى القائم.")
