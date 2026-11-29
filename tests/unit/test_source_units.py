"""Stored typed units + relations over source items (plan M2 storage). SQLite via real models; PG proof is separate."""
import hashlib
import importlib.util
import pathlib
import threading
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.application import source_units as su
from app.domain.knowledge_model import BASE_TYPES, RELATION_KINDS, UnitTypeRegistry
from app.infrastructure.database.models import SourceItemModel, SourceRegistrationModel, SourceUnitModel, SourceUnitRelationModel

TABLES = [SourceRegistrationModel.__table__, SourceItemModel.__table__, SourceUnitModel.__table__, SourceUnitRelationModel.__table__]
A_TEXT = "الطاقة الشمسية تنمو بسرعة. لا تزال الكلفة تنخفض كل عام. مثال: مشروع سكاكا."
B_TEXT = "الطاقة الشمسية لا تنمو بسرعة في الشتاء."


class Shim:
    def __init__(self, eng): self.s = Session(eng)
    async def execute(self, q): return self.s.execute(q)
    async def get(self, m, pk): return self.s.get(m, pk)
    def add(self, o): self.s.add(o)
    async def commit(self): self.s.commit()
    async def rollback(self): self.s.rollback()


@pytest.fixture()
def env():
    eng = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    for t in TABLES: t.create(eng)
    s = Shim(eng)
    items = {}
    for key, body in (("a", A_TEXT), ("a2", "نص ثان من المصدر نفسه للتجربة"), ("b", B_TEXT)):
        reg_key = "b" if key == "b" else "a"
        if reg_key not in items:
            r = SourceRegistrationModel(id=uuid4(), connector_kind="text", locator=f"loc-{reg_key}", display_name=reg_key)
            s.add(r); s.s.commit(); items[reg_key] = r.id
        it = SourceItemModel(id=uuid4(), registration_id=items[reg_key], external_id=f"e-{key}", title=key, content=body,
                             content_sha256=hashlib.sha256(body.encode()).hexdigest(), mime_type="text/plain")
        s.add(it); s.s.commit()
        items["i_" + key] = it.id
    return s, items


@pytest.mark.asyncio
async def test_every_base_type_and_a_registered_custom_type_store_with_a_reference_that_reads_back(env):
    s, ix = env
    reg = UnitTypeRegistry(); reg.register("hypothesis")
    for i, t in enumerate(list(BASE_TYPES) + ["hypothesis"]):
        u = await su.add_unit(s, ix["i_a"], t, i, i + 6, reg)
        assert u.unit_type == t and u.text == A_TEXT[i:i + 6]
        ref = await su.reference_of(s, u)
        assert ref.state == "ok" and ref.item_id == ix["i_a"] and ref.registration_id == ix["a"] and (ref.span_start, ref.span_end) == (i, i + 6)
    assert len(BASE_TYPES) == 7


@pytest.mark.asyncio
async def test_unit_length_boundary_4000_ok_4001_refused(env):
    s, ix = env
    body = "ن" * 4001 + " "
    it = s.s.get(SourceItemModel, ix["i_a2"]); it.content = body; it.content_sha256 = hashlib.sha256(body.encode()).hexdigest(); s.s.commit()
    assert su.MAX_UNIT_CHARS == 4000 and len(body) == 4002
    ok = await su.add_unit(s, ix["i_a2"], "fact", 0, 4000)
    assert len(ok.text) == 4000
    with pytest.raises(su.UnitError) as e:
        await su.add_unit(s, ix["i_a2"], "fact", 0, 4001)
    assert e.value.code == "SPAN_INVALID"
    with pytest.raises(su.UnitError) as e:
        await su.add_unit(s, ix["i_a2"], "quote", 1, 4002)       # 4001 chars from offset 1, still too long
    assert e.value.code == "SPAN_INVALID"
    assert (await su.add_unit(s, ix["i_a2"], "quote", 1, 4001)).text == "ن" * 4000


@pytest.mark.asyncio
async def test_items_with_units_cannot_be_deleted_and_nothing_is_lost(env):
    """Retention contract: no silent knowledge loss. FK is RESTRICT (SQLite enforced here via PRAGMA, PG proven separately)."""
    s, ix = env
    s.s.execute(text("PRAGMA foreign_keys=ON")); s.s.commit()
    a = await su.add_unit(s, ix["i_a"], "fact", 0, 10); b = await su.add_unit(s, ix["i_b"], "fact", 0, 10)
    await su.add_relation(s, a.id, b.id, "contradicts")
    for target in (SourceItemModel, SourceRegistrationModel):
        row = s.s.get(target, ix["i_a"] if target is SourceItemModel else ix["a"])
        with pytest.raises(IntegrityError):
            s.s.delete(row); s.s.commit()
        s.s.rollback()
    assert s.s.query(SourceUnitModel).count() == 2 and s.s.query(SourceUnitRelationModel).count() == 1
    assert (await su.reference_of(s, a)).state == "ok"
    # an item without units is still deletable (the restriction is only about derived knowledge)
    s.s.delete(s.s.get(SourceItemModel, ix["i_a2"])); s.s.commit()


@pytest.mark.asyncio
async def test_rejections(env):
    s, ix = env
    cases = [(dict(unit_type="nonsense", start=0, end=5), "UNIT_TYPE_UNKNOWN"), (dict(unit_type="fact", start=5, end=5), "SPAN_INVALID"),
             (dict(unit_type="fact", start=-1, end=5), "SPAN_INVALID"), (dict(unit_type="fact", start=0, end=10 ** 6), "SPAN_INVALID"),
             (dict(unit_type="fact", start=len(A_TEXT) - 1, end=len(A_TEXT) + 1), "SPAN_INVALID")]
    for kw, code in cases:
        with pytest.raises(su.UnitError) as e:
            await su.add_unit(s, ix["i_a"], kw["unit_type"], kw["start"], kw["end"])
        assert e.value.code == code
    with pytest.raises(su.UnitError) as e:
        await su.add_unit(s, uuid4(), "fact", 0, 3)
    assert e.value.code == "ITEM_NOT_FOUND"
    it = s.s.get(SourceItemModel, ix["i_a2"]); it.content = "   x   "; s.s.commit()   # whitespace-only slice
    with pytest.raises(su.UnitError) as e:
        await su.add_unit(s, ix["i_a2"], "fact", 0, 3)
    assert e.value.code == "UNIT_EMPTY"
    it.missing_upstream = True; s.s.commit()
    with pytest.raises(su.UnitError) as e:
        await su.add_unit(s, ix["i_a2"], "fact", 3, 4)
    assert e.value.code == "ITEM_MISSING_UPSTREAM"
    await su.add_unit(s, ix["i_a"], "fact", 0, 10)
    with pytest.raises(su.UnitError) as e:
        await su.add_unit(s, ix["i_a"], "fact", 0, 10)
    assert e.value.code == "UNIT_EXISTS"
    assert s.s.query(SourceUnitModel).count() == 1      # failed adds stored nothing


@pytest.mark.asyncio
async def test_reference_never_silently_follows_a_changed_or_deleted_source(env):
    s, ix = env
    u = await su.add_unit(s, ix["i_a"], "fact", 0, 20)
    it = s.s.get(SourceItemModel, ix["i_a"])
    it.content = "نص جديد تماما لا يشبه القديم أبدا وفيه كلمات اخرى"; it.content_sha256 = "f" * 64; s.s.commit()
    assert (await su.reference_of(s, u)).state == "source_changed"
    it.content = A_TEXT; s.s.commit()   # same text but hash differs: still not trusted
    assert (await su.reference_of(s, u)).state == "source_changed"
    it.content_sha256 = u.item_sha256; s.s.commit()
    assert (await su.reference_of(s, u)).state == "ok"
    it.content = "ن" * len(A_TEXT); s.s.commit()      # same hash recorded but the span text no longer matches (corruption)
    assert (await su.reference_of(s, u)).state == "source_changed"
    it.content = A_TEXT; s.s.commit()
    s.s.delete(it); s.s.commit()
    assert (await su.reference_of(s, u)).state == "source_missing"


@pytest.mark.asyncio
async def test_relation_across_two_sources_is_marked_cross_source_and_guarded(env):
    s, ix = env
    a1 = await su.add_unit(s, ix["i_a"], "fact", 0, 26)
    a2 = await su.add_unit(s, ix["i_a2"], "fact", 0, 5)
    b1 = await su.add_unit(s, ix["i_b"], "fact", 0, 20)
    r1 = await su.add_relation(s, a1.id, b1.id, "contradicts")
    assert r1.cross_source is True
    r2 = await su.add_relation(s, a1.id, a2.id, "supports")
    assert r2.cross_source is False
    for args, code in (((a1.id, a1.id, "supports"), "RELATION_SELF"), ((a1.id, b1.id, "made_up"), "RELATION_KIND_UNKNOWN"),
                       ((a1.id, uuid4(), "supports"), "UNIT_NOT_FOUND"), ((a1.id, b1.id, "contradicts"), "RELATION_EXISTS")):
        with pytest.raises(su.UnitError) as e:
            await su.add_relation(s, *args)
        assert e.value.code == code
    assert await su.add_relation(s, b1.id, a1.id, "contradicts")     # direction matters: reverse is a distinct row
    assert s.s.query(SourceUnitRelationModel).count() == 3


@pytest.mark.asyncio
async def test_database_enforces_what_the_service_enforces(env):
    s, ix = env
    a1 = await su.add_unit(s, ix["i_a"], "fact", 0, 10); b1 = await su.add_unit(s, ix["i_b"], "fact", 0, 10)
    for sql in ("insert into source_unit_relations(id,from_unit_id,to_unit_id,kind,cross_source) values (:i,:a,:b,'bogus',1)",
                "insert into source_unit_relations(id,from_unit_id,to_unit_id,kind,cross_source) values (:i,:a,:a,'supports',0)",
                "insert into source_units(id,item_id,unit_type,text,span_start,span_end,item_sha256) values (:i,:it,'fact','x',5,5,'h')"):
        with pytest.raises(IntegrityError):
            s.s.execute(text(sql), {"i": str(uuid4()), "a": a1.id.hex, "b": b1.id.hex, "it": ix["i_a"].hex}); s.s.commit()
        s.s.rollback()


def test_migration_0091_is_single_head_and_matches_the_vocabulary():
    from alembic.config import Config
    from alembic.script import ScriptDirectory
    root = pathlib.Path(__file__).parents[2]
    sd = ScriptDirectory.from_config(Config(str(root / "alembic.ini")))
    assert sd.get_heads() == ["0091_source_units"]
    spec = importlib.util.spec_from_file_location("m0091", root / "alembic/versions/0091_source_units.py")
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
    fk = next(iter(SourceUnitModel.__table__.c.item_id.foreign_keys))
    assert fk.ondelete == "RESTRICT" and "ondelete='RESTRICT'" in (root / "alembic/versions/0091_source_units.py").read_text()
    assert m.down_revision == "0090_source_registrations" and tuple(m.KINDS) == tuple(RELATION_KINDS)
    ck = next(c for c in SourceUnitRelationModel.__table__.constraints if getattr(c, "name", "") == "ck_source_unit_relations_kind")
    assert all(f"'{k}'" in str(ck.sqltext) for k in RELATION_KINDS)
