from datetime import date, datetime, timedelta
from typing import List, Optional
from fastapi import APIRouter, Body, Depends, HTTPException
from sqlalchemy.orm import Session

from database import get_db
from models import Bay, NightWarning, Part, RepairOrder, Stall, Technician, Vehicle
from schemas import (
    NightCheckIn,
    NightCheckOut,
    NoteIn,
    PartStatusItem,
    StallOut,
    StallsResponse,
)
from spot.night_check import _build_warning_out, night_check
from spot.note_reader import read_note
from spot.parts_map import parts_for_job
from spot.stock_check import check_stock
from spot.vin import fit_part

router = APIRouter()


def _build_stall_out(
    stall: Stall, db: Session, confidence: Optional[float] = None
) -> StallOut:
    ro = db.query(RepairOrder).filter(RepairOrder.id == stall.ro_id).first()
    bay = db.query(Bay).filter(Bay.id == ro.bay_id).first() if ro and ro.bay_id else None
    tech = (
        db.query(Technician).filter(Technician.id == ro.tech_id).first()
        if ro and ro.tech_id
        else None
    )
    vehicle = db.query(Vehicle).filter(Vehicle.vin == ro.vin).first() if ro else None
    vehicle_label = (
        f"{vehicle.year} {vehicle.make} {vehicle.model} {vehicle.engine}"
        if vehicle
        else (ro.vin if ro else "")
    )

    parts_detail: List[PartStatusItem] = []
    for pno in stall.missing or []:
        part = db.query(Part).filter(Part.part_no == pno).first()
        parts_detail.append(
            PartStatusItem(
                part_no=pno,
                category=part.category if part else "unknown",
                name=part.name if part else pno,
                status="0 in stock",
                available_qty=0,
            )
        )
    for pno in stall.held or []:
        part = db.query(Part).filter(Part.part_no == pno).first()
        parts_detail.append(
            PartStatusItem(
                part_no=pno,
                category=part.category if part else "unknown",
                name=part.name if part else pno,
                status="In stock · held",
                available_qty=1,
            )
        )

    needs_human = stall.read_by == "unrecognized" or (
        not stall.missing and not stall.held
    )
    if needs_human and not parts_detail:
        parts_detail.append(
            PartStatusItem(
                part_no="UNRECOGNIZED",
                category="unknown",
                name="Unrecognized note",
                status="needs a person to check",
                available_qty=0,
            )
        )

    return StallOut(
        id=stall.id,
        ro_id=stall.ro_id,
        bay=bay.name if bay else "Unassigned",
        vin=ro.vin if ro else "",
        vehicle_label=vehicle_label,
        tech_name=tech.name if tech else "Technician",
        note=stall.note,
        missing=stall.missing or [],
        held=stall.held or [],
        parts_detail=parts_detail,
        read_by=stall.read_by,
        confidence=confidence,
        needs_human_check=needs_human,
        flagged_at=stall.flagged_at,
        status=stall.status,
        created_at=stall.created_at,
    )


@router.post("/notes", response_model=StallOut)
def post_note(payload: NoteIn, db: Session = Depends(get_db)):
    """
    Phase 1 entry point: read a technician's note for an RO, match job + discovered
    part to the car's VIN, check stock (soft-holding available parts), and create a Stall.
    """
    ro = db.query(RepairOrder).filter(RepairOrder.id == payload.ro_id).first()
    if not ro:
        raise HTTPException(status_code=404, detail=f"Repair order #{payload.ro_id} not found")

    note_res = read_note(payload.note, db=db)
    discovered_category = note_res.get("part_category")
    read_by = note_res.get("read_by", "unrecognized")
    confidence = note_res.get("confidence", 0.0)

    # Expand original job parts + discovered part from technician's note
    categories = parts_for_job(ro.job_type, db=db)
    if discovered_category and discovered_category not in categories:
        categories.insert(0, discovered_category)

    part_nos: List[str] = []
    if read_by != "unrecognized":
        for cat in categories:
            matched = fit_part(ro.vin, cat, db=db)
            if matched:
                part_nos.append(matched)

    stock_res = check_stock(ro.store_id, part_nos, db=db)

    flagged_at = payload.flagged_at or datetime.now().strftime("%I:%M %p").lstrip("0")
    ro.status = "stalled"

    stall = Stall(
        ro_id=ro.id,
        note=payload.note,
        missing=stock_res["missing"],
        held=stock_res["held"],
        read_by=read_by,
        status="open",
        flagged_at=flagged_at,
    )
    db.add(stall)
    db.commit()
    db.refresh(stall)

    return _build_stall_out(stall, db, confidence=confidence)


@router.get("/stalls", response_model=StallsResponse)
def get_stalls(db: Session = Depends(get_db)):
    """Return all open stalls and night-before warnings."""
    stalls = (
        db.query(Stall)
        .filter(Stall.status == "open")
        .order_by(Stall.id.desc())
        .all()
    )
    tomorrow = date.today() + timedelta(days=1)
    warnings = (
        db.query(NightWarning)
        .filter(NightWarning.check_date >= date.today())
        .order_by(NightWarning.check_date.asc(), NightWarning.ro_id.asc())
        .all()
    )
    return StallsResponse(
        stalls=[_build_stall_out(s, db) for s in stalls],
        night_warnings=[_build_warning_out(w, db) for w in warnings],
    )


@router.post("/checks/night", response_model=NightCheckOut)
def run_night_check(
    payload: Optional[NightCheckIn] = Body(default=None),
    db: Session = Depends(get_db),
):
    """Run the night-before stock check for tomorrow's (or specified date's) bookings."""
    target = (payload.date if payload and payload.date else None) or (
        date.today() + timedelta(days=1)
    )
    warnings = night_check(target_date=target, db=db)
    return NightCheckOut(
        check_date=target,
        warnings_count=len(warnings),
        warnings=warnings,
    )
