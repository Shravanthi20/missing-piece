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

router = APIRouter()


class MessageIn(BaseModel):
    ro_id: int
    text: str = Field(min_length=1, max_length=640)


class MessageOut(BaseModel):
    id: int
    ro_id: int
    customer_name: str
    text: str
    sent_at: datetime


def _out(m: Message, ro: RepairOrder) -> MessageOut:
    return MessageOut(id=m.id, ro_id=m.ro_id, customer_name=ro.customer_name, text=m.text, sent_at=m.sent_at)


@router.post("/messages", response_model=MessageOut)
def send_message(payload: MessageIn, db: Session = Depends(get_db)):
    """Send (simulated) a text to the repair order's customer."""
    ro = db.query(RepairOrder).filter(RepairOrder.id == payload.ro_id).first()
    if not ro:
        raise HTTPException(status_code=404, detail=f"Repair order #{payload.ro_id} not found")
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="The message is empty")
    m = Message(ro_id=ro.id, text=text, sent_at=clock.now())
    db.add(m)
    db.commit()
    db.refresh(m)
    return _out(m, ro)


@router.get("/messages", response_model=List[MessageOut])
def list_messages(ro_id: Optional[int] = Query(None), db: Session = Depends(get_db)):
    """Texts sent, newest first (optionally for one repair order)."""
    q = db.query(Message, RepairOrder).join(RepairOrder, RepairOrder.id == Message.ro_id)
    if ro_id is not None:
        q = q.filter(Message.ro_id == ro_id)
    return [_out(m, ro) for m, ro in q.order_by(Message.id.desc()).all()]
