"""Where cars stand (replan/spots.py) and the shortage cases around it: a car waits in a free bay, the least likely
car goes out when a bay is needed, "I'll get it myself" holds a bay for a day, "Not today" sends the car out and
lets the customer choose, a part nobody has is brought up every day with every store, and an arrived part goes to
whoever is free with the car's story."""
import json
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
from models import AppState, AuditLog, CarMove, Escalation, JobHandover, RepairOrder, Stall
from replan import spots
from seed import seed_database
from source import no_source
from trust import queue

TODAY = clock._real_now().date()
RAVI, MAYA, NEHA, ARJUN, SARAH, DAVID, NOAH, LIAM = 101, 102, 201, 202, 4521, 4522, 4525, 4523
RAVI_T, MAYA_T, CARLOS_T = 1, 2, 3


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


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def as_(user_id):
    if user_id >= 1000:
        from workflow.links import token_for

        with SessionLocal() as db:
            token = token_for(user_id, db)
            db.commit()
        return {"X-Customer-Token": token}
    return {"X-User-Id": str(user_id)}


def job(ro_id, bay, start, end, tech=RAVI_T, idx=0, customer="X", label="Brake job"):
    return {"job_id": f"{ro_id}-{idx}", "idx": idx, "ro_id": ro_id, "customer": customer, "label": label, "bay_id": bay,
            "bay": f"Bay {bay}", "tech_id": tech, "start": start.isoformat(), "end": end.isoformat(), "state": "planned"}


def only(db, *ro_ids, status="stalled"):
    """Only these cars are at the shop (everyone else's work is finished), waiting in the given status."""
    for ro in db.query(RepairOrder).filter(RepairOrder.store_id == 1).all():
        ro.status = status if ro.id in ro_ids else "completed"
    db.commit()


def self_hold(db, ro_id, since):
    db.add(AppState(key=f"no_source:{ro_id}", value=json.dumps(
        {"choice": "self", "parts": ["water pump"], "part_nos": ["TOY-WP-2021"], "at": since.isoformat(),
         "due_at": (since + timedelta(days=1)).isoformat(), "task": "Get the water pump", "escalation_id": 0})))
    db.commit()


# ---------------------------------------------------------------- where the cars stand

def test_a_waiting_car_waits_in_a_free_bay_and_keeps_it():
    with SessionLocal() as db:
        only(db, SARAH)
        sched = {"jobs": [], "waiting": [{"ro_id": SARAH, "reason": "Stuck: waiting for a fix to be approved"}]}
        first = spots.compute(1, sched, db, now=at(10, 15), prev={})
        assert first[str(SARAH)]["where"] == "bay" and first[str(SARAH)]["bay_id"] == 3  # her own bay, it's free
        # A job starts in another bay: she stays where she is
        sched["jobs"] = [job(DAVID, 1, at(10, 15), at(11, 0))]
        again = spots.compute(1, sched, db, now=at(10, 15), prev={str(SARAH): {"bay_id": 3}})
        assert again[str(SARAH)]["bay_id"] == 3 and again[str(SARAH)]["state"] == "held"


def test_when_no_bay_is_free_the_car_least_likely_to_be_worked_on_today_goes_out():
    with SessionLocal() as db:
        only(db, SARAH, NOAH)
        self_hold(db, NOAH, at(9, 0))  # no source for Noah's part: least likely today
        waiting = [{"ro_id": SARAH, "reason": "Stuck: waiting for a fix to be approved"}, {"ro_id": NOAH, "reason": "x"}]
        prev = {str(SARAH): {"bay_id": 3}, str(NOAH): {"bay_id": 1}}
        busy = [job(DAVID, 2, at(10, 0), at(11, 0)), job(LIAM, 4, at(10, 0), at(11, 0), tech=CARLOS_T)]
        both = spots.compute(1, {"jobs": busy, "waiting": waiting}, db, now=at(10, 15), prev=prev)
        assert both[str(SARAH)]["bay_id"] == 3 and both[str(NOAH)]["bay_id"] == 1  # two free bays, two waiting cars
        # A job now needs Bay 3, where Sarah waits: Noah's car (no source) goes out, Sarah moves over to Bay 1
        busy.append(job(4524, 3, at(10, 15), at(11, 0), tech=MAYA_T))
        after = spots.compute(1, {"jobs": busy, "waiting": waiting}, db, now=at(10, 15), prev=prev)
        assert after[str(NOAH)]["where"] == "waiting_area" and after[str(NOAH)]["rank"] == spots.RANK_NO_SOURCE
        assert after[str(SARAH)] == {**after[str(SARAH)], "where": "bay", "bay_id": 1}


def test_i_will_get_it_myself_holds_the_bay_for_a_day_then_the_car_goes_out():
    with SessionLocal() as db:
        only(db, SARAH)
        self_hold(db, SARAH, at(10, 0))
        sched = {"jobs": [], "waiting": [{"ro_id": SARAH, "reason": "x"}]}
        prev = {str(SARAH): {"bay_id": 3}}
        assert spots.compute(1, sched, db, now=at(10, 15), prev=prev)[str(SARAH)]["bay_id"] == 3
        later = at(10, 0) + timedelta(hours=settings.BAY_HOLD_HOURS, minutes=1)
        out = spots.compute(1, sched, db, now=later, prev=prev)[str(SARAH)]
        assert out["where"] == "waiting_area" and out["state"] == "hold_over"


def test_a_move_out_is_told_to_the_technician_and_the_manager_with_the_reason():
    with SessionLocal() as db:
        only(db, SARAH, NOAH)
        self_hold(db, NOAH, at(9, 0))
        waiting = [{"ro_id": SARAH, "reason": "Stuck: waiting for a fix to be approved"}, {"ro_id": NOAH, "reason": "x"}]
        busy = [job(DAVID, 2, at(10, 0), at(11, 0)), job(LIAM, 4, at(10, 0), at(11, 0), tech=CARLOS_T)]
        assert spots.update(1, {"jobs": busy, "waiting": waiting}, db, now=at(10, 15)) == []  # first look: nothing moved
        noah = db.query(RepairOrder).filter(RepairOrder.id == NOAH).first()
        busy.append(job(4524, noah.bay_id, at(10, 15), at(11, 0), tech=MAYA_T, customer="Emma", label="Oil change"))
        moves = spots.update(1, {"jobs": busy, "waiting": waiting}, db, now=at(10, 15))
        db.commit()
        out = next(m for m in moves if m.ro_id == NOAH)
        assert out.to_bay is None and "Emma's oil change" in out.reason and "least likely" in out.reason
        line = db.query(AuditLog).filter(AuditLog.action == "car_moved").order_by(AuditLog.id.desc()).first().reason
        assert line.startswith("Move Noah's car (RO #4525) out of")
        mine = spots.for_tech(noah.tech_id, db)
        assert [m["ro_id"] for m in mine] == [NOAH]
        assert spots.mark_done(noah.tech_id, [mine[0]["id"]], db) == 1 and spots.for_tech(noah.tech_id, db) == []


def test_a_move_card_closes_when_the_car_is_finished_or_a_newer_move_replaces_it():
    with SessionLocal() as db:
        add = lambda ro, tech, frm, to: db.add(CarMove(store_id=1, ro_id=ro, tech_id=tech, from_bay=frm, to_bay=to, reason="r",
                                                         created_at=at(11)))
        add(NOAH, RAVI_T, "Bay 1", "Bay 2")
        add(SARAH, RAVI_T, "Bay 3", None)
        db.flush()
        assert sorted(m["ro_id"] for m in spots.for_tech(RAVI_T, db)) == [SARAH, NOAH]
        # A newer move of Noah's car went to Carlos: Ravi's older card closes, Carlos has the new one
        add(NOAH, CARLOS_T, "Bay 2", "Bay 4")
        db.flush()
        assert [m["ro_id"] for m in spots.for_tech(RAVI_T, db)] == [SARAH]
        assert [(m["ro_id"], m["to_bay"]) for m in spots.for_tech(CARLOS_T, db)] == [(NOAH, "Bay 4")]
        # Sarah's car is finished: nothing left to move, for her technician or the manager
        db.query(RepairOrder).filter(RepairOrder.id == SARAH).first().status = "completed"
        db.flush()
        assert spots.for_tech(RAVI_T, db) == []
        assert [m["ro_id"] for m in spots.for_store(1, db)] == [NOAH]


def test_the_schedule_says_where_each_car_is(client):
    s = client.get("/schedule?store_id=1").json()
    assert s["spots"] and all(v["where"] in ("bay", "waiting_area") for v in s["spots"].values())
    in_bays = [v["bay_id"] for v in s["spots"].values() if v["where"] == "bay"]
    assert len(in_bays) == len(set(in_bays))  # never two cars in one bay


# ---------------------------------------------------------------- "Not today" and the customer's choice

def _nowhere(part_no):
    from models import Alternative, Stock, Supplier

    with SessionLocal() as db:
        for s in db.query(Stock).filter(Stock.part_no == part_no).all():
            s.qty = 0
        db.query(Supplier).filter(Supplier.part_no == part_no).delete()
        db.query(Alternative).filter(Alternative.part_no == part_no).delete()
        db.commit()


def _pump_no_source(client):
    _nowhere("TOY-WP-2021")
    r = client.post("/tech/report", json={"ro_id": SARAH, "parts": ["water pump"], "note": "Leaking."}, headers=as_(RAVI))
    assert r.status_code == 200, r.text
    card = next(x for x in client.get("/manager/inbox", headers=as_(NEHA)).json()["pending"] if x["kind"] == "no_source")
    return card


def test_not_today_with_no_source_sends_the_car_out_and_the_customer_chooses(client):
    card = _pump_no_source(client)
    out = client.post(f"/stalls/{card['stall_id']}/no-source", json={"choice": "not_today", "manager_id": "Neha Kapoor"}).json()
    assert "Take it home or Leave it here" in out["draft_text"] and "overheat" in out["draft_text"]
    car = client.get("/me/car", headers=as_(SARAH)).json()
    assert car["wait_offer"] == {"kind": "not_today", "parts": ["water pump"], "safe": True, "answer": None}
    with SessionLocal() as db:
        latest = replan_service.latest_schedule(1, db)
        spot = spots.compute(1, latest.schedule, db, now=at(13, 0))[str(SARAH)]
        assert spot["where"] == "waiting_area" and spot["state"] == "not_today"  # once her brake job is done
    r = client.post("/me/wait-choice", json={"answer": "home"}, headers=as_(SARAH))
    assert r.status_code == 200 and r.json()["wait_offer"]["answer"] == "home"
    assert str(SARAH) not in client.get("/schedule?store_id=1").json()["spots"] or \
        client.get("/schedule?store_id=1").json()["spots"][str(SARAH)]["state"] == "working"
    log = [e["action"] for e in client.get(f"/audit?ro_id={SARAH}").json()]
    assert "customer_wait_choice" in log


def test_not_today_for_a_part_the_car_is_unsafe_without_keeps_the_car_and_offers_no_choice(client):
    client.post("/tech/report", json={"ro_id": NOAH, "parts": ["brake pads"], "note": "No pads."}, headers=as_(RAVI))
    with SessionLocal() as db:
        from models import ApprovalRequest as AR

        stall = db.query(Stall).filter(Stall.ro_id == NOAH).first()
        stall.status, stall.missing = "open", ["TOY-BP-2015"]
        req = AR(kind="plan", status="pending", store_id=1, ro_id=NOAH, stall_id=stall.id, part_no="TOY-BP-2015", picks=[], reasons=["x"])
        db.add(req)
        db.commit()
        rid = req.id
    # The booked job's own part: "Not today" is allowed now, and the car waits outside for it
    r = client.post(f"/manager/approvals/{rid}/decide", json={"approve": False, "instead": "skip"}, headers=as_(NEHA))
    assert r.status_code == 200, r.text
    text = r.json()["draft"]["text"]
    assert "stays with us until the brake pads is fitted" in text or "stays with us until the brake pads" in text
    assert "Take it home" not in text
    car = client.get("/me/car", headers=as_(4525)).json()
    assert car["wait_offer"]["safe"] is False
    assert client.post("/me/wait-choice", json={"answer": "home"}, headers=as_(4525)).status_code == 409
    with SessionLocal() as db:
        assert db.query(RepairOrder).filter(RepairOrder.id == NOAH).first().status == "parked"
        assert no_source.state(NOAH, db)["choice"] == "not_today"


def test_not_today_for_found_work_that_is_safe_still_lets_her_leave_the_car(client):
    from tests.test_roles import _neha_card

    card = _neha_card(client)
    r = client.post(f"/manager/approvals/{card['id']}/decide", json={"approve": False, "instead": "skip"}, headers=as_(NEHA))
    assert "tap Leave it here in the app" in r.json()["draft"]["text"]
    car = client.get("/me/car", headers=as_(SARAH)).json()
    assert car["wait_offer"]["kind"] == "skip" and car["not_today"]["parts"] == ["water pump"]
    client.post("/me/wait-choice", json={"answer": "leave"}, headers=as_(SARAH))
    with SessionLocal() as db:
        st = no_source.state(SARAH, db)
        assert st["choice"] == "self" and st.get("kept") and "leaving it with us" in st["task"]
        latest = replan_service.latest_schedule(1, db)
        spot = spots.compute(1, latest.schedule, db, now=at(15, 0))[str(SARAH)]
        assert spot["where"] == "waiting_area"  # her brake job is done, the car waits outside for the pump


def test_job_done_on_a_car_left_for_its_part_moves_it_out_and_does_not_say_ready(client):
    from models import Message
    from tests.test_roles import _neha_card

    card = _neha_card(client)
    client.post(f"/manager/approvals/{card['id']}/decide", json={"approve": False, "instead": "skip"}, headers=as_(NEHA))
    client.post("/me/wait-choice", json={"answer": "leave"}, headers=as_(SARAH))
    piece = next(j for j in client.get("/schedule?store_id=1").json()["jobs"] if j["ro_id"] == SARAH)
    tech = {RAVI_T: RAVI, MAYA_T: MAYA}.get(piece["tech_id"], 103)
    r = client.post("/tech/done", json={"ro_id": SARAH, "idx": piece.get("idx", 0), "done": True}, headers=as_(tech))
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        assert db.query(RepairOrder).filter(RepairOrder.id == SARAH).first().status != "completed"
        last = db.query(Message).filter(Message.ro_id == SARAH).order_by(Message.id.desc()).first()
        assert (last.facts or {}).get("kind") == "waiting_for_part"
        assert "is ready" not in last.text and "water pump" in last.text
    spot = client.get("/schedule?store_id=1").json()["spots"][str(SARAH)]
    assert spot["where"] == "waiting_area", spot


# ---------------------------------------------------------------- every day, with every store

def test_a_part_nobody_has_is_raised_every_day_with_this_store_and_the_sister_stores(client):
    card = _pump_no_source(client)
    client.post(f"/stalls/{card['stall_id']}/no-source", json={"choice": "call_supplier", "manager_id": "Neha Kapoor"})
    with SessionLocal() as db:
        assert no_source.daily_reminders(db, now=at(9, 30)) == []  # chosen today: the first reminder is tomorrow
        tomorrow = at(9, 30) + timedelta(days=1)
        assert no_source.daily_reminders(db, now=tomorrow - timedelta(hours=2)) == []  # before the hour
        assert no_source.daily_reminders(db, now=tomorrow) == [f"daily {SARAH}"]
        assert no_source.daily_reminders(db, now=tomorrow + timedelta(hours=1)) == []  # once a day
        asked = db.query(AuditLog).filter(AuditLog.action == "no_source_asked").all()
        assert sorted(a.input["store_id"] for a in asked) == [2, 3] and "still needs" in asked[0].reason
    arjun = client.get("/manager/awaited-parts", headers=as_(ARJUN)).json()
    assert [a["ro_id"] for a in arjun["asked"]] == [SARAH]
    neha = client.get("/manager/awaited-parts", headers=as_(NEHA)).json()
    row = next(r for r in neha["parts"] if r["ro_id"] == SARAH)
    assert row["state"] == "no_source" and row["note"].startswith("Check with")


def test_awaited_parts_lists_a_part_on_its_way_with_where_the_car_is(client):
    from tests.test_roles import _neha_card

    card = _neha_card(client)
    client.post(f"/manager/approvals/{card['id']}/decide", json={"approve": True}, headers=as_(NEHA))
    d = client.get("/manager/awaited-parts", headers=as_(NEHA)).json()
    row = next(r for r in d["parts"] if r["ro_id"] == SARAH)
    assert row["state"] in ("coming", "deciding") and row["where"] in ("bay", "waiting_area")


# ---------------------------------------------------------------- the part is here: who carries on

def test_an_arrived_part_goes_to_whoever_is_free_with_the_cars_story():
    with SessionLocal() as db:
        ro = db.query(RepairOrder).filter(RepairOrder.id == SARAH).first()
        before = {"jobs": {f"{SARAH}-1": RAVI_T}, "tech_id": RAVI_T}
        sched = {"jobs": [job(SARAH, 2, at(10, 30), at(11, 30), tech=MAYA_T, idx=1, customer="Sarah", label="Water pump")]}
        line = spots.after_part(ro, "water pump", before, sched, db)
        db.commit()
        assert "Ravi is busy, so Maya starts" in line
        h = db.query(JobHandover).filter(JobHandover.ro_id == SARAH).one()
        assert (h.from_tech_id, h.to_tech_id, h.reason) == (RAVI_T, MAYA_T, "part_arrived")
        assert "RO #4521" in h.note and "Booked for: brake job" in h.note


def test_an_arrived_part_stays_with_its_technician_when_they_are_the_one_free():
    with SessionLocal() as db:
        ro = db.query(RepairOrder).filter(RepairOrder.id == SARAH).first()
        before = {"jobs": {f"{SARAH}-1": RAVI_T}, "tech_id": RAVI_T}
        sched = {"jobs": [job(SARAH, 3, at(10, 30), at(11, 30), tech=RAVI_T, idx=1, customer="Sarah", label="Water pump")]}
        line = spots.after_part(ro, "water pump", before, sched, db)
        db.commit()
        assert "Ravi carries on" in line and "Bay 3" in line
        assert db.query(JobHandover).filter(JobHandover.ro_id == SARAH).count() == 0
