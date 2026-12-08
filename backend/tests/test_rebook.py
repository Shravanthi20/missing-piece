"""After the part is found: a car that went home is booked back in by its customer, a part nobody comes back for
goes back to the supplier (or on the shelf) in time, suppliers are trusted as far as their own record goes, and a
rush delivery is offered only when the idle bay costs more than the fee."""
import os
import sys
from datetime import datetime, timedelta

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

os.environ["DATABASE_URL"] = "sqlite:///./test_spot.db"
os.environ["LLM_ENABLED"] = "false"

from tests.test_spots import (  # noqa: E402  (same fixtures and people as the bay tests)
    NEHA, NOAH, RAVI, SARAH, _nowhere, _pump_no_source, as_, at, client, reset_db,  # noqa: F401
)

import clock  # noqa: E402
from config import settings  # noqa: E402
from database import SessionLocal  # noqa: E402
from models import Delivery, Escalation, Message, RepairOrder, Stall, Stock, Supplier  # noqa: E402
from source import rebook, reliability  # noqa: E402
from source.options import ranked_options  # noqa: E402


def _home_with_no_pump(client, how="send_home"):
    """No store or supplier has Sarah's water pump; her car goes home to wait for it."""
    card = _pump_no_source(client)
    if how == "send_home":
        r = client.post(f"/stalls/{card['stall_id']}/no-source", json={"choice": "send_home", "manager_id": "Neha Kapoor"})
    else:
        r = client.post(f"/stalls/{card['stall_id']}/no-source", json={"choice": "not_today", "manager_id": "Neha Kapoor"})
        assert r.status_code == 200, r.text
        r = client.post("/me/wait-choice", json={"answer": "home"}, headers=as_(SARAH))
    assert r.status_code == 200, r.text
    # Her brake job is finished and she drives off: the pump is all that's left
    assert client.post("/tech/done", json={"ro_id": SARAH, "idx": 0, "done": True}, headers=as_(RAVI)).status_code == 200


def _pump_jobs(client):
    return [j for j in client.get("/schedule?store_id=1").json()["jobs"] if j["ro_id"] == SARAH and "pump" in j["label"].lower()]


# ---------------------------------------------------------------- booked back in

def test_a_part_for_a_car_at_home_asks_her_to_pick_a_time_instead_of_planning_an_empty_bay(client):
    _home_with_no_pump(client)
    r = client.post("/manager/part-here", json={"ro_id": SARAH}, headers=as_(NEHA))
    assert r.status_code == 200, r.text
    assert "The car is at home" in r.json()["message"]
    assert _pump_jobs(client) == []  # nothing planned for a car that isn't here
    car = client.get("/me/car", headers=as_(SARAH)).json()
    offer = car["rebook"]
    assert offer["status"] == "waiting" and offer["parts"] == ["water pump"]
    assert 1 <= len(offer["slots"]) <= settings.REBOOK_SLOTS
    first = offer["slots"][0]
    assert datetime.fromisoformat(first["start"]) >= at(10, 15) + timedelta(minutes=settings.REBOOK_LEAD_MINUTES)
    with SessionLocal() as db:
        text = db.query(Message).filter(Message.ro_id == SARAH).order_by(Message.id.desc()).first()
        assert (text.facts or {}).get("kind") == "rebook" and "Pick a time" in text.text
        stall = db.query(Stall).filter(Stall.ro_id == SARAH).order_by(Stall.id.desc()).first()
        assert stall.missing == [] and "TOY-WP-2021" in stall.held  # set aside for her car
    # She picks the first time: the car is booked into that bay, with that technician, and planned
    r = client.post("/me/rebook", json={"start": first["start"]}, headers=as_(SARAH))
    assert r.status_code == 200, r.text
    assert r.json()["rebook"]["status"] == "booked"
    with SessionLocal() as db:
        ro = db.query(RepairOrder).filter(RepairOrder.id == SARAH).first()
        assert ro.status == "scheduled" and ro.starts_at.isoformat() == first["start"] and ro.bay_id  # the plan may pick another free bay
        assert ro.promised_at > ro.starts_at
    if datetime.fromisoformat(first["start"]).date() == at(10, 15).date():
        jobs = _pump_jobs(client)
        assert not [j for j in client.get("/schedule?store_id=1").json()["jobs"]
                    if j["ro_id"] == SARAH and j["label"].lower().startswith("brake")]  # finished before she left
        assert jobs and jobs[0]["start"] >= first["start"]
    assert client.post("/me/rebook", json={"start": first["start"]}, headers=as_(SARAH)).status_code == 409
    log = [e["action"] for e in client.get(f"/audit?ro_id={SARAH}").json()]
    assert "part_here_rebook" in log and "customer_rebooked" in log


def test_the_part_she_comes_back_for_is_billed_once_it_is_fitted_not_when_it_arrives(client):
    _home_with_no_pump(client)
    pumps = lambda: [l for l in client.get("/me/car", headers=as_(SARAH)).json()["bill"]["lines"]  # noqa: E731
                     if l.get("category") == "water pump"]
    assert client.post("/manager/part-here", json={"ro_id": SARAH}, headers=as_(NEHA)).status_code == 200
    assert pumps() == []  # here, but her car is at home: nothing to pay for yet
    first = client.get("/me/car", headers=as_(SARAH)).json()["rebook"]["slots"][0]
    assert client.post("/me/rebook", json={"start": first["start"]}, headers=as_(SARAH)).status_code == 200
    assert pumps() == []  # booked is not fitted
    r = client.post("/tech/fitted", json={"ro_id": SARAH, "part_no": "TOY-WP-2021"}, headers=as_(RAVI))
    assert r.status_code == 200, r.text
    assert [l["amount"] for l in pumps()] == [11999.0]  # fitted: now it's on her bill


def test_take_it_home_after_not_today_is_booked_back_in_the_same_way(client):
    _home_with_no_pump(client, how="not_today")
    assert client.post("/manager/part-here", json={"ro_id": SARAH}, headers=as_(NEHA)).status_code == 200
    assert client.get("/me/car", headers=as_(SARAH)).json()["rebook"]["status"] == "waiting"


def test_a_time_that_was_taken_meanwhile_is_refused(client):
    _home_with_no_pump(client)
    client.post("/manager/part-here", json={"ro_id": SARAH}, headers=as_(NEHA))
    r = client.post("/me/rebook", json={"start": at(23, 30).isoformat()}, headers=as_(SARAH))
    assert r.status_code == 409 and "pick another" in r.json()["detail"]


def test_slots_never_overlap_another_booking_for_the_same_technician_and_bay(client):
    _home_with_no_pump(client)
    client.post("/manager/part-here", json={"ro_id": SARAH}, headers=as_(NEHA))
    with SessionLocal() as db:
        ro = db.query(RepairOrder).filter(RepairOrder.id == SARAH).first()
        for s in rebook.slots(ro, db):
            start, end = datetime.fromisoformat(s["start"]), datetime.fromisoformat(s["end"])
            for b in rebook._busy(1, start.date(), db, SARAH):
                if b["start"] < end and start < b["end"]:
                    assert b["tech"] != s["tech_id"] and b["bay"] != s["bay_id"]


def test_no_pick_brings_a_call_task_then_a_daily_reminder(client):
    _home_with_no_pump(client)
    client.post("/manager/part-here", json={"ro_id": SARAH}, headers=as_(NEHA))
    with SessionLocal() as db:
        arrived = datetime.fromisoformat(rebook.state(SARAH, db)["arrived_at"])
        assert rebook.check(db, now=arrived + timedelta(minutes=30)) == []  # too soon
        assert rebook.check(db, now=arrived + timedelta(hours=settings.REBOOK_CALL_HOURS + 0.25)) == [f"call {SARAH}"]
        st = rebook.state(SARAH, db)
        esc = db.query(Escalation).filter(Escalation.id == st["call_task"]).first()
        assert esc.status == "open" and esc.reason.startswith("Call Sarah")
        tomorrow = at(9, 30) + timedelta(days=1)
        assert rebook.check(db, now=tomorrow) == [f"remind {SARAH}"]
        assert rebook.check(db, now=tomorrow + timedelta(hours=2)) == []  # once a day
        last = db.query(Message).filter(Message.ro_id == SARAH).order_by(Message.id.desc()).first()
        assert "has been here 1 day" in last.text
    # Booking closes the call task
    slot = client.get("/me/car", headers=as_(SARAH)).json()["rebook"]["slots"][0]
    client.post("/me/rebook", json={"start": slot["start"]}, headers=as_(SARAH))
    with SessionLocal() as db:
        assert db.query(Escalation).filter(Escalation.id == rebook.state(SARAH, db)["call_task"]).first().status == "resolved"


# ---------------------------------------------------------------- a part nobody comes back for

def test_before_the_return_window_closes_the_manager_is_asked_to_return_or_shelve_it(client):
    _home_with_no_pump(client)
    client.post("/manager/part-here", json={"ro_id": SARAH}, headers=as_(NEHA))
    with SessionLocal() as db:
        st = rebook.state(SARAH, db)
        assert st["return_by"] == (datetime.fromisoformat(st["arrived_at"]) + timedelta(days=settings.PART_RETURN_DAYS)).date().isoformat()
        early = at(9, 30) + timedelta(days=settings.PART_RETURN_DAYS - settings.RETURN_WARN_DAYS - 1)
        assert f"return {SARAH}" not in rebook.check(db, now=early)
        warn = early + timedelta(days=1)
        assert f"return {SARAH}" in rebook.check(db, now=warn)
        assert f"return {SARAH}" not in rebook.check(db, now=warn + timedelta(hours=3))  # asked once
    row = next(r for r in client.get("/manager/awaited-parts", headers=as_(NEHA)).json()["parts"] if r["ro_id"] == SARAH)
    assert row["state"] == "here" and row["where"] == "home" and row["here"]["return_asked"]
    r = client.post(f"/manager/unclaimed/{SARAH}", json={"action": "return"}, headers=as_(NEHA))
    assert r.status_code == 200 and r.json()["status"] == "returned"
    with SessionLocal() as db:
        assert "sent the water pump" in db.query(Message).filter(Message.ro_id == SARAH).order_by(Message.id.desc()).first().text
        stall = db.query(Stall).filter(Stall.ro_id == SARAH).order_by(Stall.id.desc()).first()
        assert "TOY-WP-2021" not in (stall.held or [])
    assert client.post(f"/manager/unclaimed/{SARAH}", json={"action": "shelf"}, headers=as_(NEHA)).status_code == 409


def test_a_shelved_part_is_set_aside_again_when_she_books_if_it_is_still_there(client):
    _home_with_no_pump(client)
    client.post("/manager/part-here", json={"ro_id": SARAH}, headers=as_(NEHA))
    assert client.post(f"/manager/unclaimed/{SARAH}", json={"action": "shelf"}, headers=as_(NEHA)).json()["status"] == "shelved"
    with SessionLocal() as db:
        stock = db.query(Stock).filter(Stock.store_id == 1, Stock.part_no == "TOY-WP-2021").first()
        assert stock.qty == 1 and stock.reserved == 0  # anyone can use it now
    slot = client.get("/me/car", headers=as_(SARAH)).json()["rebook"]["slots"][0]
    assert client.post("/me/rebook", json={"start": slot["start"]}, headers=as_(SARAH)).status_code == 200
    with SessionLocal() as db:
        stock = db.query(Stock).filter(Stock.store_id == 1, Stock.part_no == "TOY-WP-2021").first()
        assert stock.reserved == 1
    booked = next(e for e in client.get(f"/audit?ro_id={SARAH}").json() if e["action"] == "customer_rebooked")
    assert "taken back off the shelf" in booked["reason"]


def test_a_part_that_turns_up_before_she_leaves_is_fitted_on_this_visit(client):
    card = _pump_no_source(client)
    client.post(f"/stalls/{card['stall_id']}/no-source", json={"choice": "send_home", "manager_id": "Neha Kapoor"})
    r = client.post("/manager/part-here", json={"ro_id": SARAH}, headers=as_(NEHA))  # her brake job is still going
    assert r.status_code == 200 and "The job goes on" in r.json()["message"]
    assert client.get("/me/car", headers=as_(SARAH)).json()["rebook"] is None


def test_a_car_still_in_the_shop_carries_on_as_before(client):
    """Only a car at home is booked back in: in the shop, the job goes on (the earlier behaviour)."""
    card = _pump_no_source(client)
    client.post(f"/stalls/{card['stall_id']}/no-source", json={"choice": "call_supplier", "manager_id": "Neha Kapoor"})
    r = client.post("/manager/part-here", json={"ro_id": SARAH}, headers=as_(NEHA))
    assert r.status_code == 200 and "The job goes on" in r.json()["message"]
    assert client.get("/me/car", headers=as_(SARAH)).json()["rebook"] is None


# ---------------------------------------------------------------- suppliers, by their own record

def _sarah(db):
    return db.query(RepairOrder).filter(RepairOrder.id == SARAH).first()


def test_a_supplier_that_keeps_arriving_late_gets_its_lateness_added_and_its_problems_costed(client):
    with SessionLocal() as db:
        a, c = reliability.stats("Supplier A", db), reliability.stats("Supplier C", db)
        assert a["on_time_pct"] == 90 and a["buffer_hours"] == 0 and a["trusted"]
        assert c["on_time_pct"] == 50 and c["buffer_hours"] == 1.0 and c["problems"] == 1
        opts = {o["source"]: o for o in ranked_options("HON-ALT-2020", _sarah(db), clock.now(), db)}
        sup = opts["Supplier C"]
        assert sup["quoted_eta_hours"] == 3.0 and sup["eta_hours"] == 4.0
        assert "often late" in sup["flags"] and "damaged or wrong before" in sup["flags"]
        assert sup["risk_cost"] > 0 and sup["total"] == round(sup["part_and_delivery"] + sup["idle_bay_cost"]
                                                              + sup["wait_cost"] + sup["risk_cost"], 2)
        assert "Late 3 of its last 6" in sup["reliability_note"]
        # Supplier A's quoted time is used as it is
        assert next(o for o in ranked_options("TOY-WP-2021", _sarah(db), clock.now(), db)
                    if o["source"] == "Supplier A")["eta_hours"] == 4.0
    board = client.get("/manager/suppliers", headers=as_(NEHA)).json()["suppliers"]
    assert board[-1]["source"] == "Supplier A" and not board[0]["trusted"]


def test_too_short_a_record_is_not_held_against_a_supplier():
    with SessionLocal() as db:
        db.query(Delivery).filter(Delivery.source == "Supplier C").delete()
        db.add(Delivery(source="Supplier C", source_type="supplier", promised_at=at(9), arrived_at=at(12), created_at=at(12)))
        db.commit()
        s = reliability.stats("Supplier C", db)
        assert s["deliveries"] == 1 and s["buffer_hours"] == 0 and s["trusted"]


def test_every_delivery_is_recorded_against_the_time_first_promised(client):
    from tests.test_roles import _noah_on_the_way

    from models import Plan

    item = _noah_on_the_way(client)
    with SessionLocal() as db:
        first = db.query(Plan).filter(Plan.id == item["plan_id"]).first().chosen_option["options"][0]["arrives_at"]
    client.post("/events", json={"type": "part_late", "plan_id": item["plan_id"], "delay_hours": 2})
    assert client.post("/events", json={"type": "part_arrived", "plan_id": item["plan_id"]}).status_code == 200
    with SessionLocal() as db:
        d = db.query(Delivery).filter(Delivery.ro_id == NOAH).order_by(Delivery.id.desc()).first()
        assert d is not None and d.arrived_at is not None and d.problem is None
        assert d.promised_at.isoformat() == first  # the time first promised, not the later one it was moved to


# ---------------------------------------------------------------- rush, only when it pays for itself

def test_a_rush_delivery_is_offered_when_the_idle_bay_costs_more_than_the_fee():
    with SessionLocal() as db:
        opts = ranked_options("FRD-BR-2020", _sarah(db), clock.now(), db)
        rush = next(o for o in opts if o.get("rush"))
        std = next(o for o in opts if o["source"] == "Supplier A")
        assert rush["source"] == "Supplier A (rush)" and rush["eta_hours"] < std["eta_hours"]
        assert rush["total"] < std["total"] and rush["rush_fee"] == 1000.0
        assert "pays for itself" in rush["rush_note"] and rush["order_key"].endswith("-rush")
        assert rush["order_key"] != std["order_key"]


def test_a_rush_fee_bigger_than_the_bay_time_saved_is_not_offered():
    with SessionLocal() as db:
        db.query(Supplier).filter(Supplier.part_no == "FRD-BR-2020").update({Supplier.rush_fee: 50000.0})
        db.commit()
        assert not any(o.get("rush") for o in ranked_options("FRD-BR-2020", _sarah(db), clock.now(), db))
