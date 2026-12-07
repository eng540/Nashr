"""Batch re-grounding of content-bank artifacts. Offline plan + fail-closed writer.

Design: docs/design/content-regrounding-sync-ux.md. This module holds no SQL,
no HTTP and no clock: artifacts, sources and checked_at are injected, and the
actual PATCH goes through an injected writer. The live wiring (list DRAFT
artifacts, PATCH metadata) is a separate, owner-gated step.

Discipline, same as the audited bulk writes:
- re-fetch before write is the writer's job; the runner pins expected_updated_at
  so a changed artifact is a conflict, not an overwrite;
- idempotent skip when the stored grounding payload is unchanged apart from
  checked_at;
- fail-closed: the first writer failure or conflict stops the batch;
- only DRAFT artifacts are written. Anything else (APPROVED/REJECTED) is
  report_only, because the artifacts API refuses edits to them (409, observed).
- the checker only flags. Editorial status, content and review state are never
  touched here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Protocol

from app.domain.content_regrounding import artifact_grounding_payload

WRITE = "write"
SKIP_UNCHANGED = "skip_unchanged"
SKIP_NO_CLAIMS = "skip_no_claims"
REPORT_ONLY = "report_only"


@dataclass(frozen=True)
class ArtifactView:
    """What the runner needs from one artifact. The live reader fills this."""

    id: Any
    content: str | None
    editorial_status: str | None
    metadata: dict[str, Any] | None
    updated_at: str


@dataclass(frozen=True)
class PlannedAction:
    artifact_id: Any
    action: str
    payload: dict | None = None
    expected_updated_at: str = ""


class GroundingWriter(Protocol):
    """Live writer contract: re-fetch, check version, patch metadata.grounding,
    read back byte-exact. Returns True only when the verified write landed."""

    def __call__(self, artifact_id: Any, *, expected_updated_at: str, payload: dict) -> bool: ...


@dataclass(frozen=True)
class RegroundingReport:
    total: int = 0
    written: int = 0
    skipped_unchanged: int = 0
    skipped_no_claims: int = 0
    report_only: int = 0
    stopped_at: Any = None
    error: str = ""
    actions: tuple[PlannedAction, ...] = field(default_factory=tuple)


def merge_grounding(metadata: dict[str, Any] | None, payload: dict) -> dict[str, Any]:
    """Return metadata with only the grounding key replaced. Other keys survive."""
    merged = dict(metadata or {})
    merged["grounding"] = payload
    return merged


def _same_payload(stored: dict | None, new: dict) -> bool:
    """Idempotency: same checker version, verdict and claims; checked_at excluded."""
    if not isinstance(stored, dict):
        return False
    strip = lambda p: {k: v for k, v in p.items() if k not in ("checked_at",)}
    return strip(stored) == strip(new)


def plan_regrounding(
    artifacts: list[ArtifactView],
    sources: dict[str, str],
    *,
    checked_at: str,
) -> list[PlannedAction]:
    """Decide per artifact what a run would do, without writing anything."""
    actions: list[PlannedAction] = []
    for art in artifacts:
        payload = artifact_grounding_payload(art.content or "", sources, checked_at=checked_at)
        if art.editorial_status != "DRAFT":
            actions.append(PlannedAction(art.id, REPORT_ONLY, payload, art.updated_at))
            continue
        stored = (art.metadata or {}).get("grounding")
        # No claim candidates and nothing stored before: nothing to say, skip.
        # (With no usable sources the payload verdict is unchecked, so decide on claims, not the verdict.)
        if not payload["claims"] and stored is None:
            actions.append(PlannedAction(art.id, SKIP_NO_CLAIMS, None, art.updated_at))
            continue
        if _same_payload(stored, payload):
            actions.append(PlannedAction(art.id, SKIP_UNCHANGED, None, art.updated_at))
            continue
        actions.append(PlannedAction(art.id, WRITE, payload, art.updated_at))
    return actions


def execute_regrounding(actions: list[PlannedAction], writer: GroundingWriter) -> RegroundingReport:
    """Run a plan fail-closed: first writer False or exception stops the batch."""
    written = unchanged = no_claims = report_only = 0
    for action in actions:
        if action.action == SKIP_UNCHANGED:
            unchanged += 1
            continue
        if action.action == SKIP_NO_CLAIMS:
            no_claims += 1
            continue
        if action.action == REPORT_ONLY:
            report_only += 1
            continue
        try:
            ok = writer(action.artifact_id, expected_updated_at=action.expected_updated_at, payload=action.payload)
        except Exception as exc:  # fail-closed: record and stop, never retry blindly
            return RegroundingReport(len(actions), written, unchanged, no_claims, report_only,
                                     action.artifact_id, f"{type(exc).__name__}: {exc}", tuple(actions))
        if not ok:
            return RegroundingReport(len(actions), written, unchanged, no_claims, report_only,
                                     action.artifact_id, "writer_conflict_or_mismatch", tuple(actions))
        written += 1
    return RegroundingReport(len(actions), written, unchanged, no_claims, report_only,
                             None, "", tuple(actions))
