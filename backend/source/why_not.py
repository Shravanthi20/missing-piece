"""
The source is chosen by the day it gives, and every source that lost says why.

For every way to get the part, the whole day is re-planned as if that source were chosen (the same
CP-SAT solver the live plan uses; nothing is saved). rank_by_day() then puts first the source whose
day has the fewest missed promises, then the fewest cars not ready today, then the fewest minutes
customers wait past their promised times, and only then the lowest total cost (source/options.py).
For a single missing part that makes source + schedule a joint optimum: every source is tried and
each one's day is solved, so #1 is the best (source, day) pair, not just the cheapest source.

Unknown delivery times are never guessed (those days can't be worked out) and a sister store that
would likely run short itself is never put above a safe source: both stay below, as the cost
ranking has them.

Several missing parts: each part's sources are compared with every other part held at its own #1
(the car can't start before the last part is in, so the day depends on the latest arrival). That
is repeated until no #1 changes: a coordinate search that settles on a fixed point, not a search
over every combination of sources.

why_not() gives each source that lost one sentence, from what its day would actually look like:

  * unsafe to lend        the sister store would likely run short itself (lend_risk/)
  * more promises missed  more customers whose car would be ready after the time they were promised
  * not ready today       a car that would no longer be done today
  * more waiting          customers wait longer past their promised times, or this car is ready later
  * higher cost           the same day for everyone, but it costs more

A source that costs less but lost is never described as costing more: its sentence says what its
day loses "even though it costs ₹X less".

One re-plan per distinct arrival time, shared: the days worked out while ranking are saved on the
plan's options with a fingerprint of what they depend on, and why_not() reuses them while the
fingerprint still matches, so the comparison costs no extra solver calls.
"""
import hashlib
import json
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

import clock
from models import Plan, RepairOrder, Stall, Technician
from money import inr
from replan.service import build, fmt, latest_schedule

_CACHE: Dict[Tuple, Tuple[float, Dict[str, Any]]] = {}
CACHE_SECONDS = 60
MIN_WAIT_H = 0.25  # under 15 minutes isn't "more waiting" (unless that is all a cheaper source lost on)


def _day(store_id: int, ro_id: int, arrival: Optional[datetime], now: datetime, db: Session) -> Dict[str, Any]:
    """The day as if the part arrived at `arrival`: promises missed, cars not ready today, minutes past
    the promise, this car's pickup. One CP-SAT solve (replan.service.build); nothing is saved."""
    plan = build(store_id, db, "preview: why not", now=now, focus_ro=ro_id, assume={ro_id: arrival})
    ids = {int(k) for k in plan["pickups"]} | {u["ro_id"] for u in plan["unscheduled"]}
    promised = {ro.id: (ro.promised_at, ro.customer_name) for ro in db.query(RepairOrder).filter(RepairOrder.id.in_(ids)).all()}
    out_today = {u["ro_id"] for u in plan["unscheduled"]}
    missed: List[str] = []
    not_ready: List[str] = []
    late_h = 0.0
    for rid in sorted(ids):
        due, name = promised.get(rid, (None, ""))
        if rid in out_today:
            missed.append(name)
            not_ready.append(name)
            continue
        at = datetime.fromisoformat(plan["pickups"][str(rid)])
        if due and at > due:
            missed.append(name)
            late_h += (at - due).total_seconds() / 3600
    own = plan["pickups"].get(str(ro_id))
    return {"missed": missed, "not_ready": not_ready, "late_hours": round(late_h, 2), "late_minutes": round(late_h * 60),
            "pickup_at": None if ro_id in out_today else own, "not_today": ro_id in out_today}


# ------------------------------------------------------------------ ranking by the real day

def _iso(t: Any) -> Optional[str]:
    return t.isoformat() if isinstance(t, datetime) else t


def _unsafe(o: Dict[str, Any]) -> bool:
    return bool((o.get("lend_risk") or {}).get("unsafe"))


def comparable(o: Dict[str, Any]) -> bool:
    """A source whose day decides the ranking: a known arrival time and safe to lend."""
    return o.get("eta_hours") is not None and o.get("arrives_at") is not None and not _unsafe(o)


def _late_minutes(d: Dict[str, Any]) -> int:
    return int(d.get("late_minutes", round(d.get("late_hours", 0.0) * 60)))


def day_score(d: Dict[str, Any]) -> Tuple[int, int, int]:
    """Smaller is a better day: promises missed, cars not ready today, minutes past the promise."""
    return len(d["missed"]), len(d.get("not_ready", [])), _late_minutes(d)


def _order(options: List[Dict[str, Any]], day_of) -> List[Dict[str, Any]]:
    """Safe sources with a known arrival by their day, then cost and the usual tie-breakers; the rest
    (unsafe to lend, no delivery time) after them in the cost ranking's order."""
    known = [o for o in options if comparable(o)]
    days = {id(o): day_of(o) for o in known}
    if any(d is None for d in days.values()):
        return list(options)  # some day can't be worked out (another part has no delivery time): cost order
    known.sort(key=lambda o: (day_score(days[id(o)]), o["total"], o.get("eta_hours") or 0.0, o["is_alternative"], o["source"]))
    return known + [o for o in options if not comparable(o)]


def basis(store_id: int, groups: List[List[Dict[str, Any]]], now: datetime, db: Session) -> str:
    """
    A fingerprint of what the days depend on: the shop time (to the minute), the live schedule, each
    source's arrival, and today's cars, stalls and technicians at the store. Days saved with the same
    fingerprint are reused instead of solved again.
    """
    latest = latest_schedule(store_id, db)
    ros = (db.query(RepairOrder).filter(RepairOrder.store_id == store_id, RepairOrder.scheduled_date == now.date())
           .order_by(RepairOrder.id).all())
    stalls = db.query(Stall).filter(Stall.ro_id.in_([r.id for r in ros])).order_by(Stall.id).all() if ros else []
    techs = db.query(Technician).filter(Technician.store_id == store_id).order_by(Technician.id).all()
    raw = [
        now.isoformat(), latest.id if latest else None,
        # sorted: the same sources in a new order (after ranking) are the same inputs
        [sorted((o.get("order_key") or "", o.get("total"), _iso(o.get("arrives_at")) or "", _unsafe(o)) for o in g) for g in groups],
        [(r.id, r.status, r.tech_id, r.bay_id, _iso(r.promised_at), _iso(r.starts_at), r.duration_minutes, r.job_type) for r in ros],
        [(s.id, s.ro_id, s.status, s.missing, s.held, len(s.notes or [])) for s in stalls],
        [(t.id, t.available) for t in techs],
    ]
    return hashlib.sha1(json.dumps(raw, default=str).encode()).hexdigest()


def rank_by_day(ro: RepairOrder, groups: List[List[Dict[str, Any]]], db: Session,
                previous: Optional[List[Dict[str, Any]]] = None, now: Optional[datetime] = None) -> Dict[str, Any]:
    """
    Re-order each part's sources (lists already in cost order, options.rank) by the day each one
    gives, in place, and put that day on every option whose day can be worked out (o["day"]).

    For one missing part this is the joint optimum of source and schedule: every source's day is
    solved by CP-SAT and the best day wins, cost breaking ties. Several parts: each part's sources
    are compared with the others held at their #1, repeated until no #1 changes.

    `previous` (the plan's saved groups) lends its days when its fingerprint matches, so a screen
    refresh doesn't solve again. Returns {"basis": that fingerprint, "solved": solver calls made}.
    """
    now = now or clock.now()
    live = [g for g in groups if g]
    key = basis(ro.store_id, live, now, db)
    saved: Dict[str, Dict[str, Any]] = {}
    for g in previous or []:
        if isinstance(g, dict) and g.get("day_basis") == key:
            saved.update({o["order_key"]: o["day"] for o in g.get("options", []) if o.get("day") and o.get("order_key")})

    days: Dict[str, Dict[str, Any]] = {}
    solved = 0

    def day_at(when: str) -> Dict[str, Any]:
        nonlocal solved
        if when not in days:
            days[when] = _day(ro.store_id, ro.id, datetime.fromisoformat(when), now, db)
            solved += 1
        return days[when]

    def when_for(gi: int, o: Dict[str, Any]) -> Optional[str]:
        times = [_iso(o.get("arrives_at")) if i == gi else _iso(g[0].get("arrives_at")) for i, g in enumerate(live)]
        return None if any(t is None for t in times) else max(times)

    def day_for(gi: int, o: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        when = when_for(gi, o)
        if when is None:
            return None
        if saved and o.get("order_key") in saved:
            return saved[o["order_key"]]
        return day_at(when)

    if saved and all(o.get("order_key") in saved for gi, g in enumerate(live) for o in g if when_for(gi, o)):
        # The same inputs as last time: the same days (the saved order is already the fixed point)
        for gi, g in enumerate(live):
            g[:] = _order(g, lambda o, gi=gi: day_for(gi, o))
    else:
        saved = {}
        for _ in range(len(live) + 2):  # one pass settles a single part; a few more settle several
            tops = [g[0]["order_key"] for g in live]
            for gi, g in enumerate(live):
                g[:] = _order(g, lambda o, gi=gi: day_for(gi, o))
            if [g[0]["order_key"] for g in live] == tops:
                break
    for gi, g in enumerate(live):
        for o in g:
            d = day_for(gi, o)
            if d is not None:
                o["day"] = d
            else:
                o.pop("day", None)
    return {"basis": key, "solved": solved}


# ------------------------------------------------------------------ why each one lost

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


def _and_cost(extra: float, more: str = " and costs") -> str:
    """How the cost compares, as the end of a sentence about what the day loses: never "more" when it's less."""
    if extra > 0:
        return f"{more} {inr(extra)} more."
    if extra < 0:
        return f", even though it costs {inr(-extra)} less."
    return "."


def sentence(o: Dict[str, Any], d: Dict[str, Any], top: Dict[str, Any], w: Dict[str, Any], customer: str) -> Tuple[str, str]:
    """(why, kind) for a source that ranked below #1. `d` is its day, `w` the day #1 gives."""
    risk = o.get("lend_risk") or {}
    if risk.get("unsafe"):
        who = o["source"].split(" - ")[0]
        return (f"Unsafe to lend: model {round(risk['p'] * 100)}% chance {who} runs short itself before its next delivery. "
                f"Last year: {risk['past_short']} of {risk['past_windows']} spells ran short."), "unsafe"
    extra_cost = round(o["total"] - top["total"], 2)
    if not d["pickup_at"] and not d["not_today"]:  # the car isn't on today's plan: only cost can be compared
        if extra_cost > 0:
            return f"Costs {inr(extra_cost)} more; this car isn't on today's plan, so only cost is compared.", "cost"
        if extra_cost < 0:
            return (f"Costs {inr(-extra_cost)} less, but this car isn't on today's plan, so the days can't be compared: "
                    "refresh the options."), "cost"
        return "Ties with #1 on cost; this car isn't on today's plan.", "tie"
    more = [n for n in d["missed"] if n not in w["missed"]]
    fewer = [n for n in w["missed"] if n not in d["missed"]]
    if len(d["missed"]) > len(w["missed"]):
        n = len(d["missed"]) - len(w["missed"])
        return (f"Misses {n} more promised pickup{'s' if n > 1 else ''} today ({_names(more)})" + _and_cost(extra_cost)), "promises"
    if len(d["missed"]) < len(w["missed"]):
        # #1 is chosen by the day, so this only shows when the comparison is out of date
        n = len(w["missed"]) - len(d["missed"])
        if extra_cost > 0:
            return (f"Would keep {n} more promise{'s' if n > 1 else ''} ({_names(fewer)}), but costs {inr(extra_cost)} more: "
                    f"worth a look."), "better_promises"
        return (f"Would keep {n} more promise{'s' if n > 1 else ''} ({_names(fewer)})"
                + (f" and costs {inr(-extra_cost)} less" if extra_cost < 0 else " at the same cost")
                + ": refresh the options to re-rank."), "better_promises"
    not_ready = [n for n in d.get("not_ready", []) if n not in w.get("not_ready", [])]
    if (d["not_today"] and not w["not_today"]) or len(d.get("not_ready", [])) > len(w.get("not_ready", [])):
        who = customer if d["not_today"] and not w["not_today"] else _names(not_ready) or "another customer"
        return (f"{who}'s car would not be ready today" + _and_cost(extra_cost, ", and it costs")), "waiting"
    longer = (_late_minutes(d) - _late_minutes(w)) / 60
    # A source that costs less lost only on its day, so any extra waiting is the reason and is said
    if longer >= MIN_WAIT_H or (extra_cost < 0 and longer > 0):
        return (f"Customers would wait {_hours(longer)} longer past their promised times" + _and_cost(extra_cost, ", and it costs")), "waiting"
    if d["pickup_at"] and w["pickup_at"]:
        later = (datetime.fromisoformat(d["pickup_at"]) - datetime.fromisoformat(w["pickup_at"])).total_seconds() / 3600
        if later >= MIN_WAIT_H:
            return (f"{customer}'s car would be ready at {fmt(datetime.fromisoformat(d['pickup_at']))} instead of "
                    f"{fmt(datetime.fromisoformat(w['pickup_at']))}" + _and_cost(extra_cost, ", and it costs")), "waiting"
    if extra_cost > 0:
        return f"The same day for every customer, but it costs {inr(extra_cost)} more.", "cost"
    if extra_cost < 0:
        return (f"The same day for every customer and it costs {inr(-extra_cost)} less: "
                "refresh the options to re-rank."), "tie"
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
    # The days the ranking already worked out, while what they depend on is unchanged
    fresh = bool(groups) and basis(ro.store_id, [g["options"] for g in groups], now, db) == groups[0].get("day_basis")
    top_arrival = {gi: g["options"][0].get("arrives_at") for gi, g in enumerate(groups)}
    days: Dict[Optional[str], Dict[str, Any]] = {}
    solved = 0

    def day_for(gi: int, o: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        nonlocal solved
        times = [o.get("arrives_at") if i == gi else top_arrival[i] for i in range(len(groups))]
        if any(t is None for t in times):
            return None  # an unknown delivery time: the day can't be worked out
        when = max(times)
        if when not in days:
            if fresh and o.get("day"):
                days[when] = o["day"]
            else:
                days[when] = _day(ro.store_id, ro.id, datetime.fromisoformat(when), now, db)
                solved += 1
        return days[when]

    parts = []
    for gi, g in enumerate(groups):
        top = g["options"][0]
        w = day_for(gi, top)
        rows = []
        for o in g["options"]:
            d = day_for(gi, o)
            row = {"order_key": o["order_key"], "rank": o["rank"], "source": o["source"], "total": o["total"],
                   "lend_risk": o.get("lend_risk"), "day": d,
                   # How the total was made: part, delivery, idle bay hours, loaner (the "How we got" breakdown)
                   "math": {k: o.get(k) for k in ("source_type", "part_cost", "delivery_cost", "eta_hours", "arrives_at",
                                                  "idle_bay_cost", "wait_cost", "total_known", "risk_cost",
                                                  "quoted_eta_hours", "rush_fee")}}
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
    # replans: distinct days compared (one per arrival time); solved: how many of those were solved
    # just now rather than taken from the ranking that chose #1
    out = {"plan_id": plan.id, "ro_id": ro.id, "parts": parts, "replans": len(days), "solved": solved,
           "ms": round((time.monotonic() - t0) * 1000)}
    _CACHE[key] = (time.monotonic(), out)
    return out
