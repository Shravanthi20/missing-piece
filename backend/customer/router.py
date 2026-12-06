"""
Customer texts. In the prototype, sending is simulated as the build plan says: the message is
saved to the repair order (messages table) with the shop-clock time, and shown on the page.
"""
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

import clock
from database import get_db
from models import Message, RepairOrder
from trust.audit import MANAGER, audit

router = APIRouter()


class MessageIn(BaseModel):
    ro_id: int
    text: str = Field(min_length=1, max_length=640)
    drafted_by: Optional[str] = None  # "AI" or "template" when the manager sends the drafted text
    pickup_at: Optional[str] = None  # the pickup time this text gives (ISO), so it's known whatever the wording


class MessageOut(BaseModel):
    id: int
    ro_id: int
    customer_name: str
    text: str
    sent_at: datetime


def _out(m: Message, ro: RepairOrder) -> MessageOut:
    return MessageOut(id=m.id, ro_id=m.ro_id, customer_name=ro.customer_name, text=m.text, sent_at=m.sent_at)


def _what_was_told(ro: RepairOrder, text: str, told: Optional[str], db: Session) -> str:
    """The log line says what the customer was told, never just "about the car"."""
    import re

    from source.no_source import skipped

    name = ro.customer_name
    skip = skipped(ro.id, db)
    if skip and "not fitting" in text and any(p in text for p in skip["parts"]):
        what = " and ".join(skip["parts"])
        when = (datetime.fromisoformat(skip["remind_at"]).strftime("%b %d").replace(" 0", " ")
                if skip.get("remind_at") else None)
        return (f"Told {name} the {what} won't be fitted today (saved as recommended work"
                + (f", reminder {when})" if when else ")"))
    if told and told != "not today":
        return f"Told {name} the car will be ready " + ("" if told.startswith("tomorrow") else "at ") + told
    body = re.sub(r"^(hi|hello|dear)\s+[^,]+,\s*", "", text, flags=re.I)
    first = re.split(r"(?<=[.!?])\s", body, maxsplit=1)[0]
    return f"Told {name}: \"{first if len(first) <= 140 else first[:137].rstrip() + '...'}\""


@router.post("/messages", response_model=MessageOut)
def send_message(payload: MessageIn, db: Session = Depends(get_db)):
    """Send (simulated) a text to the repair order's customer."""
    ro = db.query(RepairOrder).filter(RepairOrder.id == payload.ro_id).first()
    if not ro:
        raise HTTPException(status_code=404, detail=f"Repair order #{payload.ro_id} not found")
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="The message is empty")
    from replan.service import record_told, told_pickup
    from trust import translate

    from workflow.links import customer_link

    text = translate.with_link(text, customer_link(ro.id, db))  # "Tap the link to approve": the link goes in
    before = (told_pickup(ro.id, db) or {}).get("told")
    lang = translate.customer_lang(ro.id, db)
    m = Message(ro_id=ro.id, text=text, sent_at=clock.now(), lang=lang,
                facts=translate.message_facts(ro, payload.pickup_at, before, db))
    db.add(m)
    db.flush()
    translate.local_for(m, lang, db)  # the customer's own language, saved with the text
    if payload.pickup_at:
        record_told(ro.id, m.id, payload.pickup_at, db)
    told = (told_pickup(ro.id, db) or {}).get("told")  # what this text tells them
    drafted = {"AI": "drafted by AI", "template": "drafted from the template"}.get(payload.drafted_by or "", "written by the manager")
    audit(db, MANAGER, "customer_texted",
          {"ro_id": ro.id, "store_id": ro.store_id, "text": text, "drafted_by": payload.drafted_by or "manager"},
          f"{_what_was_told(ro, text, told, db)} ({drafted}, read and sent by the manager; demo, not sent by SMS)")
    db.commit()
    db.refresh(m)
    return _out(m, ro)


class PreviewIn(BaseModel):
    ro_id: int
    text: str = Field(min_length=1, max_length=640)
    pickup_at: Optional[str] = None


@router.post("/messages/preview")
def preview_message(payload: PreviewIn, db: Session = Depends(get_db)):
    """The text as the customer will get it, in the language they use the app in."""
    from replan.service import told_pickup
    from trust import translate

    ro = db.query(RepairOrder).filter(RepairOrder.id == payload.ro_id).first()
    if not ro:
        raise HTTPException(status_code=404, detail=f"Repair order #{payload.ro_id} not found")
    lang = translate.customer_lang(ro.id, db)
    if lang == "en":
        return {"lang": "en"}
    from workflow.links import customer_link

    link = customer_link(ro.id, db)
    db.commit()  # the car's link is kept, so the preview shows the one that will be sent
    f = translate.message_facts(ro, payload.pickup_at, (told_pickup(ro.id, db) or {}).get("told"), db)
    v = translate.versions(translate.with_link(payload.text.strip(), link), lang, f)
    db.rollback()
    return {"lang": lang, "sms": v["sms"] if v else None, "by": v["by"] if v else None}


@router.get("/messages/draft")
def draft_message(ro_id: int, db: Session = Depends(get_db)):
    """A drafted text with the car's current pickup time from the live plan (AI, or the template)."""
    from replan.service import current
    from trust.customer_text import draft_for_job, pickup_job, unscheduled_entry

    ro = db.query(RepairOrder).filter(RepairOrder.id == ro_id).first()
    if not ro:
        raise HTTPException(status_code=404, detail=f"Repair order #{ro_id} not found")
    plan = current(ro.store_id, db)
    job = pickup_job(plan, ro.id)
    if job:
        text, by = draft_for_job(job)
        return {"ro_id": ro.id, "text": text, "drafted_by": by, "pickup_at": job["pickup_at"]}
    if unscheduled_entry(plan, ro.id):
        raise HTTPException(status_code=409, detail="This car doesn't fit today: choose overtime or tomorrow first")
    tomorrow = next((t for t in plan.get("tomorrow", []) if t["ro_id"] == ro.id), None)
    if tomorrow:
        from datetime import datetime

        from trust.customer_text import draft_tomorrow

        text, by = draft_tomorrow(tomorrow, datetime.fromisoformat(tomorrow["ready_at"]))
        return {"ro_id": ro.id, "text": text, "drafted_by": by, "pickup_at": tomorrow["ready_at"]}
    raise HTTPException(status_code=409, detail="This car has no pickup time in the plan yet")


@router.get("/messages", response_model=List[MessageOut])
def list_messages(ro_id: Optional[int] = Query(None), db: Session = Depends(get_db)):
    """Texts sent, newest first (optionally for one repair order)."""
    q = db.query(Message, RepairOrder).join(RepairOrder, RepairOrder.id == Message.ro_id)
    if ro_id is not None:
        q = q.filter(Message.ro_id == ro_id)
    return [_out(m, ro) for m, ro in q.order_by(Message.id.desc()).all()]
