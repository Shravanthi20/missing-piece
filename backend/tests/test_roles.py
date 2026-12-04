"""Role-based flow: technician reports, managers decide what the agent may not, customers follow, chat and pay."""
import hashlib
import hmac
import os
import sys
from datetime import date, datetime, time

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
from models import ApprovalRequest, Message, Payment, RepairOrder, Stall, Stock
from seed import seed_database
from trust import queue

TODAY = date.today()
RAVI, NEHA, ARJUN, SARAH, DAVID = 101, 201, 202, 4521, 4522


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
    return {"X-User-Id": str(user_id)}


def report_pump(client):
    r = client.post("/tech/report", json={"ro_id": SARAH, "parts": ["water pump"], "note": "Leaking at the housing."}, headers=as_(RAVI))
    assert r.status_code == 200, r.text
    return r.json()


def pending(client, manager):
    return client.get("/manager/inbox", headers=as_(manager)).json()["pending"]


def test_directory_has_every_role(client):
    d = client.get("/auth/users").json()
    assert any(u["id"] == NEHA and u["store_id"] == 1 for u in d["manager"])
    assert any(u["id"] == RAVI and u["name"] == "Ravi" for u in d["technician"])
    assert any(u["id"] == SARAH and u["ro_id"] == SARAH for u in d["customer"])
    assert client.get("/auth/me", headers=as_(SARAH)).json()["role"] == "customer"
    assert client.get("/auth/me").status_code == 401


def test_roles_are_enforced(client):
    assert client.get("/manager/inbox", headers=as_(RAVI)).status_code == 403
    assert client.get("/tech/jobs", headers=as_(NEHA)).status_code == 403
    assert client.get("/me/car", headers=as_(NEHA)).status_code == 403
    assert client.get(f"/manager/ro/{SARAH}", headers=as_(ARJUN)).status_code == 403  # another store's car


def test_technician_sees_their_jobs_with_parts_that_fit(client):
    jobs = client.get("/tech/jobs", headers=as_(RAVI)).json()
    sarah = next(j for j in jobs if j["ro_id"] == SARAH)
    assert sarah["bay"] == "Bay 3" and "water pump" in sarah["catalogue"]


def test_last_unit_goes_to_that_store_then_the_delay_goes_to_the_own_manager(client):
    out = report_pump(client)
    assert out["stage"] in ("finding", "waiting_approval")

    # Store B has one water pump left: its manager (Arjun) decides first; Store A waits.
    b = pending(client, ARJUN)
    assert len(b) == 1 and b[0]["kind"] == "last_unit" and b[0]["available_here"] == 1
    assert pending(client, NEHA) == []
    job = next(j for j in client.get("/tech/jobs", headers=as_(RAVI)).json() if j["ro_id"] == SARAH)
    pump = next(p for p in job["parts"] if p["name"] == "water pump")
    assert pump["state"] == "waiting_approval" and pump["waiting"]["kind"] == "last_unit"

    # A manager can't decide another store's request.
    assert client.post(f"/manager/approvals/{b[0]['id']}/decide", json={"approve": True}, headers=as_(NEHA)).status_code == 403
    r = client.post(f"/manager/approvals/{b[0]['id']}/decide", json={"approve": True}, headers=as_(ARJUN))
    assert r.status_code == 200 and r.json()["request"]["status"] == "approved"

    # Sarah's car would now be late, so Store A's manager (Neha) decides.
    a = pending(client, NEHA)
    assert len(a) == 1 and a[0]["kind"] == "plan"
    assert any("late" in why for why in a[0]["reasons"])
    assert a[0]["picks"][0]["source_type"] == "sister_store"

    r = client.post(f"/manager/approvals/{a[0]['id']}/decide",
                    json={"approve": True, "goodwill": 1000, "goodwill_reason": "Sorry for the wait"}, headers=as_(NEHA))
    assert r.status_code == 200, r.text
    approval = r.json()["approval"]
    assert approval["status"] == "approved" and approval["draft_text"]

    with SessionLocal() as db:
        assert db.query(Stall).filter(Stall.ro_id == SARAH).order_by(Stall.id.desc()).first().status == "sourced"
        s = db.query(Stock).filter(Stock.store_id == 2, Stock.part_no == "TOY-WP-2021").first()
        assert s.qty - s.reserved == 0

    car = client.get("/me/car", headers=as_(SARAH)).json()
    assert car["delayed"] is True
    assert car["extra_parts"][0]["state"] == "coming"
    labels = [l["label"] for l in car["bill"]["lines"]]
    assert any("Water pump" in l for l in labels) and "Sorry for the wait" in labels
    assert car["steps"][car["step"]] == "Part on the way"


def test_declined_last_unit_falls_back_to_the_next_source(client):
    report_pump(client)
    b = pending(client, ARJUN)[0]
    client.post(f"/manager/approvals/{b['id']}/decide", json={"approve": False, "note": "Need it for our own job"}, headers=as_(ARJUN))
    a = pending(client, NEHA)
    assert len(a) == 1 and a[0]["picks"][0]["source"] == "Supplier A"
    r = client.post(f"/manager/approvals/{a[0]['id']}/decide", json={"approve": False, "note": "I'll call the supplier"}, headers=as_(NEHA))
    assert r.json()["request"]["status"] == "rejected"
    with SessionLocal() as db:
        assert db.query(Stall).filter(Stall.ro_id == SARAH).order_by(Stall.id.desc()).first().status == "open"


def test_agent_approves_alone_when_nothing_changes_for_anyone(client):
    with SessionLocal() as db:
        db.query(Stock).filter(Stock.store_id == 2, Stock.part_no == "TOY-WP-2021").first().qty = 3
        db.query(RepairOrder).filter(RepairOrder.id == SARAH).first().promised_at = at(17, 30)
        db.commit()
    report_pump(client)
    assert pending(client, NEHA) == [] and pending(client, ARJUN) == []
    with SessionLocal() as db:
        assert db.query(Stall).filter(Stall.ro_id == SARAH).order_by(Stall.id.desc()).first().status == "sourced"
        assert db.query(Message).filter(Message.ro_id == SARAH).count() == 1  # the customer was told
    log = client.get("/manager/activity", headers=as_(NEHA)).json()
    assert any(e["action"] == "auto_approved" for e in log)


def test_over_the_cost_limit_needs_the_manager(client, monkeypatch):
    monkeypatch.setattr(settings, "AUTO_APPROVE_LIMIT", 100.0)
    with SessionLocal() as db:
        db.query(Stock).filter(Stock.store_id == 2, Stock.part_no == "TOY-WP-2021").first().qty = 3
        db.query(RepairOrder).filter(RepairOrder.id == SARAH).first().promised_at = at(17, 30)
        db.commit()
    report_pump(client)
    a = pending(client, NEHA)
    assert len(a) == 1 and any("approve alone" in why for why in a[0]["reasons"])


def test_chat_answers_then_hands_over_to_the_manager(client):
    car = client.post("/me/chat", json={"text": "When will my car be ready?"}, headers=as_(SARAH)).json()
    assert car["chat"][-1]["sender"] == "bot" and "ready" in car["chat"][-1]["text"]
    car = client.post("/me/chat", json={"text": "This is unacceptable, I want to speak to the manager"}, headers=as_(SARAH)).json()
    assert car["escalated"] is True and "Neha Kapoor" in car["chat"][-1]["text"]
    # While a person has the conversation, the assistant stays quiet.
    car = client.post("/me/chat", json={"text": "Hello?"}, headers=as_(SARAH)).json()
    assert car["chat"][-1]["sender"] == "customer"

    custs = client.get("/manager/customers", headers=as_(NEHA)).json()
    assert custs[0]["ro_id"] == SARAH and custs[0]["escalation"]
    client.post(f"/manager/ro/{SARAH}/call", json={"text": "Explained the pump; offered a discount"}, headers=as_(NEHA))
    before = client.get("/me/car", headers=as_(SARAH)).json()["bill"]["total"]
    car = client.post(f"/manager/ro/{SARAH}/adjust", json={"amount": -1500, "reason": "Goodwill for the delay"}, headers=as_(NEHA)).json()
    assert car["bill"]["total"] < before
    assert client.post(f"/manager/ro/{SARAH}/adjust", json={"amount": -999999, "reason": "too much"}, headers=as_(NEHA)).status_code == 422
    car = client.post(f"/manager/ro/{SARAH}/resolve", json={"text": "Sorted on the phone"}, headers=as_(NEHA)).json()
    assert car["escalated"] is False
    assert any(n["kind"] == "bill" for n in car["notifications"])


def test_handover_choice(client):
    assert client.post("/me/handover", json={"mode": "home"}, headers=as_(SARAH)).status_code == 422
    car = client.post("/me/handover", json={"mode": "home", "address": "12 MG Road"}, headers=as_(SARAH)).json()
    assert car["handover"] == {"mode": "home", "address": "12 MG Road"}


def test_payment_needs_test_keys_and_a_valid_signature(client, monkeypatch):
    monkeypatch.setattr(settings, "RAZORPAY_KEY_ID", "")  # whatever backend/.env holds
    assert client.get("/payments/config").json()["enabled"] is False
    assert client.post("/payments/order", headers=as_(SARAH)).status_code == 503
    monkeypatch.setattr(settings, "RAZORPAY_KEY_ID", "rzp_test_demo")
    monkeypatch.setattr(settings, "RAZORPAY_KEY_SECRET", "secret123")
    total = client.get("/me/car", headers=as_(SARAH)).json()["bill"]["total"]
    with SessionLocal() as db:
        db.add(Payment(ro_id=SARAH, amount_paise=round(total * 100), provider_order_id="order_TEST1", status="created"))
        db.commit()
    bad = client.post("/payments/verify", json={"razorpay_order_id": "order_TEST1", "razorpay_payment_id": "pay_1",
                                                  "razorpay_signature": "nope"}, headers=as_(SARAH))
    assert bad.status_code == 400
    with SessionLocal() as db:
        db.query(Payment).filter(Payment.provider_order_id == "order_TEST1").first().status = "created"
        db.commit()
    sig = hmac.new(b"secret123", b"order_TEST1|pay_1", hashlib.sha256).hexdigest()
    car = client.post("/payments/verify", json={"razorpay_order_id": "order_TEST1", "razorpay_payment_id": "pay_1",
                                                 "razorpay_signature": sig}, headers=as_(SARAH)).json()
    assert car["bill"]["paid"] is True and car["bill"]["due"] == 0
    # Another customer can't verify Sarah's order.
    assert client.post("/payments/verify", json={"razorpay_order_id": "order_TEST1", "razorpay_payment_id": "pay_1",
                                                  "razorpay_signature": sig}, headers=as_(DAVID)).status_code == 404


# ------------------------------------------------------------------ voice notes

def test_voice_note_lists_every_part_said(client):
    r = client.post("/tech/voice", json={"ro_id": SARAH, "text": "The water pump is leaking and the brake pads are worn, battery is fine"},
                    headers=as_(RAVI))
    assert r.status_code == 200, r.text
    parts = r.json()["parts"]
    assert [p["category"] for p in parts] == ["water pump", "brake pads"]
    assert all(p["fits"] and not p["already"] for p in parts)


def test_voice_note_in_hindi_kannada_and_tamil_script(client):
    for text, lang in (("वाटर पंप और बैटरी बदलना है", "hi-IN"), ("ವಾಟರ್ ಪಂಪ್ ಮತ್ತು ಬ್ಯಾಟರಿ ಬೇಕು", "kn-IN"),
                       ("வாட்டர் பம்ப் மற்றும் பேட்டரி வேண்டும்", "ta-IN")):
        parts = client.post("/tech/voice", json={"ro_id": SARAH, "text": text, "language": lang}, headers=as_(RAVI)).json()["parts"]
        assert {p["category"] for p in parts} == {"water pump", "battery"}, (lang, parts)


def test_voice_marks_parts_already_reported_and_needs_a_key_for_audio(client, monkeypatch):
    report_pump(client)
    parts = client.post("/tech/voice", json={"ro_id": SARAH, "text": "water pump"}, headers=as_(RAVI)).json()["parts"]
    assert parts[0]["already"] is True
    monkeypatch.setattr(settings, "SARVAM_API_KEY", "")
    r = client.post("/tech/voice", json={"ro_id": SARAH, "audio_b64": "AAAA", "mime": "audio/webm"}, headers=as_(RAVI))
    assert r.status_code == 503 and "SARVAM_API_KEY" in r.json()["detail"]
    assert client.post("/tech/voice", json={"ro_id": SARAH, "text": "pump"}, headers=as_(NEHA)).status_code == 403


# ------------------------------------------------------------------ pipeline edge cases

def test_last_unit_gone_before_its_manager_answers(client):
    report_pump(client)
    b = pending(client, ARJUN)[0]
    with SessionLocal() as db:  # Store B's own job takes it meanwhile
        s = db.query(Stock).filter(Stock.store_id == 2, Stock.part_no == "TOY-WP-2021").first()
        s.reserved = s.qty
        db.commit()
    r = client.post(f"/manager/approvals/{b['id']}/decide", json={"approve": True}, headers=as_(ARJUN))
    assert r.status_code == 200 and r.json()["request"]["status"] == "closed" and "already gone" in r.json()["closed"]
    a = pending(client, NEHA)  # the agent moved on to the next source
    assert len(a) == 1 and a[0]["picks"][0]["source_type"] == "supplier"


def test_manager_cannot_take_a_declined_last_unit_by_hand(client):
    report_pump(client)
    b = pending(client, ARJUN)[0]
    client.post(f"/manager/approvals/{b['id']}/decide", json={"approve": False}, headers=as_(ARJUN))
    a = pending(client, NEHA)[0]
    store_b = next(o for g in a["alternatives"] for o in g["options"] if o["source_type"] == "sister_store" and o["source_id"] == 2)
    r = client.post(f"/manager/approvals/{a['id']}/decide",
                    json={"approve": True, "options": [{k: store_b[k] for k in ("part_no", "source_type", "source_id")}]}, headers=as_(NEHA))
    assert r.status_code == 409 and "kept" in r.json()["detail"]
    with SessionLocal() as db:
        s = db.query(Stock).filter(Stock.store_id == 2, Stock.part_no == "TOY-WP-2021").first()
        assert s.qty - s.reserved == 1  # still on Store B's shelf


def test_manager_picking_another_stores_last_unit_asks_that_store_first(client):
    with SessionLocal() as db:  # Store C has two pumps when the agent looks
        db.query(Stock).filter(Stock.store_id == 3, Stock.part_no == "TOY-WP-2021").first().qty = 2
        db.commit()
    report_pump(client)
    b = pending(client, ARJUN)[0]
    client.post(f"/manager/approvals/{b['id']}/decide", json={"approve": False}, headers=as_(ARJUN))
    a = pending(client, NEHA)[0]
    last_units = [o for g in a["alternatives"] for o in g["options"] if o["source_type"] == "sister_store" and o["source_id"] != 2]
    assert last_units, a["alternatives"]
    o = last_units[0]
    with SessionLocal() as db:  # ...and only one by the time the manager picks it
        db.query(Stock).filter(Stock.store_id == o["source_id"], Stock.part_no == o["part_no"]).first().qty = 1
        db.commit()
    r = client.post(f"/manager/approvals/{a['id']}/decide",
                    json={"approve": True, "options": [{k: o[k] for k in ("part_no", "source_type", "source_id")}]}, headers=as_(NEHA))
    assert r.status_code == 409 and "asked first" in r.json()["detail"]
    other_mgr = 200 + o["source_id"]
    assert any(p["kind"] == "last_unit" for p in pending(client, other_mgr))


def test_a_new_part_while_the_manager_decides_is_not_dropped(client):
    with SessionLocal() as db:  # no battery on Store A's shelf either
        db.query(Stock).filter(Stock.store_id == 1, Stock.part_no == "TOY-BAT-2021").first().qty = 0
        db.commit()
    report_pump(client)
    b = pending(client, ARJUN)[0]
    client.post(f"/manager/approvals/{b['id']}/decide", json={"approve": False}, headers=as_(ARJUN))
    first = pending(client, NEHA)[0]
    r = client.post("/tech/report", json={"ro_id": SARAH, "parts": ["battery"]}, headers=as_(RAVI))
    assert r.status_code == 200
    with SessionLocal() as db:
        assert db.query(ApprovalRequest).filter(ApprovalRequest.id == first["id"]).first().status == "closed"
        stall = db.query(Stall).filter(Stall.ro_id == SARAH).order_by(Stall.id.desc()).first()
        missing = set(stall.missing or [])
    assert missing == {"TOY-WP-2021", "TOY-BAT-2021"}
    now = pending(client, NEHA)  # one fresh request that covers both parts
    assert len(now) == 1 and {p["part_no"] for p in now[0]["picks"]} == missing


def test_approving_after_the_job_moved_on_closes_the_request(client):
    report_pump(client)
    b = pending(client, ARJUN)[0]
    with SessionLocal() as db:
        db.query(Stall).filter(Stall.ro_id == SARAH).order_by(Stall.id.desc()).first().status = "dismissed"
        db.commit()
    r = client.post(f"/manager/approvals/{b['id']}/decide", json={"approve": True}, headers=as_(ARJUN))
    assert r.status_code == 200 and r.json()["request"]["status"] == "closed"


def test_discount_after_payment_shows_a_refund(client):
    total = client.get("/me/car", headers=as_(SARAH)).json()["bill"]["total"]
    with SessionLocal() as db:
        db.add(Payment(ro_id=SARAH, amount_paise=round(total * 100), provider_order_id="order_PAID", status="paid", paid_at=at(11)))
        db.commit()
    car = client.post(f"/manager/ro/{SARAH}/adjust", json={"amount": -1000, "reason": "Goodwill for the delay"}, headers=as_(NEHA)).json()
    assert car["bill"]["paid"] is True and car["bill"]["refund_due"] == pytest.approx(1180, abs=0.02)


# ------------------------------------------------------------------ reports & languages

def test_reports_cover_thirty_days_with_today_live(client):
    report_pump(client)
    r = client.get("/manager/reports", headers=as_(NEHA)).json()
    assert len(r["daily"]) == 30 and r["daily"][-1]["today"] is True
    assert r["daily"][-1]["stockout"] >= 1  # the pump just reported
    assert r["totals"]["stockout"] > 10 and r["top_out_of_stock"] and r["borrowing"]
    assert client.get("/manager/reports", headers=as_(RAVI)).status_code == 403
    assert len(client.get("/manager/reports?days=7", headers=as_(NEHA)).json()["daily"]) == 7


def test_chat_takes_the_app_language(client):
    assert client.post("/me/chat", json={"text": "When will my car be ready?", "lang": "ta"}, headers=as_(SARAH)).status_code == 200
    assert client.post("/me/chat", json={"text": "hi", "lang": "fr"}, headers=as_(SARAH)).status_code == 422
