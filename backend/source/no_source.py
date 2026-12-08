"""
No sister store or supplier has the part.

The job must never just sit there. The agent raises a "No source found" card for the car's store
manager with four choices:

  send_home      the car goes home (only when it's safe to drive without the part) and is
                 rebooked when the part is found
  loaner         the car stays parked and the customer gets a loaner
  call_supplier  someone calls the suppliers to confirm
  escalate       the manufacturer is asked directly
  not_today      the work waits for the part and the car goes out to the waiting area. If the car
                 is safe to drive without the part, the customer chooses: take it home (booked back
                 in when the part is here) or leave it with us; if not, it stays until it's fitted.

Every choice creates a follow-up task with a deadline (a reminder goes to the manager if it
passes with no update), is logged, and drafts a text that promises the customer when she'll
hear next, never a made-up arrival date. "Send home" and "loaner" take the missing work off the
day's plan, so the bay is free for other cars.
"""
import json
import math
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

import clock
from config import settings
from models import AppState, ApprovalRequest, Escalation, Part, RepairOrder, Stall, Supplier, Technician, Vehicle
from trust.audit import AGENT, audit

CHOICES = ("send_home", "loaner", "call_supplier", "escalate", "not_today")
FOLLOW_UP = "follow-up"
LABELS = {
    "send_home": "Send home and rebook when it arrives",
    "loaner": "Keep the car, with a loaner",
    "call_supplier": "Call the supplier to confirm",
    "escalate": "Escalate to the manufacturer",
    "not_today": "Not today: the car waits for the part",
    "self": "The manager is getting the part",  # after rejecting the agent's fix
}


def safe_to_drive(category: str) -> bool:
    """False for parts the car isn't safe without (brakes, steering, airbags, struts, tyres)."""
    from trust.deferred import warning_for

    return warning_for(category)["level"] != "unsafe"


def _key(ro_id: int) -> str:
    return f"no_source:{ro_id}"


def state(ro_id: int, db) -> Optional[Dict[str, Any]]:
    """The manager's choice for a part nobody has, with its follow-up task, or None."""
    row = db.query(AppState).filter(AppState.key == _key(ro_id)).first()
    return json.loads(row.value) if row else None


def _save(ro_id: int, value: Dict[str, Any], db) -> None:
    row = db.query(AppState).filter(AppState.key == _key(ro_id)).first()
    if row:
        row.value = json.dumps(value)
    else:
        db.add(AppState(key=_key(ro_id), value=json.dumps(value)))
    db.flush()


def _fmt(dt: datetime) -> str:
    t = dt.strftime("%I:%M %p").lstrip("0")
    return t if dt.date() == clock.now().date() else f"tomorrow {t}" if dt.date() == clock.now().date() + timedelta(days=1) else dt.strftime("%b %d ") + t


def _categories(part_nos: List[str], db) -> List[str]:
    return sorted({p.category for p in db.query(Part).filter(Part.part_no.in_(part_nos)).all()})


def card_for(ro_id: int, db) -> Optional[ApprovalRequest]:
    return (db.query(ApprovalRequest).filter(ApprovalRequest.ro_id == ro_id, ApprovalRequest.kind == "no_source",
                                             ApprovalRequest.status == "pending")
            .order_by(ApprovalRequest.id.desc()).first())


def raise_card(db, ro: RepairOrder, stall: Stall, plan_id: Optional[int], part_nos: List[str]) -> ApprovalRequest:
    """Nothing has the part: ask the car's manager what happens next."""
    cats = _categories(part_nos, db)
    what = " and ".join(cats) or "part"
    unsafe = [c for c in cats if not safe_to_drive(c)]
    reasons = [f"No sister store or supplier has the {what}.",
               f"{ro.customer_name} was promised {_fmt(ro.promised_at)}. Choose what happens next."]
    if unsafe:
        reasons.append(f"Not safe to drive without the {' and '.join(unsafe)}, so the car can't go home.")
    req = ApprovalRequest(kind="no_source", status="pending", store_id=ro.store_id, ro_id=ro.id, plan_id=plan_id,
                          stall_id=stall.id, part_no=part_nos[0] if part_nos else None, picks=[], reasons=reasons,
                          impact={"part_nos": part_nos, "categories": cats, "safe": not unsafe})
    db.add(req)
    db.flush()
    audit(db, AGENT, "no_source_found", {"ro_id": ro.id, "store_id": ro.store_id, "request_id": req.id, "parts": cats},
          f"No sister store or supplier has the {what} for {ro.customer_name}'s car. Asked the manager what happens next.")
    return req


def _due(choice: str) -> datetime:
    now = clock.now()
    if choice == "call_supplier":
        due = now + timedelta(minutes=settings.NO_SOURCE_CHECK_MINUTES)
        quarter = math.ceil((due.minute + due.second / 60) / 15) * 15  # round up to the next quarter hour
        return due.replace(minute=0, second=0, microsecond=0) + timedelta(minutes=quarter)
    return (now + timedelta(days=1)).replace(hour=settings.NO_SOURCE_UPDATE_HOUR, minute=0, second=0, microsecond=0)


def _task(choice: str, ro: RepairOrder, what: str, when: str, db) -> str:
    if choice == "call_supplier":
        names = [n for (n,) in db.query(Supplier.name).distinct().order_by(Supplier.name).all()] or ["the suppliers"]
        return f"Check with {' and '.join(names)} about the {what} for {ro.customer_name} by {when}"
    if choice == "self":
        return f"Get the {what} for {ro.customer_name}'s car yourself by {when}"
    if choice == "escalate":
        car = db.query(Vehicle).filter(Vehicle.vin == ro.vin).first()
        return f"Hear back from {car.make if car else 'the manufacturer'} about the {what} for {ro.customer_name} by {when}"
    if choice == "send_home":
        return f"Find the {what} and rebook {ro.customer_name} by {when}"
    if choice == "not_today":
        return f"Get the {what} for {ro.customer_name}'s car (waiting for it) by {when}"
    return f"Find the {what} for {ro.customer_name}'s car (loaner out) by {when}"


def customer_text(customer: str, vehicle: str, what: str, choice: str, when: str, also: bool, job: str, make: str,
                  safe: bool = True, warning: str = "") -> str:
    found = f"we found it {'also ' if also else ''}needs a new {what}"
    if choice == "not_today":
        after = f" once the {job} is done" if also else ""
        if safe:
            middle = (f"We can't fit it today. {warning + ' ' if warning else ''}You choose: take your car home{after} "
                      f"and we'll book you back in when the part is here, or leave it with us until it's fitted. "
                      f"Tap Take it home or Leave it here in the app. ")
        else:
            middle = (f"{warning + ' ' if warning else ''}So your car stays with us until the {what} is fitted, "
                      f"and we'll update you every day. ")
        return (f"Hi {customer}, while working on your {vehicle} {found}, and no store or supplier near us has one "
                f"in stock right now. {middle}We'll update you by {when}.")
    middle = {
        "send_home": f"Your car is safe to drive, so you can take it home today{f' once the {job} is done' if also else ''}, "
                     f"and we'll book you back in when the part is here. ",
        "loaner": "We'll keep your car here and have a loaner car ready for you. ",
        "call_supplier": "We're checking with our suppliers now. ",
        "escalate": f"We've asked {make} directly. ",
    }[choice]
    return (f"Hi {customer}, while working on your {vehicle} {found}, and no store or supplier near us has one "
            f"in stock right now. {middle}We're finding this part and will update you by {when}.")


def choose(ro: RepairOrder, stall: Stall, choice: str, by: str, db) -> Dict[str, Any]:
    """The manager's choice: follow-up task, bay freed if the car is parked, logged, a text drafted."""
    from replan import service
    from trust.holds import new_work
    from workflow.views import vehicle_label

    if choice not in LABELS:
        raise ValueError("Unknown choice")
    req = card_for(ro.id, db)
    part_nos = list((req.impact or {}).get("part_nos") or stall.missing or []) if req else list(stall.missing or [])
    cats = _categories(part_nos, db)
    what = " and ".join(cats) or "part"
    unsafe = [c for c in cats if not safe_to_drive(c)]
    if choice == "send_home" and unsafe:
        raise ValueError(f"The car isn't safe to drive without the {' and '.join(unsafe)}: keep it here, with a loaner")

    now = clock.now()
    due = _due(choice)
    when = _fmt(due)
    task = _task(choice, ro, what, when, db)
    # note "follow-up": the manager's own task, not a customer waiting for a person
    esc = Escalation(ro_id=ro.id, store_id=ro.store_id, status="open", opened_at=now, reason=task, note=FOLLOW_UP)
    db.add(esc)
    db.flush()

    also = bool(new_work(ro, part_nos, db)) and len(new_work(ro, part_nos, db)) == len(cats)
    freed = ""
    if choice in ("send_home", "loaner", "not_today"):
        stall.status = "parked"  # off the day's plan until the part is found
        if not also:
            ro.status = "parked"  # the booked job itself can't go on: the car leaves the plan
            freed = f" {ro.customer_name}'s car is off today's plan, so its bay is free."
        else:
            freed = f" The {what} is off today's plan; the {ro.job_type} goes on and the bay is free after it."
    if req is not None:
        req.status, req.decided_by, req.decided_at, req.note = "approved", by, datetime.utcnow(), LABELS[choice]

    car = db.query(Vehicle).filter(Vehicle.vin == ro.vin).first()
    from trust.deferred import warning_for

    warning = " ".join(warning_for(c)["text"] for c in cats)
    text = None if choice == "self" else customer_text(ro.customer_name, vehicle_label(ro, db), what, choice, when, also,
                                                       ro.job_type, car.make if car else "the manufacturer",
                                                       safe=not unsafe, warning=warning)
    _save(ro.id, {"choice": choice, "parts": cats, "part_nos": part_nos, "at": now.isoformat(), "due_at": due.isoformat(),
                  "task": task, "escalation_id": esc.id, "by": by, "reminded": False, "safe": not unsafe,
                  "store_id": ro.store_id}, db)
    audit(db, by, "no_source_choice", {"ro_id": ro.id, "store_id": ro.store_id, "choice": choice, "escalation_id": esc.id},
          f"{LABELS[choice]}. Follow-up: {task}.{freed}"
          + ("" if text is None else f" {ro.customer_name} is told she'll hear from us by {when}."))
    schedule = service.replan(ro.store_id, "no source", db, commit=False,
                              note=f"No source for {service.possessive(ro.customer_name)} {what}: {LABELS[choice].lower()}.",
                              focus_ro=ro.id)
    audit(db, AGENT, "bays_replanned", {"ro_id": ro.id, "store_id": ro.store_id, "changes": schedule["changes"][:6]},
          f"Re-planned after no source for the {what}: "
          + (schedule["changes"][1] if len(schedule["changes"]) > 1 else "no other change to the day's plan"))
    db.commit()
    return {"choice": choice, "label": LABELS[choice], "task": task, "update_by": due.isoformat(), "draft_text": text,
            "escalation_id": esc.id}


def check_overdue(db, now: Optional[datetime] = None) -> List[str]:
    """Follow-ups past their deadline with no update: remind the manager, once."""
    now = now or clock.now()
    done: List[str] = []
    for row in db.query(AppState).filter(AppState.key.like("no_source:%")).all():
        st = json.loads(row.value)
        if st.get("reminded") or datetime.fromisoformat(st["due_at"]) > now:
            continue
        esc = db.query(Escalation).filter(Escalation.id == st.get("escalation_id")).first()
        if esc is None or esc.status != "open":
            continue  # someone already updated it
        ro_id = int(row.key.split(":", 1)[1])
        ro = db.query(RepairOrder).filter(RepairOrder.id == ro_id).first()
        if ro is None:
            continue
        esc.reason = f"Overdue: {st['task']}"
        st["reminded"] = now.isoformat()
        row.value = json.dumps(st)
        audit(db, AGENT, "follow_up_overdue", {"ro_id": ro.id, "store_id": ro.store_id, "escalation_id": esc.id},
              f"No update yet: {st['task']}. {ro.customer_name} was promised news by then: tell her where things stand.")
        done.append(f"overdue {ro.id}")
    if done:
        db.commit()
    return done


def _key_skip(ro_id: int) -> str:
    return f"repair_skipped:{ro_id}"


def skipped(ro_id: int, db) -> Optional[Dict[str, Any]]:
    row = db.query(AppState).filter(AppState.key == _key_skip(ro_id)).first()
    return json.loads(row.value) if row else None


def release_last_units(ro: RepairOrder, stall: Stall, why: str, by: str, db, parts: Optional[set] = None) -> List[str]:
    """
    Another store agreed (or was asked) to send its last unit, and it's no longer needed: their
    manager is told in their inbox, the unit stays on their shelf, and it's logged at both stores.
    """
    from models import Store
    from workflow.people import manager_of, store_label
    from workflow.views import part_name

    lines = []
    reqs = (db.query(ApprovalRequest)
            .filter(ApprovalRequest.kind == "last_unit", ApprovalRequest.stall_id == stall.id,
                    ApprovalRequest.status.in_(("approved", "pending"))).all())
    for r in reqs:
        if parts is not None and r.part_no not in parts:
            continue
        there = store_label(db.query(Store).filter(Store.id == r.store_id).first())
        mgr = manager_of(r.store_id, db)
        what = part_name(r.part_no, db) if r.part_no else "part"
        r.note = f"No longer needed: {why}. The {what} stays at {there}."
        r.status, r.decided_at = ("released" if r.status == "approved" else "closed"), r.decided_at or datetime.utcnow()
        r.decided_by = r.decided_by or by.split(" (")[0]
        line = (f"Released {there}'s last {what}: no longer needed for {ro.customer_name}'s car ({why}). "
                f"{mgr.name if mgr else 'Their manager'} was told; it stays on their shelf.")
        audit(db, by, "last_unit_released", {"ro_id": ro.id, "store_id": r.store_id, "for_store": ro.store_id, "request_id": r.id, "part_no": r.part_no}, line)
        lines.append(line)
    return lines


def skip_text(ro: RepairOrder, cats: List[str], remind_at: datetime, db) -> str:
    """The customer is told what was found, that it isn't being done today, and the risk."""
    from trust.deferred import warning_for
    from workflow.views import vehicle_label

    tech = db.query(Technician).filter(Technician.id == ro.tech_id).first() if ro.tech_id else None
    who = tech.name if tech else "our technician"
    what = " and ".join(cats)
    risks = " ".join(warning_for(c)["text"] for c in cats)
    return (f"Hi {ro.customer_name}, while working on your {vehicle_label(ro, db)}, {who} found your {what} "
            f"{'need' if len(cats) > 1 else 'needs'} replacing. We're not fitting {'them' if len(cats) > 1 else 'it'} today, "
            f"so your {ro.job_type} goes ahead as planned. {risks} We've saved it on your car as recommended work and "
            f"will remind you on {remind_at.strftime('%b %d').replace(' 0', ' ')}. Reply or call us to book it sooner.")


def skip(ro: RepairOrder, stall: Stall, plan_id: Optional[int], by: str, note: str, db) -> Dict[str, Any]:
    """
    The manager decides the found repair won't be done today. Only for work the customer didn't
    book: it comes off the stall, the plan and the bill, and the day is re-planned. The finding
    itself isn't hidden: it's saved as recommended work with a reminder, another store's last unit
    is released, and a text telling the customer (with the risk) is drafted for the manager to send.
    """
    from trust.deferred import save_deferred, warning_for
    from models import Plan
    from replan import service
    from trust.holds import new_work
    from trust.reminders import approved as close_chase

    from trust.holds import agreed

    part_nos = list(stall.missing or []) + list(stall.held or [])
    extra = set(new_work(ro, part_nos, db)) - agreed(ro.id, db)
    if not extra:
        raise ValueError(f"The {ro.job_type} needs this part: it can't be skipped. Get it another way.")
    gone = [p.part_no for p in db.query(Part).filter(Part.part_no.in_(part_nos)).all() if p.category in extra]
    stall.missing = [p for p in (stall.missing or []) if p not in gone]
    stall.held = [p for p in (stall.held or []) if (db.query(Part).filter(Part.part_no == p).first() or Part(category="")).category not in extra]
    if not stall.missing:
        stall.status = "clear"
        if ro.status == "stalled":
            ro.status = "in_progress"
    plan = db.query(Plan).filter(Plan.id == plan_id).first() if plan_id else None
    if plan is not None and plan.status == "proposed":
        plan.status = "rejected"
    cats = sorted(extra)
    what = " and ".join(cats)
    now = clock.now()
    remind_at = save_deferred(ro, cats, now, db, by="manager")
    released = release_last_units(ro, stall, f"{by.split(' (')[0]} decided not to do the {what} today", by, db)
    row = db.query(AppState).filter(AppState.key == _key_skip(ro.id)).first()
    value = json.dumps({"parts": cats, "by": by.split(" (")[0], "at": now.isoformat(), "note": note,
                        "remind_at": remind_at.isoformat(), "warnings": [{"part": c, **warning_for(c)} for c in cats]})
    if row:
        row.value = value
    else:
        db.add(AppState(key=_key_skip(ro.id), value=value))
    close_chase(ro.id, db, by)
    line = (f"Not doing the {what} on {ro.customer_name}'s car today" + (f": {note}" if note else "")
            + f". Only the {ro.job_type} goes ahead. Saved as recommended work: reminder on "
            + remind_at.strftime('%b %d').replace(' 0', ' ') + f". A text telling {ro.customer_name} is ready to check.")
    audit(db, by, "repair_skipped", {"ro_id": ro.id, "store_id": ro.store_id, "parts": cats}, line)
    schedule = service.replan(ro.store_id, "repair skipped", db, commit=False, note=line, focus_ro=ro.id)
    audit(db, AGENT, "bays_replanned", {"ro_id": ro.id, "store_id": ro.store_id, "changes": schedule["changes"][:6]},
          f"Re-planned after the {what} was dropped: "
          + (schedule["changes"][1] if len(schedule["changes"]) > 1 else "no other change to the day's plan"))
    db.commit()
    return {"line": line, "released": released, "parts": cats, "draft_text": skip_text(ro, cats, remind_at, db)}


def part_here(ro: RepairOrder, stall: Stall, by: str, db) -> str:
    """
    The part was got another way (the manager's own call, a supplier that came through) and is here.
    A car that was waiting outside for it ("Not today", loaner) comes back onto today's plan.
    """
    from replan import service, spots

    st = state(ro.id, db)
    if st is None or stall.status not in ("open", "parked"):
        raise ValueError("No part is being got another way for this job")
    what = " and ".join(st.get("parts") or []) or "part"
    esc = db.query(Escalation).filter(Escalation.id == st.get("escalation_id"), Escalation.status == "open").first()
    from source import rebook

    if rebook.away(ro, db):
        # The car went home: it isn't put on today's plan as if it were in a bay. She picks a time to bring it in.
        if esc:
            esc.status, esc.resolved_at, esc.resolved_by = "resolved", datetime.utcnow(), by
        db.query(AppState).filter(AppState.key.in_((_key(ro.id), _key_wait(ro.id)))).delete(synchronize_session=False)
        line = rebook.part_arrived(ro, stall, st, by, db)
        db.commit()
        return line
    if stall.status == "parked":
        ro.scheduled_date = clock.now().date()  # back on today's plan, even if it waited overnight
        if ro.status == "parked":
            ro.status = "scheduled"
    stall.status = "clear"
    stall.missing = []
    if ro.status == "stalled":
        ro.status = "in_progress"
    if esc:
        esc.status, esc.resolved_at, esc.resolved_by = "resolved", datetime.utcnow(), by
    db.query(AppState).filter(AppState.key.in_((_key(ro.id), _key_wait(ro.id)))).delete(synchronize_session=False)
    line = f"The {what} for {ro.customer_name}'s car is here ({by}). The job goes on."
    audit(db, by, "part_got_elsewhere", {"ro_id": ro.id, "store_id": ro.store_id}, line)
    before = spots.techs_before(ro.id, db)
    schedule = service.replan(ro.store_id, "part here", db, commit=False, note=line, focus_ro=ro.id, fresh_ro=ro.id)
    audit(db, AGENT, "bays_replanned", {"ro_id": ro.id, "store_id": ro.store_id, "changes": schedule["changes"][:6]},
          f"Re-planned after the {what} came in: "
          + (schedule["changes"][1] if len(schedule["changes"]) > 1 else "no other change to the day's plan"))
    spots.after_part(ro, what, before, schedule, db)
    db.commit()
    return line


# ---------------------------------------------------------------- "Not today"

def not_today(ro: RepairOrder, stall: Stall, plan_id: Optional[int], by: str, note: str, db) -> Dict[str, Any]:
    """
    The manager rejected the fix and chose "Not today".

    Found work the car is safe to drive without: it's dropped from today (saved as recommended work,
    see skip), and the customer can still ask to leave the car until it's fitted. Anything else (the
    booked job's own part, or a part the car isn't safe without): the work waits for the part, the car
    goes out to the waiting area, and the manager owns getting the part, reminded every day.
    """
    from models import Plan
    from trust.holds import agreed, new_work

    part_nos = list(stall.missing or []) + list(stall.held or [])
    extra = set(new_work(ro, part_nos, db)) - agreed(ro.id, db)
    cats = _categories(list(stall.missing or []), db) or _categories(part_nos, db)
    if extra and all(safe_to_drive(c) for c in extra):
        out = skip(ro, stall, plan_id, by, note, db)
        out["draft_text"] = out["draft_text"] + (
            f" If you'd rather leave the car with us until the {' and '.join(sorted(extra))} "
            f"{'are' if len(extra) > 1 else 'is'} fitted, tap Leave it here in the app.")
        return out
    plan = db.query(Plan).filter(Plan.id == plan_id).first() if plan_id else None
    if plan is not None and plan.status == "proposed":
        plan.status = "rejected"
    what = " and ".join(cats) or "part"
    released = release_last_units(ro, stall, f"{by.split(' (')[0]} decided the {what} waits for another day", by, db)
    out = choose(ro, stall, "not_today", by, db)
    return {"line": f"Not today: {LABELS['not_today'].split(': ')[1]}.", "released": released, "parts": cats,
            "draft_text": out["draft_text"]}


def _key_wait(ro_id: int) -> str:
    return f"wait_answer:{ro_id}"


def wait_answer(ro_id: int, db) -> Optional[Dict[str, Any]]:
    """What the customer chose after "Not today": take the car home, or leave it here."""
    row = db.query(AppState).filter(AppState.key == _key_wait(ro_id)).first()
    return json.loads(row.value) if row else None


def kept_for(ro_id: int, db) -> List[str]:
    """
    The parts this car stays at the shop for once its other work is done: she tapped Leave it here, or
    the manager chose Not today (and she hasn't said she's taking it home) or a loaner. [] otherwise.
    """
    answer = (wait_answer(ro_id, db) or {}).get("answer")
    if answer == "home":
        return []
    st = state(ro_id, db) or {}
    if answer == "leave" or st.get("choice") in ("not_today", "loaner"):
        return list(st.get("parts") or (skipped(ro_id, db) or {}).get("parts") or ["part"])
    return []


def wait_offer(ro: RepairOrder, db) -> Optional[Dict[str, Any]]:
    """
    The choice the customer gets after "Not today", for their app: {kind, parts, safe, answer}.
    safe=False: no choice, the car stays until the part is fitted.
    """
    st = state(ro.id, db)
    ans = (wait_answer(ro.id, db) or {}).get("answer")
    if st and st.get("choice") == "not_today":
        return {"kind": "not_today", "parts": st.get("parts") or [], "safe": bool(st.get("safe", True)), "answer": ans}
    sk = skipped(ro.id, db)
    if sk:
        return {"kind": "skip", "parts": sk.get("parts") or [], "safe": True, "answer": ans}
    return None


def answer_wait(ro: RepairOrder, answer: str, by: str, db) -> Dict[str, Any]:
    """The customer's answer: "home" (take the car, booked back in later) or "leave" (it waits here for the part)."""
    from replan import service
    from workflow import push
    from workflow.people import manager_of

    offer = wait_offer(ro, db)
    if offer is None:
        raise ValueError("Nothing is waiting for your answer")
    if not offer["safe"]:
        raise ValueError("Your car isn't safe to drive without this part, so it stays with us until it's fitted")
    if answer not in ("home", "leave"):
        raise ValueError("Choose Take it home or Leave it here")
    what = " and ".join(offer["parts"]) or "part"
    now = clock.now()
    value = json.dumps({"answer": answer, "at": now.isoformat(), "kind": offer["kind"]})
    row = db.query(AppState).filter(AppState.key == _key_wait(ro.id)).first()
    if row:
        row.value = value
    else:
        db.add(AppState(key=_key_wait(ro.id), value=value))
    if answer == "home":
        line = (f"{ro.customer_name} is taking the car home" + (" once the " + ro.job_type + " is done" if offer["kind"] == "skip" else "")
                + f"; book her back in when the {what} is here.")
    else:
        line = f"{ro.customer_name} is leaving the car with us until the {what} is fitted."
        if offer["kind"] == "skip" and state(ro.id, db) is None:
            # The repair was dropped for today: now someone has to get the part, with a deadline and daily reminders
            due = _due("not_today")
            task = f"Get the {what} for {ro.customer_name}'s car (she's leaving it with us) by {_fmt(due)}"
            esc = Escalation(ro_id=ro.id, store_id=ro.store_id, status="open", opened_at=now, reason=task, note=FOLLOW_UP)
            db.add(esc)
            db.flush()
            _save(ro.id, {"choice": "self", "parts": offer["parts"], "part_nos": [], "at": now.isoformat(),
                          "due_at": due.isoformat(), "task": task, "escalation_id": esc.id, "by": by, "reminded": False,
                          "safe": True, "store_id": ro.store_id, "kept": True}, db)
    audit(db, by, "customer_wait_choice", {"ro_id": ro.id, "store_id": ro.store_id, "answer": answer, "parts": offer["parts"]}, line)
    m = manager_of(ro.store_id, db)
    if m:
        push.notify(m.id, f"{ro.customer_name}: {'taking the car home' if answer == 'home' else 'leaving the car here'}",
                    line, url=f"/#/manager/{m.id}", tag=f"wait-{ro.id}", db=db)
    service.replan(ro.store_id, "customer wait choice", db, commit=False, note=line, focus_ro=ro.id)
    db.commit()
    return {"answer": answer, "line": line}


# ---------------------------------------------------------------- every day: parts nobody has

def daily_reminders(db, now: Optional[datetime] = None) -> List[str]:
    """
    Once a shop day, from NO_SOURCE_REMINDER_HOUR, every part nobody had yesterday is brought up again:
    with the car's own manager (the follow-up is still open) and with every sister store's manager
    (it may have turned up on their shelf or from their suppliers).
    """
    from models import Store
    from workflow import push
    from workflow.people import manager_of, store_label
    from workflow.views import part_name, vehicle_label

    now = now or clock.now()
    if now.hour < settings.NO_SOURCE_REMINDER_HOUR:
        return []
    today = now.date().isoformat()
    done: List[str] = []
    for row in db.query(AppState).filter(AppState.key.like("no_source:%")).all():
        st = json.loads(row.value)
        if st.get("daily") == today or datetime.fromisoformat(st["at"]).date() >= now.date():
            continue  # already today, or chosen today: the first reminder is tomorrow
        esc = db.query(Escalation).filter(Escalation.id == st.get("escalation_id")).first()
        if esc is None or esc.status != "open":
            continue
        ro = db.query(RepairOrder).filter(RepairOrder.id == int(row.key.split(":", 1)[1])).first()
        if ro is None:
            continue
        what = " and ".join(st.get("parts") or []) or "part"
        nos = ", ".join(part_name(p, db) for p in st.get("part_nos") or []) or what
        days = (now.date() - datetime.fromisoformat(st["at"]).date()).days
        home = db.query(Store).filter(Store.id == ro.store_id).first()
        mgr = manager_of(ro.store_id, db)
        own = (f"Still no {what} for {ro.customer_name}'s car, {days} day{'s' if days != 1 else ''} on: {st['task']}. "
               f"Sister stores were asked again today.")
        audit(db, AGENT, "no_source_daily", {"ro_id": ro.id, "store_id": ro.store_id, "parts": st.get("parts")}, own)
        if mgr:
            push.notify(mgr.id, f"Still no {what} for {ro.customer_name}", own, url=f"/#/manager/{mgr.id}",
                        tag=f"nosrc-{ro.id}", db=db)
        for other in db.query(Store).filter(Store.id != ro.store_id).all():
            ask = (f"{store_label(home)} still needs: {nos} for a {vehicle_label(ro, db)} (RO #{ro.id}). "
                   f"If one turns up on your shelf or from your suppliers, tell {mgr.name if mgr else 'their manager'}.")
            audit(db, AGENT, "no_source_asked", {"ro_id": ro.id, "store_id": other.id, "for_store": ro.store_id,
                                                  "parts": st.get("parts")}, ask)
            them = manager_of(other.id, db)
            if them:
                push.notify(them.id, f"{store_label(home)} still needs a {what}", ask, url=f"/#/manager/{them.id}",
                            tag=f"nosrc-ask-{ro.id}", db=db)
        st["daily"] = today
        row.value = json.dumps(st)
        done.append(f"daily {ro.id}")
    if done:
        db.commit()
    return done
