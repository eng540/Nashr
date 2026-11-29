"""Phase 1 source registry API: register, list with visible sync status, sync, upload."""
import asyncio
import os
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import auth_enabled
from app.api.frontend import frontend_index_response
from app.api.instagram_connections import mutation_owner, owner
from app.application import source_fetch
from app.application.source_connectors import documents, rss, text, transcript, webpage
from app.application.source_connectors.encoding import decode_bytes, sniff_declared
from app.application import source_sync_db
from app.application.source_sync_db import sync_registration
from app.domain import unit_candidates as unit_candidates_mod
from app.domain import unit_discovery as unit_discovery_mod
from app.domain.source_errors import SourceError, user_message
from app.infrastructure.database.models import SourceItemModel, SourceRegistrationModel
from app.infrastructure.database.session import get_session

def require_gate_or_explicit_open(request: Request) -> None:
    """Fail closed. With auth configured, reuse the deployment's owner checks: a valid
    session for reads, and a valid session plus same-origin proof for mutations (CSRF).
    Without auth, only an explicit isolated-test opt-in (NASHR_SOURCE_INGEST_ALLOW_OPEN=1,
    ignored on production-like platforms) lets the routes run."""
    if auth_enabled():
        if request.method in ("GET", "HEAD", "OPTIONS"):
            owner(request)
        else:
            mutation_owner(request)
        return
    production_like = bool(os.getenv("RAILWAY_ENVIRONMENT")) or os.getenv("NASHR_ENV", "").lower() in ("production", "prod")
    if os.getenv("NASHR_SOURCE_INGEST_ALLOW_OPEN") == "1" and not production_like:
        return  # explicit isolated-test opt-in
    raise HTTPException(503, "source ingest is disabled until authentication is configured")


router = APIRouter(prefix="/api/source-registrations", tags=["source-registrations"],
                   dependencies=[Depends(require_gate_or_explicit_open)])
URL_KINDS = {"rss", "web"}
FILE_KINDS = {"text", "docx", "epub", "transcript"}
MAX_UPLOAD = 20 * 1024 * 1024
MAX_CANDIDATE_ITEMS = 500
MAX_CANDIDATE_JOBS = 2          # expensive candidate scans in flight at once; extra requests get 429, not a queue
_candidate_jobs = 0


class RegistrationIn(BaseModel):
    connector_kind: str = Field(min_length=1, max_length=40)
    locator: str = Field(min_length=1, max_length=2000)
    display_name: str = Field(default="", max_length=300)


def _out(row, item_count=0, missing=0):
    return {"id": str(row.id), "connector_kind": row.connector_kind, "locator": row.locator,
            "display_name": row.display_name, "active": row.active,
            "last_sync_status": row.last_sync_status, "last_sync_at": row.last_sync_at,
            "last_error": row.last_error, "last_error_message": user_message(row.last_error), "consecutive_failures": row.consecutive_failures,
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
        try:  # DNS is blocking and bounded: keep it off the event loop
            await asyncio.to_thread(source_fetch.assert_public_url, body.locator.strip())
        except SourceError as exc:
            raise HTTPException(422, {"code": exc.code, "message": user_message(exc.code)})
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


@router.get("/candidates")
async def unit_candidates(related_threshold: float = Query(unit_candidates_mod.DEFAULT_RELATED_THRESHOLD, ge=0.2, le=0.9),
                          max_candidates: int = Query(unit_candidates_mod.MAX_CANDIDATES, ge=1, le=unit_candidates_mod.MAX_CANDIDATES),
                          registration_id: UUID | None = None,
                          include_findings: bool = False,
                          session: AsyncSession = Depends(get_session)):
    """Review-only candidates built from stored items (read-only; no merge, no publishing).
    Bounded in items, units, pairs examined and candidates returned; the CPU work runs off the event loop,
    and at most MAX_CANDIDATE_JOBS scans run at once (others are refused with 429, never queued)."""
    global _candidate_jobs
    if _candidate_jobs >= MAX_CANDIDATE_JOBS:
        raise HTTPException(429, "a candidate scan is already running; try again shortly")
    _candidate_jobs += 1
    handed_off = False
    try:
        fut = await _scan_candidates(session, related_threshold, max_candidates, registration_id,
                                      include_findings)
        handed_off = True  # from here the slot belongs to the worker thread, not to this request

        def release(f: "asyncio.Future") -> None:
            global _candidate_jobs
            _candidate_jobs -= 1
            if not f.cancelled():
                f.exception()  # retrieve it so an abandoned (cancelled-request) failure is never "never retrieved"
        fut.add_done_callback(release)
        return await asyncio.shield(fut)  # a cancelled request leaves the worker running and its slot held
    finally:
        if not handed_off:
            _candidate_jobs -= 1


async def _scan_candidates(session, related_threshold, max_candidates, registration_id, include_findings=False):
    q = (select(SourceItemModel).join(SourceRegistrationModel,
         SourceRegistrationModel.id == SourceItemModel.registration_id)
         .where(SourceRegistrationModel.active.is_(True), SourceItemModel.missing_upstream.is_(False))
         .order_by(SourceItemModel.id).limit(MAX_CANDIDATE_ITEMS + 1))
    if registration_id is not None:
        q = q.where(SourceItemModel.registration_id == registration_id)
    rows = (await session.execute(q)).scalars().all()
    items_truncated = len(rows) > MAX_CANDIDATE_ITEMS
    rows = rows[:MAX_CANDIDATE_ITEMS]
    stored = [unit_candidates_mod.StoredItem(str(r.id), str(r.registration_id), r.content, r.content_sha256,
                                             r.missing_upstream) for r in rows]

    def work():
        units, prov = unit_candidates_mod.build_units(stored)
        result = unit_candidates_mod.find_candidates(units, prov, related_threshold=related_threshold,
                                                     max_candidates=max_candidates)
        result["limits"]["items_capped"] = items_truncated
        result["limits"]["max_items"] = MAX_CANDIDATE_ITEMS
        result["coverage"]["items_loaded"] = len(rows)
        result["truncated"] = result["truncated"] or items_truncated
        if include_findings:  # review-only discovery findings over the same bounded, examined subset
            result["discovery"] = unit_discovery_mod.discover_from_items(stored)
        return result
    return asyncio.ensure_future(asyncio.to_thread(work))


def _acquire_or_busy(rid) -> None:
    if not source_sync_db.try_acquire(rid):
        raise HTTPException(409, {"code": "SOURCE_BUSY"})


@router.post("/{rid}/sync")
async def sync(rid: UUID, session: AsyncSession = Depends(get_session)):
    row = await _row(session, rid)
    if row.connector_kind not in URL_KINDS:
        raise HTTPException(409, "file sources sync by upload")
    _acquire_or_busy(row.id)
    handed_off = False
    try:
        def work():
            data, ctype = source_fetch.fetch_document(row.locator)
            if row.connector_kind == "rss":
                return rss.parse_feed(data, ctype)
            return webpage.import_page(row.locator, decode_bytes(data, sniff_declared(data, ctype)))
        rid_ = row.id
        fut = asyncio.ensure_future(asyncio.to_thread(work))  # blocking network work runs off the event loop
        fut.add_done_callback(lambda f: f.cancelled() or f.exception())   # an abandoned failure is never "never retrieved"
        try:
            items, err = await asyncio.shield(fut), None
        except asyncio.CancelledError:
            handed_off = True   # the client went away but the fetch thread still runs: its end releases the source
            fut.add_done_callback(lambda f: source_sync_db.release(rid_))
            raise
        except Exception as exc:  # failures are recorded by the sync service
            items, err = None, exc

        def fetch():
            if err is not None:
                raise err
            return items
        counts = await sync_registration(session, row, fetch)
        await session.refresh(row)
        return {"counts": counts, **_out(row)}
    finally:
        if not handed_off:
            source_sync_db.release(row.id)


@router.post("/{rid}/upload")
async def upload(rid: UUID, file: UploadFile = File(...), charset: str | None = Form(None), session: AsyncSession = Depends(get_session)):
    row = await _row(session, rid)
    if row.connector_kind not in FILE_KINDS:
        raise HTTPException(409, "this source syncs by URL")
    _acquire_or_busy(row.id)
    try:
        return await _do_upload(session, row, file, charset)
    finally:
        source_sync_db.release(row.id)


async def _do_upload(session, row, file, charset):
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "file exceeds 20 MiB")
    ident = row.locator
    def fetch():
        if row.connector_kind == "text":
            return text.import_text(ident, decode_bytes(data, charset), row.display_name)
        if row.connector_kind == "transcript":
            return transcript.import_transcript(ident, decode_bytes(data, charset), row.display_name)
        if row.connector_kind == "docx":
            return documents.import_docx(ident, data, row.display_name)
        return documents.import_epub(ident, data, row.display_name)
    counts = await sync_registration(session, row, fetch)
    await session.refresh(row)
    return {"counts": counts, **_out(row)}


page_router = APIRouter()


@page_router.get("/source-registry", include_in_schema=False)
async def source_registry_page():
    return frontend_index_response() or HTMLResponse("<h1>Source registry bundle unavailable</h1>")
