"""Model metadata matches migration 0090 (read as text; the migration is never executed),
a duplicate really violates the model-derived schema (sync SQLite, tables from metadata),
and the API maps that violation to 409. No Postgres, no migration run."""
import pathlib
import re

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import UniqueConstraint, create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.infrastructure.database.models import SourceItemModel, SourceRegistrationModel

MIG = (pathlib.Path(__file__).parents[2] / "alembic/versions/0090_source_registrations.py").read_text()


def _uq(model):
    return {(c.name, tuple(col.name for col in c.columns)) for c in model.__table__.constraints if isinstance(c, UniqueConstraint)}


def test_model_unique_constraints_match_migration_text():
    expected = {SourceRegistrationModel: ("uq_source_registration_locator", ("connector_kind", "locator")),
                SourceItemModel: ("uq_source_item_external", ("registration_id", "external_id"))}
    for model, (name, cols) in expected.items():
        assert (name, cols) in _uq(model)
        pattern = r"UniqueConstraint\(" + r"\s*,\s*".join(f"'{c}'" for c in cols) + r"\s*,\s*name='" + name + "'"
        assert re.search(pattern, MIG), name


def test_duplicate_registration_violates_model_schema_on_sqlite():
    eng = create_engine("sqlite://")
    SourceRegistrationModel.__table__.create(eng)
    with Session(eng) as s:
        s.add(SourceRegistrationModel(connector_kind="rss", locator="https://e.org/f", display_name="a"))
        s.commit()
        s.add(SourceRegistrationModel(connector_kind="rss", locator="https://e.org/f", display_name="b"))
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()
        s.add(SourceRegistrationModel(connector_kind="text", locator="https://e.org/f", display_name="c"))
        s.commit()  # a different kind with the same locator is allowed


class _DupSession:
    def add(self, row): pass
    async def commit(self): raise IntegrityError("insert", {}, Exception("unique"))
    async def rollback(self): self.rolled = True


@pytest.mark.asyncio
async def test_register_maps_integrity_error_to_409(monkeypatch):
    from app.api import source_registrations as api
    from app.infrastructure.database.session import get_session
    monkeypatch.setenv("NASHR_SOURCE_INGEST_ALLOW_OPEN", "1")
    monkeypatch.setattr(api.source_fetch, "assert_public_url", lambda u: None)
    sess = _DupSession()
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[get_session] = lambda: sess
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as ac:
        r = await ac.post("/api/source-registrations", json={"connector_kind": "rss", "locator": "https://e.org/f"})
    assert r.status_code == 409
    assert sess.rolled
