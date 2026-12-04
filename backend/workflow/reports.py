"""
The manager's reports: what happened at the store over the last 30 days.

Days before today come from ops_events (seeded with a month of realistic history so the demo
has something to show); today comes from the live tables: stalls opened, plans approved (by the
agent or a manager), parts borrowed from or lent to a sister store, requests rejected, customers
who asked for a person. So anything done in the demo shows up in today's bar straight away.
"""
import random
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from typing import Any, Dict, List

from sqlalchemy.orm import Session

import clock
from models import ApprovalRequest, Escalation, OpsEvent, Part, Plan, RepairOrder, Stall, Store

KINDS = ("stockout", "borrowed", "lent", "supplier_order", "auto_approved", "manager_approved", "rejected", "escalation")
CATEGORY_WEIGHTS = {  # how often each part runs out (brakes and batteries most)
    "brake pads": 9, "battery": 7, "brake rotors": 6, "oil filter": 5, "water pump": 4,
    "alternator": 3, "strut assembly": 2, "engine oil": 2,
}
STORE_BUSYNESS = {1: 1.0, 2: 0.75, 3: 0.55}


def seed_history(db: Session, days: int = 30) -> None:
    """A month of history before today, for every store. Deterministic; skipped if present."""
    if db.query(OpsEvent).first() is not None:
        return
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
    db.add_all(rows)
    db.commit()


def _today(store_id: int, db: Session) -> List[Dict[str, Any]]:
    """Today's events at this store, read from the live tables."""
    now = clock.now()
    # created_at is real UTC time while the shop clock may be shifted for the demo: go back as far as the shop day has run
    start = datetime.utcnow() - (now - datetime(now.year, now.month, now.day))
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
        if e.opened_at and e.opened_at.date() == now.date():
            out.append({"kind": "escalation"})
    return out


def report(store_id: int, db: Session, days: int = 30) -> Dict[str, Any]:
    seed_history(db)
    today = clock.now().date()
    first = today - timedelta(days=days - 1)
    stores = {s.id: s.name.split(" - ")[0] for s in db.query(Store).all()}
    events = [{"day": e.day, "kind": e.kind, "category": e.category, "other_store_id": e.other_store_id, "minutes": e.minutes}
              for e in db.query(OpsEvent).filter(OpsEvent.store_id == store_id, OpsEvent.day >= first, OpsEvent.day < today).all()]
    events += [{"day": today, **e} for e in _today(store_id, db)]

    daily: Dict[date, Counter] = defaultdict(Counter)
    for e in events:
        daily[e["day"]][e["kind"]] += 1
    series = []
    for i in range(days):
        d = first + timedelta(days=i)
        c = daily.get(d, Counter())
        series.append({"day": d.isoformat(), "today": d == today, **{k: c.get(k, 0) for k in KINDS}})

    totals = Counter(e["kind"] for e in events)
    top = Counter(e["category"] for e in events if e["kind"] == "stockout" and e["category"])
    partners: Dict[int, Counter] = defaultdict(Counter)
    for e in events:
        if e["kind"] in ("borrowed", "lent") and e.get("other_store_id"):
            partners[e["other_store_id"]][e["kind"]] += 1
    mins = [e["minutes"] for e in events if e.get("minutes")]
    decided = totals["auto_approved"] + totals["manager_approved"] + totals["rejected"]
    return {
        "store": stores.get(store_id, f"Store {store_id}"),
        "days": days,
        "from": first.isoformat(),
        "to": today.isoformat(),
        "daily": series,
        "totals": {k: totals.get(k, 0) for k in KINDS},
        "auto_share": round(totals["auto_approved"] / decided, 3) if decided else None,
        "avg_minutes_to_part": round(sum(mins) / len(mins), 1) if mins else None,
        "top_out_of_stock": [{"category": c, "count": n} for c, n in top.most_common(8)],
        "borrowing": [{"store": stores.get(s, f"Store {s}"), "borrowed": c["borrowed"], "lent": c["lent"]}
                      for s, c in sorted(partners.items())],
    }
