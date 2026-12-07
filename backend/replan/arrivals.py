"""
Demo only: a part sent from a sister store is checked in at the bay by itself once its van is due
on the shop clock (the courier time after it was sent), exactly as if the parts counter pressed
"Part arrived". Moving the shop clock ahead checks in whatever fell due. Supplier orders are
checked in by a person.
"""
from typing import List

from fastapi import BackgroundTasks, HTTPException
from sqlalchemy.orm import Session

from config import settings
from models import Plan
from replan import service

PARTS_COUNTER = "Parts counter"  # who checks a delivery in


def due_transfers(db: Session) -> List[int]:
    """Approved, shipped sister-store transfers whose van is due and that nobody has checked in."""
    now = service._now()
    due = []
    for plan in db.query(Plan).filter(Plan.status == "approved").all():
        chosen = plan.chosen_option or {}
        opts = chosen.get("options") or []
        if chosen.get("held") or not opts or all(o.get("arrived_at") for o in opts):
            continue
        if not all(o.get("source_type") == "sister_store" for o in opts):
            continue
        times = [o.get("arrives_at") for o in opts]
        if all(times) and max(str(t) for t in times) <= now.isoformat():
            due.append(plan.id)
    return due


def arrive_due(db: Session) -> List[int]:
    from replan.router import EventIn, apply_event

    if not settings.DEMO_MODE:
        return []
    done = []
    for plan_id in due_transfers(db):
        try:
            apply_event(EventIn(type="part_arrived", plan_id=plan_id), BackgroundTasks(), db, PARTS_COUNTER)
        except HTTPException as exc:
            if exc.status_code != 409:
                raise
            db.rollback()  # checked in a moment ago by someone else (the counter, or the other arrivals run)
            continue
        done.append(plan_id)
    return done


def run_check() -> None:
    """The background job."""
    from database import SessionLocal

    with SessionLocal() as db:
        try:
            arrive_due(db)
        except Exception:  # noqa: BLE001 - tried again in a few seconds
            db.rollback()
