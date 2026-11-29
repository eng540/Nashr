"""ORM parity for three DB guards that migrations already create (0006, 0010, 0015). No DDL revision, no behavior change.

Behavior is proven on the REAL models via Base.metadata.create_all on SQLite, and the PostgreSQL DDL is compiled from the
same declarations (a PG run is documented in the delta report)."""
import uuid

import pytest
from sqlalchemy import create_engine, text, inspect
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.schema import CreateIndex

from app.infrastructure.database.models import Base


def _index(table, name):
    return next(i for i in Base.metadata.tables[table].indexes if i.name == name)


def test_postgres_ddl_matches_migrations_exactly():
    ddl = lambda t, n: str(CreateIndex(_index(t, n)).compile(dialect=postgresql.dialect())).strip()
    assert ddl("discovery_jobs", "uq_discovery_jobs_active_source") == \
        "CREATE UNIQUE INDEX uq_discovery_jobs_active_source ON discovery_jobs (source_id) WHERE status IN ('QUEUED', 'RUNNING')"
    assert ddl("prompt_template_versions", "uq_prompt_template_versions_active") == \
        "CREATE UNIQUE INDEX uq_prompt_template_versions_active ON prompt_template_versions (prompt_template_id) WHERE status = 'PUBLISHED'"
    uq = next(c for c in Base.metadata.tables["publications"].constraints if c.name == "uq_publications_post_platform_destination")
    assert [c.name for c in uq.columns] == ["post_id", "platform", "destination"]


@pytest.fixture()
def engine():
    e = create_engine("sqlite://")
    Base.metadata.create_all(e)
    return e


def _ins(c, table, **v):
    cols = ",".join(v)
    c.execute(text(f"insert into {table}({cols}) values ({','.join(':' + k for k in v)})"), v)


def test_sqlite_create_all_partial_unique_is_partial(engine):
    names = {i["name"]: i for t in ("discovery_jobs", "prompt_template_versions") for i in inspect(engine).get_indexes(t)}
    assert names["uq_discovery_jobs_active_source"]["unique"] and names["uq_prompt_template_versions_active"]["unique"]
    with engine.connect() as c:
        sql = " ".join(r[0] for r in c.exec_driver_sql("select sql from sqlite_master where name in ('uq_discovery_jobs_active_source','uq_prompt_template_versions_active')"))
    assert "WHERE status IN ('QUEUED', 'RUNNING')" in sql and "WHERE status = 'PUBLISHED'" in sql   # not unconditional


def _row(table, **given):
    """Fill every NOT NULL column that has no server default with a dummy, so raw inserts reach the guard under test."""
    from sqlalchemy import Integer, Boolean, DateTime
    v = dict(given)
    for col in Base.metadata.tables[table].columns:
        if col.name in v or col.nullable or col.server_default is not None:
            continue
        if col.name == "id" or col.name.endswith("_id"):
            v[col.name] = str(uuid.uuid4())
        elif isinstance(col.type, Boolean):
            v[col.name] = 0
        elif isinstance(col.type, Integer):
            v[col.name] = 0
        elif isinstance(col.type, DateTime):
            v[col.name] = "2026-01-01 00:00:00"
        else:
            v[col.name] = "x"
    return v


def _expect_violation(c, table, **v):
    with pytest.raises(IntegrityError) as ei:
        with c.begin_nested():
            _ins(c, table, **v)
    assert "UNIQUE" in str(ei.value).upper()      # the guard under test, not an unrelated NOT NULL


def test_discovery_jobs_many_inactive_one_active(engine):
    with engine.begin() as c:
        c.exec_driver_sql("PRAGMA foreign_keys=OFF")
        s = str(uuid.uuid4())
        for st in ("DONE", "FAILED", "DONE", "RUNNING"):
            _ins(c, "discovery_jobs", **_row("discovery_jobs", source_id=s, status=st))
        _expect_violation(c, "discovery_jobs", **_row("discovery_jobs", source_id=s, status="QUEUED"))
        _ins(c, "discovery_jobs", **_row("discovery_jobs", source_id=str(uuid.uuid4()), status="RUNNING"))   # other source ok


def test_prompt_versions_one_published(engine):
    with engine.begin() as c:
        c.exec_driver_sql("PRAGMA foreign_keys=OFF")
        t = str(uuid.uuid4())
        for n, st in enumerate(("DRAFT", "DRAFT", "ARCHIVED", "PUBLISHED"), 1):
            _ins(c, "prompt_template_versions", **_row("prompt_template_versions", prompt_template_id=t, version=n, status=st))
        _expect_violation(c, "prompt_template_versions", **_row("prompt_template_versions", prompt_template_id=t, version=9, status="PUBLISHED"))


def test_publications_unique_ignores_null_post(engine):
    with engine.begin() as c:
        c.exec_driver_sql("PRAGMA foreign_keys=OFF")
        g = dict(platform="telegram", destination="@d")
        _ins(c, "publications", **_row("publications", post_id=None, **g))
        _ins(c, "publications", **_row("publications", post_id=None, **g))      # NULL post_id unconstrained, like PG
        p = str(uuid.uuid4())
        _ins(c, "publications", **_row("publications", post_id=p, **g))
        _expect_violation(c, "publications", **_row("publications", post_id=p, **g))
        _ins(c, "publications", **_row("publications", post_id=p, platform="instagram", destination="@d"))
