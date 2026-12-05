"""
The customer says no to the extra repair ("Not now"), or asks for a call first.

Declining is the customer's right: it's her car and her money. Dealers track it as deferred
work and follow it up later. When she taps "Not now":

  1. the part's reservation is released (a sister store's unit goes back on its shelf, a
     supplier order is cancelled; a part already delivered goes on our own shelf);
  2. the found repair comes off the plan, so only the booked job is left;
  3. the day is re-planned: her car is usually ready sooner, and she gets that good news
     automatically; the technician and other customers can move up;
  4. the bill drops back to the booked job;
  5. it's logged, with the safety warning she was shown;
  6. it's saved as deferred work on her car: a reminder after DEFERRED_REMINDER_DAYS, and a
     "still due" flag on her next booking.

A part that matters for safety gets a clear warning before she confirms, and the log records
that she was told.
"""
import json
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

import clock
from config import settings
from models import AppState, Escalation, Part, Plan, RepairOrder, Reservation, Stall, Stock
from trust.audit import AGENT, audit

# What happens if the part isn't replaced. "unsafe": driving like this is a safety risk.
WARNINGS = {
    "brake pads": ("unsafe", "Worn brake pads make the car take longer to stop. Driving like this is unsafe."),
    "brake rotors": ("unsafe", "Damaged brake rotors weaken braking and can make the car pull or shake when you stop. Driving like this is unsafe."),
    "strut assembly": ("unsafe", "Worn struts make the car harder to control and to stop, especially on bumpy roads. Driving like this is unsafe."),
    "steering rack": ("unsafe", "A faulty steering rack can make steering stiff or loose. Driving like this is unsafe."),
    "airbag": ("unsafe", "A faulty airbag may not open in a crash. Driving like this is unsafe."),
    "tyre": ("unsafe", "A damaged tyre can burst at speed. Driving like this is unsafe."),
    "water pump": ("caution", "A leaking water pump can make the engine overheat, which can cause expensive engine damage. Please watch the temperature gauge."),
    "alternator": ("caution", "A failing alternator can drain the battery and leave the car unable to start."),
    "battery": ("caution", "A weak battery may leave the car unable to start, especially in the morning."),
}
DEFAULT_WARNING = ("caution", "The technician found this needs replacing. Leaving it may cause more damage later.")


def warning_for(category: str) -> Dict[str, str]:
    level, text = WARNINGS.get((category or "").lower(), DEFAULT_WARNING)
    return {"level": level, "text": text}


def _get(key: str, db) -> Optional[Any]:
    row = db.query(AppState).filter(AppState.key == key).first()
    return json.loads(row.value) if row else None


def _set(key: str, value: Any, db) -> None:
    row = db.query(AppState).filter(AppState.key == key).first()
    if row:
        row.value = json.dumps(value)
    else:
        db.add(AppState(key=key, value=json.dumps(value)))
    db.flush()


def declined(ro_id: int, db) -> Optional[Dict[str, Any]]:
    """What the customer declined on this visit ({parts, at, warned}), or None."""
    return _get(f"repair_declined:{ro_id}", db)


def deferred_for(vin: str, db) -> List[Dict[str, Any]]:
    """Work this car still needs: repairs its owner said no to on an earlier (or this) visit."""
    return _get(f"deferred:{vin}", db) or []


def save_deferred(ro: RepairOrder, cats: List[str], now: datetime, db, by: str = "customer") -> datetime:
    """
    Save found repairs that weren't done as recommended work on the car, with a reminder. `by` is
    who decided: "customer" (she said not now) or "manager" (not done today). Returns when.
    """
    due = now + timedelta(days=settings.DEFERRED_REMINDER_DAYS)
    items = [i for i in deferred_for(ro.vin, db) if not (i.get("ro_id") == ro.id and i.get("category") in cats)]
    for c in cats:
        items.append({"category": c, "ro_id": ro.id, "declined_at": now.isoformat(), "remind_at": due.isoformat(),
                      "reminded": False, "warning": warning_for(c)["text"], "by": by})
    _set(f"deferred:{ro.vin}", items, db)
    return due


def _extra_options(ro: RepairOrder, plan: Plan, db) -> List[Dict[str, Any]]:
    """The chosen parts that are new work: not part of the job the customer booked."""
    from spot.parts_map import parts_for_job

    booked = {c.lower() for c in parts_for_job(ro.job_type, db=db)}
    out = []
    for c in (plan.chosen_option or {}).get("options", []):
        part = db.query(Part).filter(Part.part_no == c.get("part_no")).first()
        if part and part.category.lower() not in booked:
            out.append({**c, "category": part.category})
    return out


def _release(ro: RepairOrder, c: Dict[str, Any], db, held: bool = False) -> str:
    """Give the part back: what happened to it, for the log."""
    res = db.query(Reservation).filter(Reservation.order_key == c.get("order_key")).first()
    if held:
        # Only held for the customer's answer: nothing was shipped or ordered
        if c.get("source_type") == "sister_store":
            stock = db.query(Stock).filter(Stock.store_id == c["source_id"], Stock.part_no == c["part_no"]).first()
            if stock:
                stock.reserved = max(0, stock.reserved - 1)
        if res:
            res.status = "released"
        return (f"the hold at {c['source']} is released, nothing was shipped" if c.get("source_type") == "sister_store"
                else f"no order was placed with {c['source']}")
    if c.get("arrived_at"):
        # Already here: it goes on this store's shelf for the next car that needs it.
        stock = db.query(Stock).filter(Stock.store_id == ro.store_id, Stock.part_no == c["part_no"]).first()
        if stock:
            stock.qty += 1
        else:
            db.add(Stock(store_id=ro.store_id, part_no=c["part_no"], qty=1, reserved=0))
        if res:
            res.status = "returned_to_shelf"
        return f"the {c['category']} had already arrived, so it goes on the shelf"
    if c.get("source_type") == "sister_store":
        stock = db.query(Stock).filter(Stock.store_id == c["source_id"], Stock.part_no == c["part_no"]).first()
        if stock:
            stock.reserved = max(0, stock.reserved - 1)
        if res:
            res.status = "released"
        return f"{c['source']}'s {c['category']} is released for other cars"
    if res:
        res.status = "cancelled"
    return f"the order from {c['source']} is cancelled"


def decline(ro: RepairOrder, db, by: str, why: str = "declined") -> Dict[str, Any]:
    """
    The customer taps "Not now" (why="declined"), or never answered and the hold ran out
    (why="no_answer"). Raises ValueError when there is nothing to decline.
    """
    from replan import service
    from trust.reminders import approved as close_chase

    from trust.holds import agreed

    prev = declined(ro.id, db) or {}
    said_no, said_yes = set(prev.get("parts") or []), agreed(ro.id, db)
    plan = db.query(Plan).filter(Plan.ro_id == ro.id, Plan.status == "approved").order_by(Plan.id.desc()).first()
    found = _extra_options(ro, plan, db) if plan else []
    # A yes or "Not now" is per repair: only what she hasn't answered yet is declined
    extras = [c for c in found if c["category"] not in said_yes and c["category"] not in said_no]
    from trust.holds import shelf_waiting

    stall = (db.query(Stall).filter(Stall.ro_id == ro.id, Stall.status.in_(("open", "sourced", "clear")))
             .order_by(Stall.id.desc()).first())
    shelf = [p for p in db.query(Part).filter(Part.part_no.in_(shelf_waiting(ro, stall, db))).all()
             if p.category not in said_no]  # found work from our own shelf: nothing to release
    if not extras and not shelf:
        if prev and not any(c["category"] in said_yes for c in found):
            return {"message": "Already declined"}
        if any(c["category"] in said_yes for c in found):
            raise ValueError("You've already approved this repair. Please call us if you've changed your mind.")
        raise ValueError("There's no extra repair waiting for your answer.")

    from trust.holds import is_held

    now = clock.now()
    released = [f"the {p.category} stays on our shelf" for p in shelf]
    gone = {p.part_no for p in shelf}
    cats = sorted({c["category"] for c in extras} | {p.category for p in shelf})
    if extras:
        held = is_held(plan)
        released = [_release(ro, c, db, held) for c in extras] + released
        gone |= {c["part_no"] for c in extras}
        kept = [c for c in (plan.chosen_option or {}).get("options", []) if c.get("part_no") not in gone]
        plan.chosen_option = {**(plan.chosen_option or {}), "options": kept}  # a new dict, so the change is saved
        if not kept:
            plan.status = "declined"

    if stall is not None:
        extra_held = {p.part_no for p in db.query(Part).filter(Part.part_no.in_(stall.held or [])).all()
                      if p.category in cats}
        stall.missing = [p for p in (stall.missing or []) if p not in gone]
        stall.held = [p for p in (stall.held or []) if p not in extra_held]
        if not stall.missing:
            stall.status = "clear"  # nothing left to wait for: the booked job goes on
            if ro.status == "stalled":
                ro.status = "in_progress"

    warned = [{"part": c, **warning_for(c)} for c in cats]
    what = " and ".join(cats)
    _set(f"repair_declined:{ro.id}", {"parts": sorted(said_no | set(cats)), "at": now.isoformat(),
                                      "warned": (prev.get("warned") or []) + warned, "why": why}, db)
    due = save_deferred(ro, cats, now, db)
    close_chase(ro.id, db, by)

    told = "; ".join(f"told: \"{w['text']}\"" for w in warned)
    at = now.strftime('%I:%M %p').lstrip('0')
    first = "; ".join(released)
    after = f"{first[:1].upper() + first[1:]}. Saved as deferred work: reminder on {due.strftime('%b %d').replace(' 0', ' ')}."
    if why == "no_answer":
        audit(db, AGENT, "hold_released", {"ro_id": ro.id, "store_id": ro.store_id, "parts": cats},
              f"No answer from {ro.customer_name} {settings.APPROVAL_RELEASE_MINUTES} minutes after we asked about the {what}: "
              f"only the {ro.job_type} goes ahead. {after}")
        from trust import auto_text
        from workflow.views import vehicle_label

        auto_text.send(db, ro, no_answer_text(ro.customer_name, vehicle_label(ro, db), what, ro.job_type), None,
                       "sent automatically: no answer, so the held part was released", kind="released")
    else:
        audit(db, by, "customer_declined_repair", {"ro_id": ro.id, "store_id": ro.store_id, "parts": cats},
              f"{ro.customer_name} declined the {what} at {at} ({told}). {after}")
    from source.no_source import release_last_units

    # After the decline is logged, so the log reads cause then effect; the agent releases it, not the customer
    why_text = (f"no answer from {ro.customer_name} about the {what}" if why == "no_answer"
                else f"{ro.customer_name} said not now to the {what}")
    for s in db.query(Stall).filter(Stall.ro_id == ro.id).all():
        release_last_units(ro, s, why_text, AGENT, db, parts=gone)  # logged at both stores
    schedule = service.replan(ro.store_id, "customer_declined", db, commit=False,
                              note=f"{ro.customer_name} declined the {what}: only the {ro.job_type} is left.", focus_ro=ro.id)
    audit(db, AGENT, "bays_replanned", {"ro_id": ro.id, "store_id": ro.store_id, "changes": schedule["changes"][:6]},
          schedule["changes"][1] if len(schedule["changes"]) > 1 else "No other change to the day's plan")
    db.commit()
    return {"message": f"Declined the {what}", "parts": cats}


def no_answer_text(customer: str, vehicle: str, what: str, job: str) -> str:
    return (f"Hi {customer}, we didn't hear back about the {what} for your {vehicle}, so we'll finish the {job} only. "
            f"If you'd still like the {what} replaced, reply or call us and we'll arrange it.")


def call_me(ro: RepairOrder, db, by: str) -> Escalation:
    """The customer wants to talk it over first: a call task for the store manager."""
    from workflow.views import customer_escalation

    open_esc = customer_escalation(ro.id, db)
    if open_esc:
        return open_esc
    from workflow.views import part_states

    cats = sorted({p.get("category") for p in part_states(ro, db)["parts"] if p["state"] != "on_shelf" and p.get("category")})
    what = " and ".join(cats) or "extra repair"
    esc = Escalation(ro_id=ro.id, store_id=ro.store_id, status="open", opened_at=clock.now(),
                     reason=f"Call {ro.customer_name}: wants to talk about the {what} before deciding.")
    db.add(esc)
    db.flush()
    audit(db, by, "customer_asked_call", {"ro_id": ro.id, "store_id": ro.store_id, "escalation_id": esc.id},
          f"{ro.customer_name} asked for a call about the {what} before deciding.")
    db.commit()
    return esc


def reminder_text(customer: str, vehicle: str, category: str, warning: str) -> str:
    return (f"Hi {customer}, a reminder about your {vehicle}: on your last visit our technician found it needs a new "
            f"{category}. {warning} Book a visit and we'll have the part ready.")


def check_due(db, now: Optional[datetime] = None) -> List[str]:
    """Send the reminders for deferred work that has come due. Returns what was sent."""
    from trust import auto_text
    from workflow.views import vehicle_label

    now = now or clock.now()
    done: List[str] = []
    for row in db.query(AppState).filter(AppState.key.like("deferred:%")).all():
        items = json.loads(row.value)
        changed = False
        for it in items:
            if it.get("reminded") or datetime.fromisoformat(it["remind_at"]) > now:
                continue
            ro = db.query(RepairOrder).filter(RepairOrder.id == it["ro_id"]).first()
            if ro is None:
                continue
            auto_text.send(db, ro, reminder_text(ro.customer_name, vehicle_label(ro, db), it["category"], it["warning"]),
                           None, f"sent automatically: deferred work, {settings.DEFERRED_REMINDER_DAYS} days after it was declined",
                           kind="deferred")
            it["reminded"], changed = now.isoformat(), True
            done.append(f"deferred {ro.id} {it['category']}")
        if changed:
            row.value = json.dumps(items)
    if done:
        db.commit()
    return done
