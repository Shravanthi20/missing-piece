from datetime import date, datetime, timedelta
from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from config import settings
from database import get_db
from models import Bay, JobPart, Plan, RepairOrder
from replan import service
from replan.service import ceil_slot, fmt
from spot.vin import decode_vin
from trust.audit import AGENT, MANAGER, audit
from trust.customer_text import draft_for_job, draft_tomorrow, pickup_job, unscheduled_entry

router = APIRouter()


class EventIn(BaseModel):
    type: Literal["no_show", "walk_in", "part_late"]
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
    new_eta_hours: Optional[float] = None  # or: the part now arrives this many hours from now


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
        options.append({**c, "arrives_at": arrives.isoformat(), "late_from": c.get("arrives_at")})
    decision["options"] = options
    plan.chosen_option = decision  # reassign so the JSON change is saved
    ro = db.query(RepairOrder).filter(RepairOrder.id == plan.ro_id).first()
    late_by = f" {hours:g} {'hour' if hours == 1 else 'hours'}" if ev.delay_hours is not None else ""
    was_txt = f" (was {fmt(was)})" if was else ""
    return ro.store_id, f"The part for {ro.customer_name}'s car is{late_by} late: now arriving {fmt(arrives)}{was_txt}.", ro.id


@router.post("/events")
def post_event(ev: EventIn, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """No-show, walk-in or late part: apply it, then re-plan the store's day."""
    handler = {"no_show": _no_show, "walk_in": _walk_in, "part_late": _part_late}[ev.type]
    store_id, message, ro_id = handler(ev, db)
    schedule = service.replan(store_id, ev.type, db, commit=False, note=message, focus_ro=ro_id)
    audit(db, MANAGER, ev.type, {"ro_id": ro_id, "store_id": store_id, **ev.model_dump(exclude_none=True)}, message)
    audit(db, AGENT, "bays_replanned", {"ro_id": ro_id, "store_id": store_id, "changes": schedule["changes"][:6]},
          schedule["changes"][1] if len(schedule["changes"]) > 1 else "No other change to the day's plan")
    db.commit()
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
