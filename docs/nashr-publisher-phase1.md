# Nashr Publisher — Phase 1 (adopted 2026-12-08)

Owner decision "طبق ونفذ" (WhatsApp 2026-12-08) adopted the agent-publisher model
with the permissions matrix in docs/nashr-publisher-vision-proposals.md. Phase 1
ships three pieces, all without a database migration and without paid services:

## 1. Governing identity — `app/domain/publisher_identity.py`

How an engineer thinks before producing content. Every idea answers four
questions, in order: what **decision** it helps, the **reason** it deserves
production now, the **mistake** the audience avoids, and the **question** the
audience should ask before deciding. Five governing principles, including:
official source or no claim.

## 2. Idea fields: reason + decision criterion

`idea_fields.reason` and `idea_fields.decision_criterion` are stored inside the
existing `artifacts.metadata` JSONB (key `idea_fields`) — no schema change.
They are settable via the existing artifact update endpoint, validated
(non-empty, ≤1000 chars, Arabic errors), and surfaced in review payloads as
`idea_fields`. Not yet mandatory on approve: making them required is a policy
decision for the owner, since the existing bank has no such fields.

## 3. Semantic novelty check before approval — `app/domain/novelty.py`

Runs inside `GenericArtifactReviewService._validate_approval` for standalone
TEXT ideas (media, quizzes, platform variants and Telegram wrappers excluded).
Five dimensions as documented text heuristics: topic, question, angle,
knowledge, value. Verdicts: NOVEL / EXTENDS / REWORK (advisory, recorded in
`metadata.novelty` with scores and nearest bank item) / DUPLICATE (topic ≥ 0.9
AND question ≥ 0.9 → approval is rejected with an Arabic message). The REWORK
threshold (0.12) is an initial heuristic to be tuned against the live bank.
The corpus (TEXT drafts + approved items) is loaded once per review request.

## Limits kept

Publishing still requires owner approval per operation; no publishing code was
touched. Identity/policy changes need owner approval. No production migration
was added (deploy runs migrate.py, so none was included).
