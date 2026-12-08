"""
Chasing a customer who hasn't approved the extra repair. The bay waits on their OK, so:

  - APPROVAL_NUDGE_MINUTES after the text that asks them (tap the link / tap Approve) with no answer,
    the agent sends one reminder (a template, in their language);
  - APPROVAL_CALL_MINUTES after that text, the store manager gets a call task (shown with the
    other customers who need a person). It closes by itself when the customer approves.
  - APPROVAL_RELEASE_MINUTES after it, a part held for that answer is released (see trust/holds.py)
    and only the booked job goes ahead; she is told, and the repair is saved as deferred work.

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


def approve_link(ro_id: int, db) -> str:
    from workflow.links import customer_link

    return customer_link(ro_id, db)


def nudge_text(customer: str, vehicle: str, part: str, link: str) -> str:
    return (f"Hi {customer}, a quick reminder about your {vehicle}: we need your OK to fit the new {part} "
            f"and keep your car moving. See details and approve: {link}")


def check(db, store_id: Optional[int] = None) -> List[str]:
    """Send any reminder or call task that is due. Returns what was done, for the log and tests."""
    from trust import auto_text
    from trust import deferred, holds
    from trust.deferred import check_due, declined
    from trust.translate import repair_ok, split_yes
    from workflow.views import vehicle_label

    now = clock.now()
    done: List[str] = []
    q = db.query(RepairOrder).filter(RepairOrder.status.in_(("in_progress", "stalled", "scheduled")))
    if store_id is not None:
        q = q.filter(RepairOrder.store_id == store_id)
    for ro in q.all():
        if not holds.asking(ro, db):
            continue  # nothing waiting for their answer: they said yes or "Not now", or nothing was found
        asked = _asking_message(ro.id, db)
        if asked is None:
            continue
        st = _state(ro.id, db)
        if st.get("message_id") != asked.id:
            st = {"message_id": asked.id}
        waited = now - asked.sent_at
        part = split_yes(asked.text)[2] or (asked.facts or {}).get("part") or "part"
        if not st.get("nudged_at") and waited >= timedelta(minutes=settings.APPROVAL_NUDGE_MINUTES):
            text = nudge_text(ro.customer_name, vehicle_label(ro, db), part, approve_link(ro.id, db))
            auto_text.send(db, ro, text, None, "", kind="nudge", action="customer_nudged",
                           reason=f"Reminded {ro.customer_name} to approve the {part}: no answer {settings.APPROVAL_NUDGE_MINUTES} "
                                  f"minutes after the text, and the bay is waiting on it. Sent: \"{text}\"")
            st["nudged_at"] = now.isoformat()
            done.append(f"nudged {ro.id}")
        if (st.get("call_id") and waited >= timedelta(minutes=settings.APPROVAL_RELEASE_MINUTES)
                and holds.held_plan(ro.id, db) is not None):
            # Still no answer: let the held part go, so another bay can use it
            _save(ro.id, st, db)
            deferred.decline(ro, db, AGENT, why="no_answer")
            done.append(f"released {ro.id}")
            continue
        since_nudge = now - datetime.fromisoformat(st["nudged_at"]) if st.get("nudged_at") else timedelta(0)
        # The call comes after the reminder has had its time, even if the clock jumped ahead at once
        if (st.get("nudged_at") and not st.get("call_id") and waited >= timedelta(minutes=settings.APPROVAL_CALL_MINUTES)
                and since_nudge >= timedelta(minutes=settings.APPROVAL_CALL_MINUTES - settings.APPROVAL_NUDGE_MINUTES)):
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
    from source.no_source import check_overdue, daily_reminders
    from source import rebook
    from replan import spots

    # rebook.check: a part here for a car at home (call task, a daily reminder, the supplier's return window)
    out = done + check_due(db) + check_overdue(db) + daily_reminders(db) + rebook.check(db) + unattended(db, store_id)
    return out + (spots.tick(db) if store_id is None else [])  # time passes: a job starts, a bay hold runs out


def unattended(db, store_id: Optional[int] = None) -> List[str]:
    """An open job still missing a part that nobody is working on (no request waiting on a person,
    no manager sourcing it, no approved plan covering it) gets the agent run again."""
    from models import ApprovalRequest, Plan, Stall
    from source import no_source
    from workflow import pipeline

    done: List[str] = []
    settling = datetime.utcnow() - timedelta(minutes=2)  # the agent's first run on a new stall may still be going
    q = db.query(Stall).join(RepairOrder, RepairOrder.id == Stall.ro_id).filter(Stall.status == "open")
    if store_id is not None:
        q = q.filter(RepairOrder.store_id == store_id)
    for stall in q.all():
        if stall.created_at > settling or not stall.missing or no_source.state(stall.ro_id, db):
            continue
        if db.query(ApprovalRequest).filter(ApprovalRequest.ro_id == stall.ro_id, ApprovalRequest.status == "pending",
                                            ApprovalRequest.kind != "new_work").first():
            continue
        if db.query(ApprovalRequest).filter(ApprovalRequest.ro_id == stall.ro_id, ApprovalRequest.decided_at.isnot(None),
                                            ApprovalRequest.decided_at > settling).first():
            continue  # a person just decided: the agent's own follow-up run is still going
        covered = set()
        for plan in db.query(Plan).filter(Plan.ro_id == stall.ro_id, Plan.status == "approved",
                                          Plan.created_at >= stall.created_at).all():
            covered |= {o.get("part_no") for o in (plan.chosen_option or {}).get("options", [])}
        if set(stall.missing) <= covered:
            continue
        try:
            out = pipeline.run(stall.id, db)
        except Exception:  # noqa: BLE001 - tried again on the next tick
            db.rollback()
            continue
        if out.get("state") not in (None, "nothing_to_do"):
            done.append(f"agent re-ran stall {stall.id}: {out['state']}")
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
