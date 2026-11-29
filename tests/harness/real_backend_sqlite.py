"""Run the REAL FastAPI app (built SPA from frontend/dist) on an isolated SQLite file for a browser journey.
Only the two source tables are created. No Postgres, no migration. Usage: python -m tests.harness.real_backend_sqlite PORT DBFILE"""
import os
import sys
import threading

os.environ.setdefault("NASHR_SOURCE_INGEST_ALLOW_OPEN", "1")
import uvicorn
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.infrastructure.database.models import SourceItemModel, SourceRegistrationModel, SourceUnitModel, SourceUnitRelationModel
from app.infrastructure.database.session import get_session
from app.main import create_app

port, dbfile = int(sys.argv[1]), sys.argv[2]
eng = create_engine(f"sqlite:///{dbfile}", poolclass=StaticPool, connect_args={"check_same_thread": False})
SourceRegistrationModel.__table__.create(eng, checkfirst=True)
SourceItemModel.__table__.create(eng, checkfirst=True)
SourceUnitModel.__table__.create(eng, checkfirst=True)
SourceUnitRelationModel.__table__.create(eng, checkfirst=True)
LOCK = threading.Lock()


class SyncAsAsync:
    def __init__(self): self.s = Session(eng)
    async def execute(self, stmt):
        with LOCK: return self.s.execute(stmt)
    async def get(self, model, pk):
        with LOCK: return self.s.get(model, pk)
    def add(self, o): self.s.add(o)
    async def commit(self):
        with LOCK: self.s.commit()
    async def rollback(self):
        with LOCK: self.s.rollback()
    async def refresh(self, o):
        with LOCK: self.s.refresh(o)


async def override():
    sess = SyncAsAsync()
    try:
        yield sess
    finally:
        sess.s.close()

SLOW = float(os.environ.get("REAL_BACKEND_SLOW_FETCH", "0") or 0)
if SLOW:  # harness only: a deterministic, slow, offline fetch so two real HTTP syncs can overlap
    import time
    from app.application import source_fetch
    _RSS = ("<rss><channel><title>t</title><item><guid>1</guid><title>خبر</title>"
            "<description>نص الخبر الكامل للتجربة هنا</description></item></channel></rss>").encode()

    def _slow(url, deadline_s=0):
        time.sleep(SLOW)
        return _RSS, "application/rss+xml"
    source_fetch.fetch_document = _slow
app = create_app()
app.dependency_overrides[get_session] = override


@app.get("/__harness/items")   # HARNESS ONLY (never part of the app): lets a browser spec learn stored item ids
def _harness_items():
    with LOCK, Session(eng) as s:
        return [{"id": str(i.id), "external_id": i.external_id} for i in s.query(SourceItemModel).all()]
uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
