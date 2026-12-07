"""
A booked job whose own parts aren't on our shelf is sourced before anyone has to notice.

Every 15 seconds (with the other background jobs) the agent looks at today's open repair orders
whose booked start is within BOOKED_CHECK_LEAD_MINUTES: a part the booked job uses (a brake job:
pads and rotors) that isn't in stock, and isn't already being found, coming or waiting, goes
through Spot as a note from the agent, exactly like a technician's report. The pipeline then checks sister stores and suppliers; a booked job's own
part needs no customer approval.
"""
from datetime import datetime, timedelta
from typing import List

from sqlalchemy.orm import Session

import clock
from config import settings
from models import RepairOrder, Stall

OPEN = ("scheduled", "in_progress", "stalled")


def missing_booked(ro: RepairOrder, db: Session) -> List[str]:
    """Categories the booked job needs that aren't on the shelf and nobody is getting yet."""
    from workflow.views import booked_parts, part_states

    gone = [p["category"] for p in booked_parts(ro, db) if p["state"] == "not_in_stock"]
    if not gone:
        return []
    handled = {p.get("category") for p in part_states(ro, db)["parts"]}
    return [c for c in gone if c not in handled]


def check_at(ro: RepairOrder) -> datetime:
    """When the agent checks this booking's parts: the lead time before its booked start."""
    start = ro.starts_at or (ro.promised_at - timedelta(minutes=ro.duration_minutes))
    return start - timedelta(minutes=settings.BOOKED_CHECK_LEAD_MINUTES)


def source_booked_parts(db: Session, run_now: bool = False) -> List[int]:
    """Start finding every missing booked part; returns the stalls opened. run_now runs the pipeline inline (tests)."""
    from spot.router import NoteIn, post_note
    from workflow import pipeline

    started = []
    ros = (db.query(RepairOrder).filter(RepairOrder.scheduled_date == clock.now().date(), RepairOrder.status.in_(OPEN))
           .order_by(RepairOrder.promised_at).all())
    from workflow.locks import ro_lock

    now = clock.now()
    for ro in ros:
        if check_at(ro) > now or not missing_booked(ro, db):
            continue  # not yet: its parts are checked closer to its start
        with ro_lock(ro.id):
            # Checked again under the car's lock: a technician may have just reported the same part
            db.expire_all()
            cats = missing_booked(ro, db)
            stall = None
            for cat in cats:
                stall = post_note(NoteIn(ro_id=ro.id, note=f"Needs new {cat}. Not on our shelf for the booked {ro.job_type}.", booked=True), db)
            db.commit()
        if stall and stall.status == "open" and stall.missing:
            started.append(stall.id)
    for sid in started:
        if run_now:
            pipeline.run(sid, db)
            db.commit()
        else:
            pipeline.run_in_background(sid)
    return started


def run_check() -> None:
    """The background job."""
    from database import SessionLocal

    with SessionLocal() as db:
        try:
            source_booked_parts(db)
        except Exception:  # noqa: BLE001 - tried again in 15 seconds
            db.rollback()
