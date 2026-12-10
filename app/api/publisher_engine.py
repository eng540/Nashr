"""Read-only previews of the publisher idea engine and branching series.
Nothing is persisted and nothing is published; owner login required."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.frontend import frontend_index_response
from app.api.instagram_connections import HEADERS, owner
from app.domain.idea_engine import generate_ideas
from app.domain.series_engine import build_series
from app.infrastructure.database.models import ArtifactModel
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
