import os
import sys
from datetime import date, datetime, time

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

os.environ["DATABASE_URL"] = "sqlite:///./test_spot.db"
os.environ["LLM_ENABLED"] = "false"

import fakeredis
import pytest
from fastapi.testclient import TestClient

import clock
import llm
import replan.service as replan_service
import source.explain as explain_mod
import source.router as source_router
import trust.customer_text as text_mod
from config import settings
from database import Base, SessionLocal, engine
from main import app
from models import AuditLog, Message, Plan, RepairOrder, Reservation, Schedule, Stall, Stock
from seed import seed_database
from trust import queue

TODAY = clock._real_now().date()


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
        # Two pumps at Store B, so these tests approve without its manager's consent for a last
        # unit (that rule is tested in test_roles.py)
        db.query(Stock).filter(Stock.store_id == 2, Stock.part_no == "TOY-WP-2021").update({"qty": 2})
        db.commit()
    yield
    queue.use_client(None)


def _note(client):
    return client.post(
        "/notes", json={"ro_id": 4521, "note": "Water pump leaking, needs replacing.", "flagged_at": "10:18 AM"}
    ).json()


def _snapshot(db):
    """Everything that Approve is allowed to change, and nothing else may."""
    return {
        "stock": sorted((s.store_id, s.part_no, s.qty, s.reserved) for s in db.query(Stock).all()),
        "reservations": db.query(Reservation).count(),
        "schedules": db.query(Schedule).count(),
        "messages": db.query(Message).count(),
        "bays": sorted((r.id, r.bay_id, r.tech_id) for r in db.query(RepairOrder).all()),
    }


def _actions(ro_id=4521):
    with SessionLocal() as db:
        return [a.action for a in db.query(AuditLog).order_by(AuditLog.id).all() if (a.input or {}).get("ro_id") == ro_id]


# ---------- The approval gate ----------


def test_nothing_changes_before_approve_and_everything_after_is_logged():
    with SessionLocal() as db:
        before = _snapshot(db)
    with TestClient(app) as client:
        stall = _note(client)
        plan_id = None
        for _ in range(3):  # the Found screen polls
            plan_id = client.get(f"/stalls/{stall['id']}/options").json()["plan_id"]
        with SessionLocal() as db:
            assert _snapshot(db) == before  # no order, no move, no text before Approve

        res = client.post(f"/plans/{plan_id}/approve", json={"manager_id": "Priyaa (manager)"}).json()
        assert res["status"] == "approved" and res["replanned"]
        # The text is drafted for the manager to read; approving never sends it
        assert res["draft_text"] and res["draft_text"].endswith("Tap the link to approve, or choose Not now.") and "2:15 PM" in res["draft_text"]
        with SessionLocal() as db:
            after = _snapshot(db)
            assert after["reservations"] == 1 and after["schedules"] == 1 and after["messages"] == 0
            approved = db.query(AuditLog).filter(AuditLog.action == "plan_approved").one()
            assert approved.actor == "Priyaa (manager)"
        # Until it is sent, the Moving screen warns that Sarah hasn't been told
        alert = next(a for a in client.get("/schedule").json()["alerts"] if a["ro_id"] == 4521)
        assert (alert["told"], alert["now"]) == (None, "2:15 PM")
        client.post("/messages", json={"ro_id": 4521, "text": res["draft_text"], "drafted_by": res["drafted_by"]})
        assert not [a for a in client.get("/schedule").json()["alerts"] if a["ro_id"] == 4521]
        with SessionLocal() as db:
            sent = db.query(AuditLog).filter(AuditLog.action == "customer_texted").one()
            assert sent.actor == "Service manager" and "read and sent by the manager" in sent.reason

    # The trail, in order: what the agent saw, what it suggested, what happened after the tap, then the text
    # (the pump is new work, so it is held at the sister store until Sarah approves it)
    assert _actions() == ["stall_flagged", "options_ranked", "plan_approved", "part_held", "bays_replanned", "customer_texted"]


def test_a_failure_mid_approval_rolls_everything_back_and_is_logged(monkeypatch):
    def broken(*a, **k):
        raise RuntimeError("scheduler unavailable")

    monkeypatch.setattr(source_router, "replan", broken)
    with TestClient(app) as client:
        stall = _note(client)
        plan_id = client.get(f"/stalls/{stall['id']}/options").json()["plan_id"]
        res = client.post(f"/plans/{plan_id}/approve", json={})
    assert res.status_code == 500 and "rolled back" in res.json()["detail"]
    with SessionLocal() as db:
        assert db.query(Reservation).count() == 0  # the reservation made in step 1 is undone
        assert db.query(Stock).filter(Stock.store_id == 2, Stock.part_no == "TOY-WP-2021").one().reserved == 0
        assert db.query(Plan).get(plan_id).status == "proposed"
        assert db.query(Stall).get(stall["id"]).status == "open"
        assert db.query(Message).count() == 0
    assert "approval_rolled_back" in _actions() and "plan_approved" not in _actions()


def test_with_the_ai_failing_you_still_get_a_ranked_replanned_answer_and_a_text(monkeypatch):
    settings.LLM_ENABLED = True
    monkeypatch.setattr(llm, "llm_provider", lambda: "openai")

    def down(prompt):
        raise TimeoutError("model down")

    monkeypatch.setattr(llm, "_openai_text", down)
    with TestClient(app) as client:
        stall = _note(client)
        body = client.get(f"/stalls/{stall['id']}/options").json()
        assert [o["total"] for o in body["options"]][:2] == [8375.0, 18250.0]
        assert body["parts"][0]["explanation_by"] == "template"
        res = client.post(f"/plans/{body['plan_id']}/approve", json={}).json()
    assert res["replanned"] and res["pickup_at"] == at(14, 15).isoformat()
    assert res["draft_text"].startswith("Hi Sarah")


# ---------- Customer text ----------


def test_customer_text_keeps_the_real_times_or_falls_back(monkeypatch):
    pickup, promised = at(15, 30), at(13, 0)
    good = "Hi Sarah, your RAV4 also needs a new water pump. It's on its way; ready 3:30 PM instead of 1:00 PM. Sorry! Tap the link to approve, or choose Not now."
    monkeypatch.setattr(text_mod, "call_llm", lambda prompt: good)
    assert text_mod.draft_text("Sarah", "2021 Toyota RAV4", "water pump", pickup, promised) == (good, "AI")
    for bad in (
        good.replace("3:30 PM", "3:00 PM"),  # a changed time
        good.replace("Tap the link to approve, or choose Not now.", ""),  # no consent ask
        None,  # AI off or failing
    ):
        monkeypatch.setattr(text_mod, "call_llm", lambda prompt, b=bad: b)
        text, by = text_mod.draft_text("Sarah", "2021 Toyota RAV4", "water pump", pickup, promised)
        assert by == "template" and "3:30 PM instead of 1:00 PM" in text and text.endswith("or choose Not now.") and "YES" not in text


def test_draft_endpoint_uses_the_live_plan():
    with TestClient(app) as client:
        stall = _note(client)
        plan_id = client.get(f"/stalls/{stall['id']}/options").json()["plan_id"]
        client.post(f"/plans/{plan_id}/approve", json={})
        draft = client.get("/messages/draft", params={"ro_id": 4521}).json()
        assert draft["pickup_at"] == at(14, 15).isoformat() and "2:15 PM" in draft["text"]
        assert client.get("/messages/draft", params={"ro_id": 4530}).status_code == 409  # tomorrow: no pickup today


# ---------- Event queue (Redis Streams, via fakeredis) ----------


def test_events_go_to_one_stream_per_store_and_the_worker_replans_once_per_batch():
    r = fakeredis.FakeRedis()
    queue.use_client(r)
    with TestClient(app) as client:
        stall = _note(client)
        plan_id = client.get(f"/stalls/{stall['id']}/options").json()["plan_id"]
        client.post(f"/plans/{plan_id}/approve", json={})  # makes a live plan
        client.post("/notes", json={"ro_id": 4524, "note": "Front pads squealing"})  # Store A
        client.post("/notes", json={"ro_id": 4534, "note": "Alternator not charging"})  # Store B
        assert r.xlen(queue.stream(1)) == 2 and r.xlen(queue.stream(2)) == 1

        with SessionLocal() as db:
            plans_before = db.query(Schedule).filter(Schedule.store_id == 1).count()
        seen = []
        handled = queue.process_batch(r, 1, lambda sid, evs: (seen.append((sid, [e["kind"] for e in evs])), queue.replan_handler(sid, evs)))
        assert handled == 2 and seen == [(1, ["note_added", "note_added"])]
        with SessionLocal() as db:
            # Sarah's note led to the approval, so the live plan already covers it: one re-plan, for Emma's note
            assert db.query(Schedule).filter(Schedule.store_id == 1).count() == plans_before + 1
            last = db.query(AuditLog).order_by(AuditLog.id.desc()).first()
            assert last.reason.startswith("Re-planned after Emma's note")
        assert r.xpending(queue.stream(1), queue.GROUP)["pending"] == 0  # acknowledged
        assert queue.process_batch(r, 1, lambda *a: None, block_ms=1) == 0  # nothing left
        status = client.get("/queue/status").json()
        assert status["connected"] and {s["stream"] for s in status["streams"]} == {queue.stream(1), queue.stream(2)}


def test_without_redis_the_app_works_and_nothing_is_queued():
    queue.use_client(None)
    assert queue.publish(1, "note_added", ro_id=1) is False
    with TestClient(app) as client:
        assert _note(client)["status"] == "open"
        assert client.get("/queue/status").json()["connected"] is False


# ---------- Stocking tips and the audit log endpoint ----------


def test_stocking_tips_from_the_last_30_days():
    with TestClient(app) as client:
        tips = client.get("/insights/stocking", params={"store_id": 1}).json()
    assert tips[0]["tip"] == "Keep 2 more water pumps for the Toyota RAV4 at Store A" and tips[0]["stalls"] == 4
    assert [t["part_no"] for t in tips] == ["TOY-WP-2021", "HON-ALT-2020", "FRD-BR-2020", "SUB-ALT-2021"]
    assert tips[1]["tip"] == "Keep 2 more alternators for the Honda CR-V at Store A"
    assert tips[2]["tip"] == "Keep 1 more brake rotor for the Ford F-150 at Store A"


def test_stocking_tips_show_their_basis_count_today_and_can_be_ordered():
    with TestClient(app) as client:
        tip = client.get("/insights/stocking", params={"store_id": 1}).json()[0]
        assert (tip["history"], tip["today"]) == (4, 0) and tip["since"] < clock._real_now().date().isoformat()
        assert tip["formula"] == "4 stalls in 30 days, halved and rounded up = keep 2 more" and tip["ordered"] is None
        _note(client)  # today's water-pump stall counts too: the tips aren't fixed
        tip = client.get("/insights/stocking", params={"store_id": 1}).json()[0]
        assert (tip["stalls"], tip["today"], tip["keep_more"]) == (5, 1, 3)
        # Store B has only its last pump, so the pumps come from the cheapest supplier
        out = client.post("/insights/restock", json={"store_id": 1, "part_no": "TOY-WP-2021", "qty": 3, "by": "Neha Kapoor"}).json()
        assert out["how"] == "order" and out["qty"] == 3
        # Store B has 3 alternators: it can send 2 and keep 1
        out = client.post("/insights/restock", json={"store_id": 1, "part_no": "HON-ALT-2020", "qty": 2}).json()
        assert (out["how"], out["source"]) == ("transfer", "Store B")
        assert client.post("/insights/restock", json={"store_id": 1, "part_no": "HON-ALT-2020", "qty": 3}).json()["how"] == "order"
        tips = {t["part_no"]: t for t in client.get("/insights/stocking", params={"store_id": 1}).json()}
        assert tips["TOY-WP-2021"]["ordered"]["qty"] == 3
        log = [e for e in client.get("/audit").json() if e["action"] == "restock_requested"]
        assert len(log) == 3 and "keeps 1" in log[1]["reason"]


def test_audit_endpoint_filters_by_repair_order():
    with TestClient(app) as client:
        _note(client)
        client.post("/notes", json={"ro_id": 4526, "note": "Front pads squealing"})
        mine = client.get("/audit", params={"ro_id": 4521}).json()
        assert [a["action"] for a in mine] == ["stall_flagged"] and mine[0]["actor"] == "Missing Piece"
        assert "No water pump on the shelf" in mine[0]["reason"]
        everything = client.get("/audit").json()
        assert {a["ro_id"] for a in everything} >= {4521, 4526}


# ---------- The scenario test ----------


def test_scenario_run_is_repeatable_and_returns_a_table():
    with TestClient(app) as client:
        a = client.post("/scenarios/run", params={"n": 6, "seed": 3}).json()
        b = client.post("/scenarios/run", params={"n": 6, "seed": 3}).json()
    for key in ("usual", "missing_piece"):
        sa = {k: v for k, v in a[key].items() if "seconds" not in k}
        sb = {k: v for k, v in b[key].items() if "seconds" not in k}
        assert sa == sb
    assert a["table_markdown"].startswith("| Measure (6 stalls, seed 3)")
    assert a["missing_piece"]["idle_hours"] <= a["usual"]["idle_hours"]
    assert a["notes"]["of"] == 20 and a["notes"]["ai"] is None and 0 < a["notes"]["keyword"] < 20



# ---------- A second stuck job must not silently drop a customer who was already told a time ----------


def _approve(client, ro_id, note):
    """Approve the top fix, then send the drafted text as the manager would (Send on the sheet)."""
    stall = client.post("/notes", json={"ro_id": ro_id, "note": note, "flagged_at": "10:18 AM"}).json()
    plan_id = client.get(f"/stalls/{stall['id']}/options").json()["plan_id"]
    res = client.post(f"/plans/{plan_id}/approve", json={}).json()
    if res.get("draft_text"):
        client.post("/messages", json={"ro_id": ro_id, "text": res["draft_text"], "drafted_by": res["drafted_by"]})
    res["message_text"] = res.get("draft_text")
    return res


def test_split_jobs_let_both_customers_keep_a_time_today():
    with TestClient(app) as client:
        sarah = _approve(client, 4521, "Water pump leaking, needs replacing.")
        assert "2:15 PM" in sarah["message_text"]
        # Olivia's brake job also needs an alternator. Only Ravi does alternators: he does it
        # after Sarah's pump, while Carlos does Olivia's brakes. Both get a real time today.
        olivia = _approve(client, 4526, "Alternator not charging, 12.1V at idle")
        assert olivia["changes"][0].startswith("Olivia's")  # the summary is about the car just approved
        plan = client.get("/schedule").json()
    assert plan["pickups"]["4521"] == at(14, 15).isoformat()  # Sarah keeps her 2:15 PM
    assert plan["pickups"]["4526"] == at(15, 45).isoformat() and "3:45 PM" in olivia["message_text"]
    alt = next(j for j in plan["jobs"] if j["job_id"] == "4526-1")
    assert alt["tech"] == "Ravi" and alt["start"] >= next(j for j in plan["jobs"] if j["job_id"] == "4521-1")["end"]
    assert plan["unscheduled"] == [] and plan["alerts"] == []


def test_someone_told_a_time_that_changed_is_flagged():
    with TestClient(app) as client:
        res = _approve(client, 4521, "Water pump leaking, needs replacing.")
        client.post("/events", json={"type": "part_late", "plan_id": res["plan_id"], "delay_hours": 2})
        plan = client.get("/schedule").json()
        assert plan["alerts"] == [{"ro_id": 4521, "customer": "Sarah", "told": "2:15 PM", "now": "3:30 PM"}]
        draft = client.get("/messages/draft", params={"ro_id": 4521}).json()
        client.post("/messages", json={"ro_id": 4521, "text": draft["text"]})
        assert client.get("/schedule").json()["alerts"] == []  # texting her clears the warning


# ---------- A car that doesn't fit today: the manager chooses before anyone is texted ----------


def _approve_late_in_the_day(client, monkeypatch, hour):
    """Ravi's note at `hour`: the pump from the sister store can't be fitted before his shift ends."""
    monkeypatch.setattr(source_router, "_now", lambda: at(hour, 0))
    monkeypatch.setattr(replan_service, "_now", lambda: at(hour, 0))
    return _approve(client, 4521, "Water pump leaking, needs replacing.")


def test_not_today_holds_the_text_and_overtime_gives_a_real_time(monkeypatch):
    with TestClient(app) as client:
        res = _approve_late_in_the_day(client, monkeypatch, 15)
        assert res["status"] == "approved" and res["decision_needed"] is True and res["message_text"] is None
        assert "doesn't fit today" in res["held_reason"]
        with SessionLocal() as db:
            assert db.query(Message).count() == 0  # nobody was texted
        assert "customer_text_held" in _actions()
        plan = client.get("/schedule").json()
        alert = next(a for a in plan["alerts"] if a["ro_id"] == 4521)
        assert alert["choices"] == ["overtime", "tomorrow"] and alert["job"] == "water pump job"
        assert client.get("/messages/draft", params={"ro_id": 4521}).status_code == 409

        out = client.post("/repair-orders/4521/not-today", json={"choice": "overtime"})
        assert out.status_code == 200, out.text
        body = out.json()
        pickup = datetime.fromisoformat(body["pickup_at"])
        assert pickup.date() == TODAY and pickup.time() > time(17, 0)  # past Ravi's 5 PM, within 2 hours
        text = body["draft_text"]
        assert pickup.strftime("%I:%M %p").lstrip("0") in text and "Tap the link to approve" in text
        assert "Ravi" not in text and "shift" not in text and "overtime" not in text  # no internal reasons
        pump = next(j for j in body["schedule"]["jobs"] if j["job_id"] == "4521-1")
        assert pump["overtime"]
        with SessionLocal() as db:
            assert db.query(Message).count() == 0  # the manager reads it first
        assert [a["told"] for a in body["schedule"]["alerts"] if a["ro_id"] == 4521] == [None]
        client.post("/messages", json={"ro_id": 4521, "text": text, "drafted_by": body["drafted_by"]})
        assert not [a for a in client.get("/schedule").json()["alerts"] if a["ro_id"] == 4521]
        assert {"not_today_choice", "customer_texted"} <= set(_actions())


def test_not_today_booked_for_tomorrow_texts_tomorrows_time(monkeypatch):
    with TestClient(app) as client:
        _approve_late_in_the_day(client, monkeypatch, 17)
        # Even 2 hours of overtime can't fit 105 minutes after the part arrives: overtime is refused
        refused = client.post("/repair-orders/4521/not-today", json={"choice": "overtime"})
        assert refused.status_code == 409 and "tomorrow" in refused.json()["detail"]
        body = client.post("/repair-orders/4521/not-today", json={"choice": "tomorrow"}).json()
        ready = datetime.fromisoformat(body["pickup_at"])
        assert ready.date() == date.fromordinal(TODAY.toordinal() + 1)
        text = body["draft_text"]
        client.post("/messages", json={"ro_id": 4521, "text": text, "drafted_by": body["drafted_by"]})
        assert f"ready tomorrow at {ready.strftime('%I:%M %p').lstrip('0')}" in text and "Tap the link to approve" in text
        assert "Ravi" not in text and "day is full" not in text
        plan = client.get("/schedule").json()
        assert [t["ro_id"] for t in plan["tomorrow"]] == [4521]
        assert 4521 not in {u["ro_id"] for u in plan["unscheduled"]}
        assert 4521 not in {a["ro_id"] for a in plan["alerts"]}  # what she was told matches the plan
        assert client.post("/repair-orders/4521/not-today", json={"choice": "tomorrow"}).status_code == 409


def test_night_check_names_the_day_in_words():
    with TestClient(app) as client:
        client.post("/checks/night", json={})
        row = client.get("/audit").json()[0]
    tomorrow = date.fromordinal(TODAY.toordinal() + 1)
    assert f"{tomorrow.strftime('%a')} {tomorrow.day} {tomorrow.strftime('%b')}" in row["reason"]
    assert tomorrow.isoformat() not in row["reason"]


def test_demo_reset_clears_the_event_streams():
    r = fakeredis.FakeRedis()
    queue.use_client(r)
    try:
        queue.publish(1, "note_added", ro_id=4521)
        assert r.xlen(queue.stream(1)) == 1
        with TestClient(app) as client:
            assert client.post("/demo/reset").json()["streams_cleared"] == 1
        assert not r.exists(queue.stream(1))
    finally:
        queue.use_client(None)


# ---------- Knock-on effects are shown before the tap, logged, and later texts are short updates ----------


def _grace_then_sarah_stall(client):
    _approve(client, 4541, "Front strut done but the alternator is not charging, 12.1V")  # Grace told 2:45 PM
    stall = client.post("/notes", json={"ro_id": 4521, "note": "Water pump leaking, needs replacing.", "flagged_at": "10:18 AM"}).json()
    return client.get(f"/stalls/{stall['id']}/options").json()["plan_id"]


def test_preview_names_who_else_moves_and_changes_nothing():
    with TestClient(app) as client:
        plan_id = _grace_then_sarah_stall(client)
        with SessionLocal() as db:
            before = _snapshot(db)
        preview = client.post(f"/plans/{plan_id}/preview", json={}).json()
        with SessionLocal() as db:
            assert _snapshot(db) == before  # nothing reserved, moved or saved
        assert preview["pickup_at"] == at(14, 15).isoformat() and preview["not_today"] is False
        assert preview["lines"] == ["This also moves Grace's pickup from 2:45 PM to 3:45 PM."]
        approved = client.post(f"/plans/{plan_id}/approve", json={}).json()
        assert approved["knock_on"] == preview["lines"]  # what the manager saw is what happened
        row = next(r for r in client.get("/audit", params={"ro_id": 4521}).json() if r["action"] == "plan_approved")
        assert "This also moves Grace's pickup from 2:45 PM to 3:45 PM." in row["reason"]
        assert row["input"]["knock_on"][0]["customer"] == "Grace"


def test_a_second_text_is_a_short_update_not_a_repeat():
    with TestClient(app) as client:
        plan_id = _grace_then_sarah_stall(client)
        client.post(f"/plans/{plan_id}/approve", json={})
        alert = next(a for a in client.get("/schedule").json()["alerts"] if a["ro_id"] == 4541)
        assert (alert["told"], alert["now"]) == ("2:45 PM", "3:45 PM")
        text = client.get("/messages/draft", params={"ro_id": 4541}).json()["text"]
        assert text == "Hi Grace, an update on your 2021 Subaru Outback: it will now be ready at 3:45 PM, not 2:45 PM. Sorry for the extra wait."
        client.post("/messages", json={"ro_id": 4541, "text": text})
        assert not [a for a in client.get("/schedule").json()["alerts"] if a["ro_id"] == 4541]  # the update clears it


def test_what_changed_lists_only_the_car_that_changed_and_says_why_it_waits():
    with TestClient(app) as client:
        _approve(client, 4521, "Water pump leaking, needs replacing.")
        grace = _approve(client, 4541, "Front strut done but the alternator is not charging, 12.1V")
    assert grace["changes"][0].startswith("Grace's suspension repair carries on now in Bay 4 with Omar")
    assert "with Ravi, the only technician who does alternators" in grace["changes"][0]
    assert not any(c.startswith("Sarah's") for c in grace["changes"])  # approving Grace didn't change Sarah's plan


def test_a_text_in_any_wording_counts_as_telling_the_customer():
    with TestClient(app) as client:
        stall = client.post("/notes", json={"ro_id": 4521, "note": "Water pump leaking, needs replacing.", "flagged_at": "10:18 AM"}).json()
        plan_id = client.get(f"/stalls/{stall['id']}/options").json()["plan_id"]
        res = client.post(f"/plans/{plan_id}/approve", json={}).json()
        # An AI might not say "ready at": the time sent with the text is what counts
        client.post("/messages", json={"ro_id": 4521, "pickup_at": res["pickup_at"],
                                       "text": "Hi Sarah, the new water pump will delay your pickup until 2:15 PM instead of 1:00 PM. Reply YES to go ahead."})
        assert not [a for a in client.get("/schedule").json()["alerts"] if a["ro_id"] == 4521]
        # Without the time attached, the wording is read: the new time, not the "instead of" one
        client.post("/messages", json={"ro_id": 4521, "text": "Originally 1:00 PM, your car will now be done by 2:15 PM. Reply YES."})
        assert not [a for a in client.get("/schedule").json()["alerts"] if a["ro_id"] == 4521]


def test_one_note_gives_exactly_one_replan_entry():
    r = fakeredis.FakeRedis()
    queue.use_client(r)
    with TestClient(app) as client:
        stall = _note(client)
        plan_id = client.get(f"/stalls/{stall['id']}/options").json()["plan_id"]
        client.post(f"/plans/{plan_id}/approve", json={})  # makes a live plan
        queue.process_batch(r, 1, queue.replan_handler, block_ms=1)  # Sarah's note: already in the plan
        client.post("/notes", json={"ro_id": 4524, "note": "Front pads squealing"})
        for _ in range(3):  # the worker keeps reading: the note must not come back
            queue.process_batch(r, 1, queue.replan_handler, block_ms=1)
        with SessionLocal() as db:
            entries = db.query(AuditLog).filter(AuditLog.reason.like("Re-planned after%note%")).all()
        assert [e.reason.split(":")[0] for e in entries] == ["Re-planned after Emma's note"]
