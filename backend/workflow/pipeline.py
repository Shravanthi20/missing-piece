"""
The agent's pipeline after a technician reports a missing part, and the rules for when it may
act on its own.

  1. Rank every way to get each missing part (source.router.get_options).
  2. Pick the best option per part, skipping sources a store manager has already declined.
  3. If a pick is another store's LAST unit, ask that store's manager first, and wait.
  4. Work out what the fix does to the day (replan.service.knock_on). A person decides when:
       - this customer's car would be later than promised, or not ready today (they need a text,
         and the manager checks it before it goes),
       - another customer would be later than they were promised or told (a pickup that moves
         but stays within that is noted in the log, not asked about),
       - it is new work the customer hasn't agreed to (a part outside the booked job),
       - a delivery time is unknown.
     Then the car's own store manager gets an approval request.
  5. Otherwise the agent approves the fix itself (same all-or-nothing approval as a manager's
     tap) and texts the customer that the part is on its way and the car is still on time
     (trust/auto_text.py).

Every step is written to the decision log, including the rule that sent it to a person.
"""
import threading
from datetime import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

import clock
from database import SessionLocal
from models import ApprovalRequest, AuditLog, Message, Part, Plan, RepairOrder, Stall, Stock, Store
from schemas import ApprovePlanIn
from trust.audit import AGENT, audit
from workflow.people import manager_of, store_label
from money import inr

AUTO_ACTOR = "Missing Piece (auto)"

# The parts that belong to each booked job: the customer has already agreed to these.
JOB_PARTS = {
    "brake job": {"brake pads", "brake rotors"},
    "oil change": {"oil filter", "engine oil"},
    "battery replacement": {"battery"},
    "alternator replacement": {"alternator"},
    "suspension repair": {"strut assembly"},
    "water pump replacement": {"water pump"},
}


def outside_booked_job(ro: RepairOrder, picks: List[Dict[str, Any]], db: Session) -> List[str]:
    """Parts in the fix that aren't part of the booked job: new work the customer must agree to."""
    booked = JOB_PARTS.get((ro.job_type or "").lower(), set())
    cats = {p.part_no: (p.category or p.part_no) for p in
            db.query(Part).filter(Part.part_no.in_([o["part_no"] for o in picks])).all()}
    return sorted({cats.get(o["part_no"], o["part_no"]) for o in picks} - booked)


def _fmt(dt: Optional[datetime]) -> str:
    return dt.strftime("%I:%M %p").lstrip("0") if dt else "an unknown time"


def _late_words(minutes: int) -> str:
    h, m = divmod(max(0, minutes), 60)
    return f"{h}h {m:02d}m" if h and m else (f"{h}h" if h else f"{m} min")


def pick_key(o: Dict[str, Any]) -> Dict[str, Any]:
    return {"part_no": o["part_no"], "source_type": o["source_type"], "source_id": o["source_id"]}


def _pick_summary(o: Dict[str, Any]) -> Dict[str, Any]:
    return {
        **pick_key(o),
        "source": o["source"],
        "total": o["total"],
        "total_known": o.get("total_known", True),
        "arrives_at": o.get("arrives_at"),
        "eta_hours": o.get("eta_hours"),
        "reason": o.get("reason", ""),
    }


def _requests(db: Session, ro_id: int, since: datetime, **filters) -> List[ApprovalRequest]:
    q = db.query(ApprovalRequest).filter(ApprovalRequest.ro_id == ro_id, ApprovalRequest.created_at >= since)
    for k, v in filters.items():
        q = q.filter(getattr(ApprovalRequest, k) == v)
    return q.order_by(ApprovalRequest.id).all()


def available(store_id: int, part_no: str, db: Session) -> int:
    s = db.query(Stock).filter(Stock.store_id == store_id, Stock.part_no == part_no).first()
    return max(0, (s.qty - s.reserved)) if s else 0


def run(stall_id: int, db: Session) -> Dict[str, Any]:
    """Advance one stuck job as far as the rules allow. Safe to call again at any time: runs for the
    same car wait their turn (workflow.locks), and each one starts from what the last one left."""
    from workflow.locks import ro_lock

    stall = db.query(Stall).filter(Stall.id == stall_id).first()
    if stall is None:
        return {"state": "nothing_to_do"}
    with ro_lock(stall.ro_id):
        db.expire_all()  # read what the run before this one committed
        return _run(stall_id, db)


def _run(stall_id: int, db: Session) -> Dict[str, Any]:
    from source.router import _picked_arrival, approve_plan, get_options
    from replan.service import knock_on

    stall = db.query(Stall).filter(Stall.id == stall_id).first()
    if stall is None or stall.status != "open" or not stall.missing:
        return {"state": "nothing_to_do"}
    ro = db.query(RepairOrder).filter(RepairOrder.id == stall.ro_id).first()
    since = stall.created_at
    # A manager's request that doesn't cover every part the job now needs (the technician reported
    # another part after it was raised) is out of date: approving it would leave the new part unsourced.
    missing_now = set(stall.missing or [])
    for r in _requests(db, ro.id, since, status="pending", kind="plan"):
        if r.picks and not missing_now <= {p["part_no"] for p in r.picks}:
            r.status, r.decided_by, r.decided_at = "closed", AUTO_ACTOR, datetime.utcnow()
            r.note = "Another part was reported for this job, so the agent checked again"
            audit(db, AGENT, "approval_withdrawn", {"ro_id": ro.id, "store_id": ro.store_id, "request_id": r.id},
                  f"Withdrew request #{r.id}: {ro.customer_name}'s job now needs another part, so the fix is re-checked as a whole.")
    db.commit()
    # Waiting on a person about this part. (An "ask the customer" card for work already on our
    # shelf, or a request on another of the car's stalls, doesn't stop the search for this part.)
    if [r for r in _requests(db, ro.id, since, status="pending") if r.kind != "new_work" and r.stall_id in (None, stall.id)]:
        return {"state": "waiting"}
    from source import no_source

    if (no_source.state(ro.id, db) or {}).get("choice") == "self":
        return {"state": "manager_sourcing"}  # the manager rejected the fix and is getting the part

    options = get_options(stall.id, db)  # ranks and saves the proposed plan (commits)
    plan = db.query(Plan).filter(Plan.id == options.plan_id).first() if options.plan_id else None
    if plan is None or plan.status != "proposed":
        return {"state": "nothing_to_do"}

    declined = {(r.part_no, r.source_store_id) for r in _requests(db, ro.id, since, kind="last_unit", status="rejected")}
    agreed = {(r.part_no, r.source_store_id) for r in _requests(db, ro.id, since, kind="last_unit", status="approved")}

    picks: List[Dict[str, Any]] = []
    missing = set(stall.missing or [])
    nowhere = [g["part_no"] for g in (plan.options or []) if g.get("part_no") in missing and not g["options"]]
    if nowhere:
        from source import no_source

        if no_source.state(ro.id, db):
            return {"state": "no_source_follow_up"}  # the manager already chose; the follow-up task is open
        req = no_source.raise_card(db, ro, stall, plan.id, nowhere)
        db.commit()
        return {"state": "no_source", "request": req.id}
    switched: List[str] = []
    for group in [g for g in (plan.options or []) if g.get("part_no") in missing]:
        usable = [o for o in group["options"]
                  if not (o["source_type"] == "sister_store" and (o["part_no"], o["source_id"]) in declined)]
        if usable:
            picks.append(usable[0])
            kept = [o for o in group["options"][:group["options"].index(usable[0])] if o["source_type"] == "sister_store"]
            if kept:
                o, what = usable[0], (group.get("category") or group.get("part_name") or "part").lower()
                when = f"arrives {_fmt(datetime.fromisoformat(o['arrives_at']))}" if o.get("arrives_at") else "delivery time to confirm"
                switched.append(f"{' and '.join(k['source'] for k in kept)} kept {'its' if len(kept) == 1 else 'their'} last "
                                f"{what}, so the plan now uses {o['source']} ({inr(o['total'])}, {when}).")
        elif group["options"]:
            return _ask_manager(db, ro, stall, plan, [], [f"Every source for the {group['category'] or group['part_name']} was declined. Choose how to get it."], None)

    if not picks:
        return {"state": "nothing_to_do"}

    # Another store's last unit: that store's manager decides first.
    asked = []
    for o in picks:
        if o["source_type"] != "sister_store" or (o["part_no"], o["source_id"]) in agreed:
            continue
        if available(o["source_id"], o["part_no"], db) <= 1:
            asked.append(_ask_store(db, ro, stall, plan, o))
    if asked:
        db.commit()
        return {"state": "waiting_store", "requests": [r.id for r in asked]}

    # What the fix does to the day, and whether the agent may act alone.
    arrival = _picked_arrival([{"arrives_at": o.get("arrives_at")} for o in picks])
    impact = knock_on(ro.store_id, ro.id, arrival, db)
    db.rollback()
    # Say why the source changed before anything else happens with it (once per change)
    logged = {r.reason for r in db.query(AuditLog).filter(AuditLog.action == "source_switched").all()
              if (r.input or {}).get("ro_id") == ro.id}
    for line in switched:
        if line not in logged:
            audit(db, AGENT, "source_switched", {"ro_id": ro.id, "store_id": ro.store_id, "plan_id": plan.id}, line)
    reasons = []
    pickup = datetime.fromisoformat(impact["pickup_at"]) if impact.get("pickup_at") else None
    if impact.get("not_today"):
        reasons.append(f"{ro.customer_name}'s car would not be ready today (promised {_fmt(ro.promised_at)}).")
    elif pickup and ro.promised_at and pickup > ro.promised_at:
        late = int((pickup - ro.promised_at).total_seconds() // 60)
        reasons.append(f"{ro.customer_name}'s car would be {_late_words(late)} late: ready {_fmt(pickup)}, promised {_fmt(ro.promised_at)}. Decide on compensation.")
    reasons += [e["text"] for e in impact.get("effects", []) if not e.get("still_on_time")]
    shuffled = [e for e in impact.get("effects", []) if e.get("still_on_time")]
    from trust.translate import repair_ok

    extra = outside_booked_job(ro, picks, db)
    from trust.holds import agreed

    customer_agreed = set(extra) <= agreed(ro.id, db)
    if extra and not customer_agreed:
        reasons.append(f"New work on top of the {ro.job_type}: {ro.customer_name} hasn't agreed to the {' and '.join(extra)} yet.")
    if any(o.get("arrives_at") is None for o in picks):
        reasons.append("No confirmed delivery time for " + ", ".join(o["source"] for o in picks if o.get("arrives_at") is None) + ".")
    total = sum(o["total"] for o in picks)
    if reasons:
        return _ask_manager(db, ro, stall, plan, picks, switched + reasons, {**impact, "promised_at": ro.promised_at.isoformat()})

    # Within the rules: the agent approves it, exactly as a manager's tap would.
    out = approve_plan(plan.id, ApprovePlanIn(manager_id=AUTO_ACTOR, options=[pick_key(o) for o in picks]), db)
    agreed_how = (f"{ro.customer_name} agreed to the {' and '.join(extra)} in the app" if extra
                  else "already-approved work")
    moved = "".join(f" {e['customer']}'s pickup moves {e['was']} → {e['now']}, still on time."
                    for e in shuffled)
    from trust.auto_text import already_told_on_time

    texted = ("No new text: the customer already has this pickup time." if already_told_on_time(db, ro, out.pickup_at)
              else "The customer is texted automatically: the car is still on time.")
    why = (f"Auto-approved: {agreed_how}, {ro.customer_name}'s car is ready {_fmt(out.pickup_at or pickup)}, promised {_fmt(ro.promised_at)}, "
           f"no other customer is later than promised and the delivery time is confirmed. {texted}" + moved)
    # One approval entry, where the tap goes (before the part is reserved), with the agent's reasons
    tap = (db.query(AuditLog).filter(AuditLog.action == "plan_approved", AuditLog.actor == AUTO_ACTOR)
           .order_by(AuditLog.id.desc()).all())
    tap = next((r for r in tap if (r.input or {}).get("plan_id") == plan.id), None)
    if tap is not None:
        tap.action, tap.actor, tap.reason = "auto_approved", AGENT, why
        tap.input = {**(tap.input or {}), "total": total}
    else:
        audit(db, AGENT, "auto_approved", {"ro_id": ro.id, "store_id": ro.store_id, "plan_id": plan.id, "total": total}, why)
    if out.pickup_at:
        from trust.auto_text import after_auto_approval

        names = [p.category for p in db.query(Part).filter(Part.part_no.in_([o["part_no"] for o in picks])).all()]
        after_auto_approval(db, ro, " and ".join(sorted(set(names))) or "part", arrival, out.pickup_at)
    db.commit()
    return {"state": "auto_approved", "plan_id": plan.id}


def last_unit_consent(db: Session, ro: RepairOrder, stall: Stall, part_no: str, store_id: int) -> str:
    """For taking another store's part: "free" (more than one there, or none needed), "agreed",
    "pending", "declined", or "ask" (it's their last one and nobody has asked yet)."""
    if store_id == ro.store_id or available(store_id, part_no, db) > 1:
        return "free"
    asked = [r for r in _requests(db, ro.id, stall.created_at, kind="last_unit")
             if r.part_no == part_no and r.source_store_id == store_id]
    for state in ("approved", "pending", "rejected"):
        if any(r.status == state for r in asked):
            return {"approved": "agreed", "pending": "pending", "rejected": "declined"}[state]
    return "ask"


def ask_store(db: Session, ro: RepairOrder, stall: Stall, plan: Plan, part_no: str, store_id: int) -> Optional[ApprovalRequest]:
    """Ask another store's manager for their last unit (used when a manager picks it by hand)."""
    for g in plan.options or []:
        for o in g.get("options", []):
            if o["part_no"] == part_no and o["source_type"] == "sister_store" and o["source_id"] == store_id:
                req = _ask_store(db, ro, stall, plan, o)
                db.commit()
                return req
    return None


def _ask_store(db: Session, ro: RepairOrder, stall: Stall, plan: Plan, o: Dict[str, Any]) -> ApprovalRequest:
    waiting = (db.query(ApprovalRequest)
               .filter(ApprovalRequest.kind == "last_unit", ApprovalRequest.status == "pending", ApprovalRequest.ro_id == ro.id,
                       ApprovalRequest.part_no == o["part_no"], ApprovalRequest.source_store_id == o["source_id"])
               .first())
    if waiting:  # that manager is already asked: one request, not two
        return waiting
    asking = db.query(Store).filter(Store.id == ro.store_id).first()
    part = db.query(Part).filter(Part.part_no == o["part_no"]).first()
    name = part.category if part else o["part_no"]
    req = ApprovalRequest(
        kind="last_unit", status="pending", store_id=o["source_id"], ro_id=ro.id, plan_id=plan.id, stall_id=stall.id,
        part_no=o["part_no"], source_store_id=o["source_id"], picks=[_pick_summary(o)],
        reasons=[f"{store_label(asking)} wants your last {name} ({o['part_no']}) for {ro.customer_name}'s car, which is stuck in a bay without it."],
        created_at=datetime.utcnow(),
    )
    db.add(req)
    db.flush()
    mgr = manager_of(o["source_id"], db)
    audit(db, AGENT, "approval_requested",
          {"ro_id": ro.id, "store_id": ro.store_id, "request_id": req.id, "kind": "last_unit", "part_no": o["part_no"], "from_store": o["source_id"]},
          f"{o['source']} has only one {name} left, so {mgr.name if mgr else 'its manager'} is asked before it is taken.")
    return req


def _ask_manager(db: Session, ro: RepairOrder, stall: Stall, plan: Plan, picks: List[Dict[str, Any]], reasons: List[str],
                 impact: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    # One card per job: two runs at once (a decision's follow-up and the "nobody on it" check) ask only once
    db.query(Stall).filter(Stall.id == stall.id).with_for_update().first()
    same = (db.query(ApprovalRequest).filter(ApprovalRequest.stall_id == stall.id, ApprovalRequest.kind == "plan",
                                             ApprovalRequest.status == "pending").first())
    if same is not None:
        db.commit()
        return {"state": "waiting_manager", "request": same.id}
    req = ApprovalRequest(
        kind="plan", status="pending", store_id=ro.store_id, ro_id=ro.id, plan_id=plan.id, stall_id=stall.id,
        part_no=picks[0]["part_no"] if picks else None, picks=[_pick_summary(o) for o in picks], reasons=reasons,
        impact=impact, created_at=datetime.utcnow(),
    )
    db.add(req)
    db.flush()
    mgr = manager_of(ro.store_id, db)
    audit(db, AGENT, "approval_requested",
          {"ro_id": ro.id, "store_id": ro.store_id, "request_id": req.id, "kind": "plan", "plan_id": plan.id},
          f"Needs {mgr.name if mgr else 'the manager'}: " + " ".join(reasons))
    db.commit()
    return {"state": "waiting_manager", "request": req.id}


def send_text(db: Session, ro: RepairOrder, text: str, actor: str, pickup_at: Optional[str] = None, how: str = "") -> Message:
    """Save a text to the customer (shown in their app as a notification; no real SMS in the demo)."""
    from replan.service import record_told
    from trust.translate import with_link
    from workflow.links import customer_link

    text = with_link(text, customer_link(ro.id, db))
    m = Message(ro_id=ro.id, text=text, sent_at=clock.now())
    db.add(m)
    db.flush()
    if pickup_at:
        record_told(ro.id, m.id, pickup_at, db)
    audit(db, actor, "customer_texted", {"ro_id": ro.id, "store_id": ro.store_id, "text": text},
          f"Told {ro.customer_name}: {text[:120]}" + (f" ({how})" if how else ""))
    db.commit()
    return m


def ask_about_shelf(ro: RepairOrder, stall: Stall, db: Session) -> Optional[ApprovalRequest]:
    """
    New work whose part is on our own shelf: nothing to order, but it's still the customer's money
    and time, so the manager asks her first (the job is tentative on the plan until she says yes).
    """
    from replan.service import current, replan
    from trust.customer_text import pickup_job
    from trust.holds import shelf_waiting

    waiting = shelf_waiting(ro, stall, db)
    if not waiting:
        return None
    open_req = (db.query(ApprovalRequest).filter(ApprovalRequest.ro_id == ro.id, ApprovalRequest.kind == "new_work",
                                                 ApprovalRequest.status.in_(("pending", "approved")),
                                                 ApprovalRequest.stall_id == stall.id).first())
    if open_req:
        return open_req
    cats = sorted({p.category for p in db.query(Part).filter(Part.part_no.in_(waiting)).all()})
    what = " and ".join(cats)
    schedule = replan(ro.store_id, "new work found", db, commit=False,
                      note=f"{ro.customer_name}'s {what} is on the shelf: planned, waiting for her yes.", focus_ro=ro.id)
    job = pickup_job(schedule, ro.id)
    reasons = [f"New work on top of the {ro.job_type}: {ro.customer_name} hasn't agreed to the {what} yet.",
               f"One is on our shelf, so nothing needs ordering."]
    if job and ro.promised_at and datetime.fromisoformat(job["pickup_at"]) > ro.promised_at:
        reasons.append(f"With it, {ro.customer_name}'s car would be ready {_fmt(datetime.fromisoformat(job['pickup_at']))}, "
                       f"promised {_fmt(ro.promised_at)}.")
    req = ApprovalRequest(kind="new_work", status="pending", store_id=ro.store_id, ro_id=ro.id, stall_id=stall.id,
                          part_no=waiting[0], picks=[], reasons=reasons,
                          impact={"pickup_at": job["pickup_at"] if job else None, "promised_at": ro.promised_at.isoformat()})
    db.add(req)
    db.flush()
    audit(db, AGENT, "approval_requested", {"ro_id": ro.id, "store_id": ro.store_id, "request_id": req.id, "kind": "new_work"},
          f"Needs {ro.customer_name}'s yes for the {what} (on our shelf). Asked the manager to check with her.")
    db.commit()
    return req


_queued: set = set()  # stalls with a run waiting to start
_queued_guard = threading.Lock()


def run_in_background(stall_id: int) -> None:
    """Background-task entry point: its own session, and never raises into the server.

    The run key is the stall: if a run for it is already waiting to start, this one is dropped,
    because the waiting run reads the latest state when it starts. One event, one run."""
    with _queued_guard:
        if stall_id in _queued:
            return
        _queued.add(stall_id)
    try:
        _run_in_background(stall_id)
    finally:
        with _queued_guard:
            _queued.discard(stall_id)


def _run_in_background(stall_id: int) -> None:
    from workflow.locks import ro_lock

    with SessionLocal() as db:
        stall = db.query(Stall).filter(Stall.id == stall_id).first()
        if stall is None:
            return
        ro_id = stall.ro_id
        db.rollback()
    with ro_lock(ro_id):
        with _queued_guard:
            _queued.discard(stall_id)  # started: a new event from here on gets its own run
        _run_locked(stall_id)


def _run_locked(stall_id: int) -> None:
    with SessionLocal() as db:
        try:
            run(stall_id, db)
        except Exception as exc:  # noqa: BLE001 - the stall stays open; a manager can still act
            db.rollback()
            from trust.audit import audit_now

            stall = db.query(Stall).filter(Stall.id == stall_id).first()
            audit_now(AGENT, "pipeline_stopped", {"ro_id": stall.ro_id if stall else None, "stall_id": stall_id},
                      f"The agent stopped and left this job for a person ({type(exc).__name__}: {str(exc)[:160]})")
