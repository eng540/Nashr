"""Read-only previews of the publisher idea engine and branching series.
Nothing is persisted and nothing is published; owner login required."""
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.generic_artifact_review import GenericArtifactReviewService, StaleArtifactError
from app.api.frontend import frontend_index_response
from app.api.instagram_connections import HEADERS, owner
from app.domain.idea_engine import generate_ideas
from app.domain.series_engine import build_series
from app.domain.source_suggestions import SourceItem, is_official_url, merge_official_sources, suggest_sources
from app.infrastructure.database.models import ArtifactModel, SourceItemModel, SourceRegistrationModel
from app.infrastructure.database.session import get_session

router = APIRouter()

# Bound the bank read per preview request; newest items are the most relevant
# for duplicate checks and this keeps memory use predictable.
CORPUS_LIMIT = 2000


class IdeaPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic: str = Field(min_length=1, max_length=200)
    audiences: list[str] | None = Field(default=None, max_length=10)
    engines: list[str] | None = Field(default=None, max_length=12)
    limit: int = Field(default=12, ge=1, le=40)


class SeriesPreview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    central_idea: str = Field(min_length=1, max_length=200)
    branches: list[str] | None = Field(default=None, max_length=8)
    audience: str = "owner"
    episodes_per_branch: int = Field(default=3, ge=1, le=6)


async def _corpus(session: AsyncSession) -> list[tuple[str, str]]:
    rows = (await session.execute(
        select(ArtifactModel.id, ArtifactModel.content, ArtifactModel.artifact_metadata)
        .where(ArtifactModel.kind == "TEXT", ArtifactModel.review_status.in_(("DRAFT", "APPROVED")),
               ArtifactModel.content.is_not(None))
        .order_by(ArtifactModel.created_at.desc()).limit(CORPUS_LIMIT)
    )).all()
    return [(str(i), c) for i, c, m in rows
            if isinstance(c, str) and c.strip() and (m or {}).get("source_type") != "PLATFORM_VARIANT"]


@router.get("/publisher/preview", include_in_schema=False)
async def preview_page(request: Request):
    owner(request)
    response = frontend_index_response()
    if response is None:
        raise HTTPException(503, "واجهة المعاينة غير متاحة.")
    response.headers.update(HEADERS)
    return response


@router.post("/api/publisher/ideas/preview")
async def ideas_preview(payload: IdeaPreview, request: Request, session: AsyncSession = Depends(get_session)):
    owner(request)
    try:
        result = generate_ideas(**payload.model_dump(), corpus=await _corpus(session))
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    return JSONResponse(result, headers=HEADERS)


@router.post("/api/publisher/series/preview")
async def series_preview(payload: SeriesPreview, request: Request, session: AsyncSession = Depends(get_session)):
    owner(request)
    try:
        result = build_series(**payload.model_dump(), corpus=await _corpus(session))
    except ValueError as e:
        raise HTTPException(422, str(e)) from None
    return JSONResponse(result, headers=HEADERS)


class SourceSuggest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    queries: list[str] = Field(min_length=1, max_length=20)


SOURCE_ITEM_LIMIT = 3000


def _item_url(external_id: str, locator: str) -> str:
    for candidate in (external_id, locator):
        if isinstance(candidate, str) and candidate.startswith(("http://", "https://")):
            return candidate
    return ""


async def _source_items(session: AsyncSession) -> list[SourceItem]:
    rows = (await session.execute(
        select(SourceRegistrationModel.display_name, SourceRegistrationModel.locator,
               SourceItemModel.external_id, SourceItemModel.title, SourceItemModel.content)
        .join(SourceRegistrationModel, SourceRegistrationModel.id == SourceItemModel.registration_id)
        .where(SourceRegistrationModel.active.is_(True), SourceItemModel.missing_upstream.is_(False))
        .order_by(SourceItemModel.updated_at.desc()).limit(SOURCE_ITEM_LIMIT)
    )).all()
    items = [SourceItem(name, _item_url(ext, loc), title or "", content or "")
             for name, loc, ext, title, content in rows]
    return [i for i in items if is_official_url(i.url)]


@router.post("/api/publisher/sources/suggest")
async def sources_suggest(payload: SourceSuggest, request: Request, session: AsyncSession = Depends(get_session)):
    """Read-only: ranked official-source suggestions from already-synced items. Attaching is a separate,
    explicit action; nothing is written and no sync is triggered."""
    owner(request)
    queries = [q.strip()[:200] for q in payload.queries]
    items = await _source_items(session)
    return JSONResponse({
        "persisted": False,
        "results": [{"query": q, "suggestions": suggest_sources(q, items)} for q in queries],
    }, headers=HEADERS)


class SourceAttach(BaseModel):
    model_config = ConfigDict(extra="forbid")
    artifact_id: UUID
    urls: list[str] = Field(min_length=1, max_length=10)
    clear_needs_source: bool = False


@router.post("/api/publisher/sources/attach")
async def sources_attach(payload: SourceAttach, request: Request, session: AsyncSession = Depends(get_session)):
    """Explicit owner action: attach official sources to a DRAFT artifact only.

    The client sends urls only. Each must be on the official allowlist and match a synced source item
    (re-checked here); the name comes from the server. Existing metadata keys are kept (the update
    replaces metadata wholesale), attaching is idempotent per url, APPROVED/REJECTED get 409."""
    owner(request)
    service = GenericArtifactReviewService(session)
    try:
        current = await service.get(payload.artifact_id)
    except LookupError:
        raise HTTPException(404, "العنصر غير موجود.") from None
    if current["review_status"] != "DRAFT":
        raise HTTPException(409, "الإرفاق متاح لمسودة فقط؛ العناصر المعتمدة أو المرفوضة لا تُعدَّل.")
    known = {i.url: i for i in await _source_items(session)}
    chosen: list[dict] = []
    for url in dict.fromkeys(u.strip() for u in payload.urls):
        item = known.get(url)
        if item is None or not is_official_url(url):
            raise HTTPException(422, "المصدر غير رسمي أو غير موجود بين المصادر المزامَنة.")
        chosen.append({"name": item.name, "url": url})
    merged, added = merge_official_sources(
        current["metadata"], chosen, datetime.now(timezone.utc).isoformat(timespec="seconds"),
        payload.clear_needs_source)
    if added:
        try:
            await service.update(payload.artifact_id, None, merged, expected_metadata=current["metadata"])
        except (StaleArtifactError, ValueError) as e:
            raise HTTPException(409, str(e)) from None
    return JSONResponse({"artifact_id": str(payload.artifact_id), "attached": added,
                         "unchanged": not added, "official_sources": merged.get("official_sources", [])},
                        headers=HEADERS)
