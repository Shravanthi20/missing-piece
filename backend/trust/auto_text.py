"""
Texts the agent sends on its own, from fixed templates. Only news that is safe without a person
reading it first: nothing that delays the car or asks the customer to agree or pay.

  - After the agent approves a fix alone: the part is on its way and the car is still on time.
  - After any re-plan: a car that will be ready earlier than the customer was texted. Held while
    another job at the store is stuck and its part is still being found: the time that job freed
    is only on loan until its fix is decided, and texting "earlier" now could mean taking it back
    a minute later. The re-plan after that decision texts whoever is still earlier.

    Not every small reshuffle is texted. Bay and technician moves come in bursts (a no-show, then a
    walk-in, then a hand-over), so an earlier pickup is queued, not sent: the queue waits until that
    car's time has been still for PICKUP_TEXT_SETTLE_SECONDS (90 s), then sends ONE text with the
    latest time, and only if it is still at least PICKUP_TEXT_MIN_CHANGE_MINUTES (15) earlier than
    what the customer was told. A time that moves back in the meantime is never texted.
    flush_pickup_texts() runs every 15 seconds. (A customer who just declined a repair hears back
    straight away: that text answers their own tap, it isn't a reshuffle.)

Each is saved like a manager's text (English plus the customer's language, see trust/translate.py),
remembered as what the customer was told, and logged as sent automatically.
"""
from datetime import datetime, timedelta
from typing import Any, Dict, Optional

import json

import clock
from config import settings
from models import AppState, Message, RepairOrder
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


_PENDING = "pickup_text:"


def _earlier(iso: Optional[str], told: Optional[str], today) -> Optional[datetime]:
    """The new pickup, if it is today and at least the minimum change earlier than what they were told."""
    if not iso or not told or told == "not today":
        return None
    was, now = _told_at(told, today), datetime.fromisoformat(iso)
    if was is None or now.date() != today:
        return None
    return now if was - now >= timedelta(minutes=settings.PICKUP_TEXT_MIN_CHANGE_MINUTES) else None


def _pending(db) -> Dict[int, AppState]:
    return {int(r.key[len(_PENDING):]): r for r in db.query(AppState).filter(AppState.key.like(_PENDING + "%")).all()}


def good_news(schedule: Dict[str, Any], db) -> int:
    """
    After a re-plan: answer a customer who just declined a repair straight away; queue the good
    news for everyone else whose car is now earlier (flush_pickup_texts sends it once it settles).
    """
    from replan.service import told_pickup
    from trust.customer_text import declined_text
    from trust.deferred import declined

    today = datetime.fromisoformat(schedule["now"]).date()
    at = clock.now()
    waiting = _pending(db)
    sent = 0
    for ro_id, iso in (schedule.get("pickups") or {}).items():
        rid = int(ro_id)
        told = (told_pickup(rid, db) or {}).get("told")
        now = _earlier(iso, told, today)
        row = waiting.get(rid)
        if now is None:
            if row is not None:
                db.delete(row)  # the time went back (or was told): nothing to say
            continue
        ro = db.query(RepairOrder).filter(RepairOrder.id == rid).first()
        no = declined(ro.id, db) or {}
        # Only when she said no herself; a hold that ran out already has its own text
        said_no = no.get("parts") if schedule.get("reason") == "customer_declined" and no.get("why") != "no_answer" else None
        if said_no:
            # Sooner only because she turned down a repair: no "good news", and no wait
            what = " and ".join(said_no)
            text = declined_text(ro.customer_name, what, ro.job_type, now, told)
            send(db, ro, text, iso, "sent automatically: earlier pickup after the repair was declined",
                 kind="declined_sooner", told=told, extra={"part": what})
            if row is not None:
                db.delete(row)
            sent += 1
            continue
        if row is None:
            db.add(AppState(key=f"{_PENDING}{rid}", value=json.dumps(
                {"iso": iso, "store_id": ro.store_id, "first_at": at.isoformat(), "last_at": at.isoformat(), "moves": 1})))
        else:
            p = json.loads(row.value)
            if p["iso"] != iso:  # this car moved again: wait for it to settle
                p.update(iso=iso, last_at=at.isoformat(), moves=p.get("moves", 1) + 1)
                row.value = json.dumps(p)
    db.flush()
    return sent


def pending_texts(db) -> Dict[int, Dict[str, Any]]:
    """Earlier pickups queued and not sent yet (the manager's plan shows them as 'text going out')."""
    return {rid: json.loads(r.value) for rid, r in _pending(db).items()}


def flush_pickup_texts(db, now: Optional[datetime] = None) -> int:
    """Send one merged 'earlier pickup' text per car whose time has been still for the settle time."""
    from replan.service import latest_schedule, told_pickup
    from trust.customer_text import update_text
    from workflow.views import vehicle_label

    now = now or clock.now()
    settle = timedelta(seconds=settings.PICKUP_TEXT_SETTLE_SECONDS)
    sent = 0
    unsettled_by_store: Dict[int, set] = {}
    for rid, row in _pending(db).items():
        p = json.loads(row.value)
        if now - datetime.fromisoformat(p["last_at"]) < settle:
            continue
        ro = db.query(RepairOrder).filter(RepairOrder.id == rid).first()
        latest = latest_schedule(ro.store_id, db) if ro else None
        iso = ((latest.schedule if latest else {}).get("pickups") or {}).get(str(rid))
        if ro is None or ro.status == "completed" or iso != p["iso"]:
            if iso and ro and ro.status != "completed":
                continue  # the plan moved after the queue saw it: the next re-plan updates the queue
            db.delete(row)
            continue
        today = datetime.fromisoformat(latest.schedule["now"]).date()
        told = (told_pickup(rid, db) or {}).get("told")
        pickup = _earlier(iso, told, today)
        if pickup is None:
            db.delete(row)  # no longer 15 minutes earlier than what they were told
            continue
        if ro.store_id not in unsettled_by_store:
            unsettled_by_store[ro.store_id] = _being_sourced(ro.store_id, today, db)
        if unsettled_by_store[ro.store_id] - {rid}:
            continue  # another stuck job may take this time back once its fix is decided: keep waiting
        text = update_text(ro.customer_name, vehicle_label(ro, db), pickup, told)
        moves = p.get("moves", 1)
        send(db, ro, text, iso, "sent automatically: good news, an earlier pickup"
             + (f" ({moves} re-plans merged into one text)" if moves > 1 else ""), kind="update_sooner", told=told)
        db.delete(row)
        sent += 1
    db.commit()
    return sent


def flush_all() -> None:
    """The background job (every 15 s)."""
    from database import SessionLocal

    with SessionLocal() as db:
        flush_pickup_texts(db)
