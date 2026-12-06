"""
Why not the other sources? For every way to get the part, the whole day is re-planned as if that
source were chosen (the same solver the live plan uses; nothing is saved), and each source that
lost gets one sentence on why, from what that day would actually look like:

  * unsafe to lend      the sister store would likely run short itself (lend_risk/)
  * more promises missed  more customers whose car would be ready after the time they were promised
  * more waiting        customers wait longer past their promised times, or this car is ready later
  * higher cost         the same day for everyone, but it costs more

If a lower-ranked source would in fact keep more promises than #1, it says so plainly: the
ranking is by cost and the manager should see what that cost buys.
"""
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

import clock
from models import Plan, RepairOrder, Stall
from money import inr
from replan.service import build, fmt, latest_schedule

_CACHE: Dict[Tuple, Tuple[float, Dict[str, Any]]] = {}
CACHE_SECONDS = 60
MIN_WAIT_H = 0.25  # under 15 minutes isn't "more waiting"


def _day(store_id: int, ro_id: int, arrival: Optional[datetime], now: datetime, db: Session) -> Dict[str, Any]:
    """The day as if the part arrived at `arrival`: promises missed, hours late, this car's pickup."""
    plan = build(store_id, db, "preview: why not", now=now, focus_ro=ro_id, assume={ro_id: arrival})
    ids = {int(k) for k in plan["pickups"]} | {u["ro_id"] for u in plan["unscheduled"]}
    promised = {ro.id: (ro.promised_at, ro.customer_name) for ro in db.query(RepairOrder).filter(RepairOrder.id.in_(ids)).all()}
    out_today = {u["ro_id"] for u in plan["unscheduled"]}
    missed: List[str] = []
    late_h = 0.0
    for rid in sorted(ids):
        due, name = promised.get(rid, (None, ""))
        if rid in out_today:
            missed.append(name)
            continue
        at = datetime.fromisoformat(plan["pickups"][str(rid)])
        if due and at > due:
            missed.append(name)
            late_h += (at - due).total_seconds() / 3600
    own = plan["pickups"].get(str(ro_id))
    return {"missed": missed, "late_hours": round(late_h, 2), "pickup_at": None if ro_id in out_today else own,
            "not_today": ro_id in out_today}


def _hours(h: float) -> str:
    m = round(h * 60)
    if m < 1:
        return "under a minute"
    if m < 60:
        return "1 minute" if m == 1 else f"{m} minutes"
    return f"{m // 60} h {m % 60:02d} min" if m % 60 else f"{m // 60} hours" if m >= 120 else "1 hour"


def _names(people: List[str]) -> str:
    people = [p for p in people if p]
    if len(people) <= 2:
        return " and ".join(people)
    return ", ".join(people[:2]) + f" and {len(people) - 2} more"


def sentence(o: Dict[str, Any], d: Dict[str, Any], top: Dict[str, Any], w: Dict[str, Any], customer: str) -> Tuple[str, str]:
    """(why, kind) for a source that ranked below #1."""
    risk = o.get("lend_risk") or {}
    if risk.get("unsafe"):
        who = o["source"].split(" - ")[0]
        return (f"Unsafe to lend: model {round(risk['p'] * 100)}% chance {who} runs short itself before its next delivery. "
                f"Last year: {risk['past_short']} of {risk['past_windows']} spells ran short."), "unsafe"
    extra_cost = round(o["total"] - top["total"], 2)
    if not d["pickup_at"] and not d["not_today"]:  # the car isn't on today's plan: only cost can be compared
        return (f"Costs {inr(extra_cost)} more; this car isn't on today's plan, so only cost is compared."
                if extra_cost > 0 else "Ties with #1 on cost; this car isn't on today's plan."), "cost"
    more = [n for n in d["missed"] if n not in w["missed"]]
    fewer = [n for n in w["missed"] if n not in d["missed"]]
    if len(d["missed"]) > len(w["missed"]):
        n = len(d["missed"]) - len(w["missed"])
        return (f"Misses {n} more promised pickup{'s' if n > 1 else ''} today ({_names(more)})"
                + (f" and costs {inr(extra_cost)} more." if extra_cost > 0 else ".")), "promises"
    if len(d["missed"]) < len(w["missed"]):
        n = len(w["missed"]) - len(d["missed"])
        return (f"Would keep {n} more promise{'s' if n > 1 else ''} ({_names(fewer)}), but costs {inr(extra_cost)} more: "
                f"worth a look."), "better_promises"
    if d["not_today"] and not w["not_today"]:
        return f"{customer}'s car would not be ready today.", "waiting"
    if d["late_hours"] - w["late_hours"] >= MIN_WAIT_H:
        return (f"Customers would wait {_hours(d['late_hours'] - w['late_hours'])} longer past their promised times"
                + (f", and it costs {inr(extra_cost)} more." if extra_cost > 0 else ".")), "waiting"
    if d["pickup_at"] and w["pickup_at"]:
        later = (datetime.fromisoformat(d["pickup_at"]) - datetime.fromisoformat(w["pickup_at"])).total_seconds() / 3600
        if later >= MIN_WAIT_H:
            return (f"{customer}'s car would be ready at {fmt(datetime.fromisoformat(d['pickup_at']))} instead of "
                    f"{fmt(datetime.fromisoformat(w['pickup_at']))}"
                    + (f", and it costs {inr(extra_cost)} more." if extra_cost > 0 else ".")), "waiting"
    if extra_cost > 0:
        return f"The same day for every customer, but it costs {inr(extra_cost)} more.", "cost"
    return "Ties with #1 on promises, waiting and cost.", "tie"


def why_not(plan: Plan, db: Session) -> Dict[str, Any]:
    """For each missing part: every source's day, and one sentence on why each one below #1 lost."""
    ro = db.query(RepairOrder).filter(RepairOrder.id == plan.ro_id).first()
    stall = db.query(Stall).filter(Stall.ro_id == plan.ro_id, Stall.status == "open").order_by(Stall.id.desc()).first()
    missing = set(stall.missing or []) if stall else set()
    groups = [g for g in (plan.options or []) if g.get("part_no") in missing and g["options"]]
    latest = latest_schedule(ro.store_id, db)
    key = (plan.id, latest.id if latest else None, tuple((o["order_key"], o["total"]) for g in groups for o in g["options"]))
    hit = _CACHE.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]

    now = clock.now()
    t0 = time.monotonic()
    top_arrival = {gi: g["options"][0].get("arrives_at") for gi, g in enumerate(groups)}
    days: Dict[Optional[str], Dict[str, Any]] = {}

    def day_for(gi: int, arrives: Optional[str]) -> Optional[Dict[str, Any]]:
        times = [arrives if i == gi else top_arrival[i] for i in range(len(groups))]
        if any(t is None for t in times):
            return None  # an unknown delivery time: the day can't be worked out
        when = max(times)
        if when not in days:
            days[when] = _day(ro.store_id, ro.id, datetime.fromisoformat(when), now, db)
        return days[when]

    parts = []
    for gi, g in enumerate(groups):
        top = g["options"][0]
        w = day_for(gi, top.get("arrives_at"))
        rows = []
        for o in g["options"]:
            d = day_for(gi, o.get("arrives_at"))
            row = {"order_key": o["order_key"], "rank": o["rank"], "source": o["source"], "total": o["total"],
                   "lend_risk": o.get("lend_risk"), "day": d,
                   # How the total was made: part, delivery, idle bay hours, loaner (the "How we got" breakdown)
                   "math": {k: o.get(k) for k in ("source_type", "part_cost", "delivery_cost", "eta_hours", "arrives_at",
                                                  "idle_bay_cost", "wait_cost", "total_known")}}
            if d is None:
                row["why"], row["kind"] = ("No delivery time yet, so its effect on the day can't be worked out until "
                                           "someone calls the supplier."), "unknown"
            elif o is top:
                row["why"], row["kind"] = None, "chosen"
            elif w is None:
                row["why"], row["kind"] = "#1 has no delivery time yet, so the days can't be compared.", "unknown"
            else:
                row["why"], row["kind"] = sentence(o, d, top, w, ro.customer_name)
            rows.append(row)
        parts.append({"part_no": g["part_no"], "category": g.get("category"), "part_name": g.get("part_name"), "options": rows})
    db.rollback()  # previews never change anything
    out = {"plan_id": plan.id, "ro_id": ro.id, "parts": parts, "replans": len(days),
           "ms": round((time.monotonic() - t0) * 1000)}
    _CACHE[key] = (time.monotonic(), out)
    return out
