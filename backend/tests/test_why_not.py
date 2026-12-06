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
