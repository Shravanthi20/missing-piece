"""
Role-based API: technicians report, store managers decide what the agent may not do alone,
customers follow their car, chat, choose how to get it back and pay.
"""
import hashlib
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
from workflow import assistant, pipeline, views, voice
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
            if not ro or ro.scheduled_date != today:
                continue
            item.update(vehicle=views.vehicle_label(ro, db), job_type=ro.job_type)
        out.setdefault(u.role, []).append(item)
    return out


@router.get("/auth/me")
def me(user: User = Depends(current_user)):
    return _user_out(user)


# ------------------------------------------------------------------ technician

class ReportIn(BaseModel):
    ro_id: int
    note: str = ""
    parts: List[str] = Field(default_factory=list)  # part categories picked from the car's catalogue


@router.get("/tech/jobs")
def my_jobs(user: User = Depends(current_user), db: Session = Depends(get_db)):
    require(user, "technician")
    return views.tech_jobs(user.tech_id, db)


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
    texts = [f"Needs a new {p}." + (f" {note}" if note and i == 0 else "") for i, p in enumerate(payload.parts)]
    if not texts:
        if not note:
            raise HTTPException(status_code=422, detail="Pick a part or write a note")
        texts = [note]
    stall = None
    for t in texts:
        stall = post_note(NoteIn(ro_id=ro.id, note=t), db)
    if stall and stall.status == "open" and stall.missing:
        background.add_task(pipeline.run_in_background, stall.id)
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
    parts, read_by = voice.read_parts(heard["english"], heard["transcript"], cat)
    already = set(views.reported_categories(ro, db))
    for p in parts:
        p["already"] = p["category"] in already
    return {**heard, "parts": parts, "read_by": read_by, "catalogue": cat}


# ------------------------------------------------------------------ manager

class DecideIn(BaseModel):
    approve: bool
    note: str = ""
    options: Optional[List[Dict[str, Any]]] = None  # a different pick than the agent's (plan requests)
    goodwill: Optional[float] = None  # rupees off the bill, offered with the approval
    goodwill_reason: str = ""


def _close_stale(db: Session, store_id: int) -> None:
    """A plan approved another way (e.g. from the floor view) no longer needs its request."""
    from models import Plan

    for r in db.query(ApprovalRequest).filter(ApprovalRequest.store_id == store_id, ApprovalRequest.status == "pending",
                                              ApprovalRequest.kind == "plan").all():
        plan = db.query(Plan).filter(Plan.id == r.plan_id).first()
        if plan is None or plan.status != "proposed":
            r.status, r.note = "closed", "Decided from the floor view"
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
    return {"pending": pending, "decided": decided}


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
    ro = _ro(req.ro_id, db)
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
        # A manager picking another store's LAST unit by hand: that store's manager agrees first.
        plan = db.query(Plan).filter(Plan.id == req.plan_id).first()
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
        req.status, req.decided_by, req.decided_at, req.note = "rejected", user.name, datetime.utcnow(), payload.note or None
        audit(db, who, "plan_rejected", {"ro_id": ro.id, "store_id": ro.store_id, "request_id": req.id, "plan_id": req.plan_id},
              "Rejected the agent's fix" + (f": {payload.note}" if payload.note else "") + ". The job stays with the manager.")
        db.commit()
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
    return views.car_status(ro, db)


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
    return [r for r in recent(db, limit=400) if r.get("store_id") == user.store_id][:80]


@router.get("/manager/reports")
def reports(days: int = 30, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """The store's last 30 days: parts that ran out, borrowing between stores, who approved, escalations."""
    from workflow.reports import report

    require(user, "manager")
    return report(user.store_id, db, days=max(7, min(days, 30)))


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
    """The customer agrees to the found repair in the app (the SMS asks them to reply YES)."""
    from trust import translate

    ro = _my_ro(user, db)
    if not translate.repair_ok(ro.id, db):
        translate.set_repair_ok(ro.id, clock.now().isoformat(), db)
        audit(db, user.name, "customer_approved_repair", {"ro_id": ro.id, "store_id": ro.store_id},
              f"{ro.customer_name} approved the extra repair in the app")
        from trust.reminders import approved

        approved(ro.id, db, user.name)
    db.commit()
    return views.car_status(ro, db)


@router.post("/me/chat")
def my_chat(payload: ChatIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    ro = _my_ro(user, db)
    text = payload.text.strip()
    if not text and not payload.person:
        raise HTTPException(status_code=422, detail="Type a message")
    if text:
        _chat(db, ro, "customer", user.name, text)
    open_esc = db.query(Escalation).filter(Escalation.ro_id == ro.id, Escalation.status == "open").first()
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


@router.post("/payments/order")
def create_order(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Create a Razorpay test order for what the customer still owes."""
    ro = _my_ro(user, db)
    if not _razorpay_ready():
        raise HTTPException(status_code=503, detail="Payments aren't set up yet: add the Razorpay test keys (rzp_test_…) to backend/.env")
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


@router.post("/payments/verify")
def verify_payment(payload: VerifyIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Check Razorpay's signature (HMAC-SHA256 of order_id|payment_id with the key secret) before marking it paid."""
    ro = _my_ro(user, db)
    pay = db.query(Payment).filter(Payment.provider_order_id == payload.razorpay_order_id, Payment.ro_id == ro.id).first()
    if pay is None:
        raise HTTPException(status_code=404, detail="Unknown payment order")
    expected = hmac.new(settings.RAZORPAY_KEY_SECRET.encode(), f"{payload.razorpay_order_id}|{payload.razorpay_payment_id}".encode(),
                        hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, payload.razorpay_signature):
        pay.status = "failed"
        db.commit()
        raise HTTPException(status_code=400, detail="The payment signature didn't match, so it wasn't accepted")
    if pay.status != "paid":
        pay.status, pay.provider_payment_id, pay.paid_at = "paid", payload.razorpay_payment_id, clock.now()
        _chat(db, ro, "system", "Payments", f"Payment of ₹{pay.amount_paise / 100:,.2f} received. Thank you!")
        audit(db, user.name, "payment_received", {"ro_id": ro.id, "store_id": ro.store_id, "amount": pay.amount_paise / 100,
                                                   "payment_id": payload.razorpay_payment_id},
              f"{ro.customer_name} paid ₹{pay.amount_paise / 100:,.2f} (Razorpay test mode)")
        db.commit()
    return views.car_status(ro, db)
