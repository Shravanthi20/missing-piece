"""The shared hosted demo: the presenter lock, the optional admin token, auto-reset, /health and CORS."""
import os
import sys
import time

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

os.environ["DATABASE_URL"] = "sqlite:///./test_spot.db"
os.environ["LLM_ENABLED"] = "false"

import pytest
from fastapi.testclient import TestClient

import clock
import demo_guard
from config import settings
from database import Base, SessionLocal, engine
from main import app
from seed import seed_database
from trust import queue

A = {"X-Demo-Client": "tab-presenter"}
B = {"X-Demo-Client": "tab-judge"}


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    settings.LLM_ENABLED = False
    monkeypatch.setattr(settings, "DEMO_CLOCK", "10:15")
    monkeypatch.setattr(settings, "DEMO_ADMIN_TOKEN", "")
    monkeypatch.setattr(settings, "DEMO_AUTO_RESET_MINUTES", 0.0)
    queue.use_client(None)
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_database(db, reset=False)
    demo_guard.clear()
    yield
    demo_guard.clear()
    clock.resume()
    clock.set_offset(0)


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


# ---------- /health ----------

def test_health_is_cheap(client, monkeypatch):
    def no_clock():
        raise AssertionError("/health must not read the shop clock (a database read)")

    monkeypatch.setattr(clock, "offset_seconds", no_clock)
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert "x-shop-offset" not in r.headers
    assert client.head("/health").status_code == 200


# ---------- the presenter lock ----------

def test_walkthrough_heartbeat_locks_demo_controls_for_other_tabs(client):
    assert client.post("/demo/clock/pause", headers=A).status_code == 200
    assert demo_guard.holder() == "tab-presenter"

    for path, body in (
        ("/demo/reset", None),
        ("/demo/advance", {"minutes": 15}),
        ("/demo/clock/pause", None),
        ("/demo/clock/resume", None),
        ("/demo/booked-check", None),
        ("/events", {"type": "walk_in"}),
        ("/system/llm", {"enabled": False}),
    ):
        r = client.post(path, json=body, headers=B)
        assert r.status_code == 423, path
        assert "presentation is running" in r.json()["detail"].lower()
    # A request with no tab id at all is another visitor too
    assert client.post("/demo/reset").status_code == 423

    # Watching is fine, and every answer tells the other tab a presentation is running
    s = client.get("/system/status", headers=B)
    assert s.status_code == 200 and s.headers["x-demo-locked"] == "1"
    assert client.get("/system/status", headers=A).headers["x-demo-locked"] == ""
    # Ordinary app use is not blocked
    assert client.get("/board", headers=B).status_code == 200

    # The presenter keeps control; the clock is still held
    assert client.post("/demo/advance", json={"minutes": 15}, headers=A).status_code == 200
    assert clock.paused()

    # The walkthrough ends: the lock is given back
    assert client.post("/demo/clock/resume", headers=A).status_code == 200
    assert demo_guard.holder() is None
    assert client.post("/demo/advance", json={"minutes": 15}, headers=B).status_code == 200
    assert client.get("/system/status", headers=B).headers["x-demo-locked"] == ""


def test_lock_lapses_when_the_heartbeat_stops(client, monkeypatch):
    assert client.post("/demo/clock/pause", headers=A).status_code == 200
    assert client.post("/demo/advance", json={"minutes": 15}, headers=B).status_code == 423
    # The last heartbeat was longer ago than the clock's own stale limit
    monkeypatch.setattr(demo_guard, "_beat", time.time() - clock.PAUSE_STALE_SECONDS - 5)
    assert demo_guard.holder() is None
    assert client.post("/demo/clock/pause", headers=B).status_code == 200  # another presenter may start now
    assert demo_guard.holder() == "tab-judge"


def test_reset_by_the_presenter_keeps_the_lock(client):
    client.post("/demo/clock/pause", headers=A)
    assert client.post("/demo/reset", headers=A).status_code == 200
    assert demo_guard.holder() == "tab-presenter"
    assert client.post("/demo/reset", headers=B).status_code == 423


def test_no_lock_without_a_tab_id(client):
    """Scripts and older screens that send no X-Demo-Client pause the clock as before, without locking."""
    assert client.post("/demo/clock/pause").status_code == 200
    assert demo_guard.holder() is None
    assert client.post("/demo/advance", json={"minutes": 15}, headers=B).status_code == 200


# ---------- DEMO_ADMIN_TOKEN ----------

def test_admin_token_guards_demo_controls(client, monkeypatch):
    monkeypatch.setattr(settings, "DEMO_ADMIN_TOKEN", "s3cret")
    for path, body in (("/demo/reset", None), ("/demo/advance", {"minutes": 15}), ("/demo/clock/pause", None),
                       ("/events", {"type": "walk_in"}), ("/system/llm", {"enabled": False})):
        r = client.post(path, json=body)
        assert r.status_code == 401, path
        assert "presenter link" in r.json()["detail"]
        assert client.post(path, json=body, headers={"X-Demo-Token": "wrong"}).status_code == 401
    ok = {"X-Demo-Token": "s3cret", **A}
    assert client.post("/demo/advance", json={"minutes": 15}, headers=ok).status_code == 200
    assert client.post("/demo/clock/pause", headers=ok).status_code == 200
    assert client.post("/demo/clock/resume", headers=ok).status_code == 200
    # Everything else is open to every visitor
    assert client.get("/system/status").status_code == 200
    assert client.get("/board").status_code == 200


def test_without_token_demo_controls_stay_open(client):
    assert client.post("/demo/advance", json={"minutes": 15}).status_code == 200
    assert client.post("/demo/reset").status_code == 200


# ---------- DEMO_AUTO_RESET_MINUTES ----------

def test_auto_reset_after_idle(client, monkeypatch):
    monkeypatch.setattr(settings, "DEMO_AUTO_RESET_MINUTES", 1.0)
    demo_guard.was_reset()
    assert not demo_guard.auto_reset_due(time.time() + 3600)  # a clean morning is left alone

    before = client.get("/system/status").json()["demo_epoch"]
    assert client.post("/demo/advance", json={"minutes": 15}).status_code == 200  # someone used it
    assert not demo_guard.auto_reset_due()  # just now
    assert demo_guard.auto_reset_due(time.time() + 61)

    # Never during a presentation
    client.post("/demo/clock/pause", headers=A)
    assert not demo_guard.auto_reset_due(time.time() + 61)
    client.post("/demo/clock/resume", headers=A)

    monkeypatch.setattr(demo_guard, "_last_activity", time.time() - 120)
    monkeypatch.setattr(demo_guard, "_dirty", True)
    assert demo_guard.auto_reset() is True
    assert client.get("/system/status").json()["demo_epoch"] != before
    assert not demo_guard.auto_reset_due(time.time() + 3600)


def test_auto_reset_off_by_default(client):
    client.post("/demo/advance", json={"minutes": 15})
    assert not demo_guard.auto_reset_due(time.time() + 10 ** 6)


# ---------- CORS (the app on one host, the API on another) ----------

def test_cross_origin_refusal_is_readable(client):
    client.post("/demo/clock/pause", headers=A)
    pre = client.options("/demo/reset", headers={
        "Origin": "https://missing-piece.example.app",
        "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "x-demo-client,x-demo-token,content-type",
    })
    assert pre.status_code == 200
    r = client.post("/demo/reset", headers={**B, "Origin": "https://missing-piece.example.app"})
    assert r.status_code == 423
    assert r.headers.get("access-control-allow-origin") in ("*", "https://missing-piece.example.app")
    s = client.get("/system/status", headers={**B, "Origin": "https://missing-piece.example.app"})
    exposed = s.headers.get("access-control-expose-headers", "").lower()
    assert "x-shop-offset" in exposed and "x-demo-locked" in exposed


# ---------- a reset while screens are open ----------

def test_a_request_during_a_reset_waits_for_it_and_gets_the_fresh_day(client):
    """A screen that polls while the tables are being rebuilt waits, then gets an answer: never a 500."""
    import threading

    from spot import router as spot_router
    from workflow.locks import resetting

    started, release = threading.Event(), threading.Event()
    real = spot_router._rebuild

    def slow_rebuild():
        started.set()
        release.wait(5)
        return real()

    spot_router._rebuild = slow_rebuild
    try:
        reset = threading.Thread(target=lambda: client.post("/demo/reset"))
        reset.start()
        assert started.wait(5) and resetting.is_set()
        answer = {}
        poll = threading.Thread(target=lambda: answer.update(r=client.get("/schedule", params={"store_id": 1})))
        poll.start()
        time.sleep(0.3)
        assert poll.is_alive()  # held back while the reset runs
        release.set()
        reset.join(10)
        poll.join(10)
        assert answer["r"].status_code == 200 and not resetting.is_set()
    finally:
        spot_router._rebuild = real
        release.set()


def test_a_link_made_during_a_reset_gives_way_to_the_saved_one(client, monkeypatch):
    """A screen made a fresh link for Sarah while the reset rebuilt the tables: the reset keeps her saved link."""
    from models import AppState
    from workflow.links import ro_for, token_for

    with SessionLocal() as db:
        saved = token_for(4521, db)
        db.commit()
    from spot import router as spot_router

    real_seed = spot_router.seed_database

    def seed_then_a_screen_asks(db, reset=False):
        real_seed(db, reset=reset)
        with SessionLocal() as other:  # another request, between the rebuild and the links coming back
            token_for(4521, other)
            other.commit()

    monkeypatch.setattr(spot_router, "seed_database", seed_then_a_screen_asks)
    assert client.post("/demo/reset").status_code == 200
    with SessionLocal() as db:
        assert db.query(AppState).filter(AppState.key == "link_of:4521").count() == 1
        assert token_for(4521, db) == saved and ro_for(saved, db) == 4521


def test_two_screens_making_the_same_first_link_get_the_same_one(monkeypatch):
    """Both looked, found no link, and made one: the second gets the first one's link, not an error."""
    from workflow import links

    with SessionLocal() as db:
        first = links.token_for(4521, db)
        db.commit()
    real_get = links._get
    calls = {"n": 0}

    def missed_once(key, db):  # this screen looked just before the other one saved its link
        calls["n"] += 1
        return None if calls["n"] == 1 else real_get(key, db)

    monkeypatch.setattr(links, "_get", missed_once)
    with SessionLocal() as db:
        assert links.token_for(4521, db) == first
        db.commit()
