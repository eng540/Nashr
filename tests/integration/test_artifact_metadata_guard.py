"""Two-session concurrency proof for the stale-metadata guard merged in #400.

GenericArtifactReviewService.update reads the artifact row with SELECT ... FOR UPDATE and then
checks expected_metadata under that lock (require_metadata_unchanged). Two concurrent updates of
the same DRAFT artifact that both pass the same pre-read snapshot must therefore end with exactly
one winner: the loser unblocks after the winner commits, sees the new metadata, and gets
StaleArtifactError. This needs real Postgres row locks (SQLite cannot prove it); it runs against
CI's existing postgres service, with no workflow change.
"""
import asyncio
from uuid import UUID, uuid4

import pytest

from app.application.generic_artifact_review import GenericArtifactReviewService, StaleArtifactError
from app.infrastructure.database.models import ArtifactModel
from app.infrastructure.database.session import SessionFactory
from tests.integration.test_managed_connections import config
from tests.integration.test_platform_variants import _seed_text_artifact


@pytest.mark.asyncio
async def test_concurrent_updates_with_same_snapshot_exactly_one_wins(config):
    artifact_id = UUID(await _seed_text_artifact("مسودة اختبار قفل البيانات " + str(uuid4())))
    async with SessionFactory() as s:
        snapshot = dict((await s.get(ArtifactModel, artifact_id)).artifact_metadata or {})

    async def attempt(tag: str):
        async with SessionFactory() as s:
            await GenericArtifactReviewService(s).update(
                artifact_id, None, {**snapshot, "guard_marker": tag}, expected_metadata=snapshot)

    results = await asyncio.gather(attempt("A"), attempt("B"), return_exceptions=True)
    errors = [r for r in results if isinstance(r, Exception)]
    assert len(errors) == 1 and isinstance(errors[0], StaleArtifactError), results
    async with SessionFactory() as s:
        final = dict((await s.get(ArtifactModel, artifact_id)).artifact_metadata or {})
    assert final.get("guard_marker") in ("A", "B")
    assert {k: v for k, v in final.items() if k != "guard_marker"} == snapshot
