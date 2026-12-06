"""The presenter's walkthrough: told-time slips, plan notices, one shop clock, rounding, Done on plan, preflight, the held check."""
import os
import sys
from datetime import datetime, time, timedelta

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

os.environ["DATABASE_URL"] = "sqlite:///./test_spot.db"
os.environ["LLM_ENABLED"] = "false"

import pytest
from fastapi.testclient import TestClient

import clock
import replan.service as replan_service
import source.router as source_router
from config import settings
from database import Base, SessionLocal, engine
from main import app
from models import Message, PlanNotice, RepairOrder, Stall
from seed import seed_database
from trust import queue

TODAY = clock._real_now().date()
RAVI, MAYA, NEHA, NOAH = 101, 102, 201, 4525


def at(h, m=0):
    return datetime.combine(TODAY, time(h, m))


@pytest.fixture(autouse=True)
def reset_db(monkeypatch):
    settings.LLM_ENABLED = False
    settings.DEMO_CLOCK = "10:15"
    monkeypatch.setattr(clock, "_real_now", lambda: at(10, 15))
    monkeypatch.setattr(source_router, "_now", lambda: at(10, 18))
    monkeypatch.setattr(replan_service, "_now", lambda: at(10, 18))
    queue.use_client(None)
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_database(db, reset=False)
    yield
    clock.set_offset(0)


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def as_(user_id):
    return {"X-User-Id": str(user_id)}


# ---------- (7) a later told time is texted exactly once ----------

def test_a_told_time_that_slips_later_is_texted_once(client):
    from replan.service import record_told, told_pickup
    from trust.auto_text import text_if_later

    with SessionLocal() as db:
        noah = db.query(RepairOrder).get(NOAH)
        m = Message(ro_id=NOAH, text="Your car will be ready at 2:00 PM.", sent_at=at(10))
        db.add(m)
        db.flush()
        record_told(NOAH, m.id, at(14).isoformat(), db)
        db.commit()
        assert text_if_later(db, noah, at(13, 30).isoformat()) is None  # earlier: not news
        assert text_if_later(db, noah, at(14).isoformat()) is None  # the same time: not news
        sent = text_if_later(db, noah, at(14, 40).isoformat(), "the pads arrived damaged")
        assert sent is not None and "2:40" in sent.text
        db.commit()
        assert told_pickup(NOAH, db)["told"].startswith("2:40")  # the new time is now what he was told
        assert text_if_later(db, noah, at(14, 40).isoformat()) is None  # the same slip again: no second text
        db.commit()
        later = [x for x in db.query(Message).filter(Message.ro_id == NOAH).all() if (x.facts or {}).get("kind") == "update_later"]
        assert len(later) == 1


# ---------- (5, 8) plan notices compare with what the technician last saw ----------

def _job(bay, start, tech_id, was_bay, was_start, was_tech):
    return {"ro_id": NOAH, "idx": 0, "bay": bay, "start": start.isoformat(), "tech_id": tech_id,
            "was": {"bay": was_bay, "start": was_start.isoformat(), "tech_id": was_tech}}


def test_a_plan_change_compares_with_the_last_plan_the_technician_saw(client):
    from workflow.notices import out, record

    with SessionLocal() as db:
        # Ravi confirmed a move to 12:00 earlier; the booking was 11:00
        db.add(PlanNotice(store_id=1, ro_id=NOAH, job_idx=0, tech_id=1, old_bay="Bay 1", old_start=at(11),
                          new_bay="Bay 1", new_start=at(12), reason="earlier", updated_at=at(10), acked_at=at(10, 5)))
        db.flush()
        # The plan still remembers the booking as "was": the card must say 12:00 → 12:30, not 11:00 → 12:30
        fresh = record(1, {"jobs": [_job("Bay 1", at(12, 30), 1, "Bay 1", at(11), 1)]}, "a part is late", db)
        assert len(fresh) == 1 and fresh[0].old_start == at(12) and fresh[0].new_start == at(12, 30)
        db.commit()
        # Back to the time he last saw: no card at all
        fresh[0].acked_at = at(10, 10)
        db.flush()
        assert record(1, {"jobs": [_job("Bay 1", at(12, 30), 1, "Bay 1", at(11), 1)]}, "again", db) == []
        assert out(fresh[0], db)["kind"] == "moved"


def test_a_job_taken_away_then_given_back_says_back_to_you(client):
    from workflow.notices import out, record

    with SessionLocal() as db:
        # Moved from Ravi (tech 1) to Maya (tech 2); Ravi saw it go
        gone = record(1, {"jobs": [_job("Bay 2", at(12), 2, "Bay 1", at(11), 1)]}, "Ravi was busy", db)
        ravi = next(n for n in gone if n.tech_id == 1)
        assert ravi.new_bay is None and out(ravi, db)["kind"] == "removed"
        for n in gone:
            n.acked_at = at(10, 20)
        db.flush()
        # Back to Ravi
        back = record(1, {"jobs": [_job("Bay 1", at(12, 30), 1, "Bay 2", at(12), 2)]}, "Ravi is free now", db)
        ravi_back = next(n for n in back if n.tech_id == 1)
        card = out(ravi_back, db)
        assert card["kind"] == "added" and card["back"] is True


# ---------- (9) one shop clock ----------

def test_every_response_carries_the_same_shop_clock_as_the_status(client):
    r = client.post("/demo/advance", json={"minutes": 25})
    assert r.status_code == 200, r.text
    status = client.get("/system/status")
    assert status.headers["X-Shop-Offset"] == f"{status.json()['shop_offset_seconds']:.0f}"
    assert float(status.headers["X-Shop-Offset"]) == 25 * 60
    other = client.get("/tech/jobs", headers=as_(RAVI))
    assert other.headers["X-Shop-Offset"] == status.headers["X-Shop-Offset"]


# ---------- (11) rounding ----------

def test_rupees_round_half_up_to_whole_rupees():
    from money import inr, whole_rupees

    assert whole_rupees(9438.5) == 9439
    assert whole_rupees(9438.49) == 9438
    assert whole_rupees(2.5) == 3 and whole_rupees(3.5) == 4  # not round-half-to-even
    assert inr(9438.82) == "₹9,439"
    assert whole_rupees(-2.5) == -3


# ---------- (12) Done moves the shop clock to the planned end ----------

def test_done_ahead_of_the_plan_moves_the_clock_to_the_planned_end(client):
    from replan.service import current

    with SessionLocal() as db:
        piece = next(j for j in current(1, db)["jobs"] if j["tech_id"] == 1 and not j.get("done_at"))
    end = datetime.fromisoformat(piece["end"]).replace(tzinfo=None)
    assert end > clock.now()
    r = client.post("/tech/done", json={"ro_id": piece["ro_id"], "idx": piece.get("idx", 0), "done": True}, headers=as_(RAVI))
    assert r.status_code == 200, r.text
    assert abs((clock.now() - end).total_seconds()) < 60
    before = clock.offset_seconds()
    client.post("/tech/done", json={"ro_id": piece["ro_id"], "idx": piece.get("idx", 0), "done": True}, headers=as_(RAVI))
    assert clock.offset_seconds() == before  # tapping Done again moves nothing


# ---------- (14) customer links need a public APP_URL ----------

def test_preflight_refuses_a_local_app_url_and_passes_a_public_one(client, monkeypatch):
    monkeypatch.setattr(settings, "LLM_ENABLED", True)
    monkeypatch.setattr(settings, "APP_URL", "http://localhost:5173")
    body = client.get("/demo/preflight").json()
    assert not body["ok"] and "APP_URL" in body["problems"][0]
    monkeypatch.setattr(settings, "APP_URL", "")
    assert not client.get("/demo/preflight").json()["ok"]
    monkeypatch.setattr(settings, "APP_URL", "https://demo.example.com")
    assert client.get("/demo/preflight").json() == {"ok": True, "problems": [], "app_url": "https://demo.example.com"}


# ---------- (1) the presenter's walkthrough holds the booked-parts check ----------

def _noah_stalls():
    with SessionLocal() as db:
        return db.query(Stall).filter(Stall.ro_id == NOAH).count()


def test_presenter_mode_holds_the_booked_check_until_its_step(client):
    from workflow.booked import run_check

    assert client.post("/demo/presenter", json={"on": True}).json() == {"held": True}
    run_check()
    assert _noah_stalls() == 0
    with SessionLocal() as db:
        assert db.query(Message).filter(Message.ro_id == NOAH).count() == 0  # nothing told to Noah either
    r = client.post("/demo/booked-check")
    assert r.status_code == 200 and r.json()["stalls"]
    assert _noah_stalls() == 1
    with SessionLocal() as db:
        texts = db.query(Message).filter(Message.ro_id == NOAH).all()
        assert len(texts) == 1 and "brake pads" in texts[0].text


def test_without_presenter_mode_the_check_runs_as_before(client):
    from workflow.booked import held

    with SessionLocal() as db:
        assert not held(db)
    r = client.post("/demo/booked-check")
    assert r.json()["stalls"] and _noah_stalls() == 1


def test_the_managers_overtime_choice_is_her_text_not_an_automatic_one(client):
    from replan.service import record_told
    from trust.auto_text import good_news

    with SessionLocal() as db:
        m = Message(ro_id=NOAH, text="Your car will be ready at 5:15 PM.", sent_at=at(10))
        db.add(m)
        db.flush()
        record_told(NOAH, m.id, at(17, 15).isoformat(), db)
        later = {"now": at(15).isoformat(), "pickups": {str(NOAH): at(19).isoformat()}}
        assert good_news({**later, "reason": "overtime approved"}, db) == 0  # she sends her own text from the draft
        assert good_news({**later, "reason": "part_arrived"}, db) == 1  # any other re-plan: one automatic text


def test_a_checkout_from_before_a_reset_cannot_mark_the_new_day_failed_or_paid(client):
    from workflow.links import token_for

    with SessionLocal() as db:
        sarah = {"X-Customer-Token": token_for(4521, db)}
        db.commit()
    car = client.post("/payments/failed", json={"order_id": "order_FROM_BEFORE", "reason": "Payment failed"}, headers=sarah).json()
    assert car["bill"]["paid"] is False
    log = [e for e in client.get("/audit?ro_id=4521").json() if e["action"].startswith("payment_")]
    assert log == []  # nothing about the old checkout in the new day's record
    r = client.post("/payments/verify", json={"razorpay_order_id": "order_FROM_BEFORE", "razorpay_payment_id": "pay_x",
                                              "razorpay_signature": "x"}, headers=sarah)
    assert r.status_code == 409 and "before the demo was reset" in r.json()["detail"]
