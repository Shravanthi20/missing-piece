"""What each person sees: a technician's jobs, a manager's inbox and customers, a customer's car."""
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

import clock
from models import (
    ApprovalRequest, Bay, BillAdjustment, ChatMessage, Escalation, Handover, Message, Part, Payment, Plan,
    RepairOrder, Stall, Store, Technician, Vehicle,
)
from replan.service import latest_schedule
from workflow.billing import bill
from workflow.people import manager_of, store_label


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt else None


def shop_time(utc: Optional[datetime]) -> Optional[str]:
    """A row stamped in UTC, shown on the shop clock (which may run on demo time)."""
    if utc is None:
        return None
    return clock.from_utc(utc).isoformat()


def vehicle_label(ro: RepairOrder, db: Session) -> str:
    v = db.query(Vehicle).filter(Vehicle.vin == ro.vin).first()
    return f"{v.year} {v.make} {v.model} {v.engine}" if v else ro.vin


def part_name(part_no: str, db: Session) -> str:
    p = db.query(Part).filter(Part.part_no == part_no).first()
    return p.category if p else part_no


def done_by_plan(ro: RepairOrder, schedule: Optional[Dict[str, Any]], now: datetime) -> bool:
    """Every job of this car has reached its planned end on the shop clock (nobody tapped Done yet, e.g. after the
    clock skipped ahead), and nothing still holds it up: it counts as finished, never as late."""
    if not schedule or ro.status not in ("scheduled", "in_progress"):
        return False
    held = ({w["ro_id"] for w in schedule.get("waiting", [])} | {u["ro_id"] for u in schedule.get("unscheduled", [])}
            | {t["ro_id"] for t in schedule.get("tomorrow", [])})
    mine = [j for j in schedule.get("jobs", []) if j["ro_id"] == ro.id]
    return (bool(mine) and ro.id not in held and all(j.get("state") != "part_coming" for j in mine)
            and all(j.get("done_at") or datetime.fromisoformat(j["end"]) <= now for j in mine))


def ro_card(ro: RepairOrder, db: Session) -> Dict[str, Any]:
    bay = db.query(Bay).filter(Bay.id == ro.bay_id).first() if ro.bay_id else None
    tech = db.query(Technician).filter(Technician.id == ro.tech_id).first() if ro.tech_id else None
    store = db.query(Store).filter(Store.id == ro.store_id).first()
    live = latest_schedule(ro.store_id, db)
    planned = (live.schedule.get("pickups", {}).get(str(ro.id)) if live else None) or None
    pickup = planned
    shown = planned or _iso(ro.promised_at)
    finished = done_by_plan(ro, live.schedule if live else None, clock.now())
    if shown and ro.status != "completed" and not finished:
        now = clock.now()
        if datetime.fromisoformat(shown).replace(tzinfo=None) < now:
            pickup = now.replace(second=0, microsecond=0).isoformat()  # never a ready time that has already gone by
    return {
        "ro_id": ro.id,
        "customer": ro.customer_name,
        "vehicle": vehicle_label(ro, db),
        "vin": ro.vin,
        "job_type": ro.job_type,
        "status": ro.status,
        "bay": bay.name if bay else "Unassigned",
        "tech": tech.name if tech else "",
        "store_id": ro.store_id,
        "store": store_label(store),
        "promised_at": _iso(ro.promised_at),
        "pickup_at": pickup or _iso(ro.promised_at),
        "delayed": bool(pickup and ro.promised_at and datetime.fromisoformat(pickup) > ro.promised_at),
        "scheduled_date": ro.scheduled_date.isoformat(),
        "deferred": _deferred(ro, db), "skipped": _skipped(ro, db),
        "done_by_plan": finished,
    }


def _deferred(ro: RepairOrder, db: Session) -> List[Dict[str, Any]]:
    """Repairs this car's owner declined: on this visit, or still due from an earlier one."""
    from trust.deferred import deferred_for

    out = []
    for d in deferred_for(ro.vin, db):
        this_visit, by = d["ro_id"] == ro.id, d.get("by", "customer")
        if this_visit and by == "manager":
            continue  # the manager's own notice ("decided not to go ahead") already covers it
        out.append({"category": d["category"], "declined_at": d["declined_at"], "this_visit": this_visit, "by": by})
    return out


def _asking(ro: RepairOrder, db: Session) -> List[str]:
    from trust.holds import asking

    return asking(ro, db)


def _skipped(ro: RepairOrder, db: Session) -> Optional[Dict[str, Any]]:
    """A found repair the manager decided not to do on this visit."""
    from source.no_source import skipped

    return skipped(ro.id, db)


def _latest_stall(ro_id: int, db: Session) -> Optional[Stall]:
    """The job's stall: one still waiting for a part wins over a later note that found everything on the shelf."""
    rows = (db.query(Stall).filter(Stall.ro_id == ro_id, Stall.status.in_(["open", "sourced", "clear", "parked"]))
            .order_by(Stall.id.desc()).all())
    return next((r for r in rows if r.status != "clear"), rows[0] if rows else None)


def customer_escalation(ro_id: int, db: Session) -> Optional[Escalation]:
    """A customer waiting for a person: not the manager's own follow-up tasks about a part."""
    return (db.query(Escalation).filter(Escalation.ro_id == ro_id, Escalation.status == "open",
                                        (Escalation.note.is_(None)) | (Escalation.note != "follow-up")).first())


def _quiet_for(ro: RepairOrder, db: Session, seconds: int) -> bool:
    """Nothing was logged for this repair order in the last `seconds` (shop time)."""
    from models import AuditLog

    last = db.query(AuditLog).filter(AuditLog.input["ro_id"].as_integer() == ro.id).order_by(AuditLog.id.desc()).first()
    return last is None or (clock.now() - last.time).total_seconds() > seconds


def _searching(ro: RepairOrder, stall: Stall, db: Session) -> bool:
    """False when the agent stopped on this stall (an error) or a manager rejected its fix: nothing is searching."""
    from models import AuditLog

    # Rejected with nothing after it: an approved or newer request means the agent carried on
    last = (db.query(ApprovalRequest).filter(ApprovalRequest.ro_id == ro.id, ApprovalRequest.kind == "plan",
                                             ApprovalRequest.created_at >= stall.created_at)
            .order_by(ApprovalRequest.id.desc()).first())
    rejected = last is not None and last.status == "rejected"
    stopped = db.query(AuditLog).filter(AuditLog.action == "pipeline_stopped").all()
    return not rejected and not any((a.input or {}).get("stall_id") == stall.id for a in stopped)


def source_phone(option: Dict[str, Any]) -> Optional[str]:
    """A demo phone number for where a part comes from, fixed per sister store or supplier."""
    sid = option.get("source_id")
    if sid is None:
        return None
    return f"+91 80 {'4150' if option.get('source_type') == 'sister_store' else '4290'} {int(sid):04d}"


FIT_ACTIONS = ("part_fitted", "part_unfitted")


DONE_ACTIONS = ("job_done", "job_undone")


def done_pieces(ro_id: int, db: Session) -> Dict[int, Dict[str, Any]]:
    """Pieces of this car's work a technician said are finished: idx -> {at, by} (the last say wins)."""
    from models import AuditLog

    out: Dict[int, Dict[str, Any]] = {}
    rows = (db.query(AuditLog).filter(AuditLog.action.in_(DONE_ACTIONS), AuditLog.input["ro_id"].as_integer() == ro_id)
            .order_by(AuditLog.id).all())
    for r in rows:
        idx = int((r.input or {}).get("idx", 0))
        if r.action == "job_done":
            out[idx] = {**(r.input or {}), "at": (r.input or {}).get("at"), "by": r.actor}
        else:
            out.pop(idx, None)
    return out


def fitted(ro_id: int, db: Session) -> Dict[str, Dict[str, Any]]:
    """Parts the technician has ticked as fitted on this job: part_no -> {at, by} (the last tick wins)."""
    from models import AuditLog

    out: Dict[str, Dict[str, Any]] = {}
    rows = (db.query(AuditLog).filter(AuditLog.action.in_(FIT_ACTIONS), AuditLog.input["ro_id"].as_integer() == ro_id)
            .order_by(AuditLog.id).all())
    for r in rows:
        part_no = (r.input or {}).get("part_no")
        if r.action == "part_fitted":
            out[part_no] = {"at": (r.input or {}).get("at"), "by": r.actor}
        else:
            out.pop(part_no, None)
    return out


def part_states(ro: RepairOrder, db: Session) -> Dict[str, Any]:
    """Every part the job is waiting on, with where it stands: finding, waiting for a manager, coming."""
    stall = _latest_stall(ro.id, db)
    if stall is None:
        return {"stage": None, "parts": [], "stall_id": None, "problem": None, "notes": []}
    from trust.holds import shelf_waiting

    asking_here = set(shelf_waiting(ro, stall, db))  # new work on our shelf: don't fit it until she says yes
    held = [{"part_no": p, "name": part_name(p, db), "state": "ask" if p in asking_here else "on_shelf",
             "waiting_for": ro.customer_name if p in asking_here else None} for p in stall.held or []]
    parts: List[Dict[str, Any]] = []
    stage = ("waiting_customer" if asking_here else "clear") if stall.status == "clear" else None
    from source.bad_parts import last_problem

    problem = last_problem(ro.id, list(stall.missing or []), db)  # a wrong or damaged delivery for this job
    if stall.status == "sourced":
        from trust.holds import is_held, waiting_minutes

        plan = db.query(Plan).filter(Plan.ro_id == ro.id, Plan.status == "approved").order_by(Plan.id.desc()).first()
        on_hold = is_held(plan)
        for c in ((plan.chosen_option or {}).get("options", []) if plan else []):
            parts.append({"part_no": c["part_no"], "name": part_name(c["part_no"], db),
                          "state": "held" if on_hold else "delivered" if c.get("arrived_at") else "coming",
                          "waiting_for": ro.customer_name if on_hold else None,
                          "waiting_minutes": waiting_minutes(plan) if on_hold else None,
                          "source": c["source"], "source_phone": source_phone(c), "arrives_at": c.get("arrives_at"), "eta_hours": c.get("eta_hours"),
                          "delivered_to": c.get("delivered_to"), "arrived_at": c.get("arrived_at"),
                          "approved_by": (plan.chosen_option or {}).get("approved_by", "")})
        stage = ("waiting_customer" if on_hold else
                 "delivered" if parts and all(p["state"] == "delivered" for p in parts) else "coming")
    elif stall.status == "open":
        pending = (db.query(ApprovalRequest).filter(ApprovalRequest.ro_id == ro.id, ApprovalRequest.status == "pending",
                                                    ApprovalRequest.created_at >= stall.created_at).all())
        waiting = None
        if pending:
            r = pending[0]
            mgr = manager_of(r.store_id, db)
            store = db.query(Store).filter(Store.id == r.store_id).first()
            waiting = {"kind": r.kind, "who": mgr.name if mgr else "the manager", "store": store_label(store)}
        from source.no_source import state as no_source_state

        follow_up = None if waiting else no_source_state(ro.id, db)
        for p in stall.missing or []:
            parts.append({"part_no": p, "name": part_name(p, db),
                          "state": "waiting_approval" if waiting else ("manager" if follow_up["choice"] == "self" else "no_source")
                          if follow_up else "finding",
                          "waiting": waiting, "follow_up": follow_up})
        stage = "waiting_approval" if waiting else "no_source" if follow_up else "finding"
        if stage == "finding" and _searching(ro, stall, db) and _quiet_for(ro, db, 60):
            # Nothing pending and the agent isn't running (a typed note on the Stuck screen): the
            # manager picks the fix on the Found page, so say who it's waiting for
            mgr = manager_of(ro.store_id, db)
            waiting = {"kind": "plan", "who": mgr.name if mgr else "the manager", "store": ""}
            for x in parts:
                x["state"], x["waiting"] = "waiting_approval", waiting
            stage = "waiting_approval"
        if stage == "finding" and not _searching(ro, stall, db):
            # Nobody is asked and nothing is searching: say so, never a spinner that lies
            for x in parts:
                x["state"] = "stuck"
            stage = "stuck"
    elif stall.status == "parked":
        from source.no_source import state as no_source_state

        follow_up = no_source_state(ro.id, db)
        for p in stall.missing or []:
            parts.append({"part_no": p, "name": part_name(p, db), "state": "no_source", "follow_up": follow_up})
        stage = "no_source"
    cats = {p.part_no: p.category for p in db.query(Part).filter(Part.part_no.in_([x["part_no"] for x in parts + held])).all()} if parts or held else {}
    done = fitted(ro.id, db)
    for x in parts + held:
        x["category"] = cats.get(x["part_no"], "")
        x["fitted"] = x["part_no"] in done
        x["fitted_at"] = done.get(x["part_no"], {}).get("at")
        x["fitted_by"] = done.get(x["part_no"], {}).get("by")
    if problem:
        problem = {**problem, "category": _category(problem["part_no"], db)}
    return {"stage": stage, "parts": parts + held, "stall_id": stall.id, "problem": problem,
            "notes": [{"text": n.get("text"), "at": n.get("flagged_at")} for n in (stall.notes or [])]}


# ---------------------------------------------------------------- technician

def plan_jobs(tech_id: int, db: Session, finished: bool = False) -> List[Any]:
    """
    The technician's repair orders today as the live plan has them, with their placed jobs:
    [(ro, [plan job, ...])]. A car whose jobs the plan gives to someone else is not theirs any
    more, even if the booking still names them; a car the plan hasn't placed (waiting for a part)
    stays with whoever it is booked to. With finished, cars this technician finished today (ready
    for pickup, so off the plan) are listed too, with the pieces they did.
    """
    from models import Technician

    tech = db.query(Technician).filter(Technician.id == tech_id).first()
    if tech is None:
        return []
    q = db.query(RepairOrder).filter(RepairOrder.store_id == tech.store_id, RepairOrder.scheduled_date == clock.now().date())
    if not finished:
        q = q.filter(RepairOrder.status != "completed")
    ros = q.order_by(RepairOrder.promised_at).all()
    from replan.service import current

    placed: Dict[int, List[Dict[str, Any]]] = {}
    for j in current(tech.store_id, db).get("jobs", []):  # the live plan (saved as booked if nobody re-planned yet)
        placed.setdefault(j["ro_id"], []).append(j)
    out = []
    for ro in ros:
        if ro.status == "completed":
            did = sorted(({"idx": i, "label": d.get("label"), "state": "done", "bay": d.get("bay"), "tech_id": tech_id,
                           "start": d.get("start") or d["at"], "end": d["at"], "done_at": d["at"]}
                          for i, d in done_pieces(ro.id, db).items() if d.get("tech_id") == tech_id), key=lambda j: j["start"])
            if did:
                out.append((ro, did))
            continue
        js = placed.get(ro.id)
        mine = sorted((j for j in js if j.get("tech_id") == tech_id), key=lambda j: j["start"]) if js else []
        if (js and not mine) or (not js and ro.tech_id != tech_id):
            continue
        out.append((ro, mine))
    return out


def booked_parts(ro: RepairOrder, db: Session) -> List[Dict[str, Any]]:
    """
    The parts the booked job itself uses on this car (a brake job: pads and rotors), from the
    job's parts list and the store's shelf: on the shelf, or not in stock.
    """
    from spot.parts_map import parts_for_job
    from spot.stock_check import check_stock

    v = db.query(Vehicle).filter(Vehicle.vin == ro.vin).first()
    if not v:
        return []
    nos = []
    for cat in parts_for_job(ro.job_type, db):
        p = (db.query(Part).filter(Part.category == cat, Part.make == v.make, Part.model == v.model, Part.year_from <= v.year,
                                   Part.year_to >= v.year, Part.engine == v.engine).first())
        if p:
            nos.append((p.part_no, cat))
    stock = check_stock(ro.store_id, [n for n, _ in nos], db=db)
    done = fitted(ro.id, db)
    return [{"part_no": n, "name": part_name(n, db), "category": cat, "booked": True,
             "state": "on_shelf" if n in stock["held"] else "not_in_stock", "waiting_for": None,
             "fitted": n in done, "fitted_at": done.get(n, {}).get("at"), "fitted_by": done.get(n, {}).get("by")}
            for n, cat in nos]


def with_booked(ro: RepairOrder, states: Dict[str, Any], db: Session) -> Dict[str, Any]:
    """Part states for the technician: the booked job's own parts first, then anything reported on top."""
    have = {p.get("category") for p in states["parts"]} | {p["part_no"] for p in states["parts"]}
    own = [b for b in booked_parts(ro, db) if b["category"] not in have and b["part_no"] not in have]
    return {**states, "parts": own + states["parts"]}


def _owner(part: Dict[str, Any], found: Dict[str, int]) -> int:
    """Which piece of the car's work a part is for: a repair found during the job if the plan has one by that name, else the booked job."""
    cat = (part.get("category") or "").lower()
    return 0 if part.get("booked") or not cat else found.get(cat, 0)


def tech_jobs(tech_id: int, db: Session) -> List[Dict[str, Any]]:
    """The technician's jobs today (see plan_jobs), with their parts and plan times, by start time."""
    out = []
    for ro, mine in plan_jobs(tech_id, db, finished=True):
        card = {**ro_card(ro, db), **with_booked(ro, part_states(ro, db), db), "catalogue": catalogue(ro, db)}
        card["plan"] = None
        if mine:
            live = [] if ro.status == "completed" else [j for j in latest_schedule(ro.store_id, db).schedule.get("jobs", []) if j["ro_id"] == ro.id]
            found = {(j.get("label") or "").lower(): j["idx"] for j in (live or mine) if j.get("idx", 0) > 0}
            card["parts"] = [p for p in card["parts"] if _owner(p, found) in {j["idx"] for j in mine}]
            card["bay"] = mine[0].get("bay") or card["bay"]
            card["plan"] = {"start": mine[0]["start"], "end": max(j["end"] for j in mine),
                            "jobs": [{"idx": j["idx"], "label": j.get("label"), "state": j["state"], "bay": j.get("bay"),
                                      "start": j["start"], "end": j["end"], "done_at": j.get("done_at")} for j in mine]}
            # Who does the rest of this car's work after me (a repair found during it, given to someone else)
            card["next_with"] = next(({"tech": j.get("tech"), "label": j.get("label"), "start": j["start"]}
                                      for j in live if j.get("tech_id") != tech_id and j.get("tech")
                                      and j["start"] >= mine[-1]["start"]), None)
        out.append(card)
    return sorted(out, key=lambda c: (c["plan"] is None, (c["plan"] or {}).get("start") or "", c["promised_at"] or ""))


def catalogue(ro: RepairOrder, db: Session) -> List[str]:
    """The part categories that fit this car (what the technician can report)."""
    v = db.query(Vehicle).filter(Vehicle.vin == ro.vin).first()
    if not v:
        return []
    fits = (db.query(Part).filter(Part.make == v.make, Part.model == v.model, Part.year_from <= v.year,
                                  Part.year_to >= v.year, Part.engine == v.engine).all())
    return sorted({p.category for p in fits})


def reported_categories(ro: RepairOrder, db: Session) -> List[str]:
    """Part categories already reported on the job's latest stall (being found, waiting or coming)."""
    return sorted({p["category"] for p in part_states(ro, db)["parts"] if p.get("category")})


# ---------------------------------------------------------------- manager

def _category(part_no: Optional[str], db: Session) -> str:
    p = db.query(Part).filter(Part.part_no == part_no).first() if part_no else None
    return p.category if p else ""


def _lend_risk(r: ApprovalRequest, db: Session) -> Optional[Dict[str, Any]]:
    from source.options import lend_risk
    from workflow.pipeline import available

    lender = db.query(Store).filter(Store.id == r.source_store_id).first() if r.source_store_id else None
    if not lender or not r.part_no:
        return None
    return lend_risk(lender, r.part_no, max(1, available(lender.id, r.part_no, db)))


def approval_out(r: ApprovalRequest, db: Session) -> Dict[str, Any]:
    from trust.holds import needs_customer, new_work

    ro = db.query(RepairOrder).filter(RepairOrder.id == r.ro_id).first()
    asking = db.query(Store).filter(Store.id == ro.store_id).first() if ro else None
    plan = db.query(Plan).filter(Plan.id == r.plan_id).first() if r.plan_id else None
    alternatives = []
    if plan and r.kind == "plan":
        for g in plan.options or []:
            alternatives.append({"part_no": g["part_no"], "part_name": g.get("part_name", g["part_no"]),
                                 "category": g.get("category", ""),
                                 "options": [{k: o.get(k) for k in ("part_no", "source_type", "source_id", "source", "total",
                                                                    "total_known", "arrives_at", "eta_hours", "reason", "rank", "lend_risk", "order_key",
                                                                    "rush", "rush_note", "reliability_note", "quoted_eta_hours")}
                                             for o in g["options"]]})
    stall = db.query(Stall).filter(Stall.id == r.stall_id).first() if r.stall_id else None
    return {
        "id": r.id,
        "kind": r.kind,
        "status": r.status,
        "store_id": r.store_id,
        "ro": ro_card(ro, db) if ro else None,
        "asking_store": store_label(asking),
        "part_no": r.part_no,
        "part_name": part_name(r.part_no, db) if r.part_no else "",
        "category": _category(r.part_no, db),
        "picks": r.picks or [],
        "reasons": r.reasons or [],
        "impact": r.impact,
        "alternatives": alternatives,
        "plan_id": r.plan_id,
        # New work the customer hasn't agreed to: approving holds the part and asks her ("Approve & ask")
        "needs_customer": bool(ro and r.kind == "plan" and needs_customer(ro, [p.get("part_no") for p in (r.picks or [])], db)),
        "plan_status": plan.status if plan else None,
        "note": stall.note if stall else "",
        # Who read the technician's note, and why not the AI when keyword rules did
        "read_by": stall.read_by if stall else None,
        "why_not_ai": ((stall.notes or [{}])[-1] or {}).get("why_not_ai") if stall else None,
        "created_at": shop_time(r.created_at),
        "age_seconds": max(0, int((clock.now() - clock.from_utc(r.created_at)).total_seconds())),
        "decided_by": r.decided_by,
        "decided_at": shop_time(r.decided_at),
        "decision_note": r.note,
        "available_here": None,
        "stall_id": r.stall_id,
        # Rejecting can drop the repair only when it's work the customer didn't book
        "new_work": bool(ro and r.kind == "plan" and new_work(ro, [p.get("part_no") for p in (r.picks or [])]
                                                         or ([r.part_no] if r.part_no else []), db)),
        # Asked for our last unit: how likely we are to run short ourselves if we send it
        "lend_risk": _lend_risk(r, db) if r.kind == "last_unit" else None,
        # Nothing has the part: may the car go home without it?
        "safe_to_drive": (r.impact or {}).get("safe") if r.kind == "no_source" else None,
    }


def contact(ro: RepairOrder) -> Dict[str, str]:
    """Demo phone and number plate, fixed per repair order so search finds the same car every time."""
    return {"phone": f"+91 98450 {ro.id % 100000:05d}", "plate": f"KA 05 MP {ro.id % 10000:04d}"}


# One label per car, most urgent first; the filter chips use the flags, which can overlap
STATES = ("needs_ok", "waiting_customer", "waiting_part", "late", "in_service", "booked", "ready")


def _car_state(ro: RepairOrder, card: Dict[str, Any], store_id: int, db: Session) -> Dict[str, Any]:
    stage = part_states(ro, db)["stage"]
    needs_ok = db.query(ApprovalRequest).filter(ApprovalRequest.ro_id == ro.id, ApprovalRequest.status == "pending",
                                                ApprovalRequest.store_id == store_id).first() is not None
    ready = ro.status == "completed" or bool(card.get("done_by_plan"))  # its planned end has passed: finished, not late
    flags = {
        "needs_ok": needs_ok,
        "waiting_customer": stage == "waiting_customer" and not ready,
        "waiting_part": stage in ("finding", "waiting_approval", "no_source", "coming") and not ready,
        "late": bool(card["delayed"]) and not ready,
        "in_service": ro.status in ("in_progress", "stalled") and not ready,
        "booked": ro.status == "scheduled" and not ready,
        "ready": ready,
    }
    return {"state": next(s for s in STATES if flags[s]) if any(flags.values()) else "booked",
            "flags": [s for s in ("needs_ok", "waiting_part", "late", "ready") if flags[s]]}


def customers(store_id: int, db: Session) -> List[Dict[str, Any]]:
    today = clock.now().date()
    ros = (db.query(RepairOrder).filter(RepairOrder.store_id == store_id, RepairOrder.scheduled_date == today)
           .order_by(RepairOrder.promised_at).all())
    out = []
    for ro in ros:
        esc = db.query(Escalation).filter(Escalation.ro_id == ro.id, Escalation.status == "open").first()
        last = db.query(ChatMessage).filter(ChatMessage.ro_id == ro.id).order_by(ChatMessage.id.desc()).first()
        b = bill(ro, db)
        card = ro_card(ro, db)
        if ro.status == "completed" and b["paid"] and not esc:
            continue  # paid and gone: nothing left to do today
        out.append({
            **card, **contact(ro), **_car_state(ro, card, store_id, db),
            "escalation": {"id": esc.id, "reason": esc.reason, "opened_at": esc.opened_at.isoformat()} if esc else None,
            "last_chat": {"sender": last.sender, "text": last.text, "at": last.created_at.isoformat()} if last else None,
            "bill_total": b["total"], "bill_due": b["due"], "paid": b["paid"],
            "handover": _handover(ro.id, db),
        })
    # Escalated conversations first, then late cars, then by pickup time.
    return sorted(out, key=lambda c: (c["escalation"] is None, not c["delayed"] or c["state"] == "ready", c["pickup_at"] or ""))


def _shop_time(utc: Optional[datetime]) -> Optional[str]:
    """A wall-clock UTC stamp on the shop's (possibly demo-shifted) clock."""
    if utc is None:
        return None
    return _iso(clock.from_utc(utc))


def approvals_for(ro: RepairOrder, db: Session) -> List[Dict[str, Any]]:
    """Every decision asked of a person about this car today, newest first."""
    out = []
    for r in (db.query(ApprovalRequest).filter(ApprovalRequest.ro_id == ro.id).order_by(ApprovalRequest.id.desc()).all()):
        mgr = manager_of(r.store_id, db)
        store = db.query(Store).filter(Store.id == r.store_id).first()
        out.append({"id": r.id, "kind": r.kind, "status": r.status, "who": mgr.name if mgr else "the manager",
                    "store": store_label(store), "part_no": r.part_no,
                    "pick": (r.picks or [{}])[0].get("source"), "total": (r.picks or [{}])[0].get("total"),
                    "reason": (r.reasons or [""])[0], "asked_at": _shop_time(r.created_at),
                    "decided_by": r.decided_by, "decided_at": _shop_time(r.decided_at)})
    return out


# ---------------------------------------------------------------- customer

def ready_at(ro: RepairOrder, db: Session) -> Optional[datetime]:
    """When the car was ready: the "it's ready" text the agent sent when the last piece was done."""
    for m in db.query(Message).filter(Message.ro_id == ro.id).order_by(Message.id.desc()).all():
        if (m.facts or {}).get("kind") == "ready":
            return m.sent_at
    return None


def handed_over(ro_id: int, db: Session) -> Optional[str]:
    """When the car went back to its customer (shop clock), if it has."""
    from models import AppState

    row = db.query(AppState).filter(AppState.key == f"handed_over:{ro_id}").first()
    return row.value if row else None


def _handover(ro_id: int, db: Session) -> Dict[str, Any]:
    h = db.query(Handover).filter(Handover.ro_id == ro_id).first()
    return {"mode": h.mode if h else "store", "address": h.address if h else None}


def chat(ro_id: int, db: Session) -> List[Dict[str, Any]]:
    return [{"id": m.id, "sender": m.sender, "author": m.author, "text": m.text, "at": m.created_at.isoformat()}
            for m in db.query(ChatMessage).filter(ChatMessage.ro_id == ro_id).order_by(ChatMessage.id).all()]


def _text_note(m: Message, lang: str, db: Session) -> Dict[str, Any]:
    """A text from the service team as the app shows it: in the customer's language, with the
    English kept for "Show English". The SMS's "Tap the link to approve" becomes "tap Approve below"."""
    from trust import translate

    en = translate.versions(m.text, "en", m.facts)
    local = translate.local_for(m, lang, db) if lang != "en" else None
    return {"id": f"t{m.id}", "kind": "text", "title": "Message from the service team", "text": en["app"],
            "text_local": local["app"] if local else None, "lang": lang if local else "en",
            "asks": en["asks"], "at": m.sent_at.isoformat()}


def notifications(ro: RepairOrder, db: Session, lang: str = "en") -> List[Dict[str, Any]]:
    # Newest first; texts sent in the same instant keep the order they were sent (the sort is stable)
    items = [_text_note(m, lang, db) for m in db.query(Message).filter(Message.ro_id == ro.id).order_by(Message.id.desc()).all()]
    items += [{"id": f"a{a.id}", "kind": "bill", "title": "Your bill changed", "at": a.created_at.isoformat(),
               "text": f"{a.reason}: {'-' if a.amount < 0 else '+'}₹{abs(a.amount):,.0f} (by {a.by})"}
              for a in db.query(BillAdjustment).filter(BillAdjustment.ro_id == ro.id).order_by(BillAdjustment.id.desc()).all()]
    items += [{"id": f"p{p.id}", "kind": "payment", "title": "Payment received", "at": p.paid_at.isoformat(),
               "text": f"₹{p.amount_paise / 100:,.2f} paid · {p.provider_payment_id}"}
              for p in db.query(Payment).filter(Payment.ro_id == ro.id, Payment.status == "paid").all() if p.paid_at]
    return sorted(items, key=lambda n: n["at"], reverse=True)


def _wait_offer(ro: RepairOrder, db: Session) -> Optional[Dict[str, Any]]:
    from source.no_source import wait_offer

    return wait_offer(ro, db)


def _rebook(ro: RepairOrder, db: Session) -> Optional[Dict[str, Any]]:
    """Her part is here and her car is at home: the times she can pick (source/rebook.py)."""
    from source.rebook import offer

    return offer(ro, db)


def car_status(ro: RepairOrder, db: Session, lang: Optional[str] = None) -> Dict[str, Any]:
    from trust import translate
    from trust.deferred import declined, warning_for

    lang = lang or translate.customer_lang(ro.id, db)
    card = ro_card(ro, db)
    parts = part_states(ro, db)
    stage = parts["stage"]
    extra = [p for p in parts["parts"] if p["state"] != "on_shelf"]
    for p in extra:
        # Nobody has the part: never "found" to the customer, while the manager decides or after.
        # update_by is the follow-up deadline her text promises (None until the manager chooses).
        if (p.get("waiting") or {}).get("kind") == "no_source":
            p["state"] = "no_source"
        if p["state"] == "no_source":
            p["update_by"] = (p.get("follow_up") or {}).get("due_at")
    if any(p["state"] == "no_source" for p in extra) and stage == "waiting_approval":
        stage = "no_source"
    if ro.status == "completed":
        step = 4
    elif stage in ("coming", "delivered"):
        step = 3
    elif stage in ("finding", "waiting_approval", "waiting_customer", "no_source"):
        step = 2
    elif ro.status in ("in_progress", "stalled"):
        step = 1
    else:
        step = 0
    steps = ["Booked", "In service", "Extra repair found", "Part on the way", "Ready for pickup"]
    from spot.parts_map import parts_for_job

    own = set(parts_for_job(ro.job_type, db))
    for p in extra:
        p["booked"] = (p.get("category") or "") in own  # a part the booked job needs, not a repair found during it
    if not extra:
        steps = ["Booked", "In service", "Ready for pickup"]
        step = 2 if ro.status == "completed" else min(step, 1)
    elif all((p.get("category") or "") in own for p in extra):
        # Only the booked job's own parts are coming: no "extra repair" was found on this car
        steps = ["Booked", "In service", "Part on the way", "Ready for pickup"]
        step = 3 if ro.status == "completed" else 2 if stage in ("coming", "delivered") else min(step, 1)
    elif all(p["state"] == "ask" for p in extra):
        steps.remove("Part on the way")  # the part is on our shelf: nothing to wait for
        step = 3 if ro.status == "completed" else min(step, 2)
    handed = handed_over(ro.id, db)
    if ro.status == "completed":
        steps = steps + ["Car handed over"]
        step = len(steps) - 1 if handed else len(steps) - 2
    esc = customer_escalation(ro.id, db)
    mgr = manager_of(ro.store_id, db)
    return {
        **card,
        "manager": mgr.name if mgr else "the service manager",
        "steps": steps,
        "step": step,
        "extra_parts": extra,
        "notifications": notifications(ro, db, lang),
        "repair_ok": translate.repair_ok(ro.id, db),
        # Found repairs still waiting for her answer (a yes or "Not now" is per repair, not per visit)
        "awaiting_ok": _asking(ro, db),
        "repair_declined": declined(ro.id, db),
        # Found but not done today (the manager's call): she still hears about it, with the risk
        "not_today": _skipped(ro, db),
        # After "Not today": take the car home or leave it here (safe to drive), or why it stays (not safe)
        "wait_offer": _wait_offer(ro, db),
        "rebook": _rebook(ro, db),
        # Shown before "Not now" is confirmed: what can happen without the repair
        "decline_warnings": [{"part": p.get("category") or p["name"], **warning_for(p.get("category") or "")} for p in extra],
        "bill": bill(ro, db),
        "handover": _handover(ro.id, db),
        "handed_over_at": handed,
        "ready_at": (lambda r: r.isoformat() if r else None)(ready_at(ro, db)),
        "chat": chat(ro.id, db),
        "escalated": esc is not None,
    }
