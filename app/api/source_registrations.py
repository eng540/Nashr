"""Phase 1 source registry API: register, list with visible sync status, sync, upload."""
import asyncio
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.application import source_fetch
from app.application.source_connectors import documents, rss, text, webpage
from app.application.source_sync_db import sync_registration
from app.infrastructure.database.models import SourceItemModel, SourceRegistrationModel
from app.infrastructure.database.session import get_session

router = APIRouter(prefix="/api/source-registrations", tags=["source-registrations"])
URL_KINDS = {"rss", "web"}
FILE_KINDS = {"text", "docx", "epub"}
MAX_UPLOAD = 20 * 1024 * 1024


class RegistrationIn(BaseModel):
    connector_kind: str = Field(min_length=1, max_length=40)
    locator: str = Field(min_length=1, max_length=2000)
    display_name: str = Field(default="", max_length=300)


def _out(row, item_count=0, missing=0):
    return {"id": str(row.id), "connector_kind": row.connector_kind, "locator": row.locator,
            "display_name": row.display_name, "active": row.active,
            "last_sync_status": row.last_sync_status, "last_sync_at": row.last_sync_at,
            "last_error": row.last_error, "consecutive_failures": row.consecutive_failures,
            "item_count": item_count, "missing_upstream_count": missing}


async def _row(session, rid: UUID):
    row = await session.get(SourceRegistrationModel, rid)
    if row is None:
        raise HTTPException(404, "source not found")
    return row


@router.post("", status_code=201)
async def register(body: RegistrationIn, session: AsyncSession = Depends(get_session)):
    kind = body.connector_kind.strip()
    if kind not in URL_KINDS | FILE_KINDS:
        raise HTTPException(422, f"unsupported connector_kind; supported: {sorted(URL_KINDS | FILE_KINDS)}")
    if kind in URL_KINDS:
        try:
            source_fetch.assert_public_url(body.locator.strip())
        except ValueError as exc:
            raise HTTPException(422, str(exc))
    row = SourceRegistrationModel(connector_kind=kind, locator=body.locator.strip(),
                                  display_name=(body.display_name or body.locator).strip())
    session.add(row)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(409, "this source is already registered")
    return _out(row)


@router.get("")
async def list_sources(session: AsyncSession = Depends(get_session)):
    rows = (await session.execute(select(SourceRegistrationModel).order_by(
        SourceRegistrationModel.created_at.desc()).limit(200))).scalars().all()
    counts = {r[0]: (r[1], r[2]) for r in (await session.execute(
        select(SourceItemModel.registration_id, func.count(),
               func.count().filter(SourceItemModel.missing_upstream.is_(True)))
        .group_by(SourceItemModel.registration_id))).all()}
    return [_out(r, *counts.get(r.id, (0, 0))) for r in rows]


@router.post("/{rid}/sync")
async def sync(rid: UUID, session: AsyncSession = Depends(get_session)):
    row = await _row(session, rid)
    if row.connector_kind not in URL_KINDS:
        raise HTTPException(409, "file sources sync by upload")
    def work():
        data = source_fetch.fetch_bytes(row.locator)
        if row.connector_kind == "rss":
            return rss.parse_feed(data)
        return webpage.import_page(row.locator, data.decode("utf-8", "replace"))
    try:  # blocking network work runs off the event loop; failures are recorded by the sync service
        items, err = await asyncio.to_thread(work), None
    except Exception as exc:
        items, err = None, exc
    def fetch():
        if err is not None:
            raise err
        return items
    counts = await sync_registration(session, row, fetch)
    return {"counts": counts, **_out(row)}


@router.post("/{rid}/upload")
async def upload(rid: UUID, file: UploadFile = File(...), session: AsyncSession = Depends(get_session)):
    row = await _row(session, rid)
    if row.connector_kind not in FILE_KINDS:
        raise HTTPException(409, "this source syncs by URL")
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "file exceeds 20 MiB")
    ident = row.locator
    def fetch():
        if row.connector_kind == "text":
            return text.import_text(ident, data.decode("utf-8", "replace"), row.display_name)
        if row.connector_kind == "docx":
            return documents.import_docx(ident, data, row.display_name)
        return documents.import_epub(ident, data, row.display_name)
    counts = await sync_registration(session, row, fetch)
    return {"counts": counts, **_out(row)}
