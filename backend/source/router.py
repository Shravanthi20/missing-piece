from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

import clock
from config import settings
from database import get_db
from models import Bay, Part, Plan, RepairOrder, Stall, Store, Vehicle
from schemas import ApproveOut, ApprovePlanIn, OnTheWayOut, PlanOptionsOut, ReservationOut
from spot.router import _build_stall_out
from source.explain import explain
from source.options import option_reason, ranked_options
from source.reserve import OutOfStock, reserve
from spot.note_reader import llm_provider
from replan.service import latest_schedule, replan

router = APIRouter()

PENDING_AFTER_APPROVAL = [
    "Text the customer and write the audit log (Phase 4)",
]


def _now() -> datetime:
    """The current local time (tests pin it)."""
    return clock.now()


def reference_time(stall: Stall, ro: RepairOrder) -> datetime:
    """
    When a part ordered now would start its journey: now, or the flag time if that is later.
    Counting from an old flag time would show arrivals that are already in the past.
    """
    now = _now()
    try:
        t = datetime.strptime((stall.flagged_at or "").strip().upper(), "%I:%M %p").time()
        return max(datetime.combine(ro.scheduled_date, t), now)
    except ValueError:
        return now


def _jsonable(option: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(option)
    if isinstance(out.get("arrives_at"), datetime):
        out["arrives_at"] = out["arrives_at"].isoformat()
    return out


def _signature(options: List[Dict[str, Any]]) -> List[Tuple]:
    return [(o["source_type"], o["source_id"], o["part_no"], o["total"], o.get("eta_hours")) for o in options]


def _build_groups(stall: Stall, ro: RepairOrder, previous: List[Dict[str, Any]], db: Session) -> List[Dict[str, Any]]:
    """Ranked options per missing part. The AI explanation is reused while the numbers are unchanged."""
    prev_by_part = {g.get("part_no"): g for g in previous or [] if isinstance(g, dict)}
    ref = reference_time(stall, ro)
    groups: List[Dict[str, Any]] = []
    for part_no in stall.missing or []:
        part = db.query(Part).filter(Part.part_no == part_no).first()
        ranked = ranked_options(part_no, ro, ref, db)
        prev = prev_by_part.get(part_no)
        reusable = prev and (prev.get("explanation_by") == "AI" or llm_provider() is None)
        if ranked and reusable and prev.get("options") and _signature(prev["options"]) == _signature(
            [_jsonable(o) for o in ranked]
        ):
            top_reason, by = prev["options"][0]["reason"], prev.get("explanation_by", "template")
        else:
            top_reason, by = explain(ranked)
        for o in ranked:
            o["reason"] = top_reason if o["rank"] == 1 else option_reason(o, ranked[0])
        groups.append(
            {
                "part_no": part_no,
                "part_name": part.name if part else part_no,
                "category": part.category if part else "",
                "explanation_by": by,
                "empty_reason": None if ranked else top_reason,
                "options": [_jsonable(o) for o in ranked],
            }
        )
    return groups


def _context(stall: Stall, db: Session):
    ro = db.query(RepairOrder).filter(RepairOrder.id == stall.ro_id).first()
    if not ro:
        raise HTTPException(status_code=404, detail=f"Repair order #{stall.ro_id} not found")
    bay = db.query(Bay).filter(Bay.id == ro.bay_id).first() if ro.bay_id else None
    store = db.query(Store).filter(Store.id == ro.store_id).first()
    vehicle = db.query(Vehicle).filter(Vehicle.vin == ro.vin).first()
    return ro, bay, store, vehicle


def _plan_out(plan: Optional[Plan], stall: Stall, ro, bay, store, vehicle) -> PlanOptionsOut:
    groups = (plan.options if plan else []) or []
    chosen = ((plan.chosen_option or {}).get("options") if plan else None) or []
    return PlanOptionsOut(
        plan_id=plan.id if plan else None,
        plan_status=plan.status if plan else "proposed",
        stall_id=stall.id,
        ro_id=ro.id,
        bay=bay.name if bay else "Unassigned",
        store_id=ro.store_id,
        store_name=store.name if store else "",
        vehicle_label=f"{vehicle.year} {vehicle.make} {vehicle.model} {vehicle.engine}" if vehicle else ro.vin,
        customer_name=ro.customer_name,
        promised_at=ro.promised_at,
        flagged_at=stall.flagged_at,
        reference_time=reference_time(stall, ro),
        idle_cost_per_hour=settings.IDLE_BAY_COST_PER_HOUR,
        loaner_cost=settings.LOANER_CAR_COST,
        options=groups[0]["options"] if groups else [],
        parts=groups,
        chosen=chosen,
        pickup_at=((plan.schedule or {}).get("pickups", {}).get(str(ro.id)) if plan else None),
    )


@router.get("/stalls/{stall_id}/options", response_model=PlanOptionsOut)
def get_options(stall_id: int, db: Session = Depends(get_db)):
    """
    Every way to get each missing part, ranked by total cost, with the reason in plain words.
    Saves the proposal as a plan with status "proposed"; nothing is reserved or ordered here.
    """
    stall = db.query(Stall).filter(Stall.id == stall_id).first()
    if not stall:
        raise HTTPException(status_code=404, detail=f"Stall #{stall_id} not found")
    ro, bay, store, vehicle = _context(stall, db)

    if stall.status in ("dismissed", "clear"):
        return _plan_out(None, stall, ro, bay, store, vehicle)

    # Lock the repair order so simultaneous loads can't each create a proposed plan.
    db.execute(select(RepairOrder.id).where(RepairOrder.id == ro.id).with_for_update())
    decided = (
        db.query(Plan)
        .filter(Plan.ro_id == ro.id, Plan.status == "approved")
        .order_by(Plan.id.desc())
        .first()
    )
    # A decided plan for this stall is shown as it was decided, never recomputed.
    if decided and decided.created_at >= stall.created_at:
        db.commit()
        return _plan_out(decided, stall, ro, bay, store, vehicle)
    latest = (
        db.query(Plan)
        .filter(Plan.ro_id == ro.id, Plan.status == "proposed")
        .order_by(Plan.id.desc())
        .first()
    )

    if not stall.missing:
        db.commit()
        return _plan_out(None, stall, ro, bay, store, vehicle)

    plan = latest
    groups = _build_groups(stall, ro, plan.options if plan else [], db)
    if plan is None:
        plan = Plan(ro_id=ro.id, options=groups, status="proposed")
        db.add(plan)
        db.commit()
        db.refresh(plan)
    elif plan.options != groups:
        plan.options = groups
        db.commit()
        db.refresh(plan)
    else:
        db.commit()  # release the lock
    return _plan_out(plan, stall, ro, bay, store, vehicle)


def _match(groups: List[Dict[str, Any]], pick: Dict[str, Any]) -> Tuple[int, int]:
    """Find a client's pick in the saved plan. Only saved options can be approved."""
    for gi, g in enumerate(groups):
        for oi, o in enumerate(g["options"]):
            if (
                o["part_no"] == pick.get("part_no")
                and o["source_type"] == pick.get("source_type")
                and o["source_id"] == pick.get("source_id")
            ):
                return gi, oi
    raise HTTPException(status_code=422, detail="That option is not part of this plan")


@router.post("/plans/{plan_id}/approve", response_model=ApproveOut)
def approve_plan(plan_id: int, payload: Optional[ApprovePlanIn] = None, db: Session = Depends(get_db)):
    """
    Approval gate, Source part only: lock the plan, reserve each chosen part (falling back to
    the next option if a sister store has just run out) and mark the plan approved, all in
    one transaction. Phase 4 extends this with the re-plan, customer text and audit log.
    """
    payload = payload or ApprovePlanIn()
    plan = db.execute(select(Plan).where(Plan.id == plan_id).with_for_update()).scalar_one_or_none()
    if not plan:
        raise HTTPException(status_code=404, detail=f"Plan #{plan_id} not found")

    if plan.status == "approved":
        chosen = (plan.chosen_option or {}).get("options", [])
        db.commit()
        return ApproveOut(
            plan_id=plan.id,
            status=plan.status,
            approved_by=(plan.chosen_option or {}).get("approved_by", ""),
            already_approved=True,
            reservations=[ReservationOut(**c["reservation"]) for c in chosen if c.get("reservation")],
            chosen=chosen,
            pending_steps=PENDING_AFTER_APPROVAL,
        )
    if plan.status != "proposed":
        db.rollback()
        raise HTTPException(status_code=409, detail=f"Plan #{plan_id} is {plan.status}, not proposed")

    stall = (
        db.query(Stall)
        .filter(Stall.ro_id == plan.ro_id, Stall.status == "open")
        .order_by(Stall.id.desc())
        .first()
    )
    if stall is None:
        db.rollback()
        raise HTTPException(status_code=409, detail="This job is no longer waiting on a part")
    still_missing = set(stall.missing or [])
    # Only parts the job still needs: a part that came back into stock is not ordered.
    groups: List[Dict[str, Any]] = [g for g in (plan.options or []) if g.get("part_no") in still_missing]
    if not groups or not any(g["options"] for g in groups):
        db.rollback()
        raise HTTPException(status_code=409, detail="Nothing on this plan is still missing; refresh the options")

    start = {gi: 0 for gi in range(len(groups))}
    picks = payload.options or ([payload.option] if payload.option else [])
    for pick in picks:
        gi, oi = _match(groups, pick)
        start[gi] = oi

    chosen: List[Dict[str, Any]] = []
    reservations: List[ReservationOut] = []
    for gi, g in enumerate(groups):
        options = g["options"]
        if not options:
            continue
        picked = options[start[gi]]
        done = None
        for o in options[start[gi]:]:
            try:
                res = reserve(
                    o["part_no"],
                    o["source_id"] if o["source_type"] == "sister_store" else None,
                    plan.ro_id,
                    o["order_key"],
                    source=o["source"],
                    db=db,
                    commit=False,
                )
            except OutOfStock:
                continue
            fell_back = picked["source"] if o is not picked else None
            r = ReservationOut(
                order_key=res.order_key,
                part_no=res.part_no,
                source=res.source,
                status=res.status,
                fell_back_from=fell_back,
            )
            done = {**o, "reservation": r.model_dump()}
            reservations.append(r)
            break
        if done is None:
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail=f"No option for {g['part_name']} could be reserved; refresh the options",
            )
        chosen.append(done)

    plan.chosen_option = {
        "approved_by": payload.manager_id,
        "approved_at": datetime.utcnow().isoformat() + "Z",
        "options": chosen,
    }
    plan.status = "approved"
    # Any other proposal for this job is now out of date.
    for other in db.query(Plan).filter(Plan.ro_id == plan.ro_id, Plan.status == "proposed", Plan.id != plan.id).all():
        other.status = "superseded"
    # The bay is no longer stuck: its part is on the way. Spot's GET /stalls lists open stalls
    # only, so the stall moves from "Stuck" to "Parts on the way" (GET /sourcing).
    for stall in db.query(Stall).filter(Stall.ro_id == plan.ro_id, Stall.status == "open").all():
        stall.status = "sourced"
    # Re-plan the bays with the part's arrival time. If the scheduler fails, the part is still
    # reserved and the old plan stays; the response says so rather than undoing the order.
    ro = db.query(RepairOrder).filter(RepairOrder.id == plan.ro_id).first()
    pickup_at, changes, replanned = None, [], False
    try:
        schedule = replan(ro.store_id, f"approved plan #{plan.id}", db, plan=plan, commit=False)
        pickup = schedule["pickups"].get(str(plan.ro_id))
        pickup_at = datetime.fromisoformat(pickup) if pickup else None
        changes, replanned = schedule["changes"], True
    except Exception:  # noqa: BLE001 - never lose an approval because the re-plan failed
        changes = ["The bays could not be re-planned automatically; plan them by hand."]
    db.commit()
    return ApproveOut(
        plan_id=plan.id,
        status=plan.status,
        approved_by=payload.manager_id,
        reservations=reservations,
        chosen=chosen,
        pending_steps=PENDING_AFTER_APPROVAL,
        replanned=replanned,
        pickup_at=pickup_at,
        changes=changes,
    )


@router.get("/sourcing", response_model=List[OnTheWayOut])
def parts_on_the_way(store_id: Optional[int] = None, db: Session = Depends(get_db)):
    """Approved stalls whose part is on its way: what was chosen, from where, and when it arrives."""
    q = db.query(Stall).filter(Stall.status == "sourced")
    out: List[OnTheWayOut] = []
    for stall in q.order_by(Stall.id.desc()).all():
        ro = db.query(RepairOrder).filter(RepairOrder.id == stall.ro_id).first()
        if not ro or (store_id and ro.store_id != store_id):
            continue
        plan = (
            db.query(Plan)
            .filter(Plan.ro_id == ro.id, Plan.status == "approved")
            .order_by(Plan.id.desc())
            .first()
        )
        decision = (plan.chosen_option or {}) if plan else {}
        chosen = decision.get("options", [])
        arrivals = [c["arrives_at"] for c in chosen if c.get("arrives_at")]
        live = latest_schedule(ro.store_id, db)
        pickup = (live.schedule.get("pickups", {}).get(str(ro.id)) if live else None) or None
        out.append(
            OnTheWayOut(
                stall=_build_stall_out(stall, db),
                plan_id=plan.id if plan else None,
                approved_by=decision.get("approved_by", ""),
                approved_at=decision.get("approved_at"),
                pickup_at=pickup,
                arrives_at=max(arrivals) if arrivals and len(arrivals) == len(chosen) else None,
                chosen=chosen,
            )
        )
    return out
