"""Gated topic-start discovery route (plan M3). No provider is wired: the default answer is a UI blocker."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.api.source_registrations import require_gate_or_explicit_open
from app.application.topic_discovery import OpportunityProvider, discover_topic

router = APIRouter(prefix="/api/discovery", tags=["discovery"], dependencies=[Depends(require_gate_or_explicit_open)])


def get_provider() -> OpportunityProvider | None:
    return None  # no real provider is configured or activated; tests override this dependency with fakes


class TopicIn(BaseModel):
    topic: str = Field(max_length=500)


@router.post("/topic-start")
async def topic_start(body: TopicIn, provider: OpportunityProvider | None = Depends(get_provider)) -> dict:
    return await discover_topic(provider, body.topic)
