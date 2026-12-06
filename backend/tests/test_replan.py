import os
import random
import sys
from datetime import datetime, time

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
from models import Stock, RepairOrder, Technician
from replan.scheduler import Job, Tech, eligible, solve
from seed import seed_database

TODAY = clock._real_now().date()


def at(h, m=0):
    return datetime.combine(TODAY, time(h, m))


@pytest.fixture(autouse=True)
def reset_db(monkeypatch):
    import clock

    monkeypatch.setattr(clock, "_real_now", lambda: datetime.combine(TODAY, time(10, 15)))
    settings.LLM_ENABLED = False
    settings.DEMO_CLOCK = "10:15"  # the story's day: Sarah promised 1:00 PM, Ravi flags the pump at 10:18
    monkeypatch.setattr(source_router, "_now", lambda: at(10, 18))
    monkeypatch.setattr(replan_service, "_now", lambda: at(10, 18))
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_database(db, reset=False)
        # Two pumps at Store B, so these tests approve without its manager's consent for a last
        # unit (that rule is tested in test_roles.py)
        db.query(Stock).filter(Stock.store_id == 2, Stock.part_no == "TOY-WP-2021").update({"qty": 2})
        db.commit()
    yield


def _approve_hero(client):
    stall = client.post(
        "/notes", json={"ro_id": 4521, "note": "Water pump leaking, needs replacing.", "flagged_at": "10:18 AM"}
    ).json()
    plan_id = client.get(f"/stalls/{stall['id']}/options").json()["plan_id"]
    return client.post(f"/plans/{plan_id}/approve", json={}).json()


def _check_rules(schedule, db):
    """No technician outside their skills, no bay or technician double-booked, inside shifts."""
    techs = {t.id: t for t in db.query(Technician).all()}
    jobs = [j for j in schedule["jobs"] if j["start"]]
    for j in jobs:  # each job (the booked one, or a repair found during it) needs its own skill
        assert j["skill"] in techs[j["tech_id"]].skills, j
    for j in jobs:  # a car is in one place at a time: its found repair starts after the booked job
        if j.get("after"):
            first = next((x for x in jobs if x["job_id"] == j["after"]), None)
            assert first is None or first["end"] <= j["start"], (first, j)
    for j in jobs:  # inside the technician's shift
        start_s, end_s = replan_service.shift_window(techs[j["tech_id"]], datetime.fromisoformat(j["start"]))
        assert start_s <= datetime.fromisoformat(j["start"]) and datetime.fromisoformat(j["end"]) <= end_s, (j, start_s, end_s)
    for key in ("bay_id", "tech_id"):
        by = {}
        for j in jobs:
            by.setdefault(j[key], []).append((j["start"], j["end"]))
        for spans in by.values():
            spans.sort()
            for (s1, e1), (s2, e2) in zip(spans, spans[1:]):
                assert e1 <= s2, (key, spans)


# ---------- The demo: approve the sister store ----------


def test_approval_keeps_the_brakes_going_and_the_pump_waits_sarah_ready_at_2_15():
    with TestClient(app) as client:
        res = _approve_hero(client)
        assert res["replanned"] is True and res["decision_needed"] is False
        assert res["pickup_at"] == at(14, 15).isoformat()

        plan = client.get("/schedule", params={"store_id": 1}).json()
        jobs = {j["job_id"]: j for j in plan["jobs"]}
        brakes, pump = jobs["4521-0"], jobs["4521-1"]
        # The booked brake job carries on now, where it is, with Ravi: its own parts are on the shelf
        assert (brakes["bay"], brakes["tech"], brakes["start"], brakes["end"], brakes["state"]) == (
            "Bay 3", "Ravi", at(10, 15).isoformat(), at(12, 15).isoformat(), "fixed"
        )
        # The water pump found during it is its own job: after the part arrives AND after the brakes
        assert (pump["label"], pump["state"], pump["after"]) == ("Water pump", "part_coming", "4521-0")
        assert (pump["bay"], pump["tech"], pump["start"], pump["end"]) == ("Bay 3", "Ravi", at(12, 15).isoformat(), at(14, 0).isoformat())
        assert pump["start"] >= pump["part_arrives_at"] and pump["last"] and not brakes["last"]
        assert brakes["pickup_at"] == pump["pickup_at"] == at(14, 15).isoformat()
        assert pump["ro_label"] == "Brake job + water pump"

        assert plan["changes"][0].startswith("Sarah's brake job carries on now in Bay 3 with Ravi, until 12:15 PM; the water pump job starts at 12:15 PM")
        assert "Ready 2:15 PM (promised 1:00 PM)" in plan["changes"][0]
        # Grace's suspension repair, under way since 10:00, stays pinned in Bay 4
        grace = jobs["4541-0"]
        assert (grace["bay"], grace["tech"], grace["state"], grace["start"], grace["end"]) == (
            "Bay 4", "Omar", "fixed", at(10, 0).isoformat(), at(13, 0).isoformat()
        )
        # ...and no bay is left free: at 10:45 all four are working
        at_1045 = at(10, 45).isoformat()
        assert {j["bay"] for j in plan["jobs"] if j["start"] <= at_1045 < j["end"]} == {"Bay 1", "Bay 2", "Bay 3", "Bay 4"}

        bay3 = client.get("/bays/3/schedule").json()
        assert [j["job_id"] for j in bay3["jobs"]] == ["4521-0", "4521-1"]
        with SessionLocal() as db:
            _check_rules(plan, db)

        # The approved plan carries the schedule, and the Found screen sees the new pickup time
        stall_id = client.get("/sourcing").json()[0]["stall"]["id"]
        assert client.get(f"/stalls/{stall_id}/options").json()["pickup_at"] == at(14, 15).isoformat()


def test_jobs_under_way_stay_pinned_through_every_replan():
    with TestClient(app) as client:
        _approve_hero(client)
        for ev in ({"type": "no_show", "ro_id": 4522}, {"type": "walk_in", "vin": "4T1G11AK9MU512345", "job_type": "oil change", "duration_minutes": 60}):
            plan = client.post("/events", json=ev).json()["schedule"]
            jobs = {j["job_id"]: j for j in plan["jobs"]}
            assert (jobs["4541-0"]["bay"], jobs["4541-0"]["start"]) == ("Bay 4", at(10, 0).isoformat())  # Grace
            assert (jobs["4521-0"]["bay"], jobs["4521-0"]["start"]) == ("Bay 3", at(10, 15).isoformat())  # Sarah's brakes
            assert (jobs["4523-0"]["bay"], jobs["4523-0"]["state"]) == ("Bay 2", "fixed")  # Liam's battery


def test_a_note_on_a_booking_that_has_not_started_does_not_pin_it():
    with TestClient(app) as client:
        stall = client.post("/notes", json={"ro_id": 4526, "note": "Alternator not charging, 12.1V at idle", "flagged_at": "10:18 AM"}).json()
        plan_id = client.get(f"/stalls/{stall['id']}/options").json()["plan_id"]
        client.post(f"/plans/{plan_id}/approve", json={})
        plan = client.get("/schedule").json()
    olivia = next(j for j in plan["jobs"] if j["job_id"] == "4526-0")
    assert olivia["state"] == "planned" and olivia["start"] >= at(10, 30).isoformat()
    with SessionLocal() as db:
        _check_rules(plan, db)


def test_before_any_replan_the_day_is_shown_as_booked():
    with TestClient(app) as client:
        plan = client.get("/schedule").json()
    assert plan["reason"] == "booked" and plan["changes"] == []
    sarah = next(j for j in plan["jobs"] if j["ro_id"] == 4521)
    assert sarah["bay"] == "Bay 3" and sarah["end"] == at(13, 0).isoformat()


def test_a_stuck_job_without_an_approved_part_waits_and_is_not_planned():
    with TestClient(app) as client:
        client.post("/notes", json={"ro_id": 4521, "note": "Water pump leaking", "flagged_at": "10:18 AM"})
        res = client.post("/events", json={"type": "no_show", "ro_id": 4524}).json()
    sched = res["schedule"]
    # The brakes carry on (their parts are on the shelf); only the water pump waits for the approval
    assert {j["job_id"] for j in sched["jobs"] if j["ro_id"] == 4521} == {"4521-0"}
    assert [(w["job_id"], w["label"]) for w in sched["waiting"]] == [("4521-1", "Water pump")]
    assert "4521" not in sched["pickups"]  # no pickup time until the pump has one


# ---------- Events ----------


def test_no_show_frees_the_slot_and_waiting_work_moves_up():
    with TestClient(app) as client:
        _approve_hero(client)
        before = {j["job_id"]: j for j in client.get("/schedule").json()["jobs"]}
        res = client.post("/events", json={"type": "no_show", "ro_id": 4522}).json()
    after = {j["job_id"]: j for j in res["schedule"]["jobs"]}
    assert "4522-0" not in after
    assert "didn't show up" in res["schedule"]["changes"][0]
    # Nobody starts later than before, and the total waiting time does not grow
    assert sum(datetime.fromisoformat(j["start"]).timestamp() for k, j in after.items()) <= sum(
        datetime.fromisoformat(before[k]["start"]).timestamp() for k in after
    )
    with SessionLocal() as db:
        assert db.query(RepairOrder).filter(RepairOrder.id == 4522).one().status == "no_show"
        _check_rules(res["schedule"], db)


def test_a_started_job_cannot_be_a_no_show():
    with TestClient(app) as client:
        res = client.post("/events", json={"type": "no_show", "ro_id": 4523})  # Liam's battery is in progress
    assert res.status_code == 409


def test_walk_in_is_slotted_into_free_time_with_a_skilled_technician():
    with TestClient(app) as client:
        _approve_hero(client)
        res = client.post(
            "/events",
            json={"type": "walk_in", "vin": "4T1G11AK9MU512345", "job_type": "battery replacement", "duration_minutes": 45, "customer_name": "Zoe"},
        ).json()
    walk = next(j for j in res["schedule"]["jobs"] if j["customer"] == "Zoe")
    assert walk["tech"] in ("Maya", "Carlos")  # the Store A technicians who do batteries
    assert datetime.fromisoformat(walk["start"]) >= at(10, 30)
    with SessionLocal() as db:
        _check_rules(res["schedule"], db)


def test_walk_in_validation():
    with TestClient(app) as client:
        assert client.post("/events", json={"type": "walk_in", "vin": "4T1G11AK9MU512345", "job_type": "teleport", "duration_minutes": 30}).status_code == 422
        assert client.post("/events", json={"type": "walk_in", "job_type": "oil change"}).status_code == 422


def test_late_part_adds_the_delay_to_the_current_arrival():
    with TestClient(app) as client:
        res = _approve_hero(client)
        was = client.get("/sourcing").json()[0]["arrives_at"]
        assert was.startswith(at(11, 18).isoformat()[:16])
        late = client.post("/events", json={"type": "part_late", "plan_id": res["plan_id"], "delay_hours": 2}).json()
        # 2 hours late = 11:18 AM + 2 h = 1:18 PM (not 2 hours from now)
        assert late["message"] == "The part for Sarah's car is 2 hours late: now arriving 1:18 PM (was 11:18 AM)."
        jobs = {j["job_id"]: j for j in late["schedule"]["jobs"]}
        assert jobs["4521-0"]["start"] == at(10, 15).isoformat()  # the brakes are not affected
        assert jobs["4521-1"]["start"] == at(13, 30).isoformat() and jobs["4521-1"]["pickup_at"] == at(15, 30).isoformat()
        assert late["schedule"]["changes"][0] == late["message"]
        assert late["schedule"]["changes"][1].startswith("Sarah's")  # the summary is about the car the event was about
        assert client.get("/sourcing").json()[0]["arrives_at"].startswith(at(13, 18).isoformat()[:16])


def test_a_part_too_late_for_today_is_reported_not_squeezed_in():
    with TestClient(app) as client:
        plan_id = _approve_hero(client)["plan_id"]
        # 4:18 PM + 105 min runs past 5 PM, when Ravi (the only water pump technician) finishes
        late = client.post("/events", json={"type": "part_late", "plan_id": plan_id, "delay_hours": 5}).json()
        sched = client.get("/schedule").json()
    assert {j["job_id"] for j in sched["jobs"] if j["ro_id"] == 4521} == {"4521-0"}  # brakes still done today
    assert "4521" not in sched["pickups"]
    entry = sched["unscheduled"][0]
    assert (entry["ro_id"], entry["job_name"], entry["reason"]) == (4521, "water pump job", "the part arrives too late to finish before Ravi's day ends")
    alert = next(a for a in sched["alerts"] if a["ro_id"] == 4521)
    assert alert["now"] == "not today" and alert["choices"] == ["overtime", "tomorrow"]
    assert late["schedule"]["changes"][1] == "Sarah's water pump job doesn't fit today: the part arrives too late to finish before Ravi's day ends."


def test_late_part_needs_an_approved_plan():
    with TestClient(app) as client:
        assert client.post("/events", json={"type": "part_late", "plan_id": 999, "new_eta_hours": 1}).status_code == 404


def test_jobs_started_under_the_last_plan_stay_put(monkeypatch):
    with TestClient(app) as client:
        _approve_hero(client)
        first = {j["job_id"]: j for j in client.get("/schedule").json()["jobs"]}
        monkeypatch.setattr(replan_service, "_now", lambda: at(10, 45))  # the 10:30 jobs are under way
        res = client.post("/events", json={"type": "no_show", "ro_id": 4526}).json()
    after = {j["job_id"]: j for j in res["schedule"]["jobs"]}
    started = [k for k, j in first.items() if j["start"] == at(10, 30).isoformat()]
    assert started
    for k in started:
        j = first[k]
        assert (after[k]["bay_id"], after[k]["tech_id"], after[k]["start"]) == (j["bay_id"], j["tech_id"], j["start"])


# ---------- The scheduler on its own: 20 random days ----------

SKILLS = ["brake job", "oil change", "battery replacement", "water pump replacement", "alternator replacement"]


@pytest.mark.parametrize("seed", range(20))
def test_random_days_never_break_skills_bays_or_shifts(seed):
    rnd = random.Random(seed)
    techs = [
        Tech(i, set(rnd.sample(SKILLS, rnd.randint(1, 3))), rnd.randint(0, 8), rnd.randint(28, 40)) for i in range(1, rnd.randint(2, 5))
    ]
    bays = list(range(1, rnd.randint(2, 5)))
    jobs = [
        Job(
            key=k,
            duration=rnd.randint(2, 10),
            earliest=rnd.randint(0, 20),
            skills={rnd.choice(SKILLS)},
            promised=rnd.randint(10, 40),
            booked_bay=rnd.choice(bays),
            booked_tech=rnd.choice(techs).id,
        )
        for k in range(rnd.randint(4, 12))
    ]
    res = solve(jobs, bays, techs, horizon=40, crew_bonus=[(bays[0], techs[0].id)], time_limit=5)
    by_id = {t.id: t for t in techs}
    for j in jobs:
        p = res.placements.get(j.key)
        if p is None:
            assert j.key in res.unscheduled
            continue
        t = by_id[p.tech]
        assert j.skills <= t.skills  # never outside their skills
        assert t.shift_start <= p.start and p.end <= t.shift_end  # inside the shift
        assert p.start >= j.earliest and p.end - p.start == j.duration
        if not eligible(j, techs):
            pytest.fail("a job with no skilled technician was placed")
    for key in ("bay", "tech"):
        spans = {}
        for p in res.placements.values():
            spans.setdefault(getattr(p, key), []).append((p.start, p.end))
        for s in spans.values():
            s.sort()
            assert all(e1 <= s2 for (_, e1), (s2, _) in zip(s, s[1:]))  # never two at once



# ---------- The shop clock ----------


def test_off_hours_demo_runs_on_a_normal_working_day(monkeypatch):
    import clock

    settings.DEMO_CLOCK = ""
    monkeypatch.setattr(clock, "_real_now", lambda: datetime.combine(TODAY, time(23, 52)))
    assert clock.start_day() == at(10, 15)
    assert clock.now().time() >= time(10, 15) and clock.now().time() < time(10, 20)
    assert clock.start_day(real_now=datetime.combine(TODAY, time(6, 30))) == at(10, 15)
    # In the afternoon too: the day is laid out around 10:15, so it never runs past closing
    assert clock.start_day(real_now=datetime.combine(TODAY, time(14, 7))) == at(10, 15)
    settings.DEMO_CLOCK = "09:30"
    assert clock.start_day(real_now=datetime.combine(TODAY, time(14, 7))) == at(9, 30)


def test_technicians_work_their_normal_shifts_in_an_off_hours_demo():
    settings.DEMO_CLOCK = ""
    import clock

    with SessionLocal() as db:
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        orig = clock._real_now
        clock._real_now = lambda: datetime.combine(TODAY, time(23, 52))
        try:
            seed_database(db, reset=False)
        finally:
            clock._real_now = orig
        ravi = db.query(Technician).filter(Technician.name == "Ravi").one()
        assert (ravi.shift_start, ravi.shift_end) == ("08:00", "17:00")


# ---------- Texts, walk-in labels, home bays ----------


def test_sending_a_text_logs_it_with_the_shop_time():
    with TestClient(app) as client:
        res = client.post("/messages", json={"ro_id": 4521, "text": "Hi Sarah, your car will be ready at 3:30 PM. Reply YES to go ahead."})
        assert res.status_code == 200
        sent = res.json()
        assert sent["customer_name"] == "Sarah" and sent["sent_at"].startswith(TODAY.isoformat())
        listed = client.get("/messages", params={"ro_id": 4521}).json()
        assert [m["id"] for m in listed] == [sent["id"]]
        assert client.post("/messages", json={"ro_id": 9999, "text": "hi"}).status_code == 404
        assert client.post("/messages", json={"ro_id": 4521, "text": "   "}).status_code == 422


def test_walk_ins_get_a_short_label_and_reset_clears_them():
    with TestClient(app) as client:
        res = client.post(
            "/events", json={"type": "walk_in", "vin": "4T1G11AK9MU512345", "job_type": "oil change", "duration_minutes": 60}
        ).json()
        assert any(j["customer"] == "Walk-in · Camry" for j in res["schedule"]["jobs"])
        assert res["message"].startswith("Walk-in: the walk-in Camry's oil change")
        client.post("/demo/reset")
        names = {r["customer_name"] for r in client.get("/repair-orders", params={"store_id": 1}).json()}
        assert not any(n.startswith("Walk-in") for n in names)


def test_technicians_stay_in_their_own_bay_when_it_costs_nothing():
    techs = [Tech(1, {"brake job"}, 0, 40, home_bay=2), Tech(2, {"oil change"}, 0, 40, home_bay=1)]
    jobs = [Job(key=1, duration=4, earliest=0, skills={"brake job"}, promised=20)]
    res = solve(jobs, [1, 2, 3, 4], techs, horizon=40)
    assert res.placements[1].tech == 1 and res.placements[1].bay == 2


def test_moves_into_is_only_said_for_a_real_bay_move():
    with TestClient(app) as client:
        plan_id = _approve_hero(client)["plan_id"]
        late = client.post("/events", json={"type": "part_late", "plan_id": plan_id, "new_eta_hours": 1}).json()
    for c in late["schedule"]["changes"]:
        if "moves into" in c:
            who = c.split("'s ")[0]
            assert any(j["moved_bay"] for j in late["schedule"]["jobs"] if j["customer"] == who), c


# ---------- The scheduler: a found repair goes after the booked job, overtime only when approved ----------


def test_a_job_that_must_go_after_another_starts_after_it_ends():
    techs = [Tech(1, {"brake job", "water pump replacement"}, 0, 40), Tech(2, {"water pump replacement"}, 0, 40)]
    jobs = [
        Job(key=10, duration=8, earliest=0, skills={"brake job"}, promised=20, fixed=(1, 1, 0)),
        Job(key=11, duration=4, earliest=2, skills={"water pump replacement"}, promised=20, after=10),
    ]
    res = solve(jobs, [1, 2], techs, horizon=40)
    assert res.placements[11].start >= res.placements[10].end == 8  # tech 2 is free at 2, but the car isn't


def test_overtime_lets_a_job_run_past_the_shift_only_when_approved():
    techs = [Tech(1, {"water pump replacement"}, 0, 20)]
    base = dict(key=1, duration=8, earliest=16, skills={"water pump replacement"}, promised=20)
    assert 1 in solve([Job(**base)], [1], techs, horizon=40).unscheduled
    placed = solve([Job(**base, overtime=8)], [1], techs, horizon=40).placements[1]
    assert (placed.start, placed.end) == (16, 24)


def test_a_job_in_progress_keeps_its_bay_and_technician_when_another_car_no_shows():
    client = TestClient(app)
    with SessionLocal() as db:
        before = {r.id: (r.bay_id, r.tech_id) for r in db.query(RepairOrder).filter(RepairOrder.status == "in_progress").all()}
    client.get("/schedule?store_id=1")
    client.post("/events", json={"type": "no_show", "ro_id": 4522})
    jobs = {j["ro_id"]: (j["bay_id"], j["tech_id"]) for j in client.get("/schedule?store_id=1").json()["jobs"] if j.get("idx", 0) == 0}
    assert {ro: jobs[ro] for ro in before if ro in jobs} == {ro: v for ro, v in before.items() if ro in jobs}
