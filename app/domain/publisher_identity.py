"""Nashr governing identity and idea fields (phase 1 of the publisher-agent vision).

Adopted by owner decision on 2026-12-08; see docs/nashr-publisher-vision-proposals.md
(permissions matrix section). This module pins the governing production identity —
how an engineer thinks before producing content — and the two idea fields every
knowledge unit / content idea can carry: ``reason`` (السبب) and
``decision_criterion`` (معيار القرار).

Pure data and validation, no I/O. The fields are stored inside the existing
``artifacts.metadata`` JSONB column (key ``idea_fields``) so phase 1 needs no
database migration; promoting them to columns is a separate, owner-approved step.
"""
from dataclasses import dataclass

# The four questions an engineer asks before producing a piece of content.
# Order matters: decision first, question last.
ENGINEER_QUESTIONS: tuple[tuple[str, str], ...] = (
    ("decision", "ما القرار الذي يساعد هذا المحتوى الجمهورَ على اتخاذه؟"),
    ("reason", "لماذا يستحق هذا الموضوع الإنتاج الآن؟ (السبب)"),
    ("mistake_avoided", "ما الخطأ الذي يتجنبه الجمهور بهذا المحتوى؟"),
    ("question_before_deciding", "ما السؤال الذي يجب أن يطرحه الجمهور قبل أن يقرر؟"),
)

IDENTITY_NAME = "nashr-engineer-publisher"

GOVERNING_PRINCIPLES: tuple[str, ...] = (
    "كل محتوى يخدم قراراً: لا ينتَج محتوى بلا قرار يعين عليه.",
    "السبب قبل الإنتاج: لكل فكرة سبب مسجل يبرر وجودها الآن.",
    "كشف الأخطاء قبل المعلومات: المحتوى يحمي الجمهور من خطأ مكلف قبل أن يعلّمه.",
    "السؤال قبل الإجابة: المحتوى يعلّم الجمهور ما يسأل عنه قبل أن يقرر.",
    "المصدر الرسمي أو لا ادعاء: الادعاءات الحساسة تُتحقق من مصادر رسمية فقط.",
)

MAX_IDEA_FIELD_CHARS = 1000

# JSONB metadata key on artifacts holding the two idea fields.
IDEA_FIELDS_KEY = "idea_fields"
REASON_FIELD = "reason"
DECISION_CRITERION_FIELD = "decision_criterion"


@dataclass(frozen=True)
class GoverningIdentity:
    name: str
    engineer_questions: tuple[tuple[str, str], ...]
    principles: tuple[str, ...]


def default_identity() -> GoverningIdentity:
    """The adopted governing identity for Nashr."""
    return GoverningIdentity(
        name=IDENTITY_NAME,
        engineer_questions=ENGINEER_QUESTIONS,
        principles=GOVERNING_PRINCIPLES,
    )


def _clean(value: object, field_label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_label} مطلوب ولا يمكن أن يكون فارغاً.")
    cleaned = value.strip()
    if len(cleaned) > MAX_IDEA_FIELD_CHARS:
        raise ValueError(f"{field_label} يتجاوز الحد الأقصى ({MAX_IDEA_FIELD_CHARS} حرفاً).")
    return cleaned


def validate_idea_fields(reason: object, decision_criterion: object) -> dict[str, str]:
    """Validate and normalize the two idea fields; raises ValueError in Arabic."""
    return {
        REASON_FIELD: _clean(reason, "حقل السبب"),
        DECISION_CRITERION_FIELD: _clean(decision_criterion, "حقل معيار القرار"),
    }


def idea_fields_from_metadata(metadata: dict | None) -> dict[str, str] | None:
    """Extract validated idea fields from artifact metadata, or None when absent."""
    raw = (metadata or {}).get(IDEA_FIELDS_KEY)
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("حقول الفكرة يجب أن تكون كائناً يحوي السبب ومعيار القرار.")
    return validate_idea_fields(raw.get(REASON_FIELD), raw.get(DECISION_CRITERION_FIELD))
