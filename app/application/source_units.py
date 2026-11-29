"""Stored typed units over imported source items (plan M2). A unit is a span of an item's content plus a type from
the open registry. A relation links two stored units. Nothing here is a quality claim: units and relations are
created by explicit calls (a person or a reviewed pipeline), never inferred silently."""
from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID, uuid4

from sqlalchemy.exc import IntegrityError

from app.domain.knowledge_model import RELATION_KINDS, UnitTypeRegistry
from app.infrastructure.database.models import SourceItemModel, SourceUnitModel, SourceUnitRelationModel

MAX_UNIT_CHARS = 4000


class UnitError(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Reference:
    registration_id: UUID
    item_id: UUID
    title: str
    external_id: str
    span_start: int
    span_end: int
    state: str   # "ok" | "source_changed" | "source_missing"


async def add_unit(session, item_id: UUID, unit_type: str, start: int, end: int, registry: UnitTypeRegistry | None = None,
                   expected_sha256: str | None = None) -> SourceUnitModel:
    reg = registry or UnitTypeRegistry()
    if not reg.is_valid(unit_type):
        raise UnitError("UNIT_TYPE_UNKNOWN")
    item = await session.get(SourceItemModel, item_id)
    if item is None:
        raise UnitError("ITEM_NOT_FOUND")
    if item.missing_upstream:
        raise UnitError("ITEM_MISSING_UPSTREAM")
    if expected_sha256 is not None and expected_sha256 != item.content_sha256:
        raise UnitError("SOURCE_CHANGED_SINCE_VIEW")   # offsets were chosen on text that is no longer the stored text
    if not (0 <= start < end <= len(item.content)) or end - start > MAX_UNIT_CHARS:
        raise UnitError("SPAN_INVALID")
    text = item.content[start:end]
    if not text.strip():
        raise UnitError("UNIT_EMPTY")
    unit = SourceUnitModel(id=uuid4(), item_id=item.id, unit_type=unit_type, text=text, span_start=start, span_end=end, item_sha256=item.content_sha256)
    session.add(unit)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise UnitError("UNIT_EXISTS") from None
    return unit


async def reference_of(session, unit: SourceUnitModel) -> Reference:
    """Where the unit comes from, and whether that source text still matches. Never silently follows a changed source."""
    item = await session.get(SourceItemModel, unit.item_id)
    if item is None:
        return Reference(UUID(int=0), unit.item_id, "", "", unit.span_start, unit.span_end, "source_missing")
    same = item.content_sha256 == unit.item_sha256 and item.content[unit.span_start:unit.span_end] == unit.text
    return Reference(item.registration_id, item.id, item.title, item.external_id, unit.span_start, unit.span_end, "ok" if same else "source_changed")


async def add_relation(session, from_unit_id: UUID, to_unit_id: UUID, kind: str) -> SourceUnitRelationModel:
    if kind not in RELATION_KINDS:
        raise UnitError("RELATION_KIND_UNKNOWN")
    if from_unit_id == to_unit_id:
        raise UnitError("RELATION_SELF")
    a, b = await session.get(SourceUnitModel, from_unit_id), await session.get(SourceUnitModel, to_unit_id)
    if a is None or b is None:
        raise UnitError("UNIT_NOT_FOUND")
    ia, ib = await session.get(SourceItemModel, a.item_id), await session.get(SourceItemModel, b.item_id)
    cross = ia.registration_id != ib.registration_id
    rel = SourceUnitRelationModel(id=uuid4(), from_unit_id=a.id, to_unit_id=b.id, kind=kind, cross_source=cross)
    session.add(rel)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise UnitError("RELATION_EXISTS") from None
    return rel


MAX_COMPOSE_UNITS = 12


async def unit_view(session, unit_id: UUID) -> dict:
    from sqlalchemy import or_, select
    u = await session.get(SourceUnitModel, unit_id)
    if u is None:
        raise UnitError("UNIT_NOT_FOUND")
    ref = await reference_of(session, u)
    rels = (await session.execute(select(SourceUnitRelationModel).where(
        or_(SourceUnitRelationModel.from_unit_id == u.id, SourceUnitRelationModel.to_unit_id == u.id)).limit(200))).scalars().all()
    return {"id": str(u.id), "unit_type": u.unit_type, "text": u.text,
            "reference": {"registration_id": str(ref.registration_id), "item_id": str(ref.item_id), "title": ref.title,
                          "external_id": ref.external_id, "span_start": ref.span_start, "span_end": ref.span_end, "state": ref.state},
            "relations": [{"id": str(r.id), "kind": r.kind, "direction": "out" if r.from_unit_id == u.id else "in",
                           "other_unit_id": str(r.to_unit_id if r.from_unit_id == u.id else r.from_unit_id), "cross_source": r.cross_source} for r in rels]}


async def compose_from_units(session, unit_ids: list[UUID]) -> dict:
    """EXTRACTIVE composition: the answer is the stored unit texts in the order given, each tagged [n] with its source.
    Not a generated synthesis. Needs at least 3 distinct units from at least 2 registrations, every reference intact."""
    ids = list(dict.fromkeys(unit_ids))
    if len(ids) < 3:
        raise UnitError("COMPOSE_NEEDS_THREE_UNITS")
    if len(ids) > MAX_COMPOSE_UNITS:
        raise UnitError("COMPOSE_TOO_MANY_UNITS")
    pieces, regs = [], set()
    for n, uid in enumerate(ids, 1):
        v = await unit_view(session, uid)
        if v["reference"]["state"] != "ok":
            raise UnitError("COMPOSE_STALE_REFERENCE")
        regs.add(v["reference"]["registration_id"])
        pieces.append({"n": n, "unit_id": v["id"], "unit_type": v["unit_type"], "text": v["text"], "reference": v["reference"]})
    if len(regs) < 2:
        raise UnitError("COMPOSE_NEEDS_TWO_SOURCES")
    return {"mode": "extractive", "source_count": len(regs), "unit_count": len(pieces),
            "answer": " ".join(f"{p['text'].strip()} [{p['n']}]" for p in pieces), "pieces": pieces}


CONTEXT_CHARS = 400
MAX_LIST = 100


LIST_TEXT_CHARS = 600


async def list_units(session, limit: int = MAX_LIST) -> dict:
    """Newest units first, bounded. Each row carries its reference state so a stale unit is visible in the list.
    Three queries in total (units, items, registrations), never one per row. Text is cut to LIST_TEXT_CHARS in the list."""
    from sqlalchemy import select
    from app.infrastructure.database.models import SourceRegistrationModel
    n = max(1, min(int(limit), MAX_LIST))
    rows = (await session.execute(select(SourceUnitModel).order_by(SourceUnitModel.created_at.desc(), SourceUnitModel.id).limit(n + 1))).scalars().all()
    more, rows = len(rows) > n, rows[:n]
    item_ids = {u.item_id for u in rows}
    items = {i.id: i for i in (await session.execute(select(SourceItemModel).where(SourceItemModel.id.in_(item_ids)))).scalars().all()} if item_ids else {}
    reg_ids = {i.registration_id for i in items.values()}
    regs = {r.id: r for r in (await session.execute(select(SourceRegistrationModel).where(SourceRegistrationModel.id.in_(reg_ids)))).scalars().all()} if reg_ids else {}
    out = []
    for u in rows:
        it = items.get(u.item_id)
        if it is None:
            state, reg, title = "source_missing", None, ""
        else:
            same = it.content_sha256 == u.item_sha256 and it.content[u.span_start:u.span_end] == u.text
            state, reg, title = ("ok" if same else "source_changed"), regs.get(it.registration_id), it.title
        out.append({"id": str(u.id), "unit_type": u.unit_type, "text": u.text[:LIST_TEXT_CHARS], "text_truncated": len(u.text) > LIST_TEXT_CHARS,
                    "state": state, "source_name": (reg.display_name or reg.locator) if reg is not None else None, "title": title})
    return {"units": out, "truncated": more, "limit": n}


async def open_source(session, unit_id: UUID) -> dict:
    """Open the unit's source: the reference plus the passage in its surrounding text. The surrounding text is shown
    only while the source still matches the unit (state ok). A changed or missing source is reported, never followed."""
    from app.infrastructure.database.models import SourceRegistrationModel
    u = await session.get(SourceUnitModel, unit_id)
    if u is None:
        raise UnitError("UNIT_NOT_FOUND")
    ref = await reference_of(session, u)
    reg = await session.get(SourceRegistrationModel, ref.registration_id) if ref.state != "source_missing" else None
    out = {"unit_id": str(u.id), "state": ref.state, "title": ref.title, "external_id": ref.external_id,
           "source_name": (reg.display_name or reg.locator) if reg is not None else None,
           "connector_kind": reg.connector_kind if reg is not None else None,
           "saved_text": u.text, "span_start": u.span_start, "span_end": u.span_end, "context": None}
    if ref.state == "ok":
        item = await session.get(SourceItemModel, u.item_id)
        c = item.content
        a, b = max(0, u.span_start - CONTEXT_CHARS), min(len(c), u.span_end + CONTEXT_CHARS)
        out["context"] = {"before": c[a:u.span_start], "span": c[u.span_start:u.span_end], "after": c[u.span_end:b],
                          "truncated_before": a > 0, "truncated_after": b < len(c)}
    return out


MAX_ITEMS_LIST = 100
MAX_CONTENT_WINDOW = 8000


async def list_items(session, registration_id: UUID, limit: int = 50) -> dict:
    from sqlalchemy import func, select
    n = max(1, min(int(limit), MAX_ITEMS_LIST))
    q = (select(SourceItemModel.id, SourceItemModel.title, SourceItemModel.external_id, SourceItemModel.missing_upstream,
                func.length(SourceItemModel.content))
         .where(SourceItemModel.registration_id == registration_id).order_by(SourceItemModel.title, SourceItemModel.id).limit(n + 1))
    rows = (await session.execute(q)).all()
    return {"items": [{"id": str(r[0]), "title": r[1], "external_id": r[2], "missing_upstream": bool(r[3]), "length": int(r[4])} for r in rows[:n]],
            "truncated": len(rows) > n, "limit": n}


async def read_item_window(session, item_id: UUID, offset: int, limit: int) -> dict:
    """A bounded window of an item's text, offsets in characters (Python code points, the same unit unit spans use)."""
    item = await session.get(SourceItemModel, item_id)
    if item is None:
        raise UnitError("ITEM_NOT_FOUND")
    total = len(item.content)
    off = max(0, min(int(offset), total))
    n = max(1, min(int(limit), MAX_CONTENT_WINDOW))
    return {"item_id": str(item.id), "title": item.title, "missing_upstream": bool(item.missing_upstream),
            "content_sha256": item.content_sha256, "offset": off, "text": item.content[off:off + n], "total": total,
            "has_more": off + n < total, "has_previous": off > 0, "max_unit_chars": MAX_UNIT_CHARS}
