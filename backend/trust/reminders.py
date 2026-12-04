"""
Chasing a customer who hasn't approved the extra repair. The bay waits on their OK, so:

  - APPROVAL_NUDGE_MINUTES after the text that asks them (Reply YES / tap Approve) with no answer,
    the agent sends one reminder (a template, in their language);
  - APPROVAL_CALL_MINUTES after that text, the store manager gets a call task (shown with the
    other customers who need a person). It closes by itself when the customer approves.

check() runs every minute on the shop clock (main.py) and after the demo clock jumps ahead.
"""
import json
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

import clock
from config import settings
from models import AppState, Escalation, Message, RepairOrder
from trust.audit import AGENT, audit


def _key(ro_id: int) -> str:
    return f"approval_chase:{ro_id}"


def _state(ro_id: int, db) -> Dict[str, Any]:
    row = db.query(AppState).filter(AppState.key == _key(ro_id)).first()
    return json.loads(row.value) if row else {}


def _save(ro_id: int, value: Dict[str, Any], db) -> None:
    row = db.query(AppState).filter(AppState.key == _key(ro_id)).first()
    if row:
        row.value = json.dumps(value)
    else:
        db.add(AppState(key=_key(ro_id), value=json.dumps(value)))
    db.flush()


def _asking_message(ro_id: int, db) -> Optional[Message]:
    """The first text that asked this customer to approve (the reminder itself doesn't restart the clock)."""
    from trust.translate import split_yes

    for m in db.query(Message).filter(Message.ro_id == ro_id).order_by(Message.id).all():
        if split_yes(m.text)[1]:
            return m
    return None


def nudge_text(customer: str, vehicle: str, part: str) -> str:
    return (f"Hi {customer}, a quick reminder about your {vehicle}: we need your OK to fit the new {part} "
            f"and keep your car moving. Reply YES to go ahead with the {part}.")


def check(db, store_id: Optional[int] = None) -> List[str]:
    """Send any reminder or call task that is due. Returns what was done, for the log and tests."""
    from trust import auto_text
    from trust.translate import repair_ok, split_yes
    from workflow.views import vehicle_label

    now = clock.now()
    done: List[str] = []
    q = db.query(RepairOrder).filter(RepairOrder.status.in_(("in_progress", "stalled", "scheduled")))
    if store_id is not None:
        q = q.filter(RepairOrder.store_id == store_id)
    for ro in q.all():
        if repair_ok(ro.id, db):
            continue
        asked = _asking_message(ro.id, db)
        if asked is None:
            continue
        st = _state(ro.id, db)
        if st.get("message_id") != asked.id:
            st = {"message_id": asked.id}
        waited = now - asked.sent_at
        part = split_yes(asked.text)[2] or "part"
        if not st.get("nudged_at") and waited >= timedelta(minutes=settings.APPROVAL_NUDGE_MINUTES):
            auto_text.send(db, ro, nudge_text(ro.customer_name, vehicle_label(ro, db), part), None,
                           f"sent automatically: no answer {settings.APPROVAL_NUDGE_MINUTES} min after we asked",
                           kind="nudge")
            st["nudged_at"] = now.isoformat()
            audit(db, AGENT, "customer_nudged", {"ro_id": ro.id, "store_id": ro.store_id},
                  f"Reminded {ro.customer_name} to approve the {part}: no answer {settings.APPROVAL_NUDGE_MINUTES} minutes after the text. The bay is waiting on it.")
            done.append(f"nudged {ro.id}")
        if st.get("nudged_at") and not st.get("call_id") and waited >= timedelta(minutes=settings.APPROVAL_CALL_MINUTES):
            esc = Escalation(ro_id=ro.id, store_id=ro.store_id, status="open", opened_at=now,
                             reason=f"Call {ro.customer_name}: no OK for the {part} {settings.APPROVAL_CALL_MINUTES} minutes after we asked, "
                                    "even after a reminder. The bay is waiting on it.")
            db.add(esc)
            db.flush()
            st["call_id"] = esc.id
            audit(db, AGENT, "call_task_created", {"ro_id": ro.id, "store_id": ro.store_id, "escalation_id": esc.id},
                  f"Asked the manager to call {ro.customer_name}: still no OK for the {part} after {settings.APPROVAL_CALL_MINUTES} minutes and a reminder.")
            done.append(f"call task {ro.id}")
        _save(ro.id, st, db)
    db.commit()
    return done


def approved(ro_id: int, db, by: str) -> None:
    """The customer said yes: close the call task the chase opened, if any."""
    esc_id = _state(ro_id, db).get("call_id")
    esc = db.query(Escalation).filter(Escalation.id == esc_id, Escalation.status == "open").first() if esc_id else None
    if esc:
        esc.status, esc.resolved_at, esc.resolved_by = "resolved", datetime.utcnow(), by
        audit(db, AGENT, "escalation_resolved", {"ro_id": ro_id, "store_id": esc.store_id, "escalation_id": esc.id},
              "Call task closed: the customer approved in the app.")


def check_all() -> None:
    """Scheduler entry point: its own session, never raises."""
    from database import SessionLocal

    with SessionLocal() as db:
        try:
            check(db)
        except Exception:  # noqa: BLE001 - a missed reminder is tried again next minute
            db.rollback()
