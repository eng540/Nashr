"""Owner-only, one video per call, draft to the owner's TikTok inbox. No posting."""
from uuid import UUID
from fastapi import APIRouter, Depends, Request, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.instagram_connections import mutation_owner, HEADERS
from app.infrastructure.database.session import get_session
from app.application import tiktok_draft_transfer as service

router = APIRouter(prefix='/api/connections/tiktok-inbox/transfers', tags=['tiktok-draft-transfer'])


class Transfer(BaseModel):
    model_config = ConfigDict(extra='forbid')
    artifact_id: UUID
    copy_version: int = Field(ge=1)
    source_fingerprint: str = Field(pattern=r'^[a-f0-9]{64}$')
    confirm_transfer_as_draft: StrictBool


@router.post('')
async def transfer(payload: Transfer, request: Request, session: AsyncSession = Depends(get_session)):
    mutation_owner(request)
    if payload.confirm_transfer_as_draft is not True:
        raise HTTPException(409, 'أكد نقل هذا الفيديو كمسودة صراحةً.')
    try:
        return JSONResponse(await service.transfer(session, payload.artifact_id, payload.copy_version, payload.source_fingerprint), headers=HEADERS)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
