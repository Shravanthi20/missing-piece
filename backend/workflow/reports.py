"""
The manager's reports: what happened at a store over the last 7, 30 or 90 days, against the
period before.

Days before today come from ops_events (seeded with half a year of realistic history so the demo
has something to show); today comes from the live tables: stalls opened, plans approved (by the
agent or a manager), parts borrowed from or lent to a sister store, requests rejected, customers
who asked for a person, cars ready by their promised time. So anything done in the demo shows
up in today's numbers straight away.

Money and idle hours saved per stall come from the scenario simulation (scripts/scenarios.py):
each past stall is matched to one of its scenarios, chosen by the event's id, and saves what that
scenario saved against the usual way (idle bay hours and total cost). Today's stalls use the
average saving per stall.
"""
import json
import os
import random
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

import clock
from config import settings
from money import inr
from models import ApprovalRequest, Escalation, OpsEvent, Part, Plan, RepairOrder, Stall, Store

KINDS = ("stockout", "borrowed", "lent", "supplier_order", "auto_approved", "manager_approved", "rejected", "escalation",
         "promise_kept", "promise_missed")
HISTORY_DAYS = 180  # 90 days shown, and the 90 before them to compare against
PROMISE_RATE = 0.93  # share of jobs ready by the promised time (the simulation's Missing Piece figure)
_SIM = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts", "scenario_results.json")


def _savings() -> List[Dict[str, float]]:
    """Per simulated stall: idle bay hours and rupees saved against the usual way."""
    try:
        with open(_SIM) as f:
            rows = json.load(f)["per_scenario"]
        return [{"hours": max(0.0, r["usual_idle_h"] - r["mp_idle_h"]), "rupees": max(0.0, r["usual_cost"] - r["mp_cost"])} for r in rows]
    except (OSError, KeyError, ValueError):
        return [{"hours": 4.5, "rupees": 13300.0}]
CATEGORY_WEIGHTS = {  # how often each part runs out (brakes and batteries most)
    "brake pads": 9, "battery": 7, "brake rotors": 6, "oil filter": 5, "water pump": 4,
    "alternator": 3, "strut assembly": 2, "engine oil": 2,
}
STORE_BUSYNESS = {1: 1.0, 2: 0.75, 3: 0.55}


def seed_history(db: Session, days: int = HISTORY_DAYS) -> None:
    """Half a year of history before today, for every store. Deterministic; skipped if present,
    redone if what's there is older-style history that doesn't reach back far enough."""
    from sqlalchemy import func

    oldest = db.query(func.min(OpsEvent.day)).scalar()
    if oldest is not None and oldest <= clock.now().date() - timedelta(days=days):
        return
    if oldest is not None:
        db.query(OpsEvent).delete()
    rng = random.Random(2024)
    today = clock.now().date()
    cats, weights = zip(*CATEGORY_WEIGHTS.items())
    rows: List[OpsEvent] = []
    for back in range(days, 0, -1):
        day = today - timedelta(days=back)
        weekend = day.weekday() >= 5
        for store_id, busy in STORE_BUSYNESS.items():
            n = max(0, round(rng.gauss(3.2 * busy * (0.6 if weekend else 1.0), 1.1)))
            for _ in range(n):
                cat = rng.choices(cats, weights)[0]
                minutes = max(4.0, rng.gauss(14, 6))
                rows.append(OpsEvent(day=day, store_id=store_id, kind="stockout", category=cat, minutes=round(minutes, 1)))
                others = [s for s in STORE_BUSYNESS if s != store_id]
                if rng.random() < 0.55:  # a sister store had it
                    other = rng.choice(others)
                    rows.append(OpsEvent(day=day, store_id=store_id, kind="borrowed", category=cat, other_store_id=other))
                    rows.append(OpsEvent(day=day, store_id=other, kind="lent", category=cat, other_store_id=store_id))
                else:
                    rows.append(OpsEvent(day=day, store_id=store_id, kind="supplier_order", category=cat))
                r = rng.random()
                kind = "auto_approved" if r < 0.68 else "manager_approved" if r < 0.94 else "rejected"
                rows.append(OpsEvent(day=day, store_id=store_id, kind=kind, category=cat))
            if rng.random() < 0.22 * busy:
                rows.append(OpsEvent(day=day, store_id=store_id, kind="escalation"))
            # Every job that day: ready by the promised time or not (the rate creeps up as the agent settles in)
            rate = PROMISE_RATE - 0.04 * (back / days)
            for _ in range(round(10 * busy * (0.6 if weekend else 1.0))):
                rows.append(OpsEvent(day=day, store_id=store_id, kind="promise_kept" if rng.random() < rate else "promise_missed"))
    db.add_all(rows)
    db.commit()


def _today(store_id: int, db: Session) -> List[Dict[str, Any]]:
    """Today's events at this store, read from the live tables."""
    now = clock.now()
    # created_at is real UTC time; the shop day starts at the store's midnight (demo shift included)
    start = clock.day_start_utc()
    ros = {r.id: r for r in db.query(RepairOrder).filter(RepairOrder.scheduled_date == now.date()).all()}
    cat_of = {p.part_no: p.category for p in db.query(Part).all()}
    out: List[Dict[str, Any]] = []
    for s in db.query(Stall).filter(Stall.created_at >= start).all():
        ro = ros.get(s.ro_id)
        if not ro or s.status == "dismissed":
            continue
        if ro.store_id == store_id:
            out += [{"kind": "stockout", "category": cat_of.get(p)} for p in s.missing or []]
    for plan in db.query(Plan).filter(Plan.status == "approved", Plan.created_at >= start).all():
        ro = ros.get(plan.ro_id)
        if not ro:
            continue
        chosen = plan.chosen_option or {}
        by_agent = str(chosen.get("approved_by", "")).startswith("Missing Piece")
        for o in chosen.get("options", []):
            cat = cat_of.get(o.get("part_no"))
            if ro.store_id == store_id:
                out.append({"kind": "auto_approved" if by_agent else "manager_approved", "category": cat})
                if o.get("source_type") == "sister_store":
                    out.append({"kind": "borrowed", "category": cat, "other_store_id": o.get("source_id")})
                elif o.get("source_type") == "supplier":
                    out.append({"kind": "supplier_order", "category": cat})
            elif o.get("source_type") == "sister_store" and o.get("source_id") == store_id:
                out.append({"kind": "lent", "category": cat, "other_store_id": ro.store_id})
    for r in db.query(ApprovalRequest).filter(ApprovalRequest.status == "rejected", ApprovalRequest.kind == "plan",
                                              ApprovalRequest.store_id == store_id, ApprovalRequest.created_at >= start).all():
        out.append({"kind": "rejected", "category": cat_of.get(r.part_no)})
    for e in db.query(Escalation).filter(Escalation.store_id == store_id).all():
        if e.opened_at and clock.from_utc(e.opened_at).date() == now.date():
            out.append({"kind": "escalation"})
    # Minutes from the technician's note to an approved plan, for today's stalls
    for s in db.query(Stall).filter(Stall.created_at >= start, Stall.status.in_(("sourced", "resolved"))).all():
        ro = ros.get(s.ro_id)
        plan = db.query(Plan).filter(Plan.ro_id == s.ro_id, Plan.created_at >= s.created_at).order_by(Plan.id).first()
        if ro and ro.store_id == store_id and plan:
            out.append({"kind": "planned", "minutes": max(0.1, (plan.created_at - s.created_at).total_seconds() / 60)})
    # Cars that are ready (or planned to be) by their promised time
    from replan.service import latest_schedule

    live = latest_schedule(store_id, db)
    pickups = (live.schedule.get("pickups", {}) if live else {}) or {}
    for ro in ros.values():
        if ro.store_id != store_id:
            continue
        at = pickups.get(str(ro.id))
        late = bool(at and ro.promised_at and datetime.fromisoformat(at) > ro.promised_at)
        out.append({"kind": "promise_missed" if late else "promise_kept"})
    return out


def _window(events: List[Dict[str, Any]], saving: List[Dict[str, float]]) -> Dict[str, Any]:
    """The headline numbers for one period."""
    totals = Counter(e["kind"] for e in events)
    solved = totals["borrowed"] + totals["supplier_order"]
    hours = sum(e["saved_h"] for e in events if e["kind"] == "stockout")
    rupees = sum(e["saved_r"] for e in events if e["kind"] == "stockout")
    mins = [e["minutes"] for e in events if e.get("minutes")]
    jobs = totals["promise_kept"] + totals["promise_missed"]
    return {
        "stalls": totals["stockout"],
        "resolved": solved,
        "idle_hours_saved": round(hours, 1),
        "rupees_saved": round(rupees),
        "promises_kept": round(totals["promise_kept"] / jobs, 3) if jobs else None,
        "avg_minutes_to_plan": round(sum(mins) / len(mins), 1) if mins else None,
    }


def report(store_id: int, db: Session, days: int = 30) -> Dict[str, Any]:
    seed_history(db)
    today = clock.now().date()
    first = today - timedelta(days=days - 1)
    before = first - timedelta(days=days)
    stores = {s.id: s.name.split(" - ")[0] for s in db.query(Store).all()}
    saving = _savings()
    avg = {"hours": sum(x["hours"] for x in saving) / len(saving), "rupees": sum(x["rupees"] for x in saving) / len(saving)}

    def row(e: OpsEvent) -> Dict[str, Any]:
        pick = saving[e.id % len(saving)]
        return {"day": e.day, "kind": e.kind, "category": e.category, "other_store_id": e.other_store_id,
                "minutes": e.minutes, "saved_h": pick["hours"], "saved_r": pick["rupees"]}

    rows = [row(e) for e in db.query(OpsEvent).filter(OpsEvent.store_id == store_id, OpsEvent.day >= before, OpsEvent.day < today).all()]
    events = [e for e in rows if e["day"] >= first]
    previous = [e for e in rows if e["day"] < first]
    have_previous = db.query(OpsEvent).filter(OpsEvent.store_id == store_id, OpsEvent.day < first).first() is not None
    events += [{"day": today, "saved_h": avg["hours"], "saved_r": avg["rupees"], **e} for e in _today(store_id, db)]

    daily: Dict[date, Counter] = defaultdict(Counter)
    hours_by_day: Dict[date, float] = defaultdict(float)
    rupees_by_day: Dict[date, float] = defaultdict(float)
    for e in events:
        daily[e["day"]][e["kind"]] += 1
        if e["kind"] == "stockout":
            hours_by_day[e["day"]] += e["saved_h"]
            rupees_by_day[e["day"]] += e["saved_r"]
    series = []
    for i in range(days):
        d = first + timedelta(days=i)
        c = daily.get(d, Counter())
        solved = c.get("borrowed", 0) + c.get("supplier_order", 0)
        series.append({"day": d.isoformat(), "today": d == today, **{k: c.get(k, 0) for k in KINDS},
                       "open": max(0, c.get("stockout", 0) - solved), "idle_hours_saved": round(hours_by_day.get(d, 0.0), 1),
                       "rupees_saved": round(rupees_by_day.get(d, 0.0))})

    totals = Counter(e["kind"] for e in events)
    top: Counter = Counter()
    top_rupees: Dict[str, float] = defaultdict(float)
    for e in events:
        if e["kind"] == "stockout" and e["category"]:
            top[e["category"]] += 1
            top_rupees[e["category"]] += e["saved_r"]
    partners: Dict[int, Counter] = defaultdict(Counter)
    for e in events:
        if e["kind"] in ("borrowed", "lent") and e.get("other_store_id"):
            partners[e["other_store_id"]][e["kind"]] += 1
    mins = [e["minutes"] for e in events if e.get("minutes")]
    decided = totals["auto_approved"] + totals["manager_approved"] + totals["rejected"]
    return {
        "store_id": store_id,
        "store": stores.get(store_id, f"Store {store_id}"),
        "stores": [{"id": i, "name": n} for i, n in sorted(stores.items())],
        "days": days,
        "from": first.isoformat(),
        "to": today.isoformat(),
        "daily": series,
        "totals": {k: totals.get(k, 0) for k in KINDS},
        "kpis": _window(events, saving),
        "previous": _window(previous, saving) if have_previous else None,
        "saving_avg": {"hours": round(avg["hours"], 2), "rupees": round(avg["rupees"]), "scenarios": len(saving)},
        "bay_hour_inr": settings.IDLE_BAY_COST_PER_HOUR,
        "loaner_inr": settings.LOANER_CAR_COST,
        "saving_basis": (f"Per stall, what the matching scenario in the {len(saving)}-stall simulation saved against the usual way: "
                         f"on average {avg['hours']:.1f} idle bay hours and {inr(avg['rupees'])}."),
        "auto_share": round(totals["auto_approved"] / decided, 3) if decided else None,
        "avg_minutes_to_part": round(sum(mins) / len(mins), 1) if mins else None,
        "top_out_of_stock": [{"category": c, "count": n, "rupees_saved": round(top_rupees[c])} for c, n in top.most_common(8)],
        "borrowing": [{"store": stores.get(s, f"Store {s}"), "borrowed": c["borrowed"], "lent": c["lent"]}
                      for s, c in sorted(partners.items())],
    }
