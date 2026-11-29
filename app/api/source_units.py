"""Gated routes for stored source units (plan M2). Same fail-closed gate and same-origin proof as source registrations."""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.source_registrations import require_gate_or_explicit_open
from app.application import source_units as svc
from app.infrastructure.database.session import get_session

router = APIRouter(prefix="/api/source-units", tags=["source-units"], dependencies=[Depends(require_gate_or_explicit_open)])
MESSAGES = {
    "UNIT_TYPE_UNKNOWN": "نوع الوحدة غير معروف.", "ITEM_NOT_FOUND": "المادة غير موجودة.", "ITEM_MISSING_UPSTREAM": "المادة اختفت من المصدر.",
    "SPAN_INVALID": "حدود المقطع غير صالحة.", "UNIT_EMPTY": "المقطع فارغ.", "UNIT_EXISTS": "هذه الوحدة موجودة.",
    "RELATION_KIND_UNKNOWN": "نوع العلاقة غير معروف.", "RELATION_SELF": "لا يمكن ربط وحدة بنفسها.", "RELATION_EXISTS": "العلاقة موجودة.",
    "UNIT_NOT_FOUND": "الوحدة غير موجودة.", "COMPOSE_NEEDS_THREE_UNITS": "التركيب يحتاج ثلاث وحدات مختلفة على الأقل.",
    "COMPOSE_NEEDS_TWO_SOURCES": "التركيب يحتاج وحدات من مصدرين مختلفين.", "COMPOSE_STALE_REFERENCE": "مرجع إحدى الوحدات تغيّر أو اختفى.",
    "COMPOSE_TOO_MANY_UNITS": "عدد الوحدات أكبر من الحد المسموح.",
    "SOURCE_CHANGED_SINCE_VIEW": "تغيّر نص المصدر منذ عرضه. أعد فتح المصدر ثم حدّد المقطع من جديد.",
}
STATUS = {"SOURCE_CHANGED_SINCE_VIEW": 409, "ITEM_NOT_FOUND": 404, "UNIT_NOT_FOUND": 404, "UNIT_EXISTS": 409, "RELATION_EXISTS": 409, "COMPOSE_STALE_REFERENCE": 409}


def _err(exc: svc.UnitError) -> HTTPException:
    return HTTPException(STATUS.get(exc.code, 422), {"code": exc.code, "message": MESSAGES.get(exc.code, "تعذّر تنفيذ الطلب.")})


class UnitIn(BaseModel):
    item_id: UUID
    unit_type: str = Field(min_length=1, max_length=41)
    span_start: int
    span_end: int
    expected_sha256: str | None = Field(default=None, min_length=64, max_length=64)


class RelationIn(BaseModel):
    from_unit_id: UUID
    to_unit_id: UUID
    kind: str = Field(min_length=1, max_length=20)


@router.post("", status_code=201)
async def create_unit(body: UnitIn, session: AsyncSession = Depends(get_session)):
    try:
        u = await svc.add_unit(session, body.item_id, body.unit_type, body.span_start, body.span_end, expected_sha256=body.expected_sha256)
        return await svc.unit_view(session, u.id)
    except svc.UnitError as exc:
        raise _err(exc)


@router.post("/relations", status_code=201)
async def create_relation(body: RelationIn, session: AsyncSession = Depends(get_session)):
    try:
        r = await svc.add_relation(session, body.from_unit_id, body.to_unit_id, body.kind)
    except svc.UnitError as exc:
        raise _err(exc)
    return {"id": str(r.id), "kind": r.kind, "cross_source": r.cross_source}


@router.get("")
async def list_units(limit: int = Query(50, ge=1, le=svc.MAX_LIST), session: AsyncSession = Depends(get_session)):
    return await svc.list_units(session, limit)


@router.get("/{unit_id}/source")
async def open_source(unit_id: UUID, session: AsyncSession = Depends(get_session)):
    try:
        return await svc.open_source(session, unit_id)
    except svc.UnitError as exc:
        raise _err(exc)


@router.get("/compose")
async def compose(ids: list[UUID] = Query(..., max_length=svc.MAX_COMPOSE_UNITS + 1), session: AsyncSession = Depends(get_session)):
    try:
        return await svc.compose_from_units(session, ids)
    except svc.UnitError as exc:
        raise _err(exc)


@router.get("/{unit_id}")
async def get_unit(unit_id: UUID, session: AsyncSession = Depends(get_session)):
    try:
        return await svc.unit_view(session, unit_id)
    except svc.UnitError as exc:
        raise _err(exc)
