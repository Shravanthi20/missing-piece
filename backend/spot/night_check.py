from datetime import date, timedelta
from typing import List, Optional
from sqlalchemy.orm import Session

import clock
from database import SessionLocal
from models import Bay, NightWarning, Part, RepairOrder, Vehicle
from schemas import NightWarningOut, PartStatusItem
from spot.parts_map import parts_for_job
from spot.stock_check import check_stock
from spot.vin import fit_part


def _build_warning_out(warning: NightWarning, db: Session) -> NightWarningOut:
    ro = db.query(RepairOrder).filter(RepairOrder.id == warning.ro_id).first()
    bay = db.query(Bay).filter(Bay.id == ro.bay_id).first() if ro and ro.bay_id else None
    vehicle = db.query(Vehicle).filter(Vehicle.vin == warning.vin).first()
    vehicle_label = (
        f"{vehicle.year} {vehicle.make} {vehicle.model} {vehicle.engine}"
        if vehicle
        else warning.vin
    )

    missing_detail: List[PartStatusItem] = []
    for pno in warning.missing_parts or []:
        part = db.query(Part).filter(Part.part_no == pno).first()
        missing_detail.append(
            PartStatusItem(
                part_no=pno,
                category=part.category if part else "unknown",
                name=part.name if part else pno,
                status="0 in stock",
                available_qty=0,
            )
        )

    return NightWarningOut(
        id=warning.id,
        check_date=warning.check_date,
        ro_id=warning.ro_id,
        vin=warning.vin,
        vehicle_label=vehicle_label,
        bay=bay.name if bay else "",
        job_type=warning.job_type,
        missing_parts=warning.missing_parts or [],
        held_parts=warning.held_parts or [],
        missing_detail=missing_detail,
    )


def night_check(
    target_date: Optional[date] = None, db: Optional[Session] = None
) -> List[NightWarningOut]:
    """
    Check tomorrow's repair orders against stock, expand jobs into parts,
    fit them to each VIN, and record warnings for any missing parts.
    """
    check_date = target_date or (clock.today() + timedelta(days=1))
    own_session = db is None
    session = db or SessionLocal()
    try:
        # Idempotent refresh for check_date
        session.query(NightWarning).filter(NightWarning.check_date == check_date).delete()
        session.flush()

        ros = (
            session.query(RepairOrder)
            .filter(
                RepairOrder.scheduled_date == check_date,
                RepairOrder.status.in_(["scheduled", "in_progress"]),
            )
            .all()
        )

        created: List[NightWarning] = []
        for ro in ros:
            categories = parts_for_job(ro.job_type, db=session)
            part_nos: List[str] = []
            for cat in categories:
                matched = fit_part(ro.vin, cat, db=session)
                if matched:
                    part_nos.append(matched)

            if not part_nos:
                continue

            stock_res = check_stock(ro.store_id, part_nos, db=session)
            if stock_res["missing"]:
                warning = NightWarning(
                    check_date=check_date,
                    ro_id=ro.id,
                    vin=ro.vin,
                    job_type=ro.job_type,
                    missing_parts=stock_res["missing"],
                    held_parts=stock_res["held"],
                )
                session.add(warning)
                created.append(warning)

        session.commit()
        for w in created:
            session.refresh(w)

        return [_build_warning_out(w, session) for w in created]
    finally:
        if own_session:
            session.close()
