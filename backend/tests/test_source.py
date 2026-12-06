import os
import sys
import threading
from datetime import datetime, time

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

# Same isolated SQLite file as test_spot.py; the lock tests below use PostgreSQL.
os.environ["DATABASE_URL"] = "sqlite:///./test_spot.db"
os.environ["LLM_ENABLED"] = "false"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import clock
import source.explain as explain_mod
import source.router as source_router
from config import settings
from database import Base, SessionLocal, engine
from main import app
from models import Alternative, Part, Plan, RepairOrder, Reservation, Stall, Stock, Supplier
from seed import seed_database
from source.explain import ai_sentence_ok, explain, template_reason
from source.options import FLAG_ALTERNATIVE, FLAG_NO_ETA, ranked_options
from source.reserve import OutOfStock, reserve
from source.router import approve_plan, get_options

HERO_FLAGGED = "10:18 AM"


@pytest.fixture(autouse=True)
def reset_db(monkeypatch):
    settings.LLM_ENABLED = False
    settings.DEMO_CLOCK = "10:15"  # pin the story times: Sarah promised 1:00 PM, flagged 10:18
    # and pin "now" to the flag time, so arrivals count from 10:18 whatever the real clock says
    monkeypatch.setattr(source_router, "_now", lambda: datetime.combine(clock._real_now().date(), time(10, 18)))
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_database(db, reset=False)
        # Two pumps at Store B, so these tests approve without its manager's consent for a last
        # unit (that rule is tested in test_roles.py)
        db.query(Stock).filter(Stock.store_id == 2, Stock.part_no == "TOY-WP-2021").update({"qty": 2})
        db.commit()
    yield


def _post_hero(client, flagged_at=HERO_FLAGGED):
    resp = client.post(
        "/notes",
        json={"ro_id": 4521, "note": "Water pump leaking, needs replacing.", "flagged_at": flagged_at},
    )
    assert resp.status_code == 200
    return resp.json()


def _hero_ranked(db):
    ro = db.query(RepairOrder).filter(RepairOrder.id == 4521).one()
    ref = datetime.combine(ro.scheduled_date, datetime.strptime(HERO_FLAGGED, "%I:%M %p").time())
    return ranked_options("TOY-WP-2021", ro, ref, db)


def _stock(db, store_id, part_no="TOY-WP-2021"):
    return db.query(Stock).filter(Stock.store_id == store_id, Stock.part_no == part_no).one()


# ---------- Options and scoring ----------


def test_hero_ranks_sister_store_8375_then_supplier_a_18250():
    with SessionLocal() as db:
        ranked = _hero_ranked(db)
    assert [(o["source"], o["total"]) for o in ranked] == [
        ("Store B - Sister Store", 8375.0),
        ("Supplier A", 18250.0),
        ("Supplier B", 5000.0),
    ]
    sister, sup_a, sup_b = ranked
    assert (sister["part_and_delivery"], sister["eta_hours"], sister["idle_bay_cost"], sister["wait_cost"]) == (
        5250.0, 1.0, 3125.0, 0.0,
    )
    # Supplier A arrives at 2:18 PM, after the 1 PM promise, so a loaner car is added
    assert (sup_a["part_and_delivery"], sup_a["idle_bay_cost"], sup_a["wait_cost"]) == (4500.0, 12500.0, 1250.0)
    assert [o["rank"] for o in ranked] == [1, 2, 3]
    assert sister["order_key"] == "4521:TOY-WP-2021:sister_store-2"


def test_missing_eta_is_flagged_never_guessed_and_ranked_last():
    with SessionLocal() as db:
        ranked = _hero_ranked(db)
    sup_b = ranked[-1]
    assert sup_b["source"] == "Supplier B"
    assert sup_b["eta_hours"] is None and sup_b["arrives_at"] is None
    assert FLAG_NO_ETA in sup_b["flags"]
    assert sup_b["total_known"] is False
    # Cheaper on paper (₹5,000) but still below every option with a known time
    assert sup_b["total"] < ranked[0]["total"]


def test_switching_off_a_suppliers_eta_moves_it_below_known_options():
    with SessionLocal() as db:
        db.query(Supplier).filter(Supplier.id == 1).update({"eta_hours": None})
        db.commit()
        ranked = _hero_ranked(db)
    assert ranked[0]["source"] == "Store B - Sister Store"
    assert [o["source"] for o in ranked[1:]] == ["Supplier A", "Supplier B"]  # unknown ETAs, by total
    assert all(FLAG_NO_ETA in o["flags"] for o in ranked[1:])


def test_sister_store_sold_out_supplier_a_wins():
    with SessionLocal() as db:
        _stock(db, 2).reserved = 2  # both units already promised elsewhere
        db.commit()
        ranked = _hero_ranked(db)
    assert [o["source"] for o in ranked] == ["Supplier A", "Supplier B"]
    assert ranked[0]["total"] == 18250.0


def test_late_flag_adds_wait_cost_to_every_option():
    with SessionLocal() as db:
        ro = db.query(RepairOrder).filter(RepairOrder.id == 4521).one()
        ref = datetime.combine(ro.scheduled_date, datetime.strptime("12:30 PM", "%I:%M %p").time())
        ranked = ranked_options("TOY-WP-2021", ro, ref, db)
    assert ranked[0]["wait_cost"] == 1250.0 and ranked[0]["total"] == 9625.0


def test_only_approved_alternatives_that_fit_the_car_are_offered():
    with SessionLocal() as db:
        assert not any(o["is_alternative"] for o in _hero_ranked(db))  # seeded alternative is not approved
        # Approving the Camry pump does not make it fit Sarah's RAV4
        db.query(Alternative).update({"approved": True})
        db.commit()
        assert not any(o["is_alternative"] for o in _hero_ranked(db))
        # An approved aftermarket pump made for the 2019-2023 RAV4 2.5L is offered
        db.add(Part(part_no="AFT-WP-RAV4", category="water pump", name="Aftermarket Water Pump (RAV4)",
                    make="Toyota", model="RAV4", year_from=2019, year_to=2023, engine="2.5L"))
        db.flush()
        db.add(Alternative(part_no="TOY-WP-2021", alt_part_no="AFT-WP-RAV4", approved=True))
        db.add(Supplier(name="Supplier C", part_no="AFT-WP-RAV4", price=120.0, delivery_cost=15.0, eta_hours=2.0))
        db.commit()
        alts = [o for o in _hero_ranked(db) if o["is_alternative"]]
    assert [o["part_no"] for o in alts] == ["AFT-WP-RAV4"]
    assert FLAG_ALTERNATIVE in alts[0]["flags"] and alts[0]["original_part_no"] == "TOY-WP-2021"


# ---------- Explanation ----------


def test_template_explanation_when_ai_is_off():
    with SessionLocal() as db:
        ranked = _hero_ranked(db)
    text, by = explain(ranked)
    assert by == "template"
    assert text == "Arrives 3 hours sooner and saves ₹9,875."


def test_ai_explanation_is_used_only_if_it_keeps_the_numbers(monkeypatch):
    with SessionLocal() as db:
        ranked = _hero_ranked(db)

    good = "The sister store arrives 3 hours sooner and saves ₹9,875 because the bay sits idle for only 1 hour."
    monkeypatch.setattr(explain_mod, "call_llm", lambda prompt, timeout=None: good)
    assert explain(ranked) == (good, "AI")

    # A changed number is rejected, as is a sentence over 25 words, as is no answer
    for bad in (
        "The sister store saves ₹10,500 and arrives sooner.",
        " ".join(["word"] * 26),
        None,
    ):
        monkeypatch.setattr(explain_mod, "call_llm", lambda prompt, timeout=None, b=bad: b)
        assert explain(ranked) == ("Arrives 3 hours sooner and saves ₹9,875.", "template")


def test_number_guard_and_edge_templates():
    with SessionLocal() as db:
        ranked = _hero_ranked(db)
    assert ai_sentence_ok("Saves ₹9,875 and arrives 3 hours sooner than Supplier A at ₹18,250.", ranked)
    assert not ai_sentence_ok("Saves ₹9,900.", ranked)
    assert template_reason([]).startswith("No sister store or supplier has this part")
    assert template_reason(ranked[:1]).startswith("The only source with the part")


# ---------- API ----------


def test_options_endpoint_proposes_without_changing_stock():
    with TestClient(app) as client:
        stall = _post_hero(client)
        resp = client.get(f"/stalls/{stall['id']}/options")
        assert resp.status_code == 200
        body = resp.json()
        assert body["plan_status"] == "proposed" and body["plan_id"]
        assert [(o["rank"], o["source"], o["total"]) for o in body["options"]] == [
            (1, "Store B - Sister Store", 8375.0),
            (2, "Supplier A", 18250.0),
            (3, "Supplier B", 5000.0),
        ]
        assert body["options"][0]["reason"] == "Arrives 3 hours sooner and saves ₹9,875."
        assert body["options"][2]["flags"] == [FLAG_NO_ETA]
        assert body["parts"][0]["part_no"] == "TOY-WP-2021"

        # Polling reuses the same proposed plan
        again = client.get(f"/stalls/{stall['id']}/options").json()
        assert again["plan_id"] == body["plan_id"]

    with SessionLocal() as db:
        assert db.query(Plan).count() == 1
        assert db.query(Reservation).count() == 0
        assert _stock(db, 2).reserved == 0


def test_options_404_and_nothing_missing():
    with TestClient(app) as client:
        assert client.get("/stalls/999/options").status_code == 404
        # Squealing pads on RO #4526: pads are in stock, so nothing needs sourcing
        stall = client.post("/notes", json={"ro_id": 4526, "note": "Front pads squealing"}).json()
        body = client.get(f"/stalls/{stall['id']}/options").json()
        assert body["options"] == [] and body["parts"] == [] and body["plan_id"] is None


def test_approve_reserves_once_and_freezes_the_plan():
    with TestClient(app) as client:
        stall = _post_hero(client)
        plan_id = client.get(f"/stalls/{stall['id']}/options").json()["plan_id"]

        first = client.post(f"/plans/{plan_id}/approve", json={"manager_id": "mgr-7"})
        assert first.status_code == 200
        res = first.json()
        assert res["status"] == "approved" and res["approved_by"] == "mgr-7"
        assert res["reservations"][0]["order_key"] == "4521:TOY-WP-2021:sister_store-2"
        # Sarah's pump is new work: held at Store B (not shipped) until she approves
        assert res["reservations"][0]["status"] == "held"

        # Double tap: same answer, no second order
        second = client.post(f"/plans/{plan_id}/approve", json={"manager_id": "mgr-7"}).json()
        assert second["already_approved"] is True
        assert second["reservations"][0]["order_key"] == res["reservations"][0]["order_key"]

        frozen = client.get(f"/stalls/{stall['id']}/options").json()
        assert frozen["plan_status"] == "approved" and frozen["plan_id"] == plan_id
        assert frozen["chosen"][0]["source"] == "Store B - Sister Store"

    with SessionLocal() as db:
        assert db.query(Reservation).count() == 1
        assert _stock(db, 2).reserved == 1


def test_approve_a_supplier_and_reject_unknown_options():
    with TestClient(app) as client:
        stall = _post_hero(client)
        body = client.get(f"/stalls/{stall['id']}/options").json()
        plan_id, sup_a = body["plan_id"], body["options"][1]

        bad = client.post(
            f"/plans/{plan_id}/approve",
            json={"option": {"part_no": "TOY-WP-2021", "source_type": "supplier", "source_id": 99}},
        )
        assert bad.status_code == 409 and "Pick again" in bad.json()["detail"]

        ok = client.post(f"/plans/{plan_id}/approve", json={"option": sup_a}).json()
        assert ok["reservations"][0]["source"] == "Supplier A"
        assert ok["reservations"][0]["status"] == "held"  # new work: no order is placed until Sarah approves

    with SessionLocal() as db:
        assert _stock(db, 2).reserved == 0  # supplier orders do not touch store stock


def test_approve_falls_back_when_the_sister_store_runs_out():
    with TestClient(app) as client:
        stall = _post_hero(client)
        plan_id = client.get(f"/stalls/{stall['id']}/options").json()["plan_id"]
        with SessionLocal() as db:
            _stock(db, 2).reserved = 2  # sold between showing the options and tapping Approve
            db.commit()
        res = client.post(f"/plans/{plan_id}/approve", json={}).json()
        assert res["reservations"][0]["source"] == "Supplier A"
        assert res["reservations"][0]["fell_back_from"] == "Store B - Sister Store"


def test_reserve_is_idempotent_and_raises_out_of_stock():
    with SessionLocal() as db:
        _stock(db, 2).qty = 1
        db.commit()
    r1 = reserve("TOY-WP-2021", 2, 4521, "k-1", source="Store B")
    r2 = reserve("TOY-WP-2021", 2, 4521, "k-1", source="Store B")
    assert r1.id == r2.id
    with pytest.raises(OutOfStock):
        reserve("TOY-WP-2021", 2, 4530, "k-2", source="Store B")
    with SessionLocal() as db:
        assert db.query(Reservation).count() == 1
        assert _stock(db, 2).reserved == 1


# ---------- Concurrency on PostgreSQL (SQLite ignores FOR UPDATE) ----------

PG_URL = os.environ.get("TEST_POSTGRES_URL")
pg = pytest.mark.skipif(not PG_URL, reason="set TEST_POSTGRES_URL to run the row-lock tests on PostgreSQL")


@pytest.fixture
def pg_sessions():
    pg_engine = create_engine(PG_URL)
    Base.metadata.drop_all(bind=pg_engine)
    Base.metadata.create_all(bind=pg_engine)
    PgSession = sessionmaker(bind=pg_engine, autoflush=False)
    with PgSession() as db:
        seed_database(db, reset=False)
        _stock(db, 2).qty = 1  # the sister store's last water pump
        db.commit()
    yield PgSession
    pg_engine.dispose()


def _race(n, fn):
    """Run fn(i) on n threads released at the same moment; return results/exceptions."""
    barrier = threading.Barrier(n)
    results = [None] * n

    def run(i):
        barrier.wait()
        try:
            results[i] = fn(i)
        except Exception as exc:  # noqa: BLE001
            results[i] = exc

    threads = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


@pg
def test_pg_many_bays_race_for_the_last_part(pg_sessions):
    def claim(i):
        with pg_sessions() as db:
            return reserve("TOY-WP-2021", 2, 4521 if i % 2 == 0 else 4530, f"race-{i}", source="Store B", db=db).order_key

    results = _race(8, claim)
    assert sum(isinstance(r, str) for r in results) == 1
    assert sum(isinstance(r, OutOfStock) for r in results) == 7
    with pg_sessions() as db:
        assert db.query(Reservation).count() == 1
        assert _stock(db, 2).reserved == 1


@pg
def test_pg_double_tap_same_order_key(pg_sessions):
    def tap(_):
        with pg_sessions() as db:
            return reserve("TOY-WP-2021", 2, 4521, "4521:TOY-WP-2021:sister_store-2", source="Store B", db=db).id

    results = _race(6, tap)
    assert len(set(results)) == 1 and isinstance(results[0], int)
    with pg_sessions() as db:
        assert db.query(Reservation).count() == 1
        assert _stock(db, 2).reserved == 1


def _store_b_agreed(db, ro_id, stall_id):
    """Store B's manager already agreed to send their last pump (the race is about who gets it)."""
    from models import ApprovalRequest

    db.add(ApprovalRequest(kind="last_unit", status="approved", store_id=2, ro_id=ro_id, stall_id=stall_id,
                           part_no="TOY-WP-2021", source_store_id=2, picks=[], reasons=[]))
    db.commit()


@pg
def test_pg_two_approvals_at_once_for_the_last_part(pg_sessions):
    # Two Store A cars (RO #4521 and #4530, both 2021 RAV4s) each need the last sister-store pump
    with pg_sessions() as db:
        plan_ids = []
        for ro_id in (4521, 4530):
            stall = Stall(ro_id=ro_id, missing=["TOY-WP-2021"], held=[], flagged_at=HERO_FLAGGED, read_by="keywords")
            db.add(stall)
            db.commit()
            plan_ids.append(get_options(stall.id, db=db).plan_id)
            _store_b_agreed(db, ro_id, stall.id)

    def approve(i):
        with pg_sessions() as db:
            return approve_plan(plan_ids[i], None, db=db)

    results = _race(2, approve)
    sources = sorted(r.reservations[0].source for r in results)
    assert sources == ["Store B - Sister Store", "Supplier A"]  # one gets the part, the other falls back
    with pg_sessions() as db:
        assert db.query(Reservation).count() == 2
        assert _stock(db, 2).reserved == 1


@pg
def test_pg_two_approvals_of_the_same_plan(pg_sessions):
    with pg_sessions() as db:
        stall = Stall(ro_id=4521, missing=["TOY-WP-2021"], held=[], flagged_at=HERO_FLAGGED, read_by="keywords")
        db.add(stall)
        db.commit()
        plan_id = get_options(stall.id, db=db).plan_id
        _store_b_agreed(db, 4521, stall.id)

    def approve(_):
        with pg_sessions() as db:
            return approve_plan(plan_id, None, db=db)

    results = _race(2, approve)
    assert sorted(r.already_approved for r in results) == [False, True]
    with pg_sessions() as db:
        assert db.query(Reservation).count() == 1
        assert _stock(db, 2).reserved == 1


# ---------- After approval: Stuck -> parts on the way ----------


def test_approval_moves_the_stall_from_stuck_to_on_the_way():
    with TestClient(app) as client:
        stall = _post_hero(client)
        bay3 = next(b for b in client.get("/board").json()["bays"] if b["bay"] == "Bay 3")
        assert bay3["status"] == "blocked"

        plan_id = client.get(f"/stalls/{stall['id']}/options").json()["plan_id"]
        client.post(f"/plans/{plan_id}/approve", json={"manager_id": "mgr-7"})

        assert client.get("/stalls").json()["stalls"] == []  # no longer stuck
        on_way = client.get("/sourcing", params={"store_id": 1}).json()
        assert len(on_way) == 1
        item = on_way[0]
        assert item["stall"]["ro_id"] == 4521 and item["stall"]["status"] == "sourced"
        assert item["plan_id"] == plan_id and item["approved_by"] == "mgr-7"
        assert item["chosen"][0]["source"] == "Store B - Sister Store"
        assert item["arrives_at"].startswith(item["chosen"][0]["arrives_at"][:16])

        bay3 = next(b for b in client.get("/board").json()["bays"] if b["bay"] == "Bay 3")
        assert bay3["status"] == "waiting" and bay3["stall_id"] == stall["id"]

        # The approved plan is still viewable from the stall
        assert client.get(f"/stalls/{stall['id']}/options").json()["plan_status"] == "approved"
        assert client.get("/sourcing", params={"store_id": 2}).json() == []


def test_a_new_note_after_approval_starts_a_fresh_stall_and_plan():
    with TestClient(app) as client:
        stall = _post_hero(client)
        plan_id = client.get(f"/stalls/{stall['id']}/options").json()["plan_id"]
        client.post(f"/plans/{plan_id}/approve", json={})

        again = _post_hero(client)
        assert again["id"] != stall["id"] and again["status"] == "open"
        bay3 = next(b for b in client.get("/board").json()["bays"] if b["bay"] == "Bay 3")
        assert bay3["status"] == "blocked"
        fresh = client.get(f"/stalls/{again['id']}/options").json()
        assert fresh["plan_status"] == "proposed" and fresh["plan_id"] != plan_id


def test_live_clock_keeps_the_story_numbers(monkeypatch):
    """Unpinned: bookings sit relative to the reset time and the note is flagged 'now'."""
    settings.DEMO_CLOCK = ""
    monkeypatch.setattr(source_router, "_now", clock.now)
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_database(db, reset=False)
        ro = db.query(RepairOrder).filter(RepairOrder.id == 4521).one()
        assert ro.promised_at > clock.now()  # promise is still ahead of us
    with TestClient(app) as client:
        stall = client.post("/notes", json={"ro_id": 4521, "note": "Water pump leaking"}).json()
        totals = [o["total"] for o in client.get(f"/stalls/{stall['id']}/options").json()["options"]]
    assert totals[:2] == [8375.0, 18250.0]


def test_note_for_a_part_on_the_shelf_does_not_block_the_bay():
    with TestClient(app) as client:
        # Squealing pads on Olivia's brake job (Bay 2): pads and rotors are both in stock
        res = client.post("/notes", json={"ro_id": 4526, "note": "Front pads squealing"}).json()
        assert res["status"] == "clear" and res["missing"] == [] and res["held"]
        assert client.get("/stalls").json()["stalls"] == []
        bay2 = next(b for b in client.get("/board").json()["bays"] if b["bay"] == "Bay 2")
        assert bay2["status"] != "blocked"

        # A later note that does find a missing part still blocks the bay as before
        stall = _post_hero(client)
        assert stall["status"] == "open" and stall["missing"] == ["TOY-WP-2021"]

        # A note naming no part still needs a person: open, not clear
        unknown = client.post("/notes", json={"ro_id": 4522, "note": "strange rattle"}).json()
        assert unknown["status"] == "open" and unknown["needs_human_check"]


def test_a_second_note_adds_parts_and_never_erases_a_missing_one():
    with TestClient(app) as client:
        first = _post_hero(client)
        second = client.post("/notes", json={"ro_id": 4521, "note": "Engine oil low, top up engine oil"}).json()
        assert second["id"] == first["id"] and second["status"] == "open"
        assert second["missing"] == ["TOY-WP-2021"]  # the pump is still missing
        assert "TOY-EO-2021" in second["held"]  # the oil is on the shelf and set aside
        source = {p["part_no"]: p["source"] for p in second["parts_detail"]}
        assert source["TOY-WP-2021"] == "Earlier note" and source["TOY-EO-2021"] == "Tech note"
        assert len(client.get("/stalls").json()["stalls"]) == 1
        bay3 = next(b for b in client.get("/board").json()["bays"] if b["bay"] == "Bay 3")
        assert bay3["status"] == "blocked"



# ---------- Dismissed jobs, stock, duplicate plans, arrival times ----------


def test_no_plan_and_no_approval_for_a_dismissed_job():
    with TestClient(app) as client:
        stall = _post_hero(client)
        plan_id = client.get(f"/stalls/{stall['id']}/options").json()["plan_id"]
        client.post(f"/stalls/{stall['id']}/dismiss")
        assert client.get(f"/stalls/{stall['id']}/options").json()["plan_id"] is None
        res = client.post(f"/plans/{plan_id}/approve", json={})
        assert res.status_code == 409
    with SessionLocal() as db:
        assert db.query(Reservation).count() == 0
        assert _stock(db, 2).reserved == 0


def test_a_part_back_in_stock_is_not_ordered():
    with TestClient(app) as client:
        stall = _post_hero(client)
        plan_id = client.get(f"/stalls/{stall['id']}/options").json()["plan_id"]
        with SessionLocal() as db:  # a delivery lands: the stall no longer lists the pump as missing
            row = db.query(Stall).filter(Stall.id == stall["id"]).one()
            row.missing = []
            db.commit()
        assert client.post(f"/plans/{plan_id}/approve", json={}).status_code == 409
    with SessionLocal() as db:
        assert db.query(Reservation).count() == 0


def test_approval_supersedes_other_proposals():
    with TestClient(app) as client:
        stall = _post_hero(client)
        first = client.get(f"/stalls/{stall['id']}/options").json()["plan_id"]
        with SessionLocal() as db:  # a duplicate proposal, as concurrent loads can create
            db.add(Plan(ro_id=4521, options=db.query(Plan).get(first).options, status="proposed"))
            db.commit()
        client.post(f"/plans/{first}/approve", json={})
        view = client.get(f"/stalls/{stall['id']}/options").json()
        assert view["plan_id"] == first and view["plan_status"] == "approved"
    with SessionLocal() as db:
        assert db.query(Plan).filter(Plan.status == "proposed").count() == 0


def test_arrivals_count_from_now_not_an_old_flag_time(monkeypatch):
    monkeypatch.setattr(source_router, "_now", lambda: datetime.combine(clock._real_now().date(), time(12, 30)))
    with TestClient(app) as client:
        stall = _post_hero(client)  # flagged 10:18, but the options are opened at 12:30
        opts = client.get(f"/stalls/{stall['id']}/options").json()["options"]
    sister = opts[0]
    assert sister["arrives_at"].startswith(f"{clock._real_now().date().isoformat()}T13:30")
    assert sister["wait_cost"] == 1250.0  # 1:30 PM is after Sarah's 1:00 PM promise


def test_ai_prompt_never_says_none_when_the_runner_up_has_no_time(monkeypatch):
    seen = []
    monkeypatch.setattr(explain_mod, "call_llm", lambda prompt, timeout=None: seen.append(prompt) or None)
    with SessionLocal() as db:
        _stock(db, 2).reserved = 2  # sister store sold out: Supplier A first, Supplier B (no time) second
        db.commit()
        explain(_hero_ranked(db))
    assert seen and "None" not in seen[0]


def test_ai_reason_replaces_a_template_once_the_ai_is_on(monkeypatch):
    with TestClient(app) as client:
        stall = _post_hero(client)
        assert client.get(f"/stalls/{stall['id']}/options").json()["parts"][0]["explanation_by"] == "template"
        monkeypatch.setattr(source_router, "llm_provider", lambda: "openai")
        monkeypatch.setattr(explain_mod, "call_llm", lambda prompt, timeout=None: "Arrives 3 hours sooner and saves ₹9,875.")
        again = client.get(f"/stalls/{stall['id']}/options").json()["parts"][0]
        assert again["explanation_by"] == "AI"


def test_concurrent_loads_make_one_plan_on_postgres_too():
    """The RO row lock (PostgreSQL) / single writer (SQLite) keeps one proposal per job."""
    with TestClient(app) as client:
        stall = _post_hero(client)
        ids = {client.get(f"/stalls/{stall['id']}/options").json()["plan_id"] for _ in range(3)}
    assert len(ids) == 1


# ---------- Notes history and the idle clock ----------


def test_every_note_is_kept_and_the_idle_clock_starts_at_the_first():
    with TestClient(app) as client:
        first = _post_hero(client)
        second = client.post(
            "/notes", json={"ro_id": 4521, "note": "Engine oil low, top up engine oil", "flagged_at": "10:40 AM"}
        ).json()
    assert [n["text"] for n in second["notes"]] == ["Water pump leaking, needs replacing.", "Engine oil low, top up engine oil"]
    assert [n["flagged_at"] for n in second["notes"]] == ["10:18 AM", "10:40 AM"]
    assert second["flagged_at"] == "10:18 AM"  # the job has been stuck since the first note
    assert second["created_at"] == first["created_at"]  # so the idle clock does not restart


@pg
def test_pg_simultaneous_loads_make_one_plan(pg_sessions):
    with pg_sessions() as db:
        stall = Stall(ro_id=4521, missing=["TOY-WP-2021"], held=[], flagged_at=HERO_FLAGGED, read_by="keywords")
        db.add(stall)
        db.commit()
        stall_id = stall.id

    def load(_):
        with pg_sessions() as db:
            return get_options(stall_id, db=db).plan_id

    ids = _race(6, load)
    assert len(set(ids)) == 1 and isinstance(ids[0], int)
    with pg_sessions() as db:
        assert db.query(Plan).count() == 1
