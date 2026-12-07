"""
Why not the other sources: each source's day is re-planned for real and every loser gets one
sentence. Lending risk: a sister store that would likely run short itself is flagged and ranked
below the safe sources, from a model trained on two years of (synthetic) demand.
"""
from datetime import date

from test_roles import client, reset_db  # noqa: F401  (fixtures)

from database import SessionLocal
from models import Stall


def _open(ro_id, part_no):
    with SessionLocal() as db:
        s = Stall(ro_id=ro_id, missing=[part_no], held=[], flagged_at="10:05 AM", read_by="keywords")
        db.add(s)
        db.commit()
        return s.id


def _why(client, part_no):
    opts = client.get(f"/stalls/{_open(4521, part_no)}/options").json()
    why = client.get(f"/plans/{opts['plan_id']}/why-not").json()
    return opts, {r["source"]: r for r in why["parts"][0]["options"]}, why


def test_every_source_that_lost_says_why_from_a_real_replan(client):
    opts, rows, why = _why(client, "TOY-WP-2021")
    assert why["replans"] == 2  # one day per distinct arrival time; the supplier with no time isn't guessed
    top = rows["Store B - Sister Store"]
    assert top["kind"] == "chosen" and top["why"] is None and top["day"]["pickup_at"]
    a = rows["Supplier A"]
    assert a["kind"] == "waiting" and a["day"]["pickup_at"] > top["day"]["pickup_at"]
    assert "longer past their promised times" in a["why"] and "more" in a["why"]
    assert rows["Supplier B"]["kind"] == "unknown" and rows["Supplier B"]["day"] is None


def test_the_same_day_for_everyone_loses_on_cost_alone(client):
    _, rows, _ = _why(client, "HON-ALT-2020")
    c = rows["Store C - Westside"]
    assert c["day"]["pickup_at"] == rows["Store B - Sister Store"]["day"]["pickup_at"]  # arrives later, same pickup
    assert c["kind"] == "cost" and c["why"].startswith("The same day for every customer")


def test_a_store_that_would_run_short_itself_is_unsafe_to_lend_and_ranked_below_safe_sources(client):
    opts, rows, _ = _why(client, "FRD-BR-2020")
    ranked = [o["source"] for o in opts["options"]]
    c = next(o for o in opts["options"] if o["source"] == "Store C - Westside")
    supplier = next(o for o in opts["options"] if o["source"] == "Supplier A")
    assert c["total"] < supplier["total"] and ranked.index("Store C - Westside") > ranked.index("Supplier A")
    assert "unsafe to lend" in c["flags"] and c["lend_risk"]["unsafe"] and c["lend_risk"]["p"] >= 0.2
    assert rows["Store C - Westside"]["kind"] == "unsafe" and rows["Store C - Westside"]["why"].startswith("Unsafe to lend")
    b = next(o for o in opts["options"] if o["source"] == "Store B - Sister Store")
    assert not b["lend_risk"]["unsafe"] and b["lend_risk"]["p"] < 0.05


def test_a_cheaper_source_that_keeps_more_promises_is_called_out():
    from source.why_not import sentence

    top = {"source": "Store B", "total": 8000}
    o = {"source": "Supplier A", "total": 9000}
    w = {"missed": ["Sarah", "Ken"], "late_hours": 2.0, "pickup_at": "2026-12-06T14:15:00", "not_today": False}
    d = {"missed": ["Sarah"], "late_hours": 0.5, "pickup_at": "2026-12-06T13:45:00", "not_today": False}
    text, kind = sentence(o, d, top, w, "Sarah")
    assert kind == "better_promises" and "Ken" in text and "₹1,000 more" in text


# ---------- the source is chosen by the real day, not by the cost formula alone ----------

def _cheap_late_supplier(eta, promised=None):
    """No sister store has the pump; Supplier A arrives in 2 hours, a much cheaper Supplier Z later."""
    from test_roles import at
    from models import RepairOrder, Stock, Supplier

    with SessionLocal() as db:
        db.query(Stock).filter(Stock.part_no == "TOY-WP-2021", Stock.store_id != 1).update({"qty": 0})
        a = db.query(Supplier).filter(Supplier.id == 1).one()
        a.eta_hours, a.price = 2.0, 9000.0
        db.add(Supplier(id=90, name="Supplier Z", part_no="TOY-WP-2021", price=100.0, delivery_cost=0.0, eta_hours=eta))
        if promised:
            db.query(RepairOrder).filter(RepairOrder.id == 4521).update({"promised_at": at(*promised)})
        db.commit()


def _formula_order(stall_id):
    from models import RepairOrder
    from source.options import ranked_options
    from source.router import reference_time

    with SessionLocal() as db:
        stall = db.get(Stall, stall_id)
        ro = db.get(RepairOrder, 4521)
        return [o["source"] for o in ranked_options("TOY-WP-2021", ro, reference_time(stall, ro), db)]


def test_a_cheaper_source_that_would_miss_a_promise_loses_to_the_one_that_keeps_it(client):
    # Sarah is promised 3 PM. Supplier Z's pump lands at 1:18, before the promise, so the cost formula
    # sees no loaner and ranks it first (₹9,475 against ₹15,750). But the brake job and the pump
    # still have to be done after it lands: the re-planned day has her ready at 3:30, a missed promise.
    _cheap_late_supplier(3.0, promised=(15, 0))
    stall_id = _open(4521, "TOY-WP-2021")
    assert _formula_order(stall_id)[:2] == ["Supplier Z", "Supplier A"]

    opts = client.get(f"/stalls/{stall_id}/options").json()
    a, z = opts["options"][0], opts["options"][1]
    assert (a["source"], a["rank"], z["source"], z["rank"]) == ("Supplier A", 1, "Supplier Z", 2)
    assert a["day"]["missed"] == [] and z["day"]["missed"] == ["Sarah"] and z["total"] < a["total"]
    assert a["reason"] == "Keeps 1 more promised pickup than Supplier Z (Sarah), even though it costs ₹6,275 more."
    assert z["reason"].startswith("Misses 1 more promised pickup, ₹6,275 less than #1")

    why = client.get(f"/plans/{opts['plan_id']}/why-not").json()
    rows = {r["source"]: r for r in why["parts"][0]["options"]}
    assert rows["Supplier A"]["kind"] == "chosen"
    assert rows["Supplier Z"]["kind"] == "promises"
    assert rows["Supplier Z"]["why"] == "Misses 1 more promised pickup today (Sarah), even though it costs ₹6,275 less."
    assert why["replans"] == 2 and why["solved"] == 0  # the ranking's own re-plans, reused: no extra solver calls

    # Everything after the ranking uses the same #1: the approval with no pick orders from Supplier A
    out = client.post(f"/plans/{opts['plan_id']}/approve", json={"manager_id": "test"}).json()
    assert [c["source"] for c in out["chosen"]] == ["Supplier A"]


def test_the_agent_puts_the_day_winner_on_the_managers_card(client):
    from test_roles import NEHA, pending
    from workflow import pipeline

    _cheap_late_supplier(3.0, promised=(15, 0))
    stall_id = _open(4521, "TOY-WP-2021")
    with SessionLocal() as db:
        state = pipeline.run(stall_id, db)
    assert state["state"] == "waiting_manager"  # new work Sarah hasn't agreed to
    card = next(r for r in pending(client, NEHA) if r["kind"] == "plan")
    assert card["picks"][0]["source"] == "Supplier A"
    assert [o["source"] for o in card["alternatives"][0]["options"]][:2] == ["Supplier A", "Supplier Z"]


def test_a_cheaper_source_that_leaves_the_car_unfinished_today_loses(client):
    # Supplier Z at 5 hours costs less than Supplier A at 4 (₹16,975 against ₹18,250), but with it
    # Sarah's car can't be finished before closing.
    from models import Stock

    with SessionLocal() as db:
        db.query(Stock).filter(Stock.part_no == "TOY-WP-2021", Stock.store_id != 1).update({"qty": 0})
        from models import Supplier
        db.add(Supplier(id=90, name="Supplier Z", part_no="TOY-WP-2021", price=100.0, delivery_cost=0.0, eta_hours=5.0))
        db.commit()
    stall_id = _open(4521, "TOY-WP-2021")
    assert _formula_order(stall_id)[:2] == ["Supplier Z", "Supplier A"]
    opts, rows, _ = _why_for(client, stall_id)
    assert [o["source"] for o in opts["options"]][:2] == ["Supplier A", "Supplier Z"]
    assert rows["Supplier Z"]["day"]["not_today"] and not rows["Supplier A"]["day"]["not_today"]
    assert rows["Supplier Z"]["kind"] == "waiting"
    assert rows["Supplier Z"]["why"] == "Sarah's car would not be ready today, even though it costs ₹1,275 less."
    assert opts["options"][0]["reason"] == "Gets Sarah's car done today, which Supplier Z wouldn't, even though it costs ₹1,275 more."


def _why_for(client, stall_id):
    opts = client.get(f"/stalls/{stall_id}/options").json()
    why = client.get(f"/plans/{opts['plan_id']}/why-not").json()
    return opts, {r["source"]: r for r in why["parts"][0]["options"]}, why


def test_when_the_cheaper_source_gives_the_same_day_cost_still_decides(client):
    # Supplier Z at 2.5 hours: cheaper, and Sarah is still ready by 3 PM, so it stays #1
    _cheap_late_supplier(2.5, promised=(15, 0))
    opts, rows, _ = _why_for(client, _open(4521, "TOY-WP-2021"))
    assert [o["source"] for o in opts["options"]][:2] == ["Supplier Z", "Supplier A"]
    assert rows["Supplier A"]["kind"] == "cost" and rows["Supplier A"]["why"].startswith("The same day for every customer")


def test_the_demo_still_picks_store_b_for_sarahs_pump(client):
    opts, rows, _ = _why(client, "TOY-WP-2021")
    assert opts["options"][0]["source"] == "Store B - Sister Store" and rows["Store B - Sister Store"]["kind"] == "chosen"
    assert opts["options"][0]["day"]["pickup_at"] < opts["options"][1]["day"]["pickup_at"]


def test_noahs_brake_pads_are_still_approved_by_the_agent(client):
    from test_roles import NEHA, RAVI, as_
    from models import Plan

    r = client.post("/tech/report", json={"ro_id": 4525, "parts": ["brake pads"], "note": "No pads."}, headers=as_(RAVI))
    assert r.status_code == 200, r.text
    log = [e for e in client.get("/manager/activity", headers=as_(NEHA)).json() if e["action"] == "auto_approved"]
    assert len(log) == 1 and log[0]["reason"].startswith("Auto-approved: already-approved work")
    with SessionLocal() as db:
        plan = db.query(Plan).filter(Plan.ro_id == 4525, Plan.status == "approved").one()
        top = plan.options[0]["options"][0]
        assert plan.chosen_option["options"][0]["order_key"] == top["order_key"]  # the agent took #1 of the day ranking


def test_a_loser_that_costs_less_is_never_said_to_cost_more():
    """Every branch of the sentence, for a source that lost although it is ₹500 cheaper."""
    from source.why_not import sentence

    top, o = {"source": "Store B", "total": 9000}, {"source": "Supplier Z", "total": 8500}
    w = {"missed": [], "not_ready": [], "late_hours": 0.0, "late_minutes": 0, "pickup_at": "2026-12-06T14:00:00", "not_today": False}
    days = {
        "promises": {**w, "missed": ["Ken"], "late_hours": 0.5, "late_minutes": 30},
        "not_ready": {**w, "missed": ["Sarah"], "not_ready": ["Sarah"], "pickup_at": None, "not_today": True},
        "late": {**w, "late_hours": 0.1, "late_minutes": 6},  # even 6 minutes is the reason, when it's cheaper
        "own_pickup": {**w, "pickup_at": "2026-12-06T15:00:00"},
        "same": dict(w),
        "off_plan": {**w, "pickup_at": None},
    }
    # Not ready today against #1's day where she is late but done: the same promise missed either way
    late_w = {**w, "missed": ["Sarah"], "late_hours": 1.0, "late_minutes": 60}
    texts = {k: sentence(o, d, top, late_w if k == "not_ready" else w, "Sarah") for k, d in days.items()}
    for k, (text, kind) in texts.items():
        assert "more." not in text and "costs ₹500 more" not in text, (k, text)
        assert "₹500 less" in text, (k, text)
    assert texts["promises"][1] == "promises" and "even though it costs ₹500 less" in texts["promises"][0]
    assert texts["not_ready"][0] == "Sarah's car would not be ready today, even though it costs ₹500 less."
    assert texts["late"][0].startswith("Customers would wait 6 minutes longer")
    # Kept as before for a loser that costs more
    more = sentence({"source": "Supplier A", "total": 9500}, days["late"] | {"late_minutes": 30, "late_hours": 0.5}, top, w, "Sarah")
    assert more == ("Customers would wait 30 minutes longer past their promised times, and it costs ₹500 more.", "waiting")


def test_several_parts_are_ranked_with_the_other_parts_held_at_their_number_one(monkeypatch):
    """Two missing parts: the car can't start before the later one lands. Each part's sources are
    compared with the other part at its #1, until no #1 changes."""
    from datetime import datetime

    import source.why_not as wn
    from models import RepairOrder

    def t(h, m=0):
        return datetime(2026, 12, 7, h, m)

    def opt(key, total, at):
        return {"order_key": key, "source": key, "total": total, "eta_hours": 1.0, "arrives_at": at, "is_alternative": False}

    solves = []

    def fake_day(store_id, ro_id, arrival, now, db):
        solves.append(arrival)
        missed = ["Ken"] if arrival > t(12, 30) else []
        return {"missed": missed, "not_ready": [], "late_hours": 0.0, "late_minutes": 0, "pickup_at": None, "not_today": False}

    monkeypatch.setattr(wn, "_day", fake_day)
    monkeypatch.setattr(wn, "basis", lambda *a, **k: "x")
    pump = [opt("P", 100, t(12)), opt("Q", 200, t(11))]  # cost order: P first
    belt = [opt("R", 50, t(13)), opt("S", 80, t(11, 30))]  # cost order: R first, but R lands after 12:30
    out = wn.rank_by_day(RepairOrder(id=1, store_id=1), [pump, belt], db=None, now=t(10))
    assert [o["source"] for o in belt] == ["S", "R"]  # R would make Ken late whichever pump is chosen
    assert [o["source"] for o in pump] == ["P", "Q"]  # with S in, both pumps keep the promise: the cheaper one
    assert pump[0]["day"]["missed"] == [] and belt[1]["day"]["missed"] == ["Ken"]
    assert out["solved"] == len(set(solves)) == len(solves)  # one solve per distinct arrival, never repeated


def test_the_lending_risk_model_is_calibrated_and_beats_the_plain_past_record():
    from lend_risk.model import evaluate, fit, load, past_record

    h = load()
    assert h.days == 730 and len({k[0] for k in h.series}) == 3
    card = evaluate(h)
    assert card["brier_model"] < card["brier_past_record"]
    for band in card["calibration"]:
        if band["cases"] >= 200:
            assert abs(band["forecast"] - band["happened"]) < 0.06, band
    m = fit(h)
    # It found the taxi fleet at Westside: Ford brake rotors sell several times faster there
    assert m.rate[(3, "FRD-BR-2020")] > 4 * m.rate[(2, "FRD-BR-2020")]
    # and the Indian monsoon in brake demand
    assert m.season[("brake rotors", 7)] > m.season[("brake rotors", 12)]
    # Lending a last unit is riskier than lending one of three
    assert m.p_at_least((2, "TOY-WP-2021"), 1, date(2026, 12, 6), 3) > m.p_at_least((2, "TOY-WP-2021"), 3, date(2026, 12, 6), 3)
    short, windows = past_record(h, (3, "FRD-BR-2020"), 2, 3)
    assert windows == 365 and 0 < short < windows
