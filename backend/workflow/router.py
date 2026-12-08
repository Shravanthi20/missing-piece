"""
Role-based API: technicians report, store managers decide what the agent may not do alone,
customers follow their car, chat, choose how to get it back and pay.
"""
import hashlib
import logging
import hmac
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

import clock
from config import settings
from database import get_db
from models import (
    ApprovalRequest, BillAdjustment, ChatMessage, Escalation, Handover, Part, Payment, Plan, RepairOrder, Stall, Stock, Store,
    User,
)
from schemas import ApprovePlanIn, NoteIn
from trust.audit import AGENT, audit, recent
from workflow import assistant, handover, notices, pipeline, push, views, voice
from workflow.billing import bill
from workflow.people import can_see_ro, current_user, manager_of, require, store_label

router = APIRouter()


def _ro(ro_id: int, db: Session) -> RepairOrder:
    ro = db.query(RepairOrder).filter(RepairOrder.id == ro_id).first()
    if ro is None:
        raise HTTPException(status_code=404, detail=f"Repair order #{ro_id} not found")
    return ro


def _user_out(u: User) -> Dict[str, Any]:
    return {"id": u.id, "name": u.name, "role": u.role, "title": u.title, "store_id": u.store_id, "tech_id": u.tech_id, "ro_id": u.ro_id}


def _chat(db: Session, ro: RepairOrder, sender: str, author: str, text: str) -> ChatMessage:
    m = ChatMessage(ro_id=ro.id, sender=sender, author=author, text=text, created_at=clock.now())
    db.add(m)
    db.flush()
    return m


# ------------------------------------------------------------------ sign-in

@router.get("/auth/users")
def directory(db: Session = Depends(get_db)):
    """The demo sign-in list: managers, technicians and today's customers."""
    today = clock.now().date()
    users = db.query(User).order_by(User.id).all()
    ros = {r.id: r for r in db.query(RepairOrder).all()}
    out: Dict[str, List[Dict[str, Any]]] = {"manager": [], "technician": [], "customer": []}
    for u in users:
        item = _user_out(u)
        if u.role == "customer":
            ro = ros.get(u.ro_id)
            if not settings.DEMO_MODE or not ro or ro.scheduled_date != today:
                continue  # outside the demo, customers only ever come in through their own link
            from workflow.links import token_for

            item.update(vehicle=views.vehicle_label(ro, db), job_type=ro.job_type, link=token_for(ro.id, db))
        out.setdefault(u.role, []).append(item)
    db.commit()  # links made for the first time are kept
    return out


@router.get("/auth/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    out = _user_out(user)
    if user.role == "technician":
        out.update(_availability(user, db))
    return out


def _availability(user: User, db: Session) -> Dict[str, Any]:
    from models import Technician

    t = db.query(Technician).filter(Technician.id == user.tech_id).first()
    return {"available": t is None or t.available is not False, "away_reason": t.away_reason if t else None,
            "away_since": t.away_since.isoformat() if t and t.away_since else None}


# ------------------------------------------------------------------ phone notifications

class PushSubIn(BaseModel):
    subscription: Dict[str, Any]
    page: str = ""


@router.get("/push/key")
def push_key(db: Session = Depends(get_db)):
    """The server's public key, for the app to subscribe to Web Push. None: push is off (the app falls back)."""
    return {"key": push.public_key(db)}


@router.post("/push/subscribe")
def push_subscribe(payload: PushSubIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    push.subscribe(user, payload.subscription, payload.page, db)
    return {"ok": True}


@router.post("/push/unsubscribe")
def push_unsubscribe(payload: PushSubIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    push.unsubscribe((payload.subscription or {}).get("endpoint", ""), db)
    return {"ok": True}


# ------------------------------------------------------------------ technician

class ReportIn(BaseModel):
    ro_id: int
    note: str = ""
    parts: List[str] = Field(default_factory=list)  # part categories picked from the car's catalogue


@router.get("/tech/jobs")
def my_jobs(user: User = Depends(current_user), db: Session = Depends(get_db)):
    require(user, "technician")
    jobs = views.tech_jobs(user.tech_id, db)
    for j in jobs:
        j["handover"] = handover.latest_for(j["ro_id"], user.tech_id, db)  # how this job came to them, if handed over
    return jobs


@router.get("/tech/notices")
def my_notices(seen: bool = False, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Jobs a re-plan moved for this technician that they haven't confirmed yet (oldest first); seen=1 adds today's confirmed ones."""
    require(user, "technician")
    return notices.for_tech(user.tech_id, db, seen=seen)


class AckIn(BaseModel):
    ids: Optional[List[int]] = None  # None: all of them


@router.get("/tech/car-moves")
def my_car_moves(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Cars this technician has to move: out of a bay to the waiting area, into a bay, or to another bay."""
    from replan import spots

    require(user, "technician")
    return spots.for_tech(user.tech_id, db)


@router.post("/tech/car-moves/done")
def car_moves_done(payload: AckIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """ "Done": the car is moved."""
    from replan import spots

    require(user, "technician")
    n = spots.mark_done(user.tech_id, payload.ids, db)
    return {"done": n, "open": spots.for_tech(user.tech_id, db)}


@router.post("/tech/notices/ack")
def ack_notices(payload: AckIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """ "Got it": the technician has seen where their job moved."""
    require(user, "technician")
    n = notices.ack(user.tech_id, payload.ids, db)
    return {"acked": n, "open": notices.for_tech(user.tech_id, db)}


class DropIn(BaseModel):
    ro_ids: List[int] = Field(default_factory=list)
    all: bool = False  # hand over every job today (and go inactive)
    reason: Literal["other_job", "skill", "unwell", "shift_end", "other"]
    note: str = ""
    go_inactive: bool = False  # stop taking new jobs too


@router.post("/tech/drop")
def drop_jobs(payload: DropIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Hand over one job, some, or all of them, with a reason; the day is re-planned to give them to others."""
    from models import Technician

    require(user, "technician")
    tech = db.query(Technician).filter(Technician.id == user.tech_id).first()
    if not payload.all and not payload.ro_ids and not payload.go_inactive:
        raise HTTPException(status_code=422, detail="Pick a job to hand over")
    out = handover.drop(tech, None if payload.all else payload.ro_ids, payload.reason, payload.note, payload.go_inactive, db)
    return {**out, **_availability(user, db)}


class AvailabilityIn(BaseModel):
    available: bool


@router.post("/tech/availability")
def set_availability(payload: AvailabilityIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Back at work (active). Going inactive goes through /tech/drop, so a reason is always given."""
    from models import Technician

    require(user, "technician")
    if not payload.available:
        raise HTTPException(status_code=422, detail="Say why you're stepping away (hand over your jobs)")
    handover.set_active(db.query(Technician).filter(Technician.id == user.tech_id).first(), db)
    return _availability(user, db)


@router.get("/tech/jobs/{ro_id}/history")
def job_history(ro_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Everything said and done on this job so far: for the technician who took it over (and the manager)."""
    from models import JobHandover

    if user.role not in ("technician", "manager"):
        raise HTTPException(status_code=403, detail="Only the shop can see this")
    ro = _ro(ro_id, db)
    can_see_ro(user, ro)
    if user.role == "technician":
        db.query(JobHandover).filter(JobHandover.ro_id == ro_id, JobHandover.to_tech_id == user.tech_id,
                                     JobHandover.seen_at.is_(None)).update({"seen_at": clock.now()})
        db.commit()
    return {"ro_id": ro.id, "customer": ro.customer_name, "job_type": ro.job_type, "items": handover.history(ro, db)}


@router.post("/tech/report")
def report(payload: ReportIn, background: BackgroundTasks, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """
    A technician reports parts the job needs. Each picked part (and the free-text note) goes
    through Spot exactly like a typed note; then the agent's pipeline runs in the background.
    """
    from spot.router import post_note

    require(user, "technician")
    ro = _ro(payload.ro_id, db)
    can_see_ro(user, ro)
    note = payload.note.strip()
    if not payload.parts and not note:
        raise HTTPException(status_code=422, detail="Pick a part or write a note")
    from workflow.locks import ro_lock

    stall = None
    with ro_lock(ro.id):  # the booked-parts check can't post its own note for this car meanwhile
        db.expire_all()
        # A part already being found, held or on its way for this car (the booked-parts check may
        # have started on it a moment ago) is not sourced a second time
        in_hand = {p.get("category") for p in views.part_states(ro, db)["parts"]}
        parts = [p for p in payload.parts if p not in in_hand]
        if payload.parts and not parts:
            return {"stall": None, "already_in_hand": payload.parts, **views.part_states(ro, db)}
        texts = [f"Needs a new {p}." + (f" {note}" if note and i == 0 else "") for i, p in enumerate(parts)] or [note]
        for t in texts:
            stall = post_note(NoteIn(ro_id=ro.id, note=t), db)
        db.commit()
    if stall and stall.status == "open" and stall.missing:
        background.add_task(pipeline.run_in_background, stall.id)
    elif stall and stall.status == "clear":
        pipeline.ask_about_shelf(ro, db.query(Stall).filter(Stall.id == stall.id).first(), db)
    db.expire_all()
    return {"stall": stall.model_dump(mode="json") if stall else None, **views.part_states(ro, db)}


class PartProblemIn(BaseModel):
    ro_id: int
    problem: Literal["wrong", "damaged"]


@router.post("/tech/part-problem")
def part_problem(payload: PartProblemIn, background: BackgroundTasks, user: User = Depends(current_user),
                 db: Session = Depends(get_db)):
    """The technician opens the box and it's the wrong part or damaged: same as the manager reporting it."""
    from replan.router import EventIn, apply_event

    require(user, "technician")
    ro = _ro(payload.ro_id, db)
    can_see_ro(user, ro)
    plan = db.query(Plan).filter(Plan.ro_id == ro.id, Plan.status == "approved").order_by(Plan.id.desc()).first()
    if plan is None:
        raise HTTPException(status_code=409, detail="No part is on its way for this job")
    out = apply_event(EventIn(type="part_wrong", plan_id=plan.id, problem=payload.problem, reported_by=user.name),
                      background, db, user.name)
    db.expire_all()
    return {"message": out["message"], **views.part_states(ro, db)}


class PartHereIn(BaseModel):
    ro_id: int


@router.post("/tech/part-here")
def part_here(payload: PartHereIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A part the manager got another way has reached the bay: the job goes on."""
    from source import no_source

    require(user, "technician")
    ro = _ro(payload.ro_id, db)
    can_see_ro(user, ro)
    stall = db.query(Stall).filter(Stall.ro_id == ro.id, Stall.status == "open").order_by(Stall.id.desc()).first()
    if stall is None:
        raise HTTPException(status_code=409, detail="This job isn't waiting for a part")
    try:
        message = no_source.part_here(ro, stall, user.name, db)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    db.expire_all()
    return {"message": message, **views.part_states(ro, db)}


class FittedIn(BaseModel):
    ro_id: int
    part_no: str
    fitted: bool = True


@router.post("/tech/fitted")
def part_fitted(payload: FittedIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The technician ticks a part as fitted (or unticks a mistake). Only a part at the bay can be fitted."""
    from models import AuditLog

    require(user, "technician")
    ro = _ro(payload.ro_id, db)
    can_see_ro(user, ro)
    part = next((p for p in views.with_booked(ro, views.part_states(ro, db), db)["parts"] if p["part_no"] == payload.part_no), None)
    if part is None:
        raise HTTPException(status_code=404, detail="That part isn't on this job")
    if payload.fitted and part["state"] not in ("on_shelf", "delivered"):
        raise HTTPException(status_code=409, detail="That part isn't at the bay yet")
    if payload.fitted != part["fitted"]:
        db.add(AuditLog(time=clock.now(), actor=user.name, action="part_fitted" if payload.fitted else "part_unfitted",
                        input={"ro_id": ro.id, "part_no": payload.part_no, "at": clock.now().isoformat()},
                        reason=f"{part['name']} {'fitted' if payload.fitted else 'not fitted after all'} on RO #{ro.id}"))
        db.commit()
    db.expire_all()
    return views.with_booked(ro, views.part_states(ro, db), db)


def _log_replan(db: Session, ro: RepairOrder, schedule: dict, cause: str) -> None:
    """The re-plan a Done caused, in the log right after it: any text that follows has its cause."""
    from trust.audit import AGENT, audit

    changes = schedule.get("changes") or []
    audit(db, AGENT, "bays_replanned", {"ro_id": ro.id, "store_id": ro.store_id, "changes": changes[:6]},
          f"Re-planned after {cause}: " + (changes[0] if changes else "no other change to the day's plan"))


class DoneIn(BaseModel):
    ro_id: int
    idx: int = 0
    done: bool = True


def _finish_on_plan(piece: dict, db: Session) -> None:
    """Demo: the shop clock is simulated, so a job tapped Done ahead of its planned end moves the clock
    to that end first. Nothing is ever ready before the plan says the work can be finished."""
    if not settings.DEMO_MODE or not piece.get("end"):
        return
    end = datetime.fromisoformat(piece["end"]).replace(tzinfo=None)
    ahead = (end - clock.now()).total_seconds()
    if ahead > 0:
        clock.set_offset(clock.offset_seconds() + ahead, db=db)


@router.post("/tech/done")
def job_done(payload: DoneIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """
    The technician says their piece of this car's work is finished (or not, after all). The day is
    re-planned from that: whoever does the next piece on the car, and their own next job, can start now.
    """
    from models import AuditLog
    from replan.service import current, replan

    require(user, "technician")
    ro = _ro(payload.ro_id, db)
    can_see_ro(user, ro)
    # One "done" at a time per car: a double tap (or the tablet and the phone together) can't finish it twice
    ro = db.query(RepairOrder).filter(RepairOrder.id == ro.id).with_for_update().first()
    piece = next((j for j in current(ro.store_id, db)["jobs"]
                  if j["ro_id"] == ro.id and j.get("idx", 0) == payload.idx and j.get("tech_id") == user.tech_id), None)
    did = views.done_pieces(ro.id, db).get(payload.idx)
    if piece is None and did and did.get("tech_id") == user.tech_id:
        piece = did  # finished already (the car may be off the plan, ready for pickup)
    if piece is None:
        raise HTTPException(status_code=404, detail="That job isn't yours on today's plan")
    tech = user.name
    what = ro.job_type if payload.idx == 0 else (piece.get("label") or "repair").lower()
    changed = payload.done != bool(views.done_pieces(ro.id, db).get(payload.idx))
    if changed and payload.done:
        _finish_on_plan(piece, db)
    if changed:
        db.add(AuditLog(time=clock.now(), actor=tech, action="job_done" if payload.done else "job_undone",
                        input={"ro_id": ro.id, "idx": payload.idx, "at": clock.now().isoformat(), "tech_id": user.tech_id,
                               "label": piece.get("label"), "bay": piece.get("bay"), "start": piece.get("start")},
                        reason=f"{tech} {'finished' if payload.done else 'is still on'} the {what} on RO #{ro.id}"))
        db.flush()
    # Checked on every "done", not only the first: a car whose work is all finished is never left in its bay
    finished_car = False
    if payload.done and ro.status != "completed":
        plan = current(ro.store_id, db)
        done = views.done_pieces(ro.id, db)
        rest = [j for j in plan["jobs"] if j["ro_id"] == ro.id and j.get("idx", 0) not in done]
        pending = any(w["ro_id"] == ro.id for w in plan.get("waiting", []) + plan.get("unscheduled", []))
        finished_car = not rest and not pending
    from source.no_source import kept_for

    kept = kept_for(ro.id, db) if finished_car else []
    if kept:
        # Today's work is done, but the car stays for its part (Leave it here, Not today, a loaner): it
        # leaves the bay for the waiting area, and she's told that, not "ready for pickup"
        from trust.auto_text import waiting_for_part

        line = f"{tech} finished the {what} on {ro.customer_name}'s car. It waits outside for the {' and '.join(kept)}."
        schedule = replan(ro.store_id, "job_done", db, commit=False, note=line, focus_ro=ro.id, free_tech=user.tech_id)
        _log_replan(db, ro, schedule, f"{tech} finished the {what}")
        waiting_for_part(db, ro, kept)
        db.commit()
    elif finished_car:
        # The last piece of the car's work: it's ready, leaves its bay, and the customer hears now
        from trust.auto_text import car_ready

        ro.status = "completed"
        line = f"{tech} finished the {what} on {ro.customer_name}'s car. It's ready for pickup."
        schedule = replan(ro.store_id, "job_done", db, commit=False, note=line, focus_ro=ro.id,
                          free_tech=user.tech_id if payload.done else None)
        _log_replan(db, ro, schedule, f"{tech} finished the {what}")
        car_ready(db, ro)
        db.commit()
    elif changed:
        if not payload.done and ro.status == "completed":
            ro.status = "in_progress"  # not finished after all: back in its bay
        line = (f"{tech} finished the {what} on {ro.customer_name}'s car." if payload.done
                else f"{tech} is still on the {what} on {ro.customer_name}'s car.")
        schedule = replan(ro.store_id, "job_done", db, commit=False, note=line, focus_ro=ro.id,
                          free_tech=user.tech_id if payload.done else None)
        _log_replan(db, ro, schedule, f"{tech} finished the {what}" if payload.done else f"{tech} is still on the {what}")
        db.commit()
    db.expire_all()
    return views.tech_jobs(user.tech_id, db)


class VoiceIn(BaseModel):
    ro_id: int
    audio_b64: str = Field(default="", max_length=4_200_000)  # base64 of the recorded clip (webm/ogg/wav)
    mime: str = "audio/webm"
    language: str = "unknown"  # hi-IN, kn-IN, ta-IN, en-IN or unknown (Sarvam detects it)
    text: str = Field(default="", max_length=600)  # typed instead of spoken (also used by tests)


@router.get("/tech/voice/config")
def voice_config():
    return {"enabled": voice.sarvam_ready(), "languages": ["unknown", "en-IN", "hi-IN", "kn-IN", "ta-IN"]}


@router.post("/tech/voice")
def voice_note(payload: VoiceIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """
    Turn a spoken (or typed) note into the parts it names. Nothing is logged yet: the technician
    approves the list, then the approved parts go to POST /tech/report.
    """
    import base64
    import binascii

    require(user, "technician")
    ro = _ro(payload.ro_id, db)
    can_see_ro(user, ro)
    cat = views.catalogue(ro, db)
    if payload.audio_b64:
        try:
            audio = base64.b64decode(payload.audio_b64.split(",")[-1], validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(status_code=422, detail="The recording didn't come through. Try again.") from None
        try:
            heard = voice.transcribe(audio, payload.mime or "audio/webm", payload.language, cat)
        except voice.VoiceError as exc:
            raise HTTPException(status_code=503 if not voice.sarvam_ready() else 502, detail=str(exc)) from None
    elif payload.text.strip():
        heard = {"transcript": payload.text.strip(), "english": "", "language_code": payload.language}
        if heard["language_code"] in ("en-IN", "unknown") and payload.text.isascii():
            heard["english"] = payload.text.strip()
    else:
        raise HTTPException(status_code=422, detail="Say or type which parts the car needs")
    info: Dict[str, Any] = {}
    parts, read_by, reader = voice.read_parts(heard["english"], heard["transcript"], cat, info=info)
    already = set(views.reported_categories(ro, db))
    for p in parts:
        p["already"] = p["category"] in already
    # guard: why the note wasn't given to the AI (a link, instructions to the AI ...), or None
    # why_not_ai: why keyword rules read it instead (the guard refused the note, or the AI is off)
    why_not = info["guard"] or ("AI switched off" if read_by == "keywords" and not settings.LLM_ENABLED else None)
    return {**heard, "parts": parts, "read_by": read_by, "reader": reader, "catalogue": cat, "guard": info["guard"],
            "why_not_ai": why_not}


# ------------------------------------------------------------------ manager

class DecideIn(BaseModel):
    approve: bool
    note: str = ""
    options: Optional[List[Dict[str, Any]]] = None  # a different pick than the agent's (plan requests)
    goodwill: Optional[float] = None  # rupees off the bill, offered with the approval
    goodwill_reason: str = ""
    # Rejecting a fix: "skip" = don't do this repair; "self" = the manager gets the part another way
    instead: Optional[Literal["skip", "self"]] = None


def _close_stale(db: Session, store_id: int) -> None:
    """A plan approved another way (e.g. from the floor view) no longer needs its request."""
    from models import Plan

    for r in db.query(ApprovalRequest).filter(ApprovalRequest.store_id == store_id, ApprovalRequest.status == "pending",
                                              ApprovalRequest.kind == "plan").all():
        plan = db.query(Plan).filter(Plan.id == r.plan_id).first()
        if plan is None or plan.status != "proposed":
            # Only if still pending when written: the manager approving it right now wins
            db.query(ApprovalRequest).filter(ApprovalRequest.id == r.id, ApprovalRequest.status == "pending").update(
                {"status": "closed", "note": "Decided from the floor view"}, synchronize_session=False)
    db.commit()


@router.get("/manager/inbox")
def inbox(user: User = Depends(current_user), db: Session = Depends(get_db)):
    require(user, "manager")
    _close_stale(db, user.store_id)
    q = db.query(ApprovalRequest).filter(ApprovalRequest.store_id == user.store_id)
    pending = [views.approval_out(r, db) for r in q.filter(ApprovalRequest.status == "pending").order_by(ApprovalRequest.id).all()]
    for p in pending:
        if p["kind"] == "last_unit":
            p["available_here"] = pipeline.available(user.store_id, p["part_no"], db)
            # Other jobs asking for the same unit at the same time: only one can have it.
            p["also_asked"] = sum(1 for q in pending if q is not p and q["kind"] == "last_unit" and q["part_no"] == p["part_no"])
    decided = [views.approval_out(r, db) for r in
               db.query(ApprovalRequest).filter(ApprovalRequest.store_id == user.store_id, ApprovalRequest.status != "pending")
               .order_by(ApprovalRequest.id.desc()).limit(12).all()]
    h = handover.report(user.store_id, db, days=1)
    return {"pending": pending, "decided": decided,
            "handovers": {"today": h["today"], "unassigned": h["unassigned"], "away": h["away"]},
            "plan_reach": notices.for_manager(user.store_id, db)}


@router.get("/manager/handovers")
def handovers(days: int = Query(30, ge=1, le=365), user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Jobs technicians handed over, with their reasons: counted by reason and by technician."""
    require(user, "manager")
    return handover.report(user.store_id, db, days=days)


def _decide_new_work(req: ApprovalRequest, ro: RepairOrder, payload: DecideIn, user: User, db: Session) -> Dict[str, Any]:
    """Found work whose part is on our shelf: ask the customer (a drafted text), or don't do it."""
    from replan.service import current, told_pickup
    from source import no_source
    from trust.customer_text import draft_for_job, pickup_job

    who = f"{user.name} ({store_label(db.query(Store).filter(Store.id == user.store_id).first())} manager)"
    stall = db.query(Stall).filter(Stall.id == req.stall_id).first()
    req.decided_by, req.decided_at, req.note = user.name, datetime.utcnow(), payload.note or None
    if not payload.approve:
        req.status = "rejected"
        audit(db, who, "plan_rejected", {"ro_id": ro.id, "store_id": ro.store_id, "request_id": req.id},
              "Not offering the found repair" + (f": {payload.note}" if payload.note else "") + ".")
        try:
            out = no_source.skip(ro, stall, None, who, payload.note, db)
        except ValueError as exc:
            db.rollback()
            raise HTTPException(status_code=409, detail=str(exc)) from None
        return {"request": views.approval_out(req, db), "approval": None, "draft": {"text": out["draft_text"]}}
    req.status = "approved"
    audit(db, who, "plan_approved", {"ro_id": ro.id, "store_id": ro.store_id, "request_id": req.id},
          f"Offer the found repair to {ro.customer_name}: the part is on our shelf, fitted once she says yes.")
    db.commit()
    job = pickup_job(current(ro.store_id, db), ro.id)
    approval = None
    if job:
        text, by = draft_for_job(job, told_pickup(ro.id, db) or {})
        approval = {"draft_text": text, "drafted_by": by, "pickup_at": job["pickup_at"], "waiting_for_customer": True}
    return {"request": views.approval_out(req, db), "approval": approval}


@router.post("/manager/approvals/{request_id}/decide")
def decide(request_id: int, payload: DecideIn, background: BackgroundTasks,
           user: User = Depends(current_user), db: Session = Depends(get_db)):
    from source.router import approve_plan

    require(user, "manager")
    req = db.query(ApprovalRequest).filter(ApprovalRequest.id == request_id).first()
    if req is None:
        raise HTTPException(status_code=404, detail="Request not found")
    if req.store_id != user.store_id:
        raise HTTPException(status_code=403, detail="This request is for another store's manager")
    if req.status != "pending":
        raise HTTPException(status_code=409, detail=f"Already {req.status}")
    if req.kind == "no_source":
        raise HTTPException(status_code=409, detail="Nothing has this part: pick one of the four choices on the card")
    ro = _ro(req.ro_id, db)
    if req.kind == "new_work":
        return _decide_new_work(req, ro, payload, user, db)
    who = f"{user.name} ({store_label(db.query(Store).filter(Store.id == user.store_id).first())} manager)"
    approval = None
    stall = db.query(Stall).filter(Stall.id == req.stall_id).first() if req.stall_id else None
    part = views.part_name(req.part_no, db) if req.part_no else "part"

    def close(note: str, rerun: bool = False) -> Dict[str, Any]:
        """The request can't be acted on any more: say why, log it and let the agent re-check."""
        r = db.query(ApprovalRequest).filter(ApprovalRequest.id == request_id).first()
        r.status, r.decided_by, r.decided_at, r.note = "closed", user.name, datetime.utcnow(), note
        audit(db, who, "approval_closed", {"ro_id": ro.id, "store_id": ro.store_id, "request_id": r.id}, note)
        db.commit()
        if rerun and r.stall_id:
            background.add_task(pipeline.run_in_background, r.stall_id)
        return {"request": views.approval_out(r, db), "approval": None, "closed": note}

    # The job moved on while the request waited (part found another way, job dismissed or done).
    if stall is not None and stall.status != "open":
        return close(f"{ro.customer_name}'s job no longer needs this: nothing was ordered or sent")

    if req.kind == "last_unit" and payload.approve and pipeline.available(req.store_id, req.part_no, db) < 1:
        # Used or promised elsewhere before the manager answered: the agent tries the next source.
        return close(f"The last {part} was already gone by the time it was approved, so the agent is trying the next source",
                     rerun=True)

    if req.kind == "plan" and payload.approve and stall is not None:
        from source.router import STALE, stale_pick

        plan = db.query(Plan).filter(Plan.id == req.plan_id).first()
        if payload.options and plan is not None and stale_pick(plan, payload.options):
            raise HTTPException(status_code=409, detail=STALE)  # the card stays open; nothing is closed
        # A manager picking another store's LAST unit by hand: that store's manager agrees first.
        for p in payload.options or [pipeline.pick_key(x) for x in req.picks]:
            if p.get("source_type") != "sister_store":
                continue
            state = pipeline.last_unit_consent(db, ro, stall, p["part_no"], p["source_id"])
            if state in ("free", "agreed"):
                continue
            other = db.query(Store).filter(Store.id == p["source_id"]).first()
            mgr = manager_of(p["source_id"], db)
            who_there, there, pname = (mgr.name if mgr else "their manager"), store_label(other), views.part_name(p["part_no"], db)
            if state == "ask" and plan is not None:
                pipeline.ask_store(db, ro, stall, plan, p["part_no"], p["source_id"])
                raise HTTPException(status_code=409, detail=f"{there} has only one {pname} left, so {who_there} has been asked first. "
                                                            f"Approve again once they agree, or pick another source.")
            if state == "pending":
                raise HTTPException(status_code=409, detail=f"Still waiting for {who_there} to agree to send {there}'s last {pname}.")
            raise HTTPException(status_code=409, detail=f"{who_there} kept {there}'s last {pname}. Pick another source.")

    if req.kind == "last_unit":
        req.status = "approved" if payload.approve else "rejected"
        req.decided_by, req.decided_at, req.note = user.name, datetime.utcnow(), payload.note or None
        part = views.part_name(req.part_no, db)
        audit(db, who, "last_unit_approved" if payload.approve else "last_unit_declined",
              {"ro_id": ro.id, "store_id": ro.store_id, "request_id": req.id, "part_no": req.part_no},
              (f"Agreed to send the last {part} to {ro.customer_name}'s car" if payload.approve
               else f"Kept the last {part} here" ) + (f": {payload.note}" if payload.note else ""))
        db.commit()
        if req.stall_id:
            background.add_task(pipeline.run_in_background, req.stall_id)
    elif payload.approve:
        picks = payload.options or [pipeline.pick_key(p) for p in req.picks]
        try:
            out = approve_plan(req.plan_id, ApprovePlanIn(manager_id=who, options=picks or None), db)
        except HTTPException as exc:
            if exc.status_code != 409:
                raise
            db.rollback()  # e.g. the plan was decided elsewhere, or no option can be reserved any more
            return close(f"Couldn't approve: {exc.detail}. The agent is checking again.", rerun=True)
        req = db.query(ApprovalRequest).filter(ApprovalRequest.id == request_id).first()
        req.status, req.decided_by, req.decided_at, req.note = "approved", user.name, datetime.utcnow(), payload.note or None
        if payload.goodwill and payload.goodwill > 0:
            reason = payload.goodwill_reason.strip() or "Goodwill discount for the delay"
            db.add(BillAdjustment(ro_id=ro.id, amount=-abs(payload.goodwill), reason=reason, by=user.name, created_at=clock.now()))
            audit(db, who, "bill_adjusted", {"ro_id": ro.id, "store_id": ro.store_id, "amount": -abs(payload.goodwill)},
                  f"{reason}: ₹{payload.goodwill:,.0f} off {ro.customer_name}'s bill")
        db.commit()
        approval = out.model_dump(mode="json")
    else:
        # Never a silent dead end: the repair is dropped, or the manager owns getting the part (with a deadline)
        from source import no_source

        instead = payload.instead or "self"
        req.status, req.decided_by, req.decided_at, req.note = "rejected", user.name, datetime.utcnow(), payload.note or None
        audit(db, who, "plan_rejected", {"ro_id": ro.id, "store_id": ro.store_id, "request_id": req.id, "plan_id": req.plan_id},
              "Rejected the agent's fix" + (f": {payload.note}" if payload.note else "")
              + (". The repair won't be done today." if instead == "skip" else f". {user.name} gets the part another way."))
        draft = None
        if stall is None or stall.status != "open":
            db.commit()
        elif instead == "skip":
            try:
                draft = {"text": no_source.not_today(ro, stall, req.plan_id, who, payload.note, db)["draft_text"]}
            except ValueError as exc:
                db.rollback()
                raise HTTPException(status_code=409, detail=str(exc)) from None
            if stall.status == "open" and stall.missing:
                background.add_task(pipeline.run_in_background, stall.id)  # the booked job's part still needs a fix
        else:
            no_source.release_last_units(ro, stall, f"{user.name} is getting the {part} another way", who, db)
            no_source.choose(ro, stall, "self", user.name, db)
        return {"request": views.approval_out(req, db), "approval": None, "draft": draft}
    return {"request": views.approval_out(req, db), "approval": approval}


@router.get("/manager/customers")
def manager_customers(user: User = Depends(current_user), db: Session = Depends(get_db)):
    require(user, "manager")
    return views.customers(user.store_id, db)


@router.get("/manager/ro/{ro_id}")
def manager_ro(ro_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require(user, "manager")
    ro = _ro(ro_id, db)
    can_see_ro(user, ro)
    return {**views.car_status(ro, db), **views.contact(ro), "approvals": views.approvals_for(ro, db),
            "parts": views.part_states(ro, db)["parts"]}


class TextIn(BaseModel):
    text: str = Field(min_length=1, max_length=800)


class AdjustIn(BaseModel):
    amount: float  # rupees; negative = discount
    reason: str = Field(min_length=3, max_length=200)


@router.post("/manager/ro/{ro_id}/reply")
def manager_reply(ro_id: int, payload: TextIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require(user, "manager")
    ro = _ro(ro_id, db)
    can_see_ro(user, ro)
    _chat(db, ro, "manager", user.name, payload.text.strip())
    audit(db, user.name, "customer_replied", {"ro_id": ro.id, "store_id": ro.store_id}, payload.text.strip()[:200])
    db.commit()
    return views.car_status(ro, db)


@router.post("/manager/ro/{ro_id}/call")
def manager_call(ro_id: int, payload: TextIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Log a phone call with the customer (the note stays internal)."""
    require(user, "manager")
    ro = _ro(ro_id, db)
    can_see_ro(user, ro)
    _chat(db, ro, "system", user.name, f"{user.name}, the service manager, called you about your car.")
    audit(db, user.name, "customer_called", {"ro_id": ro.id, "store_id": ro.store_id, "note": payload.text.strip()},
          f"Called {ro.customer_name}: {payload.text.strip()[:200]}")
    db.commit()
    return views.car_status(ro, db)


@router.post("/manager/ro/{ro_id}/handed-over")
def manager_handed_over(ro_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The customer has the car back (collected, or delivered home). Only a finished car can be handed over."""
    from models import AppState

    require(user, "manager")
    ro = _ro(ro_id, db)
    can_see_ro(user, ro)
    if ro.status != "completed":
        raise HTTPException(status_code=409, detail="The work on this car isn't finished yet")
    if views.handed_over(ro.id, db) is None:
        db.add(AppState(key=f"handed_over:{ro.id}", value=clock.now().isoformat()))
        ready = views.ready_at(ro, db)
        late = int((ready - ro.promised_at).total_seconds() // 60) if ready and ro.promised_at else None
        audit(db, user.name, "car_handed_over",
              {"ro_id": ro.id, "store_id": ro.store_id, "ready_at": ready.isoformat() if ready else None,
               "promised_at": ro.promised_at.isoformat() if ro.promised_at else None, "late_minutes": max(0, late or 0)},
              f"Handed {ro.customer_name}'s car back"
              + (f". It was ready at {_t(ready)}, " + ("on its promised time" if late <= 0 else f"{late} min after")
                 + f" ({_t(ro.promised_at)})" if late is not None else ""))
        db.commit()
    return views.car_status(ro, db)


def _t(d) -> str:
    return d.strftime("%I:%M %p").lstrip("0")


@router.post("/manager/ro/{ro_id}/adjust")
def manager_adjust(ro_id: int, payload: AdjustIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Change what the customer pays. Every change needs a reason and is logged."""
    require(user, "manager")
    ro = _ro(ro_id, db)
    can_see_ro(user, ro)
    current = bill(ro, db)
    if payload.amount == 0:
        raise HTTPException(status_code=422, detail="Enter an amount")
    if current["subtotal"] + payload.amount < 0:
        raise HTTPException(status_code=422, detail="That would make the bill negative")
    db.add(BillAdjustment(ro_id=ro.id, amount=payload.amount, reason=payload.reason.strip(), by=user.name, created_at=clock.now()))
    sign = "off" if payload.amount < 0 else "added to"
    _chat(db, ro, "system", user.name, f"Your bill was updated: {payload.reason.strip()} (₹{abs(payload.amount):,.0f} {sign} the bill).")
    audit(db, user.name, "bill_adjusted", {"ro_id": ro.id, "store_id": ro.store_id, "amount": payload.amount},
          f"{payload.reason.strip()}: ₹{abs(payload.amount):,.0f} {sign} {ro.customer_name}'s bill")
    db.commit()
    return views.car_status(ro, db)


@router.post("/manager/ro/{ro_id}/resolve")
def manager_resolve(ro_id: int, payload: TextIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    require(user, "manager")
    ro = _ro(ro_id, db)
    can_see_ro(user, ro)
    esc = db.query(Escalation).filter(Escalation.ro_id == ro.id, Escalation.status == "open").first()
    if esc is None:
        raise HTTPException(status_code=409, detail="Nothing is waiting on you for this customer")
    esc.status, esc.resolved_at, esc.resolved_by, esc.note = "resolved", clock.now(), user.name, payload.text.strip()
    _chat(db, ro, "system", user.name, f"{user.name} marked this as sorted. The assistant is back if you need anything.")
    audit(db, user.name, "escalation_resolved", {"ro_id": ro.id, "store_id": ro.store_id}, payload.text.strip()[:200])
    db.commit()
    return views.car_status(ro, db)


@router.get("/manager/activity")
def activity(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """What happened at this store today, newest first: the agent's own actions and every person's."""
    require(user, "manager")
    # Also what another store did for this store's cars (e.g. its last unit released)
    return [r for r in recent(db, limit=600)
            if user.store_id in (r.get("store_id"), r["input"].get("for_store"))][:200]


@router.get("/manager/reports")
def reports(days: int = 30, store_id: Optional[int] = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A store's last 7, 30 or 90 days against the period before: stalls, money and idle hours saved,
    promises kept, borrowing between stores. Managers can compare their store with the others."""
    from workflow.reports import report

    require(user, "manager")
    return report(store_id or user.store_id, db, days=max(7, min(days, 90)))


@router.get("/manager/stock")
def stock(user: User = Depends(current_user), db: Session = Depends(get_db)):
    require(user, "manager")
    rows = db.query(Stock, Part).join(Part, Part.part_no == Stock.part_no).filter(Stock.store_id == user.store_id).all()
    out = [{"part_no": p.part_no, "name": p.name, "category": p.category, "qty": s.qty, "reserved": s.reserved,
            "available": max(0, s.qty - s.reserved)} for s, p in rows]
    return sorted(out, key=lambda r: (r["available"], r["category"]))


# ------------------------------------------------------------------ customer

class ChatIn(BaseModel):
    text: str = Field(default="", max_length=600)
    person: bool = False  # "Talk to a person"
    lang: str = Field(default="en", pattern="^(en|hi|kn|ta)$")  # app language: the assistant answers in it


class HandoverIn(BaseModel):
    mode: str = Field(pattern="^(store|home)$")
    address: Optional[str] = Field(default=None, max_length=300)


def _my_ro(user: User, db: Session) -> RepairOrder:
    require(user, "customer")
    return _ro(user.ro_id, db)


@router.get("/me/car")
def my_car(lang: str = Query("en", pattern="^(en|hi|kn|ta)$"), user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    from trust import translate

    ro = _my_ro(user, db)
    translate.set_customer_lang(ro.id, lang, db)  # texts from now on are made in this language too
    out = views.car_status(ro, db, lang)
    db.commit()  # keeps the language and any translation made for this view
    return out


@router.post("/me/approve-repair")
def my_approve_repair(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The customer agrees to the found repair in the app (the SMS links here)."""
    from trust import translate

    from trust.deferred import declined
    from trust.holds import agree, asking, confirm
    from trust.reminders import approved

    ro = _my_ro(user, db)
    cats = asking(ro, db)
    if not cats:
        said = declined(ro.id, db)
        if said:
            raise HTTPException(status_code=409, detail=(
                "We didn't hear back in time, so we released the part. Please call us and we'll arrange it."
                if said.get("why") == "no_answer" else
                "You said not now to this repair. Please call us if you've changed your mind."))
        return views.car_status(ro, db)  # already approved (a double tap), or nothing is waiting
    agree(ro.id, cats, db)
    translate.set_repair_ok(ro.id, clock.now().isoformat(), db)
    audit(db, user.name, "customer_approved_repair", {"ro_id": ro.id, "store_id": ro.store_id, "parts": cats},
          f"{ro.customer_name} approved the {' and '.join(cats)} in the app")
    approved(ro.id, db, user.name)
    if confirm(ro, db, user.name) is None:  # only now does the transfer ship or the order go in
        from replan.service import replan

        replan(ro.store_id, "customer approved", db, commit=False,
               note=f"{ro.customer_name} approved the {' and '.join(cats)}.", focus_ro=ro.id)
    db.commit()
    return views.car_status(ro, db)


@router.post("/me/decline-repair")
def my_decline_repair(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The customer says "Not now" to the found repair: it's released, re-planned and saved as deferred work."""
    from trust.deferred import decline

    ro = _my_ro(user, db)
    try:
        decline(ro, db, user.name)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    db.expire_all()
    return views.car_status(ro, db)


class WaitIn(BaseModel):
    answer: Literal["home", "leave"]


@router.post("/me/wait-choice")
def my_wait_choice(payload: WaitIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """After "Not today" (safe to drive): take the car home until the part is here, or leave it with us."""
    from source import no_source

    ro = _my_ro(user, db)
    try:
        no_source.answer_wait(ro, payload.answer, user.name, db)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    db.expire_all()
    return views.car_status(ro, db)


@router.get("/manager/awaited-parts")
def manager_awaited_parts(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Every part this store is waiting for, where each car is meanwhile, and what other stores still need."""
    from workflow.awaited import awaited

    require(user, "manager")
    return awaited(user.store_id, db)


class RebookIn(BaseModel):
    start: str  # one of the offered times (ISO), from GET /me/car rebook.slots


@router.post("/me/rebook")
def my_rebook(payload: RebookIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Her part is here and her car is at home: she picks one of the offered times, and the car is booked in."""
    from source import rebook

    ro = _my_ro(user, db)
    try:
        rebook.book(ro, payload.start, user.name, db)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    db.expire_all()
    return views.car_status(ro, db)


class ManagerPartHereIn(BaseModel):
    ro_id: int


@router.post("/manager/part-here")
def manager_part_here(payload: ManagerPartHereIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A part nobody had came in another way (the manager's own call, a supplier that came through). The car may
    be in the shop (the job goes on) or at home (its customer is asked to pick a time to bring it in)."""
    from source import no_source

    require(user, "manager")
    ro = _ro(payload.ro_id, db)
    if ro.store_id != user.store_id:
        raise HTTPException(status_code=403, detail="That car is at another store")
    stall = (db.query(Stall).filter(Stall.ro_id == ro.id, Stall.status.in_(("open", "parked")))
             .order_by(Stall.id.desc()).first())
    if stall is None or no_source.state(ro.id, db) is None:
        raise HTTPException(status_code=409, detail="This car isn't waiting for a part someone is getting another way")
    try:
        message = no_source.part_here(ro, stall, user.name, db)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return {"message": message}


class UnclaimedIn(BaseModel):
    action: Literal["return", "shelf"]


@router.post("/manager/unclaimed/{ro_id}")
def manager_unclaimed(ro_id: int, payload: UnclaimedIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A part waiting for a customer who hasn't come back: send it back to the supplier, or put it on the shelf."""
    from source import rebook

    require(user, "manager")
    ro = _ro(ro_id, db)
    if ro.store_id != user.store_id:
        raise HTTPException(status_code=403, detail="That car is at another store")
    try:
        return rebook.decide_unclaimed(ro, payload.action, user.name, db)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None


@router.get("/manager/suppliers")
def manager_suppliers(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Each supplier's delivery record: on time, late, damaged or wrong, and the buffer the ranking adds."""
    from source import reliability

    require(user, "manager")
    return {"suppliers": reliability.board(db)}


@router.post("/me/call-me")
def my_call_me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The customer wants a call before deciding: a call task for the store manager."""
    from trust.deferred import call_me

    ro = _my_ro(user, db)
    call_me(ro, db, user.name)
    return views.car_status(ro, db)


@router.post("/me/chat")
def my_chat(payload: ChatIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    ro = _my_ro(user, db)
    text = payload.text.strip()
    if not text and not payload.person:
        raise HTTPException(status_code=422, detail="Type a message")
    if text:
        _chat(db, ro, "customer", user.name, text)
    open_esc = views.customer_escalation(ro.id, db)
    mgr = manager_of(ro.store_id, db)
    mgr_name = mgr.name if mgr else "the service manager"
    if open_esc:
        db.commit()  # a person has the conversation now: the assistant stays quiet
    elif payload.person or assistant.wants_person(text):
        db.add(Escalation(ro_id=ro.id, store_id=ro.store_id, status="open", reason=text[:300] or "Asked to talk to a person",
                          opened_at=clock.now()))
        _chat(db, ro, "bot", "Assistant",
              f"I've passed this to {mgr_name}, the service manager. They'll call or message you here shortly.")
        audit(db, AGENT, "chat_escalated", {"ro_id": ro.id, "store_id": ro.store_id, "text": text},
              f"{ro.customer_name} " + ("asked for a person" if payload.person else f"wrote \"{text[:120]}\"") + f": handed to {mgr_name}")
        db.commit()
    else:
        db.commit()
        answer, by = assistant.reply(text, views.car_status(ro, db), payload.lang)
        _chat(db, ro, "bot", "Assistant · AI" if by == "AI" else "Assistant", answer)
        db.commit()
    return views.car_status(ro, db)


@router.post("/me/handover")
def my_handover(payload: HandoverIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    ro = _my_ro(user, db)
    if payload.mode == "home" and not (payload.address or "").strip():
        raise HTTPException(status_code=422, detail="Add the delivery address")
    h = db.query(Handover).filter(Handover.ro_id == ro.id).first() or Handover(ro_id=ro.id)
    h.mode, h.address, h.updated_at = payload.mode, (payload.address or "").strip() or None, clock.now()
    db.merge(h)
    audit(db, user.name, "handover_chosen", {"ro_id": ro.id, "store_id": ro.store_id, "mode": payload.mode},
          f"{ro.customer_name} chose " + ("home delivery" if payload.mode == "home" else "to collect the car at the store"))
    db.commit()
    return views.car_status(ro, db)


# ------------------------------------------------------------------ payment (Razorpay test mode)

def _razorpay_ready() -> bool:
    return settings.RAZORPAY_KEY_ID.startswith("rzp_test_") and bool(settings.RAZORPAY_KEY_SECRET)


@router.get("/payments/config")
def payments_config():
    return {"enabled": _razorpay_ready(), "mode": "test", "key_id": settings.RAZORPAY_KEY_ID if _razorpay_ready() else None}


class VerifyIn(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


PAY_METHODS = {"upi": "UPI", "netbanking": "netbanking", "card": "card", "wallet": "wallet", "emi": "EMI", "paylater": "pay later"}


def _method_of(payment_id: str) -> Optional[str]:
    """How the customer paid (upi, netbanking, card…), from Razorpay. None if it can't be asked."""
    try:
        resp = httpx.get(f"https://api.razorpay.com/v1/payments/{payment_id}",
                         auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET), timeout=6)
        if getattr(resp, "status_code", 200) >= 400:
            return None
        method = resp.json().get("method")
        return method if isinstance(method, str) else None
    except Exception:  # noqa: BLE001 - the payment is recorded either way; only the method is missing
        return None


def _mark_paid(db: Session, ro: RepairOrder, pay: Payment, payment_id: str, by: str) -> None:
    pay.status, pay.provider_payment_id, pay.paid_at = "paid", payment_id, clock.now()
    method = _method_of(payment_id)
    how = PAY_METHODS.get(method or "", method)
    _chat(db, ro, "system", "Payments", f"Payment of ₹{pay.amount_paise / 100:,.2f} received. Thank you!")
    audit(db, by, "payment_received", {"ro_id": ro.id, "store_id": ro.store_id, "amount": pay.amount_paise / 100,
                                       "payment_id": payment_id, "method": method},
          f"Paid ₹{pay.amount_paise / 100:,.2f}" + (f" by {how}" if how else "") + f" (test mode) · {payment_id}")


def _reconcile(ro: RepairOrder, db: Session, by: str) -> int:
    """Ask Razorpay about this car's orders that aren't marked paid yet. A payment can succeed
    while the checkout's callback never reaches the app (a bank page in another window, the page
    reloading); without this, the next Pay would reopen an order Razorpay has already been paid for."""
    if not _razorpay_ready():
        return 0
    found = 0
    auth = (settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET)
    for pay in db.query(Payment).filter(Payment.ro_id == ro.id, Payment.status == "created").all():
        try:
            order = httpx.get(f"https://api.razorpay.com/v1/orders/{pay.provider_order_id}", auth=auth, timeout=10).json()
            if order.get("status") != "paid":
                continue
            items = httpx.get(f"https://api.razorpay.com/v1/orders/{pay.provider_order_id}/payments", auth=auth, timeout=10).json().get("items", [])
        except (httpx.HTTPError, ValueError):
            continue  # Razorpay unreachable: try again next time
        captured = next((x["id"] for x in items if x.get("status") == "captured"), None)
        if captured:
            _mark_paid(db, ro, pay, captured, by)
            found += 1
    if found:
        db.commit()
    return found


@router.post("/payments/check")
def check_payment(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """After the checkout closes: pick up a payment Razorpay received but the app never heard about."""
    ro = _my_ro(user, db)
    _reconcile(ro, db, user.name)
    return views.car_status(ro, db)


@router.post("/payments/order")
def create_order(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Create a Razorpay test order for what the customer still owes."""
    ro = _my_ro(user, db)
    if not _razorpay_ready():
        raise HTTPException(status_code=503, detail="Payments aren't set up yet: add the Razorpay test keys (rzp_test_…) to backend/.env")
    _reconcile(ro, db, user.name)
    b = bill(ro, db)
    if b["due"] <= 0:
        raise HTTPException(status_code=409, detail="Nothing left to pay")
    amount = int(round(b["due"] * 100))
    try:
        resp = httpx.post("https://api.razorpay.com/v1/orders", auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET),
                          json={"amount": amount, "currency": settings.BILL_CURRENCY, "receipt": f"RO-{ro.id}-{int(datetime.utcnow().timestamp())}",
                                "notes": {"repair_order": str(ro.id)}}, timeout=10)
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Couldn't reach Razorpay ({type(exc).__name__})") from None
    if resp.status_code >= 400:
        msg = (resp.json().get("error") or {}).get("description") if resp.headers.get("content-type", "").startswith("application/json") else None
        raise HTTPException(status_code=502, detail=f"Razorpay refused the order: {msg or resp.status_code}")
    order = resp.json()
    db.add(Payment(ro_id=ro.id, amount_paise=amount, currency=settings.BILL_CURRENCY, provider_order_id=order["id"],
                   status="created", created_at=clock.now()))
    db.commit()
    return {"key_id": settings.RAZORPAY_KEY_ID, "order_id": order["id"], "amount": amount, "currency": settings.BILL_CURRENCY,
            "name": "Missing Piece Service", "description": f"RO #{ro.id} · {ro.job_type}",
            "customer": ro.customer_name}


class PayFailIn(BaseModel):
    order_id: Optional[str] = None
    reason: str = ""
    cancelled: bool = False  # closed the checkout without paying, rather than a payment that failed


@router.post("/payments/failed")
def payment_failed(payload: PayFailIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A payment that didn't go through, or a checkout closed without paying: logged, the bill stays unpaid."""
    ro = _my_ro(user, db)
    if payload.order_id and not db.query(Payment).filter(Payment.provider_order_id == payload.order_id, Payment.ro_id == ro.id).first():
        # A checkout left open from before a demo reset: it belongs to a day that no longer exists
        return views.car_status(ro, db)
    _reconcile(ro, db, user.name)  # it may have gone through after all (a bank page in another window)
    b = bill(ro, db)
    if b["paid"]:
        if not payload.cancelled:
            logging.getLogger(__name__).warning(
                "Razorpay checkout reported a failure for a paid order %s: %s", payload.order_id, payload.reason.strip()[:160])
        return views.car_status(ro, db)
    reason = payload.reason.strip()[:160]
    audit(db, user.name, "payment_cancelled" if payload.cancelled else "payment_failed",
          {"ro_id": ro.id, "store_id": ro.store_id, "amount": b["due"], "order_id": payload.order_id, "reason": reason},
          (f"Closed the checkout without paying ₹{b['due']:,.2f}" if payload.cancelled
           else f"Payment of ₹{b['due']:,.2f} didn't go through" + (f": {reason}" if reason else ""))
          + ". The bill is still unpaid (test mode)")
    db.commit()
    return views.car_status(ro, db)


@router.post("/payments/verify")
def verify_payment(payload: VerifyIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Check Razorpay's signature (HMAC-SHA256 of order_id|payment_id with the key secret) before marking it paid."""
    ro = _my_ro(user, db)
    pay = db.query(Payment).filter(Payment.provider_order_id == payload.razorpay_order_id, Payment.ro_id == ro.id).first()
    if pay is None:
        # Usually a checkout opened before a demo reset and finished after it
        raise HTTPException(status_code=409, detail="That checkout was opened before the demo was reset. Tap Pay to start a new one.")
    expected = hmac.new(settings.RAZORPAY_KEY_SECRET.encode(), f"{payload.razorpay_order_id}|{payload.razorpay_payment_id}".encode(),
                        hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, payload.razorpay_signature):
        pay.status = "failed"
        db.commit()
        raise HTTPException(status_code=400, detail="The payment signature didn't match, so it wasn't accepted")
    if pay.status != "paid":
        _mark_paid(db, ro, pay, payload.razorpay_payment_id, user.name)
        db.commit()
    return views.car_status(ro, db)
