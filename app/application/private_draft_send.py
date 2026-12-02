"""Send DRAFT content to one explicitly allow-listed private Telegram channel.

Isolation rules (all enforced here, none by caller trust):
- the target connection must be in NASHR_PRIVATE_DRAFT_CONNECTION_IDS (unset means the feature is off);
- the target must not be the legacy-bound default channel;
- the caller must repeat the exact destination id;
- the artifact or post review state is never read as a gate and never changed;
- one Publication row per (item, destination) records the send and blocks duplicates.
Nothing here touches plans, schedules, platform copies or other platforms.
"""
from __future__ import annotations

import asyncio
import html
import os
import re
from datetime import datetime, timedelta, timezone
from uuid import UUID

import httpx
from sqlalchemy import select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.application.artifacts import load_artifact, load_post_model_to_artifact
from app.application.managed_connections import SafePublisher, allowed_destinations, selected
from app.application.media_bank import MEDIA_KINDS
from app.domain.publications import PublicationStatus
from app.domain.telegram_copy import telegram_publish_text
from app.infrastructure.artifact_storage import ArtifactStorageError, S3ArtifactStorage
from app.infrastructure.database.models import ArtifactModel, PostModel, PublicationModel

MAX_ITEMS_PER_CALL = 10
SEND_PAUSE_SECONDS = 3.2
PART_PAUSE_SECONDS = 1.5
TEXT_LIMIT = 3800
CAPTION_LIMIT = 1000
MAX_RETRY_WAIT_SECONDS = 30
ENV_ALLOWLIST = "NASHR_PRIVATE_DRAFT_CONNECTION_IDS"
SENDABLE_KINDS = {"TEXT", "IMAGE", "VIDEO", "DOCUMENT"}


def allowlisted_ids() -> set[str]:
    return {part.strip() for part in os.getenv(ENV_ALLOWLIST, "").split(",") if part.strip()}


def split_text(text: str, limit: int = TEXT_LIMIT) -> list[str]:
    """Split on paragraph, then line, then hard boundaries; never lose text."""
    text = (text or "").strip()
    if not text:
        return []
    parts: list[str] = []
    while len(text) > limit:
        cut = max(text.rfind("\n\n", 0, limit), text.rfind("\n", 0, limit), text.rfind(" ", 0, limit))
        if cut < limit // 2:
            cut = limit
        parts.append(text[:cut].strip())
        text = text[cut:].strip()
    if text:
        parts.append(text)
    return parts


async def _guard(session: AsyncSession, uid: UUID, confirm_destination: str):
    if str(uid) not in allowlisted_ids():
        raise ValueError("هذه القناة غير مسموح لها باستقبال المسودات. المسار متوقف.")
    row, token = await selected(session, uid)
    if row.last_check_ok is not True or not row.enabled:
        raise ValueError("الربط غير موثق أو معطل. لم يُرسل شيء.")
    destinations = allowed_destinations(row)
    if confirm_destination not in destinations:
        raise ValueError("معرف القناة المؤكد لا يطابق الربط المحفوظ. لم يُرسل شيء.")
    default_dest = os.getenv("TELEGRAM_DESTINATION_ID", "").strip()
    if default_dest and default_dest in destinations:
        raise ValueError("وجهة القناة الافتراضية لا تقبل هذا المسار.")
    from app.application.managed_connections import Legacy
    legacy = await session.get(Legacy, 1)
    if legacy is not None and (legacy.connection_id == row.id or legacy.original_destination in destinations):
        raise ValueError("القناة الافتراضية القديمة لا تقبل هذا المسار.")
    return row, token


async def _load(session: AsyncSession, item_id: UUID, source: str):
    if source == "post":
        if await session.get(PostModel, item_id) is None:
            raise LookupError("المنشور غير موجود.")
        return await load_post_model_to_artifact(session, item_id), True
    art = await load_artifact(session, item_id)
    if art is None:
        raise LookupError("المادة غير موجودة.")
    return art, False


def _definitive_rejection(exc: Exception) -> bool:
    """A 4xx from Telegram (except 408 and 429) means the call was refused, nothing was sent.

    We call the inner TelegramPublisher directly (SafePublisher only forces the destination and
    masks errors), so the real httpx.HTTPStatusError from raise_for_status reaches us."""
    inner = exc.__cause__ or exc.__context__ or exc
    if isinstance(inner, httpx.HTTPStatusError):
        code = inner.response.status_code
        return 400 <= code < 500 and code not in {408, 429}
    # The connection to Telegram was never opened, so no request left this server.
    return isinstance(inner, (httpx.ConnectError, httpx.ConnectTimeout))


def _error_detail(exc: BaseException) -> dict:
    """Class, HTTP status and Telegram retry_after only. Never the URL (it carries the bot token) or the body text."""
    inner = exc.__cause__ or exc.__context__ or exc
    out = {"error": type(inner).__name__}
    if isinstance(inner, httpx.HTTPStatusError):
        out["http_status"] = inner.response.status_code
        try:
            retry = ((inner.response.json() or {}).get("parameters") or {}).get("retry_after")
            if isinstance(retry, int):
                out["retry_after"] = retry
        except Exception:
            pass
    return out


async def _publish(inner, **kwargs):
    """One publish call; on Telegram 429 (request refused, nothing sent) wait retry_after once and try again."""
    try:
        return await inner.publish(**kwargs)
    except Exception as exc:
        detail = _error_detail(exc)
        if detail.get("http_status") != 429:
            raise
        await asyncio.sleep(min(int(detail.get("retry_after") or 5), MAX_RETRY_WAIT_SECONDS) + 1)
        return await inner.publish(**kwargs)


def _fallback_caption(art) -> str:
    """Caption for a media item whose own caption is empty: its title and source from metadata, if any."""
    meta = getattr(art, "metadata", None) or {}
    lines = [_plain(str(meta.get(k))) for k in ("title", "source") if meta.get(k)]
    return "\n".join(line for line in lines if line)


def _plain(value: str) -> str:
    """Strip tags, unescape entities, drop any angle bracket left (so the adapter treats the result as plain text), collapse spaces."""
    value = re.sub(r"<[^>]*>", " ", value or "")
    value = re.sub(r"<[^>]*>", " ", html.unescape(value))
    value = value.replace("<", " ").replace(">", " ")
    return re.sub(r"\s+", " ", value).strip()


def _short_caption(art, full: str) -> str:
    """Never empty: Telegram's caption limit is 1024, and the adapter rejects an empty caption.
    Title from metadata, else the first non-empty line of the text. Cleaned to plain text first, then cut
    to 200 characters, so a cut cannot land inside a tag or entity. The adapter escapes plain text itself."""
    meta = getattr(art, "metadata", None) or {}
    base = _plain(str(meta.get("title") or ""))
    if not base:
        base = next((_plain(line) for line in (full or "").splitlines() if _plain(line)), "")
    return base[:200].strip() or "-"


RECLAIM_MARK = "[reclaim_at="
RECLAIMABLE_ERRORS = ("ConnectError", "ConnectTimeout", "ValueError")
RECLAIM_MIN_AGE = timedelta(minutes=10)


def _stuck_unsent(existing, expected_error) -> bool:
    """True only for a PUBLISHING row that is old, has no message id, and is known to have failed before any send.

    expected_error is the error class the operator read from the run log for this item. If the row stored its own
    error class ([error=...]) it must match; rows written before that was stored accept the operator's value, but
    only for the three classes that mean nothing left the server."""
    if existing.status != PublicationStatus.PUBLISHING.value or expected_error not in RECLAIMABLE_ERRORS:
        return False
    msg = existing.error_message or ""
    stored = re.search(r"\[error=([A-Za-z]+)\]", msg)
    if stored and stored.group(1) != expected_error:
        return False
    if not stored and "بعد 0 من" not in msg:
        return False  # legacy rows must at least say that no part had been sent
    since = existing.created_at
    mark = re.search(r"\[reclaim_at=([^\]]+)\]", msg)
    if mark:
        since = datetime.fromisoformat(mark.group(1))
    # Assumption about the column: a naive created_at is treated as UTC.
    if since is not None and since.tzinfo is None:
        since = since.replace(tzinfo=timezone.utc)
    if since is None or datetime.now(timezone.utc) - since < RECLAIM_MIN_AGE:
        return False
    return True


async def _claim(session: AsyncSession, row, art, item_id: UUID, is_post: bool, text_value: str, allow_reclaim: str | bool = False):
    """Atomically create the single record for (item, destination) or report why not.

    allow_reclaim is the expected error class, set only for ids the caller listed in retry_unsettled. It reclaims a
    PUBLISHING row only under the conditions in _stuck_unsent. Any other state stays DUPLICATE."""
    destination = row.details["destination"]
    await session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": f"private-draft:{item_id}:{destination}"})
    ref = PublicationModel.post_id == item_id if is_post else PublicationModel.artifact_id == item_id
    existing = (await session.execute(select(PublicationModel).where(ref, PublicationModel.platform == "telegram", PublicationModel.destination.in_(allowed_destinations(row))))).scalars().first()
    if existing is not None:
        nothing_recorded = not existing.external_ids and not existing.external_id and existing.published_at is None
        reclaimable = nothing_recorded and (existing.status == PublicationStatus.FAILED.value or (allow_reclaim is not False and _stuck_unsent(existing, allow_reclaim)))
        if reclaimable:
            existing.status = PublicationStatus.PUBLISHING.value
            existing.error_message = f"{RECLAIM_MARK}{datetime.now(timezone.utc).isoformat()}]"
            existing.connection_id = row.id
            pub_id = existing.id
            await session.commit()
            return pub_id, None
        status, pid = existing.status, str(existing.id)
        await session.rollback()
        return None, {"id": str(item_id), "result": "DUPLICATE", "status": status, "publication_id": pid}
    pub = PublicationModel(
        knowledge_unit_id=art.source_knowledge_unit_id,
        post_id=item_id if is_post else None,
        artifact_id=None if is_post else item_id,
        platform="telegram",
        connection_id=row.id,
        destination=destination,
        content=text_value,
        status=PublicationStatus.PUBLISHING.value,
    )
    session.add(pub)
    pub_id = pub.id = pub.id or __import__("uuid").uuid4()
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        return None, {"id": str(item_id), "result": "DUPLICATE", "status": "UNKNOWN"}
    return pub_id, None


async def send_one(session: AsyncSession, row, publisher: SafePublisher, item_id: UUID, source: str, destination: str | None = None, allow_reclaim: str | bool = False) -> dict:
    inner = publisher.inner
    destination = destination or row.details["destination"]
    try:
        art, is_post = await _load(session, item_id, source)
        kind = art.kind.value
        if kind not in SENDABLE_KINDS and not is_post:
            return {"id": str(item_id), "result": "SKIPPED", "reason": f"نوع غير مدعوم: {kind}"}
        text_value = (art.content or "").strip() if is_post else telegram_publish_text(art)
        note = None
        if is_post:
            post = await session.get(PostModel, item_id)
            if post is not None and post.visual_artifact_id is not None:
                note = "منشور له وسيط مرفق؛ أُرسل النص فقط."
        media = mime = None
        if kind in MEDIA_KINDS and not is_post:
            if not art.storage_uri:
                return {"id": str(item_id), "result": "SKIPPED", "reason": "لا يوجد ملف مخزن"}
            try:
                media = await S3ArtifactStorage.from_environment().get_bytes(art.storage_uri)
            except (ArtifactStorageError, ValueError):
                return {"id": str(item_id), "result": "FAILED", "reason": "تعذرت قراءة الملف من التخزين"}
            mime = art.mime_type
            if not text_value.strip():
                text_value = _fallback_caption(art)
                if not text_value:
                    return {"id": str(item_id), "result": "SKIPPED", "reason": "لا شرح ولا عنوان للوسيط"}
        elif not text_value:
            return {"id": str(item_id), "result": "SKIPPED", "reason": "نص فارغ"}
        filename = str((art.metadata or {}).get("original_filename") or "")
        pub_id, dup = await _claim(session, row, art, item_id, is_post, text_value, allow_reclaim)
        if dup is not None:
            return dup
    except Exception as exc:  # per-item isolation: one bad item never stops the batch
        await session.rollback()
        return {"id": str(item_id), "result": "FAILED", "reason": type(exc).__name__}
    ids: list[str] = []
    total = 0
    try:
        if media is not None:
            head = text_value if len(text_value) <= CAPTION_LIMIT else _short_caption(art, text_value)
            extra = {"media_kind": kind, "media_filename": filename} if kind in MEDIA_KINDS - {"IMAGE", "VIDEO"} else {}
            parts = [None] + ([] if text_value == head else split_text(text_value))
            total = len(parts)
        else:
            head = ""
            parts = split_text(text_value)
            total = len(parts)
        for index, chunk in enumerate(parts):
            if index:
                await asyncio.sleep(PART_PAUSE_SECONDS)
            if chunk is None:
                res = await _publish(inner, destination=destination, content=head, media=media, media_mime_type=mime, **extra)
            else:
                res = await _publish(inner, destination=destination, content=chunk)
            ids.append(res.external_id)
            await session.execute(update(PublicationModel).where(PublicationModel.id == pub_id).values(external_ids=list(ids), external_id=ids[0], error_message=f"أُرسل {len(ids)} من {total} جزء"))
            await session.commit()
    except Exception as exc:
        definitive = _definitive_rejection(exc) and not ids
        await session.rollback()
        await session.execute(update(PublicationModel).where(PublicationModel.id == pub_id).values(
            status=PublicationStatus.FAILED.value if definitive else PublicationStatus.PUBLISHING.value,
            error_message=("رفض Telegram الطلب؛ لم يُرسل شيء." if definitive else f"النتيجة غير محسومة بعد {len(ids)} من {total} جزء؛ راجع القناة قبل إعادة المحاولة. [error={_error_detail(exc)['error']}]")))
        await session.commit()
        return {"id": str(item_id), "result": "FAILED" if definitive else "UNSETTLED", "parts_sent": len(ids), "publication_id": str(pub_id), **_error_detail(exc)}
    await session.execute(update(PublicationModel).where(PublicationModel.id == pub_id).values(status=PublicationStatus.PUBLISHED.value, published_at=datetime.now(timezone.utc), error_message=note))
    await session.commit()
    out = {"id": str(item_id), "result": "SENT", "message_ids": ids, "publication_id": str(pub_id)}
    if note:
        out["note"] = note
    return out


async def send_drafts(session: AsyncSession, uid: UUID, confirm_destination: str, items: list[tuple[UUID, str]], retry_unsettled: dict[UUID, str] | None = None) -> dict:
    retry_unsettled = retry_unsettled or {}
    if not set(retry_unsettled) <= {i for i, _ in items}:
        raise ValueError("retry_unsettled يجب أن تكون ضمن المواد المرسلة.")
    if any(v not in RECLAIMABLE_ERRORS for v in retry_unsettled.values()):
        raise ValueError("فئة الخطأ غير مسموح بها لإعادة المحاولة.")
    if not 1 <= len(items) <= MAX_ITEMS_PER_CALL:
        raise ValueError(f"الحد الأقصى {MAX_ITEMS_PER_CALL} مواد في الطلب.")
    if len({i for i, _ in items}) != len(items):
        raise ValueError("مواد مكررة في الطلب.")
    row, token = await _guard(session, uid, confirm_destination)
    # Validate every id exists before the first send.
    missing = []
    for item_id, source in items:
        try:
            await _load(session, item_id, source)
        except LookupError:
            missing.append(str(item_id))
    if missing:
        raise LookupError("معرفات غير موجودة، لم يُرسل شيء: " + ",".join(missing))
    destination = row.details["destination"]
    publisher = SafePublisher(token=token, destination=destination)
    results = []
    for index, (item_id, source) in enumerate(items):
        if index:
            await asyncio.sleep(SEND_PAUSE_SECONDS)
        results.append(await send_one(session, row, publisher, item_id, source, destination, retry_unsettled.get(item_id, False)))
    counts = {name.lower(): sum(1 for r in results if r["result"] == name) for name in ("SENT", "SKIPPED", "DUPLICATE", "FAILED", "UNSETTLED")}
    return {"destination": destination, **counts, "results": results}
