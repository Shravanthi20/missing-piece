"""
The independent plan check (replan/validate.py).

Real plans (the demo seed, the re-plan scenarios, random days) pass with no violations; a
hand-made bad plan for every kind of broken rule is caught; and every live plan carries the result.
"""
import os
import random
import sys
import time as time_mod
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
from models import AuditLog, Stock
from replan import CODES, check, check_result
from replan.scheduler import Job, Placement, Result, Tech, solve
from seed import seed_database

TODAY = clock._real_now().date()


def at(h, m=0):
    return datetime.combine(TODAY, time(h, m))


@pytest.fixture(autouse=True)
def reset_db(monkeypatch):
    monkeypatch.setattr(clock, "_real_now", lambda: datetime.combine(TODAY, time(10, 15)))
    settings.LLM_ENABLED = False
    settings.DEMO_CLOCK = "10:15"
    monkeypatch.setattr(source_router, "_now", lambda: at(10, 18))
    monkeypatch.setattr(replan_service, "_now", lambda: at(10, 18))
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_database(db, reset=False)
        db.query(Stock).filter(Stock.store_id == 2, Stock.part_no == "TOY-WP-2021").update({"qty": 2})
        db.commit()
    yield


@pytest.fixture
def checks(monkeypatch):
    """Every check the live service runs, recorded: (number of jobs, violations, ms)."""
    seen = []
    real = replan_service.check_result

    def spy(jobs, bays, techs, horizon, result):
        t0 = time_mod.perf_counter()
        out = real(jobs, bays, techs, horizon, result)
        seen.append((len(jobs), out, (time_mod.perf_counter() - t0) * 1000))
        return out

    monkeypatch.setattr(replan_service, "check_result", spy)
    return seen


def _approve_hero(client):
    stall = client.post("/notes", json={"ro_id": 4521, "note": "Water pump leaking, needs replacing.", "flagged_at": "10:18 AM"}).json()
    plan_id = client.get(f"/stalls/{stall['id']}/options").json()["plan_id"]
    return client.post(f"/plans/{plan_id}/approve", json={}).json()


def _assert_clean(schedule):
    assert schedule["checked"] is True and schedule["violations"] == [], schedule["violations"]
    assert schedule["solver"]["check_ms"] >= 0


# ---------- Real plans pass ----------


def test_the_demo_seed_plans_for_every_store_pass(checks):
    with SessionLocal() as db:
        for store_id in (1, 2, 3):
            _assert_clean(replan_service.build(store_id, db, "check"))
    assert len(checks) == 3 and all(not v for _, v, _ in checks)


def test_every_live_plan_in_the_replan_scenarios_passes(checks, monkeypatch):
    with TestClient(app) as client:
        res = _approve_hero(client)
        _assert_clean(client.get("/schedule", params={"store_id": 1}).json())
        for ev in (
            {"type": "no_show", "ro_id": 4522},
            {"type": "walk_in", "vin": "4T1G11AK9MU512345", "job_type": "battery replacement", "duration_minutes": 45, "customer_name": "Zoe"},
            {"type": "walk_in", "vin": "4T1G11AK9MU512345", "job_type": "oil change", "duration_minutes": 60},
            {"type": "part_late", "plan_id": res["plan_id"], "delay_hours": 2},
            {"type": "part_late", "plan_id": res["plan_id"], "delay_hours": 5},  # too late for today
        ):
            out = client.post("/events", json=ev)
            assert out.status_code == 200, out.text
            _assert_clean(out.json()["schedule"])
        # The manager approves overtime for the car that no longer fits
        out = client.post("/repair-orders/4521/not-today", json={"choice": "overtime"})
        assert out.status_code in (200, 409), out.text  # 409: even overtime doesn't fit (still re-planned and checked)
        _assert_clean(client.get("/schedule", params={"store_id": 1}).json())
        # Later in the day: the 10:30 jobs are under way and stay pinned
        monkeypatch.setattr(replan_service, "_now", lambda: at(10, 45))
        out = client.post("/events", json={"type": "no_show", "ro_id": 4526})
        _assert_clean(out.json()["schedule"])
    assert len(checks) >= 8
    assert all(not v for _, v, _ in checks), [v for _, v, _ in checks if v]
    assert max(ms for _, _, ms in checks) < 50  # the check is tiny next to the solve
    with SessionLocal() as db:
        assert db.query(AuditLog).filter(AuditLog.action == "plan_check_failed").count() == 0


def test_a_booked_day_is_not_a_solver_plan_and_is_not_checked():
    with TestClient(app) as client:
        plan = client.get("/schedule").json()
    assert plan["reason"] == "booked" and plan["checked"] is False and plan["violations"] == []


SKILLS = ["brake job", "oil change", "battery replacement", "water pump replacement", "alternator replacement"]


@pytest.mark.parametrize("seed", range(20))
def test_random_days_pass(seed):
    rnd = random.Random(seed)
    techs = [Tech(i, set(rnd.sample(SKILLS, rnd.randint(1, 3))), rnd.randint(0, 8), rnd.randint(28, 40)) for i in range(1, rnd.randint(2, 5))]
    bays = list(range(1, rnd.randint(2, 5)))
    jobs = [
        Job(key=k, duration=rnd.randint(2, 10), earliest=rnd.randint(0, 20), skills={rnd.choice(SKILLS)},
            promised=rnd.randint(10, 40), booked_bay=rnd.choice(bays), booked_tech=rnd.choice(techs).id,
            overtime=rnd.choice([0, 0, 4]), exclude_techs={rnd.choice(techs).id} if rnd.random() < 0.2 else set())
        for k in range(rnd.randint(4, 12))
    ]
    jobs.append(Job(key=99, duration=3, earliest=0, skills=set(), fixed=(bays[0], techs[0].id, 0)))
    jobs.append(Job(key=100, duration=2, earliest=0, skills=set(jobs[0].skills), after=jobs[0].key))
    res = solve(jobs, bays, techs, horizon=40, time_limit=5)
    assert check_result(jobs, bays, techs, 40, res) == []


# ---------- Bad plans are caught ----------

TECHS = [Tech(1, {"brake job"}, 0, 20), Tech(2, {"oil change"}, 4, 30)]
BAYS = [1, 2]


def _codes(jobs, placements, unscheduled=(), horizon=40):
    return sorted(v.code for v in check(jobs, BAYS, TECHS, horizon, placements, unscheduled))


def brake(key=1, **kw):
    return Job(key=key, duration=4, earliest=kw.pop("earliest", 0), skills={"brake job"}, **kw)


def test_a_sound_plan_has_no_violations():
    jobs = [brake(1), brake(2), Job(key=3, duration=2, earliest=4, skills={"oil change"})]
    placements = {1: Placement(1, 1, 0, 4), 2: Placement(2, 1, 4, 8), 3: Placement(1, 2, 4, 6)}
    assert _codes(jobs, placements) == []
    assert _codes(jobs, {1: placements[1], 2: placements[2]}, unscheduled={3: "doesn't fit"}) == []


def test_bay_double_booked():
    jobs = [brake(1), Job(key=2, duration=2, earliest=4, skills={"oil change"})]
    vs = check(jobs, BAYS, TECHS, 40, {1: Placement(1, 1, 3, 7), 2: Placement(1, 2, 5, 7)})
    assert [v.code for v in vs] == ["bay_overlap"] and (vs[0].job, vs[0].other) == (1, 2)
    assert "Bay 1 has job 1" in vs[0].message


def test_technician_double_booked():
    assert _codes([brake(1), brake(2)], {1: Placement(1, 1, 0, 4), 2: Placement(2, 1, 2, 6)}) == ["tech_overlap"]


def test_back_to_back_is_not_an_overlap():
    assert _codes([brake(1), brake(2)], {1: Placement(1, 1, 0, 4), 2: Placement(1, 1, 4, 8)}) == []


def test_technician_lacks_a_skill():
    vs = check([brake(1)], BAYS, TECHS, 40, {1: Placement(1, 2, 4, 8)})
    assert [v.code for v in vs] == ["missing_skill"] and "brake job" in vs[0].message


def test_job_given_back_to_who_handed_it_over():
    assert _codes([brake(1, exclude_techs={1})], {1: Placement(1, 1, 0, 4)}) == ["excluded_tech"]


def test_job_outside_the_shift():
    assert _codes([brake(1)], {1: Placement(1, 1, 18, 22)}) == ["outside_shift"]  # shift ends at 20
    assert _codes([Job(key=3, duration=2, earliest=0, skills={"oil change"})], {3: Placement(1, 2, 2, 4)}) == ["outside_shift"]  # starts at 4
    assert _codes([brake(1, overtime=2)], {1: Placement(1, 1, 18, 22)}) == []  # approved overtime


def test_job_outside_the_day():
    assert _codes([Job(key=3, duration=2, earliest=0, skills={"oil change"})], {3: Placement(1, 2, 28, 30)}, horizon=29) == ["outside_day"]


def test_job_before_its_earliest_slot_or_part():
    vs = check([brake(1, earliest=6)], BAYS, TECHS, 40, {1: Placement(1, 1, 4, 8)})
    assert [v.code for v in vs] == ["too_early"] and "slot 6" in vs[0].message


def test_pinned_job_moved_or_dropped():
    pinned = brake(1, fixed=(2, 1, 0))
    assert _codes([pinned], {1: Placement(1, 1, 0, 4)}) == ["pinned_moved"]  # other bay
    assert _codes([pinned], {1: Placement(2, 1, 1, 5)}) == ["pinned_moved"]  # later
    assert _codes([pinned], {}, unscheduled={1: "?"}) == ["pinned_moved"]  # dropped
    assert _codes([pinned], {1: Placement(2, 1, 0, 4)}) == []
    # Its bay isn't in this store: reported unscheduled, which is right
    assert _codes([brake(1, fixed=(9, 1, 0))], {}, unscheduled={1: "not in this store"}) == []


def test_job_missing_or_reported_twice_or_unknown():
    assert _codes([brake(1), brake(2)], {1: Placement(1, 1, 0, 4)}) == ["missing"]
    assert _codes([brake(1)], {1: Placement(1, 1, 0, 4)}, unscheduled={1: "x"}) == ["both"]
    assert _codes([brake(1)], {1: Placement(1, 1, 0, 4), 7: Placement(2, 1, 8, 12)}) == ["unknown_job"]


def test_wrong_duration():
    vs = check([brake(1)], BAYS, TECHS, 40, {1: Placement(1, 1, 0, 3)})
    assert [v.code for v in vs] == ["wrong_duration"] and "needs 4" in vs[0].message


def test_unknown_bay_or_technician():
    assert _codes([brake(1)], {1: Placement(5, 1, 0, 4)}) == ["unknown_bay"]
    assert _codes([brake(1)], {1: Placement(1, 9, 0, 4)}) == ["unknown_tech"]


def test_found_repair_before_the_booked_job_ends():
    first, found = brake(1), brake(2, after=1)
    assert _codes([first, found], {1: Placement(1, 1, 0, 4), 2: Placement(2, 1, 4, 8)}) == []
    assert _codes([first, found], {1: Placement(1, 1, 0, 4), 2: Placement(2, 1, 3, 7)}) == ["out_of_order", "tech_overlap"]
    assert _codes([first, found], {2: Placement(2, 1, 4, 8)}, unscheduled={1: "x"}) == ["out_of_order"]


def test_every_code_is_documented_and_dicts_from_json_work():
    assert len(CODES) == len(set(CODES)) == 15
    placements = {1: {"bay": 1, "tech": 1, "start": 0, "end": 4}}
    assert check([brake(1)], BAYS, TECHS, 40, placements) == []
    assert check([brake(1)], BAYS, TECHS, 40, {1: {"bay": 1, "tech": 2, "start": 0, "end": 4}})[0].as_dict()["code"] == "missing_skill"


def test_a_broken_plan_is_logged_and_audited_but_not_changed(monkeypatch, caplog):
    """If the solver ever returned a broken plan, the live plan says so and the decision log has it."""
    real_solve = replan_service.solve

    def broken(jobs, bays, techs, horizon, **kw):
        res = real_solve(jobs, bays, techs, horizon, **kw)
        key, p = next((k, p) for k, p in res.placements.items() if not next(j for j in jobs if j.key == k).fixed)
        res.placements[key] = Placement(p.bay, p.tech, p.start, p.end + 1)  # one slot too long
        return res

    monkeypatch.setattr(replan_service, "solve", broken)
    with SessionLocal() as db:
        with caplog.at_level("ERROR", logger="replan.service"):
            schedule = replan_service.replan(1, "test", db)
        assert schedule["checked"] is True
        assert "wrong_duration" in [v["code"] for v in schedule["violations"]]
        assert "Plan check for store 1" in caplog.text
        row = db.query(AuditLog).filter(AuditLog.action == "plan_check_failed").one()
        assert row.input["store_id"] == 1 and "wrong_duration" in [v["code"] for v in row.input["violations"]]
        assert schedule["jobs"]  # the plan itself still went out
