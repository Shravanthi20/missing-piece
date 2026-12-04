"""Role-based flow: technician reports, managers decide what the agent may not, customers follow, chat and pay."""
import hashlib
import hmac
import os
import sys
from datetime import date, datetime, time, timedelta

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
    client.post("/me/approve-repair", headers=as_(SARAH))  # Sarah tapped Approve in the app
    report_pump(client)
    assert pending(client, NEHA) == [] and pending(client, ARJUN) == []
    with SessionLocal() as db:
        assert db.query(Stall).filter(Stall.ro_id == SARAH).order_by(Stall.id.desc()).first().status == "sourced"
        texts = db.query(Message).filter(Message.ro_id == SARAH).all()
        assert len(texts) == 1 and "we're bringing in the water pump" in texts[0].text and "on time" in texts[0].text
    log = [e for e in client.get("/manager/activity", headers=as_(NEHA)).json() if e["action"] == "auto_approved"]
    assert len(log) == 1 and log[0]["reason"].startswith("Auto-approved: Sarah agreed to the water pump in the app")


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
    assert len(log) == 1 and log[0]["reason"].startswith("Auto-approved: already-approved work, Sarah's car is ready on time")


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


# ---------- The customer's text in the customer's language ----------

SARAH_TEXT = ("Hi Sarah, while working on your car we found it also needs a new water pump. One is on its way, and your car "
              "will be ready at 2:15 PM instead of 1:00 PM. Sorry for the delay. Reply YES to go ahead with the water pump.")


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
    assert preview["lang"] == "ta" and preview["by"] == "AI" and "YES" in preview["sms"]
    client.post("/messages", json={"ro_id": SARAH, "text": SARAH_TEXT, "pickup_at": at(14, 15).isoformat()})
    assert calls == ["ta"]  # the preview's translation is the one sent
    note = next(n for n in client.get("/me/car?lang=ta", headers=as_(SARAH)).json()["notifications"] if n["kind"] == "text")
    assert note["text_local"].startswith("[ta] ") and "2:15 PM" in note["text_local"]
    assert "ஒப்புதல் அளி" in note["text_local"] and "YES" not in note["text_local"]  # in the app: tap Approve
    assert note["text"].endswith("Tap Approve below to go ahead with the water pump.") and note["asks"]
    with SessionLocal() as db:  # both kept on the message: the English the manager sent, the Tamil she got
        m = db.query(Message).filter(Message.ro_id == SARAH).one()
        assert m.text == SARAH_TEXT and m.lang == "ta" and "YES" in m.translations["ta"]["sms"]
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
    car = client.post("/me/approve-repair", headers=as_(SARAH)).json()
    assert car["repair_ok"]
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
    assert len(log) == 1 and log[0]["reason"].startswith("Auto-approved: already-approved work, Noah's car is ready on time")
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
        assert _still_on_time(noah.id, at(14), db)  # promised 3:30 PM, nothing texted yet
        db.add(Message(ro_id=noah.id, text="Your car will be ready at 1:30 PM.", sent_at=at(10)))
        db.flush()
        m = db.query(Message).filter(Message.ro_id == noah.id).one()
        record_told(noah.id, m.id, at(13, 30).isoformat(), db)
        assert not _still_on_time(noah.id, at(14), db)  # he was told 1:30 PM
        assert not _still_on_time(noah.id, at(16), db)  # past the promise


def test_an_earlier_pickup_is_texted_automatically_and_a_later_one_is_not(client):
    from replan.service import record_told, replan

    with SessionLocal() as db:
        pickup = datetime.fromisoformat(replan(1, "test", db)["pickups"][str(4525)])
        m = Message(ro_id=4525, text="Your car will be ready at a later time.", sent_at=at(10))
        db.add(m)
        db.flush()
        record_told(4525, m.id, (pickup + timedelta(minutes=45)).isoformat(), db)  # Noah was told 45 min later
        db.commit()
        replan(1, "a slot opened up", db)
        texts = db.query(Message).filter(Message.ro_id == 4525).order_by(Message.id).all()
        assert len(texts) == 2 and texts[-1].text.startswith("Hi Noah, good news about your")
        replan(1, "again", db)  # told the new time now: no second text
        assert db.query(Message).filter(Message.ro_id == 4525).count() == 2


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
    assert "arrived damaged. Ravi found it in the bay." in r.json()["message"]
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
    client.post("/messages", json={"ro_id": SARAH, "text": SARAH_TEXT, "pickup_at": at(14, 15).isoformat()})
    assert client.post("/demo/advance", json={"minutes": 10}).json()["reminders"] == []
    assert client.post("/demo/advance", json={"minutes": 6}).json()["reminders"] == [f"nudged {SARAH}"]
    with SessionLocal() as db:
        nudge = db.query(Message).filter(Message.ro_id == SARAH).order_by(Message.id.desc()).first()
        assert nudge.text.startswith("Hi Sarah, a quick reminder") and "water pump" in nudge.text
        from replan.service import told_pickup
        assert told_pickup(SARAH, db)["told"] == "2:15 PM"  # the reminder doesn't undo what she was told
    assert client.post("/demo/advance", json={"minutes": 15}).json()["reminders"] == [f"call task {SARAH}"]
    custs = client.get("/manager/customers", headers=as_(NEHA)).json()
    assert next(c for c in custs if c["ro_id"] == SARAH)["escalation"]
    client.post("/me/approve-repair", headers=as_(SARAH))  # she says yes: the call task closes
    with SessionLocal() as db:
        from models import Escalation
        assert db.query(Escalation).filter(Escalation.ro_id == SARAH, Escalation.status == "open").count() == 0
    assert client.post("/demo/advance", json={"minutes": 30}).json()["reminders"] == []
