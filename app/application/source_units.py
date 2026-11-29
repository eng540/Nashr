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


async def add_unit(session, item_id: UUID, unit_type: str, start: int, end: int, registry: UnitTypeRegistry | None = None) -> SourceUnitModel:
    reg = registry or UnitTypeRegistry()
    if not reg.is_valid(unit_type):
        raise UnitError("UNIT_TYPE_UNKNOWN")
    item = await session.get(SourceItemModel, item_id)
    if item is None:
        raise UnitError("ITEM_NOT_FOUND")
    if item.missing_upstream:
        raise UnitError("ITEM_MISSING_UPSTREAM")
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
