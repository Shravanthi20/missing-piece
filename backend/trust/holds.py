"""
New work waits for the customer before anything is shipped or ordered.

When the technician finds a repair the customer didn't book (Sarah's water pump on a brake
job), approval comes in two steps:

  1. The manager approves the offer: the part is HELD (a sister store's unit is set aside, but
     not shipped; no supplier order is placed) and the customer is asked.
  2. The customer approves the work: only then does the transfer ship or the order go in, and
     the plan is applied for real.

So a part is never bought for a repair the customer then declines. If she says "Not now" the
hold is released; if she doesn't answer, she is reminded, the manager gets a call task, and the
hold is released after APPROVAL_RELEASE_MINUTES so another bay can use the part.

Parts for work the customer already agreed to (pads for the brake job she booked), or after she
tapped Approve in the app, are ordered straight away.
"""
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

import clock
from models import Part, Plan, RepairOrder, Reservation
from trust.audit import AGENT, audit
from money import inr


def new_work(ro: RepairOrder, part_nos: List[str], db) -> List[str]:
    """The categories among these parts that aren't part of the job the customer booked."""
    from spot.parts_map import parts_for_job

    booked = {c.lower() for c in parts_for_job(ro.job_type, db=db)}
    cats = {p.category for p in db.query(Part).filter(Part.part_no.in_(part_nos)).all()}
    return sorted(c for c in cats if c.lower() not in booked)


def agreed(ro_id: int, db) -> set:
    """The found repairs (part categories) the customer tapped Approve for. A yes is for those, not for later finds."""
    import json

    from trust.translate import _get

    raw = _get(f"repair_ok_parts:{ro_id}", db)
    return set(json.loads(raw)) if raw else set()


def agree(ro_id: int, categories: List[str], db) -> None:
    import json

    from trust.translate import _set

    _set(f"repair_ok_parts:{ro_id}", json.dumps(sorted(agreed(ro_id, db) | set(categories))), db)
    db.flush()


def asking(ro: RepairOrder, db) -> List[str]:
    """New work on the job that the customer hasn't answered yet (neither approved nor declined)."""
    from trust.deferred import declined
    from workflow.views import part_states

    cats = [p["category"] for p in part_states(ro, db)["parts"] if p["state"] != "on_shelf" and p.get("category")]
    nos = [p["part_no"] for p in part_states(ro, db)["parts"] if p["state"] != "on_shelf"]
    said_no = set((declined(ro.id, db) or {}).get("parts") or [])
    extra = set(new_work(ro, nos, db))
    return sorted(c for c in set(cats) if c in extra and c not in agreed(ro.id, db) and c not in said_no)


def shelf_extras(ro: RepairOrder, stall, db) -> List[str]:
    """New work whose part is on our own shelf (set aside for the job): it still needs her yes."""
    if stall is None or stall.status not in ("open", "sourced", "clear") or not stall.held:
        return []
    extra = set(new_work(ro, list(stall.held), db))
    return [p.part_no for p in db.query(Part).filter(Part.part_no.in_(stall.held)).all() if p.category in extra]


def shelf_waiting(ro: RepairOrder, stall, db) -> List[str]:
    """The shelf parts she hasn't said yes to yet (part numbers)."""
    ok = agreed(ro.id, db)
    return [p.part_no for p in db.query(Part).filter(Part.part_no.in_(shelf_extras(ro, stall, db))).all()
            if p.category not in ok]


def needs_customer(ro: RepairOrder, part_nos: List[str], db) -> bool:
    """New work she hasn't agreed to yet: hold the part and ask her first."""
    return bool(set(new_work(ro, part_nos, db)) - agreed(ro.id, db))


def held_plan(ro_id: int, db) -> Optional[Plan]:
    """The approved plan whose parts are held for the customer's answer, if any."""
    plan = db.query(Plan).filter(Plan.ro_id == ro_id, Plan.status == "approved").order_by(Plan.id.desc()).first()
    return plan if plan and (plan.chosen_option or {}).get("held") else None


def is_held(plan: Optional[Plan]) -> bool:
    return bool(plan and (plan.chosen_option or {}).get("held"))


def hold_line(c: Dict[str, Any], customer: str) -> str:
    """The log line for one held part. No clock time: the courier only leaves once the customer says yes."""
    from source.options import _hours

    eta = c.get("eta_hours")
    after = f" It arrives about {_hours(eta).replace('about ', '')} after {customer} approves." if eta else ""
    if c.get("source_type") == "sister_store":
        return f"Held at {c['source']}, not shipped: {c['part_no']}, {inr(c['total'])}. Waiting for {customer} to approve.{after}"
    return f"{c['source']}: order not placed yet ({c['part_no']}, {inr(c['total'])}). Waiting for {customer} to approve.{after}"


def confirm(ro: RepairOrder, db, by: str) -> Optional[str]:
    """The customer approved: ship the transfer or place the order, and apply the plan. Returns the log line."""
    from replan import service

    plan = held_plan(ro.id, db)
    if plan is None:
        return None
    sent = []
    now = clock.now()
    for c in (plan.chosen_option or {}).get("options", []):
        # Nothing left until now: it arrives its delivery time after it actually ships
        if c.get("eta_hours") is not None:
            shipped = now + timedelta(hours=c["eta_hours"])
            if c.get("arrives_at") is None or datetime.fromisoformat(c["arrives_at"]) < shipped:
                c["arrives_at"] = shipped.isoformat()
        res = db.query(Reservation).filter(Reservation.order_key == c.get("order_key")).first()
        if c.get("source_type") == "sister_store":
            if res:
                res.status = "reserved"
            sent.append(f"transfer from {c['source']} sent")
        else:
            if res:
                res.status = "ordered"
            sent.append(f"order placed with {c['source']}")
        if c.get("reservation"):
            c["reservation"]["status"] = res.status if res else c["reservation"]["status"]
    plan.chosen_option = {**plan.chosen_option, "held": False, "confirmed_at": now.isoformat(), "confirmed_by": by}
    arrives = [datetime.fromisoformat(c["arrives_at"]) for c in plan.chosen_option.get("options", []) if c.get("arrives_at")]
    line = f"{ro.customer_name} approved: {', '.join(sent)}" + (
        f", arriving about {arrives and max(arrives).strftime('%I:%M %p').lstrip('0')}" if arrives else "")
    audit(db, AGENT, "hold_confirmed", {"ro_id": ro.id, "store_id": ro.store_id, "plan_id": plan.id}, line)
    service.replan(ro.store_id, "customer_approved", db, commit=False, note=line, focus_ro=ro.id)
    return line


def waiting_minutes(plan: Plan) -> int:
    from datetime import datetime

    at = (plan.chosen_option or {}).get("held_at")
    return max(0, int((clock.now() - datetime.fromisoformat(at)).total_seconds() // 60)) if at else 0
