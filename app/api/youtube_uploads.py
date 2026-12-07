"""Owner-only upload steps. Private unless the owner picks unlisted/public and confirms it explicitly. Never scheduled, one call per step."""
from typing import Literal
from uuid import UUID
from fastapi import APIRouter, Depends, Request, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.instagram_connections import mutation_owner, HEADERS
from app.infrastructure.database.session import get_session
from app.application import youtube_private_upload as service

router = APIRouter(prefix='/api/connections/youtube/uploads', tags=['youtube-private-upload'])


class Prepare(BaseModel):
    model_config = ConfigDict(extra='forbid')
    artifact_id: UUID
    category_id: str = Field(pattern=r'^[0-9]{1,10}$')
    made_for_kids: StrictBool
    contains_synthetic_media: StrictBool
    confirm_private_upload: StrictBool
    privacy: Literal['private', 'unlisted', 'public'] = 'private'
    confirm_public_upload: StrictBool = False


class Step(BaseModel):
    model_config = ConfigDict(extra='forbid')
    confirm_private_upload: StrictBool
    confirm_public_upload: StrictBool = False


@router.post('/prepare')
async def prepare(payload: Prepare, request: Request, session: AsyncSession = Depends(get_session)):
    mutation_owner(request)
    if payload.confirm_private_upload is not True:
        raise HTTPException(409, 'أكد الرفع الخاص لهذا الفيديو صراحةً.')
    if payload.privacy == 'public' and payload.confirm_public_upload is not True:
        raise HTTPException(409, 'أكد النشر العلني لهذا الفيديو صراحةً.')
    try:
        return JSONResponse(await service.prepare(session, payload.artifact_id, category_id=payload.category_id,
                                                  made_for_kids=payload.made_for_kids,
                                                  contains_synthetic_media=payload.contains_synthetic_media,
                                                  privacy=payload.privacy), headers=HEADERS)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None


@router.post('/{jid}/advance')
async def advance(jid: UUID, payload: Step, request: Request, session: AsyncSession = Depends(get_session)):
    mutation_owner(request)
    if payload.confirm_private_upload is not True:
        raise HTTPException(409, 'أكد الرفع الخاص لهذا الفيديو صراحةً.')
    try:
        return JSONResponse(await service.advance(session, jid, public_confirmed=payload.confirm_public_upload), headers=HEADERS)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None


@router.get('/{jid}')
async def status(jid: UUID, request: Request, session: AsyncSession = Depends(get_session)):
    mutation_owner(request)
    try:
        return JSONResponse(await service.status(session, jid), headers=HEADERS)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from None
