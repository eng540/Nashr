"""Gated, bounded reads of stored source items (plan M2: pick a span to make a unit). Read only."""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.source_registrations import require_gate_or_explicit_open
from app.application import source_units as svc
from app.infrastructure.database.session import get_session

router = APIRouter(prefix="/api/source-items", tags=["source-items"], dependencies=[Depends(require_gate_or_explicit_open)])


@router.get("")
async def list_items(registration_id: UUID, limit: int = Query(50, ge=1, le=svc.MAX_ITEMS_LIST), session: AsyncSession = Depends(get_session)):
    return await svc.list_items(session, registration_id, limit)


@router.get("/{item_id}/content")
async def item_content(item_id: UUID, offset: int = Query(0, ge=0), limit: int = Query(4000, ge=1, le=svc.MAX_CONTENT_WINDOW),
                       session: AsyncSession = Depends(get_session)):
    try:
        return await svc.read_item_window(session, item_id, offset, limit)
    except svc.UnitError:
        raise HTTPException(404, {"code": "ITEM_NOT_FOUND", "message": "المادة غير موجودة."})
