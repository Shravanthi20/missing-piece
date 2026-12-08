"""Live updates (GET /stream): a saved change wakes open screens; reads, rollbacks and closed streams don't linger."""
import asyncio
import os
import sys
import threading

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

os.environ["DATABASE_URL"] = "sqlite:///./test_spot.db"
os.environ["LLM_ENABLED"] = "false"

import pytest
from fastapi.testclient import TestClient

import clock
import live
from config import settings
from database import Base, SessionLocal, engine
from main import app
from models import AppState, Technician
from seed import seed_database


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    settings.LLM_ENABLED = False
    monkeypatch.setattr(settings, "DEMO_CLOCK", "10:15")
    monkeypatch.setattr(settings, "DEMO_ADMIN_TOKEN", "")
    monkeypatch.setattr(settings, "DEMO_AUTO_RESET_MINUTES", 0.0)
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_database(db, reset=False)
    yield
    clock.resume()
    clock.set_offset(0)


def test_a_committed_change_bumps_the_version_and_a_read_does_not():
    before = live.version()
    with SessionLocal() as db:
        db.query(Technician).all()
        db.commit()  # nothing changed
    assert live.version() == before

    with SessionLocal() as db:
        db.add(AppState(key="live_test", value="1"))
        db.commit()
    assert live.version() == before + 1


def test_a_rolled_back_change_sends_nothing():
    before = live.version()
    with SessionLocal() as db:
        db.add(AppState(key="live_test", value="1"))
        db.flush()
        db.rollback()
        db.commit()
    assert live.version() == before


def test_a_bulk_update_counts_as_a_change():
    before = live.version()
    with SessionLocal() as db:
        db.query(Technician).filter(Technician.id == 101).update({"available": False})
        db.commit()
    assert live.version() == before + 1


def test_the_stream_sends_the_version_then_one_line_per_burst_of_changes():
    async def run():
        async def connected():
            return False

        gen = live.stream(connected, heartbeat=5, settle=0.2, lifetime=5)
        first = await gen.__anext__()
        assert first.startswith("retry: ") and f"data: {live.version()}" in first
        assert live.subscribers() >= 1

        # Three saves from other threads in quick succession: one signal, with the newest version
        def save_three():
            for _ in range(3):
                live.changed()

        threading.Thread(target=save_three).start()
        nxt = await asyncio.wait_for(gen.__anext__(), timeout=3)
        assert nxt == f"data: {live.version()}\n\n"
        await gen.aclose()

    before = live.subscribers()
    asyncio.run(run())
    assert live.subscribers() == before  # a closed stream is forgotten


def test_a_stream_sends_keep_alives_and_ends_by_itself():
    async def run():
        async def connected():
            return False

        lines = [line async for line in live.stream(connected, heartbeat=0.1, settle=0.05, lifetime=0.35)]
        assert lines[0].startswith("retry: ")
        assert any(line.startswith(": keep-alive") for line in lines[1:])

    asyncio.run(run())


def test_a_stream_stops_when_the_screen_has_gone():
    async def run():
        async def gone():
            return True

        return [line async for line in live.stream(gone, heartbeat=0.05, lifetime=5)]

    assert len(asyncio.run(run())) == 1  # only the first line: then it noticed and stopped


def test_get_stream_is_an_event_stream_for_any_origin(monkeypatch):
    monkeypatch.setattr(live, "LIFETIME_SECONDS", 0.3)
    monkeypatch.setattr(live, "HEARTBEAT_SECONDS", 0.1)
    with TestClient(app) as c:
        with c.stream("GET", "/stream", headers={"Origin": "https://example.vercel.app"}) as r:
            assert r.status_code == 200
            assert r.headers["content-type"].startswith("text/event-stream")
            assert r.headers["cache-control"].startswith("no-cache")
            body = "".join(r.iter_text())
    assert body.startswith("retry: 1000\ndata: ")
