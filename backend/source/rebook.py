"""
A car that went home to wait for its part is booked back in when the part arrives, and a part
nobody comes back for doesn't sit on a shelf until the supplier won't take it back.

When the part is here (no_source.part_here) and the car isn't ("Send home", or the customer tapped
Take it home):

  * the part is set aside for the car, and the car stays off the plan until it's booked
  * the planner looks for the next times a skilled technician and a bay are both free for the
    work still to do (today from an hour on, then the next shop days): REBOOK_SLOTS of them
  * the customer gets a text, and picks one in the app; that books the car (bay, technician, start)
    and the day is re-planned if it's today
  * no pick after REBOOK_CALL_HOURS: a call task for the manager

Every shop day after that (from NO_SOURCE_REMINDER_HOUR) the customer is reminded once, and
RETURN_WARN_DAYS before the supplier's return window closes (Supplier.return_days, else
PART_RETURN_DAYS) the manager is asked: return the part, or put it on the shelf. A shelved part is
taken back off the shelf if she books later and it's still there; a returned one is ordered again.

State: AppState "rebook:{ro_id}" = {parts, part_nos, arrived_at, return_by, minutes, skills, status
(waiting | booked | returned | shelved), texted, reminded (date), call_task, return_asked, ...}.
"""
import json
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

import clock
from config import settings
from models import AppState, Bay, Escalation, RepairOrder, Stall, Stock, Supplier, Technician
from trust.audit import AGENT, audit

STEP_MINUTES = 30  # slots are offered on the hour and half hour
LOOK_DAYS = 6  # how far ahead to look for a free slot


def _key(ro_id: int) -> str:
    return f"rebook:{ro_id}"


def state(ro_id: int, db: Session) -> Optional[Dict[str, Any]]:
    row = db.query(AppState).filter(AppState.key == _key(ro_id)).first()
    return json.loads(row.value) if row else None


def _save(ro_id: int, value: Dict[str, Any], db: Session) -> None:
    row = db.query(AppState).filter(AppState.key == _key(ro_id)).first()
    if row:
        row.value = json.dumps(value)
    else:
        db.add(AppState(key=_key(ro_id), value=json.dumps(value)))
    db.flush()


def away(ro: RepairOrder, db: Session) -> bool:
    """
    The car went home to wait for its part ("Send home", or she tapped Take it home), and has left: its own
    job isn't still under way. A part that turns up while the booked job is still going is fitted on this visit.
    """
    from replan.service import OPEN_RO
    from source.no_source import state as ns_state, wait_answer
    from workflow.views import done_pieces

    st = ns_state(ro.id, db) or {}
    going = st.get("choice") == "send_home" or (wait_answer(ro.id, db) or {}).get("answer") == "home"
    left = ro.status == "parked" or ro.status not in OPEN_RO or 0 in done_pieces(ro.id, db)
    return going and left


# ---------------------------------------------------------------- the work still to do, and when it fits

def _work(ro: RepairOrder, cats: List[str], db: Session) -> Dict[str, Any]:
    """Minutes and skills for what's left on the car: the booked job if it wasn't finished, plus the found repairs."""
    from replan.service import _job_type_for
    from workflow.views import done_pieces

    own = _job_cats(ro, db)
    extra = [c for c in cats if c.lower() not in own]
    minutes, skills = 0, []
    if 0 not in done_pieces(ro.id, db):
        minutes += ro.duration_minutes
        skills.append(ro.job_type)
    for c in extra:
        minutes += settings.ADDED_LABOR_MINUTES.get(c, settings.DEFAULT_ADDED_LABOR_MINUTES)
        skill = _job_type_for(c, db)
        if skill:
            skills.append(skill)
    return {"minutes": max(minutes, settings.SLOT_MINUTES), "skills": sorted(set(skills)), "extra": extra}


def _job_cats(ro: RepairOrder, db: Session) -> set:
    from replan.service import parts_for_job

    return {c.lower() for c in parts_for_job(ro.job_type, db=db)}


def _busy(store_id: int, day: date, db: Session, skip_ro: int) -> List[Dict[str, Any]]:
    """Every booked stretch of time on `day`: (tech_id, bay_id, start, end)."""
    from replan.service import OPEN_RO, latest_schedule

    out: List[Dict[str, Any]] = []
    planned = set()
    if day == clock.now().date():
        latest = latest_schedule(store_id, db)
        for j in (latest.schedule.get("jobs", []) if latest else []):
            if j.get("ro_id") == skip_ro:
                continue
            planned.add(j.get("ro_id"))
            out.append({"tech": j.get("tech_id"), "bay": j.get("bay_id"),
                        "start": datetime.fromisoformat(j["start"]), "end": datetime.fromisoformat(j["end"])})
    for r in (db.query(RepairOrder).filter(RepairOrder.store_id == store_id, RepairOrder.scheduled_date == day,
                                           RepairOrder.status.in_(OPEN_RO + ("parked",))).all()):
        if r.id == skip_ro or r.id in planned or r.status == "parked":
            continue
        start = r.starts_at or (r.promised_at - timedelta(minutes=r.duration_minutes))
        out.append({"tech": r.tech_id, "bay": r.bay_id, "start": start, "end": start + timedelta(minutes=r.duration_minutes)})
    return out


def _free(busy: List[Dict[str, Any]], key: str, who: int, start: datetime, end: datetime) -> bool:
    return not any(b[key] == who and b["start"] < end and start < b["end"] for b in busy)


def slots(ro: RepairOrder, db: Session, now: Optional[datetime] = None, work: Optional[Dict[str, Any]] = None,
          count: Optional[int] = None) -> List[Dict[str, Any]]:
    """
    The next times the car's remaining work fits: a technician with every skill it needs and a bay, both
    free for the whole job. The first time each day, then the first afternoon time, until there are enough.
    """
    from replan.service import shift_window

    now = now or clock.now()
    count = count or settings.REBOOK_SLOTS
    st = state(ro.id, db) or {}
    work = work or {"minutes": st.get("minutes") or ro.duration_minutes, "skills": st.get("skills") or [ro.job_type]}
    need = set(work["skills"])
    techs = [t for t in db.query(Technician).filter(Technician.store_id == ro.store_id).order_by(Technician.id).all()
             if need <= set(t.skills or [])]
    bays = [b.id for b in db.query(Bay).filter(Bay.store_id == ro.store_id).order_by(Bay.id).all()]
    names = {b.id: b.name for b in db.query(Bay).filter(Bay.store_id == ro.store_id).all()}
    out: List[Dict[str, Any]] = []
    earliest = now + timedelta(minutes=settings.REBOOK_LEAD_MINUTES)
    for d in range(LOOK_DAYS):
        day = now.date() + timedelta(days=d)
        busy = _busy(ro.store_id, day, db, ro.id)
        found_today: List[datetime] = []
        for after_noon in (False, True):
            best = None
            for t in techs:
                if day == now.date() and not t.available:
                    continue
                s, e = shift_window(t, datetime.combine(day, datetime.min.time()).replace(hour=12))
                start = max(s, earliest)
                if after_noon:
                    start = max(start, datetime.combine(day, datetime.min.time()).replace(hour=13))
                start = _round_up(start)
                while start + timedelta(minutes=work["minutes"]) <= e:
                    end = start + timedelta(minutes=work["minutes"])
                    if _free(busy, "tech", t.id, start, end):
                        bay = next((b for b in bays if _free(busy, "bay", b, start, end)), None)
                        if bay is not None:
                            if best is None or start < best["start"]:
                                best = {"start": start, "end": end, "tech_id": t.id, "tech": t.name,
                                        "bay_id": bay, "bay": names.get(bay, "")}
                            break
                    start += timedelta(minutes=STEP_MINUTES)
            if best and best["start"] not in found_today:
                found_today.append(best["start"])
                out.append(best)
            if len(out) >= count:
                break
        if len(out) >= count:
            break
    return [{**o, "start": o["start"].isoformat(), "end": o["end"].isoformat(), "label": label(o["start"], now)}
            for o in out[:count]]


def _round_up(dt: datetime) -> datetime:
    base = dt.replace(second=0, microsecond=0)
    extra = (-base.minute) % STEP_MINUTES
    if extra == 0 and dt == base:
        return base
    return base + timedelta(minutes=extra or STEP_MINUTES)


def label(dt: datetime, now: Optional[datetime] = None) -> str:
    now = now or clock.now()
    t = dt.strftime("%I:%M %p").lstrip("0")
    if dt.date() == now.date():
        return f"Today {t}"
    if dt.date() == now.date() + timedelta(days=1):
        return f"Tomorrow {t}"
    return dt.strftime("%a %b %d ").replace(" 0", " ") + t


def _list(labels: List[str]) -> str:
    return labels[0] if len(labels) == 1 else ", ".join(labels[:-1]) + " or " + labels[-1]


# ---------------------------------------------------------------- the part is here, the car isn't

def _return_days(part_nos: List[str], db: Session) -> int:
    days = [s.return_days for s in db.query(Supplier).filter(Supplier.part_no.in_(part_nos or [""])).all() if s.return_days]
    return min(days) if days else settings.PART_RETURN_DAYS


def part_arrived(ro: RepairOrder, stall: Stall, ns: Dict[str, Any], by: str, db: Session) -> str:
    """The part for a car that went home is here: set it aside, find times, and ask her to pick one."""
    from trust.auto_text import send
    from trust.holds import agree
    from workflow import push
    from workflow.people import manager_of
    from workflow.views import vehicle_label

    now = clock.now()
    cats = ns.get("parts") or []
    part_nos = list(dict.fromkeys(list(ns.get("part_nos") or []) + list(stall.missing or [])))
    what = " and ".join(cats) or "part"
    # Set aside for this car: planned as soon as the car is booked back in
    stall.held = list(dict.fromkeys(list(stall.held or []) + part_nos))
    stall.missing = []
    stall.status = "clear"
    work = _work(ro, cats, db)
    found = slots(ro, db, now, work)
    return_by = (now + timedelta(days=_return_days(part_nos, db))).date()
    value = {"parts": cats, "part_nos": part_nos, "arrived_at": now.isoformat(), "return_by": return_by.isoformat(),
             "minutes": work["minutes"], "skills": work["skills"], "extra": work["extra"], "status": "waiting",
             "by": by, "store_id": ro.store_id, "reminded": now.date().isoformat(), "call_task": None,
             "return_asked": False, "texted_slots": [s["start"] for s in found]}
    _save(ro.id, value, db)
    when = _list([s["label"] for s in found]) if found else ""
    is_ = "are" if what.endswith("s") or " and " in what else "is"
    text = (f"Hi {ro.customer_name}, good news: the {what} for your {vehicle_label(ro, db)} {is_} here. "
            + (f"Pick a time to bring the car in: {when}. Tap one in the app, or reply and we'll call you."
               if found else "Reply or call us and we'll find a time to fit it."))
    send(db, ro, text, None, "sent automatically: the part is here and the car isn't", kind="rebook",
         action="customer_texted", reason=f"Told {ro.customer_name} the {what} is here and offered {len(found)} times to bring the car in.")
    if work["extra"]:
        agree(ro.id, work["extra"], db)  # she asked us to get it: fitting it when she's back is already agreed
    line = (f"The {what} for {ro.customer_name}'s car {is_} here ({by}). The car is at home: {ro.customer_name} was "
            f"offered {len(found)} time{'s' if len(found) != 1 else ''} to bring it in"
            + (f" ({when})" if found else "") + f". Return the part by {return_by.strftime('%b %d').replace(' 0', ' ')} "
            f"if she doesn't come back.")
    audit(db, by, "part_here_rebook", {"ro_id": ro.id, "store_id": ro.store_id, "parts": cats, "slots": value["texted_slots"]}, line)
    m = manager_of(ro.store_id, db)
    if m:
        push.notify(m.id, f"{what[:1].upper()}{what[1:]} is here for {ro.customer_name}",
                    f"Her car is at home: she was asked to pick a time.", url=f"/#/manager/{m.id}", tag=f"rebook-{ro.id}", db=db)
    return line


# ---------------------------------------------------------------- what the customer sees, and her pick

def offer(ro: RepairOrder, db: Session) -> Optional[Dict[str, Any]]:
    st = state(ro.id, db)
    if not st:
        return None
    out = {"status": st["status"], "parts": st.get("parts") or [], "booked": st.get("booked"),
           "arrived_at": st.get("arrived_at")}
    if st["status"] in ("waiting", "shelved"):
        out["slots"] = slots(ro, db)
    return out


def book(ro: RepairOrder, start_iso: str, by: str, db: Session) -> Dict[str, Any]:
    """She picked a time: the car is booked (bay, technician, start, promised time) and the day re-planned if it's today."""
    from replan import service
    from workflow import push
    from workflow.people import manager_of

    st = state(ro.id, db)
    if not st or st["status"] not in ("waiting", "shelved"):
        if st and st["status"] == "booked":
            raise ValueError("Your car is already booked in")
        raise ValueError("There's nothing to book: we'll be in touch")
    pick = next((s for s in slots(ro, db) if s["start"] == start_iso), None)
    if pick is None:
        raise ValueError("That time was just taken: pick another")
    start, end = datetime.fromisoformat(pick["start"]), datetime.fromisoformat(pick["end"])
    what = " and ".join(st.get("parts") or []) or "part"
    note = ""
    if st["status"] == "shelved":
        note = _take_off_shelf(ro, st, db)
    ro.scheduled_date = start.date()
    ro.starts_at = start
    ro.bay_id, ro.tech_id = pick["bay_id"], pick["tech_id"]
    ro.promised_at = service.ceil_slot(end) + timedelta(minutes=settings.PICKUP_BUFFER_MINUTES)
    ro.status = "scheduled"
    if st.get("call_task"):
        esc = db.query(Escalation).filter(Escalation.id == st["call_task"], Escalation.status == "open").first()
        if esc:
            esc.status, esc.resolved_at, esc.resolved_by = "resolved", datetime.utcnow(), by
    st.update(status="booked", booked={"start": pick["start"], "label": pick["label"], "bay": pick["bay"], "tech": pick["tech"],
                                       "ready_at": ro.promised_at.isoformat()}, booked_by=by, booked_at=clock.now().isoformat())
    _save(ro.id, st, db)
    line = (f"{ro.customer_name} booked the car back in for {pick['label']} ({pick['bay']}, {pick['tech']}) to fit the "
            f"{what}: ready about {service.fmt(ro.promised_at)}.{note}")
    audit(db, by, "customer_rebooked", {"ro_id": ro.id, "store_id": ro.store_id, "start": pick["start"]}, line)
    m = manager_of(ro.store_id, db)
    if m:
        push.notify(m.id, f"{ro.customer_name} booked back in", line, url=f"/#/manager/{m.id}", tag=f"rebook-{ro.id}", db=db)
    if start.date() == clock.now().date():
        service.replan(ro.store_id, "customer rebooked", db, commit=False, note=line, focus_ro=ro.id)
    db.commit()
    return {"line": line, "booked": st["booked"]}


def _take_off_shelf(ro: RepairOrder, st: Dict[str, Any], db: Session) -> str:
    """The part was put on the shelf meanwhile: set it aside again if it's still there, else it has to be got again."""
    short = []
    for p in st.get("part_nos") or []:
        stock = db.query(Stock).filter(Stock.store_id == ro.store_id, Stock.part_no == p).first()
        if stock and stock.qty - stock.reserved >= 1:
            stock.reserved += 1
        else:
            short.append(p)
    if not short:
        return " Its part was taken back off the shelf."
    stall = db.query(Stall).filter(Stall.ro_id == ro.id).order_by(Stall.id.desc()).first()
    if stall is not None:
        stall.held = [p for p in (stall.held or []) if p not in short]
        stall.missing = list(dict.fromkeys(list(stall.missing or []) + short))
        stall.status = "open"
    esc = Escalation(ro_id=ro.id, store_id=ro.store_id, status="open", opened_at=clock.now(), note="follow-up",
                     reason=f"Get the part for {ro.customer_name}'s car again: the shelved one was used")
    db.add(esc)
    return " The shelved part was used meanwhile: it has to be got again before then."


# ---------------------------------------------------------------- every check: call tasks, daily reminders, return window

def check(db: Session, now: Optional[datetime] = None) -> List[str]:
    from trust.auto_text import send
    from workflow import push
    from workflow.people import manager_of

    now = now or clock.now()
    done: List[str] = []
    for row in db.query(AppState).filter(AppState.key.like("rebook:%")).all():
        st = json.loads(row.value)
        if st["status"] not in ("waiting", "shelved"):
            continue
        ro = db.query(RepairOrder).filter(RepairOrder.id == int(row.key.split(":", 1)[1])).first()
        if ro is None:
            continue
        what = " and ".join(st.get("parts") or []) or "part"
        arrived = datetime.fromisoformat(st["arrived_at"])
        mgr = manager_of(ro.store_id, db)
        changed = False
        # 1. No pick for a while: someone calls her
        if not st.get("call_task") and now - arrived >= timedelta(hours=settings.REBOOK_CALL_HOURS):
            task = f"Call {ro.customer_name} to book her car back in: the {what} is here"
            esc = Escalation(ro_id=ro.id, store_id=ro.store_id, status="open", opened_at=now, reason=task, note="follow-up")
            db.add(esc)
            db.flush()
            st["call_task"] = esc.id
            audit(db, AGENT, "rebook_call_task", {"ro_id": ro.id, "store_id": ro.store_id, "escalation_id": esc.id},
                  f"{ro.customer_name} hasn't picked a time {settings.REBOOK_CALL_HOURS:g} hours after hearing the {what} is here. "
                  f"Call task for the manager: {task}.")
            if mgr:
                push.notify(mgr.id, f"Call {ro.customer_name}", task, url=f"/#/manager/{mgr.id}", tag=f"rebook-{ro.id}", db=db)
            done.append(f"call {ro.id}")
            changed = True
        # 2. Once a shop day: remind her (the part waits)
        if now.hour >= settings.NO_SOURCE_REMINDER_HOUR and st.get("reminded") != now.date().isoformat() and st["status"] == "waiting":
            days = (now.date() - arrived.date()).days
            found = slots(ro, db, now)
            text = (f"Hi {ro.customer_name}, your {what} has been here {days} day{'s' if days != 1 else ''}, set aside for your car. "
                    + (f"Pick a time to bring it in: {_list([s['label'] for s in found])}. Tap one in the app, or reply and we'll call you."
                       if found else "Reply or call us to book a time."))
            send(db, ro, text, None, "sent automatically: daily reminder for a part waiting for the car", kind="rebook",
                 reason=f"Reminded {ro.customer_name} that the {what} is waiting ({days} day{'s' if days != 1 else ''}).")
            st["reminded"] = now.date().isoformat()
            done.append(f"remind {ro.id}")
            changed = True
        # 3. The supplier's return window is closing: return it, or shelve it
        return_by = date.fromisoformat(st["return_by"])
        if not st.get("return_asked") and st["status"] == "waiting" and now.date() >= return_by - timedelta(days=settings.RETURN_WARN_DAYS):
            line = (f"The {what} for {ro.customer_name}'s car has waited {(now.date() - arrived.date()).days} days. "
                    f"It can go back to the supplier until {return_by.strftime('%b %d').replace(' 0', ' ')}: "
                    f"return it, or put it on the shelf.")
            audit(db, AGENT, "unclaimed_part", {"ro_id": ro.id, "store_id": ro.store_id, "return_by": st["return_by"]}, line)
            if mgr:
                push.notify(mgr.id, f"Return or shelve the {what}?", line, url=f"/#/manager/{mgr.id}", tag=f"unclaimed-{ro.id}", db=db)
            st["return_asked"] = now.isoformat()
            done.append(f"return {ro.id}")
            changed = True
        if changed:
            row.value = json.dumps(st)
    if done:
        db.commit()
    return done


def decide_unclaimed(ro: RepairOrder, action: str, by: str, db: Session) -> Dict[str, Any]:
    """The manager's call on a part nobody came back for: send it back, or keep it on the shelf for anyone."""
    from trust.auto_text import send

    st = state(ro.id, db)
    if not st or st["status"] != "waiting":
        raise ValueError("This part isn't waiting for its customer any more")
    if action not in ("return", "shelf"):
        raise ValueError("Choose return or shelf")
    what = " and ".join(st.get("parts") or []) or "part"
    stall = db.query(Stall).filter(Stall.ro_id == ro.id).order_by(Stall.id.desc()).first()
    if stall is not None:
        stall.held = [p for p in (stall.held or []) if p not in (st.get("part_nos") or [])]
    if action == "shelf":
        for p in st.get("part_nos") or []:
            stock = db.query(Stock).filter(Stock.store_id == ro.store_id, Stock.part_no == p).first()
            if stock:
                stock.qty += 1
            else:
                db.add(Stock(store_id=ro.store_id, part_no=p, qty=1, reserved=0))
        st["status"] = "shelved"
        line = (f"Put the {what} for {ro.customer_name}'s car on the shelf: anyone can use it now. If she books, "
                f"it's set aside again if it's still there.")
    else:
        st["status"] = "returned"
        line = (f"Returned the {what} for {ro.customer_name}'s car to the supplier before the window closed. "
                f"If she comes back, it's ordered again.")
        send(db, ro, f"Hi {ro.customer_name}, we've sent the {what} we got for your car back to the supplier, as we "
                     f"didn't hear back. When you're ready to have it fitted, reply or call us and we'll order it again.",
             None, "sent automatically: the unclaimed part was returned", kind="rebook")
    st["decided_by"], st["decided_at"] = by, clock.now().isoformat()
    _save(ro.id, st, db)
    audit(db, by, "unclaimed_" + ("shelved" if action == "shelf" else "returned"), {"ro_id": ro.id, "store_id": ro.store_id}, line)
    db.commit()
    return {"status": st["status"], "line": line}


def for_store(store_id: int, db: Session) -> List[Dict[str, Any]]:
    """Parts here waiting for their cars, for the manager's Awaited parts panel."""
    now = clock.now()
    out = []
    for row in db.query(AppState).filter(AppState.key.like("rebook:%")).all():
        st = json.loads(row.value)
        if st.get("store_id") != store_id or st["status"] == "returned":
            continue
        if st["status"] == "booked" and datetime.fromisoformat(st["booked"]["start"]) < now - timedelta(hours=12):
            continue
        ro_id = int(row.key.split(":", 1)[1])
        return_by = date.fromisoformat(st["return_by"])
        out.append({"ro_id": ro_id, "parts": st.get("parts") or [], "status": st["status"],
                    "days": (now.date() - datetime.fromisoformat(st["arrived_at"]).date()).days,
                    "return_by": st["return_by"], "return_soon": now.date() >= return_by - timedelta(days=settings.RETURN_WARN_DAYS),
                    "return_asked": bool(st.get("return_asked")), "booked": st.get("booked"),
                    "call_task": bool(st.get("call_task"))})
    return out
