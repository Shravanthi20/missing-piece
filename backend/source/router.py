import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

import clock
from config import settings
from database import get_db
from models import Bay, Part, Plan, RepairOrder, Reservation, Stall, Stock, Store, Vehicle
from schemas import ApproveOut, ApprovePlanIn, OnTheWayOut, PlanOptionsOut, ReservationOut
from spot.router import _build_stall_out
from source.explain import explain
from source.options import option_reason, ranked_options
from source.reserve import OutOfStock, reserve
from spot.note_reader import llm_provider
from replan.service import knock_on, latest_schedule, replan
from trust.audit import AGENT, audit, audit_now
from trust.customer_text import draft_for_job, pickup_job, unscheduled_entry
from money import inr

router = APIRouter()

PENDING_AFTER_APPROVAL: List[str] = []  # reserve, re-plan, text and log all happen in the approval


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


_AI_RETRY: Dict[Tuple[int, str], float] = {}  # (stall, part) -> when the AI last failed to explain it


def _build_groups(stall: Stall, ro: RepairOrder, previous: List[Dict[str, Any]], db: Session) -> List[Dict[str, Any]]:
    """
    Ranked options per missing part. The AI explanation is reused while the numbers are unchanged.

    This is the one place the plan's order is made, so everything after it (the Found screen, the
    why-not comparison, the agent's auto-approval, the manager's request card, the approval and its
    fall-back to the next source) sees the same #1. The order is the real day's: the cost ranking
    (options.rank), then each safe source with a known arrival re-planned by CP-SAT and the one
    whose day misses the fewest promises first (why_not.rank_by_day).
    """
    prev_by_part = {g.get("part_no"): g for g in previous or [] if isinstance(g, dict)}
    from source.bad_parts import bad_sources, is_bad
    from source.why_not import rank_by_day

    ref = reference_time(stall, ro)
    bad = bad_sources(ro.id, db)  # sources that already sent a wrong or damaged one for this car
    by_part = [(part_no, [o for o in ranked_options(part_no, ro, ref, db) if not is_bad(o, bad)])
               for part_no in stall.missing or []]
    try:
        day_basis = rank_by_day(ro, [r for _, r in by_part], db, previous)["basis"]
    except Exception:  # noqa: BLE001 - the day can't be worked out: the cost ranking still stands
        day_basis = None
        for _, ranked in by_part:
            ranked.sort(key=lambda o: o["rank"])
            for o in ranked:
                o.pop("day", None)
    groups: List[Dict[str, Any]] = []
    for part_no, ranked in by_part:
        part = db.query(Part).filter(Part.part_no == part_no).first()
        for i, o in enumerate(ranked, start=1):
            o["rank"] = i
        prev = prev_by_part.get(part_no)
        # Reuse the last sentence while the numbers are unchanged. A template sentence (the AI was
        # off, slow or rate-limited) is retried at most once a minute, not on every screen refresh.
        retry_due = time.monotonic() - _AI_RETRY.get((stall.id, part_no), 0) > 60
        reusable = prev and (prev.get("explanation_by") == "AI" or llm_provider() is None or not retry_due)
        if ranked and reusable and prev.get("options") and _signature(prev["options"]) == _signature(
            [_jsonable(o) for o in ranked]
        ):
            top_reason, by = prev["options"][0]["reason"], prev.get("explanation_by", "template")
        else:
            top_reason, by = explain(ranked)
            if by != "AI" and llm_provider() is not None:  # the AI was tried and failed: wait a minute
                _AI_RETRY[(stall.id, part_no)] = time.monotonic()
        for o in ranked:
            o["reason"] = top_reason if o["rank"] == 1 else option_reason(o, ranked[0])
        groups.append(
            {
                "part_no": part_no,
                "part_name": part.name if part else part_no,
                "category": part.category if part else "",
                "explanation_by": by,
                "empty_reason": None if ranked else top_reason,
                "day_basis": day_basis,  # what the days on the options were worked out from (why_not reuses them)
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
        no_source=_no_source_out(ro, groups, object_session(stall)),
    )


def _no_source_out(ro: RepairOrder, groups: List[Dict[str, Any]], db: Session) -> Optional[Dict[str, Any]]:
    """When some part has no source at all: the four choices, or the one already made."""
    from source import no_source

    empty = [g for g in groups if not g["options"]]
    chosen = no_source.state(ro.id, db)
    if not empty and not chosen:
        return None
    cats = sorted({g["category"] or g["part_name"] for g in empty}) or (chosen or {}).get("parts", [])
    safe = all(no_source.safe_to_drive(c) for c in cats)
    return {"categories": cats, "safe": safe,
            "choices": [{"id": c, "label": no_source.LABELS[c], "enabled": c != "send_home" or safe} for c in no_source.CHOICES],
            "chosen": chosen}


@router.get("/stalls/{stall_id}/options", response_model=PlanOptionsOut)
def get_options(stall_id: int, db: Session = Depends(get_db)):
    """
    Every way to get each missing part, ranked by the day each one gives (re-planned for real),
    then by total cost, with the reason in plain words.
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
    previous = plan.options if plan else []
    groups = _build_groups(stall, ro, previous, db)
    ranking_changed = [_signature(g["options"]) for g in groups] != [_signature(g.get("options", [])) for g in previous or []]
    if plan is None:
        plan = Plan(ro_id=ro.id, options=groups, status="proposed")
        db.add(plan)
        db.flush()
    elif plan.options != groups:
        plan.options = groups
    if ranking_changed and groups and groups[0]["options"]:
        top = groups[0]["options"]
        audit(
            db,
            AGENT,
            "options_ranked",
            {"ro_id": ro.id, "store_id": ro.store_id, "plan_id": plan.id, "part_no": groups[0]["part_no"],
             "options": [{"rank": o["rank"], "source": o["source"], "total": o["total"], "eta_hours": o.get("eta_hours")} for o in top]},
            f"#1 {top[0]['source']} at {inr(top[0]['total'])}: {top[0].get('reason', '')}",
        )
    db.commit()  # saves any change and releases the lock
    db.refresh(plan)
    return _plan_out(plan, stall, ro, bay, store, vehicle)


def _last_unit(o: Dict[str, Any], db: Session) -> bool:
    """True when a sister-store option is that store's last free unit of the part."""
    s = db.query(Stock).filter(Stock.store_id == o["source_id"], Stock.part_no == o["part_no"]).first()
    return s is None or s.qty - s.reserved <= 1


def _check_last_units(plan: Plan, stall: Stall, groups: List[Dict[str, Any]], start: Dict[int, int], db: Session) -> None:
    """
    Another store's last unit is never taken until that store's manager agrees, whichever screen
    the approval comes from. Not asked yet: they are asked now and the approval waits.
    """
    from workflow import pipeline
    from workflow.views import manager_of, store_label

    ro = db.query(RepairOrder).filter(RepairOrder.id == plan.ro_id).first()
    for gi, g in enumerate(groups):
        if not g["options"]:
            continue
        o = g["options"][start[gi]]
        if o["source_type"] != "sister_store" or pipeline.available(o["source_id"], o["part_no"], db) < 1:
            continue  # sold out: reserving falls back to the next source below
        state = pipeline.last_unit_consent(db, ro, stall, o["part_no"], o["source_id"])
        if state in ("free", "agreed"):
            continue
        other = db.query(Store).filter(Store.id == o["source_id"]).first()
        mgr = manager_of(o["source_id"], db)
        who, there = (mgr.name if mgr else "their manager"), store_label(other)
        what = g.get("category") or g.get("part_name") or "part"
        if state == "ask":
            pipeline.ask_store(db, ro, stall, plan, o["part_no"], o["source_id"])
            db.commit()
            raise HTTPException(status_code=409, detail=f"{there} has only one {what} left, so {who} has been asked first. "
                                                        "Approve again once they agree, or pick another source.")
        db.rollback()
        if state == "pending":
            raise HTTPException(status_code=409, detail=f"Still waiting for {who} to agree to send {there}'s last {what}. "
                                                        "Approve again once they agree, or pick another source.")
        raise HTTPException(status_code=409, detail=f"{who} kept {there}'s last {what}. Pick another source.")


def _picked_arrival(chosen: List[Dict[str, Any]]) -> Optional[datetime]:
    """When every chosen part is in: the latest arrival, or None if any delivery time is unknown."""
    times = [c.get("arrives_at") for c in chosen]
    if not times or any(t is None for t in times):
        return None
    return max(datetime.fromisoformat(t) for t in times)


def _same(o: Dict[str, Any], pick: Dict[str, Any]) -> bool:
    return (o["part_no"] == pick.get("part_no") and o["source_type"] == pick.get("source_type")
            and o["source_id"] == pick.get("source_id") and bool(o.get("rush")) == bool(pick.get("rush")))


def _starts(plan: Plan, groups: List[Dict[str, Any]], picks: List[Dict[str, Any]]) -> Dict[int, int]:
    """
    The option picked for each part still missing (the first one if none was picked). Only saved
    options can be approved; a pick for a part the job no longer needs (it came back into stock)
    is ignored.
    """
    start = {gi: 0 for gi in range(len(groups))}
    for pick in picks:
        hit = next(((gi, oi) for gi, g in enumerate(groups) for oi, o in enumerate(g["options"]) if _same(o, pick)), None)
        if hit:
            start[hit[0]] = hit[1]
        elif stale_pick(plan, [pick]):
            raise HTTPException(status_code=409, detail=STALE)
    return start


STALE = "The ways to get this part changed since you opened it. Pick again from the updated list."


def stale_pick(plan: Plan, picks: List[Dict[str, Any]]) -> bool:
    """A pick that isn't among the plan's options now (the agent refreshed them: stock moved, a source was ruled out)."""
    return any(not any(_same(o, p) for g in (plan.options or []) for o in g["options"]) for p in picks)


@router.post("/plans/{plan_id}/preview")
def preview_plan(plan_id: int, payload: Optional[ApprovePlanIn] = None, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """
    Before the manager taps Approve: what approving these picks would do to the rest of the day.
    The car's own new pickup time, and every other customer whose pickup gets later or who no
    longer fits today. Nothing is reserved, moved or saved.
    """
    payload = payload or ApprovePlanIn()
    plan = db.query(Plan).filter(Plan.id == plan_id).first()
    if not plan:
        raise HTTPException(status_code=404, detail=f"Plan #{plan_id} not found")
    if plan.status != "proposed":
        raise HTTPException(status_code=409, detail=f"Plan #{plan_id} is {plan.status}, not proposed")
    stall = db.query(Stall).filter(Stall.ro_id == plan.ro_id, Stall.status == "open").order_by(Stall.id.desc()).first()
    missing = set(stall.missing or []) if stall else set()
    groups = [g for g in (plan.options or []) if g.get("part_no") in missing and g["options"]]
    start = _starts(plan, groups, payload.options or ([payload.option] if payload.option else []))
    chosen = [g["options"][start[gi]] for gi, g in enumerate(groups)]
    ro = db.query(RepairOrder).filter(RepairOrder.id == plan.ro_id).first()
    result = knock_on(ro.store_id, ro.id, _picked_arrival(chosen), db)
    db.rollback()  # a preview never changes anything
    return {"plan_id": plan.id, "ro_id": ro.id, **result, "lines": [e["text"] for e in result["effects"]]}


@router.get("/plans/{plan_id}/why-not")
def why_not_others(plan_id: int, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """
    Why not the other sources: the day re-planned for each source as if it were chosen (nothing is
    saved), and one sentence on why each one below #1 lost.
    """
    from source.why_not import why_not

    plan = db.query(Plan).filter(Plan.id == plan_id).first()
    if not plan:
        raise HTTPException(status_code=404, detail=f"Plan #{plan_id} not found")
    return why_not(plan, db)


@router.get("/repair-orders/{ro_id}/why-not")
def why_not_for_car(ro_id: int, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """The same comparison for a car's latest plan still being decided (the manager's Today page)."""
    from source.why_not import why_not

    plan = (db.query(Plan).filter(Plan.ro_id == ro_id, Plan.status == "proposed").order_by(Plan.id.desc()).first())
    if not plan:
        raise HTTPException(status_code=404, detail="No source is being decided for this car")
    return why_not(plan, db)


_CARD: Dict[str, Any] = {}


@router.get("/lend-risk")
def lend_risk_card() -> Dict[str, Any]:
    """The lending-risk model: what it learned and how well it did on 90 held-out days."""
    from lend_risk.model import evaluate, trained

    if not _CARD:
        h, m = trained()
        _CARD.update({
            "history": {"from": h.start.isoformat(), "days": h.days, "series": len(h.series),
                        "units": sum(sum(s) for s in h.series.values())},
            "restock_days": settings.LEND_RESTOCK_DAYS, "unsafe_at": settings.LEND_RISK_UNSAFE,
            "weekday": [round(x, 2) for x in m.weekday],
            "burstiness": {c: round(k, 2) for c, k in sorted(m.shape.items())},
            "holdout": evaluate(h),
        })
    return _CARD


class NoSourceIn(BaseModel):
    choice: str
    manager_id: Optional[str] = None


@router.post("/stalls/{stall_id}/no-source")
def no_source_choice(stall_id: int, payload: NoSourceIn, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Nothing has the part: the manager picks what happens next (logged, follow-up task, text drafted)."""
    from source import no_source

    stall = db.query(Stall).filter(Stall.id == stall_id).first()
    if stall is None:
        raise HTTPException(status_code=404, detail=f"Stall #{stall_id} not found")
    if stall.status != "open":
        raise HTTPException(status_code=409, detail="This job isn't waiting for a part any more")
    if no_source.state(stall.ro_id, db) and not no_source.card_for(stall.ro_id, db):
        raise HTTPException(status_code=409, detail="A choice was already made for this part: see the follow-up task")
    ro = db.query(RepairOrder).filter(RepairOrder.id == stall.ro_id).first()
    try:
        return no_source.choose(ro, stall, payload.choice, payload.manager_id or "Service manager", db)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


def _arrives_words(iso: str) -> str:
    """'in under a minute' for a part due in the same minute, else its clock time."""
    at = datetime.fromisoformat(iso)
    if (at - clock.now()).total_seconds() < 120:
        return "in under a minute"
    return at.strftime("%I:%M %p").lstrip("0")


@router.post("/plans/{plan_id}/approve", response_model=ApproveOut)
def approve_plan(plan_id: int, payload: Optional[ApprovePlanIn] = None, db: Session = Depends(get_db)):
    """
    The approval gate. Only while the plan is still "proposed", in one transaction:
      1. reserve (or order) each chosen part, falling back to the next option if a sister store just ran out
      2. re-plan the bays with the part's arrival time
      3. draft the customer's text and send it (simulated: saved on the repair order)
      4. mark the plan approved
    Every step is written to the audit log. If any step fails, everything is rolled back, so
    nothing is ordered, moved or sent, and the failure itself is logged.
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

    picks = payload.options or ([payload.option] if payload.option else [])
    start = _starts(plan, groups, picks)
    _check_last_units(plan, stall, groups, start, db)

    chosen: List[Dict[str, Any]] = []
    reservations: List[ReservationOut] = []
    for gi, g in enumerate(groups):
        options = g["options"]
        if not options:
            continue
        picked = options[start[gi]]
        done = None
        for o in options[start[gi]:]:
            if o is not picked and o["source_type"] == "sister_store" and _last_unit(o, db):
                continue  # never fall back onto another store's last unit: its manager hasn't been asked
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

    ro = db.query(RepairOrder).filter(RepairOrder.id == plan.ro_id).first()
    top_reason = groups[0]["options"][0].get("reason", "") if groups and groups[0]["options"] else ""
    # New work the customer hasn't agreed to: hold the parts (nothing shipped or ordered) and ask her first
    from trust.holds import hold_line, needs_customer

    on_hold = needs_customer(ro, [c["part_no"] for c in chosen], db)
    if on_hold:
        for c in chosen:
            res = db.query(Reservation).filter(Reservation.order_key == c["order_key"]).first()
            if res:
                res.status = "held"
            c["reservation"]["status"] = "held"
        reservations = [ReservationOut(**{**r.model_dump(), "status": "held"}) for r in reservations]
    try:
        # What the manager was shown before tapping: who else this moves (same as /preview).
        impact = knock_on(ro.store_id, ro.id, _picked_arrival(chosen), db)
        knock = [e["text"] for e in impact["effects"]]
        # The manager's tap comes first in the log; every step after it happened because of it.
        audit(db, payload.manager_id, "plan_approved",
              {"ro_id": ro.id, "store_id": ro.store_id, "plan_id": plan.id,
               "chosen": [{"source": c["source"], "part_no": c["part_no"], "total": c["total"]} for c in chosen],
               "knock_on": impact["effects"]},
              " ".join([top_reason or "Approved"] + knock))
        # Step 1 (above): reserve or order each chosen part; new work is only held until the customer says yes.
        for c in chosen:
            if on_hold:
                audit(db, AGENT, "part_held",
                      {"ro_id": ro.id, "store_id": ro.store_id, "plan_id": plan.id, "part_no": c["part_no"], "source": c["source"],
                       "order_key": c["order_key"], "total": c["total"], "arrives_at": c.get("arrives_at")},
                      hold_line(c, ro.customer_name))
                continue
            audit(
                db,
                AGENT,
                "part_ordered" if c["reservation"]["status"] == "ordered" else "part_reserved",
                {"ro_id": ro.id, "store_id": ro.store_id, "plan_id": plan.id, "part_no": c["part_no"], "source": c["source"],
                 "order_key": c["order_key"], "total": c["total"], "arrives_at": c.get("arrives_at")},
                f"{c['source']}: {c['part_no']}, {inr(c['total'])} total"
                + (f", arrives {_arrives_words(c['arrives_at'])}" if c.get("arrives_at") else ", delivery time to confirm")
                + (f" (chosen source {c['reservation']['fell_back_from']} had run out)" if c["reservation"].get("fell_back_from") else ""),
            )
        plan.chosen_option = {
            "approved_by": payload.manager_id,
            "approved_at": datetime.utcnow().isoformat() + "Z",
            "options": chosen,
            **({"held": True, "held_at": clock.now().isoformat()} if on_hold else {}),
        }
        plan.status = "approved"
        for other in db.query(Plan).filter(Plan.ro_id == plan.ro_id, Plan.status == "proposed", Plan.id != plan.id).all():
            other.status = "superseded"  # any other proposal for this job is now out of date
        # An older approval for the same part from the same source (e.g. a hold nobody answered) is
        # replaced by this one: one reservation, one plan, billed once.
        keys = {c.get("order_key") for c in chosen}
        for other in db.query(Plan).filter(Plan.ro_id == plan.ro_id, Plan.status == "approved", Plan.id != plan.id).all():
            left = [c for c in (other.chosen_option or {}).get("options", []) if c.get("order_key") not in keys]
            if len(left) < len((other.chosen_option or {}).get("options", [])):
                other.chosen_option = {**(other.chosen_option or {}), "options": left}
                if not left:
                    other.status = "superseded"
        for st in db.query(Stall).filter(Stall.ro_id == plan.ro_id, Stall.status == "open").all():
            st.status = "sourced"  # the bay is no longer stuck: its part is on the way

        # Step 2: re-plan the bays with the part's arrival time.
        schedule = replan(ro.store_id, f"approved plan #{plan.id}", db, plan=plan, commit=False, focus_ro=ro.id)
        changes = schedule["changes"]
        audit(db, AGENT, "bays_replanned", {"ro_id": ro.id, "store_id": ro.store_id, "plan_id": plan.id, "changes": changes[:6]},
              changes[0] if changes else "No change to the day's plan")

        # Step 3: draft the customer text and send it (simulated: saved on the repair order).
        # No text is sent here. A sent text can't be undone, so it never sits inside this
        # all-or-nothing step: after the commit the text is drafted, and the manager reads it and
        # presses Send. If the car doesn't fit today, the manager first chooses overtime or tomorrow.
        job = pickup_job(schedule, ro.id)
        not_today = None if job else unscheduled_entry(schedule, ro.id)
        held = None
        if not_today:
            held = f"{ro.customer_name}'s {not_today['job_name']} doesn't fit today: {not_today['reason']}"
            audit(db, AGENT, "customer_text_held", {"ro_id": ro.id, "store_id": ro.store_id, "reason": not_today["reason"]},
                  f"{held}. No text sent: the manager chooses overtime or tomorrow first")

        db.commit()
    except Exception as exc:  # noqa: BLE001 - any failure: stop, roll back everything, log what happened
        db.rollback()
        audit_now(AGENT, "approval_rolled_back", {"ro_id": plan.ro_id, "plan_id": plan_id},
                  f"Stopped and rolled back, so nothing was ordered, moved or sent ({type(exc).__name__}: {str(exc)[:200]})")
        raise HTTPException(status_code=500, detail="The approval was rolled back: nothing was ordered, moved or sent. Please try again.") from None

    pickup = schedule["pickups"].get(str(ro.id))
    draft, drafted_by = (None, None)
    if job:
        from replan.service import told_pickup

        try:  # drafting (the AI may be slow or down) happens after the commit and never undoes it
            draft, drafted_by = draft_for_job(job, told_pickup(ro.id, db) or {})
        except Exception:  # noqa: BLE001
            draft, drafted_by = None, None
    return ApproveOut(
        plan_id=plan.id,
        status=plan.status,
        approved_by=payload.manager_id,
        reservations=reservations,
        chosen=chosen,
        pending_steps=PENDING_AFTER_APPROVAL,
        replanned=True,
        pickup_at=datetime.fromisoformat(pickup) if pickup else None,
        changes=changes,
        draft_text=draft,
        drafted_by=drafted_by,
        decision_needed=held is not None,
        held_reason=held,
        knock_on=knock,
        waiting_for_customer=on_hold,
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
                held=bool(decision.get("held")),  # held for the customer's answer: not shipped yet
            )
        )
    return out
