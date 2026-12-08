from datetime import date, datetime, timedelta
from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

import clock
from config import settings
from database import get_db
from models import Bay, JobPart, Plan, RepairOrder
from replan import service
from replan.service import ceil_slot, fmt
from spot.vin import decode_vin
from trust.audit import AGENT, MANAGER, audit
from source import reliability
from trust.customer_text import draft_for_job, draft_tomorrow, pickup_job, unscheduled_entry

router = APIRouter()


class EventIn(BaseModel):
    type: Literal["no_show", "walk_in", "part_late", "part_arrived", "part_wrong"]
    # no_show
    ro_id: Optional[int] = None
    # walk_in
    store_id: int = 1
    vin: Optional[str] = None
    job_type: Optional[str] = None
    duration_minutes: Optional[int] = None
    customer_name: Optional[str] = None  # default: "Walk-in · <model>"
    # part_late
    plan_id: Optional[int] = None
    delay_hours: Optional[float] = None  # "2 hours late": added to the part's current arrival time
    # part_wrong: reported_by is the technician who found it (the manager when left out)
    reported_by: Optional[str] = None
    new_eta_hours: Optional[float] = None  # or: the part now arrives this many hours from now
    # part_wrong
    problem: Optional[Literal["wrong", "damaged"]] = None


class NotTodayIn(BaseModel):
    choice: Literal["overtime", "tomorrow"]


@router.get("/schedule")
def store_schedule(store_id: int = Query(1), db: Session = Depends(get_db)) -> Dict[str, Any]:
    """The store's live plan for today: every bay's timeline, what changed, new pickup times."""
    return service.current(store_id, db)


@router.get("/bays/{bay_id}/schedule")
def bay_schedule(bay_id: int, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """One bay's timeline for the day."""
    bay = db.query(Bay).filter(Bay.id == bay_id).first()
    if not bay:
        raise HTTPException(status_code=404, detail=f"Bay #{bay_id} not found")
    plan = service.current(bay.store_id, db)
    return {
        "bay_id": bay.id,
        "bay": bay.name,
        "store_id": bay.store_id,
        "reason": plan["reason"],
        "now": plan["now"],
        "window_start": plan["window_start"],
        "window_end": plan["window_end"],
        "jobs": [j for j in plan["jobs"] if j["bay_id"] == bay.id],
    }


def _no_show(ev: EventIn, db: Session) -> tuple:
    """Returns (store id, what happened, the repair order it is about)."""
    ro = db.query(RepairOrder).filter(RepairOrder.id == ev.ro_id).first() if ev.ro_id else None
    if not ro:
        raise HTTPException(status_code=404, detail="Repair order not found")
    if ro.status != "scheduled":
        raise HTTPException(status_code=409, detail=f"RO #{ro.id} is {ro.status}; only a booking that hasn't started can be a no-show")
    ro.status = "no_show"
    return ro.store_id, f"{ro.customer_name} didn't show up for the {ro.job_type}, so {fmt(ro.promised_at)} is freed up.", ro.id


def _walk_in(ev: EventIn, db: Session) -> tuple:
    if not ev.vin or not ev.job_type or not ev.duration_minutes:
        raise HTTPException(status_code=422, detail="A walk-in needs a VIN, a job type and a duration")
    if ev.duration_minutes <= 0 or ev.duration_minutes > 600:
        raise HTTPException(status_code=422, detail="Duration must be between 1 and 600 minutes")
    if not db.query(JobPart).filter(JobPart.job_type == ev.job_type).first():
        raise HTTPException(status_code=422, detail=f"Unknown job type: {ev.job_type}")
    try:
        car = decode_vin(ev.vin, db=db)
    except Exception:  # noqa: BLE001
        raise HTTPException(status_code=422, detail="That VIN couldn't be decoded") from None
    name = (ev.customer_name or "").strip() or f"Walk-in · {car['Model']}"
    now = service._now()
    new_id = (db.query(func.max(RepairOrder.id)).scalar() or 0) + 1
    promised = ceil_slot(now + timedelta(minutes=ev.duration_minutes + 60))
    ro = RepairOrder(
        id=new_id,
        vin=ev.vin.strip().upper(),
        store_id=ev.store_id,
        bay_id=None,
        tech_id=None,
        job_type=ev.job_type,
        customer_name=name,
        status="scheduled",
        scheduled_date=service._now().date(),
        promised_at=promised,
        duration_minutes=ev.duration_minutes,
    )
    db.add(ro)
    db.flush()
    return ev.store_id, f"Walk-in: {service.possessive(name)} {ev.job_type} ({ev.duration_minutes} min), promised {fmt(promised)}.", ro.id


def _part_late(ev: EventIn, db: Session) -> tuple:
    plan = db.query(Plan).filter(Plan.id == ev.plan_id).first() if ev.plan_id else None
    if plan and plan.status == "declined":
        raise HTTPException(status_code=409, detail="Nothing is on its way for this job: the customer declined the part")
    if not plan or plan.status != "approved":
        raise HTTPException(status_code=404, detail="Approved plan not found")
    hours = ev.delay_hours if ev.delay_hours is not None else ev.new_eta_hours
    if not hours or hours <= 0:
        raise HTTPException(status_code=422, detail="delay_hours (or new_eta_hours) must be more than 0")
    now = service._now()
    decision = dict(plan.chosen_option or {})
    current = [datetime.fromisoformat(c["arrives_at"]) for c in decision.get("options", []) if c.get("arrives_at")]
    was = max(current) if current else None
    # "2 hours late" means 2 hours after it was due (or from now, if it was already due).
    arrives = (max(was, now) if was else now) + timedelta(hours=hours) if ev.delay_hours is not None else now + timedelta(hours=hours)
    options = []
    for c in decision.get("options", []):
        options.append({**c, "arrives_at": arrives.isoformat(), "late_from": c.get("arrives_at"),
                        # the time first promised, so the supplier's record counts this delivery as late
                        "first_arrives_at": c.get("first_arrives_at") or c.get("arrives_at")})
    decision["options"] = options
    plan.chosen_option = decision  # reassign so the JSON change is saved
    ro = db.query(RepairOrder).filter(RepairOrder.id == plan.ro_id).first()
    late_by = f" {hours:g} {'hour' if hours == 1 else 'hours'}" if ev.delay_hours is not None else ""
    was_txt = f" (was {fmt(was)})" if was else ""
    return ro.store_id, f"The part for {ro.customer_name}'s car is{late_by} late: now arriving {fmt(arrives)}{was_txt}.", ro.id


def _approved_plan(ev: EventIn, db: Session) -> Plan:
    plan = db.query(Plan).filter(Plan.id == ev.plan_id).first() if ev.plan_id else None
    if plan and plan.status == "declined":
        raise HTTPException(status_code=409, detail="Nothing is on its way for this job: the customer declined the part")
    if not plan or plan.status != "approved":
        raise HTTPException(status_code=404, detail="Approved plan not found")
    if (plan.chosen_option or {}).get("held"):
        raise HTTPException(status_code=409, detail="That part is only held, not shipped: it waits for the customer's approval")
    if not (plan.chosen_option or {}).get("options"):
        raise HTTPException(status_code=409, detail="Nothing is on its way for this job: the customer declined the part")
    return plan


def _part_words(plan: Plan, db: Session) -> str:
    from models import Part

    nos = [c["part_no"] for c in (plan.chosen_option or {}).get("options", [])]
    cats = sorted({p.category for p in db.query(Part).filter(Part.part_no.in_(nos)).all()})
    return " and ".join(cats) or "part"


_FIT_JOBS: Dict[int, set] = {}  # ro_id -> the plan jobs that waited for the part just checked in


def _fit_bay(ro: RepairOrder, schedule: Dict[str, Any], db: Session, ids: Optional[set] = None) -> Optional[str]:
    """The bay the part goes to: where the job that fits it is planned now (or the car's next job)."""
    now = service._now()
    mine = sorted((j for j in schedule.get("jobs", []) if j["ro_id"] == ro.id and j.get("bay") and not j.get("done_at")
                   and datetime.fromisoformat(j["end"]) > now), key=lambda j: j["start"])
    # The job that waited for this part; else the next job not under way (the one the technician is told about)
    pick = (next((j for j in mine if ids and j.get("job_id") in ids), None)
            or next((j for j in mine if j.get("state") != "fixed"), None) or (mine[0] if mine else None))
    if pick:
        return pick["bay"]
    bay = db.query(Bay).filter(Bay.id == ro.bay_id).first() if ro.bay_id else None
    return bay.name if bay else None


def _part_arrived(ev: EventIn, db: Session) -> tuple:
    """The part is checked in at the store and taken to the car's bay: the job can go on now."""
    from models import Reservation, Stock

    plan = _approved_plan(ev, db)
    ro = db.query(RepairOrder).filter(RepairOrder.id == plan.ro_id).first()
    decision = dict(plan.chosen_option or {})
    if all(c.get("arrived_at") for c in decision.get("options", [])):
        raise HTTPException(status_code=409, detail="This part was already checked in")
    now = service._now()
    live = service.current(ro.store_id, db)
    _FIT_JOBS[ro.id] = {j.get("job_id") for j in live.get("jobs", []) if j["ro_id"] == ro.id and j.get("state") == "part_coming"}
    where = _fit_bay(ro, live, db, _FIT_JOBS[ro.id]) or "the bay"
    options = []
    for c in decision.get("options", []):
        if not c.get("arrived_at"):
            reliability.record(db, c, ro.id, now)  # on time or late, against the time first promised
            c = {**c, "arrived_at": now.isoformat(), "arrives_at": now.isoformat(), "delivered_to": where,
                 "first_arrives_at": c.get("first_arrives_at") or c.get("arrives_at")}
            res = db.query(Reservation).filter(Reservation.order_key == c.get("order_key")).first()
            if res:
                res.status = "received"
            if c.get("source_type") == "sister_store":
                # The unit has left the sister store: off its shelf and its reserved count
                stock = db.query(Stock).filter(Stock.store_id == c["source_id"], Stock.part_no == c["part_no"]).first()
                if stock:
                    stock.qty = max(0, stock.qty - 1)
                    stock.reserved = max(0, stock.reserved - 1)
        options.append(c)
    decision["options"] = options
    plan.chosen_option = decision  # reassign so the JSON change is saved
    part = _part_words(plan, db)
    was = "were" if part.endswith("s") or " and " in part else "was"
    return ro.store_id, f"The {part} for {ro.customer_name}'s car {was} checked in at {fmt(now)} and delivered to {where}.", ro.id


def _tell_tech(ro: RepairOrder, title: str, body: str, db: Session) -> None:
    """A phone notification for the technician on the job (if they turned notifications on)."""
    from models import User
    from workflow import push

    u = db.query(User).filter(User.role == "technician", User.tech_id == ro.tech_id).first() if ro.tech_id else None
    if u:
        push.notify(u.id, title, body, url=f"/#/tech/{u.id}", tag=f"part-{ro.id}", db=db)


def _part_wrong(ev: EventIn, db: Session) -> tuple:
    """The part that came can't be used: release it, leave that source out, and find another."""
    from models import Reservation, Stall, Stock
    from source.bad_parts import add_bad_source

    plan = _approved_plan(ev, db)
    problem = ev.problem or "wrong"
    ro = db.query(RepairOrder).filter(RepairOrder.id == plan.ro_id).first()
    part = _part_words(plan, db)
    sources = []
    for c in (plan.chosen_option or {}).get("options", []):
        add_bad_source(ro.id, c, db, problem, ev.reported_by, clock.now().isoformat())
        if not c.get("arrived_at"):  # checked in already: that delivery is on record, this adds what was wrong with it
            reliability.record(db, c, ro.id, clock.now(), problem)
        else:
            from models import Delivery

            last = (db.query(Delivery).filter(Delivery.ro_id == ro.id, Delivery.part_no == c.get("part_no"))
                    .order_by(Delivery.id.desc()).first())
            if last is not None:
                last.problem = problem
        sources.append(c["source"])
        res = db.query(Reservation).filter(Reservation.order_key == c.get("order_key")).first()
        if res:
            res.status = "returned" if problem == "wrong" else "written_off"
        if c.get("source_type") == "sister_store":
            stock = db.query(Stock).filter(Stock.store_id == c["source_id"], Stock.part_no == c["part_no"]).first()
            if stock and c.get("arrived_at"):
                # Already checked in (it left their shelf then): a wrong part goes back to them
                if problem == "wrong":
                    stock.qty += 1
            elif stock:
                stock.reserved = max(0, stock.reserved - 1)
                if problem == "damaged":
                    stock.qty = max(0, stock.qty - 1)  # the damaged unit can't go back on the shelf
    plan.status = "returned"
    # The stall that was waiting for this part (not just the newest one: a later note may have
    # opened another) is stuck again until another part is found.
    parts = [c["part_no"] for c in (plan.chosen_option or {}).get("options", [])]
    stalls = (db.query(Stall).filter(Stall.ro_id == ro.id, Stall.status.in_(("sourced", "open", "clear")))
              .order_by(Stall.id.desc()).all())
    stall = next((st for st in stalls if set(st.missing or []) & set(parts)), None) or (stalls[0] if stalls else None)
    if stall is not None:
        stall.status = "open"
        stall.missing = list(dict.fromkeys(list(stall.missing or []) + parts))
    was = "were" if part.endswith("s") or " and " in part else "was"
    came = f"{part} from {', '.join(sources)}" if sources else part
    what = f"{was} the wrong part" if problem == "wrong" else f"arrived damaged"
    them = "them" if was == "were" else "it"
    found = f" {ev.reported_by} found {them} in the bay." if ev.reported_by else " Reported at the parts counter."
    another = "new ones" if was == "were" else "another one"
    return ro.store_id, f"The {came} for {ro.customer_name}'s car {what}.{found} Missing Piece is finding {another}.", ro.id


def _log_return(ev: EventIn, store_id: int, ro_id: int, db: Session) -> None:
    """Where the unusable part went, so the stock counts add up: back to its source, or written off."""
    plan = db.query(Plan).filter(Plan.id == ev.plan_id).first()
    part = _part_words(plan, db)
    for c in (plan.chosen_option or {}).get("options", []):
        if ev.problem == "damaged":
            they = "they" if part.endswith("s") or " and " in part else "it"
            line = (f"Wrote off the damaged {part} from {c['source']}: {they} can't go back on a shelf. "
                    f"{c['source'].split(' - ')[0]} is left out for this part.")
            action = "part_written_off"
        else:
            back = " (back on its shelf)" if c.get("source_type") == "sister_store" and c.get("arrived_at") else ""
            line = f"Returned the wrong {part} to {c['source']}{back}. {c['source'].split(' - ')[0]} is left out for this car."
            action = "part_returned"
        audit(db, AGENT, action, {"ro_id": ro_id, "store_id": store_id, "plan_id": plan.id, "part_no": c["part_no"],
                                  "source": c["source"], "order_key": c.get("order_key")}, line)


@router.post("/events")
def post_event(ev: EventIn, background: BackgroundTasks, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """No-show, walk-in, late part, part arrived or wrong part: apply it, then re-plan the store's day."""
    # A delivery is checked in at the parts counter; anything else here is the manager's
    return apply_event(ev, background, db, "Parts counter" if ev.type == "part_arrived" else MANAGER)


def apply_event(ev: EventIn, background: BackgroundTasks, db: Session, actor: str) -> Dict[str, Any]:
    """A part event runs under its car's lock, read fresh: the parts counter and the background arrivals
    job can check in the same delivery at the same moment, and only one of them may."""
    plan = db.query(Plan).filter(Plan.id == ev.plan_id).first() if ev.plan_id else None
    if plan is None:
        return _apply_event(ev, background, db, actor)
    from workflow.locks import ro_lock

    with ro_lock(plan.ro_id):
        db.expire_all()
        return _apply_event(ev, background, db, actor)


def _apply_event(ev: EventIn, background: BackgroundTasks, db: Session, actor: str) -> Dict[str, Any]:
    handler = {"no_show": _no_show, "walk_in": _walk_in, "part_late": _part_late,
               "part_arrived": _part_arrived, "part_wrong": _part_wrong}[ev.type]
    store_id, message, ro_id = handler(ev, db)
    if ev.type == "part_wrong":
        part = _part_words(db.query(Plan).filter(Plan.id == ev.plan_id).first(), db)
        were = "were" if part.endswith("s") or " and " in part else "was"
        why = f"the {part} arrived damaged" if ev.problem == "damaged" else f"the {part} {were} the wrong part"
    else:
        why = {"no_show": "a no-show", "walk_in": "a walk-in", "part_late": "a late part",
               "part_arrived": "a part arrived"}[ev.type]
    from replan import spots

    before = spots.techs_before(ro_id, db) if ev.type == "part_arrived" else None
    # A part that arrived: its job starts as soon as anyone skilled is free, not only the technician who had it
    schedule = service.replan(store_id, ev.type, db, commit=False, note=message, focus_ro=ro_id,
                              fresh_ro=ro_id if ev.type == "part_arrived" else None)
    if ev.type == "part_arrived":
        ro = db.query(RepairOrder).filter(RepairOrder.id == ro_id).first()
        plan = db.query(Plan).filter(Plan.id == ev.plan_id).first()
        part = _part_words(plan, db)
        # The re-plan may have moved the job that fits it: the part goes where that job is now
        where = _fit_bay(ro, schedule, db, _FIT_JOBS.pop(ro.id, None)) or "the bay"
        decision = dict(plan.chosen_option or {})
        was_at = next((c.get("delivered_to") for c in decision.get("options", []) if c.get("delivered_to")), None)
        if was_at and was_at != where:
            decision["options"] = [{**c, "delivered_to": where} if c.get("delivered_to") == was_at else c
                                   for c in decision.get("options", [])]
            plan.chosen_option = decision
            message = message.replace(f"delivered to {was_at}", f"delivered to {where}")
            if schedule.get("changes"):
                schedule["changes"] = [c.replace(f"delivered to {was_at}", f"delivered to {where}") for c in schedule["changes"]]
        if spots.after_part(ro, part, before, schedule, db, bay=None if where == "the bay" else where) is None:
            _tell_tech(ro, f"{part[:1].upper()}{part[1:]} is here",
                       f"RO #{ro.id} · {ro.customer_name}'s {ro.job_type}: delivered to {where}. You can carry on.", db)
    audit(db, actor, ev.type, {"ro_id": ro_id, "store_id": store_id, **ev.model_dump(exclude_none=True)}, message)
    if ev.type == "part_wrong":
        _log_return(ev, store_id, ro_id, db)
    audit(db, AGENT, "bays_replanned", {"ro_id": ro_id, "store_id": store_id, "changes": schedule["changes"][:6]},
          f"Re-planned after {why}: "
          + (schedule["changes"][1] if len(schedule["changes"]) > 1 else "no other change to the day's plan"))
    db.commit()
    if ev.type == "part_wrong":
        from models import Stall
        from workflow.pipeline import run_in_background

        stall = db.query(Stall).filter(Stall.ro_id == ro_id, Stall.status == "open").order_by(Stall.id.desc()).first()
        if stall is not None:
            background.add_task(run_in_background, stall.id)  # the agent finds another, under the usual rules
    return {"event": ev.type, "message": message, "schedule": schedule}


@router.post("/repair-orders/{ro_id}/not-today")
def not_today_choice(ro_id: int, body: NotTodayIn, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """
    A car doesn't fit today. The manager chooses, and only then is the customer texted:
      overtime: the technician may stay up to OVERTIME_MINUTES past the shift; the text gives the new time today.
      tomorrow: the work that didn't fit is finished tomorrow; the text gives tomorrow's time.
    The re-plan is saved; the text (only the part and the time, never the internal reason) is
    returned as a draft for the manager to read and send.
    """
    ro = db.query(RepairOrder).filter(RepairOrder.id == ro_id).first()
    if not ro:
        raise HTTPException(status_code=404, detail=f"Repair order #{ro_id} not found")
    live = service.current(ro.store_id, db)
    entry = unscheduled_entry(live, ro.id)
    if entry is None:
        raise HTTPException(status_code=409, detail=f"{service.possessive(ro.customer_name)} car fits today: there is nothing to decide")
    who = service.possessive(ro.customer_name, True)
    if body.choice == "overtime":
        if entry.get("overtime_tried"):
            raise HTTPException(status_code=409, detail="Overtime is already approved and it still doesn't fit: book it for tomorrow")
        service.set_decision(ro.id, {"choice": "overtime"}, db)
        hours = settings.OVERTIME_MINUTES // 60
        note = f"Overtime approved (up to {hours} hours) for {service.possessive(ro.customer_name)} {entry['job_name']}."
        schedule = service.replan(ro.store_id, "overtime approved", db, commit=False, note=note, focus_ro=ro.id)
        job = pickup_job(schedule, ro.id)
        if job is None:
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail=f"Even with {hours} hours of overtime, {service.possessive(ro.customer_name)} {entry['job_name']} doesn't fit today. Book it for tomorrow instead.",
            )
        text, drafted_by = draft_for_job(job, service.told_pickup(ro.id, db) or {})
        pickup = datetime.fromisoformat(job["pickup_at"])
        what = f"{who} car will be ready at {fmt(pickup)} today, with overtime"
    else:
        ready = service.tomorrow_ready(ro, entry, db)
        service.set_decision(ro.id, {"choice": "tomorrow", "ready_at": ready.isoformat()}, db)
        note = f"{who} {entry['job_name']} is booked for tomorrow: ready tomorrow at {fmt(ready)}."
        schedule = service.replan(ro.store_id, "booked for tomorrow", db, commit=False, note=note, focus_ro=ro.id)
        text, drafted_by = draft_tomorrow(entry, ready)
        pickup = ready
        what = f"{who} car will be ready tomorrow at {fmt(ready)}"
    audit(db, MANAGER, "not_today_choice", {"ro_id": ro.id, "store_id": ro.store_id, "choice": body.choice}, what)
    audit(db, AGENT, "bays_replanned", {"ro_id": ro.id, "store_id": ro.store_id, "changes": schedule["changes"][:6]},
          schedule["changes"][1] if len(schedule["changes"]) > 1 else "No other change to the day's plan")
    db.commit()  # the text is not sent here: the manager reads the draft and presses Send
    return {
        "choice": body.choice,
        "pickup_at": pickup.isoformat(),
        "draft_text": text,
        "drafted_by": drafted_by,
        "schedule": service.with_told(schedule, db),
    }
