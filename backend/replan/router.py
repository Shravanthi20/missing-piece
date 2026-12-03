from datetime import date, timedelta
from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from database import get_db
from models import Bay, JobPart, Plan, RepairOrder
from replan import service
from replan.service import ceil_slot, fmt
from spot.vin import decode_vin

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
    new_eta_hours: Optional[float] = None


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
    ro = db.query(RepairOrder).filter(RepairOrder.id == ev.ro_id).first() if ev.ro_id else None
    if not ro:
        raise HTTPException(status_code=404, detail="Repair order not found")
    if ro.status != "scheduled":
        raise HTTPException(status_code=409, detail=f"RO #{ro.id} is {ro.status}; only a booking that hasn't started can be a no-show")
    ro.status = "no_show"
    return ro.store_id, f"{ro.customer_name} didn't show up for the {ro.job_type}, so {fmt(ro.promised_at)} is freed up."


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
    return ev.store_id, f"Walk-in: {service.possessive(name)} {ev.job_type} ({ev.duration_minutes} min), promised {fmt(promised)}."


def _part_late(ev: EventIn, db: Session) -> tuple:
    plan = db.query(Plan).filter(Plan.id == ev.plan_id).first() if ev.plan_id else None
    if not plan or plan.status != "approved":
        raise HTTPException(status_code=404, detail="Approved plan not found")
    if not ev.new_eta_hours or ev.new_eta_hours <= 0:
        raise HTTPException(status_code=422, detail="new_eta_hours must be more than 0")
    arrives = service._now() + timedelta(hours=ev.new_eta_hours)
    decision = dict(plan.chosen_option or {})
    options = []
    for c in decision.get("options", []):
        was = c.get("arrives_at")
        options.append({**c, "arrives_at": arrives.isoformat(), "eta_hours": ev.new_eta_hours, "late_from": was})
    decision["options"] = options
    plan.chosen_option = decision  # reassign so the JSON change is saved
    ro = db.query(RepairOrder).filter(RepairOrder.id == plan.ro_id).first()
    return ro.store_id, f"The part for {ro.customer_name}'s car is late: now arriving {fmt(arrives)}."


@router.post("/events")
def post_event(ev: EventIn, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """No-show, walk-in or late part: apply it, then re-plan the store's day."""
    handler = {"no_show": _no_show, "walk_in": _walk_in, "part_late": _part_late}[ev.type]
    store_id, message = handler(ev, db)
    schedule = service.replan(store_id, ev.type, db, commit=False, note=message)
    db.commit()
    return {"event": ev.type, "message": message, "schedule": schedule}
