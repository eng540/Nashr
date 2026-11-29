"""Gated topic-start discovery route (plan M3). No provider is wired: the default answer is a UI blocker."""
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel, Field

from app.api.source_registrations import require_gate_or_explicit_open
from app.application.topic_discovery import SEED_UNITS, OpportunityProvider, _blocker, build_source_seed, discover_topic
from app.infrastructure.database.models import SourceItemModel, SourceRegistrationModel, SourceUnitModel
from app.infrastructure.database.session import get_session

router = APIRouter(prefix="/api/discovery", tags=["discovery"], dependencies=[Depends(require_gate_or_explicit_open)])


def get_provider() -> OpportunityProvider | None:
    return None  # no real provider is configured or activated; tests override this dependency with fakes


class TopicIn(BaseModel):
    topic: str = Field(max_length=500)


@router.post("/topic-start")
async def topic_start(body: TopicIn, provider: OpportunityProvider | None = Depends(get_provider)) -> dict:
    return await discover_topic(provider, body.topic)


class SourceStartIn(BaseModel):
    registration_id: UUID


@router.post("/source-start")
async def source_start(body: SourceStartIn, provider: OpportunityProvider | None = Depends(get_provider),
                       session: AsyncSession = Depends(get_session)) -> dict:
    """Related topics for a stored source. The provider receives ONLY a bounded seed (source name + the start of up to 5
    newest saved units), which is returned as `seed` so the user can see exactly what a provider would be given."""
    reg = await session.get(SourceRegistrationModel, body.registration_id)
    if reg is None:
        return _blocker("source_not_found", "المصدر غير موجود")
    texts = (await session.execute(
        select(SourceUnitModel.text).join(SourceItemModel, SourceItemModel.id == SourceUnitModel.item_id)
        .where(SourceItemModel.registration_id == reg.id).order_by(SourceUnitModel.created_at.desc(), SourceUnitModel.id).limit(SEED_UNITS)
    )).scalars().all()
    seed = build_source_seed(reg.display_name, list(texts))
    if not seed:
        return _blocker("source_has_no_units", "لا توجد وحدات محفوظة لهذا المصدر لبدء الاقتراح منها")
    out = await discover_topic(provider, seed)
    out["seed"] = seed
    return out
