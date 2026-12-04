"""What each person sees: a technician's jobs, a manager's inbox and customers, a customer's car."""
from datetime import datetime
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
    return (clock.now() - (datetime.utcnow() - utc)).isoformat()


def vehicle_label(ro: RepairOrder, db: Session) -> str:
    v = db.query(Vehicle).filter(Vehicle.vin == ro.vin).first()
    return f"{v.year} {v.make} {v.model} {v.engine}" if v else ro.vin


def part_name(part_no: str, db: Session) -> str:
    p = db.query(Part).filter(Part.part_no == part_no).first()
    return p.category if p else part_no


def ro_card(ro: RepairOrder, db: Session) -> Dict[str, Any]:
    bay = db.query(Bay).filter(Bay.id == ro.bay_id).first() if ro.bay_id else None
    tech = db.query(Technician).filter(Technician.id == ro.tech_id).first() if ro.tech_id else None
    store = db.query(Store).filter(Store.id == ro.store_id).first()
    live = latest_schedule(ro.store_id, db)
    pickup = (live.schedule.get("pickups", {}).get(str(ro.id)) if live else None) or None
    return {
        "ro_id": ro.id,
        "customer": ro.customer_name,
        "vehicle": vehicle_label(ro, db),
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
    }


def _latest_stall(ro_id: int, db: Session) -> Optional[Stall]:
    return (db.query(Stall).filter(Stall.ro_id == ro_id, Stall.status.in_(["open", "sourced", "clear"]))
            .order_by(Stall.id.desc()).first())


def part_states(ro: RepairOrder, db: Session) -> Dict[str, Any]:
    """Every part the job is waiting on, with where it stands: finding, waiting for a manager, coming."""
    stall = _latest_stall(ro.id, db)
    if stall is None:
        return {"stage": None, "parts": [], "stall_id": None, "problem": None, "notes": []}
    held = [{"part_no": p, "name": part_name(p, db), "state": "on_shelf"} for p in stall.held or []]
    parts: List[Dict[str, Any]] = []
    stage = "clear" if stall.status == "clear" else None
    from source.bad_parts import last_problem

    problem = last_problem(ro.id, list(stall.missing or []), db)  # a wrong or damaged delivery for this job
    if stall.status == "sourced":
        plan = db.query(Plan).filter(Plan.ro_id == ro.id, Plan.status == "approved").order_by(Plan.id.desc()).first()
        for c in ((plan.chosen_option or {}).get("options", []) if plan else []):
            parts.append({"part_no": c["part_no"], "name": part_name(c["part_no"], db),
                          "state": "delivered" if c.get("arrived_at") else "coming",
                          "source": c["source"], "arrives_at": c.get("arrives_at"),
                          "delivered_to": c.get("delivered_to"), "arrived_at": c.get("arrived_at"),
                          "approved_by": (plan.chosen_option or {}).get("approved_by", "")})
        stage = "delivered" if parts and all(p["state"] == "delivered" for p in parts) else "coming"
    elif stall.status == "open":
        pending = (db.query(ApprovalRequest).filter(ApprovalRequest.ro_id == ro.id, ApprovalRequest.status == "pending",
                                                    ApprovalRequest.created_at >= stall.created_at).all())
        waiting = None
        if pending:
            r = pending[0]
            mgr = manager_of(r.store_id, db)
            store = db.query(Store).filter(Store.id == r.store_id).first()
            waiting = {"kind": r.kind, "who": mgr.name if mgr else "the manager", "store": store_label(store)}
        for p in stall.missing or []:
            parts.append({"part_no": p, "name": part_name(p, db), "state": "waiting_approval" if waiting else "finding",
                          "waiting": waiting})
        stage = "waiting_approval" if waiting else "finding"
    cats = {p.part_no: p.category for p in db.query(Part).filter(Part.part_no.in_([x["part_no"] for x in parts + held])).all()} if parts or held else {}
    for x in parts + held:
        x["category"] = cats.get(x["part_no"], "")
    if problem:
        problem = {**problem, "category": _category(problem["part_no"], db)}
    return {"stage": stage, "parts": parts + held, "stall_id": stall.id, "problem": problem,
            "notes": [{"text": n.get("text"), "at": n.get("flagged_at")} for n in (stall.notes or [])]}


# ---------------------------------------------------------------- technician

def tech_jobs(tech_id: int, db: Session) -> List[Dict[str, Any]]:
    today = clock.now().date()
    ros = (db.query(RepairOrder).filter(RepairOrder.tech_id == tech_id, RepairOrder.scheduled_date == today,
                                        RepairOrder.status != "completed")
           .order_by(RepairOrder.promised_at).all())
    out = []
    for ro in ros:
        out.append({**ro_card(ro, db), **part_states(ro, db), "catalogue": catalogue(ro, db)})
    return out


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


def approval_out(r: ApprovalRequest, db: Session) -> Dict[str, Any]:
    ro = db.query(RepairOrder).filter(RepairOrder.id == r.ro_id).first()
    asking = db.query(Store).filter(Store.id == ro.store_id).first() if ro else None
    plan = db.query(Plan).filter(Plan.id == r.plan_id).first() if r.plan_id else None
    alternatives = []
    if plan and r.kind == "plan":
        for g in plan.options or []:
            alternatives.append({"part_no": g["part_no"], "part_name": g.get("part_name", g["part_no"]),
                                 "category": g.get("category", ""),
                                 "options": [{k: o.get(k) for k in ("part_no", "source_type", "source_id", "source", "total",
                                                                    "total_known", "arrives_at", "eta_hours", "reason", "rank")}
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
        "plan_status": plan.status if plan else None,
        "note": stall.note if stall else "",
        "created_at": shop_time(r.created_at),
        "age_seconds": int((datetime.utcnow() - r.created_at).total_seconds()),
        "decided_by": r.decided_by,
        "decided_at": shop_time(r.decided_at),
        "decision_note": r.note,
        "available_here": None,
    }


def customers(store_id: int, db: Session) -> List[Dict[str, Any]]:
    today = clock.now().date()
    ros = (db.query(RepairOrder).filter(RepairOrder.store_id == store_id, RepairOrder.scheduled_date == today,
                                        RepairOrder.status != "completed").order_by(RepairOrder.promised_at).all())
    out = []
    for ro in ros:
        esc = db.query(Escalation).filter(Escalation.ro_id == ro.id, Escalation.status == "open").first()
        last = db.query(ChatMessage).filter(ChatMessage.ro_id == ro.id).order_by(ChatMessage.id.desc()).first()
        b = bill(ro, db)
        out.append({
            **ro_card(ro, db),
            "escalation": {"id": esc.id, "reason": esc.reason, "opened_at": esc.opened_at.isoformat()} if esc else None,
            "last_chat": {"sender": last.sender, "text": last.text, "at": last.created_at.isoformat()} if last else None,
            "bill_total": b["total"], "bill_due": b["due"], "paid": b["paid"],
            "handover": _handover(ro.id, db),
        })
    # Escalated conversations first, then by pickup time.
    return sorted(out, key=lambda c: (c["escalation"] is None, c["pickup_at"] or ""))


# ---------------------------------------------------------------- customer

def _handover(ro_id: int, db: Session) -> Dict[str, Any]:
    h = db.query(Handover).filter(Handover.ro_id == ro_id).first()
    return {"mode": h.mode if h else "store", "address": h.address if h else None}


def chat(ro_id: int, db: Session) -> List[Dict[str, Any]]:
    return [{"id": m.id, "sender": m.sender, "author": m.author, "text": m.text, "at": m.created_at.isoformat()}
            for m in db.query(ChatMessage).filter(ChatMessage.ro_id == ro_id).order_by(ChatMessage.id).all()]


def _text_note(m: Message, lang: str, db: Session) -> Dict[str, Any]:
    """A text from the service team as the app shows it: in the customer's language, with the
    English kept for "Show English". The SMS's "Reply YES" becomes "tap Approve below"."""
    from trust import translate

    en = translate.versions(m.text, "en", m.facts)
    local = translate.local_for(m, lang, db) if lang != "en" else None
    return {"id": f"t{m.id}", "kind": "text", "title": "Message from the service team", "text": en["app"],
            "text_local": local["app"] if local else None, "lang": lang if local else "en",
            "asks": en["asks"], "at": m.sent_at.isoformat()}


def notifications(ro: RepairOrder, db: Session, lang: str = "en") -> List[Dict[str, Any]]:
    items = [_text_note(m, lang, db) for m in db.query(Message).filter(Message.ro_id == ro.id).all()]
    items += [{"id": f"a{a.id}", "kind": "bill", "title": "Your bill changed", "at": a.created_at.isoformat(),
               "text": f"{a.reason}: {'-' if a.amount < 0 else '+'}₹{abs(a.amount):,.0f} (by {a.by})"}
              for a in db.query(BillAdjustment).filter(BillAdjustment.ro_id == ro.id).all()]
    items += [{"id": f"p{p.id}", "kind": "payment", "title": "Payment received", "at": p.paid_at.isoformat(),
               "text": f"₹{p.amount_paise / 100:,.2f} paid · {p.provider_payment_id}"}
              for p in db.query(Payment).filter(Payment.ro_id == ro.id, Payment.status == "paid").all() if p.paid_at]
    return sorted(items, key=lambda n: n["at"], reverse=True)


def car_status(ro: RepairOrder, db: Session, lang: Optional[str] = None) -> Dict[str, Any]:
    from trust import translate

    lang = lang or translate.customer_lang(ro.id, db)
    card = ro_card(ro, db)
    parts = part_states(ro, db)
    stage = parts["stage"]
    extra = [p for p in parts["parts"] if p["state"] != "on_shelf"]
    if ro.status == "completed":
        step = 4
    elif stage in ("coming", "delivered"):
        step = 3
    elif stage in ("finding", "waiting_approval"):
        step = 2
    elif ro.status in ("in_progress", "stalled"):
        step = 1
    else:
        step = 0
    steps = ["Booked", "In service", "Extra repair found", "Part on the way", "Ready for pickup"]
    if not extra:
        steps = ["Booked", "In service", "Ready for pickup"]
        step = 2 if ro.status == "completed" else min(step, 1)
    esc = db.query(Escalation).filter(Escalation.ro_id == ro.id, Escalation.status == "open").first()
    mgr = manager_of(ro.store_id, db)
    return {
        **card,
        "manager": mgr.name if mgr else "the service manager",
        "steps": steps,
        "step": step,
        "extra_parts": extra,
        "notifications": notifications(ro, db, lang),
        "repair_ok": translate.repair_ok(ro.id, db),
        "bill": bill(ro, db),
        "handover": _handover(ro.id, db),
        "chat": chat(ro.id, db),
        "escalated": esc is not None,
    }
