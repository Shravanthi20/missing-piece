"""A technician hands one job or all of them over, with a reason; the day is re-planned and the manager sees why."""
from test_roles import RAVI, NEHA, SARAH, as_, client, reset_db  # noqa: F401  (fixtures)

from database import SessionLocal
from models import JobHandover, RepairOrder, Technician

RAVI_TECH = 1


def jobs(client, user=RAVI):
    return client.get("/tech/jobs", headers=as_(user)).json()


def test_handing_one_job_over_gives_it_to_another_skilled_technician_and_never_back(client):
    r = client.post("/tech/drop", json={"ro_ids": [SARAH], "reason": "other_job"}, headers=as_(RAVI))
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["available"] is True  # one job: still taking others
    taker = out["handed_over"][0]["to"]
    assert taker and taker != "Ravi"
    assert all(j["ro_id"] != SARAH for j in jobs(client))

    with SessionLocal() as db:
        ro = db.query(RepairOrder).filter(RepairOrder.id == SARAH).first()
        new = db.query(Technician).filter(Technician.id == ro.tech_id).first()
        assert new.name == taker and "brake job" in new.skills
        h = db.query(JobHandover).one()
        assert h.from_tech_id == RAVI_TECH and h.to_tech_id == new.id and h.scope == "one"

    # The new technician sees how the job came to them, and its whole history
    new_user = 100 + new.id
    job = next(j for j in jobs(client, new_user) if j["ro_id"] == SARAH)
    assert job["handover"]["from"] == "Ravi" and job["handover"]["reason"] == "other_job"
    hist = client.get(f"/tech/jobs/{SARAH}/history", headers=as_(new_user)).json()["items"]
    assert any(i["kind"] == "handover" for i in hist)
    assert next(j for j in jobs(client, new_user) if j["ro_id"] == SARAH)["handover"]["seen"] is True

    # A later re-plan never gives it back to Ravi today
    from replan.service import replan

    with SessionLocal() as db:
        replan(1, "test", db)
        assert db.query(RepairOrder).filter(RepairOrder.id == SARAH).first().tech_id != RAVI_TECH

    # The manager sees it with the reason
    inbox = client.get("/manager/inbox", headers=as_(NEHA)).json()["handovers"]
    assert inbox["today"][0]["ro_id"] == SARAH and inbox["today"][0]["reason_label"].startswith("Pulled onto")
    rep = client.get("/manager/handovers", headers=as_(NEHA)).json()
    assert rep["by_tech"] == [{"tech": "Ravi", "count": 1}]


def test_handing_everything_over_makes_the_technician_inactive_until_they_come_back(client):
    before = [j["ro_id"] for j in jobs(client)]
    assert before
    r = client.post("/tech/drop", json={"all": True, "reason": "unwell", "note": "Fever"}, headers=as_(RAVI))
    assert r.status_code == 200, r.text
    assert r.json()["available"] is False and len(r.json()["handed_over"]) == len(before)
    assert jobs(client) == []
    me = client.get("/auth/me", headers=as_(RAVI)).json()
    assert me["available"] is False and "Fever" in me["away_reason"]
    assert client.get("/manager/inbox", headers=as_(NEHA)).json()["handovers"]["away"][0]["name"] == "Ravi"

    # Back at work: active again; the jobs already handed over stay with the others
    assert client.post("/tech/availability", json={"available": True}, headers=as_(RAVI)).json()["available"] is True
    assert not set(before) & {j["ro_id"] for j in jobs(client)}


def test_a_reason_is_required_and_only_own_jobs_can_be_handed_over(client):
    assert client.post("/tech/drop", json={"ro_ids": [SARAH], "reason": "other"}, headers=as_(RAVI)).status_code == 422
    assert client.post("/tech/drop", json={"ro_ids": [4522], "reason": "skill"}, headers=as_(RAVI)).status_code == 404
    assert client.post("/tech/drop", json={"ro_ids": [SARAH], "reason": "skill"}, headers=as_(NEHA)).status_code == 403
    assert client.post("/tech/availability", json={"available": False}, headers=as_(RAVI)).status_code == 422


def test_a_text_to_a_customer_with_notifications_on_goes_to_their_phone(client, monkeypatch):
    from workflow import push

    sent = []
    monkeypatch.setattr(push, "_send", lambda items: sent.extend(items))
    key = client.get("/push/key").json()["key"]
    assert key and len(key) > 80
    sub = {"endpoint": "https://push.example/abc", "keys": {"p256dh": "p", "auth": "a"}}
    assert client.post("/push/subscribe", json={"subscription": sub, "page": "/#/c/x"}, headers=as_(SARAH)).status_code == 200
    r = client.post("/me/chat", json={"text": "When will my car be ready?"}, headers=as_(SARAH))
    assert r.status_code == 200, r.text
    assert sent and all(s["sub"]["endpoint"] == "https://push.example/abc" for s in sent)
    assert not any(s["data"]["body"] == "When will my car be ready?" for s in sent)  # not their own message


def test_a_moved_job_reaches_its_technician_who_confirms_and_the_manager_sees_who_hasnt(client):
    from replan.service import replan
    from models import PlanNotice

    from models import RepairOrder

    with SessionLocal() as db:
        # Noah's booking without a set start time, so the freed bay can take his job
        db.query(RepairOrder).filter(RepairOrder.id == 4525).first().starts_at = None
        db.commit()
        replan(1, "booked", db)
        db.query(PlanNotice).delete()  # start from a plan everyone has seen
        db.commit()
    # A no-show frees a bay: the day is re-planned and some jobs move
    r = client.post("/events", json={"type": "no_show", "ro_id": 4522})
    assert r.status_code == 200, r.text
    with SessionLocal() as db:
        rows = db.query(PlanNotice).all()
    reach = client.get("/manager/inbox", headers=as_(NEHA)).json()["plan_reach"]
    assert len(reach["unseen"]) == len(rows)
    assert rows, "the no-show should move at least one job"
    for tech_id in {n.tech_id for n in rows}:
        user = 100 + tech_id
        mine = client.get("/tech/notices", headers=as_(user)).json()
        assert {x["ro_id"] for x in mine} == {n.ro_id for n in rows if n.tech_id == tech_id}
        assert all(x["kind"] in ("moved", "added", "removed") and x["reason"].startswith("David didn't show up for the oil change") for x in mine)
        assert client.post("/tech/notices/ack", json={}, headers=as_(user)).json()["open"] == []
    after = client.get("/manager/inbox", headers=as_(NEHA)).json()["plan_reach"]
    assert after["unseen"] == [] and after["seen_today"] == len(rows)


def test_a_reshuffle_that_undoes_itself_leaves_no_notice(client):
    from replan.service import replan
    from models import PlanNotice

    with SessionLocal() as db:
        replan(1, "booked", db)
        before = db.query(PlanNotice).count()
        replan(1, "again", db)  # nothing changed
        assert db.query(PlanNotice).count() == before
