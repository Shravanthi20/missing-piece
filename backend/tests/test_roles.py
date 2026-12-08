"""Role-based flow: technician reports, managers decide what the agent may not, customers follow, chat and pay."""
import hashlib
import re
import hmac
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
from models import ApprovalRequest, Message, Payment, Plan, RepairOrder, Stall, Stock
from seed import seed_database
from trust import queue
from trust.auto_text import flush_pickup_texts

TODAY = clock._real_now().date()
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
    """Staff by id; a customer (a repair order number) only through their private link."""
    if user_id >= 1000:
        from workflow.links import token_for

        with SessionLocal() as db:
            token = token_for(user_id, db)
            db.commit()
        return {"X-Customer-Token": token}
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
    # The pump is new work Sarah hasn't agreed to: Neha's approval only holds it and asks Sarah
    assert approval["waiting_for_customer"] and approval["reservations"][0]["status"] == "held"

    with SessionLocal() as db:
        assert db.query(Stall).filter(Stall.ro_id == SARAH).order_by(Stall.id.desc()).first().status == "sourced"
        s = db.query(Stock).filter(Stock.store_id == 2, Stock.part_no == "TOY-WP-2021").first()
        assert s.qty - s.reserved == 0  # set aside for her: no other bay can take it meanwhile

    car = client.get("/me/car", headers=as_(SARAH)).json()
    assert car["delayed"] is True
    assert car["extra_parts"][0]["state"] == "held" and car["extra_parts"][0]["waiting_for"] == "Sarah"
    labels = [l["label"] for l in car["bill"]["lines"]]
    assert not any("Water pump" in l for l in labels)  # offered, not agreed: not on the bill yet
    assert car["steps"][car["step"]] == "Extra repair found"
    assert client.post("/events", json={"type": "part_arrived", "plan_id": approval["plan_id"]}).status_code == 409

    # Sarah approves: only now does Store B ship it
    car = client.post("/me/approve-repair", headers=as_(SARAH)).json()
    assert car["extra_parts"][0]["state"] == "coming"
    labels = [l["label"] for l in car["bill"]["lines"]]
    assert any("Water pump" in l for l in labels) and "Sorry for the wait" in labels
    assert car["steps"][car["step"]] == "Part on the way"
    log = [e for e in client.get(f"/audit?ro_id={SARAH}").json() if e["action"] in ("part_held", "hold_confirmed")]
    assert [e["action"] for e in reversed(log)] == ["part_held", "hold_confirmed"]
    assert log[-1]["reason"].startswith("Held at Store B - Sister Store, not shipped") and "Waiting for Sarah" in log[-1]["reason"]
    assert log[0]["reason"].startswith("Sarah approved: transfer from Store B - Sister Store sent, arriving about ")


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


def _room_for_the_pump():
    with SessionLocal() as db:
        db.query(Stock).filter(Stock.store_id == 2, Stock.part_no == "TOY-WP-2021").first().qty = 3
        db.query(RepairOrder).filter(RepairOrder.id == SARAH).first().promised_at = at(17, 30)
        db.commit()


def test_new_work_the_customer_has_not_agreed_to_needs_the_manager(client):
    _room_for_the_pump()  # on time, nobody moves, not a last unit: only the new work is left
    report_pump(client)
    a = pending(client, NEHA)
    assert len(a) == 1 and a[0]["reasons"] == ["New work on top of the brake job: Sarah hasn't agreed to the water pump yet."]


def test_agent_approves_alone_when_the_customer_agreed_and_nothing_changes(client):
    _room_for_the_pump()
    from trust.holds import agree
    with SessionLocal() as db:  # Sarah already said yes to the water pump in the app (e.g. before a re-source)
        agree(SARAH, ["water pump"], db)
        db.commit()
    report_pump(client)
    assert pending(client, NEHA) == [] and pending(client, ARJUN) == []
    with SessionLocal() as db:
        assert db.query(Stall).filter(Stall.ro_id == SARAH).order_by(Stall.id.desc()).first().status == "sourced"
        texts = db.query(Message).filter(Message.ro_id == SARAH).all()
        assert len(texts) == 1 and "we're bringing in the water pump" in texts[0].text and "on time" in texts[0].text
    log = [e for e in client.get("/manager/activity", headers=as_(NEHA)).json() if e["action"] == "auto_approved"]
    assert len(log) == 1 and log[0]["reason"].startswith("Auto-approved: Sarah agreed to the water pump in the app")
    assert "Sarah's car is ready 2:15 PM, promised 5:30 PM," in log[0]["reason"]  # the real time, then the promise


def test_parts_for_the_booked_job_are_approved_without_a_person(client):
    with SessionLocal() as db:  # Sarah's brake job is short of pads here; a sister store has plenty
        db.query(Stock).filter(Stock.store_id == 1, Stock.part_no == "TOY-BP-2021").first().qty = 0
        sister = db.query(Stock).filter(Stock.store_id == 2, Stock.part_no == "TOY-BP-2021").first()
        if sister is None:
            db.add(Stock(store_id=2, part_no="TOY-BP-2021", qty=5, reserved=0))
        else:
            sister.qty = 5
        db.query(RepairOrder).filter(RepairOrder.id == SARAH).first().promised_at = at(17, 30)
        db.commit()
    r = client.post("/tech/report", json={"ro_id": SARAH, "parts": ["brake pads"], "note": "Pads worn to the metal."}, headers=as_(RAVI))
    assert r.status_code == 200, r.text
    assert pending(client, NEHA) == []
    log = [e for e in client.get("/manager/activity", headers=as_(NEHA)).json() if e["action"] == "auto_approved"]
    assert len(log) == 1 and log[0]["reason"].startswith("Auto-approved: already-approved work, Sarah's car is ready 1:45 PM, promised 5:30 PM")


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
                                                  "razorpay_signature": sig}, headers=as_(DAVID)).status_code == 409


def test_a_payment_razorpay_took_is_recorded_even_if_the_checkout_never_called_back(client, monkeypatch):
    import httpx

    monkeypatch.setattr(settings, "RAZORPAY_KEY_ID", "rzp_test_demo")
    monkeypatch.setattr(settings, "RAZORPAY_KEY_SECRET", "secret123")
    total = client.get("/me/car", headers=as_(SARAH)).json()["bill"]["total"]
    with SessionLocal() as db:
        db.add(Payment(ro_id=SARAH, amount_paise=round(total * 100), provider_order_id="order_PAID", status="created"))
        db.add(Payment(ro_id=SARAH, amount_paise=100, provider_order_id="order_OPEN", status="created"))
        db.commit()

    class Resp:
        def __init__(self, body):
            self.body = body

        def json(self):
            return self.body

    def fake_get(url, **_):
        if url.endswith("/order_PAID"):
            return Resp({"status": "paid"})
        if url.endswith("/order_PAID/payments"):
            return Resp({"items": [{"id": "pay_LATE", "status": "captured"}]})
        return Resp({"status": "attempted"})

    monkeypatch.setattr(httpx, "get", fake_get)
    car = client.post("/payments/check", headers=as_(SARAH)).json()
    assert car["bill"]["paid"] is True and car["bill"]["due"] == 0
    with SessionLocal() as db:
        assert db.query(Payment).filter(Payment.provider_order_id == "order_PAID").first().provider_payment_id == "pay_LATE"
        assert db.query(Payment).filter(Payment.provider_order_id == "order_OPEN").first().status == "created"
    # Paying again finds nothing left to pay instead of reopening a paid order
    assert client.post("/payments/order", headers=as_(SARAH)).status_code == 409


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


def test_reports_compare_with_the_period_before_and_any_store(client):
    r = client.get("/manager/reports?days=90", headers=as_(NEHA)).json()
    assert len(r["daily"]) == 90 and r["previous"] is not None
    k = r["kpis"]
    assert k["stalls"] > 0 and k["resolved"] <= k["stalls"] and k["rupees_saved"] > 0 and k["idle_hours_saved"] > 0
    assert 0.8 < k["promises_kept"] <= 1
    assert all(d["open"] + d["borrowed"] + d["supplier_order"] >= d["stockout"] for d in r["daily"])
    assert all(p["rupees_saved"] > 0 for p in r["top_out_of_stock"])
    other = client.get("/manager/reports?days=30&store_id=2", headers=as_(NEHA)).json()
    assert other["store"] == "Store B" and [s["name"] for s in other["stores"]] == ["Store A", "Store B", "Store C"]


def test_chat_takes_the_app_language(client):
    assert client.post("/me/chat", json={"text": "When will my car be ready?", "lang": "ta"}, headers=as_(SARAH)).status_code == 200
    assert client.post("/me/chat", json={"text": "hi", "lang": "fr"}, headers=as_(SARAH)).status_code == 422


# ---------- The customer's text in the customer's language ----------

SARAH_TEXT = ("Hi Sarah, while working on your car we found it also needs a new water pump. One is on its way, and your car "
              "will be ready at 2:15 PM instead of 1:00 PM. Sorry for the delay. Tap the link to approve, or choose Not now.")


def _fake_translator(monkeypatch, keep_times=True):
    import workflow.voice as voice
    from trust import translate
    calls = []
    monkeypatch.setattr(translate, "_CACHE", {})

    def fake(text, lang, source="en-IN"):
        calls.append(lang)
        return f"[{lang}] " + (text if keep_times else "சரி")

    monkeypatch.setattr(voice, "translate_text", fake)
    return calls


def test_the_customer_gets_the_text_in_her_app_language_with_approve_not_reply_yes(client, monkeypatch):
    calls = _fake_translator(monkeypatch)
    client.get("/me/car?lang=ta", headers=as_(SARAH))  # Sarah uses the app in Tamil
    preview = client.post("/messages/preview", json={"ro_id": SARAH, "text": SARAH_TEXT, "pickup_at": at(14, 15).isoformat()}).json()
    assert preview["lang"] == "ta" and preview["by"] == "AI" and "இணைப்பைத் தட்டுங்கள்" in preview["sms"]
    assert re.search(r"http://localhost:5173/#/c/[a-z2-9]{10}$", preview["sms"])  # the SMS carries her link
    client.post("/messages", json={"ro_id": SARAH, "text": SARAH_TEXT, "pickup_at": at(14, 15).isoformat()})
    assert calls == ["ta"]  # the preview's translation is the one sent
    note = next(n for n in client.get("/me/car?lang=ta", headers=as_(SARAH)).json()["notifications"] if n["kind"] == "text")
    assert note["text_local"].startswith("[ta] ") and "2:15 PM" in note["text_local"]
    assert "ஒப்புதல் அளி" in note["text_local"] and "http" not in note["text_local"]  # in the app: tap Approve
    assert note["text"].endswith("Tap Approve below to go ahead with the water pump.") and note["asks"]
    with SessionLocal() as db:  # both kept on the message: the English the manager sent, the Tamil she got
        m = db.query(Message).filter(Message.ro_id == SARAH).one()
        assert m.text.startswith(SARAH_TEXT[:-1] + ": http") and m.lang == "ta"
        assert m.translations["ta"]["sms"] == preview["sms"]
    # She switches to Hindi: the message is translated again and kept
    note = next(n for n in client.get("/me/car?lang=hi", headers=as_(SARAH)).json()["notifications"] if n["kind"] == "text")
    assert note["text_local"].startswith("[hi] ") and calls == ["ta", "hi"]


def test_a_translation_that_loses_the_time_falls_back_to_the_template(client, monkeypatch):
    _fake_translator(monkeypatch, keep_times=False)
    client.get("/me/car?lang=ta", headers=as_(SARAH))
    client.post("/messages", json={"ro_id": SARAH, "text": SARAH_TEXT, "pickup_at": at(14, 15).isoformat()})
    note = next(n for n in client.get("/me/car?lang=ta", headers=as_(SARAH)).json()["notifications"] if n["kind"] == "text")
    assert note["text_local"].startswith("வணக்கம் Sarah") and "2:15 PM" in note["text_local"] and "1:00 PM" in note["text_local"]


def test_every_template_fills_in_every_language():
    from trust.translate import TEMPLATES, facts, from_template, versions

    f = facts("Sarah", "2021 Toyota RAV4", "water pump", at(14, 15), at(13), None, TODAY)
    assert f["kind"] == "first_late"
    assert facts("Sarah", "car", "water pump", at(13, 30), at(13), "2:15 PM", TODAY)["kind"] == "update_sooner"
    assert facts("Sarah", "car", "water pump", at(15), at(13), "2:15 PM", TODAY)["kind"] == "update_later"
    for lang, kinds in TEMPLATES.items():
        for kind in kinds:
            text = from_template({**f, "kind": kind, "told": "1:45 PM"}, lang)
            assert "{" not in text and "Sarah" in text
    assert versions("Hi Sarah, good news: ready at 1:30 PM.", "en", f) == {
        "sms": "Hi Sarah, good news: ready at 1:30 PM.", "app": "Hi Sarah, good news: ready at 1:30 PM.", "by": "original", "asks": False}


def test_the_customer_approves_the_found_repair_in_the_app(client):
    before = client.post("/me/approve-repair", headers=as_(SARAH)).json()
    assert not before["repair_ok"]  # nothing found yet: nothing to approve
    _sarah_asked(client)
    car = client.post("/me/approve-repair", headers=as_(SARAH)).json()
    assert car["repair_ok"] and car["awaiting_ok"] == []
    client.post("/me/approve-repair", headers=as_(SARAH))  # a second tap changes nothing
    log = [e for e in client.get(f"/audit?ro_id={SARAH}").json() if e["action"] == "customer_approved_repair"]
    assert len(log) == 1


def test_screen_lines_are_translated_and_a_changed_time_keeps_the_english(client, monkeypatch):
    import workflow.voice as voice
    from trust import translate

    monkeypatch.setattr(translate, "_SCREEN", {})
    monkeypatch.setattr(voice, "translate_text",
                        lambda text, lang, source="en-IN": "தவறு 9:99" if "12:15" in text else f"[{lang}] {text}")
    out = client.post("/translate", json={"lang": "ta", "texts": ["The water pump job starts at 12:15 PM.", "Stock is low."]}).json()
    assert out["texts"] == [None, "[ta] Stock is low."]  # a translation that changes the time is not shown
    assert client.post("/translate", json={"lang": "en", "texts": ["x"]}).status_code == 422


def test_the_assistant_names_the_button_and_people_in_the_app_language(monkeypatch):
    import workflow.voice as voice
    from trust import translate
    from workflow import assistant

    monkeypatch.setattr(translate, "local_name", lambda name, lang: {"Sarah": "சாரா"}.get(name, name))
    monkeypatch.setattr(voice, "translate_text", lambda text, lang, source="en-IN": f"[{lang}] {text}")
    with SessionLocal() as db:
        from workflow import views
        status = views.car_status(db.query(RepairOrder).get(SARAH), db)
    answer, by = assistant.reply("can you sing", status, "ta")  # nothing the rules know: offer a person
    assert by == "rules" and answer.endswith("'ஒருவருடன் பேசு' என்பதைத் தட்டுங்கள், சர்வீஸ் மேலாளர் உங்களைத் தொடர்புகொள்வார்.")
    assert "Talk to a person" not in answer
    hello, _ = assistant.reply("hello", status, "ta")
    assert "சாரா" in hello and "Sarah" not in hello


NOAH = 4525


def test_noahs_pads_are_approved_alone_when_the_shuffle_keeps_everyone_on_time(client):
    r = client.post("/tech/report", json={"ro_id": NOAH, "parts": ["brake pads"], "note": "No pads for the 2015 RAV4."}, headers=as_(RAVI))
    assert r.status_code == 200, r.text
    assert pending(client, NEHA) == []
    log = [e for e in client.get("/manager/activity", headers=as_(NEHA)).json() if e["action"] == "auto_approved"]
    assert len(log) == 1 and log[0]["reason"].startswith("Auto-approved: already-approved work, Noah's car is ready 5:15 PM, promised 5:30 PM")
    with SessionLocal() as db:  # the agent texts Noah itself: the part is coming, the car is on time
        texts = db.query(Message).filter(Message.ro_id == NOAH).all()
        assert len(texts) == 1 and texts[0].text.startswith("Hi Noah, an update on your") and "brake pads" in texts[0].text
    told = [e for e in client.get(f"/audit?ro_id={NOAH}").json() if e["action"] == "customer_texted"]
    assert len(told) == 1 and "sent automatically" in told[0]["reason"]
    assert not [a for a in client.get("/schedule").json()["alerts"] if a["ro_id"] == NOAH]  # nothing left to tell him


def test_a_customer_pushed_past_the_time_they_were_texted_still_needs_the_manager(client):
    from replan.service import _still_on_time, record_told

    with SessionLocal() as db:
        noah = db.query(RepairOrder).get(4525)
        assert _still_on_time(noah.id, at(14), db)  # promised 5:30 PM, nothing texted yet
        db.add(Message(ro_id=noah.id, text="Your car will be ready at 1:30 PM.", sent_at=at(10)))
        db.flush()
        m = db.query(Message).filter(Message.ro_id == noah.id).one()
        record_told(noah.id, m.id, at(13, 30).isoformat(), db)
        assert not _still_on_time(noah.id, at(14), db)  # he was told 1:30 PM
        assert not _still_on_time(noah.id, at(18), db)  # past the promise


def test_an_earlier_pickup_is_not_texted_automatically_the_manager_gets_an_alert(client):
    """A pickup that moves because of another car is the manager's text: an alert with a Text button."""
    from replan.service import record_told, replan, with_told

    with SessionLocal() as db:
        pickup = datetime.fromisoformat(replan(1, "test", db)["pickups"][str(4525)])
        m = Message(ro_id=4525, text="Your car will be ready at a later time.", sent_at=at(10))
        db.add(m)
        db.flush()
        record_told(4525, m.id, (pickup + timedelta(minutes=45)).isoformat(), db)  # Noah was told 45 min later
        db.commit()
        schedule = replan(1, "a slot opened up", db)
        flush_pickup_texts(db, clock.now() + timedelta(seconds=200))
        assert db.query(Message).filter(Message.ro_id == 4525).count() == 1  # nothing sent by itself
        alert = next(a for a in with_told(schedule, db)["alerts"] if a["ro_id"] == 4525)
        assert "text_pending" not in alert


# ---------- Part arrived, wrong or damaged part, approval reminders ----------

def _noah_on_the_way(client):
    client.post("/tech/report", json={"ro_id": NOAH, "parts": ["brake pads"], "note": "No pads for the 2015 RAV4."}, headers=as_(RAVI))
    item = next(i for i in client.get("/sourcing?store_id=1").json() if i["stall"]["ro_id"] == NOAH)
    return item


def test_a_checked_in_part_is_delivered_to_the_bay_and_the_technician_sees_it(client):
    item = _noah_on_the_way(client)
    r = client.post("/events", json={"type": "part_arrived", "plan_id": item["plan_id"]})
    assert r.status_code == 200 and "delivered to Bay" in r.json()["message"]
    job = next(j for j in client.get("/tech/jobs", headers=as_(RAVI)).json() if j["ro_id"] == NOAH)
    pads = next(p for p in job["parts"] if p["state"] == "delivered")
    assert job["stage"] == "delivered" and pads["delivered_to"].startswith("Bay")
    assert client.post("/events", json={"type": "part_arrived", "plan_id": item["plan_id"]}).status_code == 409


def test_the_delivered_to_bay_is_the_same_in_the_toast_the_phone_and_the_log(client):
    item = _noah_on_the_way(client)
    msg = client.post("/events", json={"type": "part_arrived", "plan_id": item["plan_id"]}).json()["message"]
    bay = re.search(r"delivered to (Bay \d+)", msg).group(1)
    techs = [RAVI] + [u for u in (102, 103, 104) if u != RAVI]
    cards = [j for u in techs for j in client.get("/tech/jobs", headers=as_(u)).json() if j["ro_id"] == NOAH]
    pads = [p for j in cards for p in j["parts"] if p["state"] == "delivered"]
    assert pads and all(p["delivered_to"] == bay for p in pads)
    lines = [e["reason"] for e in client.get(f"/audit?ro_id={NOAH}").json()
             if e["action"] in ("part_here_carry_on", "job_dropped", "part_arrived")]
    assert lines and all(re.findall(r"Bay \d+", ln) in ([], [bay]) or bay in ln for ln in lines)
    for ln in lines:
        assert set(re.findall(r"(?:in|to) (Bay \d+)", ln)) <= {bay}, ln


def test_a_job_past_its_planned_end_counts_as_finished_not_late(client):
    try:
        client.get("/schedule?store_id=1")
        # The clock skips to 2 PM; nobody tapped Done on David's 10:30-11:30 oil change
        assert client.post("/demo/advance", json={"minutes": 225}).status_code == 200
        david = next(c for c in client.get("/manager/customers", headers=as_(NEHA)).json() if c["ro_id"] == DAVID)
        assert david["done_by_plan"] and not david["delayed"] and "late" not in david["flags"]
        assert david["state"] == "ready" and not david["pickup_at"].startswith("2026-12-08T14:")
    finally:
        clock.set_offset(0)


def test_a_damaged_part_is_written_off_and_the_agent_finds_another_source(client):
    item = _noah_on_the_way(client)
    first = item["chosen"][0]
    with SessionLocal() as db:
        before = db.query(Stock).filter(Stock.store_id == first["source_id"], Stock.part_no == first["part_no"]).first().qty
    r = client.post("/events", json={"type": "part_wrong", "plan_id": item["plan_id"], "problem": "damaged"})
    assert r.status_code == 200 and "arrived damaged" in r.json()["message"]
    with SessionLocal() as db:
        from models import Plan
        assert db.query(Stock).filter(Stock.store_id == first["source_id"], Stock.part_no == first["part_no"]).first().qty == before - 1
        assert db.query(Plan).filter(Plan.id == item["plan_id"]).first().status == "returned"
        newer = db.query(Plan).filter(Plan.ro_id == NOAH, Plan.id > item["plan_id"]).order_by(Plan.id.desc()).first()
        sources = [(o["source_type"], o["source_id"]) for g in newer.options for o in g["options"]]
        assert (first["source_type"], first["source_id"]) not in sources  # that source is left out now


def test_the_technician_can_report_a_damaged_part_and_his_job_shows_it(client):
    item = _noah_on_the_way(client)
    client.post("/events", json={"type": "part_arrived", "plan_id": item["plan_id"]})
    assert client.post("/tech/part-problem", json={"ro_id": NOAH, "problem": "damaged"}, headers=as_(NEHA)).status_code == 403
    r = client.post("/tech/part-problem", json={"ro_id": NOAH, "problem": "damaged"}, headers=as_(RAVI))
    assert r.status_code == 200, r.text
    assert "arrived damaged. Ravi found them in the bay. Missing Piece is finding new ones." in r.json()["message"]
    job = next(j for j in client.get("/tech/jobs", headers=as_(RAVI)).json() if j["ro_id"] == NOAH)
    assert job["problem"]["problem"] == "damaged" and job["problem"]["by"] == "Ravi"
    assert job["problem"]["category"].lower() == "brake pads"
    log = [e for e in client.get(f"/audit?ro_id={NOAH}").json() if e["action"] == "part_wrong"]
    assert log and log[0]["actor"] == "Ravi"


def test_a_customer_who_does_not_approve_gets_a_reminder_then_the_manager_a_call_task(client):
    try:
        _chase_sarah(client)
    finally:
        clock.set_offset(0)  # the shop clock was moved ahead: later tests start at the usual time


def _chase_sarah(client):
    report_pump(client)  # the water pump is found and waiting for her answer
    client.post("/messages", json={"ro_id": SARAH, "text": SARAH_TEXT, "pickup_at": at(14, 15).isoformat()})
    assert client.post("/demo/advance", json={"minutes": 10}).json()["reminders"] == []
    assert client.post("/demo/advance", json={"minutes": 6}).json()["reminders"] == [f"nudged {SARAH}"]
    with SessionLocal() as db:
        nudge = db.query(Message).filter(Message.ro_id == SARAH).order_by(Message.id.desc()).first()
        assert nudge.text.startswith("Hi Sarah, a quick reminder") and "water pump" in nudge.text
        assert "Reply YES" not in nudge.text and re.search(r"See details and approve: http://localhost:5173/#/c/[a-z2-9]{10}$", nudge.text)
        from replan.service import told_pickup
        assert told_pickup(SARAH, db)["told"] == "2:15 PM"  # the reminder doesn't undo what she was told
    log = [e for e in client.get(f"/audit?ro_id={SARAH}").json() if e["action"] in ("customer_texted", "customer_nudged")]
    assert log[0]["action"] == "customer_nudged" and "a quick reminder" in log[0]["reason"]  # one entry for the reminder
    assert not any("a quick reminder" in e["reason"] for e in log[1:])
    assert client.post("/demo/advance", json={"minutes": 15}).json()["reminders"] == [f"call task {SARAH}"]
    custs = client.get("/manager/customers", headers=as_(NEHA)).json()
    esc = next(c for c in custs if c["ro_id"] == SARAH)["escalation"]
    # A call task, not "Sarah wants to talk to a person": she never asked
    assert esc["reason"].startswith("Call Sarah: no OK after 30 min and a reminder.") and "water pump" in esc["reason"]
    client.post("/me/approve-repair", headers=as_(SARAH))  # she says yes: the call task closes
    with SessionLocal() as db:
        from models import Escalation
        assert db.query(Escalation).filter(Escalation.ro_id == SARAH, Escalation.status == "open").count() == 0
    assert client.post("/demo/advance", json={"minutes": 30}).json()["reminders"] == []


def _sarah_asked(client):
    """Sarah's pump approved by both managers and the text that asks her sent."""
    report_pump(client)
    b = pending(client, ARJUN)[0]
    client.post(f"/manager/approvals/{b['id']}/decide", json={"approve": True}, headers=as_(ARJUN))
    a = pending(client, NEHA)[0]
    approval = client.post(f"/manager/approvals/{a['id']}/decide", json={"approve": True}, headers=as_(NEHA)).json()["approval"]
    client.post("/messages", json={"ro_id": SARAH, "text": SARAH_TEXT, "pickup_at": approval["pickup_at"]})
    return approval


def test_the_customer_can_decline_and_the_pump_is_released_replanned_and_deferred(client):
    _sarah_asked(client)
    before = client.get("/me/car", headers=as_(SARAH)).json()
    assert before["decline_warnings"][0]["part"].lower() == "water pump"
    assert "overheat" in before["decline_warnings"][0]["text"]

    car = client.post("/me/decline-repair", headers=as_(SARAH)).json()
    assert car["repair_declined"]["parts"] == ["water pump"]
    assert car["extra_parts"] == [] and not car["delayed"]  # only the brake job: ready on time again
    assert not any("Water pump" in l["label"] for l in car["bill"]["lines"])  # the bill drops back
    assert car["deferred"][0]["category"] == "water pump" and car["deferred"][0]["this_visit"]
    with SessionLocal() as db:
        s = db.query(Stock).filter(Stock.store_id == 2, Stock.part_no == "TOY-WP-2021").first()
        assert s.reserved == 0  # Store B's last pump is free for other cars again
        assert db.query(Stall).filter(Stall.ro_id == SARAH).order_by(Stall.id.desc()).first().status == "clear"
        last = db.query(Message).filter(Message.ro_id == SARAH).order_by(Message.id.desc()).first()
        assert (last.facts or {}).get("kind") == "declined_sooner", last.text  # told by itself, without "good news"
        assert last.text == ("Hi Sarah, thanks for letting us know. Without the water pump, your brake job is done at "
                             f"{last.text.split('done at ')[1].split(',')[0]}, earlier than the 2:15 PM we gave you.")
        assert "good news" not in last.text
    arjun = client.get("/manager/inbox", headers=as_(ARJUN)).json()["decided"]
    unit = next(x for x in arjun if x["kind"] == "last_unit")  # Arjun is told his unit isn't needed
    assert unit["status"] == "released" and unit["decision_note"] == (
        "No longer needed: Sarah said not now to the water pump. The water pump stays at Store B.")
    assert any(e["action"] == "last_unit_released" for e in client.get("/manager/activity", headers=as_(ARJUN)).json())
    log = client.get(f"/audit?ro_id={SARAH}").json()  # newest first
    order = [e["action"] for e in log if e["action"] in ("customer_declined_repair", "last_unit_released")]
    assert order == ["last_unit_released", "customer_declined_repair"]  # the decline, then the release it caused
    assert next(e for e in log if e["action"] == "last_unit_released")["actor"] == "Missing Piece"
    log = [e for e in client.get(f"/audit?ro_id={SARAH}").json() if e["action"] == "customer_declined_repair"]
    assert log and "overheat" in log[0]["reason"] and "reminder on" in log[0]["reason"]
    job = next(j for j in client.get("/tech/jobs", headers=as_(RAVI)).json() if j["ro_id"] == SARAH)
    assert job["stage"] == "clear"
    # Declining twice is harmless; approving after declining isn't offered
    assert client.post("/me/decline-repair", headers=as_(SARAH)).status_code == 200


def test_nothing_to_decline_and_no_declining_after_approving(client):
    assert client.post("/me/decline-repair", headers=as_(SARAH)).status_code == 409
    _sarah_asked(client)
    client.post("/me/approve-repair", headers=as_(SARAH))
    assert client.post("/me/decline-repair", headers=as_(SARAH)).status_code == 409


def test_call_me_opens_a_call_task_once(client):
    _sarah_asked(client)
    client.post("/me/call-me", headers=as_(SARAH))
    client.post("/me/call-me", headers=as_(SARAH))
    custs = client.get("/manager/customers", headers=as_(NEHA)).json()
    esc = next(c for c in custs if c["ro_id"] == SARAH)["escalation"]
    assert esc and "before deciding" in esc["reason"]
    with SessionLocal() as db:
        from models import Escalation
        assert db.query(Escalation).filter(Escalation.ro_id == SARAH, Escalation.status == "open").count() == 1


def test_declined_work_is_reminded_after_two_weeks(client):
    from trust.deferred import check_due

    _sarah_asked(client)
    client.post("/me/decline-repair", headers=as_(SARAH))
    with SessionLocal() as db:
        assert check_due(db, now=at(12) + timedelta(days=13)) == []
        assert check_due(db, now=at(12) + timedelta(days=15)) == [f"deferred {SARAH} water pump"]
        assert check_due(db, now=at(12) + timedelta(days=16)) == []  # once only
        last = db.query(Message).filter(Message.ro_id == SARAH).order_by(Message.id.desc()).first()
        assert last.text.startswith("Hi Sarah, a reminder about your") and "water pump" in last.text


def test_no_answer_releases_the_held_part_and_the_brakes_go_ahead(client):
    try:
        _sarah_asked(client)
        assert client.post("/demo/advance", json={"minutes": 16}).json()["reminders"] == [f"nudged {SARAH}"]
        assert client.post("/demo/advance", json={"minutes": 15}).json()["reminders"] == [f"call task {SARAH}"]
        assert client.post("/demo/advance", json={"minutes": 15}).json()["reminders"] == [f"released {SARAH}"]
        car = client.get("/me/car", headers=as_(SARAH)).json()
        assert car["extra_parts"] == [] and car["repair_declined"]["why"] == "no_answer"
        with SessionLocal() as db:
            from models import Escalation
            s = db.query(Stock).filter(Stock.store_id == 2, Stock.part_no == "TOY-WP-2021").first()
            assert s.reserved == 0  # free for another bay again
            assert db.query(Escalation).filter(Escalation.ro_id == SARAH, Escalation.status == "open").count() == 0
            texts = [m.text for m in db.query(Message).filter(Message.ro_id == SARAH).order_by(Message.id).all()]
            assert any(t.startswith("Hi Sarah, we didn't hear back about the water pump") for t in texts)
        log = [e for e in client.get(f"/audit?ro_id={SARAH}").json() if e["action"] == "hold_released"]
        assert log and "The hold at Store B - Sister Store is released, nothing was shipped" in log[0]["reason"]
    finally:
        clock.set_offset(0)


def test_parts_for_the_booked_job_are_ordered_straight_away(client):
    item = _noah_on_the_way(client)  # Noah's pads for his brake job: no need to ask him
    assert not item["held"]
    with SessionLocal() as db:
        from models import Reservation
        assert db.query(Reservation).filter(Reservation.ro_id == NOAH).first().status == "reserved"


def test_one_damaged_part_gives_one_report_and_one_replan_with_the_real_reason(client):
    import fakeredis

    r = fakeredis.FakeRedis()
    queue.use_client(r)
    item = _noah_on_the_way(client)
    before = len(client.get(f"/audit?ro_id={NOAH}").json())
    queued = r.xlen(queue.stream(1))
    client.post("/events", json={"type": "part_wrong", "plan_id": item["plan_id"], "problem": "damaged"})
    new = client.get(f"/audit?ro_id={NOAH}").json()[: -before or None]
    reports = [e for e in new if e["action"] == "part_wrong"]
    replans = [e for e in new if e["reason"].startswith("Re-planned after the brake pads arrived damaged")]
    assert len(reports) == 1 and "Reported at the parts counter" in reports[0]["reason"]
    assert len(replans) == 1
    assert not any("note" in e["reason"] for e in new if e["action"] == "bays_replanned")
    assert r.xlen(queue.stream(1)) == queued  # the event re-plans directly: nothing for the worker to repeat


def test_a_declined_part_cannot_be_checked_in_or_reported_damaged(client):
    _sarah_asked(client)
    plan_id = client.get(f"/sourcing?store_id=1").json()
    plan_id = next(i["plan_id"] for i in plan_id if i["stall"]["ro_id"] == SARAH)
    client.post("/me/decline-repair", headers=as_(SARAH))
    assert not any(i["stall"]["ro_id"] == SARAH for i in client.get("/sourcing?store_id=1").json())
    r = client.post("/events", json={"type": "part_wrong", "plan_id": plan_id, "problem": "damaged"})
    assert r.status_code == 409 and "declined" in r.json()["detail"]
    log = [e for e in client.get(f"/audit?ro_id={SARAH}").json() if e["action"] == "customer_declined_repair"]
    assert "The hold at Store B - Sister Store is released" in log[0]["reason"]


def _nowhere(part_no):
    """No sister store, supplier or approved alternative has this part."""
    from models import Alternative, Supplier

    with SessionLocal() as db:
        for s in db.query(Stock).filter(Stock.part_no == part_no).all():
            s.qty = 0
        db.query(Supplier).filter(Supplier.part_no == part_no).delete()
        db.query(Alternative).filter(Alternative.part_no == part_no).delete()
        db.commit()


def test_when_nothing_has_the_part_the_manager_gets_five_choices_and_a_follow_up(client):
    from models import AuditLog, Escalation

    _nowhere("TOY-WP-2021")
    report_pump(client)
    card = pending(client, NEHA)[0]
    assert card["kind"] == "no_source" and card["safe_to_drive"] is True
    assert "No sister store or supplier has the water pump." in card["reasons"]
    opts = client.get(f"/stalls/{card['stall_id']}/options").json()
    assert opts["parts"][0]["options"] == [] and [c["id"] for c in opts["no_source"]["choices"]] == [
        "send_home", "loaner", "call_supplier", "escalate", "not_today"]

    out = client.post(f"/stalls/{card['stall_id']}/no-source", json={"choice": "call_supplier", "manager_id": "Neha Kapoor"}).json()
    assert out["task"].startswith("Check with") and " by " in out["task"]
    assert "will update you by" in out["draft_text"] and "days" not in out["draft_text"]
    assert pending(client, NEHA) == []
    with SessionLocal() as db:
        task = db.query(Escalation).filter(Escalation.id == out["escalation_id"]).first()
        assert task.status == "open" and task.reason == out["task"]
        assert db.query(AuditLog).filter(AuditLog.action == "no_source_choice").count() == 1
    job = next(j for j in client.get("/tech/jobs", headers=as_(RAVI)).json() if j["ro_id"] == SARAH)
    assert any(p["state"] == "no_source" for p in job["parts"])
    assert client.get("/me/car", headers=as_(SARAH)).json()["escalated"] is False  # a follow-up isn't "talk to a person"
    client.post("/me/call-me", headers=as_(SARAH))
    assert client.get("/me/car", headers=as_(SARAH)).json()["escalated"] is True  # her own call request still counts
    # Another report doesn't raise the card again: the follow-up is open
    report_pump(client)
    assert pending(client, NEHA) == []
    try:  # nobody updates it: Neha is reminded once the deadline passes
        reminders = client.post("/demo/advance", json={"minutes": settings.NO_SOURCE_CHECK_MINUTES + 20}).json()["reminders"]
        assert f"overdue {SARAH}" in reminders
        with SessionLocal() as db:
            assert db.query(Escalation).filter(Escalation.id == out["escalation_id"]).first().reason.startswith("Overdue:")
    finally:
        clock.set_offset(0)


def test_customer_never_hears_found_when_nobody_has_the_part(client):
    from datetime import datetime

    from source.no_source import _fmt

    _nowhere("TOY-WP-2021")
    report_pump(client)
    # While Neha decides: looking for it, no deadline yet, and never "found" or "arranging"
    car = client.get("/me/car", headers=as_(SARAH)).json()
    pump = car["extra_parts"][0]
    assert pump["state"] == "no_source" and pump["update_by"] is None
    assert car["steps"][car["step"]] == "Extra repair found"
    reply = client.post("/me/chat", json={"text": "Why is my car delayed?"}, headers=as_(SARAH)).json()["chat"][-1]["text"]
    assert "No store or supplier near us has one in stock right now." in reply and "Neha Kapoor is deciding" in reply
    assert "arranging" not in reply and "found one" not in reply.lower()

    # Neha chooses: the customer is told the same deadline as the follow-up task and her text
    stall_id = pending(client, NEHA)[0]["stall_id"]
    out = client.post(f"/stalls/{stall_id}/no-source", json={"choice": "call_supplier", "manager_id": "Neha Kapoor"}).json()
    pump = client.get("/me/car", headers=as_(SARAH)).json()["extra_parts"][0]
    assert pump["state"] == "no_source" and pump["update_by"] == out["update_by"]
    when = _fmt(datetime.fromisoformat(out["update_by"]))
    assert f"will update you by {when}" in out["draft_text"]
    reply = client.post("/me/chat", json={"text": "Why is my car delayed?"}, headers=as_(SARAH)).json()["chat"][-1]["text"]
    assert f"We'll update you by {when}." in reply and "arranging" not in reply


def test_send_home_frees_the_bay_but_is_refused_when_the_car_is_unsafe(client):
    _nowhere("TOY-WP-2021")
    report_pump(client)
    stall_id = pending(client, NEHA)[0]["stall_id"]
    out = client.post(f"/stalls/{stall_id}/no-source", json={"choice": "send_home"}).json()
    assert "take it home today" in out["draft_text"] and "tomorrow 12:00 PM" in out["draft_text"]
    plan = client.get("/schedule?store_id=1").json()
    sarah = [j for j in plan["jobs"] if j["ro_id"] == SARAH]
    assert sarah and all("pump" not in j["label"].lower() for j in sarah)  # only the brake job is left

    _nowhere("TOY-BP-2015")
    client.post("/tech/report", json={"ro_id": NOAH, "parts": ["brake pads"], "note": "No pads."}, headers=as_(RAVI))
    card = next(r for r in pending(client, NEHA) if r["ro"]["ro_id"] == NOAH)
    assert card["safe_to_drive"] is False
    r = client.post(f"/stalls/{card['stall_id']}/no-source", json={"choice": "send_home"})
    assert r.status_code == 409 and "isn't safe to drive" in r.json()["detail"]
    out = client.post(f"/stalls/{card['stall_id']}/no-source", json={"choice": "loaner"}).json()
    assert "loaner" in out["draft_text"]
    with SessionLocal() as db:
        assert db.query(RepairOrder).filter(RepairOrder.id == NOAH).first().status == "parked"
    assert not any(j["ro_id"] == NOAH for j in client.get("/schedule?store_id=1").json()["jobs"])  # its bay is free


def test_the_found_page_cannot_take_another_stores_last_unit_before_its_manager_agrees(client):
    report_pump(client)
    assert [r["kind"] for r in pending(client, ARJUN)] == ["last_unit"]
    with SessionLocal() as db:
        stall_id = db.query(Stall).filter(Stall.ro_id == SARAH).first().id
    opts = client.get(f"/stalls/{stall_id}/options").json()
    top = opts["parts"][0]["options"][0]
    pick = {"options": [{k: top[k] for k in ("part_no", "source_type", "source_id")}], "manager_id": "Neha Kapoor"}
    r = client.post(f"/plans/{opts['plan_id']}/approve", json=pick)
    assert r.status_code == 409 and "Still waiting for Arjun" in r.json()["detail"]
    with SessionLocal() as db:
        assert db.query(Stock).filter(Stock.store_id == 2, Stock.part_no == "TOY-WP-2021").first().reserved == 0
    b = pending(client, ARJUN)[0]
    client.post(f"/manager/approvals/{b['id']}/decide", json={"approve": True}, headers=as_(ARJUN))
    assert client.post(f"/plans/{opts['plan_id']}/approve", json=pick).status_code == 200  # once he agrees


def _neha_card(client):
    report_pump(client)
    b = pending(client, ARJUN)[0]
    client.post(f"/manager/approvals/{b['id']}/decide", json={"approve": True}, headers=as_(ARJUN))
    return pending(client, NEHA)[0]


def test_rejecting_and_dropping_the_repair_takes_it_off_everything(client):
    card = _neha_card(client)
    assert card["new_work"] is True
    r = client.post(f"/manager/approvals/{card['id']}/decide", json={"approve": False, "instead": "skip"}, headers=as_(NEHA))
    assert r.status_code == 200, r.text
    job = next(j for j in client.get("/tech/jobs", headers=as_(RAVI)).json() if j["ro_id"] == SARAH)
    assert job["skipped"]["parts"] == ["water pump"] and job["skipped"]["by"] == "Neha Kapoor"
    assert not any(p["category"] == "water pump" for p in job["parts"])
    car = client.get("/me/car", headers=as_(SARAH)).json()
    assert car["extra_parts"] == [] and not any("Water pump" in l["label"] for l in car["bill"]["lines"])
    with SessionLocal() as db:
        assert db.query(Stock).filter(Stock.store_id == 2, Stock.part_no == "TOY-WP-2021").first().reserved == 0
    log = [e["action"] for e in client.get(f"/audit?ro_id={SARAH}").json()]
    assert "plan_rejected" in log and "repair_skipped" in log
    report_pump(client)  # reported again later: a fresh stall, the agent works on it as usual
    assert pending(client, ARJUN) or pending(client, NEHA)


def test_rejecting_and_getting_it_yourself_never_leaves_a_silent_stall(client):
    card = _neha_card(client)
    client.post(f"/manager/approvals/{card['id']}/decide", json={"approve": False, "instead": "self"}, headers=as_(NEHA))
    job = next(j for j in client.get("/tech/jobs", headers=as_(RAVI)).json() if j["ro_id"] == SARAH)
    pump = next(p for p in job["parts"] if p["category"] == "water pump")
    assert pump["state"] == "manager" and pump["follow_up"]["task"].startswith("Get the water pump")
    report_pump(client)  # the agent doesn't offer the rejected fix again
    assert pending(client, NEHA) == [] and pending(client, ARJUN) == []
    r = client.post("/tech/part-here", json={"ro_id": SARAH}, headers=as_(RAVI))
    assert r.status_code == 200 and "is here" in r.json()["message"]
    job = next(j for j in client.get("/tech/jobs", headers=as_(RAVI)).json() if j["ro_id"] == SARAH)
    assert job["stage"] == "clear"
    with SessionLocal() as db:
        assert db.query(Stall).filter(Stall.ro_id == SARAH).order_by(Stall.id.desc()).first().missing == []
    client.post("/tech/report", json={"ro_id": SARAH, "parts": ["engine oil"], "note": "Oil low too."}, headers=as_(RAVI))
    assert client.get("/schedule?store_id=1").status_code == 200
    assert client.post("/tech/part-here", json={"ro_id": SARAH}, headers=as_(RAVI)).status_code == 409


def test_a_booked_jobs_part_waits_for_another_day_and_no_source_cards_need_a_choice(client):
    client.post("/tech/report", json={"ro_id": NOAH, "parts": ["brake pads"], "note": "No pads."}, headers=as_(RAVI))
    with SessionLocal() as db:
        from models import ApprovalRequest as AR
        stall = db.query(Stall).filter(Stall.ro_id == NOAH).first()
        stall.status, stall.missing = "open", ["TOY-BP-2015"]  # still stuck: a manager has the decision
        req = AR(kind="plan", status="pending", store_id=1, ro_id=NOAH, stall_id=stall.id, part_no="TOY-BP-2015", picks=[], reasons=["x"])
        db.add(req)
        db.commit()
        rid = req.id
    # "Not today" on the booked job's own part: it isn't dropped, the car waits outside for the part
    r = client.post(f"/manager/approvals/{rid}/decide", json={"approve": False, "instead": "skip"}, headers=as_(NEHA))
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        from source.no_source import state

        assert state(NOAH, db)["choice"] == "not_today"
    _nowhere("TOY-WP-2021")
    report_pump(client)
    ns = next(x for x in pending(client, NEHA) if x["kind"] == "no_source")
    assert client.post(f"/manager/approvals/{ns['id']}/decide", json={"approve": True}, headers=as_(NEHA)).status_code == 409


def test_a_yes_or_not_now_is_for_that_repair_not_for_a_later_find(client):
    from trust.holds import agree, needs_customer

    with SessionLocal() as db:
        agree(SARAH, ["water pump"], db)  # she said yes to the pump earlier
        db.commit()
        ro = db.query(RepairOrder).filter(RepairOrder.id == SARAH).first()
        assert not needs_customer(ro, ["TOY-WP-2021"], db)
        assert needs_customer(ro, ["TOY-ALT-2021"], db)  # an alternator found later still needs her answer
    _sarah_asked(client)


def test_declining_one_repair_still_lets_her_answer_the_next(client):
    _sarah_asked(client)
    client.post("/me/decline-repair", headers=as_(SARAH))
    with SessionLocal() as db:
        from trust.deferred import declined
        assert declined(SARAH, db)["parts"] == ["water pump"]
    r = client.post("/tech/report", json={"ro_id": SARAH, "parts": ["alternator"], "note": "Not charging."}, headers=as_(RAVI))
    assert r.status_code == 200
    car = client.get("/me/car", headers=as_(SARAH)).json()
    assert car["awaiting_ok"] == ["alternator"]  # a new question, not hidden by the earlier "Not now"


def _alternator_found(client):
    r = client.post("/tech/report", json={"ro_id": SARAH, "parts": ["alternator"], "note": "Not charging."}, headers=as_(RAVI))
    assert r.status_code == 200, r.text
    return next(x for x in pending(client, NEHA) if x["kind"] == "new_work")


def test_new_work_on_our_shelf_still_waits_for_the_customers_yes(client):
    bill_before = client.get("/me/car", headers=as_(SARAH)).json()["bill"]["total"]
    card = _alternator_found(client)
    assert "hasn't agreed to the alternator" in card["reasons"][0]
    job = next(j for j in client.get("/tech/jobs", headers=as_(RAVI)).json() if j["ro_id"] == SARAH)
    alt = next(p for p in job["parts"] if p["category"] == "alternator")
    assert alt["state"] == "ask" and job["stage"] == "waiting_customer"
    plan = [j for j in client.get("/schedule?store_id=1").json()["jobs"] if j["ro_id"] == SARAH]
    assert any(j.get("tentative") for j in plan)  # planned, dashed until she answers
    car = client.get("/me/car", headers=as_(SARAH)).json()
    assert car["bill"]["total"] == bill_before and car["awaiting_ok"] == ["alternator"]

    out = client.post(f"/manager/approvals/{card['id']}/decide", json={"approve": True}, headers=as_(NEHA)).json()
    assert "alternator" in out["approval"]["draft_text"] and "on its way" not in out["approval"]["draft_text"]
    car = client.post("/me/approve-repair", headers=as_(SARAH)).json()
    assert car["awaiting_ok"] == [] and any("Alternator" in l["label"] for l in car["bill"]["lines"])
    plan = [j for j in client.get("/schedule?store_id=1").json()["jobs"] if j["ro_id"] == SARAH]
    assert not any(j.get("tentative") for j in plan)


def test_shelf_work_can_be_declined_by_her_or_not_offered_by_the_manager(client):
    _alternator_found(client)
    car = client.post("/me/decline-repair", headers=as_(SARAH)).json()
    assert car["awaiting_ok"] == [] and car["repair_declined"]["parts"] == ["alternator"]
    assert not any("alternator" in j["label"].lower() for j in client.get("/schedule?store_id=1").json()["jobs"] if j["ro_id"] == SARAH)


def test_the_manager_can_choose_not_to_offer_shelf_work(client):
    card = _alternator_found(client)
    client.post(f"/manager/approvals/{card['id']}/decide", json={"approve": False}, headers=as_(NEHA))
    job = next(j for j in client.get("/tech/jobs", headers=as_(RAVI)).json() if j["ro_id"] == SARAH)
    assert job["skipped"]["parts"] == ["alternator"] and not any(p["category"] == "alternator" for p in job["parts"])


def test_a_pick_from_an_outdated_card_asks_to_pick_again_and_keeps_the_card(client):
    card = _neha_card(client)
    stale = {"part_no": "TOY-WP-2021", "source_type": "supplier", "source_id": 99}
    r = client.post(f"/manager/approvals/{card['id']}/decide", json={"approve": True, "options": [stale]}, headers=as_(NEHA))
    assert r.status_code == 409 and "Pick again" in r.json()["detail"]
    assert [x["id"] for x in pending(client, NEHA)] == [card["id"]]


def test_a_repair_not_done_today_is_still_told_to_the_customer_with_the_risk(client):
    from trust.deferred import deferred_for

    card = _neha_card(client)
    r = client.post(f"/manager/approvals/{card['id']}/decide", json={"approve": False, "instead": "skip"}, headers=as_(NEHA)).json()
    text = r["draft"]["text"]
    assert "water pump" in text and "not fitting it today" in text and "overheat" in text and "remind you on" in text
    assert "Reply YES" not in text  # nothing for her to approve
    with SessionLocal() as db:
        vin = db.query(RepairOrder).filter(RepairOrder.id == SARAH).first().vin
        assert [d["category"] for d in deferred_for(vin, db)] == ["water pump"]
    car = client.get("/me/car", headers=as_(SARAH)).json()
    assert car["not_today"]["parts"] == ["water pump"] and car["not_today"]["remind_at"]
    assert "overheat" in car["not_today"]["warnings"][0]["text"]
    assert car["repair_declined"] is None  # she didn't say no: the manager decided


def test_dropping_the_repair_releases_the_sister_stores_last_unit_and_tells_its_manager(client):
    card = _neha_card(client)
    client.post(f"/manager/approvals/{card['id']}/decide", json={"approve": False, "instead": "skip"}, headers=as_(NEHA))
    arjun = client.get("/manager/inbox", headers=as_(ARJUN)).json()["decided"]
    unit = next(x for x in arjun if x["kind"] == "last_unit")
    assert unit["status"] == "released" and unit["decision_note"].startswith("No longer needed")
    log = client.get(f"/audit?ro_id={SARAH}").json()
    assert any(e["action"] == "last_unit_released" and "Arjun" in e["reason"] for e in log)
    for mgr in (NEHA, ARJUN):  # both stores see it in their activity
        assert any(e["action"] == "last_unit_released" for e in client.get("/manager/activity", headers=as_(mgr)).json())


def test_getting_the_part_yourself_also_releases_the_sister_stores_unit(client):
    card = _neha_card(client)
    client.post(f"/manager/approvals/{card['id']}/decide", json={"approve": False, "instead": "self"}, headers=as_(NEHA))
    unit = next(x for x in client.get("/manager/inbox", headers=as_(ARJUN)).json()["decided"] if x["kind"] == "last_unit")
    assert unit["status"] == "released"


def test_dropping_one_cars_repair_doesnt_move_other_cars_to_another_bay(client):
    def bays():
        return {j["job_id"]: (j["bay_id"], j["tech_id"]) for j in client.get("/schedule?store_id=1").json()["jobs"] if j["ro_id"] != SARAH}

    card = _neha_card(client)
    before = bays()
    client.post(f"/manager/approvals/{card['id']}/decide", json={"approve": False, "instead": "skip"}, headers=as_(NEHA))
    after = bays()
    assert {k: v for k, v in after.items() if k in before and before[k] != v} == {}


def test_other_cars_keep_their_booked_bay_even_if_nobody_opened_the_day_plan(client):
    card = _neha_card(client)
    client.post(f"/manager/approvals/{card['id']}/decide", json={"approve": False, "instead": "skip"}, headers=as_(NEHA))
    changes = client.get("/schedule?store_id=1").json()["changes"]
    assert not [c for c in changes if "(was Bay" in c and "Sarah" not in c]


def test_the_technician_sees_only_the_managers_notice_when_the_manager_drops_the_repair(client):
    card = _neha_card(client)
    client.post(f"/manager/approvals/{card['id']}/decide", json={"approve": False, "instead": "skip"}, headers=as_(NEHA))
    job = next(j for j in client.get("/tech/jobs", headers=as_(RAVI)).json() if j["ro_id"] == SARAH)
    assert job["skipped"]["by"] == "Neha Kapoor"
    assert job["deferred"] == []  # no "Sarah said not now": she never did


def test_the_log_says_what_the_customer_was_told_about_a_repair_not_done_today(client):
    from models import AuditLog

    card = _neha_card(client)
    text = client.post(f"/manager/approvals/{card['id']}/decide", json={"approve": False, "instead": "skip"},
                       headers=as_(NEHA)).json()["draft"]["text"]
    assert client.post("/messages", json={"ro_id": SARAH, "text": text, "drafted_by": "template"}).status_code == 200
    with SessionLocal() as db:
        line = db.query(AuditLog).filter(AuditLog.action == "customer_texted").order_by(AuditLog.id.desc()).first().reason
    assert line.startswith("Told Sarah the water pump won't be fitted today (saved as recommended work, reminder ")


def test_when_a_store_keeps_its_last_unit_the_log_says_which_source_the_plan_uses_now(client):
    report_pump(client)
    b = pending(client, ARJUN)[0]
    client.post(f"/manager/approvals/{b['id']}/decide", json={"approve": False}, headers=as_(ARJUN))
    card = pending(client, NEHA)[0]
    assert card["reasons"][0].startswith("Store B - Sister Store kept its last water pump, so the plan now uses Supplier A (₹")
    log = client.get(f"/audit?ro_id={SARAH}").json()
    assert [e["reason"] for e in log if e["action"] == "source_switched"] == [card["reasons"][0]]


def test_a_second_approval_for_the_same_part_replaces_the_first_and_bills_once(client):
    from models import Plan

    card = _neha_card(client)
    client.post(f"/manager/approvals/{card['id']}/decide", json={"approve": True}, headers=as_(NEHA))  # held for Sarah
    with SessionLocal() as db:
        first = db.query(Plan).filter(Plan.ro_id == SARAH, Plan.status == "approved").one()
        opts = (first.chosen_option or {})["options"]
        stall = db.query(Stall).filter(Stall.ro_id == SARAH).order_by(Stall.id.desc()).first()
        stall.status, stall.missing = "open", [opts[0]["part_no"]]  # reported again while the hold sits there
        second = Plan(ro_id=SARAH, options=first.options, status="proposed")
        db.add(second)
        db.commit()
        second_id = second.id
    pick = {k: opts[0][k] for k in ("part_no", "source_type", "source_id")}
    assert client.post(f"/plans/{second_id}/approve", json={"option": pick}).status_code == 200
    with SessionLocal() as db:
        approved = db.query(Plan).filter(Plan.ro_id == SARAH, Plan.status == "approved").all()
        assert [p.id for p in approved] == [second_id]
    lines = client.get("/me/car", headers=as_(SARAH)).json()["bill"]["lines"]
    assert sum(1 for l in lines if "water pump" in l["label"].lower()) <= 1


def test_a_damaged_part_reopens_the_stall_that_waited_for_it_not_a_later_one(client):
    from models import Plan

    card = _neha_card(client)
    client.post(f"/manager/approvals/{card['id']}/decide", json={"approve": True}, headers=as_(NEHA))
    client.post("/me/approve-repair", headers=as_(SARAH))  # the pump is sent
    with SessionLocal() as db:
        plan_id = db.query(Plan).filter(Plan.ro_id == SARAH, Plan.status == "approved").one().id
        pump_stall = db.query(Stall).filter(Stall.ro_id == SARAH, Stall.status == "sourced").one().id
    client.post("/tech/report", json={"ro_id": SARAH, "parts": ["brake pads"], "note": "Pads too."}, headers=as_(RAVI))
    r = client.post("/events", json={"type": "part_wrong", "plan_id": plan_id, "problem": "damaged"})
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        st = db.query(Stall).filter(Stall.id == pump_stall).one()
        assert st.status in ("open", "sourced") and "TOY-WP-2021" in (st.missing or [])
        assert not db.query(Stall).filter(Stall.ro_id == SARAH, Stall.status == "sourced", Stall.id != pump_stall).count()
    job = next(j for j in client.get("/tech/jobs", headers=as_(RAVI)).json() if j["ro_id"] == SARAH)
    pump = next(p for p in job["parts"] if p["category"] == "water pump")
    assert pump["state"] != "coming"  # nothing is on its way any more


def test_a_job_nobody_is_working_on_gets_the_agent_again(client):
    from models import Plan
    from trust.reminders import unattended

    report_pump(client)
    with SessionLocal() as db:
        assert db.query(ApprovalRequest).filter(ApprovalRequest.ro_id == SARAH, ApprovalRequest.status == "pending").count()
        db.query(ApprovalRequest).filter(ApprovalRequest.ro_id == SARAH).delete()
        db.query(Plan).filter(Plan.ro_id == SARAH).delete()
        db.commit()
        assert unattended(db) == []  # just reported: the agent's own first run may still be going
        db.query(Stall).filter(Stall.ro_id == SARAH).update({Stall.created_at: datetime.utcnow() - timedelta(minutes=5)})
        db.commit()
        assert unattended(db)
        assert db.query(ApprovalRequest).filter(ApprovalRequest.ro_id == SARAH, ApprovalRequest.status == "pending").count()
        assert unattended(db) == []  # someone is on it now: left alone


def test_a_store_is_asked_for_its_last_unit_once_even_if_the_agent_runs_twice(client):
    from workflow import pipeline

    report_pump(client)
    with SessionLocal() as db:
        stall = db.query(Stall).filter(Stall.ro_id == SARAH, Stall.status == "open").first()
        pipeline.run(stall.id, db)
        asks = db.query(ApprovalRequest).filter(ApprovalRequest.ro_id == SARAH, ApprovalRequest.kind == "last_unit").all()
    assert len(asks) == 1
    assert len(client.get("/manager/inbox", headers=as_(202)).json()["pending"]) == 1


def test_fifteen_minutes_without_an_answer_sends_one_reminder_with_the_link(client):
    _sarah_asked(client)
    assert client.post("/demo/advance", json={"minutes": 15}).json()["reminders"] == [f"nudged {SARAH}"]
    car = client.get("/me/car", headers=as_(SARAH)).json()
    with SessionLocal() as db:
        nudge = db.query(Message).filter(Message.ro_id == SARAH).order_by(Message.id.desc()).first()
    assert re.search(r"See details and approve: http://localhost:5173/#/c/[a-z2-9]{10}$", nudge.text) and "Reply YES" not in nudge.text
    log = [e for e in client.get(f"/audit?ro_id={SARAH}").json() if nudge.text in e["reason"]]
    assert [e["action"] for e in log] == ["customer_nudged"]
    assert car["extra_parts"][0]["state"] == "held"  # still waiting for her: the Approve button stays


def test_a_held_part_arrives_its_delivery_time_after_it_actually_ships(client):
    from models import Plan
    _sarah_asked(client)
    with SessionLocal() as db:
        c = db.query(Plan).filter(Plan.ro_id == SARAH, Plan.status == "approved").first().chosen_option["options"][0]
        first, eta = datetime.fromisoformat(c["arrives_at"]), c["eta_hours"]
    client.post("/demo/advance", json={"minutes": 30})
    client.post("/me/approve-repair", headers=as_(SARAH))  # shipped only now, 30 minutes later
    with SessionLocal() as db:
        c = db.query(Plan).filter(Plan.ro_id == SARAH, Plan.status == "approved").first().chosen_option["options"][0]
        assert abs((datetime.fromisoformat(c["arrives_at"]) - (clock.now() + timedelta(hours=eta))).total_seconds()) < 5
        assert datetime.fromisoformat(c["arrives_at"]) > first
    plan = client.get("/schedule?store_id=1").json()
    arr = next(j for j in plan["jobs"] if j["ro_id"] == SARAH and j.get("part_arrives_at"))["part_arrives_at"]
    assert datetime.fromisoformat(arr) > first  # the day plan uses the real arrival
    clock.set_offset(0)


def test_one_big_clock_jump_sends_the_reminder_but_not_the_call_task_with_it(client):
    _sarah_asked(client)
    assert client.post("/demo/advance", json={"minutes": 35}).json()["reminders"] == [f"nudged {SARAH}"]
    assert client.post("/demo/advance", json={"minutes": 10}).json()["reminders"] == []
    assert client.post("/demo/advance", json={"minutes": 5}).json()["reminders"] == [f"call task {SARAH}"]
    clock.set_offset(0)


def test_a_hold_that_runs_out_sends_one_text_not_two(client):
    _sarah_asked(client)
    for m in (15, 15, 15):
        client.post("/demo/advance", json={"minutes": m})
    with SessionLocal() as db:
        texts = [m.text for m in db.query(Message).filter(Message.ro_id == SARAH).order_by(Message.id).all()]
    assert any("we didn't hear back" in t for t in texts)
    assert not any("thanks for letting us know" in t for t in texts)
    clock.set_offset(0)


def test_a_customer_is_reached_only_through_their_private_link(client):
    assert client.get("/me/car", headers={"X-User-Id": str(SARAH)}).status_code == 401  # not by RO number
    assert client.get("/me/car", headers={"X-Customer-Token": "abcdefghjk"}).status_code == 401  # nor a made-up code
    mine = client.get("/me/car", headers=as_(SARAH)).json()
    theirs = client.get("/me/car", headers=as_(DAVID)).json()
    assert mine["ro_id"] == SARAH and theirs["ro_id"] == DAVID and as_(SARAH) != as_(DAVID)
    assert as_(SARAH) == as_(SARAH)  # the same link every time
    links = {c["id"]: c["link"] for c in client.get("/auth/users").json()["customer"]}
    assert links[SARAH] == as_(SARAH)["X-Customer-Token"] and str(SARAH) not in links[SARAH]


def test_a_technician_ticks_a_part_fitted_only_once_it_is_at_the_bay(client):
    report_pump(client)
    job = next(j for j in client.get("/tech/jobs", headers=as_(RAVI)).json() if j["ro_id"] == SARAH)
    pump = next(p for p in job["parts"] if p["category"] == "water pump")
    assert pump["fitted"] is False
    if pump["state"] not in ("on_shelf", "delivered"):
        r = client.post("/tech/fitted", json={"ro_id": SARAH, "part_no": pump["part_no"]}, headers=as_(RAVI))
        assert r.status_code == 409
    client.post("/tech/report", json={"ro_id": SARAH, "parts": ["brake pads"]}, headers=as_(RAVI))
    job = next(j for j in client.get("/tech/jobs", headers=as_(RAVI)).json() if j["ro_id"] == SARAH)
    shelf = next((p for p in job["parts"] if p["state"] == "on_shelf"), None)
    if shelf is None:
        pytest.skip("no part on the shelf for this job in the seed")
    r = client.post("/tech/fitted", json={"ro_id": SARAH, "part_no": shelf["part_no"]}, headers=as_(RAVI))
    assert r.status_code == 200
    assert next(p for p in r.json()["parts"] if p["part_no"] == shelf["part_no"])["fitted"] is True
    r = client.post("/tech/fitted", json={"ro_id": SARAH, "part_no": shelf["part_no"], "fitted": False}, headers=as_(RAVI))
    assert next(p for p in r.json()["parts"] if p["part_no"] == shelf["part_no"])["fitted"] is False
    assert client.post("/tech/fitted", json={"ro_id": SARAH, "part_no": "NOPE"}, headers=as_(RAVI)).status_code == 404
    assert client.post("/tech/fitted", json={"ro_id": SARAH, "part_no": shelf["part_no"]}, headers=as_(NEHA)).status_code == 403


def test_the_tablet_follows_the_live_plan_not_the_booking(client):
    from models import PlanNotice, Schedule

    client.get("/schedule?store_id=1")  # the day as booked is saved as the live plan
    with SessionLocal() as db:
        latest = db.query(Schedule).filter(Schedule.store_id == 1).order_by(Schedule.id.desc()).first()
        plan = dict(latest.schedule)
        plan["jobs"] = [{**j, "tech_id": 3, "tech": "Carlos"} if j["ro_id"] == NOAH else j for j in plan["jobs"]]
        db.add(Schedule(store_id=1, reason="test", schedule=plan))
        now = clock.now()
        db.add(PlanNotice(store_id=1, ro_id=SARAH, tech_id=1, old_bay="Bay 3", old_start=now - timedelta(hours=2),
                          new_bay="Bay 3", new_start=now - timedelta(hours=1), reason="test"))
        db.add(PlanNotice(store_id=1, ro_id=NOAH, tech_id=1, old_bay="Bay 1", old_start=now - timedelta(hours=2),
                          new_bay=None, new_start=None, other_tech="Carlos", reason="test"))
        db.commit()
    ravi = [j["ro_id"] for j in client.get("/tech/jobs", headers=as_(RAVI)).json()]
    carlos = client.get("/tech/jobs", headers=as_(RAVI + 2)).json()
    assert NOAH not in ravi and NOAH in [j["ro_id"] for j in carlos]
    noah = next(j for j in carlos if j["ro_id"] == NOAH)
    assert noah["plan"]["start"] and noah["plan"]["end"]
    kinds = [n["kind"] for n in client.get("/tech/notices", headers=as_(RAVI)).json()]
    assert kinds.count("removed") == 1 and "moved" not in kinds  # a move that's all in the past is no news


def test_a_booked_job_shows_its_own_parts_before_anything_is_reported(client):
    job = next(j for j in client.get("/tech/jobs", headers=as_(RAVI)).json() if j["ro_id"] == SARAH)
    own = {p["category"]: p for p in job["parts"] if p.get("booked")}
    assert {"brake pads", "brake rotors"} <= set(own)
    assert all(p["state"] in ("on_shelf", "not_in_stock") for p in own.values())
    shelf = next(p for p in own.values() if p["state"] == "on_shelf")
    r = client.post("/tech/fitted", json={"ro_id": SARAH, "part_no": shelf["part_no"]}, headers=as_(RAVI))
    assert r.status_code == 200 and next(p for p in r.json()["parts"] if p["part_no"] == shelf["part_no"])["fitted"]
    # the customer's tracker is only for extra repairs, not the booked job's parts
    with SessionLocal() as db:
        from workflow.views import car_status
        ro = db.query(RepairOrder).filter(RepairOrder.id == SARAH).first()
        assert car_status(ro, db)["extra_parts"] == []


def test_a_found_repair_given_to_someone_else_says_which_job_and_why(client):
    from models import Schedule
    from workflow import notices

    report_pump(client)
    client.get("/schedule?store_id=1")
    with SessionLocal() as db:
        latest = db.query(Schedule).filter(Schedule.store_id == 1).order_by(Schedule.id.desc()).first()
        plan = dict(latest.schedule)
        booked = next(j for j in plan["jobs"] if j["ro_id"] == SARAH and j["idx"] == 0)
        pump = {**booked, "idx": 1, "label": "Water pump", "tech_id": 3, "tech": "Carlos",
                "was": {"bay": booked["bay"], "start": booked["end"], "tech_id": 1}}
        plan["jobs"] = [j for j in plan["jobs"] if not (j["ro_id"] == SARAH and j["idx"] > 0)] + [pump]
        db.add(Schedule(store_id=1, reason="test", schedule=plan))
        db.flush()
        notices.record(1, plan, "customer approved", db, note="Sarah approved the water pump.", focus_ro=SARAH)
        db.commit()
    note = next(n for n in client.get("/tech/notices", headers=as_(RAVI)).json() if n["ro_id"] == SARAH and n["job_idx"] == 1)
    assert note["kind"] == "removed" and note["job"] == "water pump" and note["other_tech"] == "Carlos"
    assert note["reason"] == "Sarah approved the water pump."
    ravi = next(j for j in client.get("/tech/jobs", headers=as_(RAVI)).json() if j["ro_id"] == SARAH)
    carlos = next(j for j in client.get("/tech/jobs", headers=as_(RAVI + 2)).json() if j["ro_id"] == SARAH)
    assert "water pump" not in {p["category"] for p in ravi["parts"]}
    assert {p["category"] for p in carlos["parts"]} == {"water pump"}


def test_when_a_technician_finishes_the_next_piece_on_the_car_can_start(client, monkeypatch):
    monkeypatch.setattr(settings, "DEMO_MODE", False)  # a real shop's clock: Done can come before the planned end
    card = _alternator_found(client)
    client.post(f"/manager/approvals/{card['id']}/decide", json={"approve": True}, headers=as_(NEHA))
    client.post("/me/approve-repair", headers=as_(SARAH))
    plan = {j["idx"]: j for j in client.get("/schedule?store_id=1").json()["jobs"] if j["ro_id"] == SARAH}
    assert 1 in plan, "the alternator should be planned after the brake job"
    first, then = plan[0], plan[1]
    who = 100 + first["tech_id"]
    stranger = next(t for t in (1, 2, 3) if t not in (first["tech_id"], then["tech_id"]))
    assert client.post("/tech/done", json={"ro_id": SARAH}, headers=as_(100 + stranger)).status_code in (403, 404)
    r = client.post("/tech/done", json={"ro_id": SARAH}, headers=as_(who))
    assert r.status_code == 200, r.text
    mine = next(j for j in r.json() if j["ro_id"] == SARAH)["plan"]["jobs"][0]
    assert mine["done_at"]
    after = {j["idx"]: j for j in client.get("/schedule?store_id=1").json()["jobs"] if j["ro_id"] == SARAH}
    assert after[0]["end"] < first["end"] and after[1]["start"] < then["start"]  # the next piece moves up
    assert datetime.fromisoformat(after[1]["start"]) >= datetime.fromisoformat(after[0]["end"])
    if after[1]["tech_id"] != first["tech_id"]:
        told = [n for n in client.get("/tech/notices", headers=as_(100 + after[1]["tech_id"])).json() if n["ro_id"] == SARAH]
        assert told and told[0]["reason"].endswith("finished the brake job on Sarah's car.")


def test_the_last_piece_done_makes_the_car_ready_and_texts_the_customer(client):
    from models import Message

    job = next(j for j in client.get("/tech/jobs", headers=as_(RAVI)).json() if j["ro_id"] == SARAH)
    for p in job["parts"]:
        if p["state"] in ("on_shelf", "delivered"):
            client.post("/tech/fitted", json={"ro_id": SARAH, "part_no": p["part_no"]}, headers=as_(RAVI))
    r = client.post("/tech/done", json={"ro_id": SARAH}, headers=as_(RAVI))
    assert r.status_code == 200, r.text
    sarah = next(j for j in r.json() if j["ro_id"] == SARAH)  # still in Ravi's day, as finished
    assert all(x["done_at"] for x in sarah["plan"]["jobs"])
    with SessionLocal() as db:
        assert db.query(RepairOrder).filter(RepairOrder.id == SARAH).first().status == "completed"
        last = db.query(Message).filter(Message.ro_id == SARAH).order_by(Message.id.desc()).first()
        assert last.text.endswith("is ready. You can pick it up now.") and last.facts["kind"] == "ready"
    assert SARAH not in {j["ro_id"] for j in client.get("/schedule?store_id=1").json()["jobs"]}  # off the bay
    r = client.post("/tech/done", json={"ro_id": SARAH, "done": False}, headers=as_(RAVI))
    assert r.status_code == 200
    with SessionLocal() as db:
        assert db.query(RepairOrder).filter(RepairOrder.id == SARAH).first().status == "in_progress"


def test_a_booked_part_not_on_the_shelf_is_found_without_anyone_reporting_it(client):
    from workflow.booked import missing_booked, source_booked_parts

    with SessionLocal() as db:
        db.query(Stock).filter(Stock.store_id == 1, Stock.part_no == "TOY-BP-2021").update({"qty": 0})
        db.commit()
        ro = db.query(RepairOrder).filter(RepairOrder.id == SARAH).first()
        assert missing_booked(ro, db) == ["brake pads"]
        opened = source_booked_parts(db, run_now=True)
        assert opened
        assert missing_booked(ro, db) == []  # now being found: not opened twice
        assert source_booked_parts(db, run_now=True) == []
    job = next(j for j in client.get("/tech/jobs", headers=as_(RAVI)).json() if j["ro_id"] == SARAH)
    pads = next(p for p in job["parts"] if p["category"] == "brake pads")
    assert pads["state"] not in ("not_in_stock", "on_shelf")  # coming from a sister store or supplier, or waiting on a person


def test_finishing_early_lets_the_next_car_start_sooner_in_a_free_bay(client):
    from replan.service import replan

    with SessionLocal() as db:
        # Noah's booking without a set start time: his car is here, so it can start as soon as a bay frees up
        db.query(RepairOrder).filter(RepairOrder.id == 4525).first().starts_at = None
        db.commit()
        before = {j["ro_id"]: j for j in replan(1, "test", db)["jobs"] if j["idx"] == 0}
    sarah = before[SARAH]
    nxt = min((j for j in before.values() if j["tech_id"] == sarah["tech_id"] and j["start"] > sarah["start"]),
              key=lambda j: j["start"], default=None)
    if nxt is None:
        pytest.skip("no second job for this technician in the seed")
    with SessionLocal() as db:
        db.query(RepairOrder).filter(RepairOrder.id == SARAH).first().status = "in_progress"
        db.commit()
    r = client.post("/tech/done", json={"ro_id": SARAH}, headers=as_(100 + sarah["tech_id"]))
    assert r.status_code == 200, r.text
    after = {j["ro_id"]: j for j in client.get("/schedule?store_id=1").json()["jobs"] if j["idx"] == 0}
    start = datetime.fromisoformat(after[nxt["ro_id"]]["start"])
    assert start <= clock.now() + timedelta(minutes=15)  # starts straight away (in a free bay), not idle until a later slot


def test_pressing_done_twice_texts_the_customer_once(client):
    from models import Message

    job = next(j for j in client.get("/tech/jobs", headers=as_(RAVI)).json() if j["ro_id"] == SARAH)
    for p in job["parts"]:
        if p["state"] in ("on_shelf", "delivered"):
            client.post("/tech/fitted", json={"ro_id": SARAH, "part_no": p["part_no"]}, headers=as_(RAVI))
    assert client.post("/tech/done", json={"ro_id": SARAH}, headers=as_(RAVI)).status_code == 200
    assert client.post("/tech/done", json={"ro_id": SARAH}, headers=as_(RAVI)).status_code == 200
    with SessionLocal() as db:
        ready = [m for m in db.query(Message).filter(Message.ro_id == SARAH).all() if (m.facts or {}).get("kind") == "ready"]
    assert len(ready) == 1


def test_in_a_demo_a_sister_store_part_arrives_by_itself_when_its_van_is_due(client, monkeypatch):
    from replan import arrivals

    monkeypatch.setattr(settings, "DEMO_MODE", True)
    with SessionLocal() as db:
        db.query(Stock).filter(Stock.store_id == 1, Stock.part_no == "TOY-BP-2021").first().qty = 0
        sister = db.query(Stock).filter(Stock.store_id == 2, Stock.part_no == "TOY-BP-2021").first()
        if sister is None:
            db.add(Stock(store_id=2, part_no="TOY-BP-2021", qty=5, reserved=0))
        else:
            sister.qty = 5
        db.query(RepairOrder).filter(RepairOrder.id == SARAH).first().promised_at = at(17, 30)
        db.commit()
    client.post("/tech/report", json={"ro_id": SARAH, "parts": ["brake pads"], "note": "Pads worn to the metal."}, headers=as_(RAVI))
    pads = next(p for p in client.get("/tech/jobs", headers=as_(RAVI)).json()[0]["parts"] if p["category"] == "brake pads")
    assert pads["state"] == "coming" and pads["source"].startswith("Store B")
    due = datetime.fromisoformat(pads["arrives_at"])
    assert due >= at(10, 18) + timedelta(minutes=55)  # a real courier run (22.5 km), not a demo shortcut
    with SessionLocal() as db:
        assert arrivals.arrive_due(db) == []  # not due yet
    monkeypatch.setattr(replan_service, "_now", lambda: due + timedelta(minutes=1))
    with SessionLocal() as db:
        assert len(arrivals.arrive_due(db)) == 1
    pads = next(p for p in client.get("/tech/jobs", headers=as_(RAVI)).json()[0]["parts"] if p["category"] == "brake pads")
    assert pads["state"] == "delivered"


def test_a_part_order_is_named_and_a_job_under_way_is_not_announced_as_moved(client):
    with SessionLocal() as db:
        db.query(Stock).filter(Stock.store_id == 1, Stock.part_no == "TOY-BP-2021").first().qty = 0
        sister = db.query(Stock).filter(Stock.store_id == 2, Stock.part_no == "TOY-BP-2021").first()
        if sister is None:
            db.add(Stock(store_id=2, part_no="TOY-BP-2021", qty=5, reserved=0))
        else:
            sister.qty = 5
        db.query(RepairOrder).filter(RepairOrder.id == SARAH).first().promised_at = at(17, 30)
        db.commit()
    client.get("/schedule?store_id=1")
    client.post("/tech/report", json={"ro_id": SARAH, "parts": ["brake pads"], "note": "Pads worn to the metal."}, headers=as_(RAVI))
    plan = {j["ro_id"]: j for j in client.get("/schedule?store_id=1").json()["jobs"] if j["idx"] == 0}
    for tech in {j["tech_id"] for j in plan.values() if j["tech_id"]}:
        for n in client.get("/tech/notices", headers=as_(100 + tech)).json():
            assert "a part was ordered" not in n["reason"].lower(), n["reason"]
            j = plan.get(n["ro_id"])
            if j and j["state"] == "fixed" and n["kind"] == "moved" and n["old_bay"] == n["new_bay"]:
                assert datetime.fromisoformat(j["start"]) > clock.now(), "a job already under way isn't news"


def test_two_runs_at_once_ask_the_manager_only_once(client):
    from workflow import pipeline

    report_pump(client)
    b = pending(client, ARJUN)
    if b:
        client.post(f"/manager/approvals/{b[0]['id']}/decide", json={"approve": True}, headers=as_(ARJUN))
    cards = [x for x in pending(client, NEHA) if x["kind"] == "plan"]
    assert len(cards) == 1
    with SessionLocal() as db:
        req = db.query(ApprovalRequest).filter(ApprovalRequest.id == cards[0]["id"]).first()
        stall = db.query(Stall).filter(Stall.id == req.stall_id).first()
        ro = db.query(RepairOrder).filter(RepairOrder.id == SARAH).first()
        plan = db.query(Plan).filter(Plan.id == req.plan_id).first()
        out = pipeline._ask_manager(db, ro, stall, plan, [], ["again"], None)
        assert out["request"] == req.id
    assert len([x for x in pending(client, NEHA) if x["kind"] == "plan"]) == 1


def test_a_demo_reset_keeps_customer_links_and_tells_open_screens(client):
    with SessionLocal() as db:
        from workflow.links import token_for

        token = token_for(SARAH, db)
        db.commit()
    before = client.get("/system/status").json()["demo_epoch"]
    r = client.post("/demo/reset")
    assert r.status_code == 200
    after = client.get("/system/status").json()["demo_epoch"]
    assert after and after != before and r.json()["demo_epoch"] == after
    car = client.get("/me/car", headers={"X-Customer-Token": token})
    assert car.status_code == 200 and car.json()["ro_id"] == SARAH  # Sarah's open link still shows her car


def test_the_demo_stores_plans_are_proven_optimal(client):
    """The README's claim: at the demo store's size every plan the solver makes is proven optimal, not just the
    best found in time. (The day starts "as booked", before any re-plan.)"""
    assert client.get("/schedule", params={"store_id": 1}).json()["solver"]["status"] == "BOOKED"
    plans = []
    for ev in ({"type": "no_show", "ro_id": 4522},
               {"type": "walk_in", "vin": "4T1G11AK9MU512345", "job_type": "battery replacement", "duration_minutes": 45}):
        assert client.post("/events", json=ev).status_code == 200
        plans.append(client.get("/schedule", params={"store_id": 1}).json())
    assert [p["solver"]["status"] for p in plans] == ["OPTIMAL"] * 2
