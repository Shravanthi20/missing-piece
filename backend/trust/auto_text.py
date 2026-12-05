"""
Texts the agent sends on its own, from fixed templates. Only news that is safe without a person
reading it first: nothing that delays the car or asks the customer to agree or pay.

  - After the agent approves a fix alone: the part is on its way and the car is still on time.
  - After any re-plan: a car that will be ready earlier than the customer was texted. Held while
    another job at the store is stuck and its part is still being found: the time that job freed
    is only on loan until its fix is decided, and texting "earlier" now could mean taking it back
    a minute later. The re-plan after that decision texts whoever is still earlier.

Each is saved like a manager's text (English plus the customer's language, see trust/translate.py),
remembered as what the customer was told, and logged as sent automatically.
"""
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

import clock
from models import Message, RepairOrder
from trust.audit import AGENT, audit


def send(db, ro: RepairOrder, text: str, pickup_at: Optional[str], how: str,
         kind: Optional[str] = None, extra: Optional[Dict[str, Any]] = None, told: Optional[str] = None,
         action: str = "customer_texted", reason: Optional[str] = None) -> Message:
    from replan.service import keep_told, record_told, told_pickup
    from trust import translate

    before = (told_pickup(ro.id, db) or {}).get("told")
    lang = translate.customer_lang(ro.id, db)
    f = translate.message_facts(ro, pickup_at, told, db)
    if kind:
        f["kind"] = kind
    f.update(extra or {})
    m = Message(ro_id=ro.id, text=text, sent_at=clock.now(), lang=lang, facts=f)
    db.add(m)
    db.flush()
    translate.local_for(m, lang, db)
    if pickup_at:
        record_told(ro.id, m.id, pickup_at, db)
    elif before:
        keep_told(ro.id, m.id, before, db)
    audit(db, AGENT, action,
          {"ro_id": ro.id, "store_id": ro.store_id, "text": text, "drafted_by": "template", "automatic": True},
          reason or f"Told {ro.customer_name}: {text} ({how})")
    return m


def after_auto_approval(db, ro: RepairOrder, part: str, arrival: Optional[datetime], pickup: datetime) -> Message:
    from trust.customer_text import on_time_text
    from workflow.views import vehicle_label

    text = on_time_text(ro.customer_name, vehicle_label(ro, db), part, arrival, pickup)
    return send(db, ro, text, pickup.isoformat(), "sent automatically: approved by the agent, still on time",
                kind="on_time", extra={"arrival": arrival.strftime("%I:%M %p").lstrip("0") if arrival else None})


def _told_at(told: str, today) -> Optional[datetime]:
    day = today + timedelta(days=1) if told.startswith("tomorrow ") else today
    try:
        return datetime.combine(day, datetime.strptime(told.replace("tomorrow ", ""), "%I:%M %p").time())
    except ValueError:
        return None


def _being_sourced(store_id: Optional[int], today, db) -> set:
    """Today's repair orders at this store stuck on a part the agent or a manager is still finding
    (a part nobody has, once the manager has chosen what to do, doesn't count: it won't come back soon)."""
    from models import Stall
    from source.no_source import state as no_source_state

    q = db.query(Stall, RepairOrder).join(RepairOrder, RepairOrder.id == Stall.ro_id).filter(
        Stall.status == "open", RepairOrder.scheduled_date == today)
    if store_id is not None:
        q = q.filter(RepairOrder.store_id == store_id)
    return {ro.id for stall, ro in q.all() if stall.missing and not no_source_state(ro.id, db)}


def good_news(schedule: Dict[str, Any], db) -> int:
    """Text every customer whose car will now be ready earlier than the time they were texted."""
    from replan.service import told_pickup
    from trust.customer_text import declined_text, update_text
    from trust.deferred import declined
    from workflow.views import vehicle_label

    today = datetime.fromisoformat(schedule["now"]).date()
    unsettled = _being_sourced(schedule.get("store_id"), today, db)
    sent = 0
    for ro_id, iso in (schedule.get("pickups") or {}).items():
        told = (told_pickup(int(ro_id), db) or {}).get("told")
        if not iso or not told or told == "not today":
            continue
        was, now = _told_at(told, today), datetime.fromisoformat(iso)
        if was is None or now.date() != today or now >= was:
            continue
        ro = db.query(RepairOrder).filter(RepairOrder.id == int(ro_id)).first()
        no = declined(ro.id, db) or {}
        # Only when she said no herself; a hold that ran out already has its own text
        said_no = no.get("parts") if schedule.get("reason") == "customer_declined" and no.get("why") != "no_answer" else None
        if said_no:
            # Sooner only because she turned down a repair: no "good news"
            what = " and ".join(said_no)
            text = declined_text(ro.customer_name, what, ro.job_type, now, told)
            send(db, ro, text, iso, "sent automatically: earlier pickup after the repair was declined",
                 kind="declined_sooner", told=told, extra={"part": what})
        else:
            if unsettled - {ro.id}:
                continue  # another stuck job may take this time back once its fix is decided
            text = update_text(ro.customer_name, vehicle_label(ro, db), now, told)
            send(db, ro, text, iso, "sent automatically: good news, an earlier pickup", kind="update_sooner", told=told)
        sent += 1
    return sent
